"""组织管理使用的当前主任职最小只读投影。"""

from django.core.exceptions import PermissionDenied

from ..models import Person


def organization_assignment_summary(
    actor, *, department_id: int | None = None, limit: int = 50, offset: int = 0
) -> dict:
    if not actor.is_active or not actor.has_perm("organization.manage_organization"):
        raise PermissionDenied
    if not 1 <= limit <= 200 or offset < 0 or (department_id is not None and department_id <= 0):
        raise ValueError("assignment_query_invalid")
    people = Person.objects.filter(status="ACTIVE", organization__isnull=False)
    if department_id is not None:
        people = people.filter(organization_id=department_id)
    total = people.count()
    rows = people.select_related("organization", "position").order_by("person_id")[
        offset : offset + limit
    ]
    return {
        "total": total,
        "items": [
            {
                "person_id": person.pk,
                "employee_no": person.employee_no,
                "name": person.name,
                "department_id": person.organization_id,
                "department_name": person.organization.organization_name,
                "position_name": person.position.position_name if person.position_id else None,
            }
            for person in rows
        ],
    }
