"""Minimal internal projections. Callers own configuration and result authorization."""

from django.db.models import Q
from django.utils import timezone

from ..models import EmploymentAssignment, Person


def group_people(person_ids):
    return {
        row["person_id"]: row
        for row in Person.objects.filter(pk__in=person_ids).values(
            "person_id",
            "name",
            "employee_no",
            "company_id",
            "status",
            "person_type",
            "employment_status",
        )
    }


def group_department_staff(company_id, department_id):
    today = timezone.localdate()
    current = EmploymentAssignment.objects.filter(
        is_primary=True, status="ACTIVE", effective_from__lte=today
    ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
    # Include inconsistent assignment evidence, then reject it instead of silently
    # excluding staff and creating an incomplete audience.
    candidates = set(
        current.filter(organization_id=department_id).values_list("person_id", flat=True)
    ) | set(
        Person.objects.filter(organization_id=department_id).values_list("person_id", flat=True)
    )
    people = group_people(candidates)
    ids = []
    for person_id, person in people.items():
        if (
            person["status"] != "ACTIVE"
            or person["person_type"] != "INTERNAL"
            or person["employment_status"] == "LEFT"
        ):
            continue
        assignments = list(
            current.filter(person_id=person_id).values("company_id", "organization_id")
        )
        if (
            person["company_id"] != company_id
            or len(assignments) != 1
            or assignments[0]["company_id"] != company_id
            or assignments[0]["organization_id"] != department_id
        ):
            raise ValueError("department_ambiguous")
        ids.append(person_id)
    return ids


def group_person_options(company_id, search, limit=50):
    return [
        {"id": p.pk, "label": f"{p.name} · {p.employee_no}"}
        for p in Person.objects.filter(
            company_id=company_id, status="ACTIVE", person_type="INTERNAL"
        )
        .exclude(employment_status="LEFT")
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("person_id")[:limit]
    ]
