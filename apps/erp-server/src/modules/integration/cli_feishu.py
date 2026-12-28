"""Phase 5 CLI adapter: Feishu configs, directory sync, person links, approvals & outings."""

from __future__ import annotations

from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    build_sensitive_preview,
    download_spec,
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

from .dto.approval_display import (
    ApprovalDisplayDetail,
    ApprovalDisplayPage,
    ApprovalDisplayQuery,
    ApprovalSyncResult,
    AttendanceApprovalBackfillIn,
    AttendanceApprovalBackfillOut,
)
from .dto.approval_execution import (
    ApprovalExecutionConfiguration,
    ApprovalExecutionConfigurationPage,
    ApprovalExecutionInput,
    ApprovalExecutionJobPage,
    ApprovalExecutionPreflight,
    ApprovalExecutionRetryInput,
    ApprovalExecutionRetryResult,
    ApprovalExecutionTargetPage,
)
from .dto.approval_mapping import ApprovalTargetMappingInput
from .dto.directory_accounts import (
    DirectoryAccountConfirmInput,
    DirectoryAccountConfirmOut,
    DirectoryAccountPreviewOut,
    DirectoryAccountSelection,
)
from .dto.directory_review import (
    DepartmentMappingInput,
    DepartmentResolution,
    DirectoryBatchOut,
    DirectoryCancelInput,
    DirectoryConfirmInput,
    DirectoryDecisionOut,
    DirectoryEvidenceInput,
    DirectoryItemDecisionInput,
    DirectoryPreflightOut,
    DirectoryPreviewInput,
    ItemResolution,
    MappingOut,
    MappingPage,
    PersonMappingInput,
    PositionMappingInput,
    SyncBatchQuery,
    SyncItemPage,
    SyncPageQuery,
    SyncQuery,
)
from .dto.hr_approval_definitions import HRApprovalDefinitions
from .dto.outing_approval import (
    OfficialOutingDraft,
    OfficialOutingPreview,
    OfficialOutingSubmit,
    OutingDetail,
    OutingDraft,
    OutingPage,
    OutingPreview,
    OutingQuery,
    OutingReceipt,
    OutingSubmit,
    OutingSyncResult,
    OutingTestRequest,
    OutingTestRequests,
)
from .dto.person_link_http import (
    PersonLinkBatchOut,
    PersonLinkConfirmInput,
    PersonLinkHistoryOut,
    PersonLinkItemsOut,
    PersonLinkPageQuery,
    PersonLinkPeopleOut,
    PersonLinkPeopleQuery,
    PersonLinkPersonOut,
    PersonLinkPreviewInput,
)
from .dto.sync_configuration import SyncConfigurationOut

_PREFIX = "/api/v1/integrations/feishu/"


class ReadRequestAccepted(Schema):
    accepted: Literal[True]


# ---------------------------------------------------------------------------
# Strict Input & Output Schemas
# ---------------------------------------------------------------------------


class BatchIdInput(StrictSchema):
    batch_id: PositiveId


class InstanceCodeInput(StrictSchema):
    instance_code: str = Field(min_length=1, max_length=128)


class PersonIdInput(StrictSchema):
    person_id: PositiveId


class RecordIdInput(StrictSchema):
    record_id: PositiveId


class OutingRequestIdInput(StrictSchema):
    request_id: PositiveId


class ExecutionPreflightInput(StrictSchema):
    config_id: PositiveId
    enabled_types: str | None = None


ConfigMappingListInput = strict_input_from(
    "CliFeishuMappingListInput",
    SyncPageQuery,
    extra_fields={"config_id": (PositiveId, ...), "kind": (str, ...)},
)
ConfigApprovalMappingListInput = strict_input_from(
    "CliFeishuApprovalMappingListInput",
    SyncPageQuery,
    extra_fields={"config_id": (PositiveId, ...), "kind": (str, ...)},
)
PersonMappingSaveCliInput = strict_input_from(
    "CliFeishuPersonMappingSaveInput",
    PersonMappingInput,
    extra_fields={"config_id": (PositiveId, ...), "person_id": (PositiveId, ...)},
)
DepartmentMappingSaveCliInput = strict_input_from(
    "CliFeishuDepartmentMappingSaveInput",
    DepartmentMappingInput,
    extra_fields={"config_id": (PositiveId, ...), "department_id": (PositiveId, ...)},
)
PositionMappingSaveCliInput = strict_input_from(
    "CliFeishuPositionMappingSaveInput",
    PositionMappingInput,
    extra_fields={"config_id": (PositiveId, ...), "position_id": (PositiveId, ...)},
)
ApprovalMappingSaveCliInput = strict_input_from(
    "CliFeishuApprovalMappingSaveInput",
    ApprovalTargetMappingInput,
    extra_fields={"config_id": (PositiveId, ...), "kind": (str, ...)},
)


class ApprovalAttachmentInput(StrictSchema):
    instance_code: str = Field(min_length=1, max_length=128)
    attachment_index: int = Field(ge=0, lt=20)
    preview: bool = False


class ApprovalAttachmentDownloadOut(Schema):
    """Streaming operation for Feishu HR approval evidence attachment."""

    instance_code: str


DirectoryItemsListCliInput = strict_input_from(
    "CliFeishuDirectoryItemsListInput",
    SyncQuery,
    extra_fields={"batch_id": (PositiveId, ...)},
)
DirectoryPreflightCliInput = strict_input_from(
    "CliFeishuDirectoryPreflightInput",
    DirectoryEvidenceInput,
    extra_fields={"batch_id": (PositiveId, ...)},
)
DirectoryAccountsPreviewCliInput = strict_input_from(
    "CliFeishuDirectoryAccountsPreviewInput",
    DirectoryAccountSelection,
    extra_fields={"batch_id": (PositiveId, ...)},
)
DirectoryItemDecisionCliInput = strict_input_from(
    "CliFeishuDirectoryItemDecisionInput",
    DirectoryItemDecisionInput,
    extra_fields={"batch_id": (PositiveId, ...), "item_id": (PositiveId, ...)},
)
DirectoryLegacyItemResolveCliInput = strict_input_from(
    "CliFeishuDirectoryLegacyItemResolveInput",
    ItemResolution,
    extra_fields={"batch_id": (PositiveId, ...), "open_id": (str, ...)},
)
DirectoryDepartmentResolveCliInput = strict_input_from(
    "CliFeishuDirectoryDepartmentResolveInput",
    DepartmentResolution,
    extra_fields={"batch_id": (PositiveId, ...), "external_id": (str, ...)},
)
DirectoryCancelCliInput = strict_input_from(
    "CliFeishuDirectoryCancelInput",
    DirectoryCancelInput,
    extra_fields={"batch_id": (PositiveId, ...)},
)
DirectoryConfirmCliInput = strict_input_from(
    "CliFeishuDirectoryConfirmInput",
    DirectoryConfirmInput,
    extra_fields={"batch_id": (PositiveId, ...)},
)
DirectoryAccountsConfirmCliInput = strict_input_from(
    "CliFeishuDirectoryAccountsConfirmInput",
    DirectoryAccountConfirmInput,
    extra_fields={"batch_id": (PositiveId, ...)},
)
PersonLinkHistoryCliInput = strict_input_from(
    "CliFeishuPersonLinkHistoryInput",
    PersonLinkPageQuery,
    extra_fields={"person_id": (PositiveId, ...)},
)
PersonLinkPreviewItemsCliInput = strict_input_from(
    "CliFeishuPersonLinkPreviewItemsInput",
    PersonLinkPageQuery,
    extra_fields={"batch_id": (PositiveId, ...)},
)
PersonLinkConfirmCliInput = strict_input_from(
    "CliFeishuPersonLinkConfirmInput",
    PersonLinkConfirmInput,
    extra_fields={"batch_id": (PositiveId, ...)},
)
ApprovalExecJobsCliInput = strict_input_from(
    "CliFeishuApprovalExecJobsInput",
    SyncPageQuery,
    extra_fields={"config_id": (PositiveId, ...)},
)
ApprovalExecTargetsCliInput = strict_input_from(
    "CliFeishuApprovalExecTargetsInput",
    SyncPageQuery,
    extra_fields={"config_id": (PositiveId, ...), "kind": (str, ...)},
)
ApprovalExecSaveCliInput = strict_input_from(
    "CliFeishuApprovalExecSaveInput",
    ApprovalExecutionInput,
    extra_fields={"config_id": (PositiveId, ...)},
)
ApprovalExecRetryCliInput = strict_input_from(
    "CliFeishuApprovalExecRetryInput",
    ApprovalExecutionRetryInput,
    extra_fields={"instance_code": (str, ...)},
)
OutingQueryCliInput = strict_input_from("CliFeishuOutingQuery", OutingQuery)
OutingDraftCliInput = strict_input_from("CliFeishuOutingDraft", OutingDraft)
OutingSubmitCliInput = strict_input_from("CliFeishuOutingSubmit", OutingSubmit)
OfficialOutingDraftCliInput = strict_input_from("CliFeishuOfficialOutingDraft", OfficialOutingDraft)
OfficialOutingSubmitCliInput = strict_input_from(
    "CliFeishuOfficialOutingSubmit", OfficialOutingSubmit
)

SyncConfigurationsOut = list_output(SyncConfigurationOut, name="CliFeishuSyncConfigurationsOut")
DirectoryBatchesOut = list_output(DirectoryBatchOut, name="CliFeishuDirectoryBatchesOut")


# ---------------------------------------------------------------------------
# Operation Specifications (47 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "integration.feishu.hr-approval-definitions",
        "integration:feishu:read",
        EmptyInput,
        HRApprovalDefinitions,
        f"GET {_PREFIX}hr-approval-definitions",
        domain="integration",
        group="integration",
        title_zh="读取飞书人事审批定义列表",
    ),
    read_spec(
        "integration.feishu.configs.list",
        "integration:feishu:read",
        EmptyInput,
        SyncConfigurationsOut,
        f"GET {_PREFIX}configs",
        domain="integration",
        group="integration",
        title_zh="查询飞书同步配置列表",
    ),
    read_spec(
        "integration.feishu.mappings.list",
        "integration:feishu:read",
        ConfigMappingListInput,
        paged_output(MappingPage),
        f"GET {_PREFIX}configs/{{config_id}}/mappings/{{kind}}",
        domain="integration",
        group="integration",
        title_zh="查询飞书组织/岗位/人员映射",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.approval-mappings.list",
        "integration:feishu:read",
        ConfigApprovalMappingListInput,
        paged_output(MappingPage),
        f"GET {_PREFIX}configs/{{config_id}}/approval-mappings/{{kind}}",
        domain="integration",
        group="integration",
        title_zh="查询飞书审批目标映射",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.directory.batches.list",
        "integration:feishu:directory:read",
        SyncBatchQuery,
        DirectoryBatchesOut,
        f"GET {_PREFIX}directory/batches",
        domain="integration",
        group="integration",
        title_zh="查询飞书通讯录同步批次列表",
        pagination_mode="none",
    ),
    read_spec(
        "integration.feishu.directory.batches.get",
        "integration:feishu:directory:read",
        BatchIdInput,
        DirectoryBatchOut,
        f"GET {_PREFIX}directory/batches/{{batch_id}}",
        domain="integration",
        group="integration",
        title_zh="查看飞书通讯录同步批次详情",
    ),
    read_spec(
        "integration.feishu.directory.items.list",
        "integration:feishu:directory:read",
        DirectoryItemsListCliInput,
        paged_output(SyncItemPage),
        f"GET {_PREFIX}directory/batches/{{batch_id}}/items",
        domain="integration",
        group="integration",
        title_zh="查询飞书通讯录批次同步明细",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.directory.batches.preflight",
        "integration:feishu:directory:read",
        DirectoryPreflightCliInput,
        DirectoryPreflightOut,
        f"POST {_PREFIX}directory/batches/{{batch_id}}/preflight",
        domain="integration",
        group="integration",
        title_zh="执行飞书通讯录导入预检",
    ),
    read_spec(
        "integration.feishu.directory.accounts.preview",
        "integration:feishu:directory:read",
        DirectoryAccountsPreviewCliInput,
        DirectoryAccountPreviewOut,
        f"POST {_PREFIX}directory/batches/{{batch_id}}/accounts/preview",
        domain="integration",
        group="integration",
        title_zh="预览通讯录批次开通账号范围",
    ),
    read_spec(
        "integration.feishu.person-links.people",
        "integration:feishu:person-link:read",
        PersonLinkPeopleQuery,
        paged_output(PersonLinkPeopleOut),
        f"GET {_PREFIX}person-links/people",
        domain="integration",
        group="integration",
        title_zh="查询人员飞书身份关联状态列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.person-links.person.get",
        "integration:feishu:person-link:read",
        PersonIdInput,
        PersonLinkPersonOut,
        f"GET {_PREFIX}person-links/people/{{person_id}}",
        domain="integration",
        group="integration",
        title_zh="查看单人飞书身份关联详情",
    ),
    read_spec(
        "integration.feishu.person-links.person.history",
        "integration:feishu:person-link:read",
        PersonLinkHistoryCliInput,
        paged_output(PersonLinkHistoryOut),
        f"GET {_PREFIX}person-links/people/{{person_id}}/history",
        domain="integration",
        group="integration",
        title_zh="查询单人飞书身份关联历史",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.person-links.preview.get",
        "integration:feishu:person-link:read",
        BatchIdInput,
        PersonLinkBatchOut,
        f"GET {_PREFIX}person-links/previews/{{batch_id}}",
        domain="integration",
        group="integration",
        title_zh="查看飞书身份关联预览批次状态",
    ),
    read_spec(
        "integration.feishu.person-links.preview.items",
        "integration:feishu:person-link:read",
        PersonLinkPreviewItemsCliInput,
        paged_output(PersonLinkItemsOut),
        f"GET {_PREFIX}person-links/previews/{{batch_id}}/items",
        domain="integration",
        group="integration",
        title_zh="查询飞书身份关联预览明细",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.approvals.list",
        "integration:feishu:approval:read",
        ApprovalDisplayQuery,
        paged_output(ApprovalDisplayPage),
        f"GET {_PREFIX}approvals",
        domain="integration",
        group="integration",
        title_zh="查询飞书人事审批展示列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.approvals.get",
        "integration:feishu:approval:read",
        InstanceCodeInput,
        ApprovalDisplayDetail,
        f"GET {_PREFIX}approvals/{{instance_code}}",
        domain="integration",
        group="integration",
        title_zh="查看飞书人事审批详情",
    ),
    download_spec(
        "integration.feishu.approvals.attachment.download",
        "integration:feishu:approval:read",
        ApprovalAttachmentInput,
        ApprovalAttachmentDownloadOut,
        f"GET {_PREFIX}approvals/{{instance_code}}/attachments/{{attachment_index}}",
        domain="integration",
        group="integration",
        title_zh="查看或下载飞书薪资变动审批证明材料附件",
        max_bytes=20_000_000,
    ),
    read_spec(
        "integration.feishu.approval-execution.configs.list",
        "integration:feishu:approval:read",
        EmptyInput,
        ApprovalExecutionConfigurationPage,
        f"GET {_PREFIX}approval-execution/configurations",
        domain="integration",
        group="integration",
        title_zh="查询飞书人事审批执行配置",
    ),
    read_spec(
        "integration.feishu.approval-execution.jobs.list",
        "integration:feishu:approval:read",
        ApprovalExecJobsCliInput,
        paged_output(ApprovalExecutionJobPage),
        f"GET {_PREFIX}approval-execution/configurations/{{config_id}}/jobs",
        domain="integration",
        group="integration",
        title_zh="查询飞书审批执行任务列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.approval-execution.preflight",
        "integration:feishu:approval:read",
        ExecutionPreflightInput,
        ApprovalExecutionPreflight,
        f"GET {_PREFIX}approval-execution/configurations/{{config_id}}/preflight",
        domain="integration",
        group="integration",
        title_zh="执行飞书审批自动执行预检",
    ),
    read_spec(
        "integration.feishu.approval-execution.targets.list",
        "integration:feishu:approval:read",
        ApprovalExecTargetsCliInput,
        paged_output(ApprovalExecutionTargetPage),
        f"GET {_PREFIX}approval-execution/configurations/{{config_id}}/targets/{{kind}}",
        domain="integration",
        group="integration",
        title_zh="查询飞书审批执行目标映射对象",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.outing-approvals.list",
        "integration:feishu:outing:read",
        OutingQueryCliInput,
        paged_output(OutingPage),
        f"GET {_PREFIX}outing-approvals",
        domain="integration",
        group="integration",
        title_zh="查询飞书外出审批记录列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.feishu.outing-approvals.get",
        "integration:feishu:outing:read",
        RecordIdInput,
        OutingDetail,
        f"GET {_PREFIX}outing-approvals/{{record_id}}",
        domain="integration",
        group="integration",
        title_zh="查看飞书外出审批详情",
    ),
    read_spec(
        "integration.feishu.outing-approvals.requests.list",
        "integration:feishu:outing:read",
        EmptyInput,
        OutingTestRequests,
        f"GET {_PREFIX}outing-approvals/requests",
        domain="integration",
        group="integration",
        title_zh="查询正式外出审批申请记录",
    ),
    read_spec(
        "integration.feishu.outing-approvals.requests.preview",
        "integration:feishu:outing:read",
        OfficialOutingDraftCliInput,
        OfficialOutingPreview,
        f"POST {_PREFIX}outing-approvals/requests/preview",
        domain="integration",
        group="integration",
        title_zh="预览正式外出审批流与节点",
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "integration.feishu.directory.batches.create",
        "integration:feishu:directory:write",
        DirectoryPreviewInput,
        DirectoryBatchOut,
        f"POST {_PREFIX}directory/batches",
        domain="integration",
        group="integration",
        title_zh="发起飞书通讯录同步预览批次",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.directory.items.decide",
        "integration:feishu:directory:write",
        DirectoryItemDecisionCliInput,
        DirectoryDecisionOut,
        f"PATCH {_PREFIX}directory/batches/{{batch_id}}/items/{{item_id}}/decision",
        domain="integration",
        group="integration",
        title_zh="裁决通讯录批次单条人员明细",
    ),
    write_spec(
        "integration.feishu.directory.departments.resolve",
        "integration:feishu:directory:write",
        DirectoryDepartmentResolveCliInput,
        DirectoryBatchOut,
        f"PATCH {_PREFIX}directory/batches/{{batch_id}}/departments/{{external_id}}",
        domain="integration",
        group="integration",
        title_zh="处理通讯录批次部门映射",
    ),
    write_spec(
        "integration.feishu.directory.batches.cancel",
        "integration:feishu:directory:write",
        DirectoryCancelCliInput,
        DirectoryBatchOut,
        f"POST {_PREFIX}directory/batches/{{batch_id}}/cancel",
        domain="integration",
        group="integration",
        title_zh="撤销飞书通讯录同步批次",
    ),
    write_spec(
        "integration.feishu.person-links.preview.create",
        "integration:feishu:person-link:write",
        PersonLinkPreviewInput,
        PersonLinkBatchOut,
        f"POST {_PREFIX}person-links/previews",
        domain="integration",
        group="integration",
        title_zh="发起飞书人员身份关联预览（异步）",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.approvals.sync",
        "integration:feishu:approval:write",
        EmptyInput,
        ApprovalSyncResult,
        f"POST {_PREFIX}approvals/sync",
        domain="integration",
        group="integration",
        title_zh="同步拉取飞书人事审批记录",
    ),
    write_spec(
        "integration.feishu.approvals.rematch",
        "integration:feishu:approval:write",
        InstanceCodeInput,
        ApprovalDisplayDetail,
        f"POST {_PREFIX}approvals/{{instance_code}}/rematch",
        domain="integration",
        group="integration",
        title_zh="重读并重新匹配单条飞书人事审批人员",
    ),
    write_spec(
        "integration.feishu.outing-approvals.sync",
        "integration:feishu:outing:write",
        EmptyInput,
        OutingSyncResult,
        f"POST {_PREFIX}outing-approvals/sync",
        domain="integration",
        group="integration",
        title_zh="同步拉取飞书外出审批记录",
    ),
    write_spec(
        "integration.feishu.outing-approvals.retry-read",
        "integration:feishu:outing:write",
        RecordIdInput,
        ReadRequestAccepted,
        f"POST {_PREFIX}outing-approvals/{{record_id}}/retry-read",
        domain="integration",
        group="integration",
        title_zh="重试读取单条外出审批详情",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.outing-approvals.rematch",
        "integration:feishu:outing:write",
        RecordIdInput,
        OutingDetail,
        f"POST {_PREFIX}outing-approvals/{{record_id}}/rematch",
        domain="integration",
        group="integration",
        title_zh="重新匹配单条外出审批人员",
    ),
    write_spec(
        "integration.feishu.outing-approvals.requests.refresh",
        "integration:feishu:outing:write",
        OutingRequestIdInput,
        OutingTestRequest,
        f"POST {_PREFIX}outing-approvals/requests/{{request_id}}/refresh",
        domain="integration",
        group="integration",
        title_zh="刷新正式外出审批申请状态",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "integration.feishu.approval-execution.retry",
        "integration:feishu:approval:write",
        ApprovalExecRetryCliInput,
        ApprovalExecutionRetryResult,
        f"POST {_PREFIX}approval-execution/instances/{{instance_code}}/retry",
        domain="integration",
        group="integration",
        title_zh="重试飞书人事审批执行实例",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.mappings.person.save",
        "integration:feishu:manage",
        PersonMappingSaveCliInput,
        MappingOut,
        f"PUT {_PREFIX}configs/{{config_id}}/mappings/persons/{{person_id}}",
        domain="integration",
        group="integration",
        title_zh="保存飞书人员映射",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.mappings.department.save",
        "integration:feishu:manage",
        DepartmentMappingSaveCliInput,
        MappingOut,
        f"PUT {_PREFIX}configs/{{config_id}}/mappings/departments/{{department_id}}",
        domain="integration",
        group="integration",
        title_zh="保存飞书部门映射",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.mappings.position.save",
        "integration:feishu:manage",
        PositionMappingSaveCliInput,
        MappingOut,
        f"PUT {_PREFIX}configs/{{config_id}}/mappings/positions/{{position_id}}",
        domain="integration",
        group="integration",
        title_zh="保存飞书岗位映射",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.approval-mappings.save",
        "integration:feishu:manage",
        ApprovalMappingSaveCliInput,
        MappingOut,
        f"PUT {_PREFIX}configs/{{config_id}}/approval-mappings/{{kind}}",
        domain="integration",
        group="integration",
        title_zh="保存飞书审批目标映射",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.directory.batches.confirm",
        "integration:feishu:directory:confirm",
        DirectoryConfirmCliInput,
        DirectoryBatchOut,
        f"POST {_PREFIX}directory/batches/{{batch_id}}/confirm",
        domain="integration",
        group="integration",
        title_zh="确认落库飞书通讯录同步批次",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.directory.accounts.confirm",
        "integration:feishu:directory:confirm",
        DirectoryAccountsConfirmCliInput,
        DirectoryAccountConfirmOut,
        f"POST {_PREFIX}directory/batches/{{batch_id}}/accounts",
        domain="integration",
        group="integration",
        title_zh="确认按通讯录批次开通企业登录账号",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.person-links.preview.confirm",
        "integration:feishu:person-link:confirm",
        PersonLinkConfirmCliInput,
        PersonLinkBatchOut,
        f"POST {_PREFIX}person-links/previews/{{batch_id}}/confirm",
        domain="integration",
        group="integration",
        title_zh="确认执行飞书人员身份关联批次（异步）",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.approvals.attendance-backfill",
        "integration:feishu:approval:manage",
        AttendanceApprovalBackfillIn,
        AttendanceApprovalBackfillOut,
        f"POST {_PREFIX}approvals/attendance-history/backfill",
        domain="integration",
        group="integration",
        title_zh="批量回填历史飞书考勤审批记录",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.feishu.approval-execution.configs.save",
        "integration:feishu:approval:manage",
        ApprovalExecSaveCliInput,
        ApprovalExecutionConfiguration,
        f"PUT {_PREFIX}approval-execution/configurations/{{config_id}}",
        domain="integration",
        group="integration",
        title_zh="保存飞书人事审批自动执行策略",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.feishu.outing-approvals.requests.submit",
        "integration:feishu:outing:submit",
        OfficialOutingSubmitCliInput,
        OutingTestRequest,
        f"POST {_PREFIX}outing-approvals/requests",
        domain="integration",
        group="integration",
        title_zh="提交正式飞书外出审批申请",
        confirmation_mode="session",
        async_mode="job",
    ),
)

_DISABLED_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "integration.feishu.directory.items.legacy-resolve",
        ("integration", "feishu", "directory", "items", "legacy-resolve"),
        "integration:feishu:directory:write",
        DirectoryLegacyItemResolveCliInput,
        DirectoryBatchOut,
        f"PATCH {_PREFIX}directory/batches/{{batch_id}}/items/{{open_id}}",
        domain="integration",
        group="integration",
        title_zh="旧按 open_id 裁决通讯录明细（已永久停用）",
        risk="write",
        availability="not_enabled",
        reason_code="DEPRECATED_PROTOCOL",
        reason=(
            "旧按 open_id 裁决协议已永久停用。先查通讯录预览批次及其明细，按 item_id、"
            "批次版本、明细版本和 preview_digest 办理；不能按 open_id 自动匹配人员。"
        ),
        replacement_commands=(
            "integration.feishu.directory.batches.get",
            "integration.feishu.directory.items.list",
            "integration.feishu.directory.items.decide",
        ),
    ),
    OperationSpec(
        "integration.feishu.outing-approvals.preview",
        ("integration", "feishu", "outing-approvals", "preview"),
        "integration:feishu:outing:read",
        OutingDraftCliInput,
        OutingPreview,
        f"POST {_PREFIX}outing-approvals/preview",
        domain="integration",
        group="integration",
        title_zh="预览本地外出审批表单（仅本地模拟调试）",
        risk="read",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason=(
            "该命令仅用于本地模拟测试环境，"
            "生产 CLI 请使用 integration feishu outing-approvals requests preview"
        ),
    ),
    OperationSpec(
        "integration.feishu.outing-approvals.local-submissions.create",
        ("integration", "feishu", "outing-approvals", "local-submissions", "create"),
        "integration:feishu:outing:write",
        OutingSubmitCliInput,
        OutingReceipt,
        f"POST {_PREFIX}outing-approvals/local-submissions",
        domain="integration",
        group="integration",
        title_zh="提交本地外出审批记录（仅本地模拟调试）",
        risk="write",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason=(
            "该命令仅用于本地模拟测试环境，"
            "生产 CLI 请使用 integration feishu outing-approvals requests submit"
        ),
    ),
)

SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS + _DISABLED_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in SPECS}
COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "integration.feishu.hr-approval-definitions":
        return services.hr_approval_definitions(actor)
    if command_id == "integration.feishu.configs.list":
        return {"items": services.directory_configs(actor)}
    if command_id == "integration.feishu.mappings.list":
        return with_pagination(
            services.directory_mappings(
                actor,
                params["config_id"],
                params["kind"],
                limit=params.get("limit", 20),
                offset=params.get("offset", 0),
                q=params.get("q", ""),
            ),
            params,
        )
    if command_id == "integration.feishu.approval-mappings.list":
        body = {k: v for k, v in params.items() if k not in {"config_id", "kind"}}
        return with_pagination(
            services.approval_target_mappings(actor, params["config_id"], params["kind"], **body),
            params,
        )
    if command_id == "integration.feishu.directory.batches.list":
        items = services.recent_directory_batches(
            actor,
            limit=params.get("limit", 20),
            offset=params.get("offset", 0),
            q=params.get("q", ""),
            status=params.get("status"),
            created_from=params.get("created_from"),
            created_to=params.get("created_to"),
        )
        return {"items": items}
    if command_id == "integration.feishu.directory.batches.get":
        return services.directory_batch(actor, params["batch_id"])
    if command_id == "integration.feishu.directory.items.list":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        return with_pagination(services.directory_items(actor, params["batch_id"], **body), params)
    if command_id == "integration.feishu.directory.batches.preflight":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        return services.preflight_directory_import(actor, params["batch_id"], body)
    if command_id == "integration.feishu.directory.accounts.preview":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        return services.preview_directory_accounts(actor, params["batch_id"], body)
    if command_id == "integration.feishu.person-links.people":
        return with_pagination(services.person_link_people(actor, **params), params)
    if command_id == "integration.feishu.person-links.person.get":
        return services.person_link_status(actor, params["person_id"])
    if command_id == "integration.feishu.person-links.person.history":
        body = {k: v for k, v in params.items() if k != "person_id"}
        return with_pagination(
            services.person_link_history(actor, params["person_id"], **body), params
        )
    if command_id == "integration.feishu.person-links.preview.get":
        return services.person_link_preview_detail(actor, params["batch_id"])
    if command_id == "integration.feishu.person-links.preview.items":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        return with_pagination(
            services.person_link_preview_items(actor, params["batch_id"], **body), params
        )
    if command_id == "integration.feishu.approvals.list":
        return with_pagination(services.approval_display_page(actor, **params), params)
    if command_id == "integration.feishu.approvals.get":
        return services.approval_display_detail(actor, params["instance_code"])
    if command_id == "integration.feishu.approval-execution.configs.list":
        return services.approval_execution_configurations(actor)
    if command_id == "integration.feishu.approval-execution.jobs.list":
        body = {k: v for k, v in params.items() if k != "config_id"}
        return with_pagination(
            services.approval_execution_jobs(actor, params["config_id"], **body), params
        )
    if command_id == "integration.feishu.approval-execution.preflight":
        return services.approval_execution_preflight(
            actor, params["config_id"], enabled_types=params.get("enabled_types")
        )
    if command_id == "integration.feishu.approval-execution.targets.list":
        body = {k: v for k, v in params.items() if k not in {"config_id", "kind"}}
        return with_pagination(
            services.approval_execution_targets(actor, params["config_id"], params["kind"], **body),
            params,
        )
    if command_id == "integration.feishu.outing-approvals.list":
        return with_pagination(services.outing_page(actor, **params), params)
    if command_id == "integration.feishu.outing-approvals.get":
        return services.outing_detail(actor, params["record_id"])
    if command_id == "integration.feishu.outing-approvals.preview":
        return services.preview_outing(actor, params)
    if command_id == "integration.feishu.outing-approvals.requests.list":
        return services.outing_test_requests(actor, official=True)
    if command_id == "integration.feishu.outing-approvals.requests.preview":
        return services.preview_outing_test(actor, params, official=True)
    raise ValueError(f"Unknown integration feishu read: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "integration.feishu.directory.batches.create":
        batch = services.request_directory_preview(actor, params)
        out = services.directory_batch(actor, batch.pk)
        return {"batch_id": batch.pk}, out
    if command_id == "integration.feishu.directory.items.decide":
        body = {k: v for k, v in params.items() if k not in {"batch_id", "item_id"}}
        out = services.resolve_directory_sync_item(
            actor, params["batch_id"], params["item_id"], body
        )
        return {"batch_id": params["batch_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.directory.departments.resolve":
        out = services.resolve_directory_department(
            actor,
            params["batch_id"],
            params["external_id"],
            action=params["action"],
            organization_id=params.get("organization_id"),
        )
        return {"batch_id": params["batch_id"]}, out
    if command_id == "integration.feishu.directory.batches.cancel":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        batch = services.cancel_directory_import(actor, params["batch_id"], body)
        out = services.directory_batch(actor, batch.pk)
        return {"batch_id": batch.pk}, out
    if command_id == "integration.feishu.person-links.preview.create":
        out = services.create_person_link_preview(actor, **params)
        bid = out["id"] if isinstance(out, dict) else out.id
        return {"batch_id": bid}, out
    if command_id == "integration.feishu.approvals.sync":
        out = services.sync_hr_approvals(actor)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.approvals.rematch":
        out = services.rematch_approval_display(actor, params["instance_code"])
        return {"instance_code": params["instance_code"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.outing-approvals.sync":
        out = services.sync_outing_approvals(actor)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.outing-approvals.retry-read":
        out = services.retry_outing_read(actor, params["record_id"])
        return {"record_id": params["record_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.outing-approvals.rematch":
        out = services.rematch_outing_approval(actor, params["record_id"])
        return {"record_id": params["record_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.outing-approvals.requests.refresh":
        out = services.refresh_outing_test(actor, params["request_id"], official=True)
        return {"snapshot": to_json_safe(out)}, out
    raise ValueError(f"Unknown integration feishu write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {
        "integration.feishu.directory.batches.create",
        "integration.feishu.directory.departments.resolve",
        "integration.feishu.directory.batches.cancel",
    }:
        return services.directory_batch(actor, reference["batch_id"])
    if command_id == "integration.feishu.directory.items.decide":
        services.directory_batch(actor, reference["batch_id"])
        return reference["snapshot"]
    if command_id == "integration.feishu.person-links.preview.create":
        return services.person_link_preview_detail(actor, reference["batch_id"])
    if command_id == "integration.feishu.approvals.sync":
        services.approval_display_page(actor, limit=1)
        return reference["snapshot"]
    if command_id == "integration.feishu.approvals.rematch":
        return services.approval_display_detail(actor, reference["instance_code"])
    if command_id in {
        "integration.feishu.outing-approvals.sync",
        "integration.feishu.outing-approvals.requests.refresh",
    }:
        services.outing_page(actor, offset=0, limit=1)
        return reference["snapshot"]
    if command_id == "integration.feishu.outing-approvals.retry-read":
        services.outing_detail(actor, reference["record_id"])
        return reference["snapshot"]
    if command_id == "integration.feishu.outing-approvals.rematch":
        return services.outing_detail(actor, reference["record_id"])
    raise ValueError(f"Unknown integration feishu write result: {command_id}")


def handle_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .use_cases.outing_pilot import _submission_context

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "integration.feishu.approval-execution.retry":
        services.approval_execution_configurations(actor)
        code = params["instance_code"]
        impact = {
            "command_id": command_id,
            "instance_code": code,
            "reason": params.get("reason", ""),
        }
        return build_sensitive_preview(
            params,
            summary=f"重试飞书人事审批自动执行实例 {code}",
            impact=impact,
            target_type="approval_execution_instance",
            target_id=code,
            bindings={"instance_code": code},
        )
    if command_id in {
        "integration.feishu.mappings.person.save",
        "integration.feishu.mappings.department.save",
        "integration.feishu.mappings.position.save",
        "integration.feishu.approval-mappings.save",
    }:
        services.directory_configs(actor)
        impact = {
            "command_id": command_id,
            "config_id": params["config_id"],
            "target_id": params.get("person_id")
            or params.get("department_id")
            or params.get("position_id")
            or params.get("kind"),
        }
        return build_sensitive_preview(
            params,
            summary=f"保存飞书配置 #{params['config_id']} 映射关系",
            impact=impact,
            target_type="feishu_mapping",
            target_id=str(params["config_id"]),
            bindings={"config_id": params["config_id"]},
        )
    if command_id in {
        "integration.feishu.directory.batches.confirm",
        "integration.feishu.directory.accounts.confirm",
    }:
        bid = params["batch_id"]
        batch = services.directory_batch(actor, bid)
        batch_version = (
            batch.get("version") if isinstance(batch, dict) else getattr(batch, "version", None)
        )
        batch_status = (
            batch.get("status") if isinstance(batch, dict) else getattr(batch, "status", None)
        )
        impact = {
            "command_id": command_id,
            "batch_id": bid,
            "expected_version": params.get("expected_version"),
            "person_count": len(params.get("person_ids", [])),
        }
        summary = (
            f"确认落库飞书通讯录批次 #{bid}"
            if command_id.endswith(".batches.confirm")
            else f"确认按通讯录批次 #{bid} 批量开通企业登录账号"
        )
        return build_sensitive_preview(
            params,
            summary=summary,
            impact=impact,
            target_type="directory_batch",
            target_id=str(bid),
            bindings={"batch_id": bid, "version": batch_version, "status": batch_status},
        )
    if command_id == "integration.feishu.person-links.preview.confirm":
        bid = params["batch_id"]
        batch = services.person_link_preview_detail(actor, bid)
        batch_version = (
            batch.get("version") if isinstance(batch, dict) else getattr(batch, "version", None)
        )
        batch_status = (
            batch.get("status") if isinstance(batch, dict) else getattr(batch, "status", None)
        )
        impact = {
            "command_id": command_id,
            "batch_id": bid,
            "version": params["version"],
            "item_count": len(params.get("item_ids", [])),
        }
        return build_sensitive_preview(
            params,
            summary=f"确认生效飞书人员身份关联批次 #{bid}",
            impact=impact,
            target_type="person_link_batch",
            target_id=str(bid),
            bindings={"batch_id": bid, "version": batch_version, "status": batch_status},
        )
    if command_id == "integration.feishu.approvals.attendance-backfill":
        services.approval_display_page(actor, limit=1)
        impact = {
            "command_id": command_id,
            "start_date": str(params["start_date"]),
            "through_date": str(params["through_date"]),
        }
        return build_sensitive_preview(
            params,
            summary=f"回填 {params['start_date']} 至 {params['through_date']} 考勤审批历史",
            impact=impact,
            target_type="attendance_approval_backfill",
            target_id=f"{params['start_date']}:{params['through_date']}",
            bindings={
                "start_date": str(params["start_date"]),
                "through_date": str(params["through_date"]),
            },
        )
    if command_id == "integration.feishu.approval-execution.configs.save":
        services.approval_execution_configurations(actor)
        cid = params["config_id"]
        impact = {
            "command_id": command_id,
            "config_id": cid,
            "enabled": params["enabled"],
            "enabled_types": params.get("enabled_types", []),
        }
        return build_sensitive_preview(
            params,
            summary=f"保存飞书人事审批自动执行策略 #{cid}",
            impact=impact,
            target_type="approval_execution_config",
            target_id=str(cid),
            bindings={"config_id": cid},
        )
    if command_id == "integration.feishu.outing-approvals.requests.submit":
        context = _submission_context(actor, official=True)
        impact = {
            "command_id": command_id,
            "outing_type": params["outing_type"],
            "start_at": str(params["start_at"]),
            "end_at": str(params["end_at"]),
        }
        return build_sensitive_preview(
            params,
            summary="提交正式飞书外出审批申请",
            impact=impact,
            target_type="official_outing_request",
            target_id=str(params["request_id"]),
            bindings={
                "request_id": str(params["request_id"]),
                "context_hash": context[-1],
            },
        )
    raise ValueError(f"Unknown integration feishu sensitive preview: {command_id}")


def handle_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    return handle_sensitive_preview(actor, command_id, params, lock=False)


def handle_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "integration.feishu.approval-execution.retry":
        body = {k: v for k, v in params.items() if k != "instance_code"}
        out = services.retry_approval_execution(actor, params["instance_code"], body)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.mappings.person.save":
        body = {k: v for k, v in params.items() if k not in {"config_id", "person_id"}}
        out = services.save_directory_mapping(
            actor, params["config_id"], "persons", params["person_id"], body
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.mappings.department.save":
        body = {k: v for k, v in params.items() if k not in {"config_id", "department_id"}}
        out = services.save_directory_mapping(
            actor, params["config_id"], "departments", params["department_id"], body
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.mappings.position.save":
        body = {k: v for k, v in params.items() if k not in {"config_id", "position_id"}}
        out = services.save_directory_mapping(
            actor, params["config_id"], "positions", params["position_id"], body
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.approval-mappings.save":
        body = {k: v for k, v in params.items() if k not in {"config_id", "kind"}}
        out = services.save_approval_target_mapping(
            actor, params["config_id"], params["kind"], body
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.directory.batches.confirm":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        batch = services.confirm_directory_import(actor, params["batch_id"], body)
        out = services.directory_batch(actor, batch.pk)
        return {"batch_id": batch.pk}, out
    if command_id == "integration.feishu.directory.accounts.confirm":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        out = services.provision_directory_accounts(actor, params["batch_id"], body)
        return {"batch_id": params["batch_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.person-links.preview.confirm":
        body = {k: v for k, v in params.items() if k != "batch_id"}
        out = services.confirm_person_link_preview(actor, params["batch_id"], **body)
        return {"batch_id": params["batch_id"]}, out
    if command_id == "integration.feishu.approvals.attendance-backfill":
        out = services.backfill_attendance_approval_history(
            actor, start_date=params["start_date"], through_date=params["through_date"]
        )
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.approval-execution.configs.save":
        body = {k: v for k, v in params.items() if k != "config_id"}
        out = services.save_approval_execution_configuration(actor, params["config_id"], body)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.feishu.outing-approvals.requests.submit":
        out = services.start_outing_test(actor, params, official=True)
        return {"snapshot": to_json_safe(out)}, out
    raise ValueError(f"Unknown integration feishu sensitive execute: {command_id}")


def handle_sensitive_result(actor, command_id: str, reference: dict):
    from django.core.exceptions import PermissionDenied

    from . import services
    from .use_cases.outing_pilot import _context

    if command_id == "integration.feishu.approval-execution.retry":
        services.approval_execution_configurations(actor)
        return reference["snapshot"]
    if command_id in {
        "integration.feishu.mappings.person.save",
        "integration.feishu.mappings.department.save",
        "integration.feishu.mappings.position.save",
        "integration.feishu.approval-mappings.save",
    }:
        services.directory_configs(actor)
        return reference["snapshot"]
    if command_id == "integration.feishu.directory.batches.confirm":
        return services.directory_batch(actor, reference["batch_id"])
    if command_id == "integration.feishu.directory.accounts.confirm":
        services.directory_batch(actor, reference["batch_id"])
        return reference["snapshot"]
    if command_id == "integration.feishu.person-links.preview.confirm":
        return services.person_link_preview_detail(actor, reference["batch_id"])
    if command_id == "integration.feishu.approvals.attendance-backfill":
        services.approval_display_page(actor, limit=1)
        return reference["snapshot"]
    if command_id == "integration.feishu.approval-execution.configs.save":
        services.approval_execution_configurations(actor)
        return reference["snapshot"]
    if command_id == "integration.feishu.outing-approvals.requests.submit":
        if _context(actor, official=True) is None:
            raise PermissionDenied
        return reference["snapshot"]
    raise ValueError(f"Unknown integration feishu sensitive result: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "integration.feishu.approvals.attachment.download":
        return services.approval_display_attachment(
            actor,
            params["instance_code"],
            params["attachment_index"],
            preview=params.get("preview", False),
        )
    raise ValueError(f"Unknown integration feishu download: {command_id}")
