"""真实成本的来源只限审批结算和核定工资。内部聚合器不输出个人金额。"""

from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction

from django.db.models import Case, F, Q, When

from modules.integration.models import FinanceApprovalRecord
from modules.payroll import services as payroll

from ...models import ProjectOutputFact
from ..output_person_types import classify_output_person, external_billing_category
from ..output_trial_scope import trial_output_filter
from .approved_settlement import _approval_day
from .trial_costs import _windows


@dataclass
class ActualCost:
    known: Fraction = Fraction()
    company: Fraction = Fraction()
    activity: bool = False
    issues: set = field(default_factory=set)


def months(period):
    day = period.start.replace(day=1)
    while day <= period.end:
        yield day
        if day.year == 9999 and day.month == 12:
            break
        day = date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def salary_share(facts, person, day, hours, month_hours, day_hours):
    if facts["status"] != "AVAILABLE" or person is None:
        return None
    monthly = facts["monthly"].get((person, day.replace(day=1)))
    daily = facts["daily"].get((person, day))
    if (daily is None) == (monthly is None):
        return None
    amount, denominator = (monthly, month_hours) if daily is None else (daily, day_hours)
    return Fraction(amount) * Fraction(hours) / Fraction(denominator) if denominator else None


def _add_approval_costs(costs, ids, windows, period, months_in_period, selected_day, payments):
    # A later generation may adopt an immutable fact created by an earlier one.
    # Read the fact and its completion marker together, including missing markers.
    records = (
        payments.filter(project_id__in=ids, approval_type="PROJECT_PAYMENT", conclusion="APPROVED")
        .annotate(
            current=Case(
                When(
                    parttimeapprovalcost__project_id=F("project_id"),
                    parttimeapprovalcostprocessing__state="SUCCEEDED",
                    parttimeapprovalcostprocessing__generation=F("approved_generation"),
                    then=True,
                ),
                default=False,
            )
        )
        .filter(
            Q(current=False)
            | Q(parttimeapprovalcost__cost_date__isnull=True)
            | Q(parttimeapprovalcost__cost_date__range=(period.start, period.end))
        )
        .values_list(
            "project_id",
            "current",
            "parttimeapprovalcost__cost_date",
            "parttimeapprovalcost__amount",
            "parttimeapprovalcost__currency",
            "approved_snapshot__application__source_end_time",
        )
    )
    for pk, current, day, amount, currency, stamp in records:
        if not current:
            approval_day = _approval_day(stamp)
            affected = (
                months_in_period
                if approval_day is None
                else {
                    d.replace(day=1)
                    for d in (approval_day, day)
                    if d
                    and period.start <= d <= period.end
                    and (not selected_day or selected_day(pk, d))
                }
            )
            for month in affected:
                costs[pk, month].issues.add("incomplete:approval_cost_processing")
            continue
        if day and selected_day and not selected_day(pk, day):
            continue
        for month in [day.replace(day=1)] if day else months_in_period:
            unit = costs[pk, month]
            unit.activity = True
            if day is None:
                unit.issues.add("incomplete:approval_cost_date")
            elif currency != "CNY":
                unit.issues.add("incompatible:approval_cost_currency")
            elif (
                (window := windows.get(pk))
                and window.end
                and day <= window.end
                and window.start is None
            ):
                unit.issues.add("trial:start_missing")
            elif window and window.start and window.start <= day <= window.end:
                unit.company += Fraction(amount)
            else:
                unit.known += Fraction(amount)


def actual_costs(projects, period, *, selected_day=None, payments=None, wages_only=False):
    ids = {p.pk for p in projects}
    costs = defaultdict(ActualCost)
    windows = _windows(ids)
    months_in_period = list(months(period))
    _add_approval_costs(
        costs,
        ids,
        windows,
        period,
        months_in_period,
        selected_day,
        FinanceApprovalRecord.objects if payments is None else payments,
    )
    from ..output_type_rejections import rejected_fact_ids_for_facts

    attendance = ProjectOutputFact.objects.filter(
        trial_output_filter(),
        record_kind="DETAIL",
        attendance_hours__gt=0,
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
    ).exclude(project__projectoutputconfiguration__source_status="DISABLED")
    period_facts = list(
        attendance.filter(
            project_id__in=ids, work_date__range=(period.start, period.end)
        ).select_related("person")
    )
    rejected_period_ids = rejected_fact_ids_for_facts(period_facts)
    internal = []
    for fact in period_facts:
        if fact.pk in rejected_period_ids:
            continue
        day = fact.work_date
        if selected_day and not selected_day(fact.project_id, day):
            continue
        unit = costs[fact.project_id, day.replace(day=1)]
        unit.activity = True
        kind = classify_output_person(
            fact, fact.person.person_type if fact.person_id else None
        ).kind
        if kind == "internal":
            internal.append((fact.project_id, fact.person_id, day, fact.attendance_hours))
        elif kind != "external":
            unit.issues.add("unknown:source_kind")
        elif external_billing_category(fact) != "兼职" and fact.work_type != "兼职":
            unit.issues.add("missing:external_settlement")
    people = {person for _, person, _, _ in internal if person is not None}
    wages = payroll.approved_pay_facts(people, months_in_period)
    daily_hours, monthly_hours = defaultdict(Fraction), defaultdict(Fraction)
    if people and wages["status"] == "AVAILABLE":
        # 分母按人员取完整自然月，不能被当前项目或可见范围截短。
        last = period.end.replace(day=monthrange(period.end.year, period.end.month)[1])
        month_facts = list(
            attendance.filter(
                person_id__in=people, work_date__range=(months_in_period[0], last)
            ).select_related("person")
        )
        rejected_month_ids = rejected_fact_ids_for_facts(month_facts)
        for fact in month_facts:
            if fact.pk in rejected_month_ids:
                continue
            if classify_output_person(fact, fact.person.person_type).kind == "internal":
                daily_hours[fact.person_id, fact.work_date] += Fraction(fact.attendance_hours)
                monthly_hours[fact.person_id, fact.work_date.replace(day=1)] += Fraction(
                    fact.attendance_hours
                )
    if wages_only:
        frozen, missing_wages = payroll.approved_project_wages(ids, period.start, period.end)
        for project_id, day in missing_wages:
            if not selected_day or selected_day(project_id, day):
                unit = costs[project_id, day.replace(day=1)]
                unit.activity = True
                unit.issues.add("missing:approved_pay")
    else:
        frozen = payroll.approved_project_costs(ids, period.start, period.end)
    for (project_id, day), amount in frozen.items():
        if selected_day and not selected_day(project_id, day):
            continue
        unit = costs[project_id, day.replace(day=1)]
        unit.activity = True
        window = windows.get(project_id)
        if window and window.end and day <= window.end and window.start is None:
            unit.issues.add("trial:start_missing")
        elif window and window.start and window.end and window.start <= day <= window.end:
            unit.company += Fraction(amount)
        else:
            unit.known += Fraction(amount)
    for pk, person, day, hours in internal:
        month = day.replace(day=1)
        if (person, month) in wages.get("frozen", set()):
            continue  # 已使用锁账时的不可变分摊，不把当前工时再乘一次。
        unit = costs[pk, month]
        amount = salary_share(
            wages, person, day, hours, monthly_hours[person, month], daily_hours[person, day]
        )
        window = windows.get(pk)
        if amount is None:
            unit.issues.add("missing:approved_pay")
        elif window and window.end and day <= window.end and window.start is None:
            unit.issues.add("trial:start_missing")
        elif window and window.start and window.start <= day <= window.end:
            unit.company += amount
        else:
            unit.known += amount
    return costs


def actual_period(actor, projects, period, *, auth, missing_sources, company=False):
    """按同一组已授权项目和任期计算。出勤分母仍取完整月份，汇总不包含个人薪资。"""
    from modules.iam.services import finance_authorization, finance_field_access

    from ..project_read_authorization import ProjectReadAuthorization
    from ..settlement_access import operation_allowed
    from .access import _denied, _matches, _scope
    from .amount_access import standing_amount_permissions
    from .approved_settlement import visible_settlements
    from .dashboard import _metric
    from .settlement_periods import income_facts

    if not projects or _scope(auth, "view_operating_finance") == "none":
        return None
    payments = visible_settlements(actor)
    if payments is None:
        return None
    fields = finance_authorization(actor)
    person_id = auth["routing_subject"]["person_id"]
    context = ProjectReadAuthorization(actor, snapshot={**auth, "person_id": person_id})
    selected = {}
    for project in projects:
        if not (
            _matches(_scope(auth, "view_operating_finance"), project.pm_id, person_id)
            and all(standing_amount_permissions(project, auth).values())
            and not _denied(auth, "view_quotation", project.pm_id)
            and all(
                operation_allowed(actor, project, "annotation." + code, authorization=context)
                for code in ("view_acceptance", "view_settlement_invoice")
            )
        ):
            continue
        access = finance_field_access(
            actor, "invoice", owner_person_id=project.pm_id, context=fields
        )
        if all(access[key]["read"] == "full" for key in ("amount", "net_amount")):
            selected[project.pk] = project
    if not selected:
        return None

    def selected_day(pk, day):
        project = selected[pk]
        return not getattr(project, "operating_segment_only", False) or any(
            span.start <= day <= span.end for span in project.operating_segments
        )

    income = income_facts(selected, period, selected_day=selected_day)
    costs = actual_costs(
        selected.values(), period, selected_day=selected_day, payments=payments, wages_only=True
    )
    accepted = sum((Fraction(row.acceptance) for row in income.values()), Fraction())
    invoiced = sum((Fraction(row.output) for row in income.values()), Fraction())
    project_cost = sum((row.known for row in costs.values()), Fraction())
    company_cost = sum((row.company for row in costs.values()), Fraction())
    acceptance_issues = sorted({i for row in income.values() for i in row.issues["acceptance"]})
    invoice_issues = sorted({i for row in income.values() for i in row.issues["output"]})
    cost_issues = sorted({i for row in costs.values() for i in row.issues})
    from ...models import ProjectOutputConfiguration
    from ...project_status import TERMINAL_PROJECT_STATUSES

    active_selected = {
        pk
        for pk, p in selected.items()
        if not (
            p.status in (TERMINAL_PROJECT_STATUSES | {"FINAL_DELIVERED"})
            and p.ended_on
            and p.ended_on < period.start
        )
    }
    configured = set(
        ProjectOutputConfiguration.objects.filter(project_id__in=active_selected)
        .exclude(source_status="DISABLED")
        .exclude(logical_source_id="")
        .values_list("project_id", flat=True)
    )
    if missing_sources.intersection(selected) or (active_selected - configured):
        cost_issues.append("missing:actual_attendance_source")
    profit_issues = [*acceptance_issues, *cost_issues]
    data = {
        "acceptance_net": _metric(
            accepted, not acceptance_issues, acceptance_issues, True, subtotal=accepted
        ),
        "invoiced_net": _metric(
            invoiced, not invoice_issues, invoice_issues, True, subtotal=invoiced
        ),
        "cost": _metric(project_cost, not cost_issues, cost_issues, True, subtotal=project_cost),
        "company_borne_cost": _metric(
            company_cost, not cost_issues, cost_issues, True, subtotal=company_cost
        ),
        "profit": _metric(accepted - project_cost, not profit_issues, profit_issues, True),
    }
    data["partial"] = len(selected) != len(projects) or any(
        getattr(p, "operating_hidden", False) for p in selected.values()
    )
    if company:
        # 项目行只含本项目承担费用。公司总额只加回一次转归的真实成本。
        total = project_cost + company_cost
        data["cost_including_company"] = _metric(
            total, not cost_issues, cost_issues, True, subtotal=total
        )
        data["profit_including_company"] = _metric(
            accepted - total, not profit_issues, profit_issues, True
        )
    return data
