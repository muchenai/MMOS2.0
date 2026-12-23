"""Freeze project identities and roles; never infer external employment."""

from datetime import datetime

from django.db.models import F, Q

from modules.hr.models import Person

from .attendance_clock import SHANGHAI
from .attendance_pm_tenure import month_end, recorded_pm_history
from .models import PersonnelArrangement, Project, ProjectMember
from .project_roles import role_owners
from .use_cases.operations.manager_periods import manager_segments
from .use_cases.operations.periods import DateRange

# 排班 WORK 安排没有项目角色；只在本人没有更具体角色时按项目成员计入。
WORK_ROLE = "MEMBER"


def roster_snapshot(project, submitted_at, month=None):
    month = month or submitted_at.astimezone(SHANGHAI).date().replace(day=1)
    start = datetime(month.year, month.month, 1, tzinfo=SHANGHAI)
    next_month = (
        month.replace(year=month.year + 1, month=1)
        if month.month == 12
        else month.replace(month=month.month + 1)
    )
    end = datetime(next_month.year, next_month.month, 1, tzinfo=SHANGHAI)
    result = {}

    def add(key, name, employee_no, role, *, eligible=True, reason="", person_id=None):
        if key not in result:
            result[key] = dict(
                person_key=key,
                name=name,
                employee_no=employee_no or "",
                roles=[],
                eligible=eligible,
                reason=reason,
                person_id=person_id,
            )
        if role and role not in result[key]["roles"]:
            result[key]["roles"].append(role)

    def add_person(p, role):
        add(
            f"person:{p.pk}",
            p.name,
            p.employee_no,
            role,
            eligible=bool(p.employee_no),
            reason="" if p.employee_no else "missing_employee_no",
            person_id=p.pk,
        )

    owners = [
        (project.pm_id, "PM"),
        (project.deputy_pm_id, "DEPUTY_PM"),
        (project.mentor_pm_id, "MENTOR_PM"),
    ]
    owners.extend(role_owners(project))
    submitted_day = submitted_at.astimezone(SHANGHAI).date()
    if month != submitted_day.replace(day=1):
        owners = []
    # 有已核实 PM 任期记录的项目，把任期覆盖本月（且不晚于提交日）的各任 PM 纳入名册，
    # 使拆分月的前任 PM 能填报本人出勤；无任期记录的项目保持历史月不推断当前负责人的口径。
    history_projects, _ = recorded_pm_history([project.pk])
    if project.pk in history_projects:
        cutoff = min(month_end(month), submitted_day)
        if cutoff >= month:
            for segment in manager_segments(
                Project.objects.filter(pk=project.pk).only("pk", "pm_id"),
                DateRange(month, cutoff),
            ).get(project.pk, ()):
                if segment.manager_id is not None:
                    owners.append((segment.manager_id, "PM"))
    people = {p.pk: p for p in Person.objects.filter(pk__in=[p for p, r in owners if p])}
    for pk, role in owners:
        if pk in people:
            add_person(people[pk], role)
    members = (
        ProjectMember.objects.filter(
            project=project, joined_at__lt=end, joined_at__lte=submitted_at
        )
        .filter(
            Q(exited_at__isnull=True, status="ACTIVE")
            | (Q(exited_at__gt=start) & Q(exited_at__gt=F("joined_at")))
        )
        .select_related("person", "external_subject", "secondment_request")
        .order_by("pk")
    )
    for m in members:
        secondment = getattr(m, "secondment_request", None)
        if secondment and secondment.status != "APPROVED":
            continue
        if m.person_id:
            add_person(m.person, m.project_role)
        else:
            s = m.external_subject
            reason = (
                "temporary_external_excluded"
                if s.subject_type == "PART_TIME_PERSON"
                else "ambiguous_external_employment"
                if s.subject_type == "UNKNOWN_EXTERNAL_PERSON"
                else "unverified_external_identity"
                if s.identity_status != "VERIFIED"
                else ""
            )
            add(
                f"external:{s.pk}",
                s.display_name,
                "",
                m.project_role,
                eligible=not reason,
                reason=reason,
            )
    # 排班名册可只建 WORK 安排、不建 ProjectMember；调配等建的成员记录角色为空。
    # 本月有重叠、且在提交时已开始的 WORK 或 SECONDMENT（含超期未归还）同样是在项目上的证据。
    submitted_day = submitted_at.astimezone(SHANGHAI).date()
    works = (
        PersonnelArrangement.objects.filter(
            project=project,
            kind="WORK",
            status__in=("ACTIVE", "ENDED"),
            starts_on__lt=next_month,
            starts_on__lte=submitted_day,
        )
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=month))
        .select_related("person")
        .order_by("pk")
    )
    for work in works:
        if not result.get(f"person:{work.person_id}", {}).get("roles"):
            add_person(work.person, WORK_ROLE)
    secondment_end_filter = Q(ends_on__isnull=True) | Q(ends_on__gte=month)
    if submitted_day >= month:
        secondment_end_filter |= Q(status="ACTIVE") & ~Q(source__has_key="historical_evidence")
    secondments = (
        PersonnelArrangement.objects.filter(
            project=project,
            kind="SECONDMENT",
            status__in=("ACTIVE", "RETURNED", "ENDED"),
            starts_on__lt=next_month,
            starts_on__lte=submitted_day,
        )
        .filter(secondment_end_filter)
        .select_related("person")
        .order_by("pk")
    )
    for loan in secondments:
        if not result.get(f"person:{loan.person_id}", {}).get("roles"):
            add_person(loan.person, WORK_ROLE)
    # 任一来源给出角色即可；空角色的成员记录不能抹掉其他来源已确认的角色。
    for item in result.values():
        if not item["roles"]:
            item.update(eligible=False, reason="no_project_role")
    external_names = {}
    for item in result.values():
        if item["person_key"].startswith("external:"):
            external_names.setdefault(item["name"], []).append(item)
    for items in external_names.values():
        if len(items) > 1:
            for item in items:
                item.update(eligible=False, reason="ambiguous_external_identity")
    return list(result.values())
