"""批次的固定异常、跨批占用和授权明细读视图，不向薪资试算暴露暂存行。"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Context, Decimal
from typing import NamedTuple

from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import (
    MonthlyPayrollDraft,
    PayrollAttendanceCycle,
    PayrollEntity,
    PayrollStatutoryBatch,
    PayrollStatutoryFile,
    PayrollStatutoryPosting,
    PayrollStatutoryRow,
)
from ..models.benefit_coverage import CoverageFundContribution
from .coverage_common import period_end
from .coverage_history import fund_requirements
from .filed_tax import active_results, filed_proofs, group_errors, hint_for, rechecked_files
from .filing_access import permitted_entities
from .payroll_access import has_payroll_permission, require_any_payroll_permission
from .split_tax import confirmed_tax_parts, occupied_segments
from .statutory_batches_config import file_issues, month_start, month_text, positive
from .statutory_batches_roster import collect_evidence
from .whole_tax import (
    CORRECT,
    confirmed_whole_taxes,
    correctable_postings,
    correction_reopen,
    inspect_tax_replacement,
)

MANAGE = "payroll.manage_statutory_imports"
CONFIRM = "payroll.confirm_statutory_imports"


def kind_of(template):
    return "FUND" if template.startswith("FUND_") else "TAX"


def content(batch, *, lock=False):
    files = batch.files.select_related("fund_source").order_by("index")
    rows = (
        PayrollStatutoryRow.objects.filter(file__batch=batch)
        .select_related("file")
        .order_by("file__index", "number")
    )
    if lock:
        files, rows = files.select_for_update(of=("self",)), rows.select_for_update(of=("self",))
    return list(files), list(rows)


def blockers(batch, files, rows, *, evidence):
    """不仅看前端/旧预检状态；当前读取唯一台账。真正的写入竞争另由数据库约束裁决。"""
    files, fund_source_types = list(files), {}
    for file in files:
        if file.template.startswith("FUND_"):
            fund_source_types[file.pk] = getattr(
                getattr(file, "fund_source", None), "contribution_type", None
            )
    existing_files, existing_people, ownership_conflicts = set(), set(), set()
    replacements = {}
    filed = {c.person_id: c.filing for c in evidence.roster if c.filing} if evidence else {}
    active = active_results({filed[r.person_id]["version"] for r in rows if r.person_id in filed})
    if batch.status != PayrollStatutoryBatch.Status.CONFIRMED:
        existing_files = rechecked_files(batch, files, rows, filed)
        window = Q(fee_month=batch.fee_month) | Q(salary_month=batch.salary_month)
        pids = {r.person_id for r in rows if r.person_id}
        tax_people = {
            r.person_id for r in rows if r.person_id and kind_of(r.file.template) == "TAX"
        }
        tax_people -= filed.keys()
        if batch.corrects_version is not None:
            replacements = correctable_postings(batch, tax_people)
        existing_people.update(
            (pid, "TAX") for pid in occupied_segments(batch, tax_people, evidence)
        )
        tax_plan_people = set(evidence.tax_plans) if evidence is not None else set()
        for pid, kind, entity, salary, fee in PayrollStatutoryPosting.objects.filter(
            window, person_id__in=pids
        ).values_list("person_id", "kind", "entity_id", "salary_month", "fee_month"):
            if (salary, fee) != (batch.salary_month, batch.fee_month):
                if kind == "FUND":
                    ownership_conflicts.add(pid)
                else:
                    existing_people.add((pid, kind))
            elif (entity == batch.entity_id or (kind == "TAX" and pid in tax_plan_people)) and (
                kind != "TAX" or pid not in replacements
            ):
                existing_people.add((pid, kind))
        for pid, entity, salary, fee in CoverageFundContribution.objects.filter(
            window, person_id__in=pids, contribution_type="BACKPAY"
        ).values_list("person_id", "entity_id", "salary_month", "fee_month"):
            if (salary, fee) != (batch.salary_month, batch.fee_month):
                ownership_conflicts.add(pid)
            elif entity == batch.entity_id:
                existing_people.add((pid, "FUND_BACKPAY"))
    file_errors, row_errors = {}, {}
    groups = defaultdict(list)
    for file in files:
        if file.fingerprint in existing_files:
            file_errors[file.pk] = "file_already_confirmed"
        elif file.issue:
            file_errors[file.pk] = file.issue
        elif batch.corrects_version is not None and kind_of(file.template) != "TAX":
            file_errors[file.pk] = "correction_requires_whole_tax_source"
        elif (
            batch.corrects_version is not None
            and batch.status != "CONFIRMED"
            and evidence is not None
            and (
                "correction_replacement_unconfirmed"
                in file_issues(
                    evidence.config,
                    file.template,
                    file.fingerprint,
                    is_correction=True,
                    fund_type=fund_source_types.get(file.pk),
                )
            )
        ):
            file_errors[file.pk] = "correction_replacement_unconfirmed"
        elif (
            batch.status != "CONFIRMED"
            and file.pk in fund_source_types
            and not fund_source_types[file.pk]
        ):
            file_errors[file.pk] = "fund_type_unconfirmed"
    for r in rows:
        if r.filing_hints.get("retained"):
            continue
        kind = (
            "FUND_BACKPAY"
            if fund_source_types.get(r.file_id) == "BACKPAY"
            else kind_of(r.file.template)
        )
        if r.issue:
            row_errors[r.pk] = r.issue
        elif not r.person_id:
            row_errors[r.pk] = "person_not_found"
        elif (
            kind == "TAX"
            and r.reported_tax is None
            or kind != "TAX"
            and (r.reported_personal is None or r.reported_employer is None)
        ):
            row_errors[r.pk] = "invalid_amount"
        if r.person_id:
            key = (r.person_id, kind)
            groups[key].append(r)
            if kind != "TAX" and r.person_id in ownership_conflicts:
                row_errors[r.pk] = "fund_period_owner_conflict"
            elif kind == "TAX" and r.person_id in filed:
                continue
            elif key in existing_people:
                row_errors[r.pk] = "deduction_already_confirmed"
            elif (
                batch.corrects_version is not None
                and batch.status == "REVIEW"
                and (
                    r.person_id not in replacements
                    or not evidence
                    or r.person_id not in evidence.whole_bases
                )
            ):
                row_errors[r.pk] = "original_whole_tax_not_in_reopened_version"
    roster_wages = (
        {c.person_id: c.taxable_wage for c in evidence.roster} if evidence is not None else {}
    )
    for (pid, kind), group in groups.items():
        if kind == "TAX" and pid in filed:
            group_errors(
                batch, group, evidence.config, active.get(filed[pid]["version"], {}), row_errors
            )
            continue
        if kind == "TAX" and any(r.filing_version_id for r in group):
            continue
        if kind == "TAX" and len({r.file_id for r in group}) != len(group):
            for r in group:
                row_errors[r.pk] = "duplicate_tax_source"
        elif len(group) > 1:
            for r in group:
                if kind != "TAX" or not r.merge_approved:
                    row_errors.setdefault(
                        r.pk, "duplicate_fund_record" if kind != "TAX" else "multiple_tax_slips"
                    )
        if (
            kind == "TAX"
            and batch.corrects_version is not None
            and batch.status == "REVIEW"
            and evidence is not None
            and pid in replacements
            and pid in evidence.whole_bases
        ):
            _, err = inspect_tax_replacement(
                replacements[pid],
                group,
                evidence.whole_bases.get(pid),
                roster_wages.get(pid),
                batch,
                evidence.config,
            )
            if err:
                for r in group:
                    row_errors.setdefault(r.pk, err)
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
            Q(entity_id=batch.entity_id)
            | ~Q(salary_month=batch.salary_month, fee_month=batch.fee_month),
            kind="TAX",
            person_id__in=choices,
        ).values_list("person_id", flat=True)
    )
    if batch.corrects_version is not None:
        eligible = (
            correctable_postings(batch, choices).keys()
            & (evidence.whole_bases if evidence else {}).keys()
        )
        occupied.difference_update(eligible)
        occupied.update(choices - eligible)
    occupied.update(occupied_segments(batch, choices, evidence))
    occupied.difference_update(pid for pid, c in candidates.items() if c.filing)
    mergeable = {
        pid
        for (pid, kind), group in groups.items()
        if kind == "TAX"
        and (len(group) > 1 or any(hint_for(r) for r in group))
        and all(r.file_id not in file_errors for r in group)
    }
    return candidates, occupied, mergeable


def review_options(row, context, file_errors, errors):
    """明细按钮和写服务共用同一份规则；写服务在锁内重建 context。"""
    if context is None or row.file_id in file_errors:
        return [], []
    candidates, occupied, mergeable = context
    issue = errors.get(row.pk)
    if issue in ("filing_part_ambiguous", "filing_part_duplicate") and hint_for(row).get("parts"):
        return ["SELECT_PART"], []
    if issue == "ambiguous_person" and row.file.template in ("TAX_B2", "TAX_B3"):
        eligible = [
            pid
            for pid in row.selectable_ids
            if pid in row.candidate_ids
            and pid not in occupied
            and (c := candidates.get(pid))
            and c.tax_scope_verified
            and c.taxable_wage is not None
            and (c.filing or c.taxable_wage == row.reported_wage)
        ]
        return (["SELECT_CANDIDATE"] if eligible else []), eligible
    if (
        issue in ("multiple_tax_slips", "filing_recheck_required")
        and kind_of(row.file.template) == "TAX"
        and row.person_id in mergeable
        and row.reported_tax is not None
    ):
        return ["MERGE_TAX_SLIPS", "VERIFY_TAX_SLIPS"], []
    return [], []


def summary(batch, file_count, row_count, *, entity_names=None):
    entity_name = ""
    if entity_names is not None:
        entity_name = entity_names.get(batch.entity_id, "")
    elif batch.entity_id:
        entity_name = (
            PayrollEntity.objects.filter(pk=batch.entity_id).values_list("name", flat=True).first()
            or ""
        )
    return {
        "id": batch.pk,
        "salary_month": month_text(batch.salary_month),
        "fee_month": month_text(batch.fee_month),
        "entity_id": batch.entity_id,
        "entity_name": entity_name,
        "corrects_version": batch.corrects_version,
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
    context = None
    manage = permitted_entities(user, MANAGE)
    confirm = permitted_entities(user, CONFIRM)
    if (
        files
        and all(f.template.startswith("FUND_") for f in files)
        and has_payroll_permission(user, CONFIRM)
    ):
        confirm.add(batch.entity_id)
    review = batch.status == PayrollStatutoryBatch.Status.REVIEW
    month_issues = set()
    if review and fresh is None:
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
            month_issues.add("month_not_sealed")
        elif draft.state == MonthlyPayrollDraft.State.LOCKED:
            month_issues.add("salary_month_locked")
        else:
            fresh = collect_evidence(
                draft.cycle,
                batch.entity_id,
                batch.fee_month,
                lock=False,
                tax_sources=((f.fingerprint, f.template) for f in files),
            )
    if (
        review
        and batch.corrects_version is not None
        and not correction_reopen(batch.salary_month, batch.corrects_version)
    ):
        month_issues.add("correction_version_unavailable")
    issues, file_errors, row_errors, groups = blockers(batch, files, rows, evidence=fresh)
    issues.update(month_issues)
    if review and fresh is not None:
        stale = stale_issues(batch, fresh)
        issues.update(stale)
        if not stale and batch.entity_id in manage:
            context = review_context(batch, fresh, rows, groups, file_errors)
    visible = manage | confirm
    hints = {h.person_id: h for h in batch.hints.all()}
    active = active_results({h["version"] for r in rows if (h := hint_for(r))})
    person_ids = {r.person_id for r in rows if r.person_id} | set(hints.keys())
    emp_nos = (
        dict(Person.objects.filter(pk__in=person_ids).values_list("pk", "employee_no"))
        if person_ids
        else {}
    )
    related_entity_ids = {batch.entity_id}
    for group_map in active.values():
        for old in group_map.values():
            related_entity_ids.add(old.file.batch.entity_id)
    entity_names = dict(
        PayrollEntity.objects.filter(pk__in=related_entity_ids).values_list("pk", "name")
    )
    display = []
    add_amounts = Context(prec=28).add
    totals = dict.fromkeys(("tax", "personal_fund", "employer_fund"))
    for row in rows:
        issue = row_errors.get(row.pk)
        decisions, eligible = review_options(row, context, file_errors, row_errors)
        hint = hint_for(row)
        if not hint and len(row.candidate_ids) == 1:
            hint = hint_for(row, row.candidate_ids[0])
        candidates = [
            {
                "person_id": h.person_id,
                "employee_no": h.employee_no or emp_nos.get(h.person_id) or None,
                "document_tail": h.document_tail or None,
                "taxable_wage": amount(h.taxable_wage)
                if kind_of(row.file.template) == "TAX"
                else None,
                "selectable": h.person_id in eligible,
                **(
                    {"filing_amount": hint_for(row, pid)["amount"]}
                    if "amount" in hint_for(row, pid)
                    else {}
                ),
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
                "employee_no": emp_nos.get(row.person_id) or "",
                "candidates": candidates,
                "allowed_decisions": decisions,
                "sealed": row.sealed,
                "retained": bool(row.filing_hints.get("retained")),
                "reported_tax": amount(row.reported_tax),
                "reported_personal": amount(row.reported_personal),
                "reported_employer": amount(row.reported_employer),
                "reported_wage": amount(row.reported_wage),
                "income_project": row.income_project or None,
                "filing_difference": hint.get("difference"),
                "filing_part_id": row.filing_part_id or hint.get("part_id"),
                "filing_parts": hint.get("parts", hint.get("compensation", [])),
                "related_slips": [
                    {
                        "batch_id": old.file.batch_id,
                        "entity_id": old.file.batch.entity_id,
                        "entity_name": entity_names.get(old.file.batch.entity_id, ""),
                        "template": old.file.template,
                        "project": old.income_project,
                        "amount": hint_for(old)["amount"],
                        "tax": amount(old.reported_tax),
                    }
                    for old in active.get(hint.get("version"), {}).values()
                    if review and old.file.batch.entity_id in visible
                ],
            }
        )
        if issue or row.file_id in file_errors or row.filing_hints.get("retained"):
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
        **summary(batch, len(files), len(rows), entity_names=entity_names),
        "issues": sorted(issues),
        "rows": display,
        "files": [
            {
                "index": f.index,
                "fingerprint": f.fingerprint,
                "contribution_type": getattr(
                    getattr(f, "fund_source", None),
                    "contribution_type",
                    "NORMAL" if f.template.startswith("FUND_") and not review else None,
                ),
                "template": f.template or None,
                "issue": file_errors.get(f.pk),
                "issues": list(dict.fromkeys(x for x in (f.issue, file_errors.get(f.pk)) if x)),
            }
            for f in files
        ],
        "totals": {k: amount(v) for k, v in totals.items()},
        "can_confirm": review
        and not issues
        and batch.entity_id in confirm
        and (
            batch.corrects_version is None or batch.entity_id in permitted_entities(user, CORRECT)
        ),
    }


def _visible_batches(user):
    scoped = permitted_entities(user, MANAGE) | permitted_entities(user, CONFIRM)
    return PayrollStatutoryBatch.objects.filter(
        Q(entity_id__in=scoped)
        | ~Q(
            pk__in=PayrollStatutoryFile.objects.exclude(template__startswith="FUND_").values(
                "batch_id"
            )
        )
    )


def list_statutory_batches(actor, *, salary_month, offset=0, limit=20):
    user = require_any_payroll_permission(actor, MANAGE, CONFIRM)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    qs = _visible_batches(user).filter(salary_month=month_start(salary_month))
    page = list(
        qs.annotate(nf=Count("files", distinct=True), nr=Count("files__rows")).order_by("-pk")[
            offset : offset + limit
        ]
    )
    entity_names = dict(
        PayrollEntity.objects.filter(pk__in={b.entity_id for b in page}).values_list("pk", "name")
    )
    return {
        "count": qs.count(),
        "items": [summary(b, b.nf, b.nr, entity_names=entity_names) for b in page],
    }


def get_statutory_batch(actor, batch_id):
    user = require_any_payroll_permission(actor, MANAGE, CONFIRM)
    if not positive(batch_id):
        raise HttpError(422, "批次编号无效")
    return batch_detail(user, get_object_or_404(_visible_batches(user), pk=batch_id))


def _confirmed_postings(**filters):
    return PayrollStatutoryPosting.objects.filter(
        batch__salary_month=F("salary_month"),
        batch__fee_month=F("fee_month"),
        batch__status=PayrollStatutoryBatch.Status.CONFIRMED,
        **filters,
    )


def _confirmed_facts(month, person_ids):
    return _confirmed_postings(salary_month=month_start(month), person_id__in=person_ids)


def _confirmed_backpay(**filters):
    return CoverageFundContribution.objects.filter(
        contribution_type="BACKPAY",
        row__file__batch__salary_month=F("salary_month"),
        row__file__batch__fee_month=F("fee_month"),
        row__file__batch__entity_id=F("entity_id"),
        row__file__batch__status="CONFIRMED",
        row__file__claimed=True,
        receipt__outcome="SUCCESS",
        **filters,
    )


def _backpay_facts(month, person_ids):
    return _confirmed_backpay(salary_month=month_start(month), person_id__in=person_ids)


class FundPayment(NamedTuple):
    salary_month: date
    fee_month: date
    entity_id: int
    person_id: int
    batch_id: int
    version: int
    personal: Decimal
    employer: Decimal
    receipt_id: int | None = None  # 仅独立补缴行携带此处的回执编号。

    @property
    def kind(self):
        return "BACKPAY" if self.receipt_id is not None else "NORMAL"

    @property
    def reference(self):
        batch = f"{self.batch_id}@{self.version}:{month_text(self.fee_month)}"
        return batch if self.receipt_id is None else f"{batch}#receipt:{self.receipt_id}"


def fund_payments(**filters):
    """正常实缴取原始过账，补缴取独立确认行，两者共用同一工资月或费款月查询范围。"""
    normal = _confirmed_postings(kind="FUND", **filters).values_list(
        "salary_month",
        "fee_month",
        "entity_id",
        "person_id",
        "batch_id",
        "batch__version",
        "personal",
        "employer",
    )
    backpay = _confirmed_backpay(**filters).values_list(
        "salary_month",
        "fee_month",
        "entity_id",
        "person_id",
        "row__file__batch_id",
        "row__file__batch__version",
        "personal",
        "employer",
        "receipt_id",
    )
    return [FundPayment(*row) for rows in (normal, backpay) for row in rows]


def fund_differences(paid, salary_by_owner, required, *, salary_month=None):
    """同一费款月逐主体、人员、类型勾稽。已有过账也可证明早期批次的工资月映射。"""
    missing, overpaid = set(), set()
    paid_people = {pid for _, pid, _ in paid}
    for (owner, pid), kinds in required.items():
        mapped = salary_by_owner.get(owner)
        if (
            salary_month is not None
            and mapped != salary_month
            and not (mapped is None and pid in paid_people)
        ):
            continue
        for kind, requires_amount in kinds.items():
            key = (owner, pid, kind)
            row = paid.get(key)
            if row is None:
                if salary_month is None or requires_amount or pid in paid_people:
                    missing.add(key)
            elif (mapped and mapped != row.salary_month) or (
                requires_amount and not (row.personal or row.employer)
            ):
                missing.add(key)
    for key, row in paid.items():
        owner, pid, kind = key
        mapped = salary_by_owner.get(owner)
        # 旧工资月仅有已确认正常过账时仍可取数，有当期反证时才否决该金额。
        known_scope = salary_month is None or mapped is not None or (owner, pid) in required
        unexpected_amount = kind not in required.get((owner, pid), {}) and (
            row.personal or row.employer
        )
        if (mapped and mapped != row.salary_month) or (known_scope and unexpected_amount):
            overpaid.add(key)
    return missing, overpaid


def reconciled_fund_payments(month, person_ids):
    month = month_start(month)
    target_ids = set(person_ids)
    by_person, by_fee = defaultdict(list), defaultdict(dict)
    for row in fund_payments(salary_month=month, person_id__in=target_ids):
        by_person[row.person_id].append(row)
        by_fee[row.fee_month][row.entity_id, row.person_id, row.kind] = row
    incomplete = {pid for pid, rows in by_person.items() if len({r.fee_month for r in rows}) > 1}
    if target_ids:
        # 查本工资月允许映射的两个费款月，防跨主体或相邻月份单据抵销，也拦住未入账在缴人员。
        candidate_fees = [month]
        if (end := period_end(month)) < date.max:
            candidate_fees.append(end + timedelta(days=1))
        fees = sorted(set(by_fee) | set(candidate_fees))
        reqs_by_fee = {}
        for fee in fees:
            mapping, required = fund_requirements(fee, person_ids=target_ids)
            reqs_by_fee[fee] = (mapping, required)
            missing, extra = fund_differences(by_fee[fee], mapping, required, salary_month=month)
            incomplete.update(pid for _, pid, _ in missing | extra)
        unmapped_owners = {
            owner
            for fee in candidate_fees
            for owner, _ in reqs_by_fee[fee][1]
            if not any(reqs_by_fee[f][0].get(owner) == month for f in candidate_fees)
        }
        if unmapped_owners:
            db_month_fees = defaultdict(set)
            for ent, fee in _confirmed_postings(
                kind="FUND", salary_month=month, batch__entity_id__in=unmapped_owners
            ).values_list("batch__entity_id", "fee_month"):
                db_month_fees[ent].add(fee)
            for ent, fee in _confirmed_backpay(
                salary_month=month, entity_id__in=unmapped_owners
            ).values_list("entity_id", "fee_month"):
                db_month_fees[ent].add(fee)
            db_other_fees = set(
                _confirmed_postings(
                    kind="FUND", fee_month__in=candidate_fees, batch__entity_id__in=unmapped_owners
                )
                .exclude(salary_month=month)
                .values_list("batch__entity_id", "fee_month")
            )
            db_other_fees.update(
                _confirmed_backpay(fee_month__in=candidate_fees, entity_id__in=unmapped_owners)
                .exclude(salary_month=month)
                .values_list("entity_id", "fee_month")
            )
            for owner in unmapped_owners:
                if db_month_fees[owner]:
                    possible = [f for f in candidate_fees if f in db_month_fees[owner]]
                else:
                    possible = [
                        f
                        for f in candidate_fees
                        if reqs_by_fee[f][0].get(owner) in (None, month)
                        and (owner, f) not in db_other_fees
                    ]
                for f in possible:
                    for (ent, pid), kinds in reqs_by_fee[f][1].items():
                        if ent != owner or pid in incomplete:
                            continue
                        if any(
                            req_amt and (owner, pid, kind) not in by_fee[f]
                            for kind, req_amt in kinds.items()
                        ):
                            incomplete.add(pid)
    return by_person, incomplete


def confirmed_employer_fund_for_people(month, person_ids):
    """只提供该工资月已经缴齐的单位实际成本。"""
    payments, incomplete = reconciled_fund_payments(month, person_ids)
    return {
        pid: sum(r.employer for r in rows)
        for pid, rows in payments.items()
        if pid not in incomplete
    }


def _apply_tax_facts(month, ids, out, *, context):
    from .filing_read import confirmed_income

    start = month_start(month)
    filings = confirmed_income(start, ids)
    ids = ids - filings.keys()
    declared = {}
    for pid, income, proof in filed_proofs(start, filings):
        if proof:
            declared[pid] = proof
        if context:
            row = out.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})
            row["filing_version"] = filings[pid]["version"]
            row["refs"]["tax_filing"] = str(row["filing_version"])
            row["filing_income_by_part"] = dict(income)
    sources = (
        ("split_tax", declared),
        ("whole_tax", confirmed_whole_taxes(start, _confirmed_facts(start, ids))),
        ("split_tax", confirmed_tax_parts(start, ids)),
    )
    for kind, proofs in sources:
        for pid, proof in proofs.items():
            if context:
                row = out.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})
                row[kind] = proof
                row["refs"]["tax"] = proof["source_ref"]
                if proof["fee_month"]:
                    row["refs"]["tax_fee_month"] = proof["fee_month"]
                if proof.get("reported_wage") is not None:
                    row["labor_wages"].add(proof["reported_wage"])
                values = row["values"]
            elif proof["av"] is not None:
                values = out.setdefault(pid, {})
            else:
                continue
            if proof["av"] is not None:
                values["AV"] = proof["av"]
    return out


def confirmed_deductions_for_people(month, person_ids):
    # 原 Posting 只表示正常缴存，不把其不可变核对副本再加一次。
    person_ids = set(person_ids)
    out = {}
    payments, incomplete = reconciled_fund_payments(month, person_ids)
    for pid, rows in payments.items():
        if pid not in incomplete:
            out.setdefault(pid, {})["AZ"] = sum(row.personal for row in rows)
    return _apply_tax_facts(month, person_ids, out, context=False)


@sensitive_variables()
def confirmed_deduction_context(month, person_ids):
    """已确认台账及当时的税单比对依据。试算自行检查后来变化的 AU，不能改写原台账。"""
    person_ids = set(person_ids)
    out = {}
    payments, incomplete = reconciled_fund_payments(month, person_ids)
    for pid, rows in payments.items():
        ctx = out.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})
        if pid in incomplete:
            ctx["fund_incomplete"] = True
        else:
            ctx["values"]["AZ"] = sum(row.personal for row in rows)
            ctx["employer_fund"] = sum(row.employer for row in rows)
        by_ref_key = defaultdict(list)
        for row in sorted(rows, key=lambda item: (item.entity_id, item.batch_id)):
            by_ref_key["fund_backpay" if row.kind == "BACKPAY" else "fund"].append(row.reference)
        for ref_key, ref_list in by_ref_key.items():
            ctx["refs"][ref_key] = "+".join(ref_list)
    for pid in incomplete - payments.keys():
        out.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})["fund_incomplete"] = (
            True
        )
    return _apply_tax_facts(month, person_ids, out, context=True)
