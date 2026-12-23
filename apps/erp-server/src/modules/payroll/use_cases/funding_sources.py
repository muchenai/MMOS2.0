"""备资读取当前可用事实。只读：不建考勤周期、不触发重读、不把估算回写一期。"""

from calendar import monthrange
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.views.decorators.debug import sensitive_variables

from modules.annotation.models import AttendanceMonthEffective
from modules.hr import services as hr
from modules.hr.models import Person, Resignation
from modules.integration.models import FeishuPersonalAttendanceRead
from modules.organization.services import payroll_calendar_dates

from ..models import (
    MonthlySalaryAdjustment,
    PayrollAttendanceCycle,
    PayrollEntity,
    PayrollFunctionalAttendanceOverride,
    PayrollLineSegment,
    PayrollProfileVersion,
    PayrollReferralBonusRecord,
    PayrollSpecialSubsidyMonthlyCheck,
    PayrollSpecialSubsidyRecord,
    PayrollStatutoryPosting,
)
from . import rate_evidence as rates
from .attendance_fusion import (
    _extract_feishu_workday_and_daily,
    leave_coverage_for_month,
    observed_import_annual,
    sealed_leave_coverage,
    verified_leaves_before_seal,
)
from .close_entity_weights import (
    resolve_latest_profile_entity,
    unique_entity_ids_by_name,
)
from .funding_benefits import ready_flags
from .funding_totals import (
    DEDUCTIONS,
    EXTRAS,
    LABELS,
    ZERO,
    complete_sum,
    dec,
    locked_people,
    money,
    previous,
    prior_amount,
)
from .monthly_adjustments import FIELDS
from .monthly_salary_formulas import (
    pm_guaranteed_commission,
    prorated_allowance,
)
from .monthly_salary_inputs import confirmed_source_inputs
from .monthly_salary_trial import _annual, feishu_annual_days
from .monthly_source_releases import published_people, source_read_scope
from .salary_employment import (
    employment_spans,
    period_base_columns,
    retention_at_month,
    retention_standard_amount,
    salary_segments,
    statutory_for_spans,
)
from .salary_precision import ratio_amount, rounded_sum
from .salary_source_claims import source_conflicts
from .salary_source_details import approval_key, normalize_source_rows, social_fee_month
from .subsidy_ledgers import _evaluate_special_record_for_month


def _unit_social_with_state(month, pids):
    """单位费用不属于工资 58 列。和个人五险一样须有工资月、费款映射及已确认版本。"""
    from .. import services

    source = services.confirmed_social_for_monthly_salary(month=month, person_ids=pids)
    if not isinstance(source, dict):
        return {}, "INVALID"
    state = source.get("state")
    if state != "CONFIRMED":
        return {}, state if isinstance(state, str) else "NOT_PUBLISHED"
    period = month.strftime("%Y-%m")
    if (
        source.get("salary_month") not in (month, period)
        or type(source.get("version")) is not int
        or source["version"] < 1
        or not isinstance(source.get("source_ref"), str)
        or not source["source_ref"].strip()
        or not isinstance(source.get("mapping_ref"), str)
        or not source["mapping_ref"].strip()
        or not isinstance(source.get("rows"), dict)
    ):
        return {}, "INVALID"
    try:
        social_fee_month(month, source.get("fee_month"), source.get("mapping_ref"))
        rows = normalize_source_rows("insurance", period, source["rows"])
    except ValueError:
        return {}, "INVALID"
    return {
        pid: Decimal(row["employer_social"])
        for pid, row in rows.items()
        if "employer_social" in row
    }, "CONFIRMED"


def _unit_social(month, pids):
    return _unit_social_with_state(month, pids)[0]


def _prior_cost_sum(prior_rows, employee_no, field):
    if (
        not employee_no
        or not prior_rows
        or any(r.get("employee_no") != employee_no for r in prior_rows)
    ):
        return None
    allocs = [
        c for r in prior_rows for c in (r.get("cost_allocations") or []) if isinstance(c, dict)
    ]
    if not allocs:
        return None
    return complete_sum(dec(c.get(field)) for c in allocs)


def _project_facts(month):
    out = defaultdict(list)
    for pid, pk, version, vals in AttendanceMonthEffective.objects.filter(
        month__month=month, is_removed=False
    ).values_list("person_id", "pk", "version", "values"):
        out[pid].append((pk, version, vals or {}))
    return out


def _ledger_inputs(month):
    bonuses = dict(
        PayrollReferralBonusRecord.objects.filter(payout_month=month)
        .values("person_id")
        .annotate(total=Sum("amount"))
        .values_list("person_id", "total")
    )
    special = defaultdict(lambda: ZERO)
    pending = {}
    checks = dict(
        PayrollSpecialSubsidyMonthlyCheck.objects.filter(
            month=month, confirmed_at__isnull=False
        ).values_list("record_id", "eligible_to_receive")
    )
    eligible_details = defaultdict(list)
    for record in (
        PayrollSpecialSubsidyRecord.objects.filter(feishu_status="APPROVED", person__isnull=False)
        .filter(
            Q(subsidy_kind="ONE_TIME", first_payout_month__isnull=True)
            | Q(subsidy_kind="ONE_TIME", first_payout_month=month)
            | (
                Q(subsidy_kind="RECURRING", first_payout_month__lte=month)
                & (Q(last_payout_month__isnull=True) | Q(last_payout_month__gte=month))
            )
        )
        .select_related("person")
    ):
        status, _ = _evaluate_special_record_for_month(record, month)
        pid = record.person_id
        if (
            record.subsidy_kind == "ONE_TIME"
            and record.first_payout_month is None
            and status == "PENDING_EFFECTIVE"
        ):
            pending[pid] = "一次性专项审批缺少核准发放月"
        if status != "ACTIVE":
            continue
        if record.subsidy_kind == "RECURRING" and record.pk not in checks:
            pending.setdefault(pid, "周期性专项补贴月度资格")
        elif checks.get(record.pk, True):
            detail = {
                "kind": record.subsidy_kind,
                "instance_code": record.instance_code,
                "detail_index": record.detail_index,
                "beneficiary_index": record.beneficiary_index,
                "amount": record.amount,
            }
            try:
                approval_key(detail)
            except ValueError:
                pending[pid] = "专项审批缺少稳定明细标识"
            else:
                eligible_details[pid].append(detail)
    rows = {pid: {"special_details": ds} for pid, ds in eligible_details.items()}
    blocked = source_conflicts("benefits", month, month, rows)
    pending.update(blocked)
    for pid in eligible_details.keys() - blocked.keys():
        special[pid] = sum(d["amount"] for d in eligible_details[pid])
    return bonuses, special, pending


def _period_lines(versions, line_segments, start, end):
    if not line_segments:
        return {v.salary_line for v in versions}
    lines = set()
    first_from = None
    for seg in line_segments:
        s_from = max(seg.effective_from, start)
        s_to = min(seg.effective_to or end, end)
        if s_to < s_from:
            continue
        if first_from is None or s_from < first_from:
            first_from = s_from
        lines.add(seg.salary_line)
    if first_from is not None and first_from > start:
        for v in versions:
            if v.effective_from < first_from and (not v.effective_to or v.effective_to >= start):
                lines.add(v.salary_line)
    return lines or {v.salary_line for v in versions}


def _attendance(
    spans,
    versions,
    start,
    end,
    working,
    fused,
    sealed,
    project,
    functional,
    override,
    *,
    checked_leaves=None,
    coverage=None,
    line_segments=None,
):
    """项目线仅用已生效提交，不用草稿；职能线不叠加项目出勤。不得把生成过的空行当实勤。"""
    req = Decimal(len(working)) if working else None
    annual = None
    perf = sum((dec(v.get("performance_amount")) or ZERO for _, _, v in project), ZERO)
    extra = sum((dec(v.get("extra_amount")) or ZERO for _, _, v in project), ZERO)
    if sealed and fused is None:
        return req, None, None, perf, extra, "封口考勤缺行"
    if fused is not None and sealed:
        return (
            fused.required_work_days,
            fused.total_attendance_days,
            _annual(fused, start, end, coverage),
            fused.project_performance_amount,
            fused.project_extra_amount,
            "封口考勤",
        )
    if override is not None:
        breakdown = override.leave_breakdown if isinstance(override.leave_breakdown, dict) else {}
        annual = observed_import_annual(breakdown.get("annual"), override.raw_snapshot)
    elif checked_leaves is not None:
        total = sum((Decimal(r["days"]) for r in checked_leaves if r["category"] == "annual"), ZERO)
        annual = feishu_annual_days(
            {"leaves": checked_leaves, "annual_leave_observed": True}, total, start, end
        )
    elif fused is not None:
        annual = _annual(fused, start, end)
    lines = _period_lines(versions, line_segments, start, end)
    submitted = complete_sum(dec(v.get("attendance_days")) for _, _, v in project)
    if submitted is not None and lines == {"PROJECT"}:
        return req, submitted, annual, perf, extra, "本期项目有效提交"
    if lines == {"FUNCTIONAL"}:
        if override:
            return (
                req,
                override.workday_attendance_days + override.overtime_hours / 8,
                annual,
                perf,
                extra,
                "本期职能补导",
            )
        if functional:
            days, hours, _ = _extract_feishu_workday_and_daily(functional)
            return req, days + hours / 8, annual, perf, extra, "本期职能考勤快照"
    if fused is not None and (
        fused.project_details_json
        or fused.functional_source in {"FEISHU_API", "RESIGNED_EXCEL_IMPORT"}
    ):
        return (
            fused.required_work_days,
            fused.total_attendance_days,
            annual,
            fused.project_performance_amount,
            fused.project_extra_amount,
            "当期未封口融合",
        )
    if working and versions and spans:
        first = max(spans[0].first, versions[0].effective_from)
        return (
            req,
            Decimal(sum(first <= d <= spans[-1].last for d in working)),
            annual,
            perf,
            extra,
            "档案及工作日历满勤估算",
        )
    return req, None, annual, perf, extra, "缺少可用出勤"


def _base(
    spans, versions, start, end, working, paid_dates, req, att, annual, source, pending, origins
):
    if annual is None:
        pending.add("带薪年假天数待补")
    try:
        segments, used = salary_segments(versions, spans, working, paid_dates=paid_dates)
        if (
            len(used) == 1
            and spans == [(start, end, "FULL_TIME")]
            and source != "封口考勤缺行"
            and not working
            and att is None
            and all(segments[0][f"{f}_unit"] == "MONTHLY" for f in "pam")
        ):
            origins.add("整月月薪档案满勤估算（日历未齐）")
            if annual:
                pending.add("年假工资缺少企业日历")
            return {
                c: segments[0][f"{k}_amount"]
                for c, k in zip(("AA", "AB", "AC"), "pam", strict=True)
            }, None
        if not req or req <= 0 or att is None:
            pending.add("出勤或企业日历")
            return {}, None
        if working is not None and len(working) != req:
            raise ValueError("封口与企业工作日历不一致。")
        statutory = statutory_for_spans(spans, paid_dates)
        if statutory is None and att < req and len(spans) == 1:
            pending.add("在职区间的法定计薪日待补")
            statutory = 0  # 备资仅列已知出勤对应的工资，待补状态保留到汇总。
        issues = []
        cols, _ = period_base_columns(
            segments,
            used,
            req,
            att,
            statutory,
            annual,
            approval=None,
            row=None,
            working=working,
            issues=issues,
        )
        from .monthly_salary_trial import humanize_salary_issue

        pending.update(humanize_salary_issue(msg) for msg in issues)
        return {c: cols[c] for c in ("AA", "AB", "AC", "AD", "AE") if cols[c] is not None}, cols[
            "O"
        ]
    except ValueError as err:
        from .monthly_salary_trial import humanize_salary_issue

        pending.add(humanize_salary_issue(str(err)))
        return {}, None


def _income(
    person,
    versions,
    start,
    end,
    work,
    req,
    paid,
    base,
    facts,
    ledger,
    adjustment,
    pending,
    origins,
    spans,
    retention_standard=None,
):
    """供数有某列即优先采纳，不和同一笔台账或保底重复相加。"""
    kind = spans[0].kind if len(spans) == 1 else None
    amounts = dict(base)
    referral, special, unchecked = ledger
    pid = person.pk
    for col, fallback in (("AJ", referral), ("AK", special)):
        if col in facts:
            amounts[col] = facts[col]
        elif pid in fallback:
            amounts[col] = fallback[pid]
            origins.add("一期已就绪奖励台账")
    if pid in unchecked and (unchecked[pid] != "周期性专项补贴月度资格" or "AK" not in facts):
        pending.add(unchecked[pid])
    for col, flag in (("AL", "commute_eligible"), ("AN", "retention_eligible")):
        eligible = facts.get(flag)
        if eligible is None and col == "AN" and versions:
            eligible = retention_at_month(
                versions[-1].profile, start, kind, bool(spans and spans[-1].last == end)
            )
        if eligible:
            if req and paid is not None:
                if col == "AL" and "commute_standard" in facts:
                    amounts[col] = ratio_amount(facts["commute_standard"] * paid, req)
                elif col == "AN" and retention_standard is not None:
                    amounts[col] = prorated_allowance(
                        eligible=True,
                        required_days=req,
                        paid_days=paid,
                        monthly_amount=retention_standard,
                    )
                else:
                    amounts[col] = prorated_allowance(
                        eligible=True, required_days=req, paid_days=paid
                    )
            else:
                pending.add("通勤或稳岗折算出勤")
        elif eligible is False:
            amounts[col] = ZERO
        elif any(s.kind == "INTERN" for s in spans):
            pending.add("补贴资格未发布")
    if "trainee_eligible" in facts:
        amounts["AP"] = (
            facts.get("trainee_standard", Decimal(200)) if facts["trainee_eligible"] else ZERO
        )
    else:
        pending.add("见习名单待核")
    for col in ("AH", "AI", "AO"):
        if col in facts:
            amounts[col] = facts[col]
    if "AH" not in facts and versions and spans:
        last = versions[-1]
        guarantee, until = last.pm_guaranteed_performance, last.pm_guaranteed_until
        if guarantee and until and until >= start:
            if until >= end:
                amounts["AH"] = guarantee
            elif work and req:
                amounts["AH"] = pm_guaranteed_commission(
                    commission=0,
                    monthly_guarantee=guarantee,
                    required_days=req,
                    covered_workdays=sum(d <= until for d in work),
                )
            else:
                pending.add("保底覆盖工作日")
            origins.add("档案 Offer 保底（非最终提成）")
    if "AH" not in facts or "AI" not in facts:
        pending.add("提成或绩效未齐（只计已就绪及保底）")
    if "AO" not in facts:
        pending.add("培训应发未发布")
    if adjustment:
        amounts.update(
            {
                col: adjustment[field]
                for col, field in FIELDS.items()
                if adjustment[field] is not None and col != "AS"
            }
        )
        origins.add("已核手工调整（现金应发不含 AS）")
    return amounts


@sensitive_variables()
@source_read_scope()
def collect(month, prior, extras):
    end = month.replace(day=monthrange(month.year, month.month)[1])
    work, paid_dates = payroll_calendar_dates(month, end)
    retention_standard = retention_standard_amount(month)
    cycle = PayrollAttendanceCycle.objects.filter(month=month).first()
    sealed = bool(cycle and cycle.status == "SEALED" and cycle.sealed_at)
    fusion = {r.person_id: r for r in cycle.fusion_rows.all()} if cycle else {}
    versions = defaultdict(list)
    profile_ids = set()
    for v in (
        PayrollProfileVersion.objects.filter(
            effective_from__lte=end, status__in=("EFFECTIVE", "CONFLICT_PENDING")
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
        .select_related("profile", "payroll_entity")
        .order_by("effective_from", "sort_order", "pk")
    ):
        versions[v.profile.person_id].append(v)
        profile_ids.add(v.profile_id)
    line_segs = defaultdict(list)
    if profile_ids:
        for seg in (
            PayrollLineSegment.objects.filter(profile_id__in=profile_ids, effective_from__lte=end)
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=month))
            .order_by("effective_from", "pk")
        ):
            line_segs[seg.profile_id].append(seg)
    project = _project_facts(month)
    functional = {
        r.person_id: r
        for r in FeishuPersonalAttendanceRead.objects.filter(month=month, state="SUCCESS")
        .order_by("person_id", "-read_at", "-pk")
        .distinct("person_id")
    }
    overrides = (
        {r.person_id: r for r in PayrollFunctionalAttendanceOverride.objects.filter(cycle=cycle)}
        if cycle
        else {}
    )
    ledger = _ledger_inputs(month)
    adjustments = {
        a["person_id"]: a
        for a in MonthlySalaryAdjustment.objects.filter(draft__cycle__month=month)
        .order_by("person_id", "-version")
        .distinct("person_id")
        .values("person_id", *FIELDS.values())
    }
    from ..models import CoverageFundContribution
    from .monthly_salary_trial import taxable_wages_for_people
    from .split_tax import confirmed_segment_people
    from .statutory_batches_read import (
        confirmed_deduction_context,
        confirmed_employer_fund_for_people,
    )

    posting_ids = set(
        PayrollStatutoryPosting.objects.filter(
            salary_month=month, batch__status="CONFIRMED"
        ).values_list("person_id", flat=True)
    )
    posting_ids.update(
        CoverageFundContribution.objects.filter(
            salary_month=month, contribution_type="BACKPAY", row__file__batch__status="CONFIRMED"
        ).values_list("person_id", flat=True)
    )
    posting_ids.update(confirmed_segment_people(month))
    proofs = confirmed_deduction_context(month, posting_ids)
    wages = taxable_wages_for_people(
        month, [pid for pid, ctx in proofs.items() if ctx["labor_wages"]]
    )
    postings = defaultdict(dict)
    pending_tax = set()
    for pid, ctx in proofs.items():
        postings[pid].update(ctx["values"])
        if (
            ctx.get("split_tax", {}).get("issue")
            or ctx.get("whole_tax", {}).get("issue")
            or ctx["labor_wages"]
            and ctx["labor_wages"] != {wages.get(pid)}
        ):
            postings[pid].pop("AV", None)
            pending_tax.add(pid)
    for pid, value in confirmed_employer_fund_for_people(month, posting_ids).items():
        postings[pid]["employer_fund"] = value
    published_ids, _ = published_people(month)
    ids = (
        set(fusion)
        | set(project)
        | set(functional)
        | set(overrides)
        | set(adjustments)
        | posting_ids
        | published_ids
        | set().union(*ledger)
        | set(
            Resignation.objects.filter(
                status="APPLIED", last_working_date__range=(month, end), person_id__isnull=False
            ).values_list("person_id", flat=True)
        )
    )
    # 即使新入职人员尚无薪资档案，也须列为待补。往月已离职人员不凭未关闭的主档推算满勤。
    employed = Q(person_type="INTERNAL", employment_status__in=("EMPLOYED", "LEAVING")) | Q(
        pk__in=versions
    )
    people = list(
        Person.objects.filter(
            Q(pk__in=ids) | (employed & (Q(hire_date__isnull=True) | Q(hire_date__lte=end)))
        )
        .select_related("position", "work_location_ref")
        .only(
            "person_id",
            "employee_no",
            "employment_type",
            "employment_status",
            "hire_date",
            "position__position_name",
            "work_location",
            "work_location_ref__name",
        )
        .order_by("pk")
    )
    pids = [p.pk for p in people]
    from .close_fund_exclusions import verified_noncontributors
    from .statutory_batches_read import reconciled_fund_payments

    if unposted_fund_ids := (set(pids) - posting_ids):
        _, unposted_incomplete = reconciled_fund_payments(month, unposted_fund_ids)
        for pid in unposted_incomplete:
            proofs.setdefault(pid, {"values": {}, "refs": {}, "labor_wages": set()})[
                "fund_incomplete"
            ] = True
    noncontributors = verified_noncontributors(month, pids)
    inputs = confirmed_source_inputs(month, pids)
    assignments = hr.payroll_period_assignments(pids, month, end)
    checked_leaves = {} if sealed else verified_leaves_before_seal(month, pids)
    leave_coverage = leave_coverage_for_month(month) if sealed else {}
    exits = hr.payroll_confirmed_exits(pids)
    eligibility = ready_flags(month, end, people, versions, assignments, exits)
    approved = {}
    if sealed:
        from .monthly_salary_trial import _build_trial_rows

        records = rates.rate_entries(cycle)
        selected = [p for p in people if str(p.pk) in records]
        for offset in range(0, len(selected), 100):
            for item in _build_trial_rows(
                cycle,
                rates.month_versions(month, end),
                selected[offset : offset + 100],
                month,
                end,
                with_deductions=False,
            ):
                approved[item["person_id"]] = item
    unit_social, social_state = (
        _unit_social_with_state(month, pids)
        if "employer_social" in extras
        else ({}, "NOT_PUBLISHED")
    )
    prev_month = previous(month)
    prior_social_summaries, active_social_pids = {}, set()
    if "employer_social" in extras and social_state == "NOT_PUBLISHED" and pids:
        from ..models import PayrollSocialMonthlySummary, PayrollSocialSecurityProfile

        prior_social_summaries = dict(
            PayrollSocialMonthlySummary.objects.filter(
                fee_month=prev_month, is_company_borne_overdue=False, person_id__in=pids
            )
            .values("person_id")
            .annotate(total=Sum("company_total"))
            .values_list("person_id", "total")
        )
        active_social_pids = set(
            PayrollSocialSecurityProfile.objects.filter(person_id__in=pids, status="INSURED")
            .filter(Q(start_month__isnull=True) | Q(start_month__lte=month))
            .filter(Q(stop_month__isnull=True) | Q(stop_month__gt=month))
            .values_list("person_id", flat=True)
        )
    prior_fund_postings, active_fund_estimates = {}, {}
    if "employer_fund" in extras and pids:
        from ..models.benefit_coverage import CoverageProfile

        prior_fund_postings = dict(
            PayrollStatutoryPosting.objects.filter(
                salary_month=prev_month,
                kind="FUND",
                batch__status="CONFIRMED",
                person_id__in=pids,
            )
            .values("person_id")
            .annotate(total=Sum("employer"))
            .values_list("person_id", "total")
        )
        for cp in CoverageProfile.objects.filter(
            kind="FUND", state="ACTIVE", person_id__in=pids
        ).only("person_id", "base", "employer_rate"):
            if cp.base is not None and cp.employer_rate is not None:
                active_fund_estimates[cp.person_id] = (cp.base * cp.employer_rate).quantize(
                    Decimal("0.01")
                )
    prior_by_person = locked_people(prior)
    entities_by_id = {e.pk: e for e in PayrollEntity.objects.filter(is_enabled=True).order_by("pk")}
    names = {pk: e.name for pk, e in entities_by_id.items()}
    entity_id_by_name = unique_entity_ids_by_name(names)
    contracts = (
        hr.payroll_latest_contract_companies(pids, start=month, end=end, include_conflicts=True)
        if pids
        else {}
    )
    rows = []
    published_or_posted = published_ids | posting_ids
    for person in people:
        pid = person.pk
        vv, facts = versions[pid], inputs[pid]
        if vv:
            resolved_id, resolved_name = resolve_latest_profile_entity(
                vv[-1], contracts.get(pid), entity_id_by_name
            )
            entity = entities_by_id.get(resolved_id) or (
                vv[-1].payroll_entity if resolved_id == vv[-1].payroll_entity_id else None
            )
            name = (resolved_name or (entity.name if entity else None)) or "发薪主体待核对"
        else:
            entity = None
            name = "发薪主体待核对"
        pending = set(facts.issues)
        exit_date = exits.get(pid)
        try:
            spans = employment_spans(assignments.get(pid, ()), month, end, person, exit_date)
        except ValueError as exc:
            pending.add(str(exc))
            spans = []
        if (
            exit_date
            and exit_date < month
            and pid not in published_or_posted
            and pid not in adjustments
            and not (
                project[pid]
                or pid in functional
                or pid in overrides
                or any(pid in group for group in ledger)
                or pid in fusion
                and any(
                    (
                        fusion[pid].total_attendance_days,
                        fusion[pid].project_performance_amount,
                        fusion[pid].project_extra_amount,
                        fusion[pid].leave_annual_days,
                    )
                )
            )
        ):
            continue
        records, coverage = checked_leaves.get(pid, (None, None))
        fused = fusion.get(pid)
        if sealed and fused:
            coverage = sealed_leave_coverage(
                fused, month, leave_coverage, cycle_version=cycle.version
            )
        elif pid in overrides:
            coverage = None
        req, att, annual, perf, extra, source = _attendance(
            spans,
            vv,
            month,
            end,
            work,
            fused,
            sealed,
            project[pid],
            functional.get(pid),
            overrides.get(pid),
            checked_leaves=records,
            coverage=coverage,
            line_segments=line_segs.get(vv[0].profile_id) if vv else None,
        )
        if coverage and annual is not None:
            facts.references["leave_coverage"] = (
                f"{coverage['source_ref']}@{coverage['version']}:{coverage['digest']}"
            )
        origins = {source}
        if pid in pending_tax:
            pending.add("本期分主体税单不齐或报税依据变化，非本期确认")
        if pid in approved:
            item = approved[pid]
            cols = item["columns"]
            base = {
                key: dec(cols[key])
                for key in ("AA", "AB", "AC", "AD", "AE")
                if cols[key] is not None
            }
            req, paid = dec(cols["L"]), dec(cols["O"])
            if len(base) != 5:
                pending.add("本期核准计薪依据或年假待补")
            if item.get("rate_approval"):
                facts.references["rate_approval"] = item["rate_approval"]
                origins.add("封口计薪核准件")
        else:
            base, paid = _base(
                spans, vv, month, end, work, paid_dates, req, att, annual, source, pending, origins
            )
        earned = dict(facts.values)
        for key in ("commute", "trainee"):
            flag, standard = f"{key}_eligible", f"{key}_standard"
            if flag not in earned and flag in eligibility[pid]:
                earned[flag] = eligibility[pid][flag]
                if standard in eligibility[pid]:
                    earned[standard] = eligibility[pid][standard]
                origins.add("工资期内见习／通勤资格")
        amounts = _income(
            person,
            vv,
            month,
            end,
            work,
            req,
            paid,
            base,
            earned,
            ledger,
            adjustments.get(pid),
            pending,
            origins,
            spans,
            retention_standard=retention_standard,
        )
        amounts.update(AF=perf, AG=extra)
        known_gross = rounded_sum(amounts.values()) if base or any(amounts.values()) else None
        if pid in approved and approved[pid]["columns"]["AU"] is not None:
            # 已核分段行已经过精确总额计算；不能用序列化后的展示列再决定半分方向。
            official = approved[pid]["columns"]
            known_gross = Decimal(official["AU"]) - Decimal(official["AS"])
        gross = known_gross if base and not pending else None
        values = {**facts.values, **postings[pid]}
        fund_proof = proofs.get(pid, {})
        fund_incomplete = bool(
            fund_proof.get("fund_incomplete")
            or fund_proof.get("employer_fund") != values.get("employer_fund")
        )
        if fund_incomplete:
            # 两次取数之间也可能确认新批次，不能拼接不同批次状态的个人与单位金额。
            values.pop("AZ", None)
            values.pop("employer_fund", None)
            pending.add("本期公积金实缴未齐，个人与单位合计待核")
        fund_conflict = False
        if decision := noncontributors.get(pid):
            if decision["conflict"]:
                fund_conflict = True
                values.pop("AZ", None)
                values.pop("employer_fund", None)
                pending.add("公积金非缴存声明与当期权威事实冲突")
            elif not fund_incomplete:
                values.update(AZ=ZERO, employer_fund=ZERO)
                origins.add("财务已核本月不适用公积金")
        fund_blocked = fund_incomplete or fund_conflict
        deductions = {}
        for col in DEDUCTIONS:
            value = values.get(col)
            if value is not None:
                origins.add(f"{LABELS[col]}：本期已确认")
            elif col in ("AW", "AX", "AY") and "insurance" in facts.blocked_sources:
                pending.add(f"{LABELS[col]}：本期实缴明细冲突或无法核验")
            elif col == "AZ" and fund_conflict:
                pass
            elif (
                value := prior_amount(prior_by_person[pid], person.employee_no, col)
            ) is not None and not (col == "AZ" and fund_incomplete and value == ZERO):
                origins.add(f"{LABELS[col]}：上月同人锁账 V{prior['version']}")
            else:
                value = None
                if not (col == "AZ" and fund_incomplete):
                    pending.add(f"{LABELS[col]}：无当期确认及上月同人基线")
            deductions[col] = value
        withheld = complete_sum(deductions.values()) if not fund_blocked else None
        known_withheld = (
            sum((v for v in deductions.values() if v is not None), ZERO)
            if any(v is not None for v in deductions.values())
            else None
        )
        net = gross - withheld if gross is not None and withheld is not None else None
        raw_known_withheld = complete_sum(deductions.values())
        known_net = (
            known_gross - raw_known_withheld
            if base and known_gross is not None and raw_known_withheld is not None
            else None
        )
        if known_net is not None and known_net < 0:
            pending.add("预估实发为负，须核对扣减归属")
            net = known_net = None
        if not entity:
            pending.add("发薪主体或月中切点待核")
        non_social_emp = (person.employment_type or "").strip().upper() in {
            "INTERN",
            "STUDENT_INTERN",
            "GRADUATE_INTERN",
            "PART_TIME",
            "REHIRED_RETIREE",
        }
        if "employer_social" in extras:
            if pid in unit_social:
                values["employer_social"] = unit_social[pid]
                origins.add("单位社保：本期已确认")
            elif social_state == "NOT_PUBLISHED" and "insurance" not in facts.blocked_sources:
                if (
                    prior_emp_soc := _prior_cost_sum(
                        prior_by_person[pid], person.employee_no, "employer_social"
                    )
                ) is not None:
                    values["employer_social"] = prior_emp_soc
                    origins.add(f"单位社保：上月同人锁账 V{prior['version']}")
                elif pid in prior_social_summaries:
                    values["employer_social"] = prior_social_summaries[pid]
                    origins.add("单位社保：上月已对账实缴基线")
                elif non_social_emp and pid not in active_social_pids:
                    values["employer_social"] = ZERO
                    origins.add("单位社保：非五险参保人群置零")
                else:
                    values["employer_social"] = None
            else:
                values["employer_social"] = None
        if "employer_fund" in extras and values.get("employer_fund") is None and not fund_blocked:
            if (
                prior_emp_fund := _prior_cost_sum(
                    prior_by_person[pid], person.employee_no, "employer_fund"
                )
            ) is not None:
                values["employer_fund"] = prior_emp_fund
                origins.add(f"单位公积金：上月同人锁账 V{prior['version']}")
            elif pid in prior_fund_postings:
                values["employer_fund"] = prior_fund_postings[pid]
                origins.add("单位公积金：上月已确认实缴基线")
            elif pid in active_fund_estimates:
                values["employer_fund"] = active_fund_estimates[pid]
                origins.add("单位公积金：在缴参保档案基数估算")
            elif non_social_emp and pid not in active_fund_estimates:
                values["employer_fund"] = ZERO
                origins.add("单位公积金：非公积金缴存人群置零")
        optional = {k: (deductions["AV"] if k == "income_tax" else values.get(k)) for k in extras}
        for k, value in optional.items():
            if value is None and k != "employer_liability":
                pending.add(f"附带项：{EXTRAS[k]}待补")
        rows.append(
            {
                "person_id": pid,
                "entity_id": entity.pk if entity else None,
                "entity_name": name,
                "gross": money(gross),
                "withheld": money(withheld),
                "net": money(net),
                "known_gross": money(known_gross),
                "known_withheld": money(known_withheld),
                "known_net": money(known_net),
                "pending": sorted(pending),
                "sources": sorted(origins),
                "components": {
                    k: format(v, "f") for k, v in {**amounts, **deductions}.items() if v is not None
                },
                "extras": {k: money(v) for k, v in optional.items()},
                "versions": [v.pk for v in vv],
                "source_refs": facts.references,
                "attendance_ref": f"{cycle.pk}@{cycle.version}" if fusion.get(pid) else None,
                "submitted_refs": [[pk, version] for pk, version, _ in project[pid]],
            }
        )
    unresolved = {}
    if missing_people := published_ids - set(pids):
        unresolved["已发布供数存在未关联主库人员"] = len(missing_people)
    missing_beneficiary = (
        PayrollSpecialSubsidyRecord.objects.filter(
            person__isnull=True, feishu_status="APPROVED", status="UNMATCHED_PERSON"
        )
        .filter(
            Q(first_payout_month=month)
            | Q(subsidy_kind="ONE_TIME", first_payout_month__isnull=True)
            | Q(subsidy_kind="RECURRING", first_payout_month__lt=month)
        )
        .filter(Q(last_payout_month__isnull=True) | Q(last_payout_month__gte=month))
        .count()
    )
    if missing_beneficiary:
        unresolved["当月专项补贴受益人待匹配（记录）"] = missing_beneficiary
    return rows, names, unresolved
