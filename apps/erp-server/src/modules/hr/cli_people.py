"""Phase 4 CLI adapter: HR people, assignments, attendance, Feishu sync & personnel changes."""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from typing import Literal

from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    build_sensitive_preview,
    list_output,
    paged_output,
    read_spec,
    rehydrate_params,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec
from modules.integration.types import ApprovalDisplayPage

from .attendance_records_api import PersonDailyRecords
from .historical_assignment_schemas import (
    HistoricalAssignmentInput,
    HistoricalAssignmentOption,
    HistoricalAssignmentOptionQuery,
    HistoricalAssignmentPage,
    HistoricalAssignmentReceipt,
)
from .schemas import (
    AssignmentSubmissionOut,
    CompanyAssignmentHistoryPage,
    CompanyAssignmentInput,
    CompanyAssignmentOptions,
    CompanyAssignmentPreview,
    CompanyAssignmentSubmitInput,
    FeishuEmploymentSyncIn,
    FeishuEmploymentSyncOut,
    HistoricalPersonCheck,
    HistoricalPersonInput,
    HistoricalPersonOptions,
    HistoricalPersonPreview,
    HistoricalPersonResult,
    HistoricalPersonSubmit,
    MonthlyCostLabel,
    MonthlyCostLabelInput,
    PeopleDashboardDetailsPage,
    PeopleDashboardDetailsQuery,
    PeopleDashboardOut,
    PeopleDashboardQuery,
    PeoplePage,
    PersonAttendance,
    PersonBankAccountRevealOut,
    PersonBankAccountView,
    PersonDetail,
    PersonFeishuSource,
    PersonInput,
    PersonnelAttachmentBackfillIn,
    PersonnelAttachmentBackfillOut,
    PersonnelChangeDetail,
    PersonnelChangeQuery,
    PersonnelChangeReleaseInput,
    PersonnelChangesPage,
    PersonnelSourceBatchSyncOut,
    PersonOut,
    PersonSensitiveDossierRevealOut,
    PersonUpdateInput,
    WorkExperienceBackfillIn,
    WorkExperienceBackfillOut,
)
from .types import AssignmentCommand
from .work_location_schemas import OnboardingWorkLocationOut

_PREFIX = "/api/v1/hr/"


# ---------------------------------------------------------------------------
# Strict Input & Output Schemas
# ---------------------------------------------------------------------------


class BinaryDownloadOut(Schema):
    downloaded: bool = True


class PeopleListInput(StrictSchema):
    search: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    employment_status: Literal["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"] | None = None
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None = None
    personnel_stage: (
        Literal["UNKNOWN", "INTERNSHIP", "PROBATION", "REGULAR", "REEMPLOYED"] | None
    ) = None
    onboarding_contract_status: Literal["UNSIGNED"] | None = None
    department_id: PositiveId | None = None
    position_id: PositiveId | None = None
    work_location_id: PositiveId | None = None
    manager_id: PositiveId | None = None
    employment_type: str | None = Field(default=None, min_length=1, max_length=32)
    include_filter_options: bool = False
    cost_label_pending: bool = False
    hire_from: date | None = None
    hire_to: date | None = None


class PersonIdInput(StrictSchema):
    person_id: PositiveId


class PersonBankAccountRevealInput(StrictSchema):
    person_id: PositiveId
    account_id: PositiveId


class SyncJobIdInput(StrictSchema):
    job_id: PositiveId


class HistoricalPersonCheckInput(StrictSchema):
    employee_no: str = Field(pattern=r"^MCE[0-9]+$", max_length=64)


class AssignmentOptionsInput(StrictSchema):
    person_id: PositiveId
    search: str = Field(default="", max_length=128)
    limit: int = Field(default=50, ge=1, le=100)


class PersonMonthlyCostLabelGetInput(StrictSchema):
    person_id: PositiveId
    month: date


class PersonAttendanceInput(StrictSchema):
    person_id: PositiveId
    month: str = Field(default="", max_length=16)


class PersonAttendanceDaysInput(StrictSchema):
    person_id: PositiveId
    date_from: date
    date_to: date


class PersonAttendanceApprovalsInput(StrictSchema):
    person_id: PositiveId
    kind: Literal["LEAVE", "OVERTIME"]
    date_from: date
    date_to: date
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class PersonFeishuAttachmentDownloadInput(StrictSchema):
    person_id: PositiveId
    field_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    key: str = Field(pattern=r"^[0-9a-f]{64}$")


class PersonnelChangeIdInput(StrictSchema):
    change_id: PositiveId


PeopleDashboardCliInput = strict_input_from("CliPeopleDashboardQuery", PeopleDashboardQuery)
PeopleDashboardDetailsCliInput = strict_input_from(
    "CliPeopleDashboardDetailsQuery", PeopleDashboardDetailsQuery
)
HistoricalPersonPreviewCliInput = strict_input_from(
    "CliHistoricalPersonPreviewInput", HistoricalPersonInput
)
HistoricalPersonApplyCliInput = strict_input_from(
    "CliHistoricalPersonSubmitInput", HistoricalPersonSubmit
)
PersonCreateCliInput = strict_input_from("CliPersonCreateInput", PersonInput)
PersonUpdateCliInput = strict_input_from(
    "CliPersonUpdateInput",
    PersonUpdateInput,
    extra_fields={"person_id": (PositiveId, ...)},
)
AssignmentPreviewCliInput = strict_input_from(
    "CliAssignmentPreviewInput",
    CompanyAssignmentInput,
    extra_fields={"person_id": (PositiveId, ...)},
)
AssignmentSubmitCliInput = strict_input_from(
    "CliAssignmentSubmitInput",
    CompanyAssignmentSubmitInput,
    extra_fields={"person_id": (PositiveId, ...)},
)
HistoricalAssignmentOptionsCliInput = strict_input_from(
    "CliHistoricalAssignmentOptionsInput",
    HistoricalAssignmentOptionQuery,
    extra_fields={"person_id": (PositiveId, ...)},
)
HistoricalAssignmentSaveCliInput = strict_input_from(
    "CliHistoricalAssignmentSaveInput",
    HistoricalAssignmentInput,
    extra_fields={"person_id": (PositiveId, ...)},
)
MonthlyCostLabelSaveCliInput = strict_input_from(
    "CliMonthlyCostLabelSaveInput",
    MonthlyCostLabelInput,
    extra_fields={"person_id": (PositiveId, ...)},
)
FeishuEmploymentSyncCliInput = strict_input_from(
    "CliFeishuEmploymentSyncInput", FeishuEmploymentSyncIn
)
WorkExperienceBackfillCliInput = strict_input_from(
    "CliWorkExperienceBackfillInput", WorkExperienceBackfillIn
)
PersonnelAttachmentBackfillCliInput = strict_input_from(
    "CliPersonnelAttachmentBackfillInput", PersonnelAttachmentBackfillIn
)
PersonnelChangeListCliInput = strict_input_from("CliPersonnelChangeQuery", PersonnelChangeQuery)
PersonnelChangeReleaseCliInput = strict_input_from(
    "CliPersonnelChangeReleaseInput",
    PersonnelChangeReleaseInput,
    extra_fields={"change_id": (PositiveId, ...)},
)

HistoricalAssignmentOptionsOut = list_output(
    HistoricalAssignmentOption, name="CliHistoricalAssignmentOptionsOut"
)
PersonWorkLocationsOut = list_output(OnboardingWorkLocationOut, name="CliPersonWorkLocationsOut")
PersonBankAccountsOut = list_output(PersonBankAccountView, name="CliPersonBankAccountsOut")


# ---------------------------------------------------------------------------
# Operation Specifications (34 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "hr.person.list",
        "hr:person:read",
        PeopleListInput,
        paged_output(PeoplePage),
        f"GET {_PREFIX}people",
        domain="hr",
        group="hr",
        title_zh="查询人员花名册列表",
        pagination_mode="offset",
    ),
    read_spec(
        "hr.person.get",
        "hr:person:read",
        PersonIdInput,
        PersonDetail,
        f"GET {_PREFIX}people/{{person_id}}",
        domain="hr",
        group="hr",
        title_zh="查看人员详情档案",
    ),
    read_spec(
        "hr.people-dashboard.get",
        "hr:person:read",
        PeopleDashboardCliInput,
        PeopleDashboardOut,
        f"GET {_PREFIX}people-dashboard",
        domain="hr",
        group="hr",
        title_zh="查看人事数据看板",
    ),
    read_spec(
        "hr.people-dashboard.details",
        "hr:person:read",
        PeopleDashboardDetailsCliInput,
        PeopleDashboardDetailsPage,
        f"GET {_PREFIX}people-dashboard/details",
        domain="hr",
        group="hr",
        title_zh="查询人事数据看板明细",
        pagination_mode="none",
    ),
    read_spec(
        "hr.historical-person.check",
        "hr:person:read",
        HistoricalPersonCheckInput,
        HistoricalPersonCheck,
        f"GET {_PREFIX}historical-person-check",
        domain="hr",
        group="hr",
        title_zh="核验历史补录人员工号",
    ),
    read_spec(
        "hr.historical-person.options",
        "hr:person:read",
        EmptyInput,
        HistoricalPersonOptions,
        f"GET {_PREFIX}historical-people/options",
        domain="hr",
        group="hr",
        title_zh="读取历史人员补录表单选项",
    ),
    read_spec(
        "hr.historical-person.preview",
        "hr:person:read",
        HistoricalPersonPreviewCliInput,
        HistoricalPersonPreview,
        f"POST {_PREFIX}historical-people/preview",
        domain="hr",
        group="hr",
        title_zh="预览历史人员补录校验结果",
    ),
    read_spec(
        "hr.assignment.options",
        "hr:person:read",
        AssignmentOptionsInput,
        CompanyAssignmentOptions,
        f"GET {_PREFIX}assignment-options",
        domain="hr",
        group="hr",
        title_zh="查询人员调岗任职选项",
    ),
    read_spec(
        "hr.person.assignments.list",
        "hr:person:read",
        PersonIdInput,
        CompanyAssignmentHistoryPage,
        f"GET {_PREFIX}people/{{person_id}}/assignments",
        domain="hr",
        group="hr",
        title_zh="查看人员任职变更历史",
    ),
    read_spec(
        "hr.person.assignments.preview",
        "hr:person:read",
        AssignmentPreviewCliInput,
        CompanyAssignmentPreview,
        f"POST {_PREFIX}people/{{person_id}}/assignments/preview",
        domain="hr",
        group="hr",
        title_zh="预览人员主任职调动",
    ),
    read_spec(
        "hr.person.historical-assignments.list",
        "hr:person:read",
        PersonIdInput,
        HistoricalAssignmentPage,
        f"GET {_PREFIX}people/{{person_id}}/historical-assignments",
        domain="hr",
        group="hr",
        title_zh="查询人员历史任职补录列表",
    ),
    read_spec(
        "hr.person.historical-assignments.options",
        "hr:person:read",
        HistoricalAssignmentOptionsCliInput,
        HistoricalAssignmentOptionsOut,
        f"GET {_PREFIX}people/{{person_id}}/historical-assignment-options",
        domain="hr",
        group="hr",
        title_zh="查询人员历史任职可选组织岗位",
        pagination_mode="none",
    ),
    read_spec(
        "hr.person.monthly-cost-label.get",
        "hr:person:read",
        PersonMonthlyCostLabelGetInput,
        MonthlyCostLabel,
        f"GET {_PREFIX}people/{{person_id}}/monthly-cost-label",
        domain="hr",
        group="hr",
        title_zh="查询人员月度成本标签",
    ),
    read_spec(
        "hr.person.onboarding-work-locations",
        "hr:person:read",
        PersonIdInput,
        PersonWorkLocationsOut,
        f"GET {_PREFIX}people/{{person_id}}/onboarding-work-locations",
        domain="hr",
        group="hr",
        title_zh="查询人员入职工作地点记录",
    ),
    read_spec(
        "hr.person.bank-accounts",
        "hr:bank-account:read",
        PersonIdInput,
        PersonBankAccountsOut,
        f"GET {_PREFIX}people/{{person_id}}/bank-accounts",
        domain="hr",
        group="hr",
        title_zh="读取人员银行卡账户信息（敏感）",
    ),
    read_spec(
        "hr.person.attendance.get",
        "hr:person:read",
        PersonAttendanceInput,
        PersonAttendance,
        f"GET {_PREFIX}people/{{person_id}}/attendance",
        domain="hr",
        group="hr",
        title_zh="查询人员月度出勤汇总",
    ),
    read_spec(
        "hr.person.attendance.days",
        "hr:person:read",
        PersonAttendanceDaysInput,
        PersonDailyRecords,
        f"GET {_PREFIX}people/{{person_id}}/attendance-days",
        domain="hr",
        group="hr",
        title_zh="查询人员日度飞书出勤明细",
    ),
    read_spec(
        "hr.person.attendance.approvals",
        "hr:person:read",
        PersonAttendanceApprovalsInput,
        paged_output(ApprovalDisplayPage),
        f"GET {_PREFIX}people/{{person_id}}/attendance-approvals",
        domain="hr",
        group="hr",
        title_zh="查询人员飞书请假与加班审批记录",
    ),
    read_spec(
        "hr.personnel-change.list",
        "hr:person:read",
        PersonnelChangeListCliInput,
        paged_output(PersonnelChangesPage),
        f"GET {_PREFIX}personnel-changes",
        domain="hr",
        group="hr",
        title_zh="查询人事异动列表",
        pagination_mode="offset",
    ),
    read_spec(
        "hr.personnel-change.get",
        "hr:person:read",
        PersonnelChangeIdInput,
        PersonnelChangeDetail,
        f"GET {_PREFIX}personnel-changes/{{change_id}}",
        domain="hr",
        group="hr",
        title_zh="查看人事异动详情",
    ),
    read_spec(
        "hr.person.feishu-source.sync.status",
        "hr:person:read",
        SyncJobIdInput,
        PersonnelSourceBatchSyncOut,
        f"GET {_PREFIX}people/feishu-source/sync/{{job_id}}",
        domain="hr",
        group="hr",
        title_zh="查询人员飞书花名册源表同步任务状态",
    ),
    read_spec(
        "hr.person.dossier.sensitive.reveal",
        "hr:onboarding-material:sensitive:read",
        PersonIdInput,
        PersonSensitiveDossierRevealOut,
        f"POST {_PREFIX}people/{{person_id}}/dossier/sensitive/reveal",
        domain="hr",
        group="hr",
        title_zh="受控查看员工人员档案敏感证件明文",
    ),
    read_spec(
        "hr.person.bank-account.reveal",
        "hr:bank-account:read",
        PersonBankAccountRevealInput,
        PersonBankAccountRevealOut,
        f"POST {_PREFIX}people/{{person_id}}/bank-accounts/{{account_id}}/reveal",
        domain="hr",
        group="hr",
        title_zh="受控查看员工指定银行卡完整卡号",
    ),
)

_DOWNLOAD_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.person.feishu-source.attachment.download",
        ("hr", "person", "feishu-source", "attachment", "download"),
        "hr:person:attachment:read",
        PersonFeishuAttachmentDownloadInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}people/{{person_id}}/feishu-source/attachments/{{field_id}}/{{key}}",
        domain="hr",
        group="hr",
        title_zh="下载人员飞书源附件（敏感）",
        transport="download",
        binary_spec={"max_bytes": 50_000_000},
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.person.attendance.sync",
        "hr:person:write",
        PersonAttendanceInput,
        PersonAttendance,
        f"POST {_PREFIX}people/{{person_id}}/attendance/sync",
        domain="hr",
        group="hr",
        title_zh="刷新单人月度飞书考勤",
    ),
    write_spec(
        "hr.person.feishu-source.refresh",
        "hr:person:write",
        PersonIdInput,
        PersonFeishuSource,
        f"POST {_PREFIX}people/{{person_id}}/feishu-source/refresh",
        domain="hr",
        group="hr",
        title_zh="刷新单人飞书花名册源资料",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.person.create",
        "hr:person:manage",
        PersonCreateCliInput,
        PersonOut,
        f"POST {_PREFIX}people",
        domain="hr",
        group="hr",
        title_zh="直接创建人员记录（仅旧权限模式可用）",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.update",
        "hr:person:manage",
        PersonUpdateCliInput,
        PersonOut,
        f"PATCH {_PREFIX}people/{{person_id}}",
        domain="hr",
        group="hr",
        title_zh="直接修改人员记录（仅旧权限模式可用）",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.historical-person.apply",
        "hr:person:manage",
        HistoricalPersonApplyCliInput,
        HistoricalPersonResult,
        f"POST {_PREFIX}historical-people",
        domain="hr",
        group="hr",
        title_zh="确认补录历史人员主档",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.assignments.submit",
        "hr:person:manage",
        AssignmentSubmitCliInput,
        AssignmentSubmissionOut,
        f"POST {_PREFIX}people/{{person_id}}/assignments",
        domain="hr",
        group="hr",
        title_zh="提交人员主任职调动变更",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.historical-assignments.save",
        "hr:person:manage",
        HistoricalAssignmentSaveCliInput,
        HistoricalAssignmentReceipt,
        f"POST {_PREFIX}people/{{person_id}}/historical-assignments",
        domain="hr",
        group="hr",
        title_zh="保存人员历史任职补录记录",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.monthly-cost-label.save",
        "hr:person:manage",
        MonthlyCostLabelSaveCliInput,
        MonthlyCostLabel,
        f"PUT {_PREFIX}people/{{person_id}}/monthly-cost-label",
        domain="hr",
        group="hr",
        title_zh="维护人员月度成本标签",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.feishu-source.sync",
        "hr:person:sync",
        EmptyInput,
        PersonnelSourceBatchSyncOut,
        f"POST {_PREFIX}people/feishu-source/sync",
        domain="hr",
        group="hr",
        title_zh="全量同步人员飞书花名册源表",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.person.feishu-source.attachments.backfill",
        "hr:person:sync",
        PersonnelAttachmentBackfillCliInput,
        PersonnelAttachmentBackfillOut,
        f"POST {_PREFIX}people/feishu-source/attachments/backfill",
        domain="hr",
        group="hr",
        title_zh="批量回填人员飞书源附件归档",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "hr.person.feishu-employment.sync",
        "hr:person:sync",
        FeishuEmploymentSyncCliInput,
        FeishuEmploymentSyncOut,
        f"POST {_PREFIX}people/feishu-employment/sync",
        domain="hr",
        group="hr",
        title_zh="全量同步飞书通讯录在职状态",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.work-experience.backfill",
        "hr:person:sync",
        WorkExperienceBackfillCliInput,
        WorkExperienceBackfillOut,
        f"POST {_PREFIX}work-experience/backfill",
        domain="hr",
        group="hr",
        title_zh="批量回填工作经历摘要",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "hr.personnel-change.release",
        "hr:person:manage",
        PersonnelChangeReleaseCliInput,
        PersonnelChangeDetail,
        f"POST {_PREFIX}personnel-changes/{{change_id}}/release",
        domain="hr",
        group="hr",
        title_zh="确认放行历史日期人事异动",
        confirmation_mode="session",
    ),
)

SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _DOWNLOAD_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in SPECS}
COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)

_REDACTED_DOSSIER_FIELDS = (
    "phone",
    "address",
    "emergency_name",
    "emergency_relationship",
    "emergency_phone",
    "birthday",
    "resume_supplement",
    "identity_type",
    "identity_number",
)

_SENSITIVE_FEISHU_SOURCE_TOKENS = (
    "薪",
    "工资",
    "salary",
    "银行",
    "卡号",
    "bank",
    "账户",
    "身份证",
    "证件",
    "identity",
    "id_card",
    "手机",
    "电话",
    "phone",
    "地址",
    "住址",
    "address",
    "紧急",
    "emergency",
    "简历",
    "resume",
)


def _sanitize_feishu_source(source):
    if source is None:
        return None
    data = source.model_dump(mode="python") if hasattr(source, "model_dump") else dict(source)
    fields = data.get("fields")
    if isinstance(fields, list):
        sanitized = []
        for field in fields:
            f = field.model_dump(mode="python") if hasattr(field, "model_dump") else dict(field)
            haystack = f"{f.get('name', '')} {f.get('field_id', '')}".lower()
            if any(tok in haystack for tok in _SENSITIVE_FEISHU_SOURCE_TOKENS):
                f["value"] = None
                f["redacted"] = True
            sanitized.append(f)
        data["fields"] = sanitized
    return data


def _sanitize_person_detail(detail):
    """Strip bank accounts, plaintext IDs, contacts, resume & salary from hr:person:read."""
    data = detail.model_dump(mode="python") if hasattr(detail, "model_dump") else dict(detail)
    benefits = data.get("benefits")
    if benefits is not None:
        b = (
            benefits.model_dump(mode="python")
            if hasattr(benefits, "model_dump")
            else dict(benefits)
        )
        b["bank"] = None
        b["bank_accounts"] = None
        data["benefits"] = b
    dossier = data.get("dossier")
    if dossier is not None:
        d = dossier.model_dump(mode="python") if hasattr(dossier, "model_dump") else dict(dossier)
        values = d.get("values")
        if values is not None:
            v = values.model_dump(mode="python") if hasattr(values, "model_dump") else dict(values)
            for key in _REDACTED_DOSSIER_FIELDS:
                if key in v:
                    v[key] = None
            d["values"] = v
        data["dossier"] = d
    if data.get("feishu_source") is not None:
        data["feishu_source"] = _sanitize_feishu_source(data["feishu_source"])
    return data


def _authorize_bulk_sync(actor, command_id: str, params: dict | None = None):
    from . import services

    if command_id == "hr.person.feishu-employment.sync":
        services.require_employment_sync_admin(actor)
        return
    if command_id == "hr.work-experience.backfill":
        kind = (params or {}).get("kind", "person")
        services._require_global_hr_backfill(actor, kind=kind)
        return
    services._require_global_hr_backfill(actor, kind="person")


def _parse_month(month: str) -> date:
    if not month:
        return date.today().replace(day=1)
    try:
        return datetime.strptime(month, "%Y-%m").date()
    except ValueError as exc:
        raise HttpError(422, "月份格式应为 YYYY-MM") from exc


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.person.list":
        return with_pagination(services.people_page(actor, **params), params)
    if command_id == "hr.person.get":
        return _sanitize_person_detail(services.person_detail(actor, params["person_id"]))
    if command_id == "hr.people-dashboard.get":
        return services.people_dashboard(actor, PeopleDashboardQuery.model_validate(params))
    if command_id == "hr.people-dashboard.details":
        return services.people_dashboard_details(
            actor, PeopleDashboardDetailsQuery.model_validate(params)
        )
    if command_id == "hr.historical-person.check":
        return services.historical_person_check(actor, params["employee_no"])
    if command_id == "hr.historical-person.options":
        return services.historical_person_options(actor)
    if command_id == "hr.historical-person.preview":
        return services.preview_historical_person(
            actor, HistoricalPersonInput.model_validate(params)
        )
    if command_id == "hr.assignment.options":
        return services.assignment_options(
            actor,
            params["person_id"],
            search=params.get("search", ""),
            limit=params.get("limit", 50),
        )
    if command_id == "hr.person.assignments.list":
        return services.assignment_history(actor, params["person_id"])
    if command_id == "hr.person.assignments.preview":
        body = {k: v for k, v in params.items() if k != "person_id"}
        return services.preview_assignment(
            actor,
            params["person_id"],
            AssignmentCommand(**CompanyAssignmentInput(**body).model_dump()),
        )
    if command_id == "hr.person.historical-assignments.list":
        return services.historical_assignments(actor, params["person_id"])
    if command_id == "hr.person.historical-assignments.options":
        body = {k: v for k, v in params.items() if k != "person_id"}
        items = services.historical_assignment_options(actor, params["person_id"], **body)
        return {"items": items, "count": len(items)}
    if command_id == "hr.person.monthly-cost-label.get":
        return services.person_monthly_cost_label(actor, params["person_id"], month=params["month"])
    if command_id == "hr.person.onboarding-work-locations":
        items = services.person_onboarding_work_locations(actor, params["person_id"])
        return {"items": items, "count": len(items)}
    if command_id == "hr.person.bank-accounts":
        items = services.person_bank_accounts(actor, params["person_id"])
        if items is None:
            raise PermissionDenied
        return {"items": items, "count": len(items)}
    if command_id == "hr.person.dossier.sensitive.reveal":
        return services.reveal_person_sensitive_dossier(actor, params["person_id"])
    if command_id == "hr.person.bank-account.reveal":
        return services.reveal_person_bank_account(actor, params["person_id"], params["account_id"])
    if command_id == "hr.person.attendance.get":
        selected = _parse_month(params.get("month", ""))
        return services.person_attendance(actor, params["person_id"], selected)
    if command_id == "hr.person.attendance.days":
        return services.attendance_daily_records(
            actor, params["person_id"], date_from=params["date_from"], date_to=params["date_to"]
        )
    if command_id == "hr.person.attendance.approvals":
        return with_pagination(
            services.attendance_approval_records(
                actor,
                params["person_id"],
                kind=params["kind"],
                date_from=params["date_from"],
                date_to=params["date_to"],
                offset=params.get("offset", 0),
                limit=params.get("limit", 20),
            ),
            params,
        )
    if command_id == "hr.personnel-change.list":
        return with_pagination(services.personnel_changes_page(actor, **params), params)
    if command_id == "hr.personnel-change.get":
        return services.personnel_change_detail(actor, params["change_id"])
    if command_id == "hr.person.feishu-source.sync.status":
        return services.personnel_source_sync_status(actor, params["job_id"])
    raise ValueError(f"Unknown hr people read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.person.feishu-source.attachment.download":
        file_obj = services.personnel_source_attachment(
            actor, params["person_id"], params["field_id"], params["key"]
        )
        response = FileResponse(
            BytesIO(file_obj["content"]),
            as_attachment=True,
            filename=file_obj["name"],
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    raise ValueError(f"Unknown hr people download: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.person.attendance.sync":
        selected = _parse_month(params.get("month", ""))
        out = services.refresh_personal_attendance(actor, params["person_id"], selected)
        return {"person_id": params["person_id"], "month": selected.strftime("%Y-%m")}, out
    if command_id == "hr.person.feishu-source.refresh":
        out = _sanitize_feishu_source(services.refresh_personnel_source(actor, params["person_id"]))
        # Never persist Feishu source PII fields inside CommandExecution.result_reference
        return {"person_id": params["person_id"]}, out
    raise ValueError(f"Unknown hr people write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.person.attendance.sync":
        return services.person_attendance(
            actor, reference["person_id"], _parse_month(reference["month"])
        )
    if command_id == "hr.person.feishu-source.refresh":
        detail = services.person_detail(actor, reference["person_id"])
        source = (
            detail.get("feishu_source")
            if isinstance(detail, dict)
            else getattr(detail, "feishu_source", None)
        )
        if source is not None:
            return _sanitize_feishu_source(source)
        raise HttpError(404, "飞书源资料快照暂不可用")
    raise ValueError(f"Unknown hr people write result: {command_id}")


def handle_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id in {"hr.person.create", "hr.person.update"}:
        if services.business_permissions_enabled():
            raise PermissionDenied
        if command_id == "hr.person.update":
            detail = services.person_detail(actor, params["person_id"])
            target_id = str(params["person_id"])
            summary = f"直接修改人员 #{params['person_id']}（仅旧权限模式）"
            updated_at = (
                detail.get("updated_at")
                if isinstance(detail, dict)
                else getattr(detail, "updated_at", None)
            )
            bindings = {"person_id": params["person_id"], "updated_at": to_json_safe(updated_at)}
        else:
            services.require_people_admin(actor, "edit_person")
            target_id = "new"
            summary = "直接新建人员主档（仅旧权限模式）"
            bindings = {"person_id": None}
        impact = {
            "command_id": command_id,
            "person_id": params.get("person_id"),
            "employee_no": params.get("employee_no"),
        }
        return build_sensitive_preview(
            params,
            summary=summary,
            impact=impact,
            target_type="person",
            target_id=target_id,
            bindings=bindings,
        )
    if command_id == "hr.historical-person.apply":
        services.historical_person_options(actor)
        impact = {
            "command_id": command_id,
            "employee_no": params.get("employee_no"),
            "department_id": params.get("department_id"),
            "position_id": params.get("position_id"),
        }
        return build_sensitive_preview(
            params,
            summary=f"确认补录历史人员 {params.get('employee_no', '')}",
            impact=impact,
            target_type="historical_person",
            target_id=str(params.get("employee_no", "")),
            bindings={"employee_no": params.get("employee_no")},
        )
    if command_id == "hr.person.assignments.submit":
        pid = params["person_id"]
        services.assignment_history(actor, pid)
        detail = services.person_detail(actor, pid)
        assignment_version = (
            detail.get("assignment_version")
            if isinstance(detail, dict)
            else getattr(detail, "assignment_version", None)
        )
        impact = {
            "command_id": command_id,
            "person_id": pid,
            "company_id": params.get("company_id"),
            "department_id": params.get("department_id"),
            "position_id": params.get("position_id"),
            "manager_id": params.get("manager_id"),
            "expected_version": params.get("expected_version"),
        }
        return build_sensitive_preview(
            params,
            summary=f"提交人员 #{pid} 主任职调动变更",
            impact=impact,
            target_type="person_assignment",
            target_id=str(pid),
            bindings={"person_id": pid, "assignment_version": assignment_version},
        )
    if command_id == "hr.person.historical-assignments.save":
        pid = params["person_id"]
        services.historical_assignments(actor, pid)
        impact = {
            "command_id": command_id,
            "person_id": pid,
            "effective_from": str(params.get("effective_from", "")),
            "effective_to": str(params.get("effective_to", "")),
        }
        return build_sensitive_preview(
            params,
            summary=f"保存人员 #{pid} 历史任职补录",
            impact=impact,
            target_type="historical_assignment",
            target_id=str(pid),
            bindings={"person_id": pid},
        )
    if command_id == "hr.person.monthly-cost-label.save":
        pid = params["person_id"]
        current = services.person_monthly_cost_label(actor, pid, month=params["month"])
        current_version = (
            current.get("version")
            if isinstance(current, dict)
            else getattr(current, "version", None)
        )
        impact = {
            "command_id": command_id,
            "person_id": pid,
            "month": str(params["month"]),
            "label": params.get("label"),
        }
        return build_sensitive_preview(
            params,
            summary=f"更新人员 #{pid} {params['month']} 月度成本标签",
            impact=impact,
            target_type="monthly_cost_label",
            target_id=f"{pid}:{params['month']}",
            bindings={
                "person_id": pid,
                "month": str(params["month"]),
                "version": current_version,
            },
        )
    if command_id in {
        "hr.person.feishu-source.sync",
        "hr.person.feishu-source.attachments.backfill",
        "hr.person.feishu-employment.sync",
        "hr.work-experience.backfill",
    }:
        _authorize_bulk_sync(actor, command_id, params)
        impact = {
            "command_id": command_id,
            "kind": params.get("kind"),
            "apply": params.get("apply"),
            "app_profile": params.get("app_profile"),
            "batch_key": params.get("batch_key"),
        }
        labels = {
            "hr.person.feishu-source.sync": "全量同步人员飞书花名册源表",
            "hr.person.feishu-source.attachments.backfill": "批量回填人员飞书源附件归档",
            "hr.person.feishu-employment.sync": "全量同步飞书通讯录在职状态",
            "hr.work-experience.backfill": "批量回填工作经历摘要",
        }
        return build_sensitive_preview(
            params,
            summary=labels[command_id],
            impact=impact,
            target_type="hr_bulk_sync",
            target_id=command_id,
            bindings={"command_id": command_id, "kind": params.get("kind")},
        )
    if command_id == "hr.personnel-change.release":
        cid = params["change_id"]
        detail = services.personnel_change_detail(actor, cid)
        status = (
            detail.get("status") if isinstance(detail, dict) else getattr(detail, "status", None)
        )
        impact = {
            "command_id": command_id,
            "change_id": cid,
            "current_status": status,
        }
        return build_sensitive_preview(
            params,
            summary=f"确认放行历史日期人事异动 #{cid}",
            impact=impact,
            target_type="personnel_change",
            target_id=str(cid),
            bindings={"change_id": cid, "status": status},
        )
    raise ValueError(f"Unknown hr people sensitive preview: {command_id}")


def handle_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    return handle_sensitive_preview(actor, command_id, params, lock=False)


def handle_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "hr.person.create":
        if services.business_permissions_enabled():
            raise PermissionDenied
        out = services.save_person(actor, params)
        pid = out["person_id"] if isinstance(out, dict) else out.person_id
        return {
            "person_id": pid,
            "snapshot": PersonOut.model_validate(out).model_dump(mode="json"),
        }, out
    if command_id == "hr.person.update":
        if services.business_permissions_enabled():
            raise PermissionDenied
        body = {k: v for k, v in params.items() if k != "person_id"}
        out = services.save_person(actor, body, person_id=params["person_id"])
        return {
            "person_id": params["person_id"],
            "snapshot": PersonOut.model_validate(out).model_dump(mode="json"),
        }, out
    if command_id == "hr.historical-person.apply":
        out = services.apply_historical_person(actor, HistoricalPersonSubmit.model_validate(params))
        return {"snapshot": HistoricalPersonResult.model_validate(out).model_dump(mode="json")}, out
    if command_id == "hr.person.assignments.submit":
        pid = params["person_id"]
        body = {k: v for k, v in params.items() if k != "person_id"}
        payload = CompanyAssignmentSubmitInput.model_validate(body)
        out = services.submit_assignment(
            actor,
            pid,
            AssignmentCommand(**payload.model_dump(exclude={"preview_token"})),
            preview_token=payload.preview_token,
        )
        return {
            "person_id": pid,
            "snapshot": AssignmentSubmissionOut.model_validate(out).model_dump(mode="json"),
        }, out
    if command_id == "hr.person.historical-assignments.save":
        pid = params["person_id"]
        body = {k: v for k, v in params.items() if k != "person_id"}
        out = services.save_historical_assignment(actor, pid, body)
        return {
            "person_id": pid,
            "snapshot": HistoricalAssignmentReceipt.model_validate(out).model_dump(mode="json"),
        }, out
    if command_id == "hr.person.monthly-cost-label.save":
        pid = params["person_id"]
        body = {k: v for k, v in params.items() if k != "person_id"}
        out = services.save_person_monthly_cost_label(actor, pid, **body)
        return {"person_id": pid, "month": str(params["month"])}, out
    if command_id == "hr.person.feishu-source.sync":
        out = services.sync_all_personnel_sources(actor)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.person.feishu-source.attachments.backfill":
        out = services.backfill_personnel_attachment_archives_action(
            actor,
            apply=bool(params.get("apply", False)),
            after_id=params.get("after_id", 0),
            limit=params.get("limit", 100),
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.person.feishu-employment.sync":
        out = services.sync_feishu_employment_action(
            actor,
            batch_key=params["batch_key"],
            app_profile=params.get("app_profile", "directory"),
            expected_digest=params.get("expected_digest"),
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.work-experience.backfill":
        out = services.backfill_work_experience_action(
            actor,
            kind=params["kind"],
            after_id=params.get("after_id", 0),
            page_size=params.get("page_size", 200),
            max_pages=params.get("max_pages", 5),
        )
        return {"kind": params["kind"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.personnel-change.release":
        body = {k: v for k, v in params.items() if k != "change_id"}
        change = services.release_past_change(actor, params["change_id"], **body)
        out = services.personnel_change_detail(actor, change.pk)
        return {"change_id": change.pk}, out
    raise ValueError(f"Unknown hr people sensitive execute: {command_id}")


def handle_sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {"hr.person.create", "hr.person.update"}:
        services.person_detail(actor, reference["person_id"])
        return reference["snapshot"]
    if command_id == "hr.historical-person.apply":
        services.historical_person_options(actor)
        return reference["snapshot"]
    if command_id in {
        "hr.person.assignments.submit",
        "hr.person.historical-assignments.save",
    }:
        services.person_detail(actor, reference["person_id"])
        return reference["snapshot"]
    if command_id == "hr.person.monthly-cost-label.save":
        return services.person_monthly_cost_label(
            actor, reference["person_id"], month=date.fromisoformat(reference["month"])
        )
    if command_id in {
        "hr.person.feishu-source.sync",
        "hr.person.feishu-source.attachments.backfill",
        "hr.person.feishu-employment.sync",
        "hr.work-experience.backfill",
    }:
        _authorize_bulk_sync(actor, command_id, reference)
        return reference["snapshot"]
    if command_id == "hr.personnel-change.release":
        return services.personnel_change_detail(actor, reference["change_id"])
    raise ValueError(f"Unknown hr people sensitive result: {command_id}")
