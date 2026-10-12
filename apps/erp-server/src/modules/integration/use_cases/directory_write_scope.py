"""人工接受与确认准备的领域写范围交集；实际 Worker 仍须重新鉴权。"""

from .sync_access import full_scope, object_scope


def write_allowed(context, item):
    after, before = item.after_snapshot, item.before_snapshot
    scopes = context["scopes"]
    if item.entity_kind == "POSITION":
        code = (
            "organization.create_position"
            if item.position_id is None
            else "organization.edit_position"
        )
        return scopes[code] == "all" and scopes["organization.edit_position"] == "all"
    if item.entity_kind == "DEPARTMENT":
        if item.organization_id is None:
            return full_scope(
                object_scope(context, "organization.create_department")
            ) and full_scope(object_scope(context, "organization.edit_department"))
        edit = object_scope(context, "organization.edit_department")
        if not edit.department_allowed(item.organization_id):
            return False
        if before.get("parent_id") != after.get("parent_id"):
            reparent = object_scope(context, "organization.reparent_department")
            parents = {before.get("parent_id"), after.get("parent_id")} - {
                item.batch.config.company_id
            }
            return reparent.department_allowed(item.organization_id) and all(
                reparent.department_allowed(pk) for pk in parents
            )
        return True
    assignment = object_scope(context, "hr.change_primary_assignment")
    if item.person_id is None:
        return (
            full_scope(object_scope(context, "hr.edit_person"))
            and scopes["hr.create_person"] == "all"
            and assignment.department_allowed(after.get("department_id"))
        )
    # 映射维护本身要求编辑目标人员；不能借导入绕过该公开服务的交集。
    from modules.hr.models import Person

    if not Person.objects.filter(
        object_scope(context, "hr.edit_person").people_filter(), pk=item.person_id
    ).exists():
        return False
    # 修改姓名与跨部门/职位调整分别需要各自领域动作，不借映射授权代替任职权限。
    if before.get("name") != after.get("name"):
        edit = object_scope(context, "hr.edit_person")
        if not (
            edit.has_grant
            and item.person_id not in edit.deny_people
            and item.person.organization_id not in edit.deny_departments
            and (
                edit.allow_all
                or item.person_id in edit.allow_people
                or item.person.organization_id in edit.allow_departments
            )
        ):
            return False
    if any(before.get(key) != after.get(key) for key in ("department_id", "position_id")):
        return assignment.assignment_department_allowed(
            item.person, item.person.organization_id
        ) and assignment.assignment_department_allowed(item.person, after.get("department_id"))
    return True
