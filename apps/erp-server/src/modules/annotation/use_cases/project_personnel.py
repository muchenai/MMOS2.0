"""Read-only current project roster; identities are never inferred from names."""

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import ProjectMember
from ..project_roles import role_owners
from .access import project_for_actor

ROLE_LABELS = {
    "ANNOTATOR": "标注员",
    "TRIAL_PARTICIPANT": "试标人员",
    "PM": "PM",
    "PA": "PA",
    "QA": "QA",
}


def project_personnel(actor, project_id):
    project = project_for_actor(actor, project_id)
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

    def add(key, employee_no, name, position, role):
        if key not in rows:
            rows[key] = {
                "key": key,
                "employee_no": employee_no or "",
                "name": name,
                "position": position,
                "roles": [],
            }
        label = ROLE_LABELS.get(role, role)
        if label and label not in rows[key]["roles"]:
            rows[key]["roles"].append(label)

    def internal(person, role):
        add(
            f"person:{person.pk}",
            person.employee_no,
            person.name,
            person.position.position_name if person.position else "",
            role,
        )

    for pk, role in owners:
        if pk in people:
            internal(people[pk], role)
    now = timezone.now()
    members = (
        ProjectMember.objects.filter(project=project, status="ACTIVE", joined_at__lte=now)
        .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=now))
        .select_related("person__position", "external_subject", "secondment_request")
        .order_by("pk")
    )
    for member in members:
        secondment = getattr(member, "secondment_request", None)
        if secondment is not None and secondment.status != "APPROVED":
            continue
        if member.person_id:
            internal(member.person, member.project_role)
        elif member.external_subject_id:
            add(
                f"external:{member.external_subject_id}",
                "",
                member.external_subject.display_name,
                "",
                member.project_role,
            )
    return list(rows.values())
