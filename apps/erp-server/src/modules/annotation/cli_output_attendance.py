"""Phase 1 CLI adapter for output collection, PM monthly attendance, and part-time settlements."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    OffsetPageInput,
    ProjectIdInput,
    SearchPageInput,
    download_spec,
    facts_digest,
    list_output,
    paged_output,
    read_spec,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.integration import services as integration
from modules.integration.types import FinanceApprovalSourceError
from modules.organization.services import lock_structure_mutation

from .attendance_month_api import AttendanceMonthChangePage
from .attendance_month_schemas import (
    AttendanceDuplicateInput,
    AttendanceDuplicateOut,
    AttendanceDuplicatePage,
    AttendanceMonthCapabilities,
    AttendanceMonthEffectivePage,
    AttendanceMonthOptionPage,
    AttendanceMonthOut,
    AttendanceMonthPage,
    AttendanceMonthRoster,
    AttendanceMonthSummaryPage,
    AttendanceMonthTargetPage,
    AttendanceScopeInput,
    AttendanceScopeOut,
    AttendanceScopePage,
)
from .attendance_month_write_schemas import (
    AttendanceMonthCancelOut,
    AttendanceMonthChangeOut,
    AttendanceMonthConfirmInput,
    AttendanceMonthCreateInput,
    AttendanceMonthEditInput,
    AttendanceMonthEnsureInput,
    AttendanceMonthFillInput,
    AttendanceMonthRetryInput,
    AttendanceMonthVersionInput,
)
from .attendance_schemas import AttendanceEffectivePage, ProjectMemberAttendancePage
from .metric_people import PersonScope
from .output_person_type_reclassification_schemas import (
    OutputPersonTypeApplyOut,
    OutputPersonTypeConfirmIn,
    OutputPersonTypePreviewIn,
    OutputPersonTypePreviewOut,
    OutputPersonTypeProjectListOut,
)
from .output_person_types_schemas import (
    OutputPersonTypeCreateIn,
    OutputPersonTypeListOut,
    OutputPersonTypeOut,
    OutputPersonTypeUpdateIn,
)
from .output_schemas import (
    MetricDataIssuePage,
    OutputConfigurationInput,
    OutputConfigurationOut,
    OutputFactPage,
    OutputFactProjectPage,
    OutputJobDetail,
    OutputJobOut,
    OutputJobPage,
    OutputMappingPreview,
    OutputMetricBasisInput,
    OutputNoticePage,
    OutputNoticeRead,
    OutputProjectDetail,
    OutputProjectOptions,
    OutputSourceOptions,
    OutputSourceOptionsInput,
    OutputSourcePage,
    OutputSummaryOut,
    OutputSyncInput,
    OutputWorkspacePage,
    ProjectMetricsOut,
    ProjectPersonTypeIssuePage,
)
from .part_time_settlement_schemas import (
    PartTimeSettlementDetailOut,
    PartTimeSettlementLinePage,
    PartTimeSettlementPage,
    SettlementCandidate,
    SettlementConfirmationOut,
    SettlementIdentityOut,
    SettlementLinkInput,
    SettlementLinkOut,
    SettlementRefreshInput,
    SettlementRefreshOut,
    SettlementRemarkOut,
    SettlementVersionInput,
    SettlementVersionOut,
)
from .personnel_schemas import ProjectPersonnelHistory

_PREFIX = "/api/v1/annotation-projects/"
_UUID_KEY_SCHEMA = {"type": "string", "format": "uuid"}


def _derived_key(command_id: str, key: str) -> str:
    return hashlib.sha256(f"{command_id}:{key}".encode()).hexdigest()


def _derived_uuid(command_id: str, key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mmos-cli:{command_id}:{key}"))


# ---------------------------------------------------------------------------
# Output Wrappers
# ---------------------------------------------------------------------------

SettlementCandidateListOut = list_output(SettlementCandidate, name="CliSettlementCandidateListOut")


class PartTimeAttachmentDownloadMeta(Schema):
    record_id: int
    attachment_index: int
    path: str
    size: int
    content_type: str | None = None


# ---------------------------------------------------------------------------
# Input Schemas — Output
# ---------------------------------------------------------------------------


class OutputSourcesListInput(SearchPageInput):
    state: Annotated[str, Field(max_length=64)] = ""


class OutputProjectOptionsInput(StrictSchema):
    search: Annotated[str, Field(max_length=200)] = ""


class OutputRecordsListInput(OffsetPageInput):
    project_id: PositiveId
    date_from: date | None = None
    date_to: date | None = None
    confirmation_status: Annotated[str, Field(max_length=64)] = ""
    work_type: Annotated[str, Field(max_length=128)] = ""
    person_key: Annotated[str, Field(max_length=200)] = ""
    logical_source_id: Annotated[str, Field(max_length=200)] = ""
    person_scope: PersonScope | None = None


class OutputPersonRecordsInput(OffsetPageInput):
    project_id: PositiveId
    person_key: Annotated[str, Field(min_length=1, max_length=200)]
    date_from: date | None = None
    date_to: date | None = None
    confirmation_status: Annotated[str, Field(max_length=64)] = ""
    work_type: Annotated[str, Field(max_length=128)] = ""
    logical_source_id: Annotated[str, Field(max_length=200)] = ""


class OutputPersonnelHistoryInput(OffsetPageInput):
    project_id: PositiveId
    key: Annotated[str, Field(min_length=1, max_length=200)]
    output_project_id: PositiveId | None = None


class OutputJobsListInput(OffsetPageInput):
    project_id: PositiveId
    status: Annotated[str, Field(max_length=64)] = ""


class OutputJobGetInput(OffsetPageInput):
    job_id: PositiveId
    category: Annotated[str, Field(max_length=64)] = ""
    field: Annotated[str, Field(max_length=128)] = ""


class OutputSummaryInput(StrictSchema):
    project_id: PositiveId
    date_from: date | None = None
    date_to: date | None = None


class OutputWorkspaceInput(SearchPageInput):
    date_from: date | None = None
    date_to: date | None = None
    project_id: PositiveId | None = None
    source_status: Annotated[str, Field(max_length=64)] = ""
    sync_status: Annotated[str, Field(max_length=64)] = ""


class OutputNoticeReadInput(StrictSchema):
    notice_id: PositiveId


class OutputMetricsInput(StrictSchema):
    project_id: PositiveId
    month: Annotated[str, Field(max_length=16)] = ""
    attendance_month: Annotated[str, Field(max_length=16)] = ""
    date_from: date | None = None
    date_to: date | None = None
    confirmation_status: Annotated[str, Field(max_length=64)] = ""
    person_scope: PersonScope = "all"


class OutputMetricDataIssuesInput(OffsetPageInput):
    project_id: PositiveId
    month: Annotated[str, Field(max_length=16)] = ""
    attendance_month: Annotated[str, Field(max_length=16)] = ""
    date_from: date | None = None
    date_to: date | None = None
    confirmation_status: Annotated[str, Field(max_length=64)] = ""
    person_scope: PersonScope = "all"


class OutputPersonTypeIssuesInput(OffsetPageInput):
    project_id: PositiveId
    month: Annotated[str, Field(max_length=16)] = ""
    attendance_month: Annotated[str, Field(max_length=16)] = ""
    date_from: date | None = None
    date_to: date | None = None
    confirmation_status: Annotated[str, Field(max_length=64)] = ""


class OutputPersonTypesListInput(SearchPageInput):
    status: Annotated[str, Field(max_length=64)] = ""


OutputConfigCliInput = strict_input_from(
    "CliOutputConfigInput",
    OutputConfigurationInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
OutputSourceOptionsCliInput = strict_input_from(
    "CliOutputSourceOptionsInput",
    OutputSourceOptionsInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
OutputMetricBasisCliInput = strict_input_from(
    "CliOutputMetricBasisInput",
    OutputMetricBasisInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
OutputSyncRequestCliInput = strict_input_from(
    "CliOutputSyncRequestInput",
    OutputSyncInput,
    extra_fields={"project_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
OutputPersonTypeCreateCliInput = strict_input_from(
    "CliOutputPersonTypeCreateInput", OutputPersonTypeCreateIn
)
OutputPersonTypeUpdateCliInput = strict_input_from(
    "CliOutputPersonTypeUpdateInput",
    OutputPersonTypeUpdateIn,
    extra_fields={"type_id": (PositiveId, ...)},
)
OutputPersonTypePreviewCliInput = strict_input_from(
    "CliOutputPersonTypePreviewInput", OutputPersonTypePreviewIn
)
OutputPersonTypeConfirmCliInput = strict_input_from(
    "CliOutputPersonTypeConfirmInput",
    OutputPersonTypeConfirmIn,
    extra_fields={"preview_id": (UUID, ...)},
    exclude=("idempotency_key",),
)


# ---------------------------------------------------------------------------
# Input Schemas — Attendance
# ---------------------------------------------------------------------------


class ProjectMemberAttendanceInput(OffsetPageInput):
    project_id: PositiveId
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]


class AttendanceProjectEffectiveInput(ProjectMemberAttendanceInput):
    person_key: Annotated[str, Field(max_length=200)] = ""
    role: Annotated[str, Field(max_length=64)] = ""
    person_scope: PersonScope | None = None


class AttendanceMonthOwnersInput(OffsetPageInput):
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]


class AttendanceMonthTargetsInput(StrictSchema):
    owner_pm_id: PositiveId
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]


class AttendanceMonthRosterInput(StrictSchema):
    owner_pm_id: PositiveId
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]
    target_type: Literal["PROJECT", "DEPARTMENT"]
    target_id: PositiveId


class AttendanceMonthSummaryInput(OffsetPageInput):
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]
    owner_pm_id: PositiveId | None = None


class AttendanceMonthDuplicatesInput(OffsetPageInput):
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]


class AttendanceMonthsListInput(OffsetPageInput):
    owner_pm_id: PositiveId | None = None
    month: Annotated[str, Field(max_length=16)] = ""


class AttendanceMonthIdInput(StrictSchema):
    month_id: PositiveId


class AttendanceMonthEffectiveInput(SearchPageInput):
    month_id: PositiveId
    target_type: Literal["", "PROJECT", "DEPARTMENT"] = ""
    target_id: PositiveId | None = None


class AttendanceMonthChangesInput(OffsetPageInput):
    month_id: PositiveId


class AttendanceChangeIdInput(StrictSchema):
    change_id: PositiveId


class AttendanceScopeOptionsInput(SearchPageInput):
    kind: Annotated[str, Field(min_length=1, max_length=64)]


class AttendanceScopesListInput(OffsetPageInput):
    owner_pm_id: PositiveId | None = None


AttendanceMonthEnsureCliInput = strict_input_from(
    "CliAttendanceMonthEnsureInput", AttendanceMonthEnsureInput
)
AttendanceMonthChangeCreateCliInput = strict_input_from(
    "CliAttendanceMonthChangeCreateInput", AttendanceMonthCreateInput
)
AttendanceMonthChangePreviewCliInput = strict_input_from(
    "CliAttendanceMonthChangePreviewInput",
    AttendanceMonthVersionInput,
    extra_fields={"change_id": (PositiveId, ...)},
)
AttendanceMonthChangeRetryCliInput = strict_input_from(
    "CliAttendanceMonthChangeRetryInput",
    AttendanceMonthRetryInput,
    extra_fields={"change_id": (PositiveId, ...)},
)
AttendanceScopeCreateCliInput = strict_input_from("CliAttendanceScopeCreate", AttendanceScopeInput)
AttendanceScopeUpdateCliInput = strict_input_from(
    "CliAttendanceScopeUpdate",
    AttendanceScopeInput,
    extra_fields={"scope_id": (PositiveId, ...)},
)

# Sensitive attendance write inputs
AttendanceMonthConfirmCliInput = strict_input_from(
    "CliAttendanceMonthConfirmInput",
    AttendanceMonthConfirmInput,
    extra_fields={"change_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
AttendanceMonthCancelCliInput = strict_input_from(
    "CliAttendanceMonthCancelInput",
    AttendanceMonthRetryInput,
    extra_fields={"change_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
AttendanceMonthFillCliInput = strict_input_from(
    "CliAttendanceMonthFillInput",
    AttendanceMonthFillInput,
    extra_fields={"month_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
AttendanceMonthEditCliInput = strict_input_from(
    "CliAttendanceMonthEditInput",
    AttendanceMonthEditInput,
    extra_fields={"effective_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
AttendanceDuplicateReconcileCliInput = strict_input_from(
    "CliAttendanceDuplicateReconcileInput", AttendanceDuplicateInput
)


# ---------------------------------------------------------------------------
# Input Schemas — Part-Time Settlements
# ---------------------------------------------------------------------------


class PartTimeSettlementListInput(SearchPageInput):
    approval_status: Annotated[str, Field(max_length=64)] | None = None
    read_status: Annotated[str, Field(max_length=64)] | None = None
    payment_status: Annotated[str, Field(max_length=64)] | None = None
    attachment_status: Annotated[str, Field(max_length=64)] | None = None


class PartTimeSettlementLinesInput(SearchPageInput):
    record_id: PositiveId | None = None
    attachment_occurrence: Annotated[str, Field(max_length=200)] | None = None
    association_status: Annotated[str, Field(max_length=64)] | None = None


class RecordIdInput(StrictSchema):
    record_id: PositiveId


class LineIdInput(StrictSchema):
    line_id: PositiveId


class LinkIdInput(StrictSchema):
    link_id: PositiveId


class PartTimeAttachmentDownloadInput(StrictSchema):
    record_id: PositiveId
    attachment_index: Annotated[int, Field(ge=0, le=1000)]


PartTimeRefreshCliInput = strict_input_from(
    "CliPartTimeRefreshInput", SettlementRefreshInput, require_idempotency_key=True
)
PartTimeRetryCliInput = strict_input_from(
    "CliPartTimeRetryInput",
    SettlementVersionInput,
    extra_fields={"record_id": (PositiveId, ...)},
)
PartTimeLinkCliInput = strict_input_from(
    "CliPartTimeLinkInput",
    SettlementLinkInput,
    extra_fields={"line_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)


# ---------------------------------------------------------------------------
# Operation Specifications (65 commands)
# ---------------------------------------------------------------------------

READ_SPECS: tuple[OperationSpec, ...] = (
    # Output reads (20)
    read_spec(
        "output.config.get",
        "output:read",
        ProjectIdInput,
        OutputConfigurationOut,
        f"GET {_PREFIX}projects/{{project_id}}/output-config",
        group="output",
        title_zh="读取项目产出配置",
    ),
    read_spec(
        "output.config.preview",
        "output:read",
        OutputConfigCliInput,
        OutputMappingPreview,
        f"POST {_PREFIX}projects/{{project_id}}/output-config/preview",
        group="output",
        title_zh="预览项目产出表字段映射",
    ),
    read_spec(
        "output.config.source-options",
        "output:read",
        OutputSourceOptionsCliInput,
        OutputSourceOptions,
        f"POST {_PREFIX}projects/{{project_id}}/output-config/source-options",
        group="output",
        title_zh="读取项目产出数据源工作表选项",
    ),
    read_spec(
        "output.sources.list",
        "output:read",
        OutputSourcesListInput,
        paged_output(OutputSourcePage),
        f"GET {_PREFIX}output-sources",
        group="output",
        title_zh="读取全部产出数据源列表",
    ),
    read_spec(
        "output.sources.project-options",
        "output:read",
        OutputProjectOptionsInput,
        OutputProjectOptions,
        f"GET {_PREFIX}output-sources/project-options",
        group="output",
        title_zh="读取产出数据源可选项目",
    ),
    read_spec(
        "output.projects.list",
        "output:read",
        SearchPageInput,
        paged_output(OutputFactProjectPage),
        f"GET {_PREFIX}output-projects",
        group="output",
        title_zh="读取产出项目列表",
    ),
    read_spec(
        "output.projects.get",
        "output:read",
        ProjectIdInput,
        OutputProjectDetail,
        f"GET {_PREFIX}output-projects/{{project_id}}",
        group="output",
        title_zh="读取产出项目详情",
    ),
    read_spec(
        "output.records.list",
        "output:read",
        OutputRecordsListInput,
        paged_output(OutputFactPage),
        f"GET {_PREFIX}projects/{{project_id}}/output-records",
        group="output",
        title_zh="读取项目产出记录明细",
    ),
    read_spec(
        "output.person-records.list",
        "output:read",
        OutputPersonRecordsInput,
        paged_output(OutputFactPage),
        f"GET {_PREFIX}projects/{{project_id}}/output-people/{{person_key}}/records",
        group="output",
        title_zh="读取指定人员项目产出明细",
    ),
    read_spec(
        "output.personnel-history",
        "output:read",
        OutputPersonnelHistoryInput,
        paged_output(ProjectPersonnelHistory),
        f"GET {_PREFIX}projects/{{project_id}}/personnel/{{key}}/output-history",
        group="output",
        title_zh="读取项目成员历史产出记录",
    ),
    read_spec(
        "output.jobs.list",
        "output:read",
        OutputJobsListInput,
        paged_output(OutputJobPage),
        f"GET {_PREFIX}projects/{{project_id}}/output-jobs",
        group="output",
        title_zh="读取项目产出同步作业列表",
    ),
    read_spec(
        "output.jobs.get",
        "output:read",
        OutputJobGetInput,
        OutputJobDetail,
        f"GET {_PREFIX}output-jobs/{{job_id}}",
        group="output",
        title_zh="读取产出同步作业详情与诊断",
        pagination_mode="none",
    ),
    read_spec(
        "output.summary",
        "output:read",
        OutputSummaryInput,
        OutputSummaryOut,
        f"GET {_PREFIX}projects/{{project_id}}/output-summary",
        group="output",
        title_zh="读取项目产出汇总",
    ),
    read_spec(
        "output.workspace",
        "output:read",
        OutputWorkspaceInput,
        paged_output(OutputWorkspacePage),
        f"GET {_PREFIX}output-workspace",
        group="output",
        title_zh="读取产出工作台总览",
    ),
    read_spec(
        "output.notices.list",
        "output:read",
        OffsetPageInput,
        paged_output(OutputNoticePage),
        f"GET {_PREFIX}output-notices",
        group="output",
        title_zh="读取产出异常通知列表",
    ),
    read_spec(
        "output.metrics.get",
        "output:read",
        OutputMetricsInput,
        ProjectMetricsOut,
        f"GET {_PREFIX}projects/{{project_id}}/metrics",
        group="output",
        title_zh="读取项目核心产出指标",
    ),
    read_spec(
        "output.metrics.data-issues",
        "output:read",
        OutputMetricDataIssuesInput,
        paged_output(MetricDataIssuePage),
        f"GET {_PREFIX}projects/{{project_id}}/metrics/data-issues",
        group="output",
        title_zh="读取项目产出指标数据异常",
    ),
    read_spec(
        "output.metrics.person-type-issues",
        "output:read",
        OutputPersonTypeIssuesInput,
        paged_output(ProjectPersonTypeIssuePage),
        f"GET {_PREFIX}projects/{{project_id}}/metrics/person-type-issues",
        group="output",
        title_zh="读取项目人员类型归属异常",
    ),
    read_spec(
        "output.person-types.list",
        "output:read",
        OutputPersonTypesListInput,
        paged_output(OutputPersonTypeListOut),
        f"GET {_PREFIX}output-person-types",
        group="output",
        title_zh="读取产出人员类型字典",
    ),
    read_spec(
        "output.person-types.reclassification-projects",
        "output:read",
        SearchPageInput,
        paged_output(OutputPersonTypeProjectListOut),
        f"GET {_PREFIX}output-person-types/reclassification-projects",
        group="output",
        title_zh="读取可重分类人员类型的项目",
    ),
    # Attendance reads
    read_spec(
        "attendance.project.member",
        "attendance:read",
        ProjectMemberAttendanceInput,
        paged_output(ProjectMemberAttendancePage),
        f"GET {_PREFIX}projects/{{project_id}}/member-attendance",
        group="attendance",
        title_zh="按项目成员权限查看月度出勤",
    ),
    read_spec(
        "attendance.project.effective",
        "attendance:read",
        AttendanceProjectEffectiveInput,
        paged_output(AttendanceEffectivePage),
        f"GET {_PREFIX}attendance/projects/{{project_id}}/effective",
        group="attendance",
        title_zh="读取项目月度有效出勤",
    ),
    read_spec(
        "attendance.months.capabilities",
        "attendance:read",
        EmptyInput,
        AttendanceMonthCapabilities,
        f"GET {_PREFIX}attendance/months/capabilities",
        group="attendance",
        title_zh="读取月度出勤模块权限能力",
    ),
    read_spec(
        "attendance.months.owners",
        "attendance:read",
        AttendanceMonthOwnersInput,
        paged_output(AttendanceMonthOptionPage),
        f"GET {_PREFIX}attendance/months/owners",
        group="attendance",
        title_zh="读取月度出勤责任PM选项",
    ),
    read_spec(
        "attendance.months.targets",
        "attendance:read",
        AttendanceMonthTargetsInput,
        AttendanceMonthTargetPage,
        f"GET {_PREFIX}attendance/months/targets",
        group="attendance",
        title_zh="读取月度出勤责任目标列表",
    ),
    read_spec(
        "attendance.months.roster",
        "attendance:read",
        AttendanceMonthRosterInput,
        AttendanceMonthRoster,
        f"GET {_PREFIX}attendance/months/roster",
        group="attendance",
        title_zh="读取月度出勤应填报花名册",
    ),
    read_spec(
        "attendance.months.summary",
        "attendance:read",
        AttendanceMonthSummaryInput,
        paged_output(AttendanceMonthSummaryPage),
        f"GET {_PREFIX}attendance/months/summary",
        group="attendance",
        title_zh="读取月度出勤人员汇总",
    ),
    read_spec(
        "attendance.months.duplicates",
        "attendance:read",
        AttendanceMonthDuplicatesInput,
        paged_output(AttendanceDuplicatePage),
        f"GET {_PREFIX}attendance/months/duplicates",
        group="attendance",
        title_zh="读取月度出勤重复记录清单",
    ),
    read_spec(
        "attendance.months.list",
        "attendance:read",
        AttendanceMonthsListInput,
        paged_output(AttendanceMonthPage),
        f"GET {_PREFIX}attendance/months",
        group="attendance",
        title_zh="读取PM月度出勤单列表",
    ),
    read_spec(
        "attendance.months.get",
        "attendance:read",
        AttendanceMonthIdInput,
        AttendanceMonthOut,
        f"GET {_PREFIX}attendance/months/{{month_id}}",
        group="attendance",
        title_zh="读取PM月度出勤单详情",
    ),
    read_spec(
        "attendance.months.effective",
        "attendance:read",
        AttendanceMonthEffectiveInput,
        paged_output(AttendanceMonthEffectivePage),
        f"GET {_PREFIX}attendance/months/{{month_id}}/effective",
        group="attendance",
        title_zh="读取PM月度生效出勤明细",
    ),
    read_spec(
        "attendance.months.effective-targets",
        "attendance:read",
        AttendanceMonthIdInput,
        AttendanceMonthTargetPage,
        f"GET {_PREFIX}attendance/months/{{month_id}}/effective-targets",
        group="attendance",
        title_zh="读取PM月度生效目标列表",
    ),
    read_spec(
        "attendance.months.changes",
        "attendance:read",
        AttendanceMonthChangesInput,
        paged_output(AttendanceMonthChangePage),
        f"GET {_PREFIX}attendance/months/{{month_id}}/changes",
        group="attendance",
        title_zh="读取月度出勤变更批次历史",
    ),
    read_spec(
        "attendance.month-change.get",
        "attendance:read",
        AttendanceChangeIdInput,
        AttendanceMonthChangeOut,
        f"GET {_PREFIX}attendance/month-changes/{{change_id}}",
        group="attendance",
        title_zh="读取月度出勤变更批次详情",
    ),
    read_spec(
        "attendance.scopes.options",
        "attendance:read",
        AttendanceScopeOptionsInput,
        paged_output(AttendanceMonthOptionPage),
        f"GET {_PREFIX}attendance/scopes/options",
        group="attendance",
        title_zh="读取月度出勤责任范围候选项",
    ),
    read_spec(
        "attendance.scopes.list",
        "attendance:read",
        AttendanceScopesListInput,
        paged_output(AttendanceScopePage),
        f"GET {_PREFIX}attendance/scopes",
        group="attendance",
        title_zh="读取月度出勤责任范围配置",
    ),
    # Part-time settlements reads + download (8)
    read_spec(
        "part-time-settlement.list",
        "part-time-settlement:read",
        PartTimeSettlementListInput,
        paged_output(PartTimeSettlementPage),
        f"GET {_PREFIX}part-time-settlements",
        group="attendance",
        title_zh="读取兼职结算审批单列表",
    ),
    read_spec(
        "part-time-settlement.get",
        "part-time-settlement:read",
        RecordIdInput,
        PartTimeSettlementDetailOut,
        f"GET {_PREFIX}part-time-settlements/{{record_id}}",
        group="attendance",
        title_zh="读取兼职结算审批单详情",
    ),
    download_spec(
        "part-time-settlement.attachment.download",
        "part-time-settlement:read",
        PartTimeAttachmentDownloadInput,
        PartTimeAttachmentDownloadMeta,
        f"GET {_PREFIX}part-time-settlements/{{record_id}}/attachments/{{attachment_index}}",
        group="attendance",
        title_zh="下载兼职结算单原始附件",
    ),
    read_spec(
        "part-time-settlement.lines.list",
        "part-time-settlement:read",
        PartTimeSettlementLinesInput,
        paged_output(PartTimeSettlementLinePage),
        f"GET {_PREFIX}part-time-settlement-lines",
        group="attendance",
        title_zh="读取兼职结算明细行列表",
    ),
    read_spec(
        "part-time-settlement.line.candidates",
        "part-time-settlement:read",
        LineIdInput,
        SettlementCandidateListOut,
        f"GET {_PREFIX}part-time-settlement-lines/{{line_id}}/candidates",
        group="attendance",
        title_zh="读取兼职结算明细候选外部人员",
    ),
    read_spec(
        "part-time-settlement.line.identity",
        "part-time-settlement:identity:read",
        LineIdInput,
        SettlementIdentityOut,
        f"GET {_PREFIX}part-time-settlement-lines/{{line_id}}/identity",
        group="attendance",
        title_zh="查看兼职结算证件号（敏感只读）",
    ),
    read_spec(
        "part-time-settlement.line.remark",
        "part-time-settlement:identity:read",
        LineIdInput,
        SettlementRemarkOut,
        f"GET {_PREFIX}part-time-settlement-lines/{{line_id}}/remark",
        group="attendance",
        title_zh="查看兼职结算明细备注（敏感只读）",
    ),
    read_spec(
        "part-time-settlement.history.confirmation",
        "part-time-settlement:identity:read",
        LinkIdInput,
        SettlementConfirmationOut,
        f"GET {_PREFIX}part-time-settlement-history/{{link_id}}/confirmation",
        group="attendance",
        title_zh="查看兼职结算关联确认结论（敏感只读）",
    ),
)

WRITE_SPECS: tuple[OperationSpec, ...] = (
    # Output ordinary writes (6)
    write_spec(
        "output.config.save",
        "output:write",
        OutputConfigCliInput,
        OutputConfigurationOut,
        f"PUT {_PREFIX}projects/{{project_id}}/output-config",
        group="output",
        title_zh="保存项目产出数据源配置",
    ),
    write_spec(
        "output.config.metric-basis.update",
        "output:write",
        OutputMetricBasisCliInput,
        OutputConfigurationOut,
        f"PATCH {_PREFIX}projects/{{project_id}}/output-config/metric-basis",
        group="output",
        title_zh="更新项目产出有效量口径",
    ),
    write_spec(
        "output.notices.read",
        "output:write",
        OutputNoticeReadInput,
        OutputNoticeRead,
        f"POST {_PREFIX}output-notices/{{notice_id}}/read",
        group="output",
        title_zh="标记产出异常通知已读",
    ),
    write_spec(
        "output.person-types.create",
        "output:write",
        OutputPersonTypeCreateCliInput,
        OutputPersonTypeOut,
        f"POST {_PREFIX}output-person-types",
        group="output",
        title_zh="新增产出人员类型",
    ),
    write_spec(
        "output.person-types.update",
        "output:write",
        OutputPersonTypeUpdateCliInput,
        OutputPersonTypeOut,
        f"PATCH {_PREFIX}output-person-types/{{type_id}}",
        group="output",
        title_zh="更新产出人员类型",
    ),
    write_spec(
        "output.person-types.reclassification.preview",
        "output:write",
        OutputPersonTypePreviewCliInput,
        OutputPersonTypePreviewOut,
        f"POST {_PREFIX}output-person-types/reclassifications/preview",
        group="output",
        title_zh="生成历史产出人员类型重分类预览",
    ),
    # Attendance ordinary writes (6)
    write_spec(
        "attendance.months.ensure",
        "attendance:write",
        AttendanceMonthEnsureCliInput,
        AttendanceMonthOut,
        f"POST {_PREFIX}attendance/months",
        group="attendance",
        title_zh="初始化PM月度出勤单",
    ),
    write_spec(
        "attendance.month-change.create",
        "attendance:write",
        AttendanceMonthChangeCreateCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/month-changes",
        group="attendance",
        title_zh="创建月度出勤导入变更草稿",
        domain_idempotency_parameter="idempotency_key",
        idempotency_key_schema=_UUID_KEY_SCHEMA,
    ),
    write_spec(
        "attendance.month-change.preview",
        "attendance:write",
        AttendanceMonthChangePreviewCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/month-changes/{{change_id}}/preview",
        group="attendance",
        title_zh="刷新并校验月度出勤变更预览",
    ),
    write_spec(
        "attendance.month-change.retry",
        "attendance:write",
        AttendanceMonthChangeRetryCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/month-changes/{{change_id}}/retry",
        group="attendance",
        title_zh="重试月度出勤变更同步",
        domain_idempotency_parameter="idempotency_key",
        idempotency_key_schema=_UUID_KEY_SCHEMA,
    ),
    write_spec(
        "attendance.scopes.create",
        "attendance:write",
        AttendanceScopeCreateCliInput,
        AttendanceScopeOut,
        f"POST {_PREFIX}attendance/scopes",
        group="attendance",
        title_zh="新增月度出勤责任范围",
    ),
    write_spec(
        "attendance.scopes.update",
        "attendance:write",
        AttendanceScopeUpdateCliInput,
        AttendanceScopeOut,
        f"PUT {_PREFIX}attendance/scopes/{{scope_id}}",
        group="attendance",
        title_zh="更新月度出勤责任范围",
    ),
    # Part-time settlements ordinary writes (2)
    write_spec(
        "part-time-settlement.refresh",
        "part-time-settlement:write",
        PartTimeRefreshCliInput,
        SettlementRefreshOut,
        f"POST {_PREFIX}part-time-settlements/refresh",
        group="attendance",
        title_zh="触发兼职结算历史审批同步",
        async_mode="job",
    ),
    write_spec(
        "part-time-settlement.retry-processing",
        "part-time-settlement:write",
        PartTimeRetryCliInput,
        SettlementVersionOut,
        f"POST {_PREFIX}part-time-settlements/{{record_id}}/processing-retry",
        group="attendance",
        title_zh="重试兼职结算附件解析",
    ),
)

SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    # Output sensitive writes (2)
    write_spec(
        "output.sync-request.create",
        "output:sync:submit",
        OutputSyncRequestCliInput,
        OutputJobOut,
        f"POST {_PREFIX}projects/{{project_id}}/output-sync-requests",
        group="output",
        title_zh="发起历史产出批量补录同步",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "output.person-types.reclassification.confirm",
        "output:reclassify:confirm",
        OutputPersonTypeConfirmCliInput,
        OutputPersonTypeApplyOut,
        f"POST {_PREFIX}output-person-types/reclassifications/{{preview_id}}/confirm",
        group="output",
        title_zh="确认执行历史产出人员类型批量重分类",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    # Attendance sensitive writes (5)
    write_spec(
        "attendance.month-change.confirm",
        "attendance:submit",
        AttendanceMonthConfirmCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/month-changes/{{change_id}}/confirm",
        group="attendance",
        title_zh="确认提交月度出勤变更生效",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "attendance.month-change.cancel",
        "attendance:submit",
        AttendanceMonthCancelCliInput,
        AttendanceMonthCancelOut,
        f"POST {_PREFIX}attendance/month-changes/{{change_id}}/cancel",
        group="attendance",
        title_zh="取消月度出勤变更批次",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "attendance.months.fill",
        "attendance:submit",
        AttendanceMonthFillCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/months/{{month_id}}/fill",
        group="attendance",
        title_zh="在线批量填报并提交月度出勤",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "attendance.month-effective.edit",
        "attendance:submit",
        AttendanceMonthEditCliInput,
        AttendanceMonthChangeOut,
        f"POST {_PREFIX}attendance/month-effective/{{effective_id}}/edit",
        group="attendance",
        title_zh="更正已生效月度出勤记录",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5(command_id + ':' + outer_key)",
    ),
    write_spec(
        "attendance.months.duplicates.reconcile",
        "attendance:reconcile",
        AttendanceDuplicateReconcileCliInput,
        AttendanceDuplicateOut,
        f"POST {_PREFIX}attendance/months/duplicates/reconcile",
        group="attendance",
        title_zh="裁决月度出勤重复记录",
        confirmation_mode="session",
    ),
    # Part-time settlements sensitive write (1)
    write_spec(
        "part-time-settlement.line.link",
        "part-time-settlement:link",
        PartTimeLinkCliInput,
        SettlementLinkOut,
        f"POST {_PREFIX}part-time-settlement-lines/{{line_id}}/link",
        group="attendance",
        title_zh="确认关联兼职结算明细与外部人员",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
)

READ_IDS = frozenset(spec.command_id for spec in READ_SPECS if spec.transport == "json")
DOWNLOAD_IDS = frozenset(spec.command_id for spec in READ_SPECS if spec.transport == "download")
WRITE_IDS = frozenset(spec.command_id for spec in WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return (*READ_SPECS, *WRITE_SPECS, *SENSITIVE_SPECS)


# ---------------------------------------------------------------------------
# Read & Download Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    # Output reads
    if command_id == "output.config.get":
        return services.project_output_configuration(actor, params["project_id"])
    if command_id == "output.config.preview":
        data = dict(params)
        project_id = data.pop("project_id")
        return services.preview_output_source(actor, project_id, data)
    if command_id == "output.config.source-options":
        return services.output_source_options(actor, params["project_id"], params["url"])
    if command_id == "output.sources.list":
        return with_pagination(services.output_sources(actor, **params), params)
    if command_id == "output.sources.project-options":
        return services.output_source_project_options(actor, search=params["search"])
    if command_id == "output.projects.list":
        return with_pagination(services.output_projects(actor, dict(params)), params)
    if command_id == "output.projects.get":
        return services.output_project_detail(actor, params["project_id"])
    if command_id == "output.records.list":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.output_records(actor, project_id, data), params)
    if command_id == "output.person-records.list":
        data = dict(params)
        project_id = data.pop("project_id")
        person_key = data.pop("person_key")
        return with_pagination(
            services.output_person_records(actor, project_id, person_key, data, request=None),
            params,
        )
    if command_id == "output.personnel-history":
        data = dict(params)
        project_id = data.pop("project_id")
        key = data.pop("key")
        return with_pagination(
            services.project_personnel_output_history(actor, project_id, key, **data, request=None),
            params,
        )
    if command_id == "output.jobs.list":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.output_jobs(actor, project_id, data), params)
    if command_id == "output.jobs.get":
        data = dict(params)
        job_id = data.pop("job_id")
        return services.output_job_detail(actor, job_id, data)
    if command_id == "output.summary":
        data = dict(params)
        project_id = data.pop("project_id")
        return services.output_summary(actor, project_id, data)
    if command_id == "output.workspace":
        return with_pagination(services.output_workspace(actor, dict(params)), params)
    if command_id == "output.notices.list":
        return with_pagination(services.output_notices(actor, dict(params)), params)
    if command_id == "output.metrics.get":
        data = dict(params)
        project_id = data.pop("project_id")
        return services.project_metrics(actor, project_id, **data)
    if command_id == "output.metrics.data-issues":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(
            services.project_metric_data_issues(actor, project_id, **data), params
        )
    if command_id == "output.metrics.person-type-issues":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(
            services.project_person_type_issues(actor, project_id, **data), params
        )
    if command_id == "output.person-types.list":
        return with_pagination(services.list_output_person_types(actor, **params), params)
    if command_id == "output.person-types.reclassification-projects":
        return with_pagination(
            services.output_person_type_reclassification_projects(actor, **params), params
        )

    # Attendance reads
    if command_id == "attendance.project.member":
        return with_pagination(services.project_member_attendance(actor, **params), params)
    if command_id == "attendance.project.effective":
        data = dict(params)
        project_id = data.pop("project_id")
        month = data.pop("month")
        return with_pagination(
            services.effective_project_attendance(actor, project_id, month, data), params
        )
    if command_id == "attendance.months.capabilities":
        return services.attendance_month_capabilities(actor)
    if command_id == "attendance.months.owners":
        return with_pagination(services.attendance_month_owners(actor, dict(params)), params)
    if command_id == "attendance.months.targets":
        return services.attendance_month_targets(actor, dict(params))
    if command_id == "attendance.months.roster":
        return services.attendance_month_roster(actor, dict(params))
    if command_id == "attendance.months.summary":
        return with_pagination(services.attendance_month_summary(actor, dict(params)), params)
    if command_id == "attendance.months.duplicates":
        return with_pagination(services.attendance_month_duplicates(actor, dict(params)), params)
    if command_id == "attendance.months.list":
        return with_pagination(services.attendance_months(actor, dict(params)), params)
    if command_id == "attendance.months.get":
        return services.attendance_month_detail(actor, params["month_id"])
    if command_id == "attendance.months.effective":
        data = dict(params)
        month_id = data.pop("month_id")
        return with_pagination(services.attendance_month_effective(actor, month_id, data), params)
    if command_id == "attendance.months.effective-targets":
        return services.attendance_month_effective_targets(actor, params["month_id"])
    if command_id == "attendance.months.changes":
        data = dict(params)
        month_id = data.pop("month_id")
        return with_pagination(services.attendance_month_changes(actor, month_id, data), params)
    if command_id == "attendance.month-change.get":
        return services.attendance_month_change_detail(actor, params["change_id"])
    if command_id == "attendance.scopes.options":
        return with_pagination(services.attendance_scope_options(actor, dict(params)), params)
    if command_id == "attendance.scopes.list":
        return with_pagination(services.attendance_scopes(actor, dict(params)), params)

    # Part-time settlements reads
    if command_id == "part-time-settlement.list":
        return with_pagination(services.part_time_settlements(actor, **params), params)
    if command_id == "part-time-settlement.get":
        return services.part_time_settlement_detail(actor, params["record_id"])
    if command_id == "part-time-settlement.lines.list":
        return with_pagination(services.part_time_settlement_lines(actor, **params), params)
    if command_id == "part-time-settlement.line.candidates":
        return {"items": services.part_time_settlement_candidates(actor, params["line_id"])}
    if command_id == "part-time-settlement.line.identity":
        return services.reveal_part_time_identity(actor, params["line_id"])
    if command_id == "part-time-settlement.line.remark":
        return services.reveal_part_time_remark(actor, params["line_id"])
    if command_id == "part-time-settlement.history.confirmation":
        return services.reveal_part_time_confirmation(actor, params["link_id"])

    raise ValueError(f"Unknown output/attendance read command: {command_id}")


def cli_download_command(actor, command_id: str, params: dict):
    if command_id == "part-time-settlement.attachment.download":
        return integration.part_time_settlement_attachment(
            actor, params["record_id"], params["attachment_index"]
        )
    raise ValueError(f"Unknown output/attendance download command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch & Replay
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict, *, on_publish=None):
    from . import services

    data = dict(params)
    # Output writes
    if command_id == "output.config.save":
        project_id = data.pop("project_id")
        reference = {"project_id": project_id}
        result = services.save_output_source(
            actor,
            project_id,
            data,
            on_publish=(lambda result: on_publish(reference, result)) if on_publish else None,
        )
        return reference, result
    if command_id == "output.config.metric-basis.update":
        project_id = data.pop("project_id")
        result = services.update_output_metric_basis(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "output.notices.read":
        result = services.read_output_notice(actor, data["notice_id"])
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "output.person-types.create":
        result = services.create_output_person_type(actor, **data)
        return {"id": result["id"], "snapshot": to_json_safe(result)}, result
    if command_id == "output.person-types.update":
        type_id = data.pop("type_id")
        result = services.update_output_person_type(actor, type_id, **data)
        return {"id": type_id, "snapshot": to_json_safe(result)}, result
    if command_id == "output.person-types.reclassification.preview":
        result = services.preview_output_person_type_reclassification(actor, **data)
        return {"snapshot": to_json_safe(result)}, result

    # Attendance writes
    if command_id == "attendance.months.ensure":
        result = services.ensure_attendance_month(actor, data)
        return {"month_id": result["id"]}, result
    if command_id == "attendance.month-change.create":
        result = services.create_attendance_month_change(actor, data)
        return {"change_id": result["id"]}, result
    if command_id == "attendance.month-change.preview":
        change_id = data.pop("change_id")
        result = services.preview_attendance_month_change(actor, change_id, data)
        return {"change_id": change_id}, result
    if command_id == "attendance.month-change.retry":
        change_id = data.pop("change_id")
        result = services.retry_attendance_month_change(actor, change_id, data)
        return {"change_id": change_id}, result
    if command_id == "attendance.scopes.create":
        result = services.save_attendance_scope(actor, data)
        return {"scope_id": result["id"], "snapshot": to_json_safe(result)}, result
    if command_id == "attendance.scopes.update":
        scope_id = data.pop("scope_id")
        result = services.save_attendance_scope(actor, data, scope_id)
        return {"scope_id": scope_id, "snapshot": to_json_safe(result)}, result

    # Part-time settlements writes
    if command_id == "part-time-settlement.refresh":
        result = integration.start_part_time_history_sync(actor, **data)
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "part-time-settlement.retry-processing":
        record_id = data.pop("record_id")
        try:
            result = integration.retry_part_time_processing(actor, record_id, **data)
        except FinanceApprovalSourceError:
            raise HttpError(409, "来源不可处理") from None
        return {"record_id": record_id, "snapshot": to_json_safe(result)}, result

    raise ValueError(f"Unknown output/attendance write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {"output.config.save", "output.config.metric-basis.update"}:
        return services.project_output_configuration(actor, reference["project_id"])
    if command_id == "output.notices.read":
        services.output_notices(actor, {"offset": 0, "limit": 1})
        return reference["snapshot"]
    if command_id in {"output.person-types.create", "output.person-types.update"}:
        page = services.list_output_person_types(actor, offset=0, limit=100)
        for item in page.get("items", []):
            if item.get("id") == reference["id"]:
                return item
        return reference["snapshot"]
    if command_id == "output.person-types.reclassification.preview":
        services.output_person_type_reclassification_projects(actor, offset=0, limit=1)
        return reference["snapshot"]
    if command_id == "attendance.months.ensure":
        return services.attendance_month_detail(actor, reference["month_id"])
    if command_id in {
        "attendance.month-change.create",
        "attendance.month-change.preview",
        "attendance.month-change.retry",
    }:
        return services.attendance_month_change_detail(actor, reference["change_id"])
    if command_id in {"attendance.scopes.create", "attendance.scopes.update"}:
        services.attendance_scopes(actor, {"offset": 0, "limit": 1})
        return reference["snapshot"]
    if command_id == "part-time-settlement.refresh":
        services.part_time_settlements(actor, offset=0, limit=1)
        return reference["snapshot"]
    if command_id == "part-time-settlement.retry-processing":
        services.part_time_settlement_detail(actor, reference["record_id"])
        return reference["snapshot"]
    raise ValueError(f"Unknown output/attendance write result command: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive Preview, Authorization, Execution & Replay
# ---------------------------------------------------------------------------


def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import (
        AttendanceMonth,
        AttendanceMonthChange,
        AttendanceMonthEffective,
        OutputPersonTypeReclassification,
        PartTimeSettlementLine,
    )
    from .use_cases.access import project_for_actor

    if lock:
        lock_structure_mutation()

    canonical = to_json_safe(params)

    if command_id == "output.sync-request.create":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        config = services.project_output_configuration(actor, project_id)
        if config["version"] != params["version"]:
            raise HttpError(409, "产出配置版本已过期")
        bindings = {
            "project_id": project_id,
            "config_version": config["version"],
            "status": config["status"],
            "logical_source_id": config["logical_source_id"],
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "date_from": str(params["date_from"]),
            "date_to": str(params["date_to"]),
            "reason": params.get("reason", ""),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "output.person-types.reclassification.confirm":
        from django.core.exceptions import PermissionDenied
        from django.utils import timezone

        from .use_cases.access import project_for_actor

        preview_id = params["preview_id"]
        services.output_person_type_reclassification_projects(actor, offset=0, limit=1)
        query = (
            OutputPersonTypeReclassification.objects.select_for_update()
            if lock
            else OutputPersonTypeReclassification.objects
        )
        preview = get_object_or_404(query, pk=preview_id)
        if preview.actor_id != actor.pk:
            raise PermissionDenied
        project_for_actor(actor, preview.project_id, lock=lock)
        if preview.expires_at and preview.expires_at <= timezone.now():
            raise HttpError(409, "重分类预览已过期，请重新生成预览")
        registry_version = (preview.registry_snapshot or {}).get("version")
        preview_data = preview.preview or {}
        bindings = {
            "preview_id": str(preview.pk),
            "status": preview.status,
            "registry_version": registry_version,
            "project_id": preview.project_id,
        }
        impact = {
            "action": command_id,
            "preview_id": str(preview.pk),
            "project_id": preview.project_id,
            "changed_count": preview_data.get("changed_count"),
            "affected_report_count": preview_data.get("affected_report_count"),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id in {"attendance.month-change.confirm", "attendance.month-change.cancel"}:
        change_id = params["change_id"]
        detail = services.attendance_month_change_detail(actor, change_id)
        if lock:
            get_object_or_404(AttendanceMonthChange.objects.select_for_update(), pk=change_id)
            detail = services.attendance_month_change_detail(actor, change_id)
        if detail["version"] != params["version"]:
            raise HttpError(409, "出勤变更版本已过期")
        if command_id == "attendance.month-change.confirm" and any(
            "duplicate_employee" in row["errors"] for row in detail["rows"]
        ):
            raise HttpError(422, "出勤重复，修正源表后请重新提报")
        bindings = {
            "result_reference": {"change_id": change_id},
            "change_id": change_id,
            "version": detail["version"],
            "status": detail["status"],
            "preview_token": detail["preview_token"],
        }
        impact = {
            "action": command_id,
            "change_id": change_id,
            "month": detail["month"],
            "owner_pm_name": detail["owner_pm_name"],
            "valid_count": detail["valid_count"],
            "error_count": detail["error_count"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "attendance.months.fill":
        month_id = params["month_id"]
        detail = services.attendance_month_detail(actor, month_id)
        if lock:
            get_object_or_404(AttendanceMonth.objects.select_for_update(), pk=month_id)
            detail = services.attendance_month_detail(actor, month_id)
        bindings = {
            "month_id": month_id,
            "version": detail["version"],
            "latest_status": detail["latest_status"],
            "rows_digest": facts_digest(params["rows"]),
        }
        impact = {
            "action": command_id,
            "month_id": month_id,
            "month": detail["month"],
            "target_kind": params["target_kind"],
            "target_id": params["target_id"],
            "row_count": len(params["rows"]),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "attendance.month-effective.edit":
        effective_id = params["effective_id"]
        effective = get_object_or_404(AttendanceMonthEffective.objects, pk=effective_id)
        month = services.attendance_month_detail(actor, effective.month_id)
        if lock:
            effective = get_object_or_404(
                AttendanceMonthEffective.objects.select_for_update(), pk=effective_id
            )
            month = services.attendance_month_detail(actor, effective.month_id)
        if effective.version != params["version"]:
            raise HttpError(409, "生效出勤记录版本已过期")
        bindings = {
            "effective_id": effective_id,
            "version": effective.version,
            "month_id": effective.month_id,
            "month_version": month["version"],
        }
        impact = {
            "action": command_id,
            "effective_id": effective_id,
            "month": month["month"],
            "person_id": effective.person_id,
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "attendance.months.duplicates.reconcile":
        caps = services.attendance_month_capabilities(actor)
        if not caps.get("can_reconcile_duplicates"):
            raise HttpError(403, "当前无权裁决重复出勤记录")
        bindings = {
            "month": params["month"],
            "person_id": params["person_id"],
            "project_id": params["project_id"],
            "fingerprint": params["fingerprint"],
        }
        impact = {
            "action": command_id,
            "month": params["month"],
            "person_id": params["person_id"],
            "project_id": params["project_id"],
            "outcome": params["outcome"],
            "note": params.get("note", ""),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "part-time-settlement.line.link":
        line_id = params["line_id"]
        # Validate live read permission BEFORE querying/locking the row.
        services.part_time_settlement_candidates(actor, line_id)
        query = (
            PartTimeSettlementLine.objects.select_for_update()
            if lock
            else PartTimeSettlementLine.objects
        )
        line = get_object_or_404(query, pk=line_id)
        if line.version != params["version"]:
            raise HttpError(409, "兼职结算明细行版本已过期")
        bindings = {
            "line_id": line_id,
            "version": line.version,
            "subject_id": line.subject_id,
            "match_status": line.match_status,
        }
        impact = {
            "action": command_id,
            "line_id": line_id,
            "target_subject_id": params["subject_id"],
            "confirmed": params["confirmed"],
        }
        return SensitivePreview(canonical, bindings, impact)

    raise ValueError(f"Unknown output/attendance sensitive command: {command_id}")


def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    if "result_reference" in bindings:
        return sensitive_result(actor, command_id, bindings["result_reference"])
    return sensitive_preview(actor, command_id, params, lock=False)


def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    data = dict(params)
    if command_id == "output.sync-request.create":
        project_id = data.pop("project_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.request_output_sync(actor, project_id, data)
        return {"job_id": result["id"], "snapshot": to_json_safe(result)}, result
    if command_id == "output.person-types.reclassification.confirm":
        preview_id = data.pop("preview_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.confirm_output_person_type_reclassification(actor, preview_id, **data)
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "attendance.month-change.confirm":
        change_id = data.pop("change_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.confirm_attendance_month_change(actor, change_id, data)
        return {"change_id": change_id}, result
    if command_id == "attendance.month-change.cancel":
        change_id = data.pop("change_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.cancel_attendance_month_change(actor, change_id, data)
        return {"change_id": change_id, "snapshot": to_json_safe(result)}, result
    if command_id == "attendance.months.fill":
        month_id = data.pop("month_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.fill_attendance_month(actor, month_id, data)
        return {"change_id": result["id"]}, result
    if command_id == "attendance.month-effective.edit":
        effective_id = data.pop("effective_id")
        data["idempotency_key"] = _derived_uuid(command_id, key)
        result = services.edit_attendance_month_effective(actor, effective_id, data)
        return {"change_id": result["id"]}, result
    if command_id == "attendance.months.duplicates.reconcile":
        result = services.reconcile_attendance_duplicate(actor, data)
        return {"snapshot": to_json_safe(result)}, result
    if command_id == "part-time-settlement.line.link":
        line_id = data.pop("line_id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.link_part_time_settlement_person(actor, line_id, data)
        return {"line_id": line_id, "snapshot": to_json_safe(result)}, result
    raise ValueError(f"Unknown output/attendance sensitive execute command: {command_id}")


def sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "output.sync-request.create":
        detail = services.output_job_detail(actor, reference["job_id"], {"offset": 0, "limit": 1})
        return detail["job"]
    if command_id == "output.person-types.reclassification.confirm":
        services.output_person_type_reclassification_projects(actor, offset=0, limit=1)
        return reference["snapshot"]
    if command_id in {
        "attendance.month-change.confirm",
        "attendance.months.fill",
        "attendance.month-effective.edit",
    }:
        return services.attendance_month_change_detail(actor, reference["change_id"])
    if command_id == "attendance.month-change.cancel":
        detail = services.attendance_month_change_detail(actor, reference["change_id"])
        return {"id": detail["id"], "status": detail["status"], "version": detail["version"]}
    if command_id == "attendance.months.duplicates.reconcile":
        from django.core.exceptions import PermissionDenied

        caps = services.attendance_month_capabilities(actor)
        if not caps.get("can_reconcile_duplicates"):
            raise PermissionDenied
        return reference["snapshot"]
    if command_id == "part-time-settlement.line.link":
        services.part_time_settlement_candidates(actor, reference["line_id"])
        return reference["snapshot"]
    raise ValueError(f"Unknown output/attendance sensitive result command: {command_id}")
