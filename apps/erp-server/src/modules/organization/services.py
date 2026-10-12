"""Organization structure services shared by API and integrations."""

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from .models import FeishuDepartmentMapping, Organization, Position
from .use_cases.company_mapping import apply_company_mapping as apply_company_mapping
from .use_cases.departments import save_department as save_department
from .use_cases.departments import update_department as update_department
from .use_cases.model_inventory import audit_organization_model as audit_organization_model
from .use_cases.positions import save_position as save_position
from .use_cases.positions import update_position as update_position
from .use_cases.structure import list_companies as list_companies
from .use_cases.structure import save_company as save_company
from .use_cases.structure import update_company as update_company

_STRUCTURE_LOCK_ID = 815174221


def lock_structure_mutation():
    """Serialize tree edits, position changes and new assignments in one transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_STRUCTURE_LOCK_ID])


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
    from modules.iam.services import business_permissions_enabled, business_read_scope

    rows = Organization.objects.filter(organization_type="DEPARTMENT")
    if business_permissions_enabled():
        rows = rows.filter(
            business_read_scope(actor, "organization.view_departments").departments_filter()
        )
    else:
        _require_read(actor, "view_departments")
    return list(rows.select_related("company").order_by("organization_id"))


def list_positions(actor):
    _require_read(actor, "view_positions")
    return list(Position.objects.select_related("company").order_by("position_id"))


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
    from modules.iam.services import company_department_valid

    rows = list(Organization.objects.order_by("organization_id"))
    companies = [row for row in rows if row.organization_type == "COMPANY"]
    if len(companies) != 1:
        raise HttpError(409, "公司归属尚未确认，请先完成升级回填")
    company = companies[0]
    if (
        company.status != "ACTIVE"
        or company.parent_id is not None
        or company.company_id is not None
    ):
        raise HttpError(409, "公司结构异常或已停用")
    context = {"departments": {row.pk: row for row in rows}}
    return [
        dict(
            id=row.pk,
            name=row.organization_name,
            company_id=company.pk,
            kind=row.organization_type,
            version=row.version,
        )
        for row in rows
        if row.pk == company.pk or company_department_valid(row.pk, company.pk, context)
    ]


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
