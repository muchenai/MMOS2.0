"""Organization structure services shared by API and integrations."""

from functools import partial
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person

from .models import FeishuDepartmentMapping, Organization, Position
from .schemas import OrganizationInput, OrganizationUpdateInput, PositionInput, PositionUpdateInput

_STRUCTURE_LOCK_ID = 815174221


def lock_structure_mutation():
    """Serialize tree edits, position changes and new assignments in one transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_STRUCTURE_LOCK_ID])


def _require_manage(actor):
    if not actor or not actor.is_active or not actor.has_perm("organization.manage_structure"):
        raise PermissionDenied


def _require_operation(actor, operation, *, scopes=None):
    from modules.iam.services import business_permissions_enabled, require_business_permission

    if scopes is not None:
        if scopes["organization." + operation] == "none":
            raise PermissionDenied
        return
    if business_permissions_enabled():
        require_business_permission(actor, "organization." + operation)
    else:
        _require_manage(actor)


def _require_read(actor, operation):
    from modules.iam.services import business_permissions_enabled, require_business_permission

    if business_permissions_enabled():
        require_business_permission(actor, "organization." + operation)
        return
    if (
        not actor
        or not actor.is_active
        or not (
            actor.has_perm("organization.manage_structure")
            or actor.has_perm("hr.manage_assignment")
        )
    ):
        raise PermissionDenied


def list_organizations(actor):
    _require_read(actor, "view_departments")
    return list(Organization.objects.order_by("organization_id"))


def list_positions(actor, organization_id=None):
    _require_read(actor, "view_positions")
    rows = Position.objects.order_by("position_id")
    if organization_id is not None:
        rows = rows.filter(organization_id=organization_id)
    return list(rows)


def department_options(actor):
    """Minimal inputs for authorized organization creation/reparenting or assignment."""
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    if business_permissions_enabled():
        scopes = business_authorization_summary(actor, granular=True)["scopes"]
        if not any(
            scopes[code] != "none"
            for code in (
                "organization.create_department",
                "organization.reparent_department",
                "organization.create_position",
                "organization.edit_position",
                "hr.change_primary_assignment",
            )
        ):
            raise PermissionDenied
    else:
        _require_read(actor, "view_departments")
    return list(
        Organization.objects.filter(status="ACTIVE")
        .order_by("organization_id")
        .values(id=F("organization_id"), name=F("organization_name"))
    )


def _validated_update(schema, data):
    try:
        return schema.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None


def _check_organization_deactivation(organization):
    if Organization.objects.filter(parent=organization, status="ACTIVE").exists():
        raise HttpError(409, "存在启用的下级部门")
    if Position.objects.filter(organization=organization, status="ACTIVE").exists():
        raise HttpError(409, "部门存在启用的职位")
    if Person.objects.filter(organization=organization, status="ACTIVE").exists() or (
        EmploymentAssignment.objects.filter(organization=organization, status="ACTIVE").exists()
    ):
        raise HttpError(409, "部门仍有在岗人员")


@transaction.atomic
def save_organization(actor, data, organization_id=None):
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    lock_structure_mutation()
    scopes = (
        business_authorization_summary(actor, granular=True)["scopes"]
        if business_permissions_enabled()
        else None
    )
    require_operation = partial(_require_operation, actor, scopes=scopes)
    require_operation("view_departments" if organization_id is not None else "create_department")
    data = (
        _validated_update(OrganizationUpdateInput, data)
        if organization_id is not None
        else validated(OrganizationInput, data)
    )
    organization = (
        get_object_or_404(Organization.objects.select_for_update(), pk=organization_id)
        if organization_id is not None
        else None
    )
    if organization:
        data = {key: value for key, value in data.items() if getattr(organization, key) != value}
        for field, operation in (
            ("organization_name", "edit_department"),
            ("parent_id", "reparent_department"),
            ("status", "set_department_status"),
        ):
            if field in data:
                require_operation(operation)
        if not data:
            return organization
    elif data["status"] == "INACTIVE":
        require_operation("set_department_status")
    before = {key: getattr(organization, key) for key in data} if organization else {}
    parent_id = data.get("parent_id", organization.parent_id if organization else None)
    parent = get_object_or_404(Organization, pk=parent_id) if parent_id is not None else None
    if (
        ("parent_id" in data or data.get("status") == "ACTIVE")
        and parent
        and parent.status != "ACTIVE"
    ):
        raise HttpError(409, "上级部门已停用")
    if organization and "parent_id" in data and parent:
        ancestor = parent
        while ancestor is not None:
            if ancestor.pk == organization.pk:
                raise HttpError(409, "部门不能移至自身或下级部门")
            ancestor = ancestor.parent
    if organization and organization.status == "ACTIVE" and data.get("status") == "INACTIVE":
        _check_organization_deactivation(organization)
    if organization is None:
        organization = Organization.objects.create(
            organization_code=f"ORG-{uuid4().hex[:16].upper()}",
            organization_name=data["organization_name"],
            parent=parent,
            status=data["status"],
        )
        action = "department.created"
    else:
        for key, value in data.items():
            setattr(organization, key, value)
        organization.save(update_fields=[*data, "updated_at"])
        action = "department.updated"
    if before and "parent_id" in data:
        record_business_operation(
            actor=actor,
            action="department.reparented",
            object_type="department",
            object_id=organization.pk,
            before={"parent_id": before["parent_id"]},
            after={"parent_id": data["parent_id"]},
        )
    record_business_operation(
        actor=actor,
        action=action,
        object_type="department",
        object_id=organization.pk,
        before=before,
        after=data,
    )
    return organization


@transaction.atomic
def save_position(actor, data, position_id=None):
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    lock_structure_mutation()
    scopes = (
        business_authorization_summary(actor, granular=True)["scopes"]
        if business_permissions_enabled()
        else None
    )
    require_operation = partial(_require_operation, actor, scopes=scopes)
    require_operation("view_positions" if position_id is not None else "create_position")
    data = (
        _validated_update(PositionUpdateInput, data)
        if position_id is not None
        else validated(PositionInput, data)
    )
    position = (
        get_object_or_404(Position.objects.select_for_update(), pk=position_id)
        if position_id is not None
        else None
    )
    if position:
        data = {key: value for key, value in data.items() if getattr(position, key) != value}
        if set(data) - {"status"}:
            require_operation("edit_position")
        if "status" in data:
            require_operation("set_position_status")
        if not data:
            return position
    elif data["status"] == "INACTIVE":
        require_operation("set_position_status")
    before = {key: getattr(position, key) for key in data} if position else {}
    organization_id = data.get("organization_id", position.organization_id if position else None)
    organization = get_object_or_404(Organization, pk=organization_id)
    if (
        "organization_id" in data or data.get("status") == "ACTIVE"
    ) and organization.status != "ACTIVE":
        raise HttpError(409, "不能选择已停用部门")
    in_use = position and (
        Person.objects.filter(position=position, status="ACTIVE").exists()
        or EmploymentAssignment.objects.filter(position=position, status="ACTIVE").exists()
    )
    if in_use and position.organization_id != organization.pk:
        raise HttpError(409, "在用职位不能移动部门")
    if in_use and position.status == "ACTIVE" and data.get("status") == "INACTIVE":
        raise HttpError(409, "职位仍有在岗人员")
    if position is None:
        position = Position.objects.create(
            position_code=f"POS-{uuid4().hex[:16].upper()}",
            position_name=data["position_name"],
            organization=organization,
            status=data["status"],
        )
        action = "position.created"
    else:
        for key, value in data.items():
            setattr(position, key, value)
        position.save(update_fields=[*data, "updated_at"])
        action = "position.updated"
    record_business_operation(
        actor=actor,
        action=action,
        object_type="position",
        object_id=position.pk,
        before=before,
        after=data,
    )
    return position


@transaction.atomic
def bind_feishu_department(external_id, organization, tenant_key):
    """Bind an external department once; never silently reassign an existing mapping."""
    external_id = str(external_id).strip()
    tenant_key = str(tenant_key).strip()
    if not external_id or not tenant_key or len(external_id) > 128 or len(tenant_key) > 128:
        raise HttpError(422, "飞书部门 ID 和租户标识不能为空或超长")
    organization = get_object_or_404(Organization, pk=organization.pk)
    try:
        with transaction.atomic():
            mapping, _ = FeishuDepartmentMapping.objects.get_or_create(
                tenant_key=tenant_key,
                external_id=external_id,
                defaults={"organization": organization},
            )
    except IntegrityError:
        raise HttpError(409, "部门已有其他飞书映射") from None
    if mapping.organization_id != organization.pk:
        raise HttpError(409, "飞书部门 ID 已映射其他部门")
    return mapping
