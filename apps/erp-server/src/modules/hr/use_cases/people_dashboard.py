"""只读人事看板的来源契约、期间口径和事实聚合。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from django.db.models import QuerySet
from django.utils import timezone
from ninja.errors import HttpError

from ..models import EmploymentAssignment, Person, PersonnelChange, Resignation
from ..schemas import (
    PeopleDashboardDetail,
    PeopleDashboardDetailsPage,
    PeopleDashboardDetailsQuery,
    PeopleDashboardGroup,
    PeopleDashboardIssue,
    PeopleDashboardOut,
    PeopleDashboardQuery,
    PeopleDashboardTrendPoint,
)
from .people import require_people_admin


@dataclass(frozen=True)
class FieldSource:
    source: str
    status: Literal["VERIFIED", "NEEDS_CONFIRMATION"] = "VERIFIED"


@dataclass(frozen=True)
class DashboardFact:
    person_id: int
    employee_no: str | None
    name: str
    event_type: Literal["ACTIVE", "HIRE", "LEAVE"]
    business_date: date
    cycle_start: date | None = None
    cycle_end: date | None = None
    department_id: int | None = None
    department_name: str | None = None
    position_id: int | None = None
    position_name: str | None = None
    employment_type: str | None = None
    source_id: int | None = None
    source_type: str = "ASSIGNMENT"
    source_version: int | None = None


def dashboard_field_sources() -> dict[str, FieldSource | str]:
    """Return the approved source mapping used by the dashboard contract."""
    return {
        "employee_no": "hr.Person.employee_no",
        "name": "hr.Person.name",
        "employment_status": "hr.Person.employment_status",
        "department_current": "hr.Person.organization",
        "department_history": "hr.EmploymentAssignment.department_name_snapshot",
        "position_current": "hr.Person.position",
        "position_history": "hr.EmploymentAssignment.position_name_snapshot",
        "employment_type_current": "hr.Person.employment_type",
        "employment_type": FieldSource("feishu.fldoawCl3d/employment_type", "NEEDS_CONFIRMATION"),
        "employment_type_history": "hr.EmploymentAssignment.employment_type",
        "hire_date": FieldSource("hr.Person.hire_date", "NEEDS_CONFIRMATION"),
        "training_day_one": FieldSource(
            "hr.candidate_samples.training_schedule.day_one", "NEEDS_CONFIRMATION"
        ),
        "last_working_date": "hr.Resignation.last_working_date",
        "approval_effective_at": "hr.PersonnelChange.effective_at",
        "source_version": "hr.PersonnelChange.result_version",
    }


def normalize_period(
    preset: str,
    *,
    today: date,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[date, date]:
    if preset == "today":
        return today, today
    if preset == "week":
        return today - timedelta(days=today.weekday()), today
    if preset == "month":
        return today.replace(day=1), today
    if preset == "year":
        return today.replace(month=1, day=1), today
    if preset == "all":
        if date_from is None or date_to is None:
            raise ValueError("全部日期需要明确可用数据范围")
        return date_from, date_to
    if preset != "custom" or date_from is None or date_to is None:
        raise ValueError("请选择有效统计期间")
    if date_from > date_to:
        raise ValueError("日期起点不能晚于终点")
    if date_to > today:
        raise ValueError("结束日期不能晚于今天")
    return date_from, date_to


def summarize_facts(facts: list[DashboardFact], date_from: date, date_to: date) -> dict:
    active_ids = {
        row.person_id
        for row in facts
        if row.event_type == "ACTIVE"
        and row.business_date == date_to
        and (row.cycle_end is None or row.cycle_end >= date_to)
    }
    hire_rows = [
        row
        for row in facts
        if row.event_type == "HIRE" and date_from <= row.business_date <= date_to
    ]
    leave_rows = [
        row
        for row in facts
        if row.event_type == "LEAVE" and date_from <= row.business_date <= date_to
    ]
    return {
        "active_people": len(active_ids),
        "active_ids": active_ids,
        "hire_people": len({row.person_id for row in hire_rows}),
        "hire_events": len(hire_rows),
        "leave_people": len({row.person_id for row in leave_rows}),
        "leave_events": len(leave_rows),
    }


def dashboard_source_status() -> Literal["AVAILABLE", "PARTIAL", "NEEDS_CONFIRMATION"]:
    sources = dashboard_field_sources().values()
    needs_confirmation = any(
        isinstance(source, FieldSource) and source.status == "NEEDS_CONFIRMATION"
        for source in sources
    )
    return "NEEDS_CONFIRMATION" if needs_confirmation else "AVAILABLE"


def facts_for_dashboard(
    facts: list[DashboardFact],
    *,
    source_status: Literal["AVAILABLE", "PARTIAL", "NEEDS_CONFIRMATION"],
) -> list[DashboardFact]:
    if source_status == "AVAILABLE":
        return facts
    return [row for row in facts if row.event_type != "HIRE"]


def _visible_people(actor) -> QuerySet:
    from modules.iam.services import (
        business_permissions_enabled,
        business_read_scope,
        require_business_permission,
    )

    if not business_permissions_enabled():
        require_people_admin(actor)
        return Person.objects.all()
    require_business_permission(actor, "hr.view_people_dashboard")
    dashboard_scope = business_read_scope(actor, "hr.view_people_dashboard")
    people_scope = business_read_scope(actor, "hr.view_people")
    history_scope = business_read_scope(actor, "hr.view_assignment_history")
    return Person.objects.filter(
        dashboard_scope.people_filter(),
        people_scope.people_filter(),
        history_scope.people_filter(),
    )


def _assignment_for_day(rows: list[EmploymentAssignment], business_day: date):
    candidates = [
        row
        for row in rows
        if row.effective_from <= business_day
        and (row.effective_to is None or row.effective_to >= business_day)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: (row.effective_from, row.assignment_id))


def _assignment_values(assignment, person):
    if assignment is None:
        return {
            "department_id": None,
            "department_name": None,
            "position_id": None,
            "position_name": None,
            "employment_type": None,
        }
    return {
        "department_id": assignment.organization_id,
        "department_name": assignment.department_name_snapshot,
        "position_id": assignment.position_id,
        "position_name": assignment.position_name_snapshot,
        "employment_type": assignment.employment_type,
    }


def _verified_hire_date(person):
    hire_date = dashboard_field_sources()["hire_date"]
    if isinstance(hire_date, FieldSource) and hire_date.status != "VERIFIED":
        return None
    return person.hire_date


def _cycle_start(person, assignment, business_day):
    hire_date = _verified_hire_date(person)
    if hire_date is not None and hire_date <= business_day:
        return hire_date
    return None


def _valid_resignations(person_ids):
    rows = (
        Resignation.objects.filter(
            person_id__in=person_ids,
            status="APPLIED",
            change__status="APPLIED",
            change__change_type="RESIGNATION",
            change__approval_evidence__approval_status="APPROVED",
            change__approval_evidence__reverted=False,
        )
        .select_related("change")
        .order_by("person_id", "-last_working_date", "-pk")
    )
    latest = {}
    unique_rows = []
    seen_dates = set()
    for row in rows:
        latest.setdefault(row.person_id, row)
        key = (row.person_id, row.last_working_date)
        if key not in seen_dates:
            seen_dates.add(key)
            unique_rows.append(row)
    return unique_rows, latest


def _issue(counter, code, message, amount=1):
    counter[code, message] += amount


def _issue_rows(counter):
    return [
        PeopleDashboardIssue(code=code, count=count, message=message)
        for (code, message), count in sorted(counter.items())
    ]


def _facts(actor, date_from: date, date_to: date):
    people = list(
        _visible_people(actor).select_related("organization", "position").order_by("person_id")
    )
    people_by_id = {person.pk: person for person in people}
    person_ids = [person.pk for person in people]
    assignments = list(
        EmploymentAssignment.objects.filter(person_id__in=person_ids, is_primary=True).order_by(
            "person_id", "effective_from", "assignment_id"
        )
    )
    assignment_source_versions = {}
    for change in PersonnelChange.objects.filter(
        assignment_id__in=[row.assignment_id for row in assignments],
        result_version__isnull=False,
    ).order_by("-id"):
        assignment_source_versions.setdefault(change.assignment_id, change.result_version)
    assignment_map = defaultdict(list)
    for assignment in assignments:
        assignment_map[assignment.person_id].append(assignment)
    resignation_rows, latest_resignation = _valid_resignations(person_ids)
    issues = defaultdict(int)
    facts = []
    active_statuses = {Person.EmploymentStatus.EMPLOYED, Person.EmploymentStatus.LEAVING}

    for person in people:
        person_assignments = assignment_map[person.pk]
        if person.employment_status is None:
            _issue(issues, "employment_status_missing", "人员缺少可核实的在职状态")
            continue
        if person.employment_status in active_statuses and person.hire_date is None:
            _issue(issues, "hire_date_missing", "部分人员缺少可核实的入职日期")
        if person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING:
            continue

        resignation = latest_resignation.get(person.pk)
        last_working_date = resignation.last_working_date if resignation else None
        if person.employment_status == Person.EmploymentStatus.LEFT and last_working_date is None:
            _issue(issues, "last_working_date_missing", "已离职人员缺少可核实的最后工作日")
        excluded_from_active = (
            person.employment_status == Person.EmploymentStatus.LEFT and last_working_date is None
        ) or (last_working_date is not None and last_working_date < date_to)
        if excluded_from_active:
            pass
        else:
            assignment = _assignment_for_day(person_assignments, date_to)
            if assignment is None:
                _issue(issues, "assignment_history_missing", "人员缺少结束日有效任职履历")
            values = _assignment_values(assignment, person)
            facts.append(
                DashboardFact(
                    person_id=person.pk,
                    employee_no=person.employee_no,
                    name=person.name,
                    event_type="ACTIVE",
                    business_date=date_to,
                    cycle_start=_cycle_start(person, assignment, date_to),
                    cycle_end=last_working_date,
                    **values,
                    source_id=assignment.assignment_id if assignment else None,
                    source_type="ASSIGNMENT" if assignment else "PERSON_CURRENT",
                    source_version=assignment_source_versions.get(assignment.assignment_id)
                    if assignment
                    else None,
                )
            )

        if person.hire_date is not None and date_from <= person.hire_date <= date_to:
            assignment = _assignment_for_day(person_assignments, person.hire_date)
            values = _assignment_values(assignment, person)
            facts.append(
                DashboardFact(
                    person_id=person.pk,
                    employee_no=person.employee_no,
                    name=person.name,
                    event_type="HIRE",
                    business_date=person.hire_date,
                    cycle_start=person.hire_date,
                    **values,
                    source_type="PERSON_HIRE_DATE",
                )
            )

    for resignation in resignation_rows:
        business_day = resignation.last_working_date
        if business_day is None or not date_from <= business_day <= date_to:
            continue
        person = people_by_id.get(resignation.person_id)
        if person is None:
            continue
        assignment = _assignment_for_day(assignment_map[person.pk], business_day)
        if assignment is None:
            _issue(issues, "assignment_history_missing", "离职事件缺少对应任职履历")
        values = _assignment_values(assignment, person)
        facts.append(
            DashboardFact(
                person_id=person.pk,
                employee_no=person.employee_no,
                name=person.name,
                event_type="LEAVE",
                business_date=business_day,
                cycle_start=_cycle_start(person, assignment, business_day),
                cycle_end=business_day,
                **values,
                source_id=resignation.change_id,
                source_type="RESIGNATION",
                source_version=resignation.change.result_version,
            )
        )
    return facts, issues, people, assignments


def _source_fields():
    fields = dashboard_field_sources()
    return {
        key: value.source if isinstance(value, FieldSource) else value
        for key, value in fields.items()
    }


def _source_field_status():
    return {
        key: value.status if isinstance(value, FieldSource) else "VERIFIED"
        for key, value in dashboard_field_sources().items()
    }


def _bucket_start(value: date, granularity: str):
    if granularity == "day":
        return value
    if granularity == "week":
        return value - timedelta(days=value.weekday())
    return value.replace(day=1)


def _next_bucket(value: date, granularity: str):
    if granularity == "day":
        return value + timedelta(days=1)
    if granularity == "week":
        return value + timedelta(days=7)
    return (value.replace(day=28) + timedelta(days=4)).replace(day=1)


def _trend(facts, date_from, date_to, granularity):
    starts = []
    current = _bucket_start(date_from, granularity)
    while current <= date_to:
        starts.append(current)
        current = _next_bucket(current, granularity)
    result = []
    for start in starts:
        end = min(date_to, _next_bucket(start, granularity) - timedelta(days=1))
        bucket_start = max(start, date_from)
        result.append(
            PeopleDashboardTrendPoint(
                period_start=bucket_start,
                period_end=end,
                hire_people=len(
                    {
                        row.person_id
                        for row in facts
                        if row.event_type == "HIRE" and bucket_start <= row.business_date <= end
                    }
                ),
                leave_people=len(
                    {
                        row.person_id
                        for row in facts
                        if row.event_type == "LEAVE" and bucket_start <= row.business_date <= end
                    }
                ),
            )
        )
    return result


def _dimension_value(row, dimension):
    if dimension == "department":
        return row.department_id, row.department_name
    if dimension == "position":
        return row.position_id, row.position_name
    return row.employment_type, row.employment_type


def _structure(active_facts, dimension):
    dimension_source = dashboard_field_sources().get("employment_type")
    dimension_unverified = (
        dimension == "employment_type"
        and isinstance(dimension_source, FieldSource)
        and dimension_source.status == "NEEDS_CONFIRMATION"
    )
    groups = {}
    for row in active_facts:
        identifier, label = _dimension_value(row, dimension)
        if identifier is None or identifier == "":
            key, display, state = f"{dimension}:unfilled", "未填写", "UNFILLED"
        elif not label:
            key, display, state = f"{dimension}:{identifier}", "历史待核实", "HISTORY_UNVERIFIED"
        else:
            key, display, state = (
                f"{dimension}:{identifier}",
                label,
                "HISTORY_UNVERIFIED" if dimension_unverified else "VALID",
            )
        groups.setdefault((key, display, state), set()).add(row.person_id)
    total = len({row.person_id for row in active_facts})
    return [
        PeopleDashboardGroup(
            key=key,
            label=label,
            people_count=len(person_ids),
            ratio=(len(person_ids) / total if total else 0),
            state=state,
        )
        for (key, label, state), person_ids in sorted(groups.items(), key=lambda item: item[0][1])
    ]


def _period(query: PeopleDashboardQuery, today: date, visible_people):
    if query.preset != "all":
        return normalize_period(
            query.preset,
            today=today,
            date_from=query.date_from,
            date_to=query.date_to,
        )
    dates = [hire_date for person in visible_people if (hire_date := _verified_hire_date(person))]
    dates.extend(
        EmploymentAssignment.objects.filter(
            person_id__in=[person.pk for person in visible_people]
        ).values_list("effective_from", flat=True)
    )
    start = min(dates) if dates else today
    return start, today


def _query_result(actor, query: PeopleDashboardQuery):
    today = timezone.localdate()
    visible_people = list(_visible_people(actor).only("person_id", "hire_date"))
    try:
        date_from, date_to = _period(query, today, visible_people)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from exc
    facts, issues, _, _ = _facts(actor, date_from, date_to)
    source_status = dashboard_source_status()
    if issues:
        source_status = "PARTIAL"
    facts = facts_for_dashboard(facts, source_status=source_status)
    summary = summarize_facts(facts, date_from, date_to)
    active_facts = [row for row in facts if row.event_type == "ACTIVE"]
    return date_from, date_to, facts, issues, summary, active_facts, source_status


def people_dashboard(actor, query: PeopleDashboardQuery):
    date_from, date_to, facts, issues, summary, active_facts, source_status = _query_result(
        actor, query
    )
    issue_rows = _issue_rows(issues)
    cards = {
        "active": {"people_count": summary["active_people"], "event_count": 0},
        "hire": {"people_count": summary["hire_people"], "event_count": summary["hire_events"]},
        "leave": {"people_count": summary["leave_people"], "event_count": summary["leave_events"]},
    }
    return PeopleDashboardOut(
        period={
            "date_from": date_from,
            "date_to": date_to,
            "available_until": timezone.localdate(),
            "timezone": "Asia/Shanghai",
        },
        computed_at=timezone.now(),
        data_state="INCOMPLETE" if issue_rows or source_status != "AVAILABLE" else "COMPLETE",
        source_status=source_status,
        source_fields=_source_fields(),
        source_field_status=_source_field_status(),
        cards=cards,
        dimension=query.dimension,
        structure=_structure(active_facts, query.dimension),
        trend=_trend(facts, date_from, date_to, query.granularity),
        issues=issue_rows,
    )


def _detail_row(row: DashboardFact):
    return PeopleDashboardDetail(
        person_id=row.person_id,
        employee_no=row.employee_no,
        name=row.name,
        event_type=row.event_type,
        business_date=row.business_date,
        period=row.business_date.strftime("%Y-%m"),
        on_duty_days=(row.business_date - row.cycle_start).days + 1
        if row.cycle_start and row.cycle_start <= row.business_date
        else None,
        department_id=row.department_id,
        department_name=row.department_name,
        position_id=row.position_id,
        position_name=row.position_name,
        employment_type=row.employment_type,
        source_type=row.source_type,
        source_id=row.source_id,
        source_version=row.source_version,
        validity=(
            "UNFILLED"
            if row.department_id is None and row.position_id is None and not row.employment_type
            else "HISTORY_UNVERIFIED"
            if (
                (row.department_id and not row.department_name)
                or (row.position_id and not row.position_name)
                or (
                    row.employment_type
                    and isinstance(dashboard_field_sources()["employment_type"], FieldSource)
                    and dashboard_field_sources()["employment_type"].status == "NEEDS_CONFIRMATION"
                )
            )
            else "VALID"
        ),
    )


def people_dashboard_details(actor, query: PeopleDashboardDetailsQuery):
    date_from, date_to, facts, issues, _, _, source_status = _query_result(actor, query)
    wanted_type = {"active": "ACTIVE", "hire": "HIRE", "leave": "LEAVE"}[query.event_type]
    rows = [
        row
        for row in facts
        if row.event_type == wanted_type
        and (wanted_type == "ACTIVE" or date_from <= row.business_date <= date_to)
    ]
    rows.sort(key=lambda row: (row.business_date, row.person_id, row.source_id or 0), reverse=True)
    people_count = len({row.person_id for row in rows})
    return PeopleDashboardDetailsPage(
        count=len(rows),
        people_count=people_count,
        data_state="INCOMPLETE" if issues or source_status != "AVAILABLE" else "COMPLETE",
        issues=_issue_rows(issues),
        items=[_detail_row(row) for row in rows[query.offset : query.offset + query.limit]],
    )
