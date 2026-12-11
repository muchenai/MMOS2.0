"""Phase 5 CLI adapter: runtime status, files, contracts, candidate sync, finance & incentives."""

from __future__ import annotations

from uuid import UUID

from ninja import Schema
from ninja.errors import HttpError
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

from .candidate_sync_api import (
    CandidateJobDetail,
    CandidateJobInput,
    CandidateJobPage,
    CandidateJobReceipt,
    CandidateJobRequestKey,
    CandidateJobsQuery,
    CandidateSyncPreviewInput,
    CandidateSyncPreviewPage,
)
from .contract_api import (
    ContractCapabilities,
    ContractCompany,
    ContractConfigInput,
    ContractHistorySourcePage,
    ContractJob,
    ContractJobPage,
    ContractPageQuery,
    ContractPreflight,
    ContractQueued,
    ContractRetryOptionPage,
    ContractSourceConfigurationPage,
    ContractSourceDeleteInput,
    ContractSourceInput,
    ContractSourceOptionPage,
    ContractSyncRequest,
)
from .dto.cli_files import CLI_PROJECT_FILE_PURPOSES, CliProjectFileId
from .dto.file_preview import FilePreviewInfo
from .dto.finance_approval_records import (
    FinanceApprovalDetailOut,
    FinanceApprovalPage,
    FinanceApprovalPaymentSummary,
    FinanceApprovalQuery,
    FinanceApprovalReadJobOut,
    FinanceApprovalRetryInput,
    FinanceApprovalSummaryQuery,
)
from .dto.project_groups import (
    GroupConfigurationInput,
    GroupConfigurationOptions,
    GroupConfigurationOut,
    ProjectGroupResult,
)
from .dto.runtime_status import SystemRuntimeStatus
from .project_incentive_api import (
    ProjectIncentiveBackfillInput,
    ProjectIncentiveBackfillOut,
    ProjectIncentiveJobOut,
    ProjectIncentiveJobPage,
    ProjectIncentiveJobQuery,
    ProjectIncentiveRetryInput,
    ProjectIncentiveSourceInput,
    ProjectIncentiveSourceOptions,
    ProjectIncentiveSourceOut,
    ProjectIncentiveSourceUpdate,
)

_PREFIX = "/api/v1/integrations/"


# ---------------------------------------------------------------------------
# Strict Input & Output Schemas
# ---------------------------------------------------------------------------


class BinaryDownloadOut(Schema):
    downloaded: bool = True


class ContractPresetOut(Schema):
    mapping: dict[str, str]


class FileIdInput(StrictSchema):
    file_id: CliProjectFileId


class ContractSourceIdPageInput(StrictSchema):
    source_id: PositiveId
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class ContractJobIdInput(StrictSchema):
    job_id: UUID


class CandidateJobDetailInput(StrictSchema):
    job_id: UUID
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)


class FinanceRecordIdInput(StrictSchema):
    record_id: PositiveId


class FinanceAttachmentInput(StrictSchema):
    record_id: PositiveId
    attachment_index: int = Field(ge=0)


class ProjectGroupOptionsInput(StrictSchema):
    sync_config_id: PositiveId
    search: str = Field(default="", max_length=200)


class ProjectIdInput(StrictSchema):
    project_id: PositiveId


class BackfillPreviewIdInput(StrictSchema):
    preview_id: PositiveId


class IncentiveAttachmentInput(StrictSchema):
    plan_id: PositiveId
    attachment_id: PositiveId


ContractPageCliInput = strict_input_from("CliContractPageQuery", ContractPageQuery)
ContractSourcePreflightCliInput = strict_input_from(
    "CliContractSourcePreflightInput", ContractSourceInput
)
ContractSourceCreateCliInput = strict_input_from(
    "CliContractSourceCreateInput", ContractSourceInput
)
ContractSourceUpdateCliInput = strict_input_from(
    "CliContractSourceUpdateInput",
    ContractConfigInput,
    extra_fields={"source_id": (PositiveId, ...)},
)
ContractSourceDeleteCliInput = strict_input_from(
    "CliContractSourceDeleteInput",
    ContractSourceDeleteInput,
    extra_fields={"source_id": (PositiveId, ...)},
)
ContractSyncCliInput = strict_input_from(
    "CliContractSyncInput",
    ContractSyncRequest,
    extra_fields={"source_id": (PositiveId, ...)},
)
ContractRetryCliInput = strict_input_from(
    "CliContractRetryInput",
    ContractSyncRequest,
    extra_fields={"job_id": (UUID, ...)},
)
CandidateJobsQueryCliInput = strict_input_from("CliCandidateJobsQuery", CandidateJobsQuery)
CandidateSyncPreviewCliInput = strict_input_from(
    "CliCandidateSyncPreviewInput", CandidateSyncPreviewInput
)
CandidateJobCreateCliInput = strict_input_from("CliCandidateJobInput", CandidateJobInput)
CandidateJobRetryCliInput = strict_input_from(
    "CliCandidateJobRetryInput",
    CandidateJobRequestKey,
    extra_fields={"job_id": (UUID, ...)},
)
FinanceApprovalRetryCliInput = strict_input_from(
    "CliFinanceApprovalRetryInput",
    FinanceApprovalRetryInput,
    extra_fields={"record_id": (PositiveId, ...)},
)
GroupConfigurationUpdateCliInput = strict_input_from(
    "CliGroupConfigurationUpdateInput",
    GroupConfigurationInput,
    extra_fields={"sync_config_id": (PositiveId, ...)},
)
IncentiveJobRetryCliInput = strict_input_from(
    "CliProjectIncentiveJobRetryInput",
    ProjectIncentiveRetryInput,
    extra_fields={"job_id": (PositiveId, ...)},
)
IncentiveBackfillPreviewCliInput = strict_input_from(
    "CliProjectIncentiveBackfillPreviewInput",
    ProjectIncentiveBackfillInput,
    extra_fields={"source_id": (PositiveId, ...)},
)
IncentiveBackfillConfirmCliInput = strict_input_from(
    "CliProjectIncentiveBackfillConfirmInput",
    ProjectIncentiveRetryInput,
    extra_fields={"preview_id": (PositiveId, ...)},
)
IncentiveSourceUpdateCliInput = strict_input_from(
    "CliProjectIncentiveSourceUpdateInput",
    ProjectIncentiveSourceUpdate,
    extra_fields={"source_id": (PositiveId, ...)},
)

ContractCompaniesOut = list_output(ContractCompany, name="CliContractCompaniesOut")
GroupConfigurationsOut = list_output(GroupConfigurationOut, name="CliGroupConfigurationsOut")
IncentiveSourcesOut = list_output(ProjectIncentiveSourceOut, name="CliIncentiveSourcesOut")


# ---------------------------------------------------------------------------
# Operation Specifications (44 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "integration.runtime-status",
        "integration:runtime-status:read",
        EmptyInput,
        SystemRuntimeStatus,
        f"GET {_PREFIX}runtime-status",
        domain="integration",
        group="integration",
        title_zh="查看系统运行时集成状态",
    ),
    read_spec(
        "file.info",
        "file:read",
        FileIdInput,
        FilePreviewInfo,
        f"GET {_PREFIX}files/{{file_id}}/info",
        domain="integration",
        group="file",
        title_zh="查看受控文件元信息",
    ),
    read_spec(
        "integration.contract-source.list",
        "integration:contract-source:read",
        ContractPageCliInput,
        paged_output(ContractSourceConfigurationPage),
        f"GET {_PREFIX}contract-sources",
        domain="integration",
        group="integration",
        title_zh="查询合同同步来源配置列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.contract-source.capabilities",
        "integration:contract-source:read",
        EmptyInput,
        ContractCapabilities,
        f"GET {_PREFIX}contract-sources/capabilities",
        domain="integration",
        group="integration",
        title_zh="查看合同同步当前操作权限",
    ),
    read_spec(
        "integration.contract-source.companies",
        "integration:contract-source:read",
        EmptyInput,
        ContractCompaniesOut,
        f"GET {_PREFIX}contract-sources/companies",
        domain="integration",
        group="integration",
        title_zh="查询合同来源可选公司列表",
    ),
    read_spec(
        "integration.contract-source.preset",
        "integration:contract-source:read",
        EmptyInput,
        ContractPresetOut,
        f"GET {_PREFIX}contract-sources/preset",
        domain="integration",
        group="integration",
        title_zh="读取合同来源默认字段映射预设",
    ),
    read_spec(
        "integration.contract-source.preflight",
        "integration:contract-source:read",
        ContractSourcePreflightCliInput,
        ContractPreflight,
        f"POST {_PREFIX}contract-sources/preflight",
        domain="integration",
        group="integration",
        title_zh="预检合同同步来源字段映射",
    ),
    read_spec(
        "integration.contract-source.sync-options",
        "integration:contract-source:read",
        ContractPageCliInput,
        paged_output(ContractSourceOptionPage),
        f"GET {_PREFIX}contract-sources/sync-options",
        domain="integration",
        group="integration",
        title_zh="查询可执行同步的合同来源选项",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.contract-source.retry-options",
        "integration:contract-source:read",
        ContractPageCliInput,
        paged_output(ContractRetryOptionPage),
        f"GET {_PREFIX}contract-sources/retry-options",
        domain="integration",
        group="integration",
        title_zh="查询可重试合同同步任务选项",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.contract-source.history.sources",
        "integration:contract-source:read",
        ContractPageCliInput,
        paged_output(ContractHistorySourcePage),
        f"GET {_PREFIX}contract-sources/history",
        domain="integration",
        group="integration",
        title_zh="查询合同同步历史来源摘要",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.contract-source.history.list",
        "integration:contract-source:read",
        ContractSourceIdPageInput,
        paged_output(ContractJobPage),
        f"GET {_PREFIX}contract-sources/{{source_id}}/history",
        domain="integration",
        group="integration",
        title_zh="查询指定合同来源同步任务历史",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.contract-source.job.get",
        "integration:contract-source:read",
        ContractJobIdInput,
        ContractJob,
        f"GET {_PREFIX}contract-sources/jobs/{{job_id}}",
        domain="integration",
        group="integration",
        title_zh="查看合同同步任务状态与诊断",
    ),
    read_spec(
        "integration.candidate-sync.list",
        "integration:candidate-sync:read",
        CandidateJobsQueryCliInput,
        CandidateJobPage,
        f"GET {_PREFIX}candidate-sync-jobs",
        domain="integration",
        group="integration",
        title_zh="查询候选人同步任务列表",
    ),
    read_spec(
        "integration.candidate-sync.get",
        "integration:candidate-sync:read",
        CandidateJobDetailInput,
        CandidateJobDetail,
        f"GET {_PREFIX}candidate-sync-jobs/{{job_id}}",
        domain="integration",
        group="integration",
        title_zh="查看候选人同步任务明细",
    ),
    read_spec(
        "integration.candidate-sync.preview",
        "integration:candidate-sync:read",
        CandidateSyncPreviewCliInput,
        CandidateSyncPreviewPage,
        f"POST {_PREFIX}candidate-sync-jobs/preview",
        domain="integration",
        group="integration",
        title_zh="预检待同步候选人范围",
    ),
    read_spec(
        "integration.finance-approval.list",
        "integration:finance-approval:read",
        FinanceApprovalQuery,
        paged_output(FinanceApprovalPage),
        f"GET {_PREFIX}finance-approvals",
        domain="integration",
        group="integration",
        title_zh="查询飞书财务审批记录列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.finance-approval.summary",
        "integration:finance-approval:read",
        FinanceApprovalSummaryQuery,
        FinanceApprovalPaymentSummary,
        f"GET {_PREFIX}finance-approvals/summary",
        domain="integration",
        group="integration",
        title_zh="查看飞书财务审批付款汇总",
    ),
    read_spec(
        "integration.finance-approval.get",
        "integration:finance-approval:read",
        FinanceRecordIdInput,
        FinanceApprovalDetailOut,
        f"GET {_PREFIX}finance-approvals/{{record_id}}",
        domain="integration",
        group="integration",
        title_zh="查看飞书财务审批详情",
    ),
    read_spec(
        "integration.project-group.configs.list",
        "integration:project-group:read",
        EmptyInput,
        GroupConfigurationsOut,
        f"GET {_PREFIX}project-groups/configurations",
        domain="integration",
        group="integration",
        title_zh="查询项目群自动拉群配置列表",
    ),
    read_spec(
        "integration.project-group.configs.options",
        "integration:project-group:read",
        ProjectGroupOptionsInput,
        GroupConfigurationOptions,
        f"GET {_PREFIX}project-groups/configurations/{{sync_config_id}}/options",
        domain="integration",
        group="integration",
        title_zh="查询项目群配置可选人员和部门",
    ),
    read_spec(
        "integration.project-group.project.get",
        "integration:project-group:read",
        ProjectIdInput,
        ProjectGroupResult,
        f"GET {_PREFIX}project-groups/projects/{{project_id}}",
        domain="integration",
        group="integration",
        title_zh="查看指定项目建群结果",
    ),
    read_spec(
        "integration.project-incentive.options",
        "integration:project-incentive:read",
        EmptyInput,
        ProjectIncentiveSourceOptions,
        f"GET {_PREFIX}project-incentives/options",
        domain="integration",
        group="integration",
        title_zh="查询项目激励来源配置选项",
    ),
    read_spec(
        "integration.project-incentive.sources.list",
        "integration:project-incentive:read",
        EmptyInput,
        IncentiveSourcesOut,
        f"GET {_PREFIX}project-incentives/sources",
        domain="integration",
        group="integration",
        title_zh="查询项目激励审批来源列表",
    ),
    read_spec(
        "integration.project-incentive.jobs.list",
        "integration:project-incentive:read",
        ProjectIncentiveJobQuery,
        paged_output(ProjectIncentiveJobPage),
        f"GET {_PREFIX}project-incentives/jobs",
        domain="integration",
        group="integration",
        title_zh="查询项目激励读取任务列表",
        pagination_mode="offset",
    ),
    read_spec(
        "integration.project-incentive.backfill.get",
        "integration:project-incentive:read",
        BackfillPreviewIdInput,
        ProjectIncentiveBackfillOut,
        f"GET {_PREFIX}project-incentives/backfills/{{preview_id}}",
        domain="integration",
        group="integration",
        title_zh="查看项目激励历史回填预览详情",
    ),
    read_spec(
        "integration.project-incentive.attachment.info",
        "integration:project-incentive:read",
        IncentiveAttachmentInput,
        FilePreviewInfo,
        f"GET {_PREFIX}project-incentives/plans/{{plan_id}}/attachments/{{attachment_id}}/info",
        domain="integration",
        group="integration",
        title_zh="查看项目激励附件元信息",
    ),
)

_DOWNLOAD_SPECS: tuple[OperationSpec, ...] = (
    download_spec(
        "file.preview",
        "file:read",
        FileIdInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}files/{{file_id}}/preview",
        domain="integration",
        group="file",
        title_zh="下载受控文件预览流",
        max_bytes=100_000_000,
    ),
    download_spec(
        "integration.finance-approval.attachment.download",
        "integration:finance-approval:attachment:read",
        FinanceAttachmentInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}finance-approvals/{{record_id}}/attachments/{{attachment_index}}",
        domain="integration",
        group="integration",
        title_zh="下载飞书财务审批附件（敏感）",
        max_bytes=50_000_000,
    ),
    download_spec(
        "integration.project-incentive.attachment.download",
        "integration:project-incentive:attachment:read",
        IncentiveAttachmentInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}project-incentives/plans/{{plan_id}}/attachments/{{attachment_id}}",
        domain="integration",
        group="integration",
        title_zh="下载项目激励计划附件（敏感）",
        max_bytes=50_000_000,
    ),
    download_spec(
        "integration.project-incentive.attachment.preview",
        "integration:project-incentive:attachment:read",
        IncentiveAttachmentInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}project-incentives/plans/{{plan_id}}/attachments/{{attachment_id}}/preview",
        domain="integration",
        group="integration",
        title_zh="下载项目激励计划附件预览流（敏感）",
        max_bytes=50_000_000,
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "integration.contract-source.job.retry",
        "integration:contract-source:sync",
        ContractRetryCliInput,
        ContractQueued,
        f"POST {_PREFIX}contract-sources/jobs/{{job_id}}/retry",
        domain="integration",
        group="integration",
        title_zh="重试合同来源同步任务",
        async_mode="job",
    ),
    write_spec(
        "integration.candidate-sync.retry",
        "integration:candidate-sync:write",
        CandidateJobRetryCliInput,
        CandidateJobReceipt,
        f"POST {_PREFIX}candidate-sync-jobs/{{job_id}}/retry",
        domain="integration",
        group="integration",
        title_zh="重试候选人同步任务（异步）",
        async_mode="job",
    ),
    write_spec(
        "integration.finance-approval.retry",
        "integration:finance-approval:write",
        FinanceApprovalRetryCliInput,
        FinanceApprovalReadJobOut,
        f"POST {_PREFIX}finance-approvals/{{record_id}}/retry",
        domain="integration",
        group="integration",
        title_zh="重试飞书财务审批读取任务（异步）",
        async_mode="job",
    ),
    write_spec(
        "integration.project-incentive.jobs.retry",
        "integration:project-incentive:write",
        IncentiveJobRetryCliInput,
        ProjectIncentiveJobOut,
        f"POST {_PREFIX}project-incentives/jobs/{{job_id}}/retry",
        domain="integration",
        group="integration",
        title_zh="重试项目激励读取任务（异步）",
        async_mode="job",
    ),
    write_spec(
        "integration.project-incentive.backfill.preview",
        "integration:project-incentive:write",
        IncentiveBackfillPreviewCliInput,
        ProjectIncentiveBackfillOut,
        f"POST {_PREFIX}project-incentives/sources/{{source_id}}/backfills/preview",
        domain="integration",
        group="integration",
        title_zh="发起项目激励历史回填预览（异步）",
        async_mode="job",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "integration.contract-source.sync",
        "integration:contract-source:sync",
        ContractSyncCliInput,
        ContractQueued,
        f"POST {_PREFIX}contract-sources/{{source_id}}/sync",
        domain="integration",
        group="integration",
        title_zh="触发合同来源异步同步任务",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.candidate-sync.create",
        "integration:candidate-sync:write",
        CandidateJobCreateCliInput,
        CandidateJobReceipt,
        f"POST {_PREFIX}candidate-sync-jobs",
        domain="integration",
        group="integration",
        title_zh="发起候选人同步任务（异步）",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "integration.contract-source.create",
        "integration:contract-source:manage",
        ContractSourceCreateCliInput,
        ContractQueued,
        f"POST {_PREFIX}contract-sources",
        domain="integration",
        group="integration",
        title_zh="创建合同同步来源配置",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.contract-source.update",
        "integration:contract-source:manage",
        ContractSourceUpdateCliInput,
        ContractQueued,
        f"PUT {_PREFIX}contract-sources/{{source_id}}",
        domain="integration",
        group="integration",
        title_zh="修改合同同步来源配置与启停",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.contract-source.delete",
        "integration:contract-source:manage",
        ContractSourceDeleteCliInput,
        ContractQueued,
        f"POST {_PREFIX}contract-sources/{{source_id}}/delete",
        domain="integration",
        group="integration",
        title_zh="删除合同同步来源配置",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.project-group.configs.update",
        "integration:project-group:write",
        GroupConfigurationUpdateCliInput,
        GroupConfigurationOut,
        f"PUT {_PREFIX}project-groups/configurations/{{sync_config_id}}",
        domain="integration",
        group="integration",
        title_zh="修改项目群自动拉群配置",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.project-incentive.sources.create",
        "integration:project-incentive:manage",
        ProjectIncentiveSourceInput,
        ProjectIncentiveSourceOut,
        f"POST {_PREFIX}project-incentives/sources",
        domain="integration",
        group="integration",
        title_zh="新增项目激励审批来源配置",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.project-incentive.sources.update",
        "integration:project-incentive:manage",
        IncentiveSourceUpdateCliInput,
        ProjectIncentiveSourceOut,
        f"PATCH {_PREFIX}project-incentives/sources/{{source_id}}",
        domain="integration",
        group="integration",
        title_zh="修改项目激励审批来源配置",
        confirmation_mode="session",
    ),
    write_spec(
        "integration.project-incentive.backfill.confirm",
        "integration:project-incentive:manage",
        IncentiveBackfillConfirmCliInput,
        ProjectIncentiveBackfillOut,
        f"POST {_PREFIX}project-incentives/backfills/{{preview_id}}/confirm",
        domain="integration",
        group="integration",
        title_zh="确认执行项目激励历史回填（异步）",
        confirmation_mode="session",
        async_mode="job",
    ),
)

SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _DOWNLOAD_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in SPECS}
COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "integration.runtime-status":
        return services.system_runtime_status(actor)
    if command_id == "file.info":
        return services.file_info(
            actor, params["file_id"], allowed_project_purposes=CLI_PROJECT_FILE_PURPOSES
        )
    if command_id == "integration.contract-source.list":
        return with_pagination(services.contract_source_page(actor, "configure", **params), params)
    if command_id == "integration.contract-source.capabilities":
        return services.contract_capabilities(actor)
    if command_id == "integration.contract-source.companies":
        return {"items": services.contract_configuration_companies(actor)}
    if command_id == "integration.contract-source.preset":
        services.authorize_contract(actor, "integration.configure_contract_sources")
        return {"mapping": dict(services.KNOWN_SOURCE_MAPPING)}
    if command_id == "integration.contract-source.preflight":
        try:
            return services.preflight_contract_source(actor, **params)
        except ValueError:
            raise HttpError(422, "来源配置或元数据校验失败") from None
    if command_id == "integration.contract-source.sync-options":
        return with_pagination(services.contract_source_page(actor, "sync", **params), params)
    if command_id == "integration.contract-source.retry-options":
        return with_pagination(services.contract_retry_options_page(actor, **params), params)
    if command_id == "integration.contract-source.history.sources":
        return with_pagination(services.contract_source_page(actor, "history", **params), params)
    if command_id == "integration.contract-source.history.list":
        body = {k: v for k, v in params.items() if k != "source_id"}
        return with_pagination(
            services.contract_sync_jobs_page(actor, params["source_id"], **body), params
        )
    if command_id == "integration.contract-source.job.get":
        return services.get_contract_sync_status(actor, params["job_id"])
    if command_id == "integration.candidate-sync.list":
        return services.candidate_sync_jobs(actor, **params)
    if command_id == "integration.candidate-sync.get":
        return services.candidate_sync_job(
            actor,
            params["job_id"],
            page=params.get("page", 1),
            page_size=params.get("page_size", 20),
        )
    if command_id == "integration.candidate-sync.preview":
        return services.preview_candidate_sync(actor, **params)
    if command_id == "integration.finance-approval.list":
        return with_pagination(services.finance_approval_records(actor, **params), params)
    if command_id == "integration.finance-approval.summary":
        return services.finance_approval_payment_summary(actor, **params)
    if command_id == "integration.finance-approval.get":
        return services.finance_approval_detail(actor, params["record_id"])
    if command_id == "integration.project-group.configs.list":
        return {"items": services.project_group_configurations(actor)}
    if command_id == "integration.project-group.configs.options":
        return services.project_group_configuration_options(
            actor, params["sync_config_id"], search=params.get("search", "")
        )
    if command_id == "integration.project-group.project.get":
        return services.project_group_result(actor, params["project_id"])
    if command_id == "integration.project-incentive.options":
        return services.project_incentive_source_options(actor)
    if command_id == "integration.project-incentive.sources.list":
        return {"items": services.project_incentive_sources(actor)}
    if command_id == "integration.project-incentive.jobs.list":
        return with_pagination(services.project_incentive_jobs(actor, **params), params)
    if command_id == "integration.project-incentive.backfill.get":
        return services.project_incentive_backfill_preview(actor, params["preview_id"])
    if command_id == "integration.project-incentive.attachment.info":
        return services.project_incentive_attachment_info(
            actor, params["plan_id"], params["attachment_id"]
        )
    raise ValueError(f"Unknown integration business read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "file.preview":
        return services.download_file(
            actor,
            params["file_id"],
            preview=True,
            allowed_project_purposes=CLI_PROJECT_FILE_PURPOSES,
        )
    if command_id == "integration.finance-approval.attachment.download":
        return services.finance_approval_attachment(
            actor, params["record_id"], params["attachment_index"]
        )
    if command_id == "integration.project-incentive.attachment.download":
        return services.project_incentive_attachment_download(
            actor, params["plan_id"], params["attachment_id"]
        )
    if command_id == "integration.project-incentive.attachment.preview":
        return services.project_incentive_attachment_download(
            actor, params["plan_id"], params["attachment_id"], preview=True
        )
    raise ValueError(f"Unknown integration business download: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "integration.contract-source.job.retry":
        try:
            job = services.retry_contract_sync(actor, params["job_id"], params["idempotency_key"])
        except ValueError:
            raise HttpError(409, "任务不能重试，请刷新状态") from None
        out = {"id": str(job.pk), "state": job.state}
        return {"job_id": str(job.pk), "snapshot": out}, out
    if command_id == "integration.candidate-sync.retry":
        out = services.retry_candidate_sync(actor, params["job_id"], params["request_key"])
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.finance-approval.retry":
        body = {k: v for k, v in params.items() if k != "record_id"}
        out = services.retry_finance_approval_read(actor, params["record_id"], body)
        return {"record_id": params["record_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "integration.project-incentive.jobs.retry":
        out = services.retry_project_incentive_job(actor, params["job_id"], params["request_id"])
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.project-incentive.backfill.preview":
        out = services.create_project_incentive_backfill_preview(
            actor, params["source_id"], params["start_at"], params["end_at"]
        )
        pid = out["id"] if isinstance(out, dict) else out.id
        return {"preview_id": pid}, out
    raise ValueError(f"Unknown integration business write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "integration.contract-source.job.retry":
        services.get_contract_sync_status(actor, UUID(reference["job_id"]))
        return reference["snapshot"]
    if command_id == "integration.candidate-sync.retry":
        services.candidate_sync_jobs(actor, page=1, page_size=1)
        return reference["snapshot"]
    if command_id == "integration.finance-approval.retry":
        services.finance_approval_detail(actor, reference["record_id"])
        return reference["snapshot"]
    if command_id == "integration.project-incentive.jobs.retry":
        services.project_incentive_jobs(actor, limit=1)
        return reference["snapshot"]
    if command_id == "integration.project-incentive.backfill.preview":
        return services.project_incentive_backfill_preview(actor, reference["preview_id"])
    raise ValueError(f"Unknown integration business write result: {command_id}")


def handle_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "integration.contract-source.sync":
        sid = params["source_id"]
        try:
            binding = services.contract_sync_plan_binding(actor, sid, lock=lock)
        except ValueError:
            raise HttpError(409, "合同来源配置无效，请核对后重新生成计划") from None
        return build_sensitive_preview(
            params,
            summary=f"触发合同来源 #{sid} 异步同步任务",
            impact={
                "command_id": command_id,
                "source_id": sid,
                "mapping_version": binding["mapping_version"],
            },
            target_type="contract_source",
            target_id=str(sid),
            bindings={"source_id": sid, **binding},
        )
    if command_id == "integration.candidate-sync.create":
        services.candidate_sync_jobs(actor, page=1, page_size=1)
        impact = {
            "command_id": command_id,
            "arrival_from": str(params.get("arrival_from", "")),
            "arrival_to": str(params.get("arrival_to", "")),
            "request_key": params.get("request_key"),
        }
        return build_sensitive_preview(
            params,
            summary="发起候选人批量异步同步任务",
            impact=impact,
            target_type="candidate_sync",
            target_id=str(params.get("request_key", "sync")),
            bindings={"request_key": params.get("request_key")},
        )
    if command_id in {
        "integration.contract-source.create",
        "integration.contract-source.update",
        "integration.contract-source.delete",
    }:
        perm = (
            "integration.delete_contract_sources"
            if command_id == "integration.contract-source.delete"
            else "integration.configure_contract_sources"
        )
        services.authorize_contract(actor, perm)
        sid = params.get("source_id", "new")
        impact = {
            "command_id": command_id,
            "source_id": params.get("source_id"),
            "company_id": params.get("company_id"),
            "sync_enabled": params.get("sync_enabled"),
        }
        labels = {
            "integration.contract-source.create": "新增合同同步来源配置",
            "integration.contract-source.update": f"修改合同同步来源 #{sid} 配置",
            "integration.contract-source.delete": f"删除合同同步来源 #{sid} 配置",
        }
        return build_sensitive_preview(
            params,
            summary=labels[command_id],
            impact=impact,
            target_type="contract_source",
            target_id=str(sid),
            bindings={"source_id": params.get("source_id")},
        )
    if command_id == "integration.project-group.configs.update":
        services.project_group_configurations(actor)
        cid = params["sync_config_id"]
        impact = {
            "command_id": command_id,
            "sync_config_id": cid,
            "enabled": params["enabled"],
            "person_count": len(params.get("person_ids", [])),
            "department_count": len(params.get("department_ids", [])),
        }
        return build_sensitive_preview(
            params,
            summary=f"更新飞书项目群拉群配置 #{cid}",
            impact=impact,
            target_type="project_group_config",
            target_id=str(cid),
            bindings={"sync_config_id": cid},
        )
    if command_id in {
        "integration.project-incentive.sources.create",
        "integration.project-incentive.sources.update",
    }:
        services.project_incentive_sources(actor)
        sid = params.get("source_id", "new")
        impact = {
            "command_id": command_id,
            "source_id": params.get("source_id"),
            "company_id": params.get("company_id"),
            "enabled": params.get("enabled"),
        }
        return build_sensitive_preview(
            params,
            summary=f"{'新增' if sid == 'new' else '修改'}项目激励审批来源配置",
            impact=impact,
            target_type="project_incentive_source",
            target_id=str(sid),
            bindings={"source_id": params.get("source_id")},
        )
    if command_id == "integration.project-incentive.backfill.confirm":
        preview = services.project_incentive_backfill_preview(actor, params["preview_id"])
        instance_count = (
            preview["instance_count"] if isinstance(preview, dict) else preview.instance_count
        )
        status = (
            preview["status"] if isinstance(preview, dict) else getattr(preview, "status", None)
        )
        impact = {
            "command_id": command_id,
            "preview_id": params["preview_id"],
            "instance_count": instance_count,
        }
        return build_sensitive_preview(
            params,
            summary=f"确认执行项目激励历史回填预览 #{params['preview_id']}",
            impact=impact,
            target_type="project_incentive_backfill",
            target_id=str(params["preview_id"]),
            bindings={
                "preview_id": params["preview_id"],
                "status": status,
                "instance_count": instance_count,
            },
        )
    raise ValueError(f"Unknown integration business sensitive preview: {command_id}")


def handle_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    return handle_sensitive_preview(actor, command_id, params, lock=False)


def handle_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "integration.contract-source.sync":
        try:
            job = services.request_contract_sync(
                actor, params["source_id"], params["idempotency_key"]
            )
        except ValueError:
            raise HttpError(409, "合同同步请求无效或已有任务进行中") from None
        out = {"id": str(job.pk), "state": job.state}
        return {"job_id": str(job.pk), "snapshot": out}, out
    if command_id == "integration.candidate-sync.create":
        out = services.request_candidate_sync(actor, **params)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.contract-source.create":
        try:
            source = services.provision_contract_source(actor, **params)
        except ValueError as exc:
            if str(exc) == "contract_source_exists":
                raise HttpError(409, "已有合同同步配置，请先删除原配置后再配置") from None
            raise HttpError(422, "来源配置或元数据校验失败") from None
        out = {"id": str(source.pk), "state": "DISABLED"}
        return {"snapshot": out}, out
    if command_id == "integration.contract-source.update":
        body = {k: v for k, v in params.items() if k != "source_id"}
        try:
            source = services.configure_contract_source(actor, params["source_id"], **body)
        except ValueError:
            raise HttpError(409, "配置已变更或校验失败，请重新读取后检查") from None
        out = {"id": str(source.pk), "state": "ENABLED" if source.sync_enabled else "DISABLED"}
        return {"snapshot": out}, out
    if command_id == "integration.contract-source.delete":
        body = {k: v for k, v in params.items() if k != "source_id"}
        try:
            source = services.delete_contract_source(actor, params["source_id"], **body)
        except ValueError as exc:
            msg = "配置已变更，请刷新后重试"
            if str(exc) == "contract_source_busy":
                msg = "仍有同步或附件归档任务进行中，请等待任务结束后再删除"
            raise HttpError(409, msg) from None
        out = {"id": str(source.pk), "state": "DELETED"}
        return {"snapshot": out}, out
    if command_id == "integration.project-group.configs.update":
        body = {k: v for k, v in params.items() if k != "sync_config_id"}
        out = services.update_project_group_configuration(actor, params["sync_config_id"], body)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.project-incentive.sources.create":
        out = services.create_project_incentive_source(actor, params)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.project-incentive.sources.update":
        body = {k: v for k, v in params.items() if k != "source_id"}
        out = services.update_project_incentive_source(actor, params["source_id"], body)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "integration.project-incentive.backfill.confirm":
        out = services.confirm_project_incentive_backfill(
            actor, params["preview_id"], params["request_id"]
        )
        return {"preview_id": params["preview_id"]}, out
    raise ValueError(f"Unknown integration business sensitive execute: {command_id}")


def handle_sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "integration.contract-source.sync":
        services.get_contract_sync_status(actor, UUID(reference["job_id"]))
        return reference["snapshot"]
    if command_id == "integration.candidate-sync.create":
        services.candidate_sync_jobs(actor, page=1, page_size=1)
        return reference["snapshot"]
    if command_id in {
        "integration.contract-source.create",
        "integration.contract-source.update",
        "integration.contract-source.delete",
    }:
        perm = (
            "integration.delete_contract_sources"
            if command_id == "integration.contract-source.delete"
            else "integration.configure_contract_sources"
        )
        services.authorize_contract(actor, perm)
        return reference["snapshot"]
    if command_id == "integration.project-group.configs.update":
        services.project_group_configurations(actor)
        return reference["snapshot"]
    if command_id in {
        "integration.project-incentive.sources.create",
        "integration.project-incentive.sources.update",
    }:
        services.project_incentive_sources(actor)
        return reference["snapshot"]
    if command_id == "integration.project-incentive.backfill.confirm":
        return services.project_incentive_backfill_preview(actor, reference["preview_id"])
    raise ValueError(f"Unknown integration business sensitive result: {command_id}")
