"""部门维护单次即时范围；写入在结构锁内求值，选项使用一致只读快照。"""

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import Organization
from .resource_validation import structure_read_snapshot


def department_guard(actor):
    from modules.iam.services import department_write_authorization
    from modules.iam.types import OrganizationObjectScope

    info, validate = department_write_authorization(actor)

    def scope(operation):
        result = info["object_scopes"].get("organization." + operation, OrganizationObjectScope())
        if not result.has_grant:
            raise PermissionDenied
        return result

    def require(operation, ids):
        allowed = scope(operation)
        # 调用方已经锁定源记录/读取整棵真实子树；纯集合检查避免逐字段重复 SQL。
        if any(not allowed.department_allowed(pk) for pk in ids):
            raise PermissionDenied

    return scope, require, validate


def visible_department(scope, department_id, *, lock=True, include_deleted=False):
    rows = Organization.objects.select_for_update() if lock else Organization.objects.all()
    if not include_deleted:
        rows = rows.filter(deleted_at__isnull=True)
    return get_object_or_404(
        rows.filter(scope("view_departments").departments_filter(), organization_type="DEPARTMENT"),
        pk=department_id,
    )


@structure_read_snapshot()
def department_deletion_target(actor, department_id, *, lock=False, include_deleted=False):
    scope, require, _ = department_guard(actor)
    row = visible_department(scope, department_id, lock=lock, include_deleted=include_deleted)
    require("delete_department", [row.pk])
    return row


def department_profile_fields(row, data):
    after = {key: data[key] for key in ("sort_order", "remarks", "manager_user_id")}
    before = {key: getattr(row, key) for key in after} if row else {}
    return before, after


def parent_in_scope(scope, parent_id, *, company_id):
    # 公司根不是普通部门，只有明确 all 才能在根下新建/挂接。
    if parent_id == company_id:
        if not scope.allow_all or scope.deny_all:
            raise Http404
    elif not scope.department_allowed(parent_id):
        raise Http404


def subtree_ids(department):
    rows = list(Organization.objects.all().values_list("pk", "parent_id", "company_id"))
    children = {}
    for pk, parent_id, company_id in rows:
        children.setdefault(parent_id, []).append((pk, company_id))
    visited, pending = set(), [department.pk]
    while pending:
        pk = pending.pop()
        if pk in visited:
            raise HttpError(409, "部门子树存在循环，请先核实数据")
        visited.add(pk)
        for child, company_id in children.get(pk, []):
            if company_id != department.company_id:
                raise HttpError(409, "部门子树归属缺失或冲突，请先核实数据")
            pending.append(child)
    return visited
