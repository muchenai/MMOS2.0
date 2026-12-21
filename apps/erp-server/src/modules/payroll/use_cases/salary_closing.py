"""月薪归档服务；任何对外文件、通知都不是锁账事务的先决写入。"""

from datetime import datetime
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from django.conf import settings
from django.db import IntegrityError, transaction
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.integration import services as integration

from ..models import (
    MonthlyPayrollDraft,
    PayrollApprovedCost,
    PayrollCalculation,
    PayrollCloseAction,
    PayrollCloseRow,
    PayrollCloseVersion,
    PayrollPersonIdentity,
    PayrollSensitiveAuditLog,
    PayrollStatutoryPosting,
    PayrollTaxSegmentPosting,
    PayrollTaxWaiver,
)
from .close_attribution import allocations, prepare_entity_context
from .close_costs import auxiliary_inputs, cost_and_claim, reserve_training
from .close_crypto import fingerprint, freeze_identity, identity_fingerprint, thaw_identity
from .monthly_adjustments import draft_month, touch_draft, writable_draft
from .monthly_salary_trial import _build_trial_rows, _month_queries, taxable_wages_for_people
from .monthly_source_releases import published_people, source_read_scope
from .payroll_access import (
    PERM_MONTHLY_SALARY_TRIAL,
    require_any_payroll_permission,
    require_payroll_permission,
)
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import (
    ID_CARD_PATTERN,
    decrypt_id_number,
    id_number_digest_for_lookup,
    mask_id_number,
)
from .salary_source_claims import freeze_source_details, reserve_source_details

PREPARE = "payroll.prepare_monthly_salary"
LOCK = "payroll.lock_monthly_salary"
REOPEN = "payroll.reopen_monthly_salary"
WAIVE = "payroll.waive_monthly_income_tax"
EXPORT = "payroll.export_salary_bank"


def _key(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        raise HttpError(422, "需要有效的操作幂等键") from None


def _prior(actor, key, action, month, data):
    digest = fingerprint([action, str(month), data])
    receipt = PayrollCloseAction.objects.filter(actor=actor, key=_key(key)).first()
    if receipt and (receipt.action != action or receipt.payload_digest != digest):
        raise HttpError(409, "幂等键已用于不同的操作")
    return receipt, digest


def _receipt(row):
    return {
        "receipt_id": row.pk,
        "month": row.draft.cycle.month.strftime("%Y-%m"),
        "action": row.action,
        "reference": row.reference,
    }


def _record(actor, key, action, draft, digest, reference, *, reason="", evidence="", terminal=None):
    try:
        with transaction.atomic():
            row = PayrollCloseAction.objects.create(
                actor=actor,
                key=_key(key),
                action=action,
                draft=draft,
                payload_digest=digest,
                reference=reference,
                reason=reason,
                evidence_ref=evidence,
            )
    except IntegrityError:
        raise HttpError(409, "同一操作已登记，请使用原始请求重试") from None
    record_payroll_sensitive_audit(
        actor=actor,
        action="salary_close." + action.lower(),
        object_type="salary_close_action",
        object_id=row.pk,
        detail={
            "draft_id": draft.pk,
            "revision": draft.revision,
            "reference": reference,
            **({"terminal": terminal} if terminal is not None else {}),
        },
    )
    if action == "REOPEN":
        from .close_notices import create_close_notices

        create_close_notices(row)
    return _receipt(row)


def close_receipt(actor, *, id, permission):
    if isinstance(permission, tuple):
        require_any_payroll_permission(actor, *permission)
    else:
        require_payroll_permission(actor, permission)
    r = PayrollCloseAction.objects.select_related("draft__cycle").filter(pk=id).first()
    if not r or r.actor_id != actor.pk:
        raise HttpError(404, "操作回执不存在")
    return _receipt(r)


def _exact_revision(draft, expected):
    if type(expected) is not int or expected != draft.revision:
        raise HttpError(409, "草稿版本已变化，请刷新")


def _allow_operator(user):
    if not _callback_enabled():
        raise HttpError(409, "未启用飞书回执，请在终审通过后确认导出发薪表")
    ids = settings.PAYROLL_CLOSE_CONFIG.get("lock_user_ids")
    if not isinstance(ids, list) or not ids or not all(type(i) is int and i > 0 for i in ids):
        raise HttpError(409, "终审后的锁账分工尚未配置")
    if user.pk not in ids:
        raise HttpError(403, "不属于已核准的锁账执行人")


def _version(draft):
    return (
        draft.closed_versions.order_by("-version").values_list("version", flat=True).first() or 0
    ) + 1


def is_active_close(close):
    if not close:
        return False
    if close.draft.state == "LOCKED":
        return True
    ev = close.approval_evidence if isinstance(close.approval_evidence, dict) else {}
    return (
        close.draft.state == "CALCULATED"
        and ev.get("mode") == "CALCULATED_SNAPSHOT"
        and close.calculation.revision == close.draft.revision
    )


def _linked_approval_ref(draft):
    if not draft or draft.state != "CALCULATED":
        return ""
    act = (
        PayrollCloseAction.objects.filter(draft=draft, action="APPROVAL_LINK")
        .exclude(evidence_ref="")
        .order_by("-pk")
        .first()
    )
    if (
        not act
        or not PayrollSensitiveAuditLog.objects.filter(
            action="salary_close.approval_link",
            object_type="salary_close_action",
            object_id=str(act.pk),
            detail_json__draft_id=draft.pk,
            detail_json__revision=draft.revision,
            detail_json__terminal__isnull=True,
        ).exists()
    ):
        return ""
    return act.evidence_ref


def _terminal_approval_links(draft_id):
    # 仅登记单号的 APPROVAL_LINK 没有 terminal，更正审批则属于 REOPEN。
    return PayrollSensitiveAuditLog.objects.filter(
        action="salary_close.approval_link",
        object_type="salary_close_action",
        detail_json__draft_id=draft_id,
        detail_json__terminal__isnull=False,
    )


def _archived_approval_refs(closes: list[PayrollCloseVersion]) -> dict[int, str]:
    """同一工资月的归档单号。试算快照固化后，终审凭据只追加在对应操作的审计中。"""
    archived = {}
    snapshots = set()
    for close in closes:
        evidence = close.approval_evidence
        if isinstance(evidence, dict) and evidence.get("mode") == "CALCULATED_SNAPSHOT":
            snapshots.add((close.pk, close.digest))
        else:
            archived[close.pk] = close.approval_ref
    if snapshots:
        links = _terminal_approval_links(closes[0].draft_id).values_list(
            "detail_json__reference",
            "detail_json__terminal__digest",
            "detail_json__terminal__instance",
        )
        for close_id, digest, ref in links:
            if (close_id, digest) in snapshots:
                archived[close_id] = ref
    return archived


def calculated_salary_snapshot(month):
    start = draft_month(month)
    draft = MonthlyPayrollDraft.objects.filter(cycle__month=start).first()
    if not draft or draft.state != "CALCULATED":
        return None
    last_close = (
        PayrollCloseVersion.objects.filter(draft=draft)
        .select_related("draft", "calculation")
        .order_by("-version")
        .first()
    )
    if is_active_close(last_close):
        row = last_close.calculation
    else:
        row = (
            PayrollCalculation.objects.filter(
                draft=draft, version=_version(draft), revision=draft.revision
            )
            .order_by("-pk")
            .first()
        )
    return (
        {
            **row.snapshot,
            "id": row.pk,
            "month": start.strftime("%Y-%m"),
            "version": row.version,
            "revision": row.revision,
            "digest": row.digest,
            "created_at": row.created_at,
        }
        if row
        else None
    )


def locked_salary_snapshot(month, *, version=None, current_only=True):
    start = draft_month(month)
    qs = PayrollCloseVersion.objects.filter(month=start).select_related("draft", "calculation")
    last = qs.order_by("-version").first()
    if (
        not last
        or current_only
        and (not is_active_close(last) or version not in (None, last.version))
    ):
        return None
    close = last if version in (None, last.version) else qs.filter(version=version).first()
    if not close:
        return None
    archived_refs = _archived_approval_refs([close])
    return {
        "id": close.pk,
        "archived": close.pk in archived_refs,
        "month": start.strftime("%Y-%m"),
        "version": close.version,
        "digest": close.digest,
        "revision": close.calculation.revision,
        "reason": close.reason,
        "approval_ref": archived_refs.get(close.pk, close.approval_ref),
        "locked_at": close.locked_at,
        "totals": close.totals,
        "rows": list(close.salary_rows.order_by("person_id").values_list("snapshot", flat=True)),
    }


@sensitive_variables()
def locked_export_identities(actor, close_id, person_ids, *, entity_id, historical=False):
    from .filing_access import require_entity
    from .payslip_settlement import validate_card

    require_entity(actor, EXPORT, entity_id)
    close = (
        PayrollCloseVersion.objects.select_related("draft", "calculation")
        .filter(pk=close_id)
        .first()
    )
    if (
        close is None
        or close.pk not in _archived_approval_refs([close])
        or not historical
        and (
            not is_active_close(close)
            or PayrollCloseVersion.objects.filter(
                month=close.month, version__gt=close.version
            ).exists()
        )
    ):
        raise HttpError(409, "只能导出当前有效归档或明确选择的历史归档")
    ids = set(person_ids)
    rows = list(close.salary_rows.filter(person_id__in=ids))
    if set(r.person_id for r in rows) != ids:
        raise HttpError(404, "导出范围与已核对的工资记录不符")
    result = {}
    for row in rows:
        parts = row.snapshot["settlement_allocations"]["BANK"]
        if len(parts) != 1 or parts[0]["entity_id"] != entity_id:
            raise HttpError(409, "发薪人员与所选主体不一致")
        card = thaw_identity(row)["bank_number"]
        if not validate_card(card, row.snapshot["bank_last4"]):
            raise HttpError(409, f"人员 #{row.person_id} 的归档发薪卡不完整")
        result[row.person_id] = {"bank_number": card}
    return result


def close_dashboard(actor, *, month):
    require_payroll_permission(actor, PERM_MONTHLY_SALARY_TRIAL)
    start = draft_month(month)
    d = MonthlyPayrollDraft.objects.filter(cycle__month=start).first()
    latest = list(
        PayrollCloseVersion.objects.filter(month=start)
        .select_related("draft", "calculation")
        .order_by("-version")
    )
    active_close = latest[0] if latest and is_active_close(latest[0]) else None
    next_version = _version(d) if d else 1
    calc = None
    if d and d.state == "CALCULATED":
        if active_close:
            calc = {"id": active_close.calculation_id, "digest": active_close.digest}
        else:
            calc = (
                PayrollCalculation.objects.filter(
                    draft=d, version=next_version, revision=d.revision
                )
                .order_by("-pk")
                .values("id", "digest")
                .first()
            )
    from .close_notices import close_notice_status

    archived_refs = _archived_approval_refs(latest)
    active_ref = archived_refs.get(active_close.pk) if active_close else None
    linked_ref = active_ref or _linked_approval_ref(d)
    if not linked_ref and active_close:
        ev = (
            active_close.approval_evidence
            if isinstance(active_close.approval_evidence, dict)
            else {}
        )
        if ev.get("mode") != "CALCULATED_SNAPSHOT":
            linked_ref = active_close.approval_ref
        elif isinstance(ev.get("linked_approval_ref"), str):
            linked_ref = ev["linked_approval_ref"]
    return {
        "notices": close_notice_status(actor, start),
        "month": start.strftime("%Y-%m"),
        "state": d.state if d else "COLLECTING",
        "revision": d.revision if d else 0,
        "next_version": next_version,
        "active_close_id": active_close.pk if active_close else None,
        "active_version": active_close.version if active_close else None,
        "linked_approval_ref": linked_ref,
        "calculation_id": calc["id"] if calc else None,
        "digest": calc["digest"] if calc else None,
        "history": [
            {
                "id": c.pk,
                "version": c.version,
                "digest": c.digest,
                "locked_at": c.locked_at,
                "approval_ref": archived_refs.get(c.pk, c.approval_ref),
                "mode": "ARCHIVED" if c.pk in archived_refs else "CALCULATED_SNAPSHOT",
            }
            for c in latest
        ],
    }


@sensitive_variables()
def _assemble(draft, *, lock=False):
    if lock:
        from .coverage_common import lock_domain

        # 先持有工资月锁，再与回执办理共享保障锁，防止核对后、锁账提交前新增应缴项。
        lock_domain()
    from .payslip_settlement import validate_card

    start = draft.cycle.month
    mt = start.strftime("%Y-%m")
    cycle, versions, people, end = _month_queries(start)
    claimed, complete = published_people(start)
    if not cycle or not complete:
        raise HttpError(409, "考勤或其他算薪数据不全，请补齐后重新核对")
    roster = list(people.order_by("pk"))
    ids = [p.pk for p in roster]
    if not ids or claimed - set(ids):
        raise HttpError(409, "核算名单为空或来源人员未唯一关联")
    if len(ids) > 20000:
        raise HttpError(422, "归档人数超过经验证的单批容量")
    details = freeze_source_details(start, ids)
    hrdata = hr.payroll_closing_people(ids, as_of=end, lock=lock)
    q = PayrollPersonIdentity.objects.filter(person_id__in=ids).order_by("person_id")
    q = q.select_for_update() if lock else q
    docs = {d.person_id: d for d in q}
    digests = [d.id_number_digest for d in docs.values()]
    if len(set(digests)) != len(digests):
        raise HttpError(409, "本月核算名单中存在重复证件，须先核对归属")
    ctx = prepare_entity_context(start, ids, lock=lock)
    aux = auxiliary_inputs(start, ids, lock=lock)
    from .close_periods import period_evidence

    fee_periods = period_evidence(start, ids)
    rows = []
    private = {}
    totals = {k: Decimal(0) for k in ("AU", "AS", "BA", "BB")}
    people_by_id = {p.pk: p for p in roster}
    for offset in range(0, len(roster), 100):
        for item in _build_trial_rows(
            cycle, versions, roster[offset : offset + 100], start, end, offset=offset
        ):
            pid = item["person_id"]
            p = people_by_id[pid]
            info = hrdata.get(pid)
            identity = docs.get(pid)
            cols = dict(item["columns"])
            if (
                not info
                or not identity
                or not info["employee_no"]
                or not info["account_id"]
                or not (info["bank_name"] or "").strip()
                or not validate_card(info["bank_number"], info["bank_last4"])
                or info["employee_no"] != item["employee_no"]
                or info["name"] != item["name"]
            ):
                raise HttpError(409, f"人员 #{pid} 身份、员工编号或已核发薪卡不完整")
            document = decrypt_id_number(identity)
            if (
                not ID_CARD_PATTERN.fullmatch(document)
                or id_number_digest_for_lookup(document) != identity.id_number_digest
                or mask_id_number(document) != identity.id_number_masked
            ):
                raise HttpError(409, f"人员 #{pid} 的证件依据无法核验")
            if item["missing_columns"] or any(
                cols[k] is None for k in ("N", "Q", "AU", "AS", "BA", "BB")
            ):
                raise HttpError(409, f"人员 #{pid} 的工资资料仍有缺项，请补齐后重新核对")
            if Decimal(cols["BB"]) < 0 or Decimal(cols["AU"]) - Decimal(cols["AS"]) - Decimal(
                cols["BA"]
            ) != Decimal(cols["BB"]):
                raise HttpError(409, "有员工实发工资为负或金额核对不一致")
            fee_months = {**fee_periods[pid], "social": item["source_refs"]["social_fee_month"]}
            if "tax_fee_month" in item["source_refs"]:
                fee_months["tax"] = item["source_refs"]["tax_fee_month"]
            if "fund_fee_month" in item["source_refs"]:
                fee_months["fund"] = item["source_refs"]["fund_fee_month"]
            splits = allocations(item, p, start, ctx)
            bank = splits["BANK"]
            if len(bank) != 1 or Decimal(bank[0]["columns"]["BB"]) != Decimal(cols["BB"]):
                raise HttpError(409, f"人员 #{pid} 的发薪主体不唯一或金额与实发不一致")
            tax = splits["TAX"]
            bank_label = (info["bank_name"] or "").strip()
            branch_label = (info["branch_name"] or "").strip()
            if bank_label and branch_label and not branch_label.startswith(bank_label):
                full_bank_name = f"{bank_label}{branch_label}"
            else:
                full_bank_name = branch_label or bank_label or None
            cols.update(
                A=cols["A"] or ("已离职" if info["employment_status"] == "LEFT" else None),
                D=info["recruitment_number"],
                H=info["department"],
                I=info["position"],
                K=info["contract_start"],
                F=bank[0]["entity_name"],
                J=cols.get("J") or (tax[0]["tax_type"] if len(tax) == 1 else "分段报税"),
                BC="****" + info["bank_last4"],
                BD=full_bank_name,
                BE=identity.id_number_masked,
                BF=None,
            )
            costs, payables = cost_and_claim(item, p, start, aux, lock=lock)
            rule = ctx[0]["cost_basis"]
            wage = "net" if rule == "NET_PLUS_EMPLOYER" else "taxable"
            amt = sum(
                (
                    sum(
                        Decimal(f[k])
                        for k in (wage, "employer_social", "employer_fund", "company_borne")
                    )
                    for f in costs
                ),
                Decimal(0),
            )
            rows.append(
                {
                    "person_id": pid,
                    "employee_no": item["employee_no"],
                    "name": item["name"],
                    "department": cols["H"] or "",
                    "employment_status": info["employment_status"] or "",
                    "work_location": info["work_location"],
                    "entity_id": bank[0]["entity_id"],
                    "entity_name": cols["F"],
                    "tax_entity_id": tax[0]["entity_id"] if len(tax) == 1 else None,
                    "tax_entity_name": tax[0]["entity_name"] if len(tax) == 1 else None,
                    "columns": cols,
                    "bank_last4": info["bank_last4"],
                    "bank_name": info["bank_name"],
                    "branch_name": info["branch_name"],
                    "document_masked": identity.id_number_masked,
                    "source_refs": item["source_refs"],
                    "source_details": details[pid],
                    "profile_versions": item["profile_versions"],
                    "settlement_allocations": splits,
                    "fee_months": fee_months,
                    "cost_basis": rule,
                    "approved_cost": format(amt, ".2f"),
                    "cost_allocations": costs,
                    "training_payable_ids": payables,
                    "company_borne_breakdown": item.get("company_borne_breakdown", {}),
                    "company_borne_social": item.get("company_borne_social", "0.00"),
                    "identity_fingerprint": identity_fingerprint(
                        info["account_id"], info["bank_number"], document, info["phone"]
                    ),
                }
            )
            private[pid] = (info["bank_number"], document, info["phone"])
            for k in totals:
                totals[k] += Decimal(cols[k])
    from .close_notice_preflight import require_reconciled_benefits

    require_reconciled_benefits(start, rows)
    if totals["AU"] - totals["AS"] - totals["BA"] != totals["BB"]:
        raise HttpError(409, "全月工资金额核对不一致")
    snapshot = {
        "month": mt,
        "cycle_version": cycle.version,
        "revision": draft.revision,
        "policy_digest": fingerprint(ctx[0]),
        "rows": rows,
        "totals": {k: format(v, ".2f") for k, v in totals.items()},
    }
    return snapshot, private


@transaction.atomic
@source_read_scope()
def prepare_salary(actor, *, month, expected_revision, idempotency_key):
    user = require_payroll_permission(actor, PREPARE)
    start = draft_month(month)
    key = _key(idempotency_key)
    args = [expected_revision]
    old, req = _prior(user, key, "PREPARE", start, args)
    if old:
        return _receipt(old)
    draft = writable_draft(start)
    old, _ = _prior(user, key, "PREPARE", start, args)
    if old:
        return _receipt(old)
    _exact_revision(draft, expected_revision)
    last_close = (
        PayrollCloseVersion.objects.filter(draft=draft)
        .select_related("draft", "calculation")
        .order_by("-version")
        .first()
    )
    snap, _ = _assemble(draft, lock=True)
    # 旧试算曾提前冻结快照。没有终审凭据时必须重新核对，不能再复用为有效归档。
    if (
        is_active_close(last_close)
        and last_close.pk in _archived_approval_refs([last_close])
        and fingerprint([start.isoformat(), last_close.version, snap]) == last_close.digest
    ):
        return _record(user, key, "PREPARE", draft, req, last_close.calculation_id)
    version = _version(draft)
    if is_active_close(last_close):
        draft.revision += 1
        snap["revision"] = draft.revision
    digest = fingerprint([start.isoformat(), version, snap])
    previous = (
        draft.calculations.filter(version=version, revision=draft.revision).order_by("-pk").first()
    )
    if previous and previous.digest == digest:
        calc = previous
    else:
        if previous:
            # 外部依据也能变化，而不经手工草稿写入。即使 A→B→A 也不能重新激活 A 的旧终审。
            draft.revision += 1
            snap["revision"] = draft.revision
            digest = fingerprint([start.isoformat(), version, snap])
        calc = PayrollCalculation.objects.create(
            draft=draft,
            version=version,
            revision=draft.revision,
            digest=digest,
            snapshot=snap,
            actor=user,
        )
    draft.state = "CALCULATED"
    draft.save(update_fields=("state", "revision"))
    return _record(user, key, "PREPARE", draft, req, calc.pk)


def _verify(actor, month, calc, approval_ref, correction=False):
    from django.core import signing

    evidence = integration.read_payroll_terminal_approval(
        approval_ref, month=month, digest=calc.digest, correction=correction
    )
    # 五分钟内的服务端凭证只在本次执行调用栈内传递；公开 HTTP/CLI DTO 不接收它。
    return signing.dumps(
        {"actor": actor.pk, "calc": calc.pk, "correction": correction, "evidence": evidence},
        salt="payroll:terminal:v1",
    )


def _correction_cutoff(close):
    evidence = close.approval_evidence
    if not isinstance(evidence, dict) or evidence.get("mode") != "CALCULATED_SNAPSHOT":
        # 直接锁账的历史版本在终审通过后才创建。
        return close.locked_at

    # 先出快照再绑定终审时，locked_at 只是出快照时间。以本版的飞书终审和 ERP 锁账操作为准。
    action = (
        PayrollCloseAction.objects.filter(
            draft_id=close.draft_id, action="APPROVAL_LINK", reference=close.pk
        )
        .order_by("-pk")
        .first()
    )
    if not action:
        raise HttpError(409, "无法核对原版工资锁账依据")
    terminal_time = (
        _terminal_approval_links(close.draft_id)
        .filter(
            object_id=str(action.pk),
            detail_json__reference=close.pk,
            detail_json__terminal__instance=action.evidence_ref,
            detail_json__terminal__digest=close.digest,
            detail_json__terminal__month=close.month.strftime("%Y-%m"),
        )
        .values_list("detail_json__terminal__approved_at", flat=True)
        .first()
    )
    try:
        approved_at = datetime.fromisoformat(terminal_time)
    except (TypeError, ValueError):
        raise HttpError(409, "无法核对原版工资终审时间") from None
    if approved_at.tzinfo is None:
        raise HttpError(409, "无法核对原版工资终审时间")
    return max(close.locked_at, approved_at, action.created_at)


def _evidence(token, user, calc, ref, correction):
    from django.core import signing

    try:
        proof = signing.loads(token, salt="payroll:terminal:v1", max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "终审核验凭证已失效") from None
    ev = proof.get("evidence", {})
    if (
        proof.get("actor"),
        proof.get("calc"),
        proof.get("correction"),
        ev.get("instance"),
        ev.get("digest"),
        ev.get("month"),
    ) != (user.pk, calc.pk, correction, ref, calc.digest, calc.draft.cycle.month.strftime("%Y-%m")):
        raise HttpError(409, "终审证据与工资版本不一致")
    if (ev.get("definition"), ev.get("app_id"), ev.get("tenant")) != (
        settings.PAYROLL_CLOSE_CONFIG["approval"].get(
            "correction_code" if correction else "definition_code"
        ),
        settings.PAYROLL_CLOSE_CONFIG["approval"].get("app_id"),
        settings.PAYROLL_CLOSE_CONFIG["approval"].get("tenant_key"),
    ):
        raise HttpError(409, "终审应用或模板的核准配置已经变化")
    approved_at = datetime.fromisoformat(ev["approved_at"])
    earliest = _correction_cutoff(calc.payrollcloseversion) if correction else calc.created_at
    # 飞书时间精度是毫秒，与本地同一毫秒内固化视为相同时间。
    if int(approved_at.timestamp() * 1000) < int(earliest.timestamp() * 1000):
        raise HttpError(409, "审批早于所关联的固化或锁账版本")
    return ev


def _create_close_version(
    draft,
    calc,
    snap,
    private,
    *,
    user,
    approval_ref,
    approval_evidence,
    reason,
):
    start = draft.cycle.month
    try:
        with transaction.atomic():
            close = PayrollCloseVersion.objects.create(
                draft=draft,
                calculation=calc,
                month=start,
                version=calc.version,
                digest=calc.digest,
                approval_ref=approval_ref,
                approval_evidence=approval_evidence,
                reason=reason,
                totals=snap["totals"],
                locked_by=user,
            )
    except IntegrityError:
        raise HttpError(409, "审批或快照归档版本已被占用") from None
    rows = []
    costs = []
    for entry in snap["rows"]:
        pid = entry["person_id"]
        key_version, cipher = freeze_identity(*private[pid])
        rows.append(
            PayrollCloseRow(
                close=close,
                person_id=pid,
                snapshot=entry,
                identity_ciphertext=cipher,
                key_version=key_version,
            )
        )
    PayrollCloseRow.objects.bulk_create(rows, batch_size=200)
    is_snapshot = (
        isinstance(close.approval_evidence, dict)
        and close.approval_evidence.get("mode") == "CALCULATED_SNAPSHOT"
    )
    if not is_snapshot:
        reserve_source_details(close, rows)
    from ..models import PayrollCompanyBorneSocial, PayrollSocialOverdueCompanyExpense

    for r in rows:
        borne_amount = Decimal(r.snapshot["company_borne_social"])
        if borne_amount > 0:
            social_fee_month = draft_month(r.snapshot["source_refs"]["social_fee_month"])
            PayrollCompanyBorneSocial.objects.create(
                row=r,
                fee_month=social_fee_month,
                breakdown=r.snapshot["company_borne_breakdown"],
                amount=r.snapshot["company_borne_social"],
            )
            if not is_snapshot and r.snapshot.get("entity_id"):
                existing_overdue = PayrollSocialOverdueCompanyExpense.objects.filter(
                    payroll_entity_id=r.snapshot["entity_id"],
                    fee_month=social_fee_month,
                    person_id=r.person_id,
                ).first()
                if existing_overdue is None:
                    PayrollSocialOverdueCompanyExpense.objects.create(
                        payroll_entity_id=r.snapshot["entity_id"],
                        fee_month=social_fee_month,
                        person_id=r.person_id,
                        source_type=PayrollSocialOverdueCompanyExpense.SourceType.PAYROLL_NEGATIVE_GUARD,
                        employee_no_snapshot=r.snapshot.get("employee_no", ""),
                        person_name_snapshot=r.snapshot.get("name", ""),
                        personal_amount=borne_amount,
                        company_amount=Decimal("0.00"),
                        total_amount=borne_amount,
                        reason_note=f"月度算薪归档 V{close.version} 离职逾期个人社保差额转公司承担",
                        updated_by=close.locked_by,
                    )
                elif (
                    existing_overdue.source_type
                    == PayrollSocialOverdueCompanyExpense.SourceType.PAYROLL_NEGATIVE_GUARD
                ):
                    existing_overdue.personal_amount = borne_amount
                    existing_overdue.total_amount = borne_amount + existing_overdue.company_amount
                    existing_overdue.reason_note = (
                        f"月度算薪归档 V{close.version} 离职逾期个人社保差额转公司承担"
                    )
                    existing_overdue.updated_by = close.locked_by
                    existing_overdue.save(
                        update_fields=[
                            "personal_amount",
                            "total_amount",
                            "reason_note",
                            "updated_by",
                            "updated_at",
                        ]
                    )
    reserve_training(close, rows)
    for r in rows:
        for f in r.snapshot["cost_allocations"]:
            costs.append(PayrollApprovedCost(row=r, **f))
    PayrollApprovedCost.objects.bulk_create(costs, batch_size=500)
    draft.state = "LOCKED"
    draft.revision += 1
    draft.save(update_fields=("state", "revision"))
    from .. import services

    services.payslips.open_generation(close.pk)
    return close


def _resolve_correction_reason(draft, version, explicit_reason=""):
    if isinstance(explicit_reason, str) and explicit_reason.strip():
        return explicit_reason.strip()
    if version <= 1:
        return ""
    act = (
        PayrollCloseAction.objects.filter(draft=draft, action__in=("REOPEN", "APPROVAL_LINK"))
        .exclude(reason="")
        .order_by("-pk")
        .first()
    )
    return act.reason if act else "试算核对更正重算"


def _callback_enabled():
    approval = settings.PAYROLL_CLOSE_CONFIG.get("approval") or {}
    if not isinstance(approval, dict) or not isinstance(
        approval.get("callback_enabled", False), bool
    ):
        raise HttpError(503, "薪资终审回执模式配置无效")
    return approval.get("callback_enabled", False)


@sensitive_variables()
def materialize_calculated_close(
    actor, *, month, entity_id, calculation_id, approval_ref, reason=""
):
    """无回调时仅限财务确认发薪。先验飞书终审，再锁定并核对同一试算批次。"""
    from .filing_access import require_entity
    from .payslip_settlement import bank_selection

    user = require_entity(actor, EXPORT, entity_id)
    start = draft_month(month)
    if _callback_enabled():
        raise HttpError(409, "请等待飞书终审回执完成归档")
    calc = (
        PayrollCalculation.objects.filter(
            pk=calculation_id,
            draft__cycle__month=start,
        )
        .select_related("draft__cycle")
        .first()
    )
    if not calc or not approval_ref or not approval_ref.strip():
        raise HttpError(409, "请提供当前试算批次和飞书终审单号")
    ref = approval_ref.strip()
    existing = PayrollCloseVersion.objects.filter(calculation=calc, approval_ref=ref).first()
    if existing and existing.pk in _archived_approval_refs([existing]):
        return existing.pk
    bank_selection({**calc.snapshot, "id": calc.pk, "version": calc.version}, entity_id)
    proof = _verify(user, month, calc, ref)
    with transaction.atomic(), source_read_scope():
        from ..models import PayrollAttendanceCycle

        cycle = (
            PayrollAttendanceCycle.objects.select_for_update()
            .filter(month=start, status="SEALED", sealed_at__isnull=False)
            .first()
        )
        if not cycle:
            raise HttpError(409, "本月考勤尚未封口，不能生成正式工资记录")
        require_entity(user, EXPORT, entity_id)
        existing = (
            PayrollCloseVersion.objects.select_for_update()
            .select_related("draft", "calculation")
            .filter(month=start)
            .order_by("-version")
            .first()
        )
        if is_active_close(existing):
            if (
                existing.calculation_id == calculation_id
                and existing.approval_ref == ref
                and existing.pk in _archived_approval_refs([existing])
            ):
                return existing.pk
            if existing.pk not in _archived_approval_refs([existing]):
                raise HttpError(409, "旧试算缺少终审依据，请重新执行月薪核对")
            raise HttpError(409, "归档版本已变化，请刷新")
        draft = writable_draft(start)
        if (
            draft.state != "CALCULATED"
            or draft.revision != calc.revision
            or calc.version != _version(draft)
            or draft.calculations.order_by("-pk").values_list("pk", flat=True).first() != calc.pk
        ):
            raise HttpError(409, "当前试算结果已过期，请重新执行算薪核对")
        linked_ref = _linked_approval_ref(draft)
        if linked_ref and linked_ref != ref:
            raise HttpError(409, "终审单号与当前试算关联的审批不一致")
        evidence = _evidence(proof, user, calc, ref, False)
        snap, private = _assemble(draft, lock=True)
        if fingerprint([start.isoformat(), calc.version, snap]) != calc.digest:
            raise HttpError(409, "来源或核算依据已变化，请先重新执行算薪核对")
        close = _create_close_version(
            draft,
            calc,
            snap,
            private,
            user=user,
            approval_ref=ref,
            approval_evidence=evidence,
            reason=_resolve_correction_reason(draft, calc.version, reason),
        )
        record_payroll_sensitive_audit(
            actor=user,
            action="salary_close.snapshot_materialized",
            object_type="PayrollCloseVersion",
            object_id=close.pk,
            detail={
                "draft_id": draft.pk,
                "version": close.version,
                "revision": draft.revision,
                "terminal": evidence,
            },
        )
        return close.pk


def sync_salary_approval(approval_ref, *, event_id):
    """只跟进当前试算已关联的审批单。每次回执都以飞书详情为准。"""
    if not _callback_enabled():
        return False
    link = (
        PayrollCloseAction.objects.filter(
            action="APPROVAL_LINK",
            evidence_ref=approval_ref,
            draft__state="CALCULATED",
        )
        .select_related("draft__cycle", "actor")
        .order_by("-pk")
        .first()
    )
    if not link or _linked_approval_ref(link.draft) != approval_ref:
        return False
    bind_salary_approval(
        link.actor,
        month=link.draft.cycle.month.strftime("%Y-%m"),
        expected_revision=link.draft.revision,
        approval_ref=approval_ref,
        reason=link.reason,
        idempotency_key=uuid5(NAMESPACE_URL, f"mmos:salary-approval-event:{event_id}"),
        _event_id=event_id,
    )
    return True


@sensitive_variables()
def bind_salary_approval(
    actor,
    *,
    month,
    expected_revision,
    approval_ref,
    idempotency_key,
    reason="",
    _event_id=None,
):
    """关联飞书审批单号；若飞书终审已通过则自动完成版本归档与四项联动，未终审或未配置时登记单号不阻断调整。"""
    user = require_any_payroll_permission(actor, PREPARE, LOCK)
    start = draft_month(month)
    mt = start.strftime("%Y-%m")
    key = _key(idempotency_key)
    clean_reason = reason.strip() if isinstance(reason, str) else ""
    args = [expected_revision, approval_ref, clean_reason]
    old, req = _prior(user, key, "APPROVAL_LINK", start, args)
    if old:
        return _receipt(old)
    draft_probe = MonthlyPayrollDraft.objects.filter(cycle__month=start).first()
    if not draft_probe or draft_probe.state != "CALCULATED":
        raise HttpError(409, "请先核对本月工资，确认各项金额一致后再关联飞书审批单")
    calc = (
        PayrollCalculation.objects.filter(draft=draft_probe, revision=draft_probe.revision)
        .order_by("-pk")
        .first()
    )
    if not calc:
        raise HttpError(409, "未找到对应的试算结果，请先执行算薪核对")
    proof = None
    approval_cfg = settings.PAYROLL_CLOSE_CONFIG.get("approval")
    if _callback_enabled() and isinstance(approval_cfg, dict) and approval_cfg.get("app_id"):
        try:
            proof = _verify(user, mt, calc, approval_ref)
        except HttpError as exc:
            if _event_id is not None or exc.status_code != 409 or "未终审" not in str(exc.message):
                raise
            proof = None
    with transaction.atomic(), source_read_scope():
        from ..models import PayrollAttendanceCycle

        PayrollAttendanceCycle.objects.select_for_update().get(pk=draft_probe.cycle_id)
        old, _ = _prior(user, key, "APPROVAL_LINK", start, args)
        if old:
            return _receipt(old)
        draft = writable_draft(start)
        require_any_payroll_permission(user, PREPARE, LOCK)
        _exact_revision(draft, expected_revision)
        if _event_id is not None and (not proof or _linked_approval_ref(draft) != approval_ref):
            raise HttpError(409, "终审批次与当前关联单号不符")
        if draft.state != "CALCULATED":
            raise HttpError(409, "试算状态已变更，请重新执行算薪核对")
        latest_close = (
            draft.closed_versions.select_for_update()
            .select_related("draft", "calculation")
            .order_by("-version")
            .first()
        )
        if is_active_close(latest_close):
            calc = latest_close.calculation
        else:
            calc = (
                draft.calculations.filter(version=_version(draft), revision=draft.revision)
                .order_by("-pk")
                .first()
            )
            if not calc:
                raise HttpError(409, "试算已变更，请先重新执行算薪核对")
        snap, private = _assemble(draft, lock=True)
        if fingerprint([start.isoformat(), calc.version, snap]) != calc.digest:
            raise HttpError(409, "来源或核算依据已变化，请先重新执行算薪核对")
        if proof:
            require_payroll_permission(user, LOCK)
            if settings.PAYROLL_CLOSE_CONFIG.get("lock_user_ids") is not None:
                _allow_operator(user)
            ev = _evidence(proof, user, calc, approval_ref, False)
            if _event_id:
                ev["event_id"] = _event_id
            if is_active_close(latest_close):
                if (
                    PayrollCloseVersion.objects.filter(approval_ref=approval_ref)
                    .exclude(pk=latest_close.pk)
                    .exists()
                ):
                    raise HttpError(409, "审批单已绑定其他归档版本")
                reserve_source_details(
                    latest_close,
                    list(PayrollCloseRow.objects.filter(close=latest_close).order_by("pk")),
                )
                draft.state = "LOCKED"
                draft.revision += 1
                draft.save(update_fields=("state", "revision"))
                result = _record(
                    user,
                    key,
                    "APPROVAL_LINK",
                    draft,
                    req,
                    latest_close.pk,
                    reason=clean_reason,
                    evidence=approval_ref,
                    terminal=ev,
                )
                from .. import services

                services.payslips.open_generation(latest_close.pk)
                return result
            if PayrollCloseVersion.objects.filter(approval_ref=approval_ref).exists():
                raise HttpError(409, "审批单已绑定其他归档版本")
            close = _create_close_version(
                draft,
                calc,
                snap,
                private,
                user=user,
                approval_ref=approval_ref,
                approval_evidence=ev,
                reason=_resolve_correction_reason(draft, calc.version, clean_reason),
            )
            return _record(
                user,
                key,
                "APPROVAL_LINK",
                draft,
                req,
                close.pk,
                reason=clean_reason,
                evidence=approval_ref,
                terminal=ev,
            )
        if (
            PayrollCloseVersion.objects.filter(approval_ref=approval_ref)
            .exclude(draft=draft)
            .exists()
        ):
            raise HttpError(409, "审批单已绑定其他工资月归档版本")
        ref_id = latest_close.pk if is_active_close(latest_close) else calc.pk
        return _record(
            user,
            key,
            "APPROVAL_LINK",
            draft,
            req,
            ref_id,
            reason=clean_reason,
            evidence=approval_ref,
        )


@sensitive_variables()
def close_salary_month(
    actor,
    *,
    month,
    expected_revision,
    calculation_id,
    digest,
    approval_ref,
    idempotency_key,
    _proof=None,
):
    user = require_payroll_permission(actor, LOCK)
    _allow_operator(user)
    start = draft_month(month)
    mt = start.strftime("%Y-%m")
    key = _key(idempotency_key)
    args = [expected_revision, calculation_id, digest, approval_ref]
    old, req = _prior(user, key, "LOCK", start, args)
    if old:
        return _receipt(old)
    calc = (
        PayrollCalculation.objects.select_related("draft__cycle")
        .filter(pk=calculation_id, draft__cycle__month=start, digest=digest)
        .first()
    )
    if not calc:
        raise HttpError(409, "没有对应的试算版本")
    proof = _proof or _verify(user, mt, calc, approval_ref)
    with transaction.atomic(), source_read_scope():
        from ..models import PayrollAttendanceCycle

        PayrollAttendanceCycle.objects.select_for_update().get(pk=calc.draft.cycle_id)
        old, _ = _prior(user, key, "LOCK", start, args)
        if old:
            return _receipt(old)
        draft = writable_draft(start)
        require_payroll_permission(user, LOCK)
        _allow_operator(user)
        _exact_revision(draft, expected_revision)
        if (
            draft.state != "CALCULATED"
            or calc.revision != draft.revision
            or calc.version != _version(draft)
            or draft.calculations.order_by("-pk").values_list("pk", flat=True).first() != calc.pk
        ):
            raise HttpError(409, "试算已变更，须重新固化和审批")
        ev = _evidence(proof, user, calc, approval_ref, False)
        snap, private = _assemble(draft, lock=True)
        if fingerprint([start.isoformat(), calc.version, snap]) != calc.digest:
            raise HttpError(409, "来源或核算依据已变化，须重算并重新审批")
        if PayrollCloseVersion.objects.filter(approval_ref=approval_ref).exists():
            raise HttpError(409, "审批单已绑定其他锁账版本")
        prior = draft.closed_versions.select_for_update().order_by("-version").first()
        reason = ""
        if prior:
            reopened = (
                PayrollCloseAction.objects.filter(draft=draft, action="REOPEN", reference=prior.pk)
                .order_by("-pk")
                .first()
            )
            if not reopened and not (
                isinstance(prior.approval_evidence, dict)
                and prior.approval_evidence.get("mode") == "CALCULATED_SNAPSHOT"
            ):
                raise HttpError(409, "没有可核对的反锁依据")
            reason = (
                reopened.reason if reopened else _resolve_correction_reason(draft, calc.version)
            )
        close = _create_close_version(
            draft,
            calc,
            snap,
            private,
            user=user,
            approval_ref=approval_ref,
            approval_evidence=ev,
            reason=reason,
        )
        return _record(user, key, "LOCK", draft, req, close.pk, evidence=approval_ref)


def reopen_salary_month(
    actor, *, month, expected_revision, version, reason, approval_ref, idempotency_key, _proof=None
):
    user = require_payroll_permission(actor, REOPEN)
    start = draft_month(month)
    key = _key(idempotency_key)
    reason = reason.strip()
    if not reason or len(reason) > 500 or not approval_ref:
        raise HttpError(422, "反锁必须有原因及更正审批依据")
    args = [expected_revision, version, reason, approval_ref]
    old, req = _prior(user, key, "REOPEN", start, args)
    if old:
        return _receipt(old)
    close = (
        PayrollCloseVersion.objects.select_related("calculation__draft__cycle")
        .filter(month=start, version=version)
        .first()
    )
    if not close:
        raise HttpError(404, "归档版本不存在")
    proof = _proof or _verify(user, start.strftime("%Y-%m"), close.calculation, approval_ref, True)
    with transaction.atomic():
        from ..models import PayrollAttendanceCycle

        PayrollAttendanceCycle.objects.select_for_update().get(pk=close.calculation.draft.cycle_id)
        draft = MonthlyPayrollDraft.objects.select_for_update().get(pk=close.draft_id)
        PayrollCloseVersion.objects.select_for_update().get(pk=close.pk)
        require_payroll_permission(user, REOPEN)
        old, _ = _prior(user, key, "REOPEN", start, args)
        if old:
            return _receipt(old)
        _exact_revision(draft, expected_revision)
        if (
            draft.state != "LOCKED"
            or close.version != _version(draft) - 1
            or PayrollCloseAction.objects.filter(
                action="REOPEN", evidence_ref=approval_ref
            ).exists()
        ):
            raise HttpError(409, "仅可对当前锁账版使用新的更正审批")
        ev = _evidence(proof, user, close.calculation, approval_ref, True)
        from ..models import PayrollTrainingReservation, TrainingSubsidyPayable

        reopened_payables = list(
            PayrollTrainingReservation.objects.select_for_update()
            .filter(row__close__month=close.month)
            .values_list("payable_id", flat=True)
        )
        if reopened_payables:
            PayrollTrainingReservation.objects.filter(row__close__month=close.month).delete()
            TrainingSubsidyPayable.objects.filter(pk__in=reopened_payables).update(
                downstream_locked_at=None
            )
        draft.state = "CALCULATED"
        draft.revision += 1
        draft.save(update_fields=("state", "revision"))
        return _record(
            user,
            key,
            "REOPEN",
            draft,
            req,
            close.pk,
            reason=reason,
            evidence=approval_ref,
            terminal=ev,
        )


@transaction.atomic
def set_tax_waiver(
    actor, *, month, person_id, expected_revision, reason, authority_ref, active, idempotency_key
):
    user = require_payroll_permission(actor, WAIVE)
    start = draft_month(month)
    args = [person_id, expected_revision, reason, authority_ref, active]
    key = _key(idempotency_key)
    old, req = _prior(user, key, "TAX_WAIVER", start, args)
    if old:
        return _receipt(old)
    if not reason.strip() or not authority_ref.strip() or type(active) is not bool:
        raise HttpError(422, "必须明确豁免决定及财务依据")
    draft = writable_draft(start)
    old, _ = _prior(user, key, "TAX_WAIVER", start, args)
    if old:
        return _receipt(old)
    _exact_revision(draft, expected_revision)
    from .filed_tax import active_results
    from .filing_read import confirmed_income

    filing = confirmed_income(start, [person_id]).get(person_id)
    filing_id = filing["version"] if filing else None
    au = taxable_wages_for_people(start, [person_id]).get(person_id)
    if not active:
        previous = (
            PayrollTaxWaiver.objects.filter(draft=draft, person_id=person_id)
            .order_by("-pk")
            .first()
        )
        if not previous or not previous.active:
            raise HttpError(409, "没有生效的个税豁免可撤销")
        au = previous.taxable  # 撤销绝不要求本次 AU 仍等于旧版，亦不动真实税单。
        filing_id = previous.filing_version_id
    elif (
        au is None
        or (
            filing
            and (
                not filing["valid"]
                or sum(p["amount"] for p in filing["parts"]) != au
                or active_results([filing_id])
            )
        )
        or PayrollStatutoryPosting.objects.filter(
            salary_month=start, person_id=person_id, kind="TAX"
        ).exists()
        or PayrollTaxSegmentPosting.objects.filter(salary_month=start, person_id=person_id).exists()
    ):
        raise HttpError(409, "报税工资未核定或已有税单，不能以豁免覆盖")
    w = PayrollTaxWaiver.objects.create(
        draft=draft,
        person_id=person_id,
        taxable=au,
        filing_version_id=filing_id,
        active=active,
        reason=reason.strip(),
        authority_ref=authority_ref.strip(),
        actor=user,
    )
    touch_draft(draft)
    return _record(user, key, "TAX_WAIVER", draft, req, w.pk)
