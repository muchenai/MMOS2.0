"""Current responsibilities and observed participation, merged by person identity."""

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import ProjectMember, ProjectOutputParticipation
from ..project_roles import role_owners
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import project_for_actor

ROLE_LABELS = {
    "ANNOTATOR": "标注员",
    "TRIAL_PARTICIPANT": "试标人员",
    "PM": "PM",
    "PA": "PA",
    "QA": "QA",
}


def project_personnel(actor, project_id):
    project = project_for_actor(actor, project_id, include_members=True)
    owners = [
        (project.pm_id, "PM"),
        (project.deputy_pm_id, "代理 PM"),
        (project.mentor_pm_id, "带教 PM"),
    ]
    owners.extend(role_owners(project))
    people = {
        person.pk: person
        for person in Person.objects.filter(pk__in=[pk for pk, _ in owners if pk]).select_related(
            "position"
        )
    }
    rows = {}

    def add(key, employee_no, name, position, role, source):
        if key not in rows:
            rows[key] = {
                "key": key,
                "employee_no": employee_no or "",
                "name": name,
                "position": position,
                "member_type": "INTERNAL",
                "external_subject_id": None,
                "identity_status": None,
                "roles": [],
                "sources": [],
                "current_member": False,
                "work_types": [],
                "first_work_date": None,
                "last_work_date": None,
            }
        label = ROLE_LABELS.get(role, role)
        if label and label not in rows[key]["roles"]:
            rows[key]["roles"].append(label)
        if source not in rows[key]["sources"]:
            rows[key]["sources"].append(source)
        return rows[key]

    def internal(person, role, source):
        row = add(
            f"person:{person.pk}",
            person.employee_no,
            person.name,
            person.position.position_name if person.position else "",
            role,
            source,
        )
        row["member_type"] = person.person_type
        return row

    def external(subject, role, source):
        row = add(
            f"external:{subject.pk}", subject.subject_code, subject.display_name, "", role, source
        )
        row.update(
            member_type="EXTERNAL",
            external_subject_id=subject.pk,
            identity_status=subject.identity_status,
        )
        return row

    for pk, role in owners:
        if pk in people:
            internal(people[pk], role, "职责配置")
    now = timezone.now()
    members = (
        ProjectMember.objects.filter(project=project)
        .filter(Q(joined_at__lte=now) | Q(exited_at__lte=now))
        .select_related("person__position", "external_subject", "secondment_request")
        .order_by("pk")
    )
    for member in members:
        secondment = getattr(member, "secondment_request", None)
        if secondment is not None and secondment.status != "APPROVED":
            continue
        if member.person_id:
            current = (
                project.status not in TERMINAL_PROJECT_STATUSES
                and member.status == "ACTIVE"
                and member.joined_at <= now
                and (member.exited_at is None or member.exited_at > now)
                and member.person.status == "ACTIVE"
                and member.person.employment_status != Person.EmploymentStatus.LEFT
            )
            internal(member.person, member.project_role, "项目成员")["current_member"] |= current
        elif member.external_subject_id:
            row = external(member.external_subject, member.project_role, "项目成员")
            row["current_member"] |= (
                project.status not in TERMINAL_PROJECT_STATUSES
                and member.status == "ACTIVE"
                and member.joined_at <= now
                and (member.exited_at is None or member.exited_at > now)
                and member.external_subject.is_active
                and member.external_subject.identity_status != "MERGED"
            )
    participation = (
        ProjectOutputParticipation.objects.filter(project=project)
        .select_related("person__position", "external_subject")
        .order_by("person_id", "pk")
    )
    for link in participation:
        if link.external_subject_id and link.external_subject.identity_status == "MERGED":
            continue
        row = (
            internal(link.person, "", "产出同步")
            if link.person_id
            else external(link.external_subject, "", "产出同步")
        )
        row["work_types"] = sorted(set(row["work_types"]) | set(link.work_types))
        row["first_work_date"] = min(
            row["first_work_date"] or link.first_work_date, link.first_work_date
        )
        row["last_work_date"] = max(
            row["last_work_date"] or link.last_work_date, link.last_work_date
        )
    return list(rows.values())
