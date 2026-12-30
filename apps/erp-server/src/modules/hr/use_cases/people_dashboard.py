"""只读人事看板的来源契约、期间口径和事实聚合。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations
from typing import Literal
from zoneinfo import ZoneInfo

from django.db.models import Max, Q, QuerySet
from django.utils import timezone
from ninja.errors import HttpError

from ..models import (
    EmploymentAssignment,
    PendingOnboarding,
    Person,
    PersonnelChange,
    Resignation,
)
from ..schemas import (
    PeopleDashboardDetail,
    PeopleDashboardDetailsPage,
    PeopleDashboardDetailsQuery,
    PeopleDashboardGroup,
    PeopleDashboardIssue,
    PeopleDashboardIssueObject,
    PeopleDashboardOut,
    PeopleDashboardQuery,
    PeopleDashboardTrendPoint,
)
from .assignment_validation import valid_employee
from .employment_types import employment_type_display, normalize_onboarding_employment_type
from .people import require_people_admin
from .people_dashboard_audit import audit_read_failures

BJ = ZoneInfo("Asia/Shanghai")
# 每类问题最多列出的待核实对象；计数仍按全部问题累计。
ISSUE_OBJECT_LIMIT = 20
ROSTER_EMPLOYMENT_TYPE_REVIEW = "roster_employment_type_review"

Attribution = Literal["ASSIGNMENT", "PERSON_CURRENT", "MISSING"]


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
    # 部门/职位/类型的归属依据：业务日任职履历、当天的人员当前资料，或缺失待核实。
    attribution: Attribution = "ASSIGNMENT"
    person_created_on: date | None = None
    label_as_of: date | None = None


@dataclass(frozen=True)
class ResignationFact:
    """已通过且未撤销审批或已核实历史来源对应的一条离职结果。"""

    person_id: int
    last_working_date: date
    change_id: int | None
    evidence_id: int | None
    source_type: Literal[
        "RESIGNATION",
        "RESIGNATION_SCHEDULED",
        "FEISHU_RESIGNATION_APPROVAL",
        "FEISHU_PERSONNEL_SOURCE",
    ]
    source_version: int | None
    # 同一审批多条结果时的取舍顺序：已生效优先，其次结果版本，最后变动编号。
    rank: tuple[int, int, int]


@dataclass
class DashboardSources:
    people: list
    people_by_id: dict
    assignment_map: dict
    assignments: list
    assignment_versions: dict
    resignations: list[ResignationFact]
    latest_resignation: dict[int, ResignationFact]
    # 与统计期间无关的来源异常，每次构建事实时重新计入问题清单。
    anomalies: list[dict]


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
        "hire_date": FieldSource("hr.Person.hire_date", "VERIFIED"),
        "training_day_one": FieldSource("hr.ProjectTrainingEnrollment.started_on", "VERIFIED"),
        "last_working_date": "hr.Resignation.last_working_date",
        "approval_effective_at": "hr.PersonnelChange.effective_at",
        "source_version": "hr.PersonnelChange.result_version",
        "person_created_at": "hr.Person.created_at",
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


def facts_for_dashboard(facts: list[DashboardFact]) -> list[DashboardFact]:
    field_status = _source_field_status()
    if all(field_status[key] == "VERIFIED" for key in ("hire_date", "training_day_one")):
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


def _day_candidates(rows: list[EmploymentAssignment], business_day: date):
    return [
        row
        for row in rows
        if row.effective_from <= business_day
        and (row.effective_to is None or row.effective_to >= business_day)
    ]


def _assignment_for_day(rows: list[EmploymentAssignment], business_day: date):
    candidates = _day_candidates(rows, business_day)
    if not candidates:
        return None
    return max(candidates, key=lambda row: (row.effective_from, row.assignment_id))


def _overlapping_assignment_ids(candidates) -> list[int]:
    """Segments sharing real time; a handoff (end == next start) or a zero-length day is not one."""
    overlapping = set()
    for first, second in combinations(candidates, 2):
        start = max(first.effective_from, second.effective_from)
        end = min(first.effective_to or date.max, second.effective_to or date.max)
        if start < end:
            overlapping.update((first.assignment_id, second.assignment_id))
    return sorted(overlapping)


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


def _attributed_values(assignment, person, business_day: date, today: date):
    """履历优先；仅当业务日就是今天时，人员当前资料才代表当天归属，历史缺失不回填当前值。"""
    if assignment is not None:
        return _assignment_values(assignment, person), "ASSIGNMENT"
    if business_day == today:
        return {
            "department_id": person.organization_id,
            "department_name": person.organization.organization_name
            if person.organization_id
            else None,
            "position_id": person.position_id,
            "position_name": person.position.position_name if person.position_id else None,
            "employment_type": person.employment_type or None,
        }, "PERSON_CURRENT"
    return _assignment_values(None, person), "MISSING"


def _verified_hire_date(person):
    hire_date = dashboard_field_sources()["hire_date"]
    if isinstance(hire_date, FieldSource) and hire_date.status != "VERIFIED":
        return None
    return person.hire_date or person.probation_start_date


def _cycle_start(person, assignment, business_day):
    hire_date = _verified_hire_date(person)
    if hire_date is not None and hire_date <= business_day:
        return hire_date
    return None


def _person_created_on(person):
    return timezone.localtime(person.created_at, BJ).date() if person.created_at else None


def _issue(
    issues,
    code,
    message,
    *,
    person=None,
    source_type=None,
    source_id=None,
    detail=None,
    amount=1,
):
    """Count one problem and keep the object that needs checking (bounded per issue)."""
    entry = issues.setdefault((code, message), {"count": 0, "objects": []})
    entry["count"] += amount
    if (person is not None or source_id is not None or detail) and len(
        entry["objects"]
    ) < ISSUE_OBJECT_LIMIT:
        entry["objects"].append(
            {
                "person_id": person.pk if person is not None else None,
                "employee_no": person.employee_no if person is not None else None,
                "name": person.name if person is not None else None,
                "source_type": source_type,
                "source_id": source_id,
                "detail": detail,
            }
        )


def _issue_rows(issues):
    return [
        PeopleDashboardIssue(
            code=code,
            count=entry["count"],
            message=message,
            objects=[PeopleDashboardIssueObject(**item) for item in entry["objects"]],
        )
        for (code, message), entry in sorted(issues.items(), key=lambda item: item[0])
    ]


def _person_label(person_id, people_by_id):
    if person_id is None:
        return "未关联"
    person = people_by_id.get(person_id)
    if person is None:
        # 不暴露范围外人员身份，只说明存在不一致。
        return "范围外人员"
    return person.employee_no or person.name


def _first_visible(people_by_id, *person_ids):
    return next((people_by_id[pk] for pk in person_ids if pk in people_by_id), None)


def _collect_resignations(people_by_id):
    """Return (rows, latest-by-person, anomalies) for approved, non-reverted resignations.

    A row is counted only when the resignation, its change and the approval evidence name the
    same person; otherwise it is reported for checking and excluded. Only the newest result of
    one approval is counted.
    """
    person_ids = list(people_by_id)
    anomalies = []
    candidates: list[ResignationFact] = []

    applied = (
        Resignation.objects.filter(
            Q(person_id__in=person_ids)
            | Q(change__person_id__in=person_ids)
            | Q(change__approval_evidence__person_id__in=person_ids),
            status="APPLIED",
            change__status="APPLIED",
            change__change_type="RESIGNATION",
            change__approval_evidence__approval_status="APPROVED",
            change__approval_evidence__reverted=False,
        )
        .select_related("change", "change__approval_evidence")
        .order_by("pk")
    )
    for row in applied:
        change = row.change
        evidence = change.approval_evidence
        located = _first_visible(people_by_id, row.person_id, change.person_id, evidence.person_id)
        if row.person_id is None:
            anomalies.append(
                dict(
                    code="resignation_person_missing",
                    message="离职记录未关联人员，已排除统计",
                    person=located,
                    source_type="RESIGNATION",
                    source_id=change.pk,
                    detail=(
                        f"人事变动：{_person_label(change.person_id, people_by_id)}；"
                        f"审批证据：{_person_label(evidence.person_id, people_by_id)}"
                    ),
                )
            )
            continue
        if not row.person_id == change.person_id == evidence.person_id:
            anomalies.append(
                dict(
                    code="resignation_person_conflict",
                    message="离职记录与审批人员不一致，已排除统计",
                    person=located,
                    source_type="RESIGNATION",
                    source_id=change.pk,
                    detail=(
                        f"离职记录：{_person_label(row.person_id, people_by_id)}；"
                        f"人事变动：{_person_label(change.person_id, people_by_id)}；"
                        f"审批证据：{_person_label(evidence.person_id, people_by_id)}"
                    ),
                )
            )
            continue
        if row.last_working_date is None:
            anomalies.append(
                dict(
                    code="resignation_date_missing",
                    message="离职记录缺少最后工作日，已排除统计",
                    person=located,
                    source_type="RESIGNATION",
                    source_id=change.pk,
                )
            )
            continue
        candidates.append(
            ResignationFact(
                person_id=row.person_id,
                last_working_date=row.last_working_date,
                change_id=change.pk,
                evidence_id=evidence.pk,
                source_type="RESIGNATION",
                source_version=change.result_version,
                rank=(1, change.result_version or 0, change.pk),
            )
        )

    # 已通过、待零点生效的离职：最后工作日当天仍在职，同时计入离职人数。
    waiting = (
        PersonnelChange.objects.filter(
            Q(person_id__in=person_ids) | Q(approval_evidence__person_id__in=person_ids),
            change_type="RESIGNATION",
            status="WAITING",
            effective_at__isnull=False,
            approval_evidence__approval_status="APPROVED",
            approval_evidence__reverted=False,
        )
        .select_related("approval_evidence")
        .order_by("pk")
    )
    for change in waiting:
        evidence = change.approval_evidence
        if change.person_id != evidence.person_id:
            anomalies.append(
                dict(
                    code="resignation_person_conflict",
                    message="离职记录与审批人员不一致，已排除统计",
                    person=_first_visible(people_by_id, change.person_id, evidence.person_id),
                    source_type="RESIGNATION_SCHEDULED",
                    source_id=change.pk,
                    detail=(
                        f"人事变动：{_person_label(change.person_id, people_by_id)}；"
                        f"审批证据：{_person_label(evidence.person_id, people_by_id)}"
                    ),
                )
            )
            continue
        candidates.append(
            ResignationFact(
                person_id=change.person_id,
                last_working_date=change.effective_at.astimezone(BJ).date() - timedelta(days=1),
                change_id=change.pk,
                evidence_id=evidence.pk,
                source_type="RESIGNATION_SCHEDULED",
                source_version=None,
                rank=(0, 0, change.pk),
            )
        )

    by_evidence = defaultdict(list)
    for item in candidates:
        by_evidence[item.evidence_id].append(item)
    chosen = []
    for items in by_evidence.values():
        items.sort(key=lambda item: item.rank, reverse=True)
        winner, stale_items = items[0], items[1:]
        chosen.append(winner)
        for stale in stale_items:
            anomalies.append(
                dict(
                    code="resignation_superseded",
                    message="同一审批存在多条离职结果，仅统计最新结果",
                    person=people_by_id.get(stale.person_id),
                    source_type=stale.source_type,
                    source_id=stale.change_id,
                    detail=(
                        f"最后工作日{stale.last_working_date.isoformat()}的结果已由"
                        f"人事变动#{winner.change_id}"
                        f"（最后工作日{winner.last_working_date.isoformat()}）取代"
                    ),
                )
            )

    mmos_resigned_ids = {item.person_id for item in chosen}
    left_without_mmos = [
        pk
        for pk, person in people_by_id.items()
        if person.employment_status == Person.EmploymentStatus.LEFT and pk not in mmos_resigned_ids
    ]
    if left_without_mmos:
        from modules.integration import services as integration_services

        # 兜底优先级（仅针对已离职且无 MMOS 离职/待生效记录的人员）：
        # 1. 可追溯的已通过未撤销飞书离职审批（FEISHU_RESIGNATION_APPROVAL）
        # 2. 已核实飞书人员主库快照离职日期（FEISHU_PERSONNEL_SOURCE）
        # 两者互补且按 person_id 排重，避免同一人重复计入。
        approval_dates = integration_services.approved_resignation_approval_dates(left_without_mmos)
        for person_id, leave_date in approval_dates.items():
            chosen.append(
                ResignationFact(
                    person_id=person_id,
                    last_working_date=leave_date,
                    change_id=None,
                    evidence_id=None,
                    source_type="FEISHU_RESIGNATION_APPROVAL",
                    source_version=None,
                    rank=(0, 0, 0),
                )
            )
        remaining_without_approval = [pk for pk in left_without_mmos if pk not in approval_dates]
        if remaining_without_approval:
            for person_id, leave_date in integration_services.personnel_snapshot_resignation_dates(
                remaining_without_approval
            ).items():
                chosen.append(
                    ResignationFact(
                        person_id=person_id,
                        last_working_date=leave_date,
                        change_id=None,
                        evidence_id=None,
                        source_type="FEISHU_PERSONNEL_SOURCE",
                        source_version=None,
                        rank=(0, 0, 0),
                    )
                )

    chosen.sort(key=lambda item: (item.person_id, item.last_working_date, item.rank), reverse=True)
    latest: dict[int, ResignationFact] = {}
    unique_rows: list[ResignationFact] = []
    seen_dates = set()
    for item in chosen:
        latest.setdefault(item.person_id, item)
        key = (item.person_id, item.last_working_date)
        if key not in seen_dates:
            seen_dates.add(key)
            unique_rows.append(item)
    return unique_rows, latest, anomalies


def _roster_employment_type_reviews(people, assignment_map):
    """有当前任职、回填因此不再写员工类型的人员中，与飞书人员主库不一致的交 HR 核对。

    哪些类型算“可能未确认”参照回填：当前任职未填写（任何花名册类型都提示），或为全职而
    花名册是其他类型（经入职办理进来的全职视为已确认，不提示）。与回填有两处不同：全职按
    规范化判断（“全职”“FULL_TIME”等都算），而回填只认字面 FULL_TIME；回填另有“尚无入职
    日期”一条，但回填会先补上入职日期，按它判断提示会在下一次同步后消失，所以这里不用。
    员工类型只能经任职流程变化；当前若 MMOS 一侧有误，需另行更正，这里只提示不修改。
    """
    candidates = {}
    for person in people:
        if not valid_employee(person, allow_leaving=True):
            continue
        current = [row for row in assignment_map.get(person.pk, []) if row.effective_to is None]
        if len(current) != 1:
            continue
        mmos_type = (current[0].employment_type or "").strip()
        if mmos_type and normalize_onboarding_employment_type(mmos_type) != "FULL_TIME":
            continue
        candidates[person.pk] = (person, current[0], mmos_type)
    if not candidates:
        return []
    onboarded = set(
        PendingOnboarding.objects.filter(person_id__in=list(candidates)).values_list(
            "person_id", flat=True
        )
    )
    from modules.integration import services as integration_services

    roster_types = integration_services.personnel_snapshot_employment_types(
        [pk for pk, (_, _, mmos_type) in candidates.items() if not mmos_type or pk not in onboarded]
    )
    reviews = []
    for person_id in sorted(roster_types):
        person, assignment, mmos_type = candidates[person_id]
        roster_type = roster_types[person_id]
        if mmos_type and roster_type == "FULL_TIME":
            continue
        reviews.append(
            {
                "code": ROSTER_EMPLOYMENT_TYPE_REVIEW,
                "message": "飞书人员主库的员工类型与当前任职不一致，未自动写入，请 HR 核对",
                "person": person,
                "source_type": "ASSIGNMENT",
                "source_id": assignment.assignment_id,
                "detail": (
                    f"飞书人员主库：{employment_type_display(roster_type)[1]}；"
                    f"当前任职：{employment_type_display(mmos_type)[1]}"
                ),
            }
        )
    return reviews


def _load_sources(actor) -> DashboardSources:
    people = list(
        _visible_people(actor).select_related("organization", "position").order_by("person_id")
    )
    people_by_id = {person.pk: person for person in people}
    assignments = list(
        EmploymentAssignment.objects.filter(person_id__in=people_by_id, is_primary=True).order_by(
            "person_id", "effective_from", "assignment_id"
        )
    )
    assignment_versions = dict(
        PersonnelChange.objects.filter(
            assignment_id__in=[row.assignment_id for row in assignments],
            result_version__isnull=False,
        )
        .values("assignment_id")
        .annotate(max_version=Max("result_version"))
        .values_list("assignment_id", "max_version")
    )
    assignment_map = defaultdict(list)
    for assignment in assignments:
        assignment_map[assignment.person_id].append(assignment)
    resignations, latest, anomalies = _collect_resignations(people_by_id)
    anomalies.extend(_roster_employment_type_reviews(people, assignment_map))
    return DashboardSources(
        people=people,
        people_by_id=people_by_id,
        assignment_map=assignment_map,
        assignments=assignments,
        assignment_versions=assignment_versions,
        resignations=resignations,
        latest_resignation=latest,
        anomalies=anomalies,
    )


def _build_facts(sources: DashboardSources, date_from: date, date_to: date, today: date):
    issues = {}
    for anomaly in sources.anomalies:
        _issue(issues, **anomaly)
    facts = []
    active_statuses = {Person.EmploymentStatus.EMPLOYED, Person.EmploymentStatus.LEAVING}
    overlap_reported = set()

    def assignment_on(person, business_day):
        candidates = _day_candidates(sources.assignment_map[person.pk], business_day)
        overlapping = _overlapping_assignment_ids(candidates)
        if overlapping and person.pk not in overlap_reported:
            overlap_reported.add(person.pk)
            _issue(
                issues,
                "assignment_overlap",
                "人员存在时间重叠的主任职履历，按最新开始的任职统计",
                person=person,
                source_type="ASSIGNMENT",
                source_id=overlapping[-1],
                detail=(
                    f"{business_day.isoformat()}重叠任职："
                    + "、".join(f"#{pk}" for pk in overlapping)
                ),
            )
        return _assignment_for_day(candidates, business_day)

    def missing_detail(attribution, business_day):
        if attribution == "PERSON_CURRENT":
            return "已按人员当前部门和职位统计"
        return f"{business_day.isoformat()}的部门和职位归属待核实"

    for person in sources.people:
        person_assignments = sources.assignment_map[person.pk]
        created_on = _person_created_on(person)
        if person.employment_status is None:
            _issue(
                issues,
                "employment_status_missing",
                "人员缺少可核实的在职状态",
                person=person,
                source_type="PERSON",
                source_id=person.pk,
            )
            continue
        verified_hire_date = _verified_hire_date(person)
        if person.employment_status in active_statuses and verified_hire_date is None:
            _issue(
                issues,
                "hire_date_missing",
                "部分人员缺少可核实的入职日期",
                person=person,
                source_type="PERSON",
                source_id=person.pk,
            )
        if person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING:
            continue

        resignation = sources.latest_resignation.get(person.pk)
        last_working_date = resignation.last_working_date if resignation else None
        if person.employment_status == Person.EmploymentStatus.LEFT and last_working_date is None:
            _issue(
                issues,
                "last_working_date_missing",
                "已离职人员缺少可核实的最后工作日",
                person=person,
                source_type="PERSON",
                source_id=person.pk,
            )
        excluded_from_active = (
            (person.employment_status == Person.EmploymentStatus.LEFT and last_working_date is None)
            or (last_working_date is not None and last_working_date < date_to)
            or (verified_hire_date is not None and verified_hire_date > date_to)
        )
        if not excluded_from_active:
            assignment = assignment_on(person, date_to)
            values, attribution = _attributed_values(assignment, person, date_to, today)
            if assignment is None:
                _issue(
                    issues,
                    "assignment_history_missing",
                    "人员缺少结束日有效任职履历",
                    person=person,
                    source_type="PERSON",
                    source_id=person.pk,
                    detail=missing_detail(attribution, date_to),
                )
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
                    label_as_of=assignment.effective_from if assignment else date_to,
                    source_type="ASSIGNMENT" if assignment else "PERSON_CURRENT",
                    source_version=sources.assignment_versions.get(assignment.assignment_id)
                    if assignment
                    else None,
                    attribution=attribution,
                    person_created_on=created_on,
                )
            )

        if verified_hire_date is not None and date_from <= verified_hire_date <= date_to:
            assignment = _assignment_for_day(person_assignments, verified_hire_date)
            values, attribution = _attributed_values(assignment, person, verified_hire_date, today)
            facts.append(
                DashboardFact(
                    person_id=person.pk,
                    employee_no=person.employee_no,
                    name=person.name,
                    event_type="HIRE",
                    business_date=verified_hire_date,
                    cycle_start=verified_hire_date,
                    **values,
                    source_type="PERSON_HIRE_DATE",
                    attribution=attribution,
                    person_created_on=created_on,
                )
            )

    for resignation in sources.resignations:
        business_day = resignation.last_working_date
        if not date_from <= business_day <= date_to:
            continue
        person = sources.people_by_id.get(resignation.person_id)
        if person is None:
            continue
        assignment = assignment_on(person, business_day)
        values, attribution = _attributed_values(assignment, person, business_day, today)
        if assignment is None:
            _issue(
                issues,
                "assignment_history_missing",
                "离职事件缺少对应任职履历",
                person=person,
                source_type=resignation.source_type,
                source_id=resignation.change_id,
                detail=missing_detail(attribution, business_day),
            )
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
                source_type=resignation.source_type,
                source_version=resignation.source_version,
                attribution=attribution,
                person_created_on=_person_created_on(person),
            )
        )
    return facts, issues


def _facts(actor, date_from: date, date_to: date):
    sources = _load_sources(actor)
    facts, issues = _build_facts(sources, date_from, date_to, timezone.localdate())
    return facts, issues, sources.people, sources.assignments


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


def _employment_type_unverified():
    source = dashboard_field_sources().get("employment_type")
    return isinstance(source, FieldSource) and source.status == "NEEDS_CONFIRMATION"


def _group_for(row: DashboardFact, dimension: str) -> tuple[str, str, str]:
    """The one grouping rule shared by the structure chart and its detail filter."""
    if row.attribution == "MISSING":
        return f"{dimension}:history_unverified", "历史待核实", "HISTORY_UNVERIFIED"
    if dimension == "employment_type":
        code, label = employment_type_display(row.employment_type)
        if code == "unfilled":
            return "employment_type:unfilled", label, "UNFILLED"
        if code.startswith("raw:"):
            return f"employment_type:{code}", label, "HISTORY_UNVERIFIED"
        state = "HISTORY_UNVERIFIED" if _employment_type_unverified() else "VALID"
        return f"employment_type:type:{code}", label, state
    identifier, label = (
        (row.department_id, row.department_name)
        if dimension == "department"
        else (row.position_id, row.position_name)
    )
    if identifier is None or identifier == "":
        return f"{dimension}:unfilled", "未填写", "UNFILLED"
    if not label:
        return f"{dimension}:{identifier}", "历史待核实", "HISTORY_UNVERIFIED"
    return f"{dimension}:{identifier}", label, "VALID"


def _structure(active_facts, dimension):
    groups = defaultdict(set)
    labels = {}
    for row in active_facts:
        key, label, state = _group_for(row, dimension)
        groups[key].add(row.person_id)
        # 新快照缺少名称时，不覆盖同一 ID 已有的有效名称。
        rank = (state == "VALID", row.label_as_of or date.min, row.source_id or 0)
        if key not in labels or rank > labels[key][0]:
            labels[key] = (rank, label, state)
    total = len({row.person_id for row in active_facts})
    result = []
    for key, members in groups.items():
        _, label, state = labels[key]
        people_count = len(members)
        result.append(
            PeopleDashboardGroup(
                key=key,
                label=label,
                people_count=people_count,
                ratio=people_count / total,
                state=state,
            )
        )
    return sorted(result, key=lambda group: (group.label, group.key))


def _period(query: PeopleDashboardQuery, today: date, sources: DashboardSources):
    if query.preset != "all":
        return normalize_period(
            query.preset,
            today=today,
            date_from=query.date_from,
            date_to=query.date_to,
        )
    dates = [hire_date for person in sources.people if (hire_date := _verified_hire_date(person))]
    dates.extend(
        EmploymentAssignment.objects.filter(person_id__in=sources.people_by_id).values_list(
            "effective_from", flat=True
        )
    )
    # 全部期间也要覆盖只留下离职结果的历史人员。
    dates.extend(row.last_working_date for row in sources.resignations)
    return min([*dates, today]), today


def _query_result(actor, query: PeopleDashboardQuery):
    today = timezone.localdate()
    sources = _load_sources(actor)
    try:
        date_from, date_to = _period(query, today, sources)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from exc
    facts, issues = _build_facts(sources, date_from, date_to, today)
    source_status = dashboard_source_status()
    if issues:
        source_status = "PARTIAL"
    facts = facts_for_dashboard(facts)
    summary = summarize_facts(facts, date_from, date_to)
    active_facts = [row for row in facts if row.event_type == "ACTIVE"]
    return date_from, date_to, facts, issues, summary, active_facts, source_status


@audit_read_failures("summary")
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


def _validity(row: DashboardFact):
    if row.attribution == "MISSING":
        return "HISTORY_UNVERIFIED"
    if row.department_id is None and row.position_id is None and not row.employment_type:
        return "UNFILLED"
    if (
        (row.department_id and not row.department_name)
        or (row.position_id and not row.position_name)
        or (row.employment_type and _employment_type_unverified())
    ):
        return "HISTORY_UNVERIFIED"
    return "VALID"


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
        person_created_on=row.person_created_on,
        department_id=row.department_id,
        department_name=row.department_name,
        position_id=row.position_id,
        position_name=row.position_name,
        employment_type=row.employment_type,
        attribution=row.attribution,
        source_type=row.source_type,
        source_id=row.source_id,
        source_version=row.source_version,
        validity=_validity(row),
    )


@audit_read_failures("details")
def people_dashboard_details(actor, query: PeopleDashboardDetailsQuery):
    if query.group_key is not None and not query.group_key.startswith(f"{query.dimension}:"):
        raise HttpError(422, "明细分组与统计维度不一致")
    date_from, date_to, facts, issues, _, _, source_status = _query_result(actor, query)
    wanted_type = {"active": "ACTIVE", "hire": "HIRE", "leave": "LEAVE"}[query.event_type]
    rows = [
        row
        for row in facts
        if row.event_type == wanted_type
        and (wanted_type == "ACTIVE" or date_from <= row.business_date <= date_to)
        and (query.group_key is None or _group_for(row, query.dimension)[0] == query.group_key)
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
