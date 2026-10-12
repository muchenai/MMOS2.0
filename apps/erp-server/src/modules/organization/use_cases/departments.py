"""显式公司部门命令；不接收旧字段、不自动回填、不修改 HR。"""

from dataclasses import asdict
from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import AuthorizationBinding, PermissionScope, ProjectAuthorizationPolicy

from ..models import Organization, Position
from ..schemas import DepartmentCommandInput
from ..types import DepartmentCommand
from .department_authorization import (
    department_guard,
    parent_in_scope,
    subtree_ids,
    visible_department,
)
from .resource_validation import active_company, check_owned, check_version


def _parent(company, parent_id, department):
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
        if node.status != "ACTIVE":
            raise HttpError(409, "上级部门已停用")
        if node.parent_id is None:
            raise HttpError(409, "上级部门未连接公司根，请先核实层级")
        node = get_object_or_404(Organization, pk=node.parent_id)
    return parent


def _check_deactivation(department):
    if Organization.objects.filter(parent=department, status="ACTIVE").exists():
        raise HttpError(409, "存在启用的下级部门")
    if (
        Person.objects.filter(organization=department, status="ACTIVE").exists()
        or EmploymentAssignment.objects.filter(
            organization=department, status="ACTIVE", effective_to__isnull=True
        ).exists()
    ):
        raise HttpError(409, "部门仍有有效人员或任职")
    if Position.objects.filter(
        organization=department, company__isnull=True, status="ACTIVE"
    ).exists():
        raise HttpError(409, "部门仍关联尚未确认公司归属的旧职位")
    if (
        AuthorizationBinding.objects.filter(department=department, is_active=True).exists()
        or PermissionScope.objects.filter(departments=department, is_active=True).exists()
        or ProjectAuthorizationPolicy.objects.filter(department=department).exists()
    ):
        raise HttpError(409, "部门仍有有效授权，请先处理权限配置")


@transaction.atomic
def save_department(actor, command: DepartmentCommand, department_id=None):
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    return _save_department(actor, command, department_id, department_guard(actor))


def _save_department(actor, command, department_id, guard):
    from modules.iam.services import advance_authorization_revision

    scope, require, validate = guard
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
    changed = {key for key, value in after.items() if before.get(key) != value}
    if department:
        for field, operation in (
            ("organization_name", "edit_department"),
            ("parent_id", "reparent_department"),
            ("status", "set_department_status"),
        ):
            if field in changed:
                require(operation, [department.pk])
        if not changed:
            return department
    elif after["status"] != "ACTIVE":
        parent_in_scope(scope("set_department_status"), data["parent_id"], company_id=company.pk)
    if department is None:
        parent_in_scope(scope("create_department"), data["parent_id"], company_id=company.pk)
        parent_in_scope(scope("view_departments"), data["parent_id"], company_id=company.pk)
    elif "parent_id" in changed:
        affected = subtree_ids(department)
        require("reparent_department", affected)
        require("view_departments", affected)
        parent_in_scope(scope("reparent_department"), data["parent_id"], company_id=company.pk)
        parent_in_scope(scope("view_departments"), data["parent_id"], company_id=company.pk)
    parent = _parent(company, after["parent_id"], department)
    if department and changed & {"parent_id", "status"}:
        if "status" in changed:
            affected = subtree_ids(department)
            require("set_department_status", affected)
            require("view_departments", affected)
        validate(department.pk, parent_id=parent.pk, status=after["status"])
    if department and department.status == "ACTIVE" and after["status"] == "INACTIVE":
        _check_deactivation(department)
    if department is None:
        department = Organization.objects.create(
            organization_code=f"ORG-{uuid4().hex[:16].upper()}",
            organization_name=after["organization_name"],
            company=company,
            parent=parent,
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
