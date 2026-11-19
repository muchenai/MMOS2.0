"""申请角色人员只读查询和人员身份校验，不修改 HR 主库。"""

from ninja.errors import HttpError

from modules.hr.models import Person

from ..project_roles import MULTI_ROLES, role_ids, validate_role_ids

ROLE_FIELDS = ("deputy_pm", "mentor_pm")


def eligible_people():
    return (
        Person.objects.filter(status="ACTIVE", person_type="INTERNAL", employment_status="EMPLOYED")
        .exclude(employee_no__isnull=True)
        .exclude(employee_no="")
    )


def role_snapshots(values, *, existing=None, lock=True):
    """Only explicitly provided IDs change snapshots; preserve unbound historical text."""
    ids = {values[f"{role}_id"] for role in ROLE_FIELDS if values.get(f"{role}_id") is not None}
    people = {
        person.pk: person
        for person in (
            eligible_people().select_for_update(no_key=True) if lock else eligible_people()
        ).filter(pk__in=ids)
    }
    if ids - people.keys():
        raise HttpError(422, "角色负责人必须是人员主库中有工号的在职内部人员，请重新选择")
    snapshots = {}
    for role in MULTI_ROLES:
        if f"{role}_ids" not in values and f"{role}_id" not in values:
            continue
        selected = role_ids(values, role)
        retained = role_ids(existing or {}, role)
        role_people = validate_role_ids(selected, retained=retained, lock=lock)
        snapshots[f"{role}_ids"] = selected
        snapshots[f"{role}_people"] = [
            {"id": p.pk, "name": p.name, "employee_no": p.employee_no or ""} for p in role_people
        ]
        snapshots[role] = "、".join(p.name for p in role_people)
        snapshots[f"{role}_employee_no"] = "、".join(p.employee_no or "" for p in role_people)
    for role in ROLE_FIELDS:
        if f"{role}_id" not in values:
            continue
        person = people.get(values[f"{role}_id"])
        snapshots[role] = person.name if person else ""
        snapshots[f"{role}_employee_no"] = person.employee_no if person else ""
    return snapshots
