"""薪税导入写服务：权限 → 工资月锁 → 版本与取证复核 → 唯一事实和脱敏审计。"""

from dataclasses import replace
from decimal import Context, localcontext
from hashlib import sha256
from pathlib import PurePath
from uuid import UUID

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    PayrollStatutoryBatch,
    PayrollStatutoryCandidate,
    PayrollStatutoryFile,
    PayrollStatutoryPosting,
    PayrollStatutoryRequest,
    PayrollStatutoryRow,
    PayrollTaxSegmentPosting,
    PayrollWholeTaxRevision,
)
from ..models.benefit_coverage import CoverageFundContribution, CoverageFundSource
from .filed_tax import active_results, bind_results, hint_for, prior_ids
from .filing_access import permitted_entities, require_entity
from .monthly_adjustments import touch_draft, writable_draft
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import id_number_digest_for_lookup
from .split_tax import new_segment
from .statutory_batches_config import digest, file_issues, month_start, non_negative, positive
from .statutory_batches_read import (
    CONFIRM,
    MANAGE,
    batch_detail,
    blockers,
    confirmed_deductions_for_people,
    content,
    get_statutory_batch,
    list_statutory_batches,
    review_context,
    review_options,
    stale_issues,
)
from .statutory_batches_roster import collect_evidence
from .statutory_import import (
    MAX_BATCH_BYTES,
    MAX_FILES,
    ImportProblem,
    StatutoryFile,
    precheck_statutory_import,
)
from .statutory_import_workbooks import MAX_FILE_BYTES, read_template
from .whole_tax import (
    CORRECT,
    correctable_postings,
    correction_reopen,
    inspect_tax_replacement,
    new_whole_revision,
)

__all__ = [
    "stage_statutory_batch",
    "list_statutory_batches",
    "get_statutory_batch",
    "review_statutory_row",
    "confirm_statutory_batch",
    "confirmed_deductions_for_people",
]


def _key(value):
    if isinstance(value, UUID):
        value = str(value)
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise HttpError(422, "幂等键无效")
    return digest("request_key", value)


def _replay(user, key, payload):
    op = (
        PayrollStatutoryRequest.objects.filter(actor=user, key_digest=key)
        .select_related("batch")
        .first()
    )
    if op:
        if op.payload_digest != payload:
            raise HttpError(409, "幂等键已被不同请求使用")
        return op.batch
    return None


@sensitive_variables()
def _record(user, key, payload, action, batch, *, reason="", detail=None, person_id=None):
    # 自由文本可能含卡证或原表内容；不放入审计 JSON，只在受保护操作记录中保留密文。
    ciphertext = key_version = ""
    if reason:
        try:
            key_version = settings.PAYROLL_IDENTITY_ACTIVE_KEY
            cipher = Fernet(settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS[key_version])
            ciphertext = cipher.encrypt(reason.encode()).decode()
        except (AttributeError, TypeError, ValueError, KeyError):
            raise HttpError(503, "复核事由加密不可用") from None
    try:
        with transaction.atomic():
            op = PayrollStatutoryRequest.objects.create(
                actor=user,
                key_digest=key,
                payload_digest=payload,
                action=action,
                batch=batch,
                reason_key_version=key_version,
                reason_ciphertext=ciphertext,
            )
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            == "stat_request_actor_key"
        ):
            raise HttpError(409, "幂等键已被不同请求使用") from None
        raise
    record_payroll_sensitive_audit(
        actor=user,
        action="STATUTORY_" + action,
        object_type="PayrollStatutoryBatch",
        object_id=batch.pk,
        person_id=person_id,
        detail={"version": batch.version, "request_id": op.pk, **(detail or {})},
    )


@sensitive_variables()
def _read_files(entity_id, files):
    if not isinstance(files, (list, tuple)) or not 1 <= len(files) <= MAX_FILES:
        raise HttpError(422, "文件数量超出限额")
    sources, signature = [], []
    size = 0
    for upload in files:
        if (
            not isinstance(upload, UploadedFile)
            or upload.size is None
            or not 0 <= upload.size <= MAX_FILE_BYTES
            or size + upload.size > MAX_BATCH_BYTES
        ):
            raise HttpError(422, "文件无效或超过限额")
        try:
            upload.seek(0)
            body = upload.read(MAX_FILE_BYTES + 1)
        except (ValueError, OSError):
            raise HttpError(422, "无法读取上传文件") from None
        if not isinstance(body, bytes) or len(body) != upload.size:
            raise HttpError(422, "文件尺寸与上传记录不一致")
        size += len(body)
        # 原名可能就是证件号或银行卡号；只留给格式校验器后缀，不记录路径或名称。
        suffix = PurePath(upload.name or "").suffix.lower()
        sources.append(StatutoryFile(filename="source" + suffix, content=body, entity_id=entity_id))
        signature.append((suffix, sha256(body).hexdigest()))
    return sources, signature


@sensitive_variables()
def _persist_precheck(batch, checked, config, signature):
    files, hints, rows = [], {}, []
    issues = set(batch.issues)
    for result in checked.files:
        fingerprint = signature[result.index - 1][1]
        attribution = file_issues(
            config,
            result.template,
            fingerprint,
            is_correction=batch.corrects_version is not None,
            fund_type=result.fund_type,
        )
        issues.update(attribution)
        files.append(
            PayrollStatutoryFile(
                batch=batch,
                index=result.index,
                fingerprint=fingerprint,
                template=result.template or "",
                issue=result.issue or next(iter(attribution), ""),
            )
        )
    PayrollStatutoryFile.objects.bulk_create(files)
    CoverageFundSource.objects.bulk_create(
        [
            CoverageFundSource(file=file, contribution_type=result.fund_type)
            for file, result in zip(files, checked.files, strict=True)
            if result.fund_type in ("NORMAL", "BACKPAY")
        ]
    )
    for file, result in zip(files, checked.files, strict=True):
        for r in result.rows:
            for h in r.candidates:
                if h.person_id not in hints:
                    hints[h.person_id] = PayrollStatutoryCandidate(
                        batch=batch,
                        person_id=h.person_id,
                        employee_no=h.employee_no or "",
                        document_tail=h.document_tail or "",
                        taxable_wage=h.taxable_wage,
                    )
            rows.append(
                PayrollStatutoryRow(
                    file=file,
                    number=r.number,
                    original_issue=r.issue or "",
                    issue=r.issue or "",
                    person_id=r.person_id,
                    sealed=r.sealed,
                    income_project=r.income_project,
                    filing_hints=r.filing_hints,
                    reported_tax=r.reported_tax,
                    reported_wage=r.reported_wage,
                    reported_personal=r.reported_personal,
                    reported_employer=r.reported_employer,
                    candidate_ids=[h.person_id for h in r.candidates],
                    selectable_ids=list(r.selectable_ids),
                )
            )
    PayrollStatutoryCandidate.objects.bulk_create(hints.values(), batch_size=500)
    PayrollStatutoryRow.objects.bulk_create(rows, batch_size=500)
    batch.issues = sorted(issues)
    batch.save(update_fields=("issues",))


@sensitive_variables()
@transaction.atomic
def stage_statutory_batch(
    actor,
    *,
    salary_month,
    fee_month,
    entity_id,
    files,
    idempotency_key,
    corrects_version=None,
    fund_contribution_type=None,
):
    user = require_payroll_permission(actor, MANAGE)
    salary, fee, key = month_start(salary_month), month_start(fee_month), _key(idempotency_key)
    if not positive(entity_id):
        raise HttpError(422, "薪税主体编号无效")
    if fund_contribution_type is not None and fund_contribution_type not in ("NORMAL", "BACKPAY"):
        raise HttpError(422, "公积金缴存分类无效")
    sources, signature = _read_files(entity_id, files)
    if entity_id not in permitted_entities(user, MANAGE):
        # 仅纯公积金批次沿用原范围。不能通过前端选择缴存分类夹带税单。
        try:
            if not all(
                read_template(s.filename, s.content).template.startswith("FUND_") for s in sources
            ):
                raise PermissionDenied
        except ImportProblem:
            raise PermissionDenied from None
    if corrects_version is not None and not non_negative(corrects_version):
        raise HttpError(422, "要更正的工资版本无效")
    args = [str(salary), str(fee), entity_id, signature]
    if corrects_version is not None:
        args.append(corrects_version)
    if fund_contribution_type is not None:
        args.append(f"fund:{fund_contribution_type}")
    payload = digest("stage", args)
    if previous := _replay(user, key, payload):
        return batch_detail(user, previous)
    draft = writable_draft(salary)
    if previous := _replay(user, key, payload):
        return batch_detail(user, previous)
    if corrects_version is not None and not correction_reopen(salary, corrects_version):
        raise HttpError(409, "只能为当前未归档或正在更正的工资版本上传更正税单")
    evidence = collect_evidence(
        draft.cycle,
        entity_id,
        fee,
        lock=True,
        tax_sources=((s[1], f) for s, f in zip(signature, sources, strict=True)),
    )
    # 网络重传换了键也可复用本人的同一份尚未确认、证据未变的预检；过期预检允许原件重做。
    reusable = (
        PayrollStatutoryBatch.objects.filter(
            staged_by=user,
            requests__payload_digest=payload,
            status="REVIEW",
            config_digest=evidence.config.fingerprint,
            roster_digest=evidence.fingerprint,
        )
        .exclude(
            pk__in=PayrollStatutoryFile.objects.filter(
                template__startswith="FUND_", fund_source__isnull=True
            ).values("batch_id")
        )
        .order_by("-pk")
        .first()
    )
    if reusable:
        _record(user, key, payload, "RESTAGE", reusable)
        return batch_detail(user, reusable, fresh=evidence)
    try:
        effective_rules = evidence.config.rules
        fund_period = evidence.config.periods.get("FUND")
        if (
            fund_contribution_type is not None
            and fund_period is not None
            and fund_period.allow_any_source
        ):
            effective_rules = replace(effective_rules, fund_default_type=fund_contribution_type)
        checked = precheck_statutory_import(
            month=salary,
            fee_month=fee,
            files=sources,
            candidates=evidence.roster,
            rules=effective_rules,
        )
    except ImportProblem as exc:
        raise HttpError(422, str(exc)) from None
    batch = PayrollStatutoryBatch.objects.create(
        salary_month=salary,
        fee_month=fee,
        entity_id=entity_id,
        corrects_version=corrects_version,
        staged_by=user,
        config_digest=evidence.config.fingerprint,
        roster_digest=evidence.fingerprint,
        issues=list(evidence.issues),
    )
    _persist_precheck(batch, checked, evidence.config, signature)
    _record(
        user,
        key,
        payload,
        "STAGE",
        batch,
        detail={
            "file_count": len(checked.files),
            "row_count": sum(len(f.rows) for f in checked.files),
        },
    )
    return batch_detail(user, batch, fresh=evidence)


def _lock_batch(batch_id, version, user, key, payload, code, *, correction=False):
    if not positive(batch_id) or not positive(version):
        raise HttpError(422, "批次或预期版本无效")
    target = get_object_or_404(
        PayrollStatutoryBatch.objects.only("salary_month", "entity_id"), pk=batch_id
    )
    if target.files.exclude(template__startswith="FUND_").exists():
        require_entity(user, code, target.entity_id)
    if correction:
        require_entity(user, CORRECT, target.entity_id)
    if old := _replay(user, key, payload):
        return None, old
    draft = writable_draft(target.salary_month)
    if old := _replay(user, key, payload):
        return None, old
    batch = PayrollStatutoryBatch.objects.select_for_update().get(pk=batch_id)
    if batch.status != PayrollStatutoryBatch.Status.REVIEW or batch.version != version:
        raise HttpError(409, "批次已确认或版本已变更，请刷新")
    return draft, batch


def _fresh(draft, batch):
    ev = collect_evidence(
        draft.cycle,
        batch.entity_id,
        batch.fee_month,
        lock=True,
        tax_sources=batch.files.values_list("fingerprint", "template"),
    )
    if errors := stale_issues(batch, ev):
        raise HttpError(409, "请重新上传检查：" + ", ".join(sorted(errors)))
    return ev


@sensitive_variables()
@transaction.atomic
def review_statutory_row(
    actor,
    batch_id,
    *,
    row_id,
    expected_version,
    decision,
    person_id=None,
    filing_part_id=None,
    reason,
    idempotency_key,
):
    user = require_payroll_permission(actor, MANAGE)
    if (
        not positive(row_id)
        or (person_id is not None and not positive(person_id))
        or decision
        not in ("SELECT_CANDIDATE", "MERGE_TAX_SLIPS", "VERIFY_TAX_SLIPS", "SELECT_PART")
        or (decision == "SELECT_PART") != (filing_part_id is not None)
    ):
        raise HttpError(422, "复核参数无效")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise HttpError(422, "必须填写有效复核依据")
    key = _key(idempotency_key)
    args = [batch_id, row_id, expected_version, decision, person_id, reason]
    if filing_part_id is not None:
        args.append(filing_part_id)
    payload = digest("review", args)
    draft, batch = _lock_batch(batch_id, expected_version, user, key, payload, MANAGE)
    if draft is None:
        return batch_detail(user, batch)
    evidence = _fresh(draft, batch)
    files, rows = content(batch, lock=True)
    _, file_errors, errors, groups = blockers(batch, files, rows, evidence=evidence)
    row = next((r for r in rows if r.pk == row_id), None)
    if row is None:
        raise HttpError(404, "批次内不存在该行")
    before = errors.get(row.pk)
    context = review_context(batch, evidence, rows, groups, file_errors)
    allowed, eligible = review_options(row, context, file_errors, errors)
    if decision not in allowed:
        raise HttpError(409, "该异常缺少可处理依据或来源未核实")
    detail = {
        "row_id": row.pk,
        "before_issue": before,
        "original_issue": row.original_issue,
        "source_sha256": row.file.fingerprint,
        "previous_version": batch.version,
    }
    if decision == "SELECT_PART":
        hint = hint_for(row)
        selected = next((p for p in hint["parts"] if p["id"] == filing_part_id), None)
        if not selected or (person_id is not None and person_id != row.person_id):
            raise HttpError(409, "请选择本行已核实的申报分项")
        row.filing_part_id = filing_part_id
        row.income_project = selected["project"] or selected["tax_type"]
        hint.update(part_id=filing_part_id, amount=selected["amount"], project=row.income_project)
        row.issue = ""
        row.merge_approved = False
        row.save(
            update_fields=(
                "issue",
                "filing_hints",
                "filing_part_id",
                "income_project",
                "merge_approved",
            )
        )
        PayrollStatutoryRow.objects.filter(
            file__batch=batch, person=row.person, merge_approved=True
        ).update(merge_approved=False, issue="multiple_tax_slips")
        detail["filing_part_id"] = filing_part_id
    elif decision == "SELECT_CANDIDATE":
        if person_id not in eligible:
            raise HttpError(409, "请选择首次检查时匹配到的劳务人员")
        row.person_id, row.issue = person_id, ""
        # 合并依据针对当时那一组税单。后来选入新行，先作废该组旧同意，逐行重新确认。
        others = groups.get((person_id, "TAX"), [])
        if others:
            detail["superseded_merge_count"] = sum(o.merge_approved for o in others)
            detail["superseded_group_digest"] = digest(
                "tax_group", [(o.pk, o.file.fingerprint, o.number) for o in others]
            )
            row.issue = "multiple_tax_slips"
            PayrollStatutoryRow.objects.filter(pk__in=[o.pk for o in others]).update(
                merge_approved=False, issue="multiple_tax_slips"
            )
        row.save(update_fields=("person", "issue"))
    else:
        group = groups.get((row.person_id, "TAX"), [])
        if person_id is not None and person_id != row.person_id:
            raise HttpError(409, "只能合并已核实为同人的不同来源税单")
        detail["group_count"] = len(group)
        detail["group_digest"] = digest(
            "tax_group", [(r.pk, r.file.fingerprint, r.number) for r in group]
        )
        row.issue, row.merge_approved = "", True
        if hint := hint_for(row):
            prior = active_results([hint["version"]])[hint["version"]]
            hint.update(
                reviewed_ids=prior_ids(prior),
                decision=decision,
                reviewed_file=row.file.reverified_from_id,
            )
            detail["prior_count"] = len(prior)
        row.save(update_fields=("issue", "merge_approved", "filing_hints"))
    batch.version += 1
    batch.save(update_fields=("version",))
    _record(
        user, key, payload, decision, batch, reason=reason, detail=detail, person_id=row.person_id
    )
    return batch_detail(user, batch, fresh=evidence)


@sensitive_variables()
@transaction.atomic
def confirm_statutory_batch(
    actor,
    batch_id,
    *,
    expected_version,
    idempotency_key,
    corrects_version=None,
    expected_draft_revision=None,
):
    user = require_payroll_permission(actor, CONFIRM)
    args = [batch_id, expected_version]
    is_correction = corrects_version is not None
    if is_correction:
        require_payroll_permission(user, CORRECT)
        if not non_negative(corrects_version) or not non_negative(expected_draft_revision):
            raise HttpError(422, "更正时需指定原工资版本和当前草稿版本")
        args.extend([corrects_version, expected_draft_revision])
    elif expected_draft_revision is not None:
        raise HttpError(422, "请指定要更正的原工资版本")
    key = _key(idempotency_key)
    payload = digest("confirm", args)
    draft, batch = _lock_batch(
        batch_id, expected_version, user, key, payload, CONFIRM, correction=is_correction
    )
    if draft is None:
        return batch_detail(user, batch)
    if batch.corrects_version != corrects_version:
        raise HttpError(409, "确认用途或更正版本与上传时不一致")
    reopen_action = None
    if is_correction:
        reopened = correction_reopen(batch.salary_month, corrects_version)
        if not reopened or draft.revision != expected_draft_revision:
            raise HttpError(409, "更正记录或草稿版本已变化，请重新核对")
        _, reopen_action = reopened
    evidence = _fresh(draft, batch)
    files, rows = content(batch, lock=True)
    issues, _, _, groups = blockers(batch, files, rows, evidence=evidence)
    for f in files:
        issues.update(
            file_issues(
                evidence.config,
                f.template,
                f.fingerprint,
                is_correction=is_correction,
                fund_type=getattr(getattr(f, "fund_source", None), "contribution_type", None),
            )
        )
    if issues:
        raise HttpError(409, "导入前请先处理以下问题：" + ", ".join(sorted(issues)))
    postings, fund_lines, tax_segments, whole_taxes = [], [], [], []
    roots = correctable_postings(batch, {pid for pid, _ in groups}) if is_correction else {}
    salary_version = (
        draft.closed_versions.order_by("-version").values_list("version", flat=True).first() or 0
    ) + 1
    roster = {c.person_id: c for c in evidence.roster}
    filed = []
    active = active_results(
        [
            roster[pid].filing["version"]
            for pid, kind in groups
            if kind == "TAX" and pid in roster and roster[pid].filing
        ]
    )
    for (pid, kind), group in groups.items():
        c = roster.get(pid)
        if not c or not c.document_number or any(pid not in r.candidate_ids for r in group):
            raise HttpError(409, "当前人员不在原候选名单中，请重新上传检查")
        if kind == "TAX":
            if not c.tax_scope_verified or not c.on_payroll or c.tax_entity_id != batch.entity_id:
                raise HttpError(409, "当前报税档案归属未经核定")
            if c.filing:
                bind_results(batch, group, c, evidence.config, active[c.filing["version"]])
                filed.extend(group)
                continue
            for r in group:
                if r.file.template in ("TAX_B2", "TAX_B3") and (
                    c.taxable_wage is None
                    or c.taxable_wage != r.reported_wage
                    or (r.original_issue == "ambiguous_person" and pid not in r.selectable_ids)
                ):
                    raise HttpError(409, "所选劳务身份或报税工资与原始复核依据不符")
            with localcontext(Context(prec=28)):
                personal, employer = sum(r.reported_tax for r in group), None
            if plan := evidence.tax_plans.get(pid):
                if is_correction:
                    raise HttpError(409, "更正整月个税时不能使用分段税单")
                tax_segments.append(new_segment(batch, pid, plan, c.tax_type, personal))
                continue
            basis = evidence.whole_bases.get(pid)
            if is_correction:
                if pid not in roots:
                    raise HttpError(409, "本人在当前版本没有可更正的原税单")
                replacement, err = inspect_tax_replacement(
                    roots[pid],
                    group,
                    basis,
                    c.taxable_wage,
                    batch,
                    evidence.config,
                )
                if err or replacement is None:
                    raise HttpError(409, "更正税单未完整匹配被替代原件：" + (err or ""))
                root, previous_batch, effective_rows, lineage = replacement
                with localcontext(Context(prec=28)):
                    personal = sum(r.reported_tax for r in effective_rows)
            else:
                previous_batch = None
                effective_rows = group
                lineage = {str(r.pk): r.pk for r in group}
                root = PayrollStatutoryPosting(
                    batch=batch,
                    entity_id=batch.entity_id,
                    person_id=pid,
                    salary_month=batch.salary_month,
                    fee_month=batch.fee_month,
                    kind="TAX",
                    personal=personal,
                )
                postings.append(root)
            whole_taxes.append(
                new_whole_revision(
                    batch,
                    root,
                    basis,
                    personal,
                    effective_rows,
                    salary_version,
                    reopen_action,
                    previous_batch=previous_batch,
                    lineage=lineage,
                )
            )
            continue
        else:
            if c.fund_entity_id != batch.entity_id:
                raise HttpError(409, "当前缴存档案归属未经核定")
            (r,) = group
            classified = "BACKPAY" if kind == "FUND_BACKPAY" else "NORMAL"
            fund_period = evidence.config.periods.get("FUND")
            source_fund_type = getattr(
                getattr(r.file, "fund_source", None), "contribution_type", None
            )
            expected_fund_type = (
                source_fund_type
                if (
                    fund_period is not None
                    and fund_period.allow_any_source
                    and source_fund_type in ("NORMAL", "BACKPAY")
                )
                else evidence.config.rules.fund_types.get(
                    r.file.fingerprint, evidence.config.rules.fund_default_type
                )
            )
            if expected_fund_type != classified:
                raise HttpError(409, "公积金缴存分类与当前核准信息不符，请重新上传检查")
            receipt_id = (
                c.fund_backpay_receipt if classified == "BACKPAY" else c.fund_normal_receipt
            )
            if (
                classified == "BACKPAY"
                and (not receipt_id or r.sealed or not (r.reported_personal or r.reported_employer))
            ) or (classified == "NORMAL" and not r.sealed and c.fund_sealed_only):
                raise HttpError(409, "缺少该人、主体及费款月对应的增员或补缴回执")
            personal, employer = (0, 0) if r.sealed else (r.reported_personal, r.reported_employer)
            doc = id_number_digest_for_lookup(c.document_number)
            if not doc:
                raise HttpError(409, "当前缴存证件无法核验")
            fund_lines.append(
                CoverageFundContribution(
                    row=r,
                    receipt_id=receipt_id,
                    person_id=pid,
                    entity_id=batch.entity_id,
                    fee_month=batch.fee_month,
                    salary_month=batch.salary_month,
                    document_digest=doc,
                    contribution_type=classified,
                    personal=personal,
                    employer=employer,
                )
            )
            if classified == "BACKPAY":
                continue  # 不覆盖、不占用原正常实缴唯一事实。
        postings.append(
            PayrollStatutoryPosting(
                batch=batch,
                entity_id=batch.entity_id,
                salary_month=batch.salary_month,
                fee_month=batch.fee_month,
                person_id=pid,
                kind=kind,
                personal=personal,
                employer=employer,
            )
        )
    try:
        with transaction.atomic():
            if is_correction:
                batch.correction_draft_revision = draft.revision
                batch.save(update_fields=("correction_draft_revision",))
            if filed:
                PayrollStatutoryRow.objects.bulk_update(
                    filed,
                    ["filing_version", "filing_part_id", "filing_predecessor"],
                    batch_size=500,
                )
            rechecked = [f for f in files if f.reverified_from_id]
            if rechecked:
                PayrollStatutoryFile.objects.bulk_update(rechecked, ["reverified_from"])
                retained = [r for r in rows if r.filing_hints.get("retained")]
                if retained:
                    PayrollStatutoryRow.objects.bulk_update(
                        retained, ["filing_hints"], batch_size=500
                    )
            batch.files.update(claimed=True)
            PayrollStatutoryPosting.objects.bulk_create(postings, batch_size=500)
            PayrollWholeTaxRevision.objects.bulk_create(whole_taxes, batch_size=500)
            PayrollTaxSegmentPosting.objects.bulk_create(tax_segments, batch_size=500)
            CoverageFundContribution.objects.bulk_create(fund_lines, batch_size=500)
    except IntegrityError as exc:
        if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) in {
            "stat_file_claim_once",
            "stat_file_reverified_once",
            "stat_filing_part_original",
            "payroll_payrollstatutoryrow_filing_predecessor_id_key",
            "stat_once_per_salary_month",
            "stat_once_per_fee_month",
            "whole_tax_post_version",
            "whole_tax_single_initial",
            "whole_tax_single_successor",
            "whole_tax_post_batch",
            "tax_segment_scope_conflict",
            "tax_segment_salary_class",
            "tax_segment_fee_class",
            "tax_segment_whole_owner_salary",
            "tax_segment_whole_owner_fee",
            "cov_contrib_person_fee",
            "cov_contrib_person_salary",
            "cov_contrib_document_fee",
        }:
            raise HttpError(409, "其他批次已确认同一来源或同人扣款，不会重复入账") from None
        raise
    batch.status = PayrollStatutoryBatch.Status.CONFIRMED
    batch.confirmed_by, batch.confirmed_at = user, timezone.now()
    batch.version += 1
    batch.save(update_fields=("status", "confirmed_by", "confirmed_at", "version"))
    touch_draft(draft)
    _record(
        user,
        key,
        payload,
        "CORRECT_TAX" if is_correction else "CONFIRM",
        batch,
        detail={
            "whole_tax_revision_count": len(whole_taxes),
            "whole_tax_revision_digest": digest(
                "whole_tax_revisions", [(r.posting_id, r.pk, r.basis_digest) for r in whole_taxes]
            ),
            "reopen_action_id": reopen_action.pk if reopen_action else None,
            "posting_count": len(postings)
            + (len(whole_taxes) if is_correction else 0)
            + len(tax_segments)
            + len(filed)
            + sum(r.contribution_type == "BACKPAY" for r in fund_lines),
            "filed_tax_count": len(filed),
            "tax_segment_count": len(tax_segments),
            "tax_segments_digest": digest(
                "tax_segment_confirm", [(s.pk, s.basis_digest) for s in tax_segments]
            ),
            "fund_receipts_digest": digest(
                "fund_posting_evidence",
                [(r.row_id, r.receipt_id, r.contribution_type) for r in fund_lines],
            ),
            "config_digest": batch.config_digest,
            "roster_digest": batch.roster_digest,
        },
    )
    return batch_detail(user, batch)
