"""Phase 3 CLI adapter for Organization structure, work locations & company calendar."""

from __future__ import annotations

from datetime import date
from typing import Literal

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    UUID_IDEMPOTENCY_KEY_SCHEMA,
    EmptyInput,
    facts_digest,
    list_output,
    read_spec,
    strict_input_from,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview

from .calendar_schemas import (
    CalendarAnnualApplyInput,
    CalendarAnnualApplyOut,
    CalendarAnnualPreviewInput,
    CalendarAnnualPreviewOut,
    CalendarDayBatchItemInput,
    CalendarDayInput,
    CalendarDayOut,
    CalendarDaysBatchInput,
    CalendarDaysBatchOut,
    CalendarDaysOut,
    CalendarStatutoryPaidInput,
    CalendarStatutoryPaidOut,
    CalendarSyncPolicyInput,
    CalendarSyncPolicyOut,
)
from .foundation_schemas import (
    DepartmentInitializationInput,
    DepartmentInitializationOut,
    DepartmentProfileInput,
    ManagerOption,
    PositionConfigurationOptions,
    PositionProfileInput,
    StructureDeleted,
    StructureDeleteInput,
)
from .location_schemas import (
    WorkLocationCreate,
    WorkLocationDelete,
    WorkLocationDeleted,
    WorkLocationOut,
    WorkLocationsOut,
    WorkLocationUpdate,
)
from .schemas import (
    CompanyInput,
    CompanyOut,
    CompanyUpdateInput,
    DepartmentOption,
    OrganizationInput,
    OrganizationOut,
    OrganizationUpdateInput,
    PositionOut,
    PositionUpdateInput,
)
from .types import CompanyCommand, DepartmentCommand

_PREFIX = "/api/v1/organization/"


# ---------------------------------------------------------------------------
# Strict Input & List Output Schemas
# ---------------------------------------------------------------------------


class CompanyIdInput(StrictSchema):
    company_id: PositiveId


class DepartmentOptionsInput(StrictSchema):
    operation: Literal["create_department", "reparent_department"] | None = None
    department_id: PositiveId | None = None


class ManagerOptionsInput(StrictSchema):
    company_id: PositiveId
    department_id: PositiveId | None = None
    search: str = Field(default="", max_length=200)
    selected_user_id: PositiveId | None = None
    selected_person_id: PositiveId | None = None


class CalendarDaysInput(StrictSchema):
    company_id: PositiveId
    date_from: date
    date_to: date


CompanyUpdateCliInput = strict_input_from(
    "CliCompanyUpdateInput",
    CompanyUpdateInput,
    extra_fields={"company_id": (PositiveId, ...)},
)
DepartmentUpdateCliInput = strict_input_from(
    "CliDepartmentUpdateInput",
    OrganizationUpdateInput,
    extra_fields={"organization_id": (PositiveId, ...)},
)
PositionUpdateCliInput = strict_input_from(
    "CliPositionUpdateInput",
    PositionUpdateInput,
    extra_fields={"position_id": (PositiveId, ...)},
)
StructureDepartmentUpdateCliInput = strict_input_from(
    "CliStructureDepartmentUpdateInput",
    DepartmentProfileInput,
    extra_fields={"object_id": (PositiveId, ...)},
)
StructureDepartmentDeleteCliInput = strict_input_from(
    "CliStructureDepartmentDeleteInput",
    StructureDeleteInput,
    extra_fields={"object_id": (PositiveId, ...)},
)
StructurePositionUpdateCliInput = strict_input_from(
    "CliStructurePositionUpdateInput",
    PositionProfileInput,
    extra_fields={"object_id": (PositiveId, ...)},
)
StructurePositionDeleteCliInput = strict_input_from(
    "CliStructurePositionDeleteInput",
    StructureDeleteInput,
    extra_fields={"object_id": (PositiveId, ...)},
)
WorkLocationUpdateCliInput = strict_input_from(
    "CliWorkLocationUpdateInput",
    WorkLocationUpdate,
    extra_fields={"location_id": (PositiveId, ...)},
)
WorkLocationDeleteCliInput = strict_input_from(
    "CliWorkLocationDeleteInput",
    WorkLocationDelete,
    extra_fields={"location_id": (PositiveId, ...)},
)
CalendarDayCliInput = strict_input_from(
    "CliCalendarDayInput",
    CalendarDayInput,
    extra_fields={"company_id": (PositiveId, ...)},
)
CalendarDayBatchItemCliInput = strict_input_from(
    "CliCalendarDayBatchItemInput", CalendarDayBatchItemInput
)
CalendarDaysBatchCliInput = strict_input_from(
    "CliCalendarDaysBatchInput",
    CalendarDaysBatchInput,
    extra_fields={
        "company_id": (PositiveId, ...),
        "items": (list[CalendarDayBatchItemCliInput], Field(min_length=1, max_length=62)),
    },
)
CalendarAnnualPreviewCliInput = strict_input_from(
    "CliCalendarAnnualPreviewInput",
    CalendarAnnualPreviewInput,
    extra_fields={"company_id": (PositiveId, ...)},
)
CalendarAnnualApplyCliInput = strict_input_from(
    "CliCalendarAnnualApplyInput",
    CalendarAnnualApplyInput,
    extra_fields={"company_id": (PositiveId, ...)},
)
CalendarSyncPolicyCliInput = strict_input_from(
    "CliCalendarSyncPolicyInput",
    CalendarSyncPolicyInput,
    extra_fields={"company_id": (PositiveId, ...)},
)
CalendarStatutoryPaidQueryCliInput = strict_input_from(
    "CliCalendarStatutoryPaidQueryInput",
    StrictSchema,
    extra_fields={
        "company_id": (PositiveId, ...),
        "month": (str, Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")),
    },
)
CalendarStatutoryPaidCliInput = strict_input_from(
    "CliCalendarStatutoryPaidInput",
    CalendarStatutoryPaidInput,
    extra_fields={"company_id": (PositiveId, ...)},
)

CliCompanyList = list_output(CompanyOut, name="CliCompanyList")
CliOrganizationList = list_output(OrganizationOut, name="CliOrganizationList")
CliDepartmentOptionList = list_output(DepartmentOption, name="CliDepartmentOptionList")
CliPositionList = list_output(PositionOut, name="CliPositionList")
CliManagerOptionList = list_output(ManagerOption, name="CliManagerOptionList")


# ---------------------------------------------------------------------------
# Operation Specs (30 commands = 100% of /api/v1/organization/*)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "org.company.list",
        "organization:read",
        EmptyInput,
        CliCompanyList,
        f"GET {_PREFIX}companies",
        domain="organization",
        group="organization",
        title_zh="公司列表",
    ),
    read_spec(
        "org.department.list",
        "organization:read",
        EmptyInput,
        CliOrganizationList,
        f"GET {_PREFIX}departments",
        domain="organization",
        group="organization",
        title_zh="部门列表",
    ),
    read_spec(
        "org.department.options",
        "organization:read",
        DepartmentOptionsInput,
        CliDepartmentOptionList,
        f"GET {_PREFIX}department-options",
        domain="organization",
        group="organization",
        title_zh="部门选择项列表",
    ),
    read_spec(
        "org.position.list",
        "organization:read",
        EmptyInput,
        CliPositionList,
        f"GET {_PREFIX}positions",
        domain="organization",
        group="organization",
        title_zh="岗位列表",
    ),
    read_spec(
        "org.structure.position-options",
        "organization:read",
        CompanyIdInput,
        PositionConfigurationOptions,
        f"GET {_PREFIX}structure/position-configuration-options",
        domain="organization",
        group="organization",
        title_zh="岗位配置字典选项",
    ),
    read_spec(
        "org.structure.manager-options",
        "organization:read",
        ManagerOptionsInput,
        CliManagerOptionList,
        f"GET {_PREFIX}structure/manager-options",
        domain="organization",
        group="organization",
        title_zh="部门/岗位负责人选项",
    ),
    read_spec(
        "org.work-location.list",
        "organization:read",
        EmptyInput,
        WorkLocationsOut,
        f"GET {_PREFIX}work-locations",
        domain="organization",
        group="organization",
        title_zh="工作地点列表",
    ),
    read_spec(
        "org.calendar.list",
        "organization:calendar:read",
        CalendarDaysInput,
        CalendarDaysOut,
        f"GET {_PREFIX}calendar-days",
        domain="organization",
        group="organization",
        title_zh="公司工作日历查询",
    ),
    read_spec(
        "org.calendar.sync-policy.get",
        "organization:calendar:read",
        CompanyIdInput,
        CalendarSyncPolicyOut,
        f"GET {_PREFIX}calendar-days/sync-policy",
        domain="organization",
        group="organization",
        title_zh="公司日历自动同步策略查询",
    ),
    read_spec(
        "org.calendar.statutory-paid.get",
        "organization:calendar:read",
        CalendarStatutoryPaidQueryCliInput,
        CalendarStatutoryPaidOut,
        f"GET {_PREFIX}calendar-days/statutory-paid",
        domain="organization",
        group="organization",
        title_zh="查询月度国家法定带薪节假日核定清单",
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "org.company.create",
        "organization:write",
        CompanyInput,
        CompanyOut,
        f"POST {_PREFIX}companies",
        domain="organization",
        group="organization",
        title_zh="新增公司",
    ),
    write_spec(
        "org.department.create",
        "organization:write",
        OrganizationInput,
        OrganizationOut,
        f"POST {_PREFIX}departments",
        domain="organization",
        group="organization",
        title_zh="新增部门（基础入口）",
    ),
    write_spec(
        "org.position.create",
        "organization:write",
        PositionProfileInput,
        PositionOut,
        f"POST {_PREFIX}positions",
        domain="organization",
        group="organization",
        title_zh="新增岗位（基础入口）",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    write_spec(
        "org.structure.department.create",
        "organization:write",
        DepartmentProfileInput,
        OrganizationOut,
        f"POST {_PREFIX}structure/departments",
        domain="organization",
        group="organization",
        title_zh="新增部门配置档案",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    write_spec(
        "org.structure.position.create",
        "organization:write",
        PositionProfileInput,
        PositionOut,
        f"POST {_PREFIX}structure/positions",
        domain="organization",
        group="organization",
        title_zh="新增岗位配置档案",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    write_spec(
        "org.work-location.create",
        "organization:write",
        WorkLocationCreate,
        WorkLocationOut,
        f"POST {_PREFIX}work-locations",
        domain="organization",
        group="organization",
        title_zh="新增工作地点",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    write_spec(
        "org.calendar.annual.preview",
        "organization:calendar:write",
        CalendarAnnualPreviewCliInput,
        CalendarAnnualPreviewOut,
        f"POST {_PREFIX}calendar-days/annual/preview",
        domain="organization",
        group="organization",
        title_zh="预览年度节假日工作日历",
    ),
    write_spec(
        "org.calendar.save",
        "organization:calendar:write",
        CalendarDayCliInput,
        CalendarDayOut,
        f"PUT {_PREFIX}calendar-days",
        domain="organization",
        group="organization",
        title_zh="保存单日公司工作日历",
    ),
    write_spec(
        "org.calendar.statutory-paid.save",
        "organization:calendar:write",
        CalendarStatutoryPaidCliInput,
        CalendarStatutoryPaidOut,
        f"PUT {_PREFIX}calendar-days/statutory-paid",
        domain="organization",
        group="organization",
        title_zh="核定月度国家法定带薪节假日清单",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "org.company.update",
        "organization:write",
        CompanyUpdateCliInput,
        CompanyOut,
        f"PATCH {_PREFIX}companies/{{company_id}}",
        domain="organization",
        group="organization",
        title_zh="修改公司资料或停用公司",
        confirmation_mode="session",
    ),
    write_spec(
        "org.department.update",
        "organization:write",
        DepartmentUpdateCliInput,
        OrganizationOut,
        f"PATCH {_PREFIX}departments/{{organization_id}}",
        domain="organization",
        group="organization",
        title_zh="修改部门基础资料或状态",
        confirmation_mode="session",
    ),
    write_spec(
        "org.position.update",
        "organization:write",
        PositionUpdateCliInput,
        PositionOut,
        f"PATCH {_PREFIX}positions/{{position_id}}",
        domain="organization",
        group="organization",
        title_zh="修改岗位基础资料或状态",
        confirmation_mode="session",
    ),
    write_spec(
        "org.structure.department.update",
        "organization:write",
        StructureDepartmentUpdateCliInput,
        OrganizationOut,
        f"PUT {_PREFIX}structure/departments/{{object_id}}",
        domain="organization",
        group="organization",
        title_zh="更新部门配置档案（含负责人与层级）",
        confirmation_mode="session",
    ),
    write_spec(
        "org.structure.position.update",
        "organization:write",
        StructurePositionUpdateCliInput,
        PositionOut,
        f"PUT {_PREFIX}structure/positions/{{object_id}}",
        domain="organization",
        group="organization",
        title_zh="更新岗位配置档案或状态",
        confirmation_mode="session",
    ),
    write_spec(
        "org.work-location.update",
        "organization:write",
        WorkLocationUpdateCliInput,
        WorkLocationOut,
        f"PUT {_PREFIX}work-locations/{{location_id}}",
        domain="organization",
        group="organization",
        title_zh="修改工作地点或状态",
        confirmation_mode="session",
    ),
    write_spec(
        "org.calendar.batch-save",
        "organization:calendar:write",
        CalendarDaysBatchCliInput,
        CalendarDaysBatchOut,
        f"PUT {_PREFIX}calendar-days/batch",
        domain="organization",
        group="organization",
        title_zh="批量保存公司工作日历",
        confirmation_mode="session",
    ),
    write_spec(
        "org.structure.department.delete",
        "organization:delete",
        StructureDepartmentDeleteCliInput,
        StructureDeleted,
        f"DELETE {_PREFIX}structure/departments/{{object_id}}",
        domain="organization",
        group="organization",
        title_zh="删除部门",
        confirmation_mode="session",
    ),
    write_spec(
        "org.structure.position.delete",
        "organization:delete",
        StructurePositionDeleteCliInput,
        StructureDeleted,
        f"DELETE {_PREFIX}structure/positions/{{object_id}}",
        domain="organization",
        group="organization",
        title_zh="删除岗位",
        confirmation_mode="session",
    ),
    write_spec(
        "org.structure.department-initialization",
        "organization:initialize",
        DepartmentInitializationInput,
        DepartmentInitializationOut,
        f"POST {_PREFIX}structure/department-initialization",
        domain="organization",
        group="organization",
        title_zh="预览或执行公司默认部门初始化",
        confirmation_mode="session",
    ),
    write_spec(
        "org.work-location.delete",
        "organization:delete",
        WorkLocationDeleteCliInput,
        WorkLocationDeleted,
        f"DELETE {_PREFIX}work-locations/{{location_id}}",
        domain="organization",
        group="organization",
        title_zh="删除工作地点",
        confirmation_mode="session",
    ),
    write_spec(
        "org.calendar.annual.apply",
        "organization:calendar:apply",
        CalendarAnnualApplyCliInput,
        CalendarAnnualApplyOut,
        f"POST {_PREFIX}calendar-days/annual/apply",
        domain="organization",
        group="organization",
        title_zh="应用年度节假日工作日历",
        confirmation_mode="session",
    ),
    write_spec(
        "org.calendar.sync-policy.save",
        "organization:calendar:apply",
        CalendarSyncPolicyCliInput,
        CalendarSyncPolicyOut,
        f"PUT {_PREFIX}calendar-days/sync-policy",
        domain="organization",
        group="organization",
        title_zh="修改公司日历自动同步策略",
        confirmation_mode="session",
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in ALL_SPECS}


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


# ---------------------------------------------------------------------------
# Read Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "org.company.list":
        return {"items": services.list_companies(actor)}
    if command_id == "org.department.list":
        return {"items": services.list_organizations(actor)}
    if command_id == "org.department.options":
        return {"items": services.department_options(actor, **params)}
    if command_id == "org.position.list":
        return {"items": services.list_positions(actor)}
    if command_id == "org.structure.position-options":
        return services.position_configuration_options(actor, company_id=params["company_id"])
    if command_id == "org.structure.manager-options":
        return {"items": services.manager_options(actor, **params)}
    if command_id == "org.work-location.list":
        return services.list_work_locations(actor)
    if command_id == "org.calendar.list":
        return services.list_calendar_days(actor, **params)
    if command_id == "org.calendar.sync-policy.get":
        return services.calendar_sync_policy(actor, company_id=params["company_id"])
    if command_id == "org.calendar.statutory-paid.get":
        return services.get_statutory_paid_holidays(
            actor, company_id=params["company_id"], month=params["month"]
        )
    raise ValueError(f"Unknown organization read command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "org.company.create":
        obj = services.save_company(actor, CompanyCommand(**params))
        return {"company_id": obj.pk}, obj
    if command_id == "org.department.create":
        obj = services.save_department(actor, DepartmentCommand(**params))
        return {"organization_id": obj.pk}, obj
    if command_id in {"org.position.create", "org.structure.position.create"}:
        obj = services.save_position_profile(actor, params)
        return {"position_id": obj.pk}, obj
    if command_id == "org.structure.department.create":
        obj = services.save_department_profile(actor, params)
        return {"organization_id": obj.pk}, obj
    if command_id == "org.work-location.create":
        out = services.save_work_location(actor, params)
        return {"location_id": out["id"] if isinstance(out, dict) else out.id}, out
    if command_id == "org.calendar.annual.preview":
        out = services.preview_holiday_calendar(actor, **params)
        return {"company_id": params["company_id"], "snapshot": out}, out
    if command_id == "org.calendar.save":
        out = services.save_calendar_day(actor, **params)
        return {"company_id": params["company_id"], "day": str(params["day"])}, out
    if command_id == "org.calendar.statutory-paid.save":
        out = services.save_statutory_paid_holidays(actor, **params)
        return {"company_id": params["company_id"], "month": params["month"]}, out
    raise ValueError(f"Unknown organization write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import CompanyCalendarDay

    if command_id == "org.company.create":
        for row in services.list_companies(actor):
            if row.pk == reference["company_id"]:
                return row
        raise HttpError(404, "未找到公司记录")
    if command_id in {"org.department.create", "org.structure.department.create"}:
        for row in services.list_organizations(actor):
            if row.pk == reference["organization_id"]:
                return row
        raise HttpError(404, "未找到部门记录")
    if command_id in {"org.position.create", "org.structure.position.create"}:
        for row in services.list_positions(actor):
            if row.pk == reference["position_id"]:
                return row
        raise HttpError(404, "未找到岗位记录")
    if command_id == "org.work-location.create":
        payload = services.list_work_locations(actor)
        items = payload["items"] if isinstance(payload, dict) else payload.items
        for item in items:
            item_id = item["id"] if isinstance(item, dict) else item.id
            if item_id == reference["location_id"]:
                return item
        raise HttpError(404, "未找到工作地点记录")
    if command_id == "org.calendar.annual.preview":
        services.calendar_sync_policy(actor, company_id=reference["company_id"])
        return reference["snapshot"]
    if command_id == "org.calendar.save":
        day = date.fromisoformat(reference["day"])
        services.list_calendar_days(
            actor, company_id=reference["company_id"], date_from=day, date_to=day
        )
        return get_object_or_404(
            CompanyCalendarDay.objects.select_related("dataset"),
            company_id=reference["company_id"],
            day=day,
        )
    if command_id == "org.calendar.statutory-paid.save":
        return services.get_statutory_paid_holidays(
            actor, company_id=reference["company_id"], month=reference["month"]
        )
    raise ValueError(f"Unknown organization write result: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive (Session-Confirmed) Preview / Execute / Result
# ---------------------------------------------------------------------------


def _department_update_target(actor, command_id, params, *, lock=False, operations=()):
    from . import services

    payload = dict(params)
    profile = command_id == "org.structure.department.update"
    obj_id = payload.pop("object_id" if profile else "organization_id")
    return services.department_update_plan(
        actor, obj_id, payload, profile=profile, lock=lock, required_operations=operations
    )


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import CompanyCalendarSyncPolicy, Position, WorkLocation
    from .use_cases.calendar import require_calendar_company
    from .use_cases.foundation import operation_guard
    from .use_cases.holiday_calendar import _require_manager

    spec = SPECS_BY_ID[command_id]
    canonical = spec.input_schema.model_validate(params).model_dump(mode="json", exclude_unset=True)

    if lock:
        services.lock_structure_mutation()

    if command_id == "org.company.update":
        rows = services.list_companies(actor)
        row = next((r for r in rows if r.pk == canonical["company_id"]), None)
        if row is None:
            raise HttpError(404, "未找到公司记录")
        services._require_read(actor, "change_company")
        state = {"id": row.pk, "name": row.organization_name, "status": row.status}
        return SensitivePreview(
            canonical,
            {"company_id": row.pk, "facts_digest": facts_digest(state)},
            {"action": command_id, "company_id": row.pk, "name": row.organization_name},
        )

    if command_id in {"org.department.update", "org.structure.department.update"}:
        row, operations = _department_update_target(actor, command_id, canonical, lock=lock)
        if row.version != canonical.get("expected_version"):
            raise HttpError(409, "部门资料已变更，请刷新")
        state = {
            "id": row.pk,
            "version": row.version,
            "name": row.organization_name,
            "status": row.status,
        }
        return SensitivePreview(
            canonical,
            {
                "department_id": row.pk,
                "version": row.version,
                "operations": operations,
                "facts_digest": facts_digest(state),
            },
            {"action": command_id, "department_id": row.pk, "name": row.organization_name},
        )

    if command_id in {"org.position.update", "org.structure.position.update"}:
        obj_id = (
            canonical["position_id"]
            if command_id == "org.position.update"
            else canonical["object_id"]
        )
        require = operation_guard(actor)
        require("view_positions")
        require("change_position")
        qs = Position.objects.filter(deleted_at__isnull=True)
        row = get_object_or_404(qs.select_for_update() if lock else qs, pk=obj_id)
        if (
            command_id == "org.structure.position.update"
            and "expected_version" in canonical
            and row.version != canonical["expected_version"]
        ):
            raise HttpError(409, "岗位资料已变更，请刷新")
        state = {
            "id": row.pk,
            "version": row.version,
            "name": row.position_name,
            "status": row.status,
        }
        return SensitivePreview(
            canonical,
            {"position_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, "position_id": row.pk, "name": row.position_name},
        )

    if command_id == "org.work-location.update":
        require = operation_guard(actor)
        require("view_work_locations")
        require("change_work_location")
        qs = WorkLocation.objects.filter(deleted_at__isnull=True)
        row = get_object_or_404(qs.select_for_update() if lock else qs, pk=canonical["location_id"])
        if "expected_version" in canonical and row.version != canonical["expected_version"]:
            raise HttpError(409, "工作地点已变更，请刷新")
        state = {"id": row.pk, "version": row.version, "name": row.name, "status": row.status}
        return SensitivePreview(
            canonical,
            {"location_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, "location_id": row.pk, "name": row.name},
        )

    if command_id == "org.calendar.batch-save":
        _require_manager(actor)
        require_calendar_company(canonical["company_id"])
        days = sorted(str(item["day"]) for item in canonical["items"])
        return SensitivePreview(
            canonical,
            {
                "company_id": canonical["company_id"],
                "facts_digest": facts_digest({"company_id": canonical["company_id"], "days": days}),
            },
            {
                "action": command_id,
                "company_id": canonical["company_id"],
                "item_count": len(days),
            },
        )

    if command_id == "org.structure.department.delete":
        row = services.department_deletion_target(actor, canonical["object_id"], lock=lock)
        if row.version != canonical["expected_version"]:
            raise HttpError(409, "部门资料已变更，请刷新")
        state = {"id": row.pk, "version": row.version, "name": row.organization_name}
        return SensitivePreview(
            canonical,
            {"department_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, "department_id": row.pk, "name": row.organization_name},
        )

    if command_id == "org.structure.position.delete":
        require = operation_guard(actor)
        require("view_positions")
        require("delete_position")
        qs = Position.objects.filter(deleted_at__isnull=True)
        row = get_object_or_404(qs.select_for_update() if lock else qs, pk=canonical["object_id"])
        if row.version != canonical["expected_version"]:
            raise HttpError(409, "岗位资料已变更，请刷新")
        state = {"id": row.pk, "version": row.version, "name": row.position_name}
        return SensitivePreview(
            canonical,
            {"position_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, "position_id": row.pk, "name": row.position_name},
        )

    if command_id == "org.structure.department-initialization":
        preview = services.initialize_department_structure(
            actor, company_id=canonical["company_id"], apply=False, fingerprint=None
        )
        return SensitivePreview(
            canonical,
            {
                "company_id": canonical["company_id"],
                "facts_digest": facts_digest(preview),
            },
            {
                "action": command_id,
                "company_id": canonical["company_id"],
                "apply": canonical.get("apply", False),
                "item_count": len(preview["items"]),
            },
        )

    if command_id == "org.work-location.delete":
        require = operation_guard(actor)
        require("view_work_locations")
        require("delete_work_location")
        qs = WorkLocation.objects.filter(deleted_at__isnull=True)
        row = get_object_or_404(qs.select_for_update() if lock else qs, pk=canonical["location_id"])
        if row.version != canonical["expected_version"]:
            raise HttpError(409, "工作地点已变更，请刷新")
        state = {"id": row.pk, "version": row.version, "name": row.name}
        return SensitivePreview(
            canonical,
            {"location_id": row.pk, "version": row.version, "facts_digest": facts_digest(state)},
            {"action": command_id, "location_id": row.pk, "name": row.name},
        )

    if command_id == "org.calendar.annual.apply":
        _require_manager(actor)
        require_calendar_company(canonical["company_id"])
        policy = services.calendar_sync_policy(actor, company_id=canonical["company_id"])
        return SensitivePreview(
            canonical,
            {
                "company_id": canonical["company_id"],
                "facts_digest": facts_digest(
                    {
                        "company_id": canonical["company_id"],
                        "confirm_history": canonical.get("confirm_history", False),
                        "token_digest": facts_digest(canonical["token"]),
                        "policy_version": policy["version"],
                    }
                ),
            },
            {
                "action": command_id,
                "company_id": canonical["company_id"],
                "confirm_history": canonical.get("confirm_history", False),
                "status": "ENABLED" if policy["enabled"] else "MANUAL",
            },
        )

    if command_id == "org.calendar.sync-policy.save":
        _require_manager(actor)
        require_calendar_company(canonical["company_id"])
        qs = CompanyCalendarSyncPolicy.objects
        policy = (
            qs.select_for_update().filter(company_id=canonical["company_id"]).first()
            if lock
            else qs.filter(company_id=canonical["company_id"]).first()
        )
        current_version = policy.version if policy else 0
        if current_version != canonical["version"]:
            raise HttpError(409, "同步策略版本已变更，请刷新")
        state = {
            "company_id": canonical["company_id"],
            "version": current_version,
            "enabled": policy.enabled if policy else False,
        }
        return SensitivePreview(
            canonical,
            {
                "company_id": canonical["company_id"],
                "version": current_version,
                "facts_digest": facts_digest(state),
            },
            {
                "action": command_id,
                "company_id": canonical["company_id"],
                "enabled": canonical["enabled"],
                "version": current_version,
            },
        )

    raise ValueError(f"Unknown organization sensitive command: {command_id}")


def cli_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    from . import services
    from .use_cases.calendar import require_calendar_company
    from .use_cases.foundation import operation_guard
    from .use_cases.holiday_calendar import _require_manager

    if command_id == "org.company.update":
        services._require_read(actor, "change_company")
        return {"company_id": params["company_id"]}
    if command_id in {"org.department.update", "org.structure.department.update"}:
        row, _ = _department_update_target(
            actor, command_id, params, operations=bindings.get("operations", ())
        )
        return {"department_id": row.pk}
    if command_id in {"org.position.update", "org.structure.position.update"}:
        require = operation_guard(actor)
        require("view_positions")
        require("change_position")
        return {"position_id": params.get("position_id") or params.get("object_id")}
    if command_id == "org.work-location.update":
        require = operation_guard(actor)
        require("view_work_locations")
        require("change_work_location")
        return {"location_id": params["location_id"]}
    if command_id == "org.calendar.batch-save":
        _require_manager(actor)
        require_calendar_company(params["company_id"])
        return {"company_id": params["company_id"]}
    if command_id == "org.structure.department.delete":
        row = services.department_deletion_target(actor, params["object_id"], include_deleted=True)
        return {"department_id": row.pk}
    if command_id == "org.structure.position.delete":
        require = operation_guard(actor)
        require("view_positions")
        require("delete_position")
        return {"position_id": params["object_id"]}
    if command_id == "org.structure.department-initialization":
        return services.initialize_department_structure(
            actor, company_id=params["company_id"], apply=False, fingerprint=None
        )
    if command_id == "org.work-location.delete":
        require = operation_guard(actor)
        require("view_work_locations")
        require("delete_work_location")
        return {"location_id": params["location_id"]}
    if command_id in {"org.calendar.annual.apply", "org.calendar.sync-policy.save"}:
        _require_manager(actor)
        require_calendar_company(params["company_id"])
        return services.calendar_sync_policy(actor, company_id=params["company_id"])
    raise ValueError(f"Unknown organization authorize_plan: {command_id}")


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


@transaction.atomic
def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared):
    from . import services

    spec = SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump(exclude_unset=True)

    if command_id == "org.company.update":
        company_id = data.pop("company_id")
        out = services.update_company(actor, company_id, **data)
        return {"company_id": company_id}, out
    if command_id == "org.department.update":
        org_id = data.pop("organization_id")
        out = services.update_department(actor, org_id, **data)
        return {"organization_id": org_id}, out
    if command_id == "org.position.update":
        pos_id = data.pop("position_id")
        out = services.update_position(actor, pos_id, **data)
        return {"position_id": pos_id}, out
    if command_id == "org.structure.department.update":
        obj_id = data.pop("object_id")
        out = services.save_department_profile(actor, data, department_id=obj_id)
        return {"organization_id": obj_id}, out
    if command_id == "org.structure.position.update":
        obj_id = data.pop("object_id")
        out = services.save_position_profile(actor, data, position_id=obj_id)
        return {"position_id": obj_id}, out
    if command_id == "org.work-location.update":
        loc_id = data.pop("location_id")
        out = services.save_work_location(actor, data, location_id=loc_id)
        return {"location_id": loc_id}, out
    if command_id == "org.calendar.batch-save":
        out = services.save_calendar_days_batch(actor, **data)
        return {
            "company_id": data["company_id"],
            "days": [str(item["day"]) for item in data["items"]],
        }, out
    if command_id == "org.structure.department.delete":
        obj_id = data.pop("object_id")
        out = services.delete_structure_resource(actor, data, kind="department", object_id=obj_id)
        return {"department_id": obj_id}, out
    if command_id == "org.structure.position.delete":
        obj_id = data.pop("object_id")
        out = services.delete_structure_resource(actor, data, kind="position", object_id=obj_id)
        return {"position_id": obj_id}, out
    if command_id == "org.structure.department-initialization":
        out = services.initialize_department_structure(actor, **data)
        return {"company_id": data["company_id"], "snapshot": out}, out
    if command_id == "org.work-location.delete":
        loc_id = data.pop("location_id")
        out = services.delete_work_location(actor, data, location_id=loc_id)
        return {"location_id": loc_id}, out
    if command_id == "org.calendar.annual.apply":
        out = services.apply_holiday_calendar(actor, **data)
        return {"company_id": data["company_id"], "snapshot": out}, out
    if command_id == "org.calendar.sync-policy.save":
        out = services.save_calendar_sync_policy(actor, **data)
        return {"company_id": data["company_id"]}, out
    raise ValueError(f"Unknown organization sensitive execute: {command_id}")


def cli_sensitive_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import CompanyCalendarDay
    from .use_cases.calendar import require_calendar_company
    from .use_cases.foundation import operation_guard
    from .use_cases.holiday_calendar import _require_manager

    if command_id == "org.company.update":
        for row in services.list_companies(actor):
            if row.pk == reference["company_id"]:
                return row
        raise HttpError(404, "未找到公司记录")
    if command_id in {"org.department.update", "org.structure.department.update"}:
        for row in services.list_organizations(actor):
            if row.pk == reference["organization_id"]:
                return row
        raise HttpError(404, "未找到部门记录")
    if command_id in {"org.position.update", "org.structure.position.update"}:
        for row in services.list_positions(actor):
            if row.pk == reference["position_id"]:
                return row
        raise HttpError(404, "未找到岗位记录")
    if command_id == "org.work-location.update":
        payload = services.list_work_locations(actor)
        items = payload["items"] if isinstance(payload, dict) else payload.items
        for item in items:
            item_id = item["id"] if isinstance(item, dict) else item.id
            if item_id == reference["location_id"]:
                return item
        raise HttpError(404, "未找到工作地点记录")
    if command_id == "org.calendar.batch-save":
        days = sorted(date.fromisoformat(d) for d in reference["days"])
        services.list_calendar_days(
            actor, company_id=reference["company_id"], date_from=days[0], date_to=days[0]
        )
        rows = list(
            CompanyCalendarDay.objects.select_related("dataset")
            .filter(company_id=reference["company_id"], day__in=days)
            .order_by("day")
        )
        return {"saved": len(rows), "items": rows}
    if command_id == "org.structure.department.delete":
        services.department_deletion_target(actor, reference["department_id"], include_deleted=True)
        return {"deleted": True}
    if command_id == "org.structure.position.delete":
        require = operation_guard(actor)
        require("view_positions")
        require("delete_position")
        return {"deleted": True}
    if command_id == "org.structure.department-initialization":
        services.initialize_department_structure(
            actor, company_id=reference["company_id"], apply=False, fingerprint=None
        )
        return reference["snapshot"]
    if command_id == "org.work-location.delete":
        require = operation_guard(actor)
        require("view_work_locations")
        require("delete_work_location")
        return {"deleted": True}
    if command_id == "org.calendar.annual.apply":
        _require_manager(actor)
        require_calendar_company(reference["company_id"])
        return reference["snapshot"]
    if command_id == "org.calendar.sync-policy.save":
        return services.calendar_sync_policy(actor, company_id=reference["company_id"])
    raise ValueError(f"Unknown organization sensitive result: {command_id}")
