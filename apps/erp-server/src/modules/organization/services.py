"""Organization structure services shared by API and integrations."""

from django.core.exceptions import PermissionDenied
from django.db import connection
from ninja.errors import HttpError

from .models import Organization, Position
from .use_cases.calendar import (
    company_calendar_projection as company_calendar_projection,
)
from .use_cases.calendar import (
    get_statutory_paid_holidays as get_statutory_paid_holidays,
)
from .use_cases.calendar import (
    list_calendar_days as list_calendar_days,
)
from .use_cases.calendar import (
    operating_calendar_companies as operating_calendar_companies,
)
from .use_cases.calendar import (
    payroll_calendar_dates as payroll_calendar_dates,
)
from .use_cases.calendar import (
    payroll_calendar_evidence as payroll_calendar_evidence,
)
from .use_cases.calendar import (
    payroll_statutory_paid_authority as payroll_statutory_paid_authority,
)
from .use_cases.calendar import (
    require_calendar_company as require_calendar_company,
)
from .use_cases.calendar import (
    save_calendar_day as save_calendar_day,
)
from .use_cases.calendar import (
    save_calendar_days_batch as save_calendar_days_batch,
)
from .use_cases.calendar import (
    save_statutory_paid_holidays as save_statutory_paid_holidays,
)
from .use_cases.calendar import (
    sole_calendar_company_id as sole_calendar_company_id,
)
from .use_cases.company_mapping import apply_company_mapping as apply_company_mapping
from .use_cases.company_upgrade import initialize_company_upgrade as initialize_company_upgrade
from .use_cases.department_authorization import (
    department_deletion_target as department_deletion_target,
)
from .use_cases.departments import department_update_plan as department_update_plan
from .use_cases.departments import save_department as save_department
from .use_cases.departments import update_department as update_department
from .use_cases.foundation import (
    delete_structure_resource as delete_structure_resource,
)
from .use_cases.foundation import (
    is_department_manager as is_department_manager,
)
from .use_cases.foundation import (
    manager_options as manager_options,
)
from .use_cases.foundation import position_configuration_options as position_configuration_options
from .use_cases.foundation import (
    position_is_selectable as position_is_selectable,
)
from .use_cases.foundation import (
    save_department_profile as save_department_profile,
)
from .use_cases.foundation import (
    save_position_profile as save_position_profile,
)
from .use_cases.group_configuration import group_company_valid as group_company_valid
from .use_cases.group_configuration import group_department_options as group_department_options
from .use_cases.group_configuration import group_department_valid as group_department_valid
from .use_cases.holiday_calendar import (
    apply_holiday_calendar as apply_holiday_calendar,
)
from .use_cases.holiday_calendar import (
    calendar_sync_policy as calendar_sync_policy,
)
from .use_cases.holiday_calendar import (
    preview_holiday_calendar as preview_holiday_calendar,
)
from .use_cases.holiday_calendar import (
    refresh_company_holiday_calendar as refresh_company_holiday_calendar,
)
from .use_cases.holiday_calendar import (
    save_calendar_sync_policy as save_calendar_sync_policy,
)
from .use_cases.holiday_calendar import (
    schedule_holiday_calendar_refresh as schedule_holiday_calendar_refresh,
)
from .use_cases.initial_structure import (
    initialize_department_structure as initialize_department_structure,
)
from .use_cases.mappings import bind_feishu_department as bind_feishu_department
from .use_cases.mappings import bind_feishu_position as bind_feishu_position
from .use_cases.model_inventory import audit_organization_model as audit_organization_model
from .use_cases.positions import save_position as save_position
from .use_cases.positions import update_position as update_position
from .use_cases.resource_validity import (
    ValidityMode as ValidityMode,
)
from .use_cases.resource_validity import (
    resource_is_selectable as resource_is_selectable,
)
from .use_cases.structure import list_companies as list_companies
from .use_cases.structure import save_company as save_company
from .use_cases.structure import update_company as update_company
from .use_cases.work_locations import delete_work_location as delete_work_location
from .use_cases.work_locations import (
    list_work_locations as list_work_locations,
)
from .use_cases.work_locations import (
    save_work_location as save_work_location,
)
from .use_cases.work_locations import selectable_work_location as selectable_work_location
from .use_cases.work_locations import (
    selectable_work_location_options as selectable_work_location_options,
)
from .use_cases.work_locations import work_location_for_business as work_location_for_business

_STRUCTURE_LOCK_ID = 815174221


def lock_structure_mutation():
    """Serialize tree edits, position changes and new assignments in one transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_STRUCTURE_LOCK_ID])


def try_lock_structure_mutation() -> bool:
    """Non-blocking variant for callers that already hold person locks; False means busy."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [_STRUCTURE_LOCK_ID])
        return bool(cursor.fetchone()[0])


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

    rows = Organization.objects.filter(organization_type="DEPARTMENT", deleted_at__isnull=True)
    if business_permissions_enabled():
        rows = rows.filter(
            business_read_scope(actor, "organization.view_departments").departments_filter()
        )
    else:
        _require_read(actor, "view_departments")
    return list(
        rows.select_related("company", "manager_user__logingrant").order_by(
            "sort_order", "organization_id"
        )
    )


def list_positions(actor):
    _require_read(actor, "view_positions")
    return list(
        Position.objects.filter(deleted_at__isnull=True)
        .select_related("company", "department")
        .order_by("position_id")
    )


def department_options(actor, *, operation=None, department_id=None):
    """明确动作返回读写交集选项；无动作的旧入口仅接受公司级全量权限。"""
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    if operation is not None:
        from .use_cases.department_options import action_department_options

        if operation not in {"create_department", "reparent_department"}:
            raise HttpError(422, "不支持的部门维护操作")
        return action_department_options(actor, operation, department_id)
    if department_id is not None:
        raise HttpError(422, "指定源部门时必须明确维护操作")

    if business_permissions_enabled():
        scopes = business_authorization_summary(actor, granular=True)["scopes"]
        if not any(
            scopes[code] == "all"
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


from .cli import (  # noqa: E402
    cli_operations as cli_operations,
)
from .cli import (  # noqa: E402
    cli_read as cli_read,
)
from .cli import (  # noqa: E402
    cli_sensitive_authorize_plan as cli_sensitive_authorize_plan,
)
from .cli import (  # noqa: E402
    cli_sensitive_execute as cli_sensitive_execute,
)
from .cli import (  # noqa: E402
    cli_sensitive_prepare as cli_sensitive_prepare,
)
from .cli import (  # noqa: E402
    cli_sensitive_preview as cli_sensitive_preview,
)
from .cli import (  # noqa: E402
    cli_sensitive_result as cli_sensitive_result,
)
from .cli import (  # noqa: E402
    cli_write as cli_write,
)
from .cli import (  # noqa: E402
    cli_write_result as cli_write_result,
)
