"""批次的固定异常、跨批占用和授权明细读视图，不向薪资试算暴露暂存行。"""

from collections import defaultdict
from decimal import Context, Decimal

from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import (
    MonthlyPayrollDraft,
    PayrollAttendanceCycle,
    PayrollStatutoryBatch,
    PayrollStatutoryFile,
    PayrollStatutoryPosting,
    PayrollStatutoryRow,
)
from .payroll_access import has_payroll_permission, require_any_payroll_permission
from .statutory_batches_config import month_start, month_text, positive
from .statutory_batches_roster import collect_evidence

MANAGE = "payroll.manage_statutory_imports"
CONFIRM = "payroll.confirm_statutory_imports"


def kind_of(template):
    return "FUND" if template.startswith("FUND_") else "TAX"


def content(batch, *, lock=False):
    files = batch.files.order_by("index")
    rows = (
        PayrollStatutoryRow.objects.filter(file__batch=batch)
        .select_related("file")
        .order_by("file__index", "number")
    )
    if lock:
        files, rows = files.select_for_update(), rows.select_for_update(of=("self",))
    return list(files), list(rows)


def blockers(batch, files, rows):
    """不仅看前端/旧预检状态；当前读取唯一台账。真正的写入竞争另由数据库约束裁决。"""
    existing_files, existing_people = set(), set()
    if batch.status != PayrollStatutoryBatch.Status.CONFIRMED:
        existing_files.update(
            PayrollStatutoryFile.objects.filter(
                claimed=True, fingerprint__in=[f.fingerprint for f in files]
            ).values_list("fingerprint", flat=True)
        )
        existing_people.update(
            PayrollStatutoryPosting.objects.filter(
                Q(fee_month=batch.fee_month) | Q(salary_month=batch.salary_month),
                person_id__in={r.person_id for r in rows if r.person_id},
            ).values_list("person_id", "kind")
        )
    file_errors, row_errors = {}, {}
    groups = defaultdict(list)
    for file in files:
        if file.fingerprint in existing_files:
            file_errors[file.pk] = "file_already_confirmed"
        elif file.issue:
            file_errors[file.pk] = file.issue
    for r in rows:
        kind = kind_of(r.file.template)
        if r.issue:
            row_errors[r.pk] = r.issue
        elif not r.person_id:
            row_errors[r.pk] = "person_not_found"
        elif (
            kind == "TAX"
            and r.reported_tax is None
            or kind == "FUND"
            and (r.reported_personal is None or r.reported_employer is None)
        ):
            row_errors[r.pk] = "invalid_amount"
        if r.person_id:
            key = (r.person_id, kind)
            groups[key].append(r)
            if key in existing_people:
                row_errors[r.pk] = "deduction_already_confirmed"
    for (_, kind), group in groups.items():
        if len(group) > 1:
            for r in group:
                if kind == "FUND" or not r.merge_approved:
                    row_errors.setdefault(
                        r.pk, "duplicate_fund_record" if kind == "FUND" else "multiple_tax_slips"
                    )
    issues = set(batch.issues) | set(file_errors.values()) | set(row_errors.values())
    if not files or not rows:
        issues.add("empty_details")
    return issues, file_errors, row_errors, groups


def stale_issues(batch, evidence):
    issues = set(evidence.issues)
    if evidence.config.fingerprint != batch.config_digest:
        issues.add("configuration_changed")
    if evidence.fingerprint != batch.roster_digest:
        issues.add("roster_or_au_changed")
    return issues


def review_context(batch, evidence, rows, groups, file_errors):
    candidates = {c.person_id: c for c in evidence.roster}
    choices = {pid for r in rows for pid in r.selectable_ids}
    occupied = set(
        PayrollStatutoryPosting.objects.filter(
            Q(fee_month=batch.fee_month) | Q(salary_month=batch.salary_month),
            kind="TAX",
            person_id__in=choices,
        ).values_list("person_id", flat=True)
    )
    mergeable = {
        pid
        for (pid, kind), group in groups.items()
        if kind == "TAX" and len(group) > 1 and all(r.file_id not in file_errors for r in group)
    }
    return candidates, occupied, mergeable


def review_options(row, context, file_errors, errors):
    """明细按钮和写服务共用同一份规则；写服务在锁内重建 context。"""
    if context is None or row.file_id in file_errors:
        return [], []
    candidates, occupied, mergeable = context
    issue = errors.get(row.pk)
    if issue == "ambiguous_person" and row.file.template in ("TAX_B2", "TAX_B3"):
        eligible = [
            pid
            for pid in row.selectable_ids
            if pid in row.candidate_ids
            and pid not in occupied
            and (c := candidates.get(pid))
            and c.tax_scope_verified
            and c.taxable_wage is not None
            and c.taxable_wage == row.reported_wage
        ]
        return (["SELECT_CANDIDATE"] if eligible else []), eligible
    if (
        issue == "multiple_tax_slips"
        and kind_of(row.file.template) == "TAX"
        and row.person_id in mergeable
        and row.reported_tax is not None
    ):
        return ["MERGE_TAX_SLIPS"], []
    return [], []


def summary(batch, file_count, row_count):
    return {
        "id": batch.pk,
        "salary_month": month_text(batch.salary_month),
        "fee_month": month_text(batch.fee_month),
        "entity_id": batch.entity_id,
        "version": batch.version,
        "status": batch.status,
        "file_count": file_count,
        "row_count": row_count,
    }


def amount(value):
    return format(value, ".2f") if value is not None else None


@sensitive_variables()
def batch_detail(user, batch, *, fresh=None):
    files, rows = content(batch)
    issues, file_errors, row_errors, groups = blockers(batch, files, rows)
    context = None
    review = batch.status == PayrollStatutoryBatch.Status.REVIEW
    if review:
        if fresh is None:
            draft = (
                MonthlyPayrollDraft.objects.filter(cycle__month=batch.salary_month)
                .select_related("cycle")
                .first()
            )
            if (
                draft is None
                or draft.cycle.status != PayrollAttendanceCycle.Status.SEALED
                or not draft.cycle.sealed_at
            ):
                issues.add("month_not_sealed")
            elif draft.state == MonthlyPayrollDraft.State.LOCKED:
                issues.add("salary_month_locked")
            else:
                fresh = collect_evidence(draft.cycle, batch.entity_id, batch.fee_month, lock=False)
        if fresh is not None:
            stale = stale_issues(batch, fresh)
            issues.update(stale)
            if not stale and has_payroll_permission(user, MANAGE):
                context = review_context(batch, fresh, rows, groups, file_errors)
    hints = {h.person_id: h for h in batch.hints.all()}
    display = []
    add_amounts = Context(prec=28).add
    totals = dict.fromkeys(("tax", "personal_fund", "employer_fund"))
    for row in rows:
        issue = row_errors.get(row.pk)
        decisions, eligible = review_options(row, context, file_errors, row_errors)
        candidates = [
            {
                "person_id": h.person_id,
                "employee_no": h.employee_no or None,
                "document_tail": h.document_tail or None,
                "taxable_wage": amount(h.taxable_wage),
                "selectable": h.person_id in eligible,
            }
            for pid in row.candidate_ids
            if (h := hints.get(pid)) is not None
        ]
        display.append(
            {
                "id": row.pk,
                "file_index": row.file.index,
                "template": row.file.template,
                "number": row.number,
                "issue": issue,
                "original_issue": row.original_issue or None,
                "person_id": row.person_id,
                "candidates": candidates,
                "allowed_decisions": decisions,
                "sealed": row.sealed,
                "reported_tax": amount(row.reported_tax),
                "reported_personal": amount(row.reported_personal),
                "reported_employer": amount(row.reported_employer),
                "reported_wage": amount(row.reported_wage),
            }
        )
        if issue or row.file_id in file_errors:
            continue
        for key, value in (
            ("tax", row.reported_tax),
            ("personal_fund", row.reported_personal),
            ("employer_fund", row.reported_employer),
        ):
            if value is not None:
                totals[key] = add_amounts(
                    totals[key] or Decimal(0), Decimal(0) if row.sealed else value
                )
    return {
        **summary(batch, len(files), len(rows)),
        "issues": sorted(issues),
        "rows": display,
        "files": [
            {
                "index": f.index,
                "fingerprint": f.fingerprint,
                "template": f.template or None,
                "issue": file_errors.get(f.pk),
                "issues": list(dict.fromkeys(x for x in (f.issue, file_errors.get(f.pk)) if x)),
            }
            for f in files
        ],
        "totals": {k: amount(v) for k, v in totals.items()},
        "can_confirm": review and not issues and has_payroll_permission(user, CONFIRM),
    }


def list_statutory_batches(actor, *, salary_month, offset=0, limit=20):
    require_any_payroll_permission(actor, MANAGE, CONFIRM)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    qs = PayrollStatutoryBatch.objects.filter(salary_month=month_start(salary_month))
    page = qs.annotate(nf=Count("files", distinct=True), nr=Count("files__rows")).order_by("-pk")[
        offset : offset + limit
    ]
    return {"count": qs.count(), "items": [summary(b, b.nf, b.nr) for b in page]}


def get_statutory_batch(actor, batch_id):
    user = require_any_payroll_permission(actor, MANAGE, CONFIRM)
    if not positive(batch_id):
        raise HttpError(422, "批次编号无效")
    return batch_detail(user, get_object_or_404(PayrollStatutoryBatch, pk=batch_id))


def _confirmed_facts(month, person_ids):
    start = month_start(month)
    return PayrollStatutoryPosting.objects.filter(
        salary_month=start,
        batch__salary_month=start,
        batch__fee_month=F("fee_month"),
        batch__status=PayrollStatutoryBatch.Status.CONFIRMED,
        person_id__in=person_ids,
    )


def confirmed_deductions_for_people(month, person_ids):
    # 只读已发布的唯一事实，不查询源工作簿、暂存行、当前 M/M+1 配置或劳务 AU。
    out = {}
    for pid, kind, value in _confirmed_facts(month, person_ids).values_list(
        "person_id", "kind", "personal"
    ):
        out.setdefault(pid, {})["AV" if kind == "TAX" else "AZ"] = value
    return out


@sensitive_variables()
def confirmed_deduction_context(month, person_ids):
    """已确认台账及当时的税单比对依据。试算自行检查后来变化的 AU，不能改写原台账。"""
    facts = _confirmed_facts(month, person_ids)
    out, tax_claims = {}, set()
    for pid, kind, value, bid, version, fee in facts.values_list(
        "person_id", "kind", "personal", "batch_id", "batch__version", "fee_month"
    ):
        ctx = out.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})
        ctx["values"]["AV" if kind == "TAX" else "AZ"] = value
        ctx["refs"][kind.lower()] = f"{bid}@{version}:{month_text(fee)}"
        if kind == "TAX":
            tax_claims.add((bid, pid))
    if tax_claims:
        # 经来源文件和唯一过账事实双重限定；其他人的行、其他工资月或纯预检绝不混入。
        rows = PayrollStatutoryRow.objects.filter(
            file__batch_id__in={bid for bid, _ in tax_claims},
            person_id__in={pid for _, pid in tax_claims},
            file__claimed=True,
            file__template__in=("TAX_B2", "TAX_B3"),
            issue="",
            reported_wage__isnull=False,
        )
        for bid, pid, wage in rows.values_list("file__batch_id", "person_id", "reported_wage"):
            if (bid, pid) in tax_claims:
                out[pid]["labor_wages"].add(wage)
    return out
