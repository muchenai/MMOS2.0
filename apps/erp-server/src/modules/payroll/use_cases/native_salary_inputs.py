"""一期台账提交给薪资草稿的核对版本，不向一期表写发放或锁定标记。"""

import calendar
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr import services as hr

from ..models import (
    PayrollNativeInputs,
    PayrollPersonProfile,
    PayrollTrainingReservation,
    TrainingSubsidyPayable,
)
from . import rate_evidence as rates
from .close_crypto import fingerprint
from .monthly_adjustments import draft_month, touch_draft, writable_draft
from .payroll_access import require_payroll_permission
from .salary_closing import PREPARE, _exact_revision, _key, _prior, _receipt, _record
from .salary_employment import employment_spans, retention_at_month, salary_segments
from .salary_source_claims import source_conflicts
from .salary_source_details import normalize_source_rows


def closing_training_options(actor, *, month):
    """返回本月可供「同步补贴与培训数据」勾选的已确认培训补贴记录。"""
    from .subsidy_ledgers import TRAINING_BASIS_LABELS

    require_payroll_permission(actor, PREPARE)
    require_payroll_permission(actor, "payroll.view_subsidy_ledgers")
    start = draft_month(month)
    payables = list(
        TrainingSubsidyPayable.objects.select_related("candidate").order_by("-updated_at", "-pk")
    )
    if not payables:
        return {"month": start.strftime("%Y-%m"), "items": []}
    owners = hr.verified_training_payroll_owners([r.candidate for r in payables])
    reserved_this_month = set(
        PayrollTrainingReservation.objects.filter(row__close__month=start).values_list(
            "payable_id", flat=True
        )
    )
    latest_native = (
        PayrollNativeInputs.objects.filter(draft__cycle__month=start)
        .order_by("-generation")
        .first()
    )
    previously_selected: set[int] = set()
    if latest_native and isinstance(latest_native.snapshot, dict):
        for entry in (latest_native.snapshot.get("training") or {}).values():
            if isinstance(entry, dict):
                previously_selected.update(entry.get("payable_ids") or [])
    owner_ids = sorted({pid for pid in owners.values() if pid})
    from modules.hr.models import Person

    people = (
        {
            p["pk"]: p
            for p in Person.objects.filter(pk__in=owner_ids).values("pk", "name", "employee_no")
        }
        if owner_ids
        else {}
    )
    items = []
    for r in payables:
        pid = owners.get(r.candidate_id)
        if not pid:
            continue
        if r.downstream_locked_at and r.pk not in reserved_this_month:
            continue
        pinfo = people.get(pid) or {}
        cand = r.candidate
        items.append(
            {
                "payable_id": r.pk,
                "person_id": pid,
                "name": pinfo.get("name") or getattr(cand, "name", "") or "",
                "employee_no": pinfo.get("employee_no") or "",
                "basis": r.basis,
                "basis_label": TRAINING_BASIS_LABELS.get(r.basis, r.basis),
                "days": format(r.days, "f"),
                "amount": format(r.amount, ".2f"),
                "selected": r.pk in previously_selected,
            }
        )
    return {"month": start.strftime("%Y-%m"), "items": items}


def native_release(group, month):
    rec = (
        PayrollNativeInputs.objects.filter(draft__cycle__month=month)
        .order_by("-generation")
        .first()
    )
    if not rec:
        return None
    data = rec.snapshot[group]
    return {
        "state": "CONFIRMED",
        "source_ref": f"erp-subsidies:{rec.pk}",
        **({"source_digest": rec.digest} if group == "benefits" else {}),
        "version": rec.generation,
        "salary_month": month.strftime("%Y-%m"),
        "rows": {int(pid): v for pid, v in data.items()},
    }


@transaction.atomic
@sensitive_variables()
def collect_native_inputs(
    actor,
    *,
    month,
    expected_revision,
    source_ref,
    training_payable_ids,
    idempotency_key,
    attest_complete,
):
    if attest_complete is not True:
        raise HttpError(422, "须明确确认本月来源完整，包括确无发生的项目")
    from .. import services

    user = require_payroll_permission(actor, PREPARE)
    require_payroll_permission(actor, "payroll.view_subsidy_ledgers")
    start = draft_month(month)
    mt = start.strftime("%Y-%m")
    key = _key(idempotency_key)
    if (
        not isinstance(source_ref, str)
        or not source_ref.strip()
        or len(source_ref) > 128
        or len(training_payable_ids) > 20000
        or any(type(i) is not int or i <= 0 for i in training_payable_ids)
        or len(set(training_payable_ids)) != len(training_payable_ids)
    ):
        raise HttpError(422, "核对批次依据或培训应发编号无效")
    args = [expected_revision, source_ref, sorted(training_payable_ids)]
    previous, req = _prior(user, key, "COLLECT", start, args)
    if previous:
        return _receipt(previous)
    draft = writable_draft(start)
    previous, _ = _prior(user, key, "COLLECT", start, args)
    if previous:
        return _receipt(previous)
    _exact_revision(draft, expected_revision)
    # 采集对象范围以封口/有效档案和确有应发的人员为准，不按展示姓名补缺。
    from .monthly_salary_trial import _month_queries

    _, _, people, _ = _month_queries(start)
    ids = set(people.values_list("pk", flat=True))
    special = services.list_special_subsidies(user, month=mt)
    referrals = services.list_referral_bonuses(user, month=mt)
    elig = services.list_subsidy_eligibility(user, month=mt)
    if (
        special["unmatched_count"]
        or any(not a.get("is_resolved") for a in elig.get("anomalies", []))
        or any(b.get("status") == "BLOCKED_ERRORS" for b in referrals["batches"][:1])
    ):
        raise HttpError(409, "一期补贴仍有未匹配或冲突，不能核准月度来源")
    aj = defaultdict(Decimal)
    ak = defaultdict(Decimal)
    special_details = defaultdict(list)
    for r in referrals["items"]:
        aj[r["person_id"]] += Decimal(r["amount"])
    for r in special["items"]:
        if r["feishu_status"] != "APPROVED":
            continue
        if (
            r["subsidy_kind"] == "ONE_TIME"
            and not r["first_payout_month"]
            and r["status"] == "PENDING_EFFECTIVE"
        ):
            raise HttpError(409, "一次性专项审批缺少核准发放月，不能确认本月来源完整")
        if r["status"] != "ACTIVE" or not r["month_eligible_to_receive"]:
            continue
        recurring = r["subsidy_kind"] == "RECURRING"
        if recurring and not r.get("month_checked_by"):
            raise HttpError(409, "周期性专项补贴缺少本月领取确认")
        pid = r["person_id"]
        ak[pid] += Decimal(r["amount"])
        special_details[pid].append(
            {
                "instance_code": r["instance_code"],
                "detail_index": r["detail_index"],
                "beneficiary_index": r["beneficiary_index"],
                "kind": r["subsidy_kind"],
                "payout_month": mt if recurring else r["first_payout_month"],
                "amount": r["amount"],
            }
        )
    commute = {r["person_id"] for r in elig["commute_items"] if r["eligible"]}
    trainee = {r["person_id"] for r in elig["internship_items"] if r["eligible"]}
    ids.update(aj)
    ids.update(ak)
    ids |= commute | trainee
    payables = list(
        TrainingSubsidyPayable.objects.select_for_update(of=("self",))
        .filter(pk__in=training_payable_ids)
        .select_related("candidate")
        .order_by("pk")
    )
    owners = hr.verified_training_payroll_owners([r.candidate for r in payables])
    previously = set(
        PayrollTrainingReservation.objects.filter(
            row__close__month=start, payable_id__in=training_payable_ids
        ).values_list("payable_id", flat=True)
    )
    claims = defaultdict(list)
    ao = defaultdict(Decimal)
    if len(payables) != len(training_payable_ids):
        raise HttpError(409, "培训记录不存在")
    for r in payables:
        pid = owners.get(r.candidate_id)
        if not pid or r.downstream_locked_at and r.pk not in previously:
            raise HttpError(409, "培训应发未绑定正式员工或已被其他月使用")
        ids.add(pid)
        claims[pid].append(r.pk)
        ao[pid] += r.amount
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    cand_profiles = [
        p
        for p in PayrollPersonProfile.objects.filter(
            person_id__in=ids,
            retention_subsidy_effective_month__lte=start,
        ).select_related("person")
        if (p.retention_subsidy_active or p.retention_subsidy_cancelled_month is not None)
        and (not p.retention_subsidy_cancelled_month or p.retention_subsidy_cancelled_month > start)
    ]
    retention = set()
    if cand_profiles:
        cand_ids = [p.person_id for p in cand_profiles]
        assigns = hr.payroll_period_assignments(cand_ids, start, end)
        exits = hr.payroll_confirmed_exits(
            [p.person_id for p in cand_profiles if p.person.employment_status == "LEFT"]
        )
        vers_by_pid = defaultdict(list)
        for v in (
            rates.month_versions(start, end)
            .filter(profile__person_id__in=cand_ids)
            .order_by("effective_from", "sort_order", "pk")
        ):
            vers_by_pid[v.profile_id].append(v)
        for p in cand_profiles:
            pid = p.person_id
            try:
                spans = employment_spans(assigns.get(pid, ()), start, end, p.person, exits.get(pid))
                if not spans:
                    continue
                kind = spans[0].kind if len(spans) == 1 else "MIXED"
                _, used = salary_segments(vers_by_pid.get(p.pk, []), spans, None)
            except ValueError:
                # 若尚缺任职或薪档分段，保留档案期稳岗事实，交由试算对档案与任职一并阻断。
                if not any(
                    v.change_type == "INTERN_RETENTION" and v.effective_from >= start
                    for v in vers_by_pid.get(p.pk, [])
                ):
                    retention.add(pid)
                continue
            if (
                not any(
                    v.change_type == "INTERN_RETENTION" and v.effective_from >= start for v in used
                )
                and retention_at_month(p, start, kind, spans[-1].last == end) is True
            ):
                retention.add(pid)
    try:
        benefits = normalize_source_rows(
            "benefits",
            mt,
            {
                pid: {
                    "AJ": format(aj[pid], ".2f"),
                    "AK": format(ak[pid], ".2f"),
                    "special_details": special_details[pid],
                    "commute_eligible": pid in commute,
                    "retention_eligible": pid in retention,
                    "trainee_eligible": pid in trainee,
                }
                for pid in ids
            },
        )
    except ValueError as exc:
        raise HttpError(409, str(exc)) from None
    if conflicts := source_conflicts("benefits", start, start, benefits):
        raise HttpError(409, next(iter(conflicts.values())))
    snap = {
        "benefits": {str(pid): row for pid, row in benefits.items()},
        "training": {
            str(pid): {"AO": format(ao[pid], "f"), "payable_ids": claims[pid]} for pid in ids
        },
    }
    gen = (
        PayrollNativeInputs.objects.filter(draft=draft)
        .order_by("-generation")
        .values_list("generation", flat=True)
        .first()
        or 0
    ) + 1
    rec = PayrollNativeInputs.objects.create(
        draft=draft,
        generation=gen,
        source_ref=source_ref.strip(),
        snapshot=snap,
        digest=fingerprint(snap),
        actor=user,
    )
    touch_draft(draft)
    return _record(user, key, "COLLECT", draft, req, rec.pk, evidence=source_ref.strip())
