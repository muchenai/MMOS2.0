"""Freeze project identities and roles; never infer external employment."""

from datetime import datetime

from django.db.models import F, Q

from modules.hr.models import Person

from .attendance_access import SUBMIT, VIEW, allowed, attendance_project, authorization
from .attendance_clock import attendance_now
from .attendance_queries import SHANGHAI, month_date
from .models import EffectiveMonthlyAttendance, ProjectMember
from .project_roles import assignment_people, role_owners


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
        if not role:
            result[key]["eligible"] = False
            result[key]["reason"] = "no_project_role"

    owners = [
        (project.pm_id, "PM"),
        (project.deputy_pm_id, "DEPUTY_PM"),
        (project.mentor_pm_id, "MENTOR_PM"),
    ]
    owners.extend(role_owners(project))
    if month != submitted_at.astimezone(SHANGHAI).date().replace(day=1):
        owners = []
    people = {p.pk: p for p in Person.objects.filter(pk__in=[p for p, r in owners if p])}
    for pk, role in owners:
        if pk in people:
            p = people[pk]
            add(
                f"person:{pk}",
                p.name,
                p.employee_no,
                role,
                eligible=bool(p.employee_no),
                reason="" if p.employee_no else "missing_employee_no",
                person_id=pk,
            )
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
            p = m.person
            add(
                f"person:{p.pk}",
                p.name,
                p.employee_no,
                m.project_role,
                eligible=bool(p.employee_no),
                reason="" if p.employee_no else "missing_employee_no",
                person_id=p.pk,
            )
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
    external_names = {}
    for item in result.values():
        if item["person_key"].startswith("external:"):
            external_names.setdefault(item["name"], []).append(item)
    for items in external_names.values():
        if len(items) > 1:
            for item in items:
                item.update(eligible=False, reason="ambiguous_external_identity")
    return list(result.values())


def current_owner_names(project):
    """Current ownership metadata is not proof of a historical wage role."""
    names = {p.pk: p.name for p in Person.objects.filter(pk=project.pm_id)}
    return dict(pm_name=names.get(project.pm_id, ""), pa_name=assignment_people(project)["pa_name"])


def monthly_attendance_roster(actor, project_id, month=None):
    _, project = attendance_project(actor, project_id, roster=True)
    _, scopes, person = authorization(actor)
    now = attendance_now()
    selected_month = month_date(month) if month else now.astimezone(SHANGHAI).date().replace(day=1)
    items = roster_snapshot(project, now, selected_month)
    current = {}
    if allowed(project, scopes, person, VIEW):
        for row in EffectiveMonthlyAttendance.objects.filter(project=project, month=selected_month):
            current.setdefault(row.person_key, {})[row.role] = row.values
    for item in items:
        item["effective_values"] = current.get(item["person_key"], {})

    return dict(
        month=selected_month.strftime("%Y-%m"),
        **current_owner_names(project),
        project_id=project.pk,
        project_code=project.project_code,
        project_name=project.project_name,
        items=items,
        can_submit=allowed(project, scopes, person, SUBMIT),
        can_read=allowed(project, scopes, person, VIEW),
    )
