"""Phase 1 CLI adapter for project-core operations (signing, permissions, amendments, groups)."""

from __future__ import annotations

import hashlib
from typing import Literal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    IdInput,
    OffsetPageInput,
    ProjectIdInput,
    ProjectPageInput,
    SearchPageInput,
    facts_digest,
    paged_output,
    read_spec,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.organization.services import lock_structure_mutation

from .acceptance_schemas import (
    AcceptanceAction,
    AcceptanceBatchApprove,
    AcceptanceBatchApproveOut,
    AcceptanceBatchPreview,
    AcceptanceBatchPreviewOut,
    AcceptanceGroupApprove,
    AcceptanceGroupOut,
    AcceptanceGroupPage,
    AcceptanceGroupRetry,
    AcceptanceOut,
    AcceptancePage,
    AcceptanceTaxCorrection,
)
from .customer_contacts_schemas import (
    ProjectCompanyUpdate,
    ProjectCustomerHistoryPage,
    ProjectCustomerInformation,
    ProjectCustomerUpdate,
)
from .dto import (
    RecommendationRequestInput,
    RecommendationRequestOut,
    SecondmentRequestInput,
    SecondmentRequestOut,
    TrialResourcesOut,
)
from .maintenance_api import ProjectMaintenanceHistory
from .personnel_schemas import ProjectMemberPermissionsInput, ProjectMemberPermissionsOut
from .project_status import ProjectStatusFilter
from .quotation_amendment_schemas import (
    FinanceQuotationAdjustmentOut,
    QuotationAdjustmentPage,
    QuotationAdjustmentResolutionContext,
    QuotationAdjustmentResolve,
    QuotationAmendmentContext,
    QuotationAmendmentOut,
    QuotationAmendmentPage,
    QuotationAmendmentPreview,
    QuotationAmendmentPreviewInput,
    QuotationAmendmentSubmit,
    QuotationAmendmentWithdraw,
    QuotationHistoryCandidatePage,
    QuotationHistoryTarget,
)
from .quotation_schemas import QuotationOut, QuotationSigningConfirm
from .schemas import (
    ApplicationCandidatePage,
    ApplicationWithdraw,
    Capabilities,
    InitiationApplicationOut,
    MemberProgressPage,
    Options,
    PmoApplicationCreate,
    PmoRequirementPage,
    ProjectCreate,
    ProjectFilterOptions,
    ProjectManualClose,
    ProjectManualCloseResult,
    ProjectOut,
    ProjectOverviewPage,
    RequirementOut,
    RequirementSubmit,
    TrialCorrection,
    TrialOut,
    TrialRetrospectiveComplete,
    TrialRetrospectiveStart,
)
from .signing_schemas import ProjectSigningOut, ProjectSigningTodoPage, ProjectSigningUpdate

_PREFIX = "/api/v1/annotation-projects/"


def _derived_key(command_id: str, key: str) -> str:
    return hashlib.sha256(f"{command_id}:{key}".encode()).hexdigest()


# ---------------------------------------------------------------------------
# Input Schemas
# ---------------------------------------------------------------------------


class ProjectOverviewInput(SearchPageInput):
    mine: bool = False
    stage: (
        Literal[
            "applications",
            "TRIAL",
            "QUOTING",
            "OPERATING",
            "ACCEPTING",
            "SETTLING",
            "CLOSED",
            "ENDED",
            "VOIDED",
            "CANCELLED",
        ]
        | None
    ) = None
    status: ProjectStatusFilter | Literal["SUBMITTED"] | None = None


class ProjectFilterOptionsInput(SearchPageInput):
    kind: Literal["customer", "pm", "risk", "security"]


class MemberProgressInput(ProjectPageInput):
    section: Literal["acceptance", "recruitment", "output"]


class ProjectSigningTodosInput(OffsetPageInput):
    status: Literal["OPEN", "DONE", "CANCELLED"] = "OPEN"


class RequirementCustomerOptionsInput(SearchPageInput):
    customer_id: PositiveId | None = None


class ApplicationPmOptionsInput(SearchPageInput):
    application_id: PositiveId | None = None


class QuotationAdjustmentContextInput(SearchPageInput):
    adjustment_id: PositiveId


class AcceptanceGroupCandidatesInput(SearchPageInput):
    customer_id: PositiveId | None = None
    company_id: PositiveId | None = None


class AcceptanceGroupListInput(SearchPageInput):
    project_id: PositiveId | None = None


class ProjectMaintenanceRetryInput(StrictSchema):
    project_id: PositiveId
    event_id: PositiveId


class TrialIdInput(StrictSchema):
    trial_id: PositiveId


class TrialResourcesInput(TrialIdInput):
    kind: Literal["recommendation", "secondment"]


# Ordinary write input schemas
RequirementRelistInput = strict_input_from(
    "CliRequirementRelistInput", RequirementSubmit, extra_fields={"id": (PositiveId, ...)}
)
ApplicationPmoCreateInput = strict_input_from(
    "CliApplicationPmoCreateInput", PmoApplicationCreate, require_idempotency_key=True
)
ProjectCustomerInfoUpdateInput = strict_input_from(
    "CliProjectCustomerInfoUpdateInput",
    ProjectCustomerUpdate,
    extra_fields={"project_id": (PositiveId, ...)},
)
TrialRetroStartInput = strict_input_from(
    "CliTrialRetroStartInput",
    TrialRetrospectiveStart,
    extra_fields={"trial_id": (PositiveId, ...)},
)
TrialRetroCompleteInput = strict_input_from(
    "CliTrialRetroCompleteInput",
    TrialRetrospectiveComplete,
    extra_fields={"trial_id": (PositiveId, ...)},
)
TrialRecommendationCreateInput = strict_input_from(
    "CliTrialRecommendationCreateInput",
    RecommendationRequestInput,
    extra_fields={"trial_id": (PositiveId, ...)},
    require_idempotency_key=True,
)
TrialSecondmentCreateInput = strict_input_from(
    "CliTrialSecondmentCreateInput",
    SecondmentRequestInput,
    extra_fields={"trial_id": (PositiveId, ...)},
    require_idempotency_key=True,
)
AcceptanceRetryBillingInput = strict_input_from(
    "CliAcceptanceRetryBillingInput", AcceptanceAction, extra_fields={"id": (PositiveId, ...)}
)
AcceptanceGroupRetryInput = strict_input_from(
    "CliAcceptanceGroupRetryInput",
    AcceptanceGroupRetry,
    extra_fields={"id": (PositiveId, ...)},
    require_idempotency_key=True,
)

# Read preview input schema
CliQuotationHistoryTarget = strict_input_from(
    "CliQuotationHistoryTarget",
    QuotationHistoryTarget,
    strict_money_fields=("target_amount",),
)
QuotationAmendmentPreviewCliInput = strict_input_from(
    "CliQuotationAmendmentPreviewInput",
    QuotationAmendmentPreviewInput,
    exclude=("history",),
    extra_fields={
        "project_id": (PositiveId, ...),
        "history": (list[CliQuotationHistoryTarget], Field(default_factory=list, max_length=100)),
    },
    strict_money_fields=("unit_price",),
)

# Sensitive write input schemas (idempotency_key derived deterministically at execute time)
ProjectCreateCliInput = strict_input_from(
    "CliProjectCreateInput", ProjectCreate, exclude=("idempotency_key",)
)
ProjectMemberPermissionsUpdateCliInput = strict_input_from(
    "CliProjectMemberPermissionsUpdateInput",
    ProjectMemberPermissionsInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
ProjectCompanyChangeCliInput = strict_input_from(
    "CliProjectCompanyChangeInput",
    ProjectCompanyUpdate,
    extra_fields={"project_id": (PositiveId, ...)},
)
ProjectSigningUpdateCliInput = strict_input_from(
    "CliProjectSigningUpdateInput",
    ProjectSigningUpdate,
    extra_fields={"project_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
ApplicationForceWithdrawCliInput = strict_input_from(
    "CliApplicationForceWithdrawInput",
    ApplicationWithdraw,
    extra_fields={"id": (PositiveId, ...)},
)
TrialCorrectionCliInput = strict_input_from(
    "CliTrialCorrectionInput",
    TrialCorrection,
    extra_fields={"trial_id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
QuotationSigningConfirmCliInput = strict_input_from(
    "CliQuotationSigningConfirmInput",
    QuotationSigningConfirm,
    extra_fields={"id": (PositiveId, ...)},
    exclude=("idempotency_key",),
)
QuotationAmendmentSubmitCliInput = strict_input_from(
    "CliQuotationAmendmentSubmitInput",
    QuotationAmendmentSubmit,
    extra_fields={
        "project_id": (PositiveId, ...),
        "history": (list[CliQuotationHistoryTarget], Field(default_factory=list, max_length=100)),
    },
    exclude=("idempotency_key", "history"),
    strict_money_fields=("unit_price",),
)
QuotationAmendmentWithdrawCliInput = strict_input_from(
    "CliQuotationAmendmentWithdrawInput",
    QuotationAmendmentWithdraw,
    extra_fields={"id": (PositiveId, ...)},
)
QuotationAdjustmentResolveCliInput = strict_input_from(
    "CliQuotationAdjustmentResolveInput",
    QuotationAdjustmentResolve,
    extra_fields={"id": (PositiveId, ...)},
    exclude=("idempotency_key",),
    strict_money_fields=("amount",),
)
AcceptanceTaxCorrectionCliInput = strict_input_from(
    "CliAcceptanceTaxCorrectionInput",
    AcceptanceTaxCorrection,
    extra_fields={"id": (PositiveId, ...)},
    exclude=("idempotency_key",),
    strict_money_fields=("tax_amount",),
)
AcceptanceGroupApproveCliInput = strict_input_from(
    "CliAcceptanceGroupApproveInput",
    AcceptanceGroupApprove,
    exclude=("idempotency_key",),
)

# ---------------------------------------------------------------------------
# Operation Specifications (55 commands)
# ---------------------------------------------------------------------------

READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "trial.resources",
        "trial:read",
        TrialResourcesInput,
        TrialResourcesOut,
        f"GET {_PREFIX}trials/{{trial_id}}/resources",
        group="project",
        title_zh="试标人员推荐与借调记录",
    ),
    read_spec(
        "project.capabilities",
        "project:read",
        EmptyInput,
        Capabilities,
        f"GET {_PREFIX}capabilities",
        group="project",
        title_zh="读取项目模块权限能力",
    ),
    read_spec(
        "project.overview",
        "project:read",
        ProjectOverviewInput,
        paged_output(ProjectOverviewPage),
        f"GET {_PREFIX}projects/overview",
        group="project",
        title_zh="读取项目总览列表",
    ),
    read_spec(
        "project.filter-options",
        "project:read",
        ProjectFilterOptionsInput,
        paged_output(ProjectFilterOptions),
        f"GET {_PREFIX}projects/filter-options/{{kind}}",
        group="project",
        title_zh="读取项目筛选项",
    ),
    read_spec(
        "project.options.people",
        "project:read",
        SearchPageInput,
        paged_output(Options),
        f"GET {_PREFIX}options/people",
        group="project",
        title_zh="读取人员候选项",
    ),
    read_spec(
        "project.options.parents",
        "project:read",
        SearchPageInput,
        paged_output(Options),
        f"GET {_PREFIX}options/parents",
        group="project",
        title_zh="读取父项目候选项",
    ),
    read_spec(
        "project.member-progress",
        "project:read",
        MemberProgressInput,
        paged_output(MemberProgressPage),
        f"GET {_PREFIX}projects/{{project_id}}/member-progress/{{section}}",
        group="project",
        title_zh="读取项目成员进展",
    ),
    read_spec(
        "project.member-permissions.get",
        "project:read",
        ProjectIdInput,
        ProjectMemberPermissionsOut,
        f"GET {_PREFIX}projects/{{project_id}}/member-permissions",
        group="project",
        title_zh="读取项目成员权限",
    ),
    read_spec(
        "project.customer-info.get",
        "project:read",
        ProjectIdInput,
        ProjectCustomerInformation,
        f"GET {_PREFIX}projects/{{project_id}}/customer-information",
        group="project",
        title_zh="读取项目客户对接信息",
    ),
    read_spec(
        "project.customer-info.history",
        "project:read",
        ProjectPageInput,
        paged_output(ProjectCustomerHistoryPage),
        f"GET {_PREFIX}projects/{{project_id}}/customer-information/history",
        group="project",
        title_zh="读取项目客户信息变更历史",
    ),
    read_spec(
        "project.company.get",
        "project:read",
        ProjectIdInput,
        ProjectCustomerInformation,
        f"GET {_PREFIX}projects/{{project_id}}/company",
        group="project",
        title_zh="读取项目所属客户公司",
    ),
    read_spec(
        "project.signing.get",
        "project:read",
        ProjectIdInput,
        ProjectSigningOut,
        f"GET {_PREFIX}projects/{{project_id}}/signing",
        group="project",
        title_zh="读取项目签单状态",
    ),
    read_spec(
        "project.signing.todos",
        "project:read",
        ProjectSigningTodosInput,
        paged_output(ProjectSigningTodoPage),
        f"GET {_PREFIX}project-signing-todos",
        group="project",
        title_zh="读取项目签单待办",
    ),
    read_spec(
        "project.maintenance.list",
        "project:read",
        ProjectIdInput,
        ProjectMaintenanceHistory,
        f"GET {_PREFIX}projects/{{project_id}}/maintenance",
        group="project",
        title_zh="读取项目维保事件历史",
    ),
    read_spec(
        "requirement.customer-options",
        "requirement:read",
        RequirementCustomerOptionsInput,
        paged_output(Options),
        f"GET {_PREFIX}requirements/customer-options",
        group="project",
        title_zh="读取需求客户候选项",
    ),
    read_spec(
        "application.candidates",
        "application:read",
        SearchPageInput,
        paged_output(ApplicationCandidatePage),
        f"GET {_PREFIX}applications/candidates",
        group="project",
        title_zh="读取可承接立项候选列表",
    ),
    read_spec(
        "application.pmo.requirements",
        "application:read",
        SearchPageInput,
        paged_output(PmoRequirementPage),
        f"GET {_PREFIX}applications/pmo/requirements",
        group="project",
        title_zh="读取PMO立项可选需求",
    ),
    read_spec(
        "application.pmo.pm-options",
        "application:read",
        ApplicationPmOptionsInput,
        paged_output(Options),
        f"GET {_PREFIX}applications/pmo/pm-options",
        group="project",
        title_zh="读取PMO立项可选项目经理",
    ),
    read_spec(
        "quotation.amendment.context",
        "quotation:read",
        ProjectIdInput,
        QuotationAmendmentContext,
        f"GET {_PREFIX}projects/{{project_id}}/quotation-amendment-context",
        group="project",
        title_zh="读取报价变更上下文",
    ),
    read_spec(
        "quotation.amendment.history-candidates",
        "quotation:read",
        ProjectPageInput,
        paged_output(QuotationHistoryCandidatePage),
        f"GET {_PREFIX}projects/{{project_id}}/quotation-history-candidates",
        group="project",
        title_zh="读取报价变更历史验收候选",
    ),
    read_spec(
        "quotation.amendment.list",
        "quotation:read",
        ProjectPageInput,
        paged_output(QuotationAmendmentPage),
        f"GET {_PREFIX}projects/{{project_id}}/quotation-amendments",
        group="project",
        title_zh="读取项目报价变更列表",
    ),
    read_spec(
        "quotation.amendment.preview",
        "quotation:read",
        QuotationAmendmentPreviewCliInput,
        QuotationAmendmentPreview,
        f"POST {_PREFIX}projects/{{project_id}}/quotation-amendments/preview",
        group="project",
        title_zh="预览报价变更影响",
    ),
    read_spec(
        "quotation.amendment.get",
        "quotation:read",
        IdInput,
        QuotationAmendmentOut,
        f"GET {_PREFIX}quotation-amendments/{{amendment_id}}",
        group="project",
        title_zh="读取报价变更详情",
    ),
    read_spec(
        "quotation.adjustment.list",
        "quotation:read",
        ProjectPageInput,
        paged_output(QuotationAdjustmentPage),
        f"GET {_PREFIX}projects/{{project_id}}/quotation-adjustments",
        group="project",
        title_zh="读取项目报价差额调整列表",
    ),
    read_spec(
        "quotation.adjustment.resolution-context",
        "quotation:read",
        QuotationAdjustmentContextInput,
        QuotationAdjustmentResolutionContext,
        f"GET {_PREFIX}quotation-adjustments/{{adjustment_id}}/resolution-context",
        group="project",
        title_zh="读取报价调整处置上下文",
        pagination_mode="none",
    ),
    read_spec(
        "acceptance.project-options",
        "acceptance:read",
        SearchPageInput,
        paged_output(Options),
        f"GET {_PREFIX}acceptances/project-options",
        group="project",
        title_zh="读取可创建验收的项目选项",
    ),
    read_spec(
        "acceptance.group.candidates",
        "acceptance:read",
        AcceptanceGroupCandidatesInput,
        paged_output(AcceptancePage),
        f"GET {_PREFIX}acceptance-groups/candidates",
        group="project",
        title_zh="读取验收组待合并候选",
    ),
    read_spec(
        "acceptance.group.list",
        "acceptance:read",
        AcceptanceGroupListInput,
        paged_output(AcceptanceGroupPage),
        f"GET {_PREFIX}acceptance-groups",
        group="project",
        title_zh="读取验收组列表",
    ),
    read_spec(
        "acceptance.group.get",
        "acceptance:read",
        IdInput,
        AcceptanceGroupOut,
        f"GET {_PREFIX}acceptance-groups/{{group_id}}",
        group="project",
        title_zh="读取验收组详情",
    ),
)

WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "requirement.relist",
        "requirement:write",
        RequirementRelistInput,
        RequirementOut,
        f"POST {_PREFIX}requirements/{{requirement_id}}/relist",
        group="project",
        title_zh="重新上架需求",
    ),
    write_spec(
        "application.pmo.create",
        "application:write",
        ApplicationPmoCreateInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}applications/pmo",
        group="project",
        title_zh="PMO代发起立项申请",
    ),
    write_spec(
        "project.customer-info.update",
        "project:write",
        ProjectCustomerInfoUpdateInput,
        ProjectCustomerInformation,
        f"PATCH {_PREFIX}projects/{{project_id}}/customer-information",
        group="project",
        title_zh="更新项目客户对接信息",
    ),
    write_spec(
        "project.maintenance.retry",
        "project:write",
        ProjectMaintenanceRetryInput,
        ProjectMaintenanceHistory,
        f"POST {_PREFIX}projects/{{project_id}}/maintenance/{{event_id}}/retry",
        group="project",
        title_zh="重试项目维保通知事件",
    ),
    write_spec(
        "trial.retrospective.start",
        "trial:write",
        TrialRetroStartInput,
        TrialOut,
        f"POST {_PREFIX}trials/{{trial_id}}/retrospective/start",
        group="project",
        title_zh="开始试标复盘",
    ),
    write_spec(
        "trial.retrospective.complete",
        "trial:write",
        TrialRetroCompleteInput,
        TrialOut,
        f"POST {_PREFIX}trials/{{trial_id}}/retrospective/complete",
        group="project",
        title_zh="完成试标复盘",
    ),
    write_spec(
        "trial.retrospective.retry",
        "trial:write",
        TrialIdInput,
        TrialOut,
        f"POST {_PREFIX}trials/{{trial_id}}/retrospective/retry",
        group="project",
        title_zh="重试试标复盘工作项",
    ),
    write_spec(
        "trial.recommendation.create",
        "trial:write",
        TrialRecommendationCreateInput,
        RecommendationRequestOut,
        f"POST {_PREFIX}trials/{{trial_id}}/resource-recommendations",
        group="project",
        title_zh="发起试标资源推荐请求",
    ),
    write_spec(
        "trial.secondment.create",
        "trial:write",
        TrialSecondmentCreateInput,
        SecondmentRequestOut,
        f"POST {_PREFIX}trials/{{trial_id}}/secondment-requests",
        group="project",
        title_zh="发起试标借调申请",
    ),
    write_spec(
        "acceptance.retry-billing",
        "acceptance:write",
        AcceptanceRetryBillingInput,
        AcceptanceOut,
        f"POST {_PREFIX}acceptances/{{acceptance_id}}/retry-billing",
        group="project",
        title_zh="重试验收开票交接",
    ),
    write_spec(
        "acceptance.group.retry",
        "acceptance:write",
        AcceptanceGroupRetryInput,
        AcceptanceGroupOut,
        f"POST {_PREFIX}acceptance-groups/{{group_id}}/retry",
        group="project",
        title_zh="重试验收组财务交接",
    ),
)

SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "project.member-permissions.update",
        "project:member-permissions:write",
        ProjectMemberPermissionsUpdateCliInput,
        ProjectMemberPermissionsOut,
        f"PUT {_PREFIX}projects/{{project_id}}/member-permissions",
        group="project",
        title_zh="保存项目成员权限配置",
        confirmation_mode="session",
    ),
    write_spec(
        "project.company.change",
        "project:company:change",
        ProjectCompanyChangeCliInput,
        ProjectCustomerInformation,
        f"PATCH {_PREFIX}projects/{{project_id}}/company",
        group="project",
        title_zh="变更项目开票客户主体",
        confirmation_mode="session",
    ),
    write_spec(
        "project.signing.update",
        "project:signing:write",
        ProjectSigningUpdateCliInput,
        ProjectSigningOut,
        f"PUT {_PREFIX}projects/{{project_id}}/signing",
        group="project",
        title_zh="登记或变更项目签单状态",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "application.force-withdraw",
        "application:force-withdraw",
        ApplicationForceWithdrawCliInput,
        InitiationApplicationOut,
        f"POST {_PREFIX}applications/{{application_id}}/force-withdraw",
        group="project",
        title_zh="强制撤回立项申请",
        confirmation_mode="session",
    ),
    write_spec(
        "trial.correction",
        "trial:correction",
        TrialCorrectionCliInput,
        TrialOut,
        f"POST {_PREFIX}trials/{{trial_id}}/correction",
        group="project",
        title_zh="更正试标结果",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "quotation.amendment.submit",
        "quotation:amendment:submit",
        QuotationAmendmentSubmitCliInput,
        QuotationAmendmentOut,
        f"POST {_PREFIX}projects/{{project_id}}/quotation-amendments",
        group="project",
        title_zh="提交或直接生效报价变更",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "quotation.amendment.withdraw",
        "quotation:amendment:withdraw",
        QuotationAmendmentWithdrawCliInput,
        QuotationAmendmentOut,
        f"POST {_PREFIX}quotation-amendments/{{amendment_id}}/withdraw",
        group="project",
        title_zh="撤回报价变更申请",
        confirmation_mode="session",
    ),
    write_spec(
        "quotation.adjustment.resolve",
        "quotation:adjustment:resolve",
        QuotationAdjustmentResolveCliInput,
        FinanceQuotationAdjustmentOut,
        f"POST {_PREFIX}quotation-adjustments/{{adjustment_id}}/resolve",
        group="project",
        title_zh="处置报价差额调整",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
    write_spec(
        "acceptance.tax-correction.create",
        "acceptance:tax-correction:create",
        AcceptanceTaxCorrectionCliInput,
        AcceptanceOut,
        f"POST {_PREFIX}acceptances/{{acceptance_id}}/tax-corrections",
        group="project",
        title_zh="更正验收税率与税额",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="sha256(command_id + ':' + outer_key)",
    ),
)

DISABLED_SPECS: tuple[OperationSpec, ...] = (
    # REQ-0053: expose the HTTP contracts for discovery only. No command dispatch or grant.
    OperationSpec(
        command_id="project.manual-close",
        cli_path=("project", "manual-close"),
        scope="project:manual-close",
        input_schema=strict_input_from(
            "CliManualClose", ProjectManualClose, extra_fields={"project_id": (PositiveId, ...)}
        ),
        output_schema=ProjectManualCloseResult,
        http_reference=f"POST {_PREFIX}projects/{{project_id}}/manual-close",
        group="project",
        title_zh="手动结束项目",
        risk="write",
        availability="not_enabled",
        reason_code="WEB_ONLY",
        reason="请在项目详情的更多操作中选择项目结束，核对项目并填写结束原因。",
        confirmation_mode="session",
    ),
    OperationSpec(
        command_id="acceptance.batch-approve.preview",
        cli_path=("acceptance", "batch-approve", "preview"),
        scope="acceptance:read",
        input_schema=AcceptanceBatchPreview,
        output_schema=AcceptanceBatchPreviewOut,
        http_reference=f"POST {_PREFIX}acceptances/batch-approve/preview",
        group="project",
        title_zh="预览批量通过验收",
        availability="not_enabled",
        reason_code="WEB_ONLY",
        reason="请在验收管理中勾选待审核批次，核对将结束的项目。",
    ),
    OperationSpec(
        command_id="acceptance.batch-approve",
        cli_path=("acceptance", "batch-approve"),
        scope="acceptance:batch-approve",
        input_schema=AcceptanceBatchApprove,
        output_schema=AcceptanceBatchApproveOut,
        http_reference=f"POST {_PREFIX}acceptances/batch-approve",
        group="project",
        title_zh="批量通过验收",
        risk="write",
        availability="not_enabled",
        reason_code="WEB_ONLY",
        reason="请在验收管理中逐行核对周期和税额后批量通过。",
        confirmation_mode="session",
    ),
    OperationSpec(
        command_id="project.create",
        cli_path=("project", "create"),
        scope="project:create",
        input_schema=ProjectCreateCliInput,
        output_schema=ProjectOut,
        http_reference=f"POST {_PREFIX}projects",
        domain="annotation",
        group="project",
        title_zh="PMO直接创建项目（已下线）",
        risk="write",
        availability="not_enabled",
        reason_code="RETIRED_ENDPOINT",
        reason=(
            "新建主项目或子项目请使用 application.unified。"
            "可用 SAVE 保存草稿，PM 用 SUBMIT 送审，PMO 用 DIRECT 确认立项。"
            "填写 project_name，PMO 指定 pm_id。子项目提供 parent_id 与 parent_version。"
            "已有草稿带 application_id 和当前 version，核对 can_submit 或 can_direct_initiate。"
            "旧版子项目沿用 subproject.inheritance 取得 inheritance_token，"
            "再用 subproject.application.save。"
        ),
        replacement_commands=(
            "requirement.claim",
            "application.submit",
            "approval.application.approve",
            "application.pmo.create",
            "application.direct-initiate",
            "subproject.inheritance",
            "subproject.application.save",
            "subproject.application.submit",
            "approval.subproject.approve",
            "subproject.application.direct-initiate",
            "application.unified",
        ),
        confirmation_mode="session",
    ),
    OperationSpec(
        command_id="quotation.signing.confirm",
        cli_path=("quotation", "signing", "confirm"),
        scope="quotation:signing:confirm",
        input_schema=QuotationSigningConfirmCliInput,
        output_schema=QuotationOut,
        http_reference=f"POST {_PREFIX}quotations/{{quote_id}}/signing",
        domain="annotation",
        group="project",
        title_zh="确认报价签单（已下线）",
        risk="write",
        availability="not_enabled",
        reason_code="RETIRED_ENDPOINT",
        reason=(
            "签单已改按项目办理。请先查询项目签单状态，使用 project_id、当前版本与签单文件；"
            "不要把报价 ID 当作项目 ID。"
        ),
        replacement_commands=("project.signing.get", "project.signing.update"),
        confirmation_mode="session",
    ),
    OperationSpec(
        command_id="acceptance.group.approve",
        cli_path=("acceptance", "group", "approve"),
        scope="acceptance:group:approve",
        input_schema=AcceptanceGroupApproveCliInput,
        output_schema=AcceptanceGroupOut,
        http_reference=f"POST {_PREFIX}acceptance-groups/approve",
        domain="annotation",
        group="project",
        title_zh="合并审批通过验收组（已下线）",
        risk="write",
        availability="not_enabled",
        reason_code="RETIRED_ENDPOINT",
        reason=(
            "从本人待办逐张办理，用待办 ID 查询 approval.get，读取 acceptance.version。"
            "主项目和第 7 版起的子项目使用 task_id 和该版本审批。"
            "早期子项目请在 ERP 审批待办中办理。"
        ),
        replacement_commands=(
            "approval.pending-inbox",
            "approval.get",
            "approval.acceptance.approve",
        ),
        confirmation_mode="session",
    ),
)

READ_IDS = frozenset(spec.command_id for spec in READ_SPECS)
WRITE_IDS = frozenset(spec.command_id for spec in WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return (*READ_SPECS, *WRITE_SPECS, *SENSITIVE_SPECS, *DISABLED_SPECS)


# ---------------------------------------------------------------------------
# Read Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "trial.resources":
        return services.trial_resources(actor, **params)
    if command_id == "project.capabilities":
        return services.capabilities(actor)
    if command_id == "project.overview":
        return with_pagination(services.project_overview(actor, **params), params)
    if command_id == "project.filter-options":
        data = dict(params)
        kind = data.pop("kind")
        return with_pagination(services.project_filter_options(actor, kind, **data), params)
    if command_id == "project.options.people":
        return with_pagination(services.options(actor, "people", **params), params)
    if command_id == "project.options.parents":
        return with_pagination(services.options(actor, "parents", **params), params)
    if command_id == "project.member-progress":
        data = dict(params)
        project_id = data.pop("project_id")
        section = data.pop("section")
        return with_pagination(services.member_progress(actor, project_id, section, **data), params)
    if command_id == "project.member-permissions.get":
        return services.project_member_permissions(actor, params["project_id"])
    if command_id == "project.customer-info.get":
        return services.project_customer_information(actor, params["project_id"])
    if command_id == "project.customer-info.history":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.project_customer_history(actor, project_id, **data), params)
    if command_id == "project.company.get":
        return services.project_company_information(actor, params["project_id"])
    if command_id == "project.signing.get":
        return services.project_signing(actor, params["project_id"])
    if command_id == "project.signing.todos":
        return with_pagination(services.signing_todos(actor, **params), params)
    if command_id == "project.maintenance.list":
        return services.project_maintenance_history(actor, params["project_id"])
    if command_id == "requirement.customer-options":
        return with_pagination(services.requirement_customer_options(actor, **params), params)
    if command_id == "application.candidates":
        return with_pagination(services.application_candidates(actor, **params), params)
    if command_id == "application.pmo.requirements":
        return with_pagination(services.pmo_requirement_options(actor, **params), params)
    if command_id == "application.pmo.pm-options":
        return with_pagination(services.pmo_pm_options(actor, **params), params)
    if command_id == "quotation.amendment.context":
        return services.quotation_amendment_context(actor, params["project_id"])
    if command_id == "quotation.amendment.history-candidates":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(
            services.quotation_history_candidates(actor, project_id, **data), params
        )
    if command_id == "quotation.amendment.list":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.quotation_amendments(actor, project_id, **data), params)
    if command_id == "quotation.amendment.preview":
        data = dict(params)
        project_id = data.pop("project_id")
        with transaction.atomic():
            return services.quotation_amendment_preview(actor, project_id, data)
    if command_id == "quotation.amendment.get":
        return services.quotation_amendment_detail(actor, params["id"])
    if command_id == "quotation.adjustment.list":
        data = dict(params)
        project_id = data.pop("project_id")
        return with_pagination(services.quotation_adjustments(actor, project_id, **data), params)
    if command_id == "quotation.adjustment.resolution-context":
        data = dict(params)
        adjustment_id = data.pop("adjustment_id")
        return services.quotation_adjustment_resolution_context(actor, adjustment_id, **data)
    if command_id == "acceptance.project-options":
        return with_pagination(services.acceptance_project_options(actor, **params), params)
    if command_id == "acceptance.group.candidates":
        return with_pagination(services.acceptance_group_candidates(actor, **params), params)
    if command_id == "acceptance.group.list":
        return with_pagination(services.acceptance_groups(actor, **params), params)
    if command_id == "acceptance.group.get":
        return services.acceptance_group_detail(actor, params["id"])
    raise ValueError(f"Unknown project-extra read command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch & Replay
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    data = dict(params)
    if command_id == "requirement.relist":
        obj_id = data.pop("id")
        result = services.relist_requirement(actor, obj_id, data)
        return {"id": obj_id}, result
    if command_id == "application.pmo.create":
        result = services.create_pmo_application(actor, data)
        return {"id": result["id"]}, result
    if command_id == "project.customer-info.update":
        project_id = data.pop("project_id")
        result = services.update_project_customer_information(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "project.maintenance.retry":
        project_id = data.pop("project_id")
        event_id = data.pop("event_id")
        result = services.retry_project_maintenance_event(actor, project_id, event_id)
        return {"project_id": project_id}, result
    if command_id == "trial.retrospective.start":
        trial_id = data.pop("trial_id")
        result = services.start_trial_retrospective(actor, trial_id, data)
        return {"project_id": result["project_id"], "trial_id": trial_id}, result
    if command_id == "trial.retrospective.complete":
        trial_id = data.pop("trial_id")
        result = services.complete_trial_retrospective(actor, trial_id, data)
        return {"project_id": result["project_id"], "trial_id": trial_id}, result
    if command_id == "trial.retrospective.retry":
        trial_id = data.pop("trial_id")
        result = services.retry_trial_review_work(actor, trial_id)
        return {"project_id": result["project_id"], "trial_id": trial_id}, result
    if command_id == "trial.recommendation.create":
        trial_id = data.pop("trial_id")
        result = services.create_recommendation_request(actor, trial_id, data)
        return {"trial_id": trial_id, "snapshot": to_json_safe(result)}, result
    if command_id == "trial.secondment.create":
        trial_id = data.pop("trial_id")
        result = services.create_secondment_request(actor, trial_id, data)
        return {"trial_id": trial_id, "snapshot": to_json_safe(result)}, result
    if command_id == "acceptance.retry-billing":
        obj_id = data.pop("id")
        result = services.acceptance_retry_billing_v2(actor, obj_id, data)
        return {"id": obj_id}, result
    if command_id == "acceptance.group.retry":
        obj_id = data.pop("id")
        result = services.retry_acceptance_group_handoff(actor, obj_id, data)
        return {"id": obj_id}, result
    raise ValueError(f"Unknown project-extra write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import ProjectTrial

    if command_id == "requirement.relist":
        return services.requirement_detail(actor, reference["id"])
    if command_id == "application.pmo.create":
        return services.application_detail(actor, reference["id"])
    if command_id == "project.customer-info.update":
        return services.project_customer_information(actor, reference["project_id"])
    if command_id == "project.maintenance.retry":
        return services.project_maintenance_history(actor, reference["project_id"])
    if command_id in {
        "trial.retrospective.start",
        "trial.retrospective.complete",
        "trial.retrospective.retry",
    }:
        return services.trial_detail(actor, reference["project_id"])
    if command_id in {"trial.recommendation.create", "trial.secondment.create"}:
        trial = get_object_or_404(ProjectTrial, pk=reference["trial_id"])
        services.trial_detail(actor, trial.project_id)
        return reference["snapshot"]
    if command_id == "acceptance.retry-billing":
        return services.acceptance_detail(actor, reference["id"])
    if command_id == "acceptance.group.retry":
        return services.acceptance_group_detail(actor, reference["id"])
    raise ValueError(f"Unknown project-extra write result command: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive Preview, Authorization, Execution & Replay
# ---------------------------------------------------------------------------


def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import (
        AcceptanceBatch,
        ProjectTrial,
        QuotationAdjustment,
        QuotationAmendment,
    )
    from .use_cases.access import project_for_actor

    if lock:
        lock_structure_mutation()

    canonical = to_json_safe(params)

    if command_id == "project.member-permissions.update":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        current = services.project_member_permissions(actor, project_id, proposed=params)
        bindings = {
            "result_reference": {"project_id": project_id},
            "project_id": project_id,
            "version": current["version"],
            "current_digest": facts_digest(current),
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "version": params["version"],
            "member_count": len(params.get("members", [])),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "project.company.change":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        current = services.project_company_information(actor, project_id)
        if not current["can_change_company"]:
            raise HttpError(403, "当前无权变更项目客户主体")
        if current["project_version"] != params["version"]:
            raise HttpError(409, "项目版本已过期")
        bindings = {
            "result_reference": {"project_id": project_id},
            "project_id": project_id,
            "project_version": current["project_version"],
            "company_id": current["company_id"],
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "from_company_id": current["company_id"],
            "to_company_id": params.get("company_id"),
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "project.signing.update":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        current = services.project_signing(actor, project_id)
        if not current["can_manage"]:
            raise HttpError(403, "当前无权维护项目签单状态")
        from modules.integration.services import inspect_file_reference

        from .use_cases.project_signing_management import require_signing, validate_signing_change

        require_signing(current["required"])
        validate_signing_change(current["state"], current["version"], params)
        bindings = {
            "result_reference": {"project_id": project_id},
            "project_id": project_id,
            "version": current["version"],
            "state": current["state"],
            "signing_file": inspect_file_reference(
                actor,
                params["signing_file_id"],
                project_id=project_id,
                purpose="SIGNING",
                lock=lock,
            ),
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "from_state": current["state"],
            "signing_file_id": params["signing_file_id"],
            "reason": params.get("reason", ""),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "application.force-withdraw":
        app_id = params["id"]
        current = services.application_detail(actor, app_id)
        if not current.get("can_force_withdraw"):
            if current["status"] not in {"EDITING", "RETURNED", "SUBMITTED"}:
                raise HttpError(409, "当前申请不可撤回")
            raise PermissionDenied
        if current["version"] != params["version"]:
            raise HttpError(409, "立项申请版本已过期")
        bindings = {
            "result_reference": {"id": app_id},
            "id": app_id,
            "version": current["version"],
            "status": current["status"],
        }
        impact = {
            "action": command_id,
            "id": app_id,
            "from_status": current["status"],
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "trial.correction":
        trial_id = params["trial_id"]
        trial = get_object_or_404(ProjectTrial, pk=trial_id)
        detail = services.trial_detail(actor, trial.project_id)
        if lock:
            project_for_actor(actor, trial.project_id, lock=True)
            get_object_or_404(ProjectTrial.objects.select_for_update(), pk=trial_id)
            detail = services.trial_detail(actor, trial.project_id)
        if detail["version"] != params["version"]:
            raise HttpError(409, "试标版本已过期")
        bindings = {
            "result_reference": {"project_id": trial.project_id, "trial_id": trial_id},
            "trial_id": trial_id,
            "project_id": trial.project_id,
            "version": detail["version"],
            "status": detail["status"],
            "result": detail["result"],
        }
        impact = {
            "action": command_id,
            "trial_id": trial_id,
            "project_id": trial.project_id,
            "from_result": detail["result"],
            "to_result": params["result"],
            "reason": params.get("reason", ""),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "quotation.amendment.submit":
        project_id = params["project_id"]
        if lock:
            project_for_actor(actor, project_id, lock=True)
        context = services.quotation_amendment_context(actor, project_id)
        quote = context["quotation"]
        if quote["version"] != params["version"]:
            raise HttpError(409, "报价版本已过期")
        bindings = {
            "project_id": project_id,
            "quote_id": quote["quote_id"],
            "quote_version": quote["version"],
            "quote_status": quote["status"],
            "pending_amendment_id": context["pending_amendment_id"],
            "preview_fingerprint": params["preview_fingerprint"],
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "pricing_method": params["pricing_method"],
            "unit_price": str(params["unit_price"]),
            "direct": bool(params.get("direct", False)),
            "history_count": len(params.get("history", [])),
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "quotation.amendment.withdraw":
        amendment_id = params["id"]
        detail = services.quotation_amendment_detail(actor, amendment_id)
        if lock:
            get_object_or_404(QuotationAmendment.objects.select_for_update(), pk=amendment_id)
            detail = services.quotation_amendment_detail(actor, amendment_id)
        if detail["version"] != params["version"]:
            raise HttpError(409, "报价变更版本已过期")
        bindings = {
            "result_reference": {"id": amendment_id},
            "id": amendment_id,
            "version": detail["version"],
            "status": detail["status"],
        }
        impact = {
            "action": command_id,
            "id": amendment_id,
            "project_id": detail["project_id"],
            "from_status": detail["status"],
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "quotation.adjustment.resolve":
        adjustment_id = params["id"]
        context = services.quotation_adjustment_resolution_context(actor, adjustment_id)
        if lock:
            get_object_or_404(QuotationAdjustment.objects.select_for_update(), pk=adjustment_id)
            context = services.quotation_adjustment_resolution_context(actor, adjustment_id)
        adj = context["adjustment"]
        if not adj.get("can_resolve"):
            raise HttpError(403, "当前无权处置报价差额调整")
        if adj["version"] != params["version"]:
            raise HttpError(409, "报价调整版本已过期")
        bindings = {
            "result_reference": {"id": adjustment_id, "project_id": adj["project_id"]},
            "id": adjustment_id,
            "version": adj["version"],
            "status": adj["status"],
            "invoice_difference": str(adj.get("invoice_difference")),
            "receipt_difference": str(adj.get("receipt_difference")),
            "max_outgoing_amount": str(context.get("max_outgoing_amount")),
        }
        impact = {
            "action": command_id,
            "id": adjustment_id,
            "project_id": adj["project_id"],
            "method": params["method"],
            "amount": str(params["amount"]),
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "acceptance.tax-correction.create":
        acceptance_id = params["id"]
        detail = services.acceptance_detail(actor, acceptance_id)
        if lock:
            get_object_or_404(AcceptanceBatch.objects.select_for_update(), pk=acceptance_id)
            detail = services.acceptance_detail(actor, acceptance_id)
        if detail["version"] != params["version"]:
            raise HttpError(409, "验收单版本已过期")
        bindings = {
            "result_reference": {"id": acceptance_id},
            "id": acceptance_id,
            "version": detail["version"],
            "status": detail["status"],
            "tax_basis": detail.get("tax_basis"),
            "tax_amount": str(detail.get("tax_amount")),
        }
        impact = {
            "action": command_id,
            "id": acceptance_id,
            "project_id": detail["project_id"],
            "tax_basis": params["tax_basis"],
            "tax_amount": str(params.get("tax_amount")),
            "reason": params["reason"],
        }
        return SensitivePreview(canonical, bindings, impact)

    raise ValueError(f"Unknown project-extra sensitive command: {command_id}")


def sensitive_prepare(actor, command_id: str, params: dict):
    if command_id == "project.signing.update":
        from modules.integration.services import prepare_file_reference

        return prepare_file_reference(
            actor,
            params["signing_file_id"],
            project_id=params["project_id"],
            purpose="SIGNING",
        )
    return None


def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    if "result_reference" in bindings:
        return sensitive_result(actor, command_id, bindings["result_reference"])
    return sensitive_preview(actor, command_id, params, lock=False)


def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    data = dict(params)
    if command_id == "project.member-permissions.update":
        project_id = data.pop("project_id")
        result = services.update_project_member_permissions(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "project.company.change":
        project_id = data.pop("project_id")
        result = services.change_project_company(actor, project_id, data)
        return {"project_id": project_id}, result
    if command_id == "project.signing.update":
        project_id = data.pop("project_id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.update_project_signing(actor, project_id, data, prepared=prepared)
        return {"project_id": project_id}, result
    if command_id == "application.force-withdraw":
        app_id = data.pop("id")
        result = services.force_withdraw_application(actor, app_id, data)
        return {"id": app_id}, result
    if command_id == "trial.correction":
        trial_id = data.pop("trial_id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.correct_trial_result(actor, trial_id, data)
        return {"project_id": result["project_id"], "trial_id": trial_id}, result
    if command_id == "quotation.signing.confirm":
        quote_id = data.pop("id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.confirm_quotation_signing(actor, quote_id, data)
        return {"id": quote_id}, result
    if command_id == "quotation.amendment.submit":
        project_id = data.pop("project_id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.quotation_amendment_submit(actor, project_id, data)
        return {"id": result["id"]}, result
    if command_id == "quotation.amendment.withdraw":
        amendment_id = data.pop("id")
        result = services.quotation_amendment_withdraw(actor, amendment_id, data)
        return {"id": amendment_id}, result
    if command_id == "quotation.adjustment.resolve":
        adjustment_id = data.pop("id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.quotation_adjustment_resolve(actor, adjustment_id, data)
        return {"id": adjustment_id, "project_id": result["project_id"]}, result
    if command_id == "acceptance.tax-correction.create":
        acceptance_id = data.pop("id")
        data["idempotency_key"] = _derived_key(command_id, key)
        result = services.correct_acceptance_tax(actor, acceptance_id, data)
        return {"id": acceptance_id}, result
    raise ValueError(f"Unknown project-extra sensitive execute command: {command_id}")


def sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "project.create":
        return services.project_detail(actor, reference["id"])
    if command_id == "project.member-permissions.update":
        return services.project_member_permissions(actor, reference["project_id"])
    if command_id == "project.company.change":
        return services.project_company_information(actor, reference["project_id"])
    if command_id == "project.signing.update":
        return services.project_signing(actor, reference["project_id"])
    if command_id == "application.force-withdraw":
        return services.application_detail(actor, reference["id"])
    if command_id == "trial.correction":
        return services.trial_detail(actor, reference["project_id"])
    if command_id == "quotation.signing.confirm":
        return services.quotation_detail(actor, reference["id"])
    if command_id in {"quotation.amendment.submit", "quotation.amendment.withdraw"}:
        return services.quotation_amendment_detail(actor, reference["id"])
    if command_id == "quotation.adjustment.resolve":
        context = services.quotation_adjustment_resolution_context(actor, reference["id"])
        return context["adjustment"]
    if command_id == "acceptance.tax-correction.create":
        return services.acceptance_detail(actor, reference["id"])
    raise ValueError(f"Unknown project-extra sensitive result command: {command_id}")
