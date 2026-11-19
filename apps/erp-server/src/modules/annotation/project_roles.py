"""Shared identity queries and writes for independent project PA/QA assignments."""

from django.db.models import Q
from ninja.errors import HttpError

from modules.hr.models import Person

MULTI_ROLES = {"pa": "PA", "qa_lead": "QA"}


def role_ids(snapshot, role):
    key = f"{role}_ids"
    if key in snapshot:
        return list(snapshot[key] or [])
    value = snapshot.get(f"{role}_id")
    return [value] if value is not None else []


def assignment_ids(project, role):
    cached = getattr(project, "_prefetched_objects_cache", {}).get("role_assignments")
    if cached is not None:
        return sorted(row.person_id for row in cached if row.role == MULTI_ROLES[role])
    return list(
        project.role_assignments.filter(role=MULTI_ROLES[role])
        .order_by("person_id")
        .values_list("person_id", flat=True)
    )


def is_project_operator(project, person_id, *, pa_project_ids=None):
    if pa_project_ids is not None and project.pk not in pa_project_ids:
        return person_id is not None and person_id == project.pm_id
    cached = getattr(project, "_prefetched_objects_cache", {}).get("role_assignments")
    if cached is not None:
        return bool(
            person_id
            and (
                project.pm_id == person_id
                or any(row.role == "PA" and row.person_id == person_id for row in cached)
            )
        )
    return bool(
        person_id
        and (
            project.pm_id == person_id
            or project.role_assignments.filter(role="PA", person_id=person_id).exists()
        )
    )


def operator_filter(person_id, prefix="", *, pa_project_ids=None):
    from .models import ProjectRoleAssignment

    if not person_id:
        return Q(**{prefix + "pk__in": []})
    assigned = ProjectRoleAssignment.objects.filter(role="PA", person_id=person_id)
    if pa_project_ids is not None:
        assigned = assigned.filter(project_id__in=pa_project_ids)
    return Q(**{prefix + "pm_id": person_id}) | Q(
        **{prefix + "pk__in": assigned.values("project_id")}
    )


def assignment_people(project):
    result = {}
    cached = getattr(project, "_prefetched_objects_cache", {}).get("role_assignments")
    rows = sorted(
        cached if cached is not None else project.role_assignments.select_related("person"),
        key=lambda row: row.person_id,
    )
    for role, code in MULTI_ROLES.items():
        people = [
            {
                "id": row.person_id,
                "name": row.person.name,
                "employee_no": row.person.employee_no or "",
                "status": row.person.status,
                "employment_status": row.person.employment_status,
            }
            for row in rows
            if row.role == code
        ]
        result[f"{role}_ids"] = [person["id"] for person in people]
        result[f"{role}_people"] = people
        result[f"{role}_name"] = "、".join(person["name"] for person in people)
    return result


def snapshot_projection(snapshot, *, people=None):
    """Normalize only the response, retaining frozen identity labels and stored JSON."""
    result = dict(snapshot)
    if people is None:
        ids = {pk for role in MULTI_ROLES for pk in role_ids(snapshot, role)}
        people = {person.pk: person for person in Person.objects.filter(pk__in=ids)}
    current_people = people
    for role in MULTI_ROLES:
        ids = role_ids(snapshot, role)
        frozen = {p["id"]: dict(p) for p in snapshot.get(f"{role}_people", [])}
        people = []
        for pk in ids:
            person = current_people.get(pk)
            row = frozen.get(pk) or {
                "id": pk,
                "name": snapshot.get(role, "")
                if f"{role}_ids" not in snapshot
                else (person.name if person else ""),
                "employee_no": snapshot.get(f"{role}_employee_no", "")
                if f"{role}_ids" not in snapshot
                else (person.employee_no if person else ""),
            }
            row.update(
                status=person.status if person else None,
                employment_status=person.employment_status if person else None,
            )
            people.append(row)
        result[f"{role}_ids"] = ids
        result[f"{role}_people"] = people
    return result


def role_owners(project):
    cached = getattr(project, "_prefetched_objects_cache", {}).get("role_assignments")
    if cached is not None:
        return sorted((row.person_id, row.role) for row in cached)
    return list(
        project.role_assignments.order_by("role", "person_id").values_list("person_id", "role")
    )


def validate_role_ids(ids, *, retained=(), lock=True):
    if (
        not isinstance(ids, list)
        or any(type(pk) is not int or not 0 < pk < 2**63 for pk in ids)
        or len(set(ids)) != len(ids)
    ):
        raise HttpError(422, "角色人员 ID 必须为不重复的正整数列表")
    people = {
        p.pk: p
        for p in (Person.objects.select_for_update(no_key=True) if lock else Person.objects).filter(
            pk__in=ids
        )
    }
    if set(ids) - people.keys() or any(
        pk not in retained
        and (
            p.status != "ACTIVE"
            or p.person_type != "INTERNAL"
            or p.employment_status != "EMPLOYED"
            or not p.employee_no
        )
        for pk, p in people.items()
    ):
        raise HttpError(422, "角色负责人必须是人员主库中有工号的在职内部人员，请重新选择")
    return [people[pk] for pk in ids]


def write_assignments(project, values, actor, *, retained=None):
    from .models import ProjectRoleAssignment

    for role, code in MULTI_ROLES.items():
        if f"{role}_ids" not in values:
            continue
        ids = values[f"{role}_ids"]
        existing = assignment_ids(project, role)
        validate_role_ids(ids, retained=existing if retained is None else role_ids(retained, role))
        project.role_assignments.filter(role=code).exclude(person_id__in=ids).delete()
        ProjectRoleAssignment.objects.bulk_create(
            [
                ProjectRoleAssignment(project=project, person_id=pk, role=code, created_by=actor)
                for pk in ids
                if pk not in existing
            ]
        )
        getattr(project, "_prefetched_objects_cache", {}).pop("role_assignments", None)
