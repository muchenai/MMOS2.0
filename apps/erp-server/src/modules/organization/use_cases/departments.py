"""显式公司部门命令；不接收旧字段、不自动回填、不修改 HR。"""

from dataclasses import asdict
from uuid import uuid4

from django.db import transaction
from django.db.models.functions import Trim
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit

from ..foundation_schemas import DepartmentProfileInput
from ..models import Organization
from ..schemas import DepartmentCommandInput, OrganizationUpdateInput
from ..types import DepartmentCommand
from .department_authorization import (
    department_guard,
    department_profile_fields,
    parent_in_scope,
    subtree_ids,
    visible_department,
)
from .resource_validation import active_company, check_owned, check_version, structure_read_snapshot


def _parent(company, parent_id, department, *, allow_inactive=False):
    parent = get_object_or_404(Organization, pk=parent_id)
    # 一直检查到公司根，既拒绝新环，也拒绝已存在的脏环，不能无限遍历。
    seen = {department.pk} if department else set()
    node = parent
    while node.pk != company.pk:
        if node.pk in seen:
            raise HttpError(409, "部门层级存在循环，不能移至自身或下级")
        seen.add(node.pk)
        if node.organization_type != "DEPARTMENT" or node.company_id != company.pk:
            raise HttpError(422, "上级部门必须属于同一公司")
        if node.deleted_at is not None or node.status not in {"ACTIVE", "INACTIVE"}:
            raise HttpError(409, "上级部门已删除或状态待核对")
        if node.status != "ACTIVE" and not allow_inactive:
            raise HttpError(409, "上级部门已停用，不能新建或移入部门")
        if node.parent_id is None:
            raise HttpError(409, "上级部门未连接公司根，请先核实层级")
        node = get_object_or_404(Organization, pk=node.parent_id)
    return parent


def _authorize_update(
    guard, row, company, *, name, parent_id, status, profile_changed=False, required=()
):
    """以实际变更决定动作；读取历史计划也须保有计划原本需要的动作权限。"""
    scope, require, validate = guard
    operations = set(required)
    moving, changing_status = parent_id != row.parent_id, status != row.status
    if name != row.organization_name or profile_changed:
        operations.add("edit_department")
    if moving:
        operations.add("reparent_department")
    if changing_status:
        operations.add("set_department_status")
    if not operations:
        return []
    for operation in sorted(operations):
        require(operation, [row.pk])
    structural = operations & {"reparent_department", "set_department_status"}
    if structural:
        affected = subtree_ids(row)
        require("view_departments", affected)
        for operation in sorted(structural):
            require(operation, affected)
    if "reparent_department" in operations:
        parent_in_scope(scope("reparent_department"), parent_id, company_id=company.pk)
        parent_in_scope(scope("view_departments"), parent_id, company_id=company.pk)
    _parent(
        company,
        parent_id,
        row,
        allow_inactive=not moving and not (row.status == "INACTIVE" and status == "ACTIVE"),
    )
    if moving or changing_status:
        validate(row.pk, parent_id=parent_id, status=status)
    return sorted(operations)


@structure_read_snapshot()
def department_update_plan(
    actor, department_id, payload, *, profile, lock=False, required_operations=()
):
    guard = department_guard(actor)
    row = visible_department(guard[0], department_id, lock=lock)
    data = validated(DepartmentProfileInput if profile else OrganizationUpdateInput, payload)
    company = active_company(data["company_id"], lock=lock)
    check_owned(row, company)
    before, after = department_profile_fields(row, data) if profile else ({}, {})
    operations = _authorize_update(
        guard,
        row,
        company,
        name=data["name"] or row.organization_name,
        parent_id=data["parent_id"] or row.parent_id,
        status=data["status"] or row.status,
        profile_changed=before != after,
        required=required_operations,
    )
    return row, operations


@transaction.atomic
def save_department(actor, command: DepartmentCommand, department_id=None):
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    return _save_department(actor, command, department_id, department_guard(actor))


def _save_department(actor, command, department_id, guard):
    from modules.iam.services import advance_authorization_revision

    scope, _, _ = guard
    scope("create_department" if department_id is None else "view_departments")
    if not isinstance(command, DepartmentCommand):
        raise HttpError(422, "部门维护必须使用明确的公司命令")
    data = validated(DepartmentCommandInput, asdict(command))
    department = visible_department(scope, department_id) if department_id is not None else None
    company = active_company(data["company_id"])
    check_owned(department, company)
    check_version(department, data["expected_version"])
    before = (
        {
            "organization_name": department.organization_name,
            "company_id": department.company_id,
            "parent_id": department.parent_id,
            "status": department.status,
            "version": department.version,
            "assignment_access_preserved": department.assignment_access_preserved,
        }
        if department
        else {}
    )
    after = dict(
        organization_name=data["name"],
        company_id=company.pk,
        parent_id=data["parent_id"],
        status=data["status"],
    )
    # 旧停用资料只有明确重新启用时，才解除旧资料保护，并写入审计。
    if department and department.status == "INACTIVE" and after["status"] == "ACTIVE":
        after["assignment_access_preserved"] = True
    changed = {key for key, value in after.items() if before.get(key) != value}
    if department:
        if not changed:
            return department
        _authorize_update(
            guard,
            department,
            company,
            name=data["name"],
            parent_id=data["parent_id"],
            status=data["status"],
        )
    else:
        if after["status"] != "ACTIVE":
            parent_in_scope(
                scope("set_department_status"), data["parent_id"], company_id=company.pk
            )
        parent_in_scope(scope("create_department"), data["parent_id"], company_id=company.pk)
        parent_in_scope(scope("view_departments"), data["parent_id"], company_id=company.pk)
        _parent(company, data["parent_id"], None)
    # 新规则允许带引用停用；不改人员、项目和授权，删除检查保持独立。
    if (
        Organization.objects.annotate(normalized_name=Trim("organization_name"))
        .filter(
            company=company,
            parent_id=after["parent_id"],
            normalized_name=after["organization_name"],
            deleted_at__isnull=True,
            organization_type="DEPARTMENT",
        )
        .exclude(pk=department.pk if department else None)
        .exists()
    ):
        raise HttpError(409, "同一上级下已有同名部门")
    if department is None:
        department = Organization.objects.create(
            organization_code=f"ORG-{uuid4().hex[:16].upper()}",
            organization_name=after["organization_name"],
            company=company,
            parent_id=after["parent_id"],
            organization_type="DEPARTMENT",
            status=after["status"],
        )
        action = "department.created"
    else:
        for key, value in after.items():
            setattr(department, key, value)
        department.version += 1
        department.save(update_fields=[*after, "version", "updated_at"])
        action = "department.updated"
        if "parent_id" in changed:
            audit.record_business_operation(
                actor=actor,
                action="department.reparented",
                object_type="department",
                object_id=department.pk,
                before={"parent_id": before["parent_id"]},
                after={
                    "parent_id": department.parent_id,
                    "company_id": company.pk,
                    "version": department.version,
                },
            )
    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action=action,
        object_type="department",
        object_id=department.pk,
        before=before,
        after={**after, "version": department.version},
    )
    return department


@transaction.atomic
def update_department(
    actor, department_id, *, company_id, expected_version, name=None, parent_id=None, status=None
):
    """PATCH 在结构锁内合并省略字段，不能修改公司归属或绕过版本检查。"""
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    guard = department_guard(actor)
    row = visible_department(guard[0], department_id)
    if row.company_id != company_id:
        raise HttpError(409, "公司归属缺失或冲突，请使用明确的升级回填清单处理")
    return _save_department(
        actor,
        DepartmentCommand(
            row.organization_name if name is None else name,
            company_id,
            row.parent_id if parent_id is None else parent_id,
            row.status if status is None else status,
            expected_version,
        ),
        department_id,
        guard,
    )
