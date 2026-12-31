"""Phase 4 CLI adapter: HR onboarding cases, materials, contracts & renewals."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    IDEMPOTENCY_KEY_SCHEMA,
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

from .candidate_sample_schemas import (
    AttachmentCorrectionReceipt,
    CompanyAccountRequestOut,
    ContactCorrectionHistory,
    ContactCorrectionInput,
    ContactCorrectionReceipt,
    EducationCorrectionInput,
    FormalRegistrationResult,
    FormalRegistrationRetry,
    LocalContractExportInput,
    LocalContractRecoveryInput,
    LocalContractRelaunchInput,
    LocalContractRetryInput,
    LocalContractTerminationInput,
    LocalContractTermsInput,
    LocalOnboardingAccountPage,
    LocalOnboardingContractPage,
    LocalOnboardingContractRow,
    LocalOnboardingExit,
    LocalOnboardingExitInput,
    LocalOnboardingRegistrationInput,
    LocalOnboardingRegistrationResult,
    LocalOnboardingRow,
    LocalRegistrationOption,
    MaterialIntakeLink,
    MaterialMatchResult,
    MaterialOfferSource,
    MaterialProfileCategory,
    MaterialProfileCorrectionInput,
    MaterialReviewPage,
    OnboardingAnomalyView,
    OnboardingHandoffView,
    OnboardingMaterialDeleteIn,
    OnboardingMaterialDeleteOut,
    OnboardingMaterialSensitiveRevealOut,
    OnboardingPreparation,
    OnboardingPreparationInput,
    RegistrationOptionKind,
    SubmittedMaterial,
)
from .historical_contract_schemas import (
    HistoricalContractChangePage,
    HistoricalContractCreated,
    HistoricalContractExportInput,
    HistoricalContractInput,
    HistoricalContractPage,
    HistoricalContractPersonOption,
    HistoricalContractStateInput,
    HistoricalContractUpdateInput,
)
from .schemas import (
    ContractRenewalDetail,
    ContractRenewalDiscoveryResult,
    ContractRenewalEmployeeDecisionInput,
    ContractRenewalManualCompleteInput,
    ContractRenewalManualResultInput,
    ContractRenewalPage,
    ContractRenewalPmDecisionInput,
    ContractRenewalRestartInput,
    ContractRenewalTransferInput,
    OnboardingOfferSourceSyncOut,
    RenewalActionResult,
    RenewalConfirmerInput,
    RenewalSigningActionInput,
)
from .work_location_schemas import (
    OnboardingWorkLocationApplyInput,
    OnboardingWorkLocationInput,
    OnboardingWorkLocationOut,
)

_PREFIX = "/api/v1/hr/"


# ---------------------------------------------------------------------------
# Strict Input & Output Schemas
# ---------------------------------------------------------------------------


class OkFlagOut(Schema):
    ok: bool


class BinaryDownloadOut(Schema):
    downloaded: bool = True


class OnboardingListInput(StrictSchema):
    person_id: PositiveId | None = None
    onboarding_id: PositiveId | None = None


class OnboardingPageInput(StrictSchema):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=200)
    processing_status: str | None = None
    contract_status: str | None = None
    materials_status: str | None = None
    project: str | None = None


class OnboardingRegistrationOptionsInput(StrictSchema):
    onboarding_id: PositiveId
    kind: RegistrationOptionKind
    department_id: PositiveId | None = None
    search: str = Field(default="", max_length=128)


class OnboardingIdInput(StrictSchema):
    onboarding_id: PositiveId


class OfferSyncJobIdInput(StrictSchema):
    job_id: PositiveId


class AnomalyRefreshInput(StrictSchema):
    run_date: date | None = None


class AnomalyIdInput(StrictSchema):
    anomaly_id: PositiveId


class OnboardingHandoffsInput(StrictSchema):
    project_id: PositiveId | None = None
    onboarding_id: PositiveId | None = None


class OfferSourceSearchInput(StrictSchema):
    search: str = Field(default="", max_length=255)


class OfferSourceIdInput(StrictSchema):
    source_id: PositiveId


class MaterialSubmissionsInput(StrictSchema):
    status: Literal["REVIEW", "PENDING", "MATCHED", "all"] = "REVIEW"
    search: str = Field(default="", max_length=255)
    offset: int = Field(default=0, ge=0)


class IntakeIdInput(StrictSchema):
    intake_id: PositiveId


OnboardingMaterialDeleteCliInput = strict_input_from(
    "OnboardingMaterialDeleteCliInput",
    OnboardingMaterialDeleteIn,
    extra_fields={"intake_id": (PositiveId, ...)},
)


class IntakeHistoryInput(StrictSchema):
    intake_id: PositiveId
    offset: int = Field(default=0, ge=0)


class IntakeProfileHistoryInput(StrictSchema):
    intake_id: PositiveId
    category: MaterialProfileCategory
    offset: int = Field(default=0, ge=0)


class IntakeAttachmentHistoryInput(StrictSchema):
    intake_id: PositiveId
    field: str = Field(min_length=1, max_length=128)
    offset: int = Field(default=0, ge=0)


class IntakeAttachmentCorrectionUploadInput(StrictSchema):
    intake_id: PositiveId
    field: str = Field(min_length=1, max_length=128)
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=500)
    request_id: UUID
    file: str = Field(min_length=1)


class OnboardingContractListInput(StrictSchema):
    person_id: PositiveId | None = None


class OnboardingContractPageInput(StrictSchema):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=200)
    contract_status: str | None = None
    execution_state: str | None = None
    contract_type: str | None = None
    signed_from: date | None = None
    signed_to: date | None = None


class HistoricalContractListInput(StrictSchema):
    search: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0)
    person_id: PositiveId | None = None
    include_deleted: bool = False
    contract_type: str = Field(default="", max_length=100)
    signing_status: Literal["unknown", "unsigned", "signed"] | None = None
    execution_state: str = Field(default="", max_length=32)


class HistoricalContractPeopleInput(StrictSchema):
    search: str = Field(default="", max_length=200)


class HistoricalContractChangesInput(StrictSchema):
    contract_id: PositiveId
    offset: int = Field(default=0, ge=0)


class HistoricalContractPdfInput(StrictSchema):
    contract_id: PositiveId
    download: bool = True
    version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RenewalListInput(StrictSchema):
    search: str = Field(default="", max_length=200)
    stage: str = Field(default="", max_length=32)
    employee_type: str = Field(default="", max_length=32)
    original_ends_from: date | None = None
    original_ends_to: date | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class RenewalIdInput(StrictSchema):
    renewal_id: PositiveId


class RenewalPdfInput(StrictSchema):
    renewal_id: PositiveId
    download: bool = False


OnboardingRegisterCliInput = strict_input_from(
    "CliLocalOnboardingRegistrationInput",
    LocalOnboardingRegistrationInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingExitCliInput = strict_input_from(
    "CliLocalOnboardingExitInput",
    LocalOnboardingExitInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingPrepSaveCliInput = strict_input_from(
    "CliOnboardingPreparationInput",
    OnboardingPreparationInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingRegRetryCliInput = strict_input_from(
    "CliFormalRegistrationRetry",
    FormalRegistrationRetry,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingWorkLocSaveCliInput = strict_input_from(
    "CliOnboardingWorkLocationInput",
    OnboardingWorkLocationInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingWorkLocApplyCliInput = strict_input_from(
    "CliOnboardingWorkLocationApplyInput",
    OnboardingWorkLocationApplyInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
ContactCorrectionCliInput = strict_input_from(
    "CliContactCorrectionInput",
    ContactCorrectionInput,
    extra_fields={"intake_id": (PositiveId, ...)},
)
EducationCorrectionCliInput = strict_input_from(
    "CliEducationCorrectionInput",
    EducationCorrectionInput,
    extra_fields={"intake_id": (PositiveId, ...)},
)
ProfileCorrectionCliInput = strict_input_from(
    "CliMaterialProfileCorrectionInput",
    MaterialProfileCorrectionInput,
    extra_fields={
        "intake_id": (PositiveId, ...),
        "category": (MaterialProfileCategory, ...),
    },
)
OnboardingContractExportCliInput = strict_input_from(
    "CliLocalContractExportInput", LocalContractExportInput
)
OnboardingContractRecoverCliInput = strict_input_from(
    "CliLocalContractRecoveryInput",
    LocalContractRecoveryInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingContractVerifyRetryCliInput = strict_input_from(
    "CliLocalContractRetryInput",
    LocalContractRetryInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingContractRelaunchCliInput = strict_input_from(
    "CliLocalContractRelaunchInput",
    LocalContractRelaunchInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingContractTerminationCliInput = strict_input_from(
    "CliLocalContractTerminationInput",
    LocalContractTerminationInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
OnboardingContractTermsCliInput = strict_input_from(
    "CliLocalContractTermsInput",
    LocalContractTermsInput,
    extra_fields={"onboarding_id": (PositiveId, ...)},
)
HistoricalContractExportCliInput = strict_input_from(
    "CliHistoricalContractExportInput", HistoricalContractExportInput
)
HistoricalContractCreateCliInput = strict_input_from(
    "CliHistoricalContractCreateInput",
    HistoricalContractInput,
    extra_fields={"file": (str | None, None)},
)
HistoricalContractUpdateCliInput = strict_input_from(
    "CliHistoricalContractUpdateInput",
    HistoricalContractUpdateInput,
    extra_fields={"contract_id": (PositiveId, ...), "file": (str | None, None)},
)
HistoricalContractStateCliInput = strict_input_from(
    "CliHistoricalContractStateInput",
    HistoricalContractStateInput,
    extra_fields={"contract_id": (PositiveId, ...)},
)
RenewalConfirmerCliInput = strict_input_from(
    "CliRenewalConfirmerInput",
    RenewalConfirmerInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalSigningCliInput = strict_input_from(
    "CliRenewalSigningActionInput",
    RenewalSigningActionInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalTransferCliInput = strict_input_from(
    "CliContractRenewalTransferInput",
    ContractRenewalTransferInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalEmployeeDecisionCliInput = strict_input_from(
    "CliContractRenewalEmployeeDecisionInput",
    ContractRenewalEmployeeDecisionInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalPmDecisionCliInput = strict_input_from(
    "CliContractRenewalPmDecisionInput",
    ContractRenewalPmDecisionInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalRestartCliInput = strict_input_from(
    "CliContractRenewalRestartInput",
    ContractRenewalRestartInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalManualResultCliInput = strict_input_from(
    "CliContractRenewalManualResultInput",
    ContractRenewalManualResultInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)
RenewalManualCompleteCliInput = strict_input_from(
    "CliContractRenewalManualCompleteInput",
    ContractRenewalManualCompleteInput,
    extra_fields={"renewal_id": (PositiveId, ...)},
)

OnboardingListOut = list_output(LocalOnboardingRow, name="CliOnboardingListOut")
RegistrationOptionsOut = list_output(LocalRegistrationOption, name="CliRegistrationOptionsOut")
AnomalyListOut = list_output(OnboardingAnomalyView, name="CliOnboardingAnomalyListOut")
HandoffListOut = list_output(OnboardingHandoffView, name="CliOnboardingHandoffListOut")
OfferSourceListOut = list_output(MaterialOfferSource, name="CliMaterialOfferSourceListOut")
OnboardingContractListOut = list_output(
    LocalOnboardingContractRow, name="CliOnboardingContractListOut"
)
HistoricalContractPeopleOut = list_output(
    HistoricalContractPersonOption, name="CliHistoricalContractPeopleOut"
)


# ---------------------------------------------------------------------------
# Operation Specifications (64 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "hr.onboarding.list",
        "hr:onboarding:read",
        OnboardingListInput,
        OnboardingListOut,
        f"GET {_PREFIX}onboarding-samples",
        domain="hr",
        group="hr",
        title_zh="查询入职办理列表",
    ),
    read_spec(
        "hr.onboarding.page",
        "hr:onboarding:read",
        OnboardingPageInput,
        LocalOnboardingAccountPage,
        f"GET {_PREFIX}onboarding-samples/page",
        domain="hr",
        group="hr",
        title_zh="分页查询入职办理台账",
    ),
    read_spec(
        "hr.onboarding.anomalies.list",
        "hr:onboarding:read",
        OnboardingIdInput,
        AnomalyListOut,
        f"GET {_PREFIX}onboarding-cases/{{onboarding_id}}/anomalies",
        domain="hr",
        group="hr",
        title_zh="查询入职个案异常列表",
    ),
    read_spec(
        "hr.onboarding.preparation.get",
        "hr:onboarding:read",
        OnboardingIdInput,
        OnboardingPreparation,
        f"GET {_PREFIX}onboarding-cases/{{onboarding_id}}/preparation",
        domain="hr",
        group="hr",
        title_zh="查看入职准备资料",
    ),
    read_spec(
        "hr.onboarding.preparation.options",
        "hr:onboarding:read",
        OnboardingRegistrationOptionsInput,
        RegistrationOptionsOut,
        f"GET {_PREFIX}onboarding-cases/{{onboarding_id}}/preparation/options",
        domain="hr",
        group="hr",
        title_zh="查询入职准备选项",
    ),
    read_spec(
        "hr.onboarding.handoffs",
        "hr:onboarding:read",
        OnboardingHandoffsInput,
        HandoffListOut,
        f"GET {_PREFIX}onboarding-handoffs",
        domain="hr",
        group="hr",
        title_zh="查询入职交接单列表",
    ),
    read_spec(
        "hr.onboarding.work-location.get",
        "hr:onboarding:read",
        OnboardingIdInput,
        OnboardingWorkLocationOut,
        f"GET {_PREFIX}onboarding/{{onboarding_id}}/work-location",
        domain="hr",
        group="hr",
        title_zh="查看入职工作地点配置",
    ),
    read_spec(
        "hr.onboarding-material.offer-sources.list",
        "hr:onboarding-material:read",
        OfferSourceSearchInput,
        OfferSourceListOut,
        f"GET {_PREFIX}onboarding-materials/offer-sources",
        domain="hr",
        group="hr",
        title_zh="查询入职材料 Offer 源表",
    ),
    read_spec(
        "hr.onboarding-material.submissions.list",
        "hr:onboarding-material:sensitive:read",
        MaterialSubmissionsInput,
        MaterialReviewPage,
        f"GET {_PREFIX}onboarding-materials/submissions",
        domain="hr",
        group="hr",
        title_zh="查询已提交入职材料审核列表（敏感）",
        pagination_mode="none",
    ),
    read_spec(
        "hr.onboarding-material.get",
        "hr:onboarding-material:sensitive:read",
        IntakeIdInput,
        SubmittedMaterial,
        f"GET {_PREFIX}onboarding-materials/{{intake_id}}/",
        domain="hr",
        group="hr",
        title_zh="查看已提交入职材料详情（敏感）",
    ),
    read_spec(
        "hr.onboarding-material.sensitive.reveal",
        "hr:onboarding-material:sensitive:read",
        IntakeIdInput,
        OnboardingMaterialSensitiveRevealOut,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/sensitive/reveal",
        domain="hr",
        group="hr",
        title_zh="受控查看入职材料证件号与银行卡号明文（敏感）",
    ),
    write_spec(
        "hr.onboarding-material.delete",
        "hr:onboarding-material:write",
        OnboardingMaterialDeleteCliInput,
        OnboardingMaterialDeleteOut,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/delete",
        domain="hr",
        group="hr",
        title_zh="删除未关联入职清单和人员档案的孤立入职资料",
    ),
    read_spec(
        "hr.onboarding-material.contact-corrections.list",
        "hr:onboarding-material:sensitive:read",
        IntakeHistoryInput,
        ContactCorrectionHistory,
        f"GET {_PREFIX}onboarding-materials/{{intake_id}}/corrections",
        domain="hr",
        group="hr",
        title_zh="查看入职材料联系方式更正记录（敏感）",
        pagination_mode="none",
    ),
    read_spec(
        "hr.onboarding-material.education-corrections.list",
        "hr:onboarding-material:sensitive:read",
        IntakeHistoryInput,
        ContactCorrectionHistory,
        f"GET {_PREFIX}onboarding-materials/{{intake_id}}/education-corrections",
        domain="hr",
        group="hr",
        title_zh="查看入职材料学历更正记录（敏感）",
        pagination_mode="none",
    ),
    read_spec(
        "hr.onboarding-material.profile-corrections.list",
        "hr:onboarding-material:sensitive:read",
        IntakeProfileHistoryInput,
        ContactCorrectionHistory,
        f"GET {_PREFIX}onboarding-materials/{{intake_id}}/profile-corrections/{{category}}",
        domain="hr",
        group="hr",
        title_zh="查看入职材料档案项更正记录（敏感）",
        pagination_mode="none",
    ),
    read_spec(
        "hr.onboarding-material.attachment-corrections.list",
        "hr:onboarding-material:sensitive:read",
        IntakeAttachmentHistoryInput,
        ContactCorrectionHistory,
        f"GET {_PREFIX}onboarding-materials/{{intake_id}}/attachment-corrections",
        domain="hr",
        group="hr",
        title_zh="查看入职材料附件更正记录（敏感）",
        pagination_mode="none",
    ),
    read_spec(
        "hr.onboarding-contract.list",
        "hr:contract:read",
        OnboardingContractListInput,
        OnboardingContractListOut,
        f"GET {_PREFIX}onboarding-contract-samples",
        domain="hr",
        group="hr",
        title_zh="查询入职合同列表",
    ),
    read_spec(
        "hr.onboarding-contract.page",
        "hr:contract:read",
        OnboardingContractPageInput,
        LocalOnboardingContractPage,
        f"GET {_PREFIX}onboarding-contract-samples/page",
        domain="hr",
        group="hr",
        title_zh="分页查询入职合同台账",
    ),
    read_spec(
        "hr.historical-contract.list",
        "hr:contract:read",
        HistoricalContractListInput,
        HistoricalContractPage,
        f"GET {_PREFIX}historical-contracts",
        domain="hr",
        group="hr",
        title_zh="查询历史合同台账",
        pagination_mode="none",
    ),
    read_spec(
        "hr.historical-contract.people",
        "hr:contract:read",
        HistoricalContractPeopleInput,
        HistoricalContractPeopleOut,
        f"GET {_PREFIX}historical-contracts/people",
        domain="hr",
        group="hr",
        title_zh="查询历史合同可选人员",
    ),
    read_spec(
        "hr.historical-contract.changes",
        "hr:contract:read",
        HistoricalContractChangesInput,
        HistoricalContractChangePage,
        f"GET {_PREFIX}historical-contracts/{{contract_id}}/changes",
        domain="hr",
        group="hr",
        title_zh="查看历史合同变更记录",
        pagination_mode="none",
    ),
    read_spec(
        "hr.renewal.list",
        "hr:renewal:read",
        RenewalListInput,
        paged_output(ContractRenewalPage),
        f"GET {_PREFIX}contract-renewals",
        domain="hr",
        group="hr",
        title_zh="查询合同续签列表",
        pagination_mode="offset",
    ),
    read_spec(
        "hr.renewal.get",
        "hr:renewal:read",
        RenewalIdInput,
        ContractRenewalDetail,
        f"GET {_PREFIX}contract-renewals/{{renewal_id}}",
        domain="hr",
        group="hr",
        title_zh="查看合同续签详情",
    ),
    read_spec(
        "hr.onboarding-material.offer-sources.sync.status",
        "hr:onboarding-material:read",
        OfferSyncJobIdInput,
        OnboardingOfferSourceSyncOut,
        f"GET {_PREFIX}onboarding-materials/offer-sources/sync/{{job_id}}",
        domain="hr",
        group="hr",
        title_zh="查询入职材料 Offer 源表同步任务状态",
    ),
)

_DOWNLOAD_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.onboarding-contract.pdf",
        ("hr", "onboarding-contract", "pdf"),
        "hr:contract:original:read",
        OnboardingIdInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/pdf",
        domain="hr",
        group="hr",
        title_zh="下载入职合同原件 PDF（敏感）",
        transport="download",
        binary_spec={"max_bytes": 50_000_000},
    ),
    OperationSpec(
        "hr.onboarding-contract.export",
        ("hr", "onboarding-contract", "export"),
        "hr:contract:original:read",
        OnboardingContractExportCliInput,
        BinaryDownloadOut,
        f"POST {_PREFIX}onboarding-contract-samples/export",
        domain="hr",
        group="hr",
        title_zh="批量导出入职合同 ZIP（敏感）",
        transport="export",
        binary_spec={"max_bytes": 100_000_000},
    ),
    OperationSpec(
        "hr.historical-contract.pdf",
        ("hr", "historical-contract", "pdf"),
        "hr:contract:original:read",
        HistoricalContractPdfInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}historical-contracts/{{contract_id}}/pdf",
        domain="hr",
        group="hr",
        title_zh="下载历史合同原件 PDF（敏感）",
        transport="download",
        binary_spec={"max_bytes": 50_000_000},
    ),
    OperationSpec(
        "hr.historical-contract.export",
        ("hr", "historical-contract", "export"),
        "hr:contract:original:read",
        HistoricalContractExportCliInput,
        BinaryDownloadOut,
        f"POST {_PREFIX}historical-contracts/export",
        domain="hr",
        group="hr",
        title_zh="批量导出历史合同 ZIP（敏感）",
        transport="export",
        binary_spec={"max_bytes": 100_000_000},
    ),
    OperationSpec(
        "hr.renewal.pdf",
        ("hr", "renewal", "pdf"),
        "hr:renewal:original:read",
        RenewalPdfInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}contract-renewals/{{renewal_id}}/pdf",
        domain="hr",
        group="hr",
        title_zh="下载续签合同原件 PDF（敏感）",
        transport="download",
        binary_spec={"max_bytes": 50_000_000},
    ),
)

_UPLOAD_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.onboarding-material.attachment-corrections.create",
        ("hr", "onboarding-material", "attachment-corrections", "create"),
        "hr:onboarding-material:write",
        IntakeAttachmentCorrectionUploadInput,
        AttachmentCorrectionReceipt,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/attachment-corrections",
        domain="hr",
        group="hr",
        title_zh="上传更正入职材料附件",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 20 * 1024 * 1024},
    ),
    OperationSpec(
        "hr.historical-contract.create",
        ("hr", "historical-contract", "create"),
        "hr:contract:write",
        HistoricalContractCreateCliInput,
        HistoricalContractCreated,
        f"POST {_PREFIX}historical-contracts",
        domain="hr",
        group="hr",
        title_zh="新增历史合同台账（可选上传 PDF 原件）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": True},
    ),
    OperationSpec(
        "hr.historical-contract.update",
        ("hr", "historical-contract", "update"),
        "hr:contract:write",
        HistoricalContractUpdateCliInput,
        HistoricalContractCreated,
        f"POST {_PREFIX}historical-contracts/{{contract_id}}/update",
        domain="hr",
        group="hr",
        title_zh="更正历史合同台账（可选替换 PDF 原件）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": True},
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.onboarding.anomalies.refresh",
        "hr:onboarding:write",
        AnomalyRefreshInput,
        AnomalyListOut,
        f"POST {_PREFIX}onboarding-anomalies/refresh",
        domain="hr",
        group="hr",
        title_zh="刷新入职异常扫描",
    ),
    write_spec(
        "hr.onboarding.anomalies.recheck",
        "hr:onboarding:write",
        AnomalyIdInput,
        OnboardingAnomalyView,
        f"POST {_PREFIX}onboarding-anomalies/{{anomaly_id}}/recheck",
        domain="hr",
        group="hr",
        title_zh="复检入职异常",
    ),
    write_spec(
        "hr.onboarding.anomalies.resolve",
        "hr:onboarding:write",
        AnomalyIdInput,
        OnboardingAnomalyView,
        f"POST {_PREFIX}onboarding-anomalies/{{anomaly_id}}/resolve",
        domain="hr",
        group="hr",
        title_zh="处置入职异常",
    ),
    write_spec(
        "hr.onboarding.preparation.save",
        "hr:onboarding:write",
        OnboardingPrepSaveCliInput,
        OnboardingPreparation,
        f"PUT {_PREFIX}onboarding-cases/{{onboarding_id}}/preparation",
        domain="hr",
        group="hr",
        title_zh="保存入职准备资料",
    ),
    write_spec(
        "hr.onboarding.work-location.save",
        "hr:onboarding:write",
        OnboardingWorkLocSaveCliInput,
        OnboardingWorkLocationOut,
        f"PUT {_PREFIX}onboarding/{{onboarding_id}}/work-location",
        domain="hr",
        group="hr",
        title_zh="保存入职工作地点草稿",
    ),
    write_spec(
        "hr.onboarding-material.offer-sources.link",
        "hr:onboarding-material:write",
        OfferSourceIdInput,
        MaterialIntakeLink,
        f"POST {_PREFIX}onboarding-materials/offer-sources/{{source_id}}/link",
        domain="hr",
        group="hr",
        title_zh="为 Offer 源发放材料填报链接",
    ),
    write_spec(
        "hr.onboarding-material.manual-link",
        "hr:onboarding-material:write",
        EmptyInput,
        MaterialIntakeLink,
        f"POST {_PREFIX}onboarding-materials/manual-link",
        domain="hr",
        group="hr",
        title_zh="生成手工入职材料填报链接",
    ),
    write_spec(
        "hr.onboarding-material.retry-match",
        "hr:onboarding-material:write",
        IntakeIdInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/retry-match",
        domain="hr",
        group="hr",
        title_zh="重试入职材料匹配",
    ),
    write_spec(
        "hr.onboarding-material.retry-match-result",
        "hr:onboarding-material:write",
        IntakeIdInput,
        MaterialMatchResult,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/retry-match-result",
        domain="hr",
        group="hr",
        title_zh="重试入职材料匹配并返回详细结果",
    ),
    write_spec(
        "hr.onboarding-material.contact-corrections.create",
        "hr:onboarding-material:write",
        ContactCorrectionCliInput,
        ContactCorrectionReceipt,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/corrections",
        domain="hr",
        group="hr",
        title_zh="更正入职材料联系方式",
    ),
    write_spec(
        "hr.onboarding-material.education-corrections.create",
        "hr:onboarding-material:write",
        EducationCorrectionCliInput,
        ContactCorrectionReceipt,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/education-corrections",
        domain="hr",
        group="hr",
        title_zh="更正入职材料学历信息",
    ),
    write_spec(
        "hr.renewal.discover",
        "hr:renewal:write",
        EmptyInput,
        ContractRenewalDiscoveryResult,
        f"POST {_PREFIX}contract-renewals/discover",
        domain="hr",
        group="hr",
        title_zh="扫描发现待续签合同",
    ),
    write_spec(
        "hr.renewal.confirmer.assign",
        "hr:renewal:write",
        RenewalConfirmerCliInput,
        RenewalActionResult,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/confirmer",
        domain="hr",
        group="hr",
        title_zh="指派合同续签确认人",
        async_mode="job",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.onboarding.company-account.request",
        "hr:onboarding:write",
        OnboardingIdInput,
        CompanyAccountRequestOut,
        f"POST {_PREFIX}onboarding-cases/{{onboarding_id}}/company-account",
        domain="hr",
        group="hr",
        title_zh="发起入职公司账号申请（异步）",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "hr.onboarding-material.offer-sources.sync",
        "hr:onboarding-material:write",
        EmptyInput,
        OnboardingOfferSourceSyncOut,
        f"POST {_PREFIX}onboarding-materials/offer-sources/sync",
        domain="hr",
        group="hr",
        title_zh="同步入职材料 Offer 源表",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-material.profile-corrections.create",
        "hr:onboarding-material:write",
        ProfileCorrectionCliInput,
        ContactCorrectionReceipt,
        f"POST {_PREFIX}onboarding-materials/{{intake_id}}/profile-corrections/{{category}}",
        domain="hr",
        group="hr",
        title_zh="更正入职材料档案分类字段",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding.exit",
        "hr:onboarding:register",
        OnboardingExitCliInput,
        LocalOnboardingExit,
        f"POST {_PREFIX}onboarding-samples/{{onboarding_id}}/exit",
        domain="hr",
        group="hr",
        title_zh="办理入职退出/放弃入职",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding.registration.retry",
        "hr:onboarding:register",
        OnboardingRegRetryCliInput,
        FormalRegistrationResult,
        f"POST {_PREFIX}onboarding-cases/{{onboarding_id}}/registration/retry",
        domain="hr",
        group="hr",
        title_zh="重试正式入职建档",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding.work-location.apply",
        "hr:onboarding:register",
        OnboardingWorkLocApplyCliInput,
        OnboardingWorkLocationOut,
        f"POST {_PREFIX}onboarding/{{onboarding_id}}/work-location/apply",
        domain="hr",
        group="hr",
        title_zh="确认生效入职工作地点",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-contract.recover-task",
        "hr:contract:manage",
        OnboardingContractRecoverCliInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/recover-task",
        domain="hr",
        group="hr",
        title_zh="恢复入职合同签署任务",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-contract.verify-retry",
        "hr:contract:manage",
        OnboardingContractVerifyRetryCliInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/verify-retry",
        domain="hr",
        group="hr",
        title_zh="核验通过并允许重发入职合同",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-contract.relaunch",
        "hr:contract:manage",
        OnboardingContractRelaunchCliInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/relaunch",
        domain="hr",
        group="hr",
        title_zh="重新发起终态入职合同签署",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-contract.termination",
        "hr:contract:manage",
        OnboardingContractTerminationCliInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/termination",
        domain="hr",
        group="hr",
        title_zh="登记入职合同终止",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.onboarding-contract.terms",
        "hr:contract:manage",
        OnboardingContractTermsCliInput,
        OkFlagOut,
        f"POST {_PREFIX}onboarding-contract-samples/{{onboarding_id}}/terms",
        domain="hr",
        group="hr",
        title_zh="登记入职合同期限条款",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.historical-contract.delete",
        "hr:contract:manage",
        HistoricalContractStateCliInput,
        HistoricalContractCreated,
        f"POST {_PREFIX}historical-contracts/{{contract_id}}/delete",
        domain="hr",
        group="hr",
        title_zh="删除历史合同台账记录",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.historical-contract.restore",
        "hr:contract:manage",
        HistoricalContractStateCliInput,
        HistoricalContractCreated,
        f"POST {_PREFIX}historical-contracts/{{contract_id}}/restore",
        domain="hr",
        group="hr",
        title_zh="恢复已删除历史合同台账记录",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.signing",
        "hr:renewal:manage",
        RenewalSigningCliInput,
        RenewalActionResult,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/signing",
        domain="hr",
        group="hr",
        title_zh="发起或管理续签电子签署",
        confirmation_mode="session",
        async_mode="job",
    ),
    write_spec(
        "hr.renewal.transfer-to-hr",
        "hr:renewal:manage",
        RenewalTransferCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/transfer-to-hr",
        domain="hr",
        group="hr",
        title_zh="将合同续签转交 HR 处理",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.employee-decision",
        "hr:renewal:manage",
        RenewalEmployeeDecisionCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/employee-decision",
        domain="hr",
        group="hr",
        title_zh="登记员工合同续签决定",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.pm-decision",
        "hr:renewal:manage",
        RenewalPmDecisionCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/pm-decision",
        domain="hr",
        group="hr",
        title_zh="登记项目经理合同续签决定",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.restart",
        "hr:renewal:manage",
        RenewalRestartCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/restart",
        domain="hr",
        group="hr",
        title_zh="重启合同续签流程",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.manual-result",
        "hr:renewal:manage",
        RenewalManualResultCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/manual-result",
        domain="hr",
        group="hr",
        title_zh="人工登记合同续签结果",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.renewal.manual-complete",
        "hr:renewal:manage",
        RenewalManualCompleteCliInput,
        ContractRenewalDetail,
        f"POST {_PREFIX}contract-renewals/{{renewal_id}}/manual-complete",
        domain="hr",
        group="hr",
        title_zh="凭历史合同人工办结合同续签",
        confirmation_mode="session",
    ),
)

_DISABLED_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.onboarding.registration-options",
        ("hr", "onboarding", "registration-options"),
        "hr:onboarding:read",
        OnboardingRegistrationOptionsInput,
        RegistrationOptionsOut,
        f"GET {_PREFIX}onboarding-samples/{{onboarding_id}}/registration-options",
        domain="hr",
        group="hr",
        title_zh="查询入职登记可选项（仅本地样本调试）",
        risk="read",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason="该命令仅用于本地样本测试环境，生产 CLI 请使用 hr onboarding preparation options",
    ),
    OperationSpec(
        "hr.onboarding.register",
        ("hr", "onboarding", "register"),
        "hr:onboarding:register",
        OnboardingRegisterCliInput,
        LocalOnboardingRegistrationResult,
        f"POST {_PREFIX}onboarding-samples/{{onboarding_id}}/register",
        domain="hr",
        group="hr",
        title_zh="办理正式入职登记建档（仅本地样本调试）",
        risk="write",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason="该命令仅用于本地样本测试环境，生产 CLI 不开放",
        confirmation_mode="session",
    ),
)

SPECS: tuple[OperationSpec, ...] = (
    _READ_SPECS
    + _DOWNLOAD_SPECS
    + _UPLOAD_SPECS
    + _WRITE_SPECS
    + _SENSITIVE_SPECS
    + _DISABLED_SPECS
)
SPECS_BY_ID = {spec.command_id: spec for spec in SPECS}
COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)

_DECISION_PARTICIPANTS = {
    "hr.renewal.employee-decision": "employee",
    "hr.renewal.pm-decision": "pm",
}


def _require_onboarding_visible(actor, onboarding_id: int):
    from ninja.errors import HttpError

    from . import services

    rows = services.list_local_onboarding_accounts(actor, onboarding_id=onboarding_id)
    if not rows:
        raise HttpError(404, "入职个案不存在或当前无权访问")
    return rows[0]


def _require_onboarding_contract_visible(actor, onboarding_id: int):
    from ninja.errors import HttpError

    from . import services

    rows = services.list_local_onboarding_contracts(actor)
    for row in rows:
        row_oid = (
            row.get("onboarding_id")
            if isinstance(row, dict)
            else getattr(row, "onboarding_id", None)
        )
        if row_oid == onboarding_id:
            return row
    raise HttpError(404, "入职合同记录不存在或当前无权访问")


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def handle_read(actor, command_id: str, params: dict):
    from ninja.errors import HttpError

    from . import services

    if command_id == "hr.onboarding.list":
        items = services.list_local_onboarding_accounts(
            actor, person_id=params.get("person_id"), onboarding_id=params.get("onboarding_id")
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding.page":
        return services.list_local_onboarding_account_page(actor, **params)
    if command_id == "hr.onboarding.registration-options":
        items = services.local_registration_options(
            actor,
            params["onboarding_id"],
            kind=params["kind"],
            department_id=params.get("department_id"),
            search=params.get("search", ""),
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding.anomalies.list":
        items = services.list_onboarding_anomalies(actor, params["onboarding_id"])
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding.preparation.get":
        return services.onboarding_preparation(actor, params["onboarding_id"])
    if command_id == "hr.onboarding.preparation.options":
        items = services.onboarding_preparation_options(
            actor,
            params["onboarding_id"],
            kind=params["kind"],
            department_id=params.get("department_id"),
            search=params.get("search", ""),
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding.handoffs":
        items = services.list_onboarding_handoffs(
            actor, project_id=params.get("project_id"), onboarding_id=params.get("onboarding_id")
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding.work-location.get":
        return services.onboarding_work_location(actor, params["onboarding_id"])
    if command_id == "hr.onboarding-material.offer-sources.list":
        items = services.material_offer_sources(
            actor, search=params.get("search", "").strip()[:255]
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding-material.submissions.list":
        return services.list_submitted_materials(
            actor,
            status=params.get("status", "REVIEW"),
            search=params.get("search", "").strip()[:255],
            offset=params.get("offset", 0),
        )
    if command_id == "hr.onboarding-material.get":
        return services.submitted_material_detail(actor, params["intake_id"])
    if command_id == "hr.onboarding-material.sensitive.reveal":
        return services.reveal_submitted_material_sensitive(actor, params["intake_id"])
    if command_id == "hr.onboarding-material.contact-corrections.list":
        return services.contact_correction_history(
            actor, params["intake_id"], offset=params.get("offset", 0)
        )
    if command_id == "hr.onboarding-material.education-corrections.list":
        return services.education_correction_history(
            actor, params["intake_id"], offset=params.get("offset", 0)
        )
    if command_id == "hr.onboarding-material.profile-corrections.list":
        return services.material_profile_correction_history(
            actor, params["intake_id"], category=params["category"], offset=params.get("offset", 0)
        )
    if command_id == "hr.onboarding-material.attachment-corrections.list":
        return services.attachment_history(
            actor, params["intake_id"], field=params["field"], offset=params.get("offset", 0)
        )
    if command_id == "hr.onboarding-contract.list":
        items = services.list_local_onboarding_contracts(actor, person_id=params.get("person_id"))
        return {"items": items, "count": len(items)}
    if command_id == "hr.onboarding-contract.page":
        return services.list_local_onboarding_contract_page(actor, **params)
    if command_id == "hr.historical-contract.list":
        return services.list_historical_contracts(
            actor,
            search=params.get("search", "").strip()[:200],
            offset=params.get("offset", 0),
            person_id=params.get("person_id"),
            include_deleted=bool(params.get("include_deleted", False)),
            contract_type=params.get("contract_type", "").strip()[:100],
            signing_status=params.get("signing_status"),
            execution_state=params.get("execution_state", "").strip()[:32],
        )
    if command_id == "hr.historical-contract.people":
        items = services.historical_contract_people(
            actor, search=params.get("search", "").strip()[:200]
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.historical-contract.changes":
        return services.list_historical_contract_changes(
            actor, params["contract_id"], offset=params.get("offset", 0)
        )
    if command_id == "hr.renewal.list":
        start = params.get("original_ends_from")
        end = params.get("original_ends_to")
        if start and end and start > end:
            raise HttpError(422, "原合同到期日期起点不能晚于终点")
        page = services.contract_renewals_page(
            actor,
            search=params.get("search", "").strip()[:200],
            stage=params.get("stage", "").strip()[:32],
            employee_type=params.get("employee_type", "").strip()[:32],
            original_ends_from=start,
            original_ends_to=end,
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
        return with_pagination(page, params)
    if command_id == "hr.renewal.get":
        return services.restricted_renewal_detail(
            services.contract_renewal_detail(actor, params["renewal_id"])
        )
    if command_id == "hr.onboarding-material.offer-sources.sync.status":
        return services.onboarding_offer_sync_status_action(actor, params["job_id"])
    raise ValueError(f"Unknown hr onboarding/contracts read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.onboarding-contract.pdf":
        return services.view_local_onboarding_contract_pdf(actor, params["onboarding_id"])
    if command_id == "hr.onboarding-contract.export":
        return services.export_local_onboarding_contracts(actor, params["onboarding_ids"])
    if command_id == "hr.historical-contract.pdf":
        return services.view_historical_contract_pdf(
            actor,
            params["contract_id"],
            download=bool(params.get("download", True)),
            version=params.get("version"),
        )
    if command_id == "hr.historical-contract.export":
        return services.export_historical_contracts(actor, params["contract_ids"])
    if command_id == "hr.renewal.pdf":
        return services.renewal_pdf(
            actor, params["renewal_id"], download=bool(params.get("download", False))
        )
    raise ValueError(f"Unknown hr onboarding/contracts download: {command_id}")


def handle_upload_with_reference(actor, command_id: str, params: dict, *, upload):
    from . import services

    if command_id == "hr.onboarding-material.attachment-corrections.create":
        out = services.correct_material_attachment(
            actor,
            params["intake_id"],
            field=params["field"],
            expected_version=params["expected_version"],
            reason=params["reason"],
            request_id=params["request_id"],
            uploaded=upload,
        )
        return {"intake_id": params["intake_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.historical-contract.create":
        body = {k: v for k, v in params.items() if k != "file"}
        out = services.add_historical_contract(
            actor, HistoricalContractInput.model_validate(body), upload
        )
        cid = out["id"] if isinstance(out, dict) else out.id
        return {"contract_id": cid, "snapshot": to_json_safe(out)}, out
    if command_id == "hr.historical-contract.update":
        body = {k: v for k, v in params.items() if k not in {"contract_id", "file"}}
        out = services.update_historical_contract(
            actor,
            params["contract_id"],
            HistoricalContractUpdateInput.model_validate(body),
            upload,
        )
        return {"contract_id": params["contract_id"], "snapshot": to_json_safe(out)}, out
    raise ValueError(f"Unknown hr onboarding/contracts upload: {command_id}")


def handle_upload_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.onboarding-material.attachment-corrections.create":
        services.submitted_material_detail(actor, reference["intake_id"])
        return reference["snapshot"]
    if command_id in {"hr.historical-contract.create", "hr.historical-contract.update"}:
        services.list_historical_contract_changes(actor, reference["contract_id"], offset=0)
        return reference["snapshot"]
    raise ValueError(f"Unknown hr onboarding/contracts upload result: {command_id}")


def handle_upload(actor, command_id: str, params: dict, *, upload):
    _, out = handle_upload_with_reference(actor, command_id, params, upload=upload)
    return out


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.onboarding.anomalies.refresh":
        items = services.refresh_onboarding_anomalies(actor, run_date=params.get("run_date"))
        out = {"items": items, "count": len(items)}
        return {"count": len(items), "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding.anomalies.recheck":
        out = services.recheck_onboarding_anomaly(actor, params["anomaly_id"])
        return {"anomaly_id": params["anomaly_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding.anomalies.resolve":
        out = services.resolve_onboarding_anomaly(actor, params["anomaly_id"])
        return {"anomaly_id": params["anomaly_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding.preparation.save":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        out = services.save_onboarding_preparation(
            actor, params["onboarding_id"], OnboardingPreparationInput.model_validate(body)
        )
        return {"onboarding_id": params["onboarding_id"]}, out
    if command_id == "hr.onboarding.work-location.save":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        out = services.save_onboarding_work_location(actor, params["onboarding_id"], body)
        return {"onboarding_id": params["onboarding_id"]}, out
    if command_id == "hr.onboarding-material.offer-sources.link":
        out = services.issue_offer_material_link(actor, params["source_id"])
        expires_at = (
            out.get("expires_at") if isinstance(out, dict) else getattr(out, "expires_at", None)
        )
        # Never persist intake URL tokens in CommandExecution.result_reference
        return {"source_id": params["source_id"], "expires_at": to_json_safe(expires_at)}, out
    if command_id == "hr.onboarding-material.manual-link":
        out = services.issue_manual_material_link(actor)
        expires_at = (
            out.get("expires_at") if isinstance(out, dict) else getattr(out, "expires_at", None)
        )
        return {"manual": True, "expires_at": to_json_safe(expires_at)}, out
    if command_id == "hr.onboarding-material.retry-match":
        ok = bool(services.retry_material_match(actor, params["intake_id"]))
        return {"intake_id": params["intake_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.onboarding-material.retry-match-result":
        out = services.retry_material_match_result(actor, params["intake_id"])
        return {"intake_id": params["intake_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding-material.delete":
        out = services.delete_unlinked_onboarding_material(
            actor, params["intake_id"], reason=params["reason"]
        )
        return {
            "intake_id": out["intake_id"],
            "receipt_deleted": bool(out["receipt_deleted"]),
            "offer_source_deleted": bool(out["offer_source_deleted"]),
        }, out
    if command_id == "hr.onboarding-material.contact-corrections.create":
        body = {k: v for k, v in params.items() if k != "intake_id"}
        out = services.correct_material_contacts(
            actor, params["intake_id"], ContactCorrectionInput.model_validate(body)
        )
        return {"intake_id": params["intake_id"], "version": out["version"]}, out
    if command_id == "hr.onboarding-material.education-corrections.create":
        body = {k: v for k, v in params.items() if k != "intake_id"}
        out = services.correct_material_education(
            actor, params["intake_id"], EducationCorrectionInput.model_validate(body)
        )
        return {"intake_id": params["intake_id"], "version": out["version"]}, out
    if command_id == "hr.renewal.discover":
        out = services.discover_contract_renewals(actor)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.renewal.confirmer.assign":
        body = {k: v for k, v in params.items() if k != "renewal_id"}
        out = services.assign_renewal_confirmer(actor, params["renewal_id"], **body)
        receipt = {"queued": out["queued"]}
        return {"renewal_id": params["renewal_id"], "snapshot": receipt}, receipt
    raise ValueError(f"Unknown hr onboarding/contracts write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.onboarding.anomalies.refresh":
        services.list_local_onboarding_accounts(actor)
        return reference["snapshot"]
    if command_id in {"hr.onboarding.anomalies.recheck", "hr.onboarding.anomalies.resolve"}:
        services.list_local_onboarding_accounts(actor)
        return reference["snapshot"]
    if command_id == "hr.onboarding.preparation.save":
        return services.onboarding_preparation(actor, reference["onboarding_id"])
    if command_id == "hr.onboarding.work-location.save":
        return services.onboarding_work_location(actor, reference["onboarding_id"])
    if command_id in {
        "hr.onboarding-material.offer-sources.link",
        "hr.onboarding-material.manual-link",
    }:
        services.material_offer_sources(actor, search="")
        return {
            "path": "[redacted-on-replay-reissue-if-needed]",
            "expires_at": reference.get("expires_at"),
        }
    if command_id == "hr.onboarding-material.retry-match":
        services.submitted_material_detail(actor, reference["intake_id"])
        return {"ok": bool(reference.get("ok", True))}
    if command_id == "hr.onboarding-material.retry-match-result":
        services.submitted_material_detail(actor, reference["intake_id"])
        return reference["snapshot"]
    if command_id == "hr.onboarding-material.delete":
        return {
            "deleted": True,
            "intake_id": reference["intake_id"],
            "receipt_deleted": bool(reference.get("receipt_deleted")),
            "offer_source_deleted": bool(reference.get("offer_source_deleted")),
        }
    if command_id in {
        "hr.onboarding-material.contact-corrections.create",
        "hr.onboarding-material.education-corrections.create",
    }:
        detail = services.submitted_material_detail(actor, reference["intake_id"])
        return {"version": reference["version"], "material_check": detail["material_check"]}
    if command_id == "hr.renewal.discover":
        services.contract_renewals_page(actor, limit=1)
        return reference["snapshot"]
    if command_id == "hr.renewal.confirmer.assign":
        services.contract_renewal_detail(actor, reference["renewal_id"])
        return {"queued": reference["snapshot"]["queued"]}
    raise ValueError(f"Unknown hr onboarding/contracts write result: {command_id}")


def handle_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from django.core.exceptions import PermissionDenied

    from . import services
    from .use_cases.onboarding_access import (
        permits_material_review,
        permits_offer_material_issuance,
    )

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "hr.onboarding-material.offer-sources.sync":
        if not (permits_material_review(actor) or permits_offer_material_issuance(actor)):
            raise PermissionDenied
        impact = {"command_id": command_id}
        return build_sensitive_preview(
            params,
            summary="同步入职材料 Offer 源表",
            impact=impact,
            target_type="onboarding_offer_source",
            target_id="sync",
            bindings={"command_id": command_id},
        )
    if command_id == "hr.onboarding-material.profile-corrections.create":
        iid = params["intake_id"]
        detail = services.submitted_material_detail(actor, iid)
        current_version = (
            detail.get("version") if isinstance(detail, dict) else getattr(detail, "version", None)
        )
        impact = {
            "command_id": command_id,
            "intake_id": iid,
            "category": params["category"],
            "expected_version": params.get("expected_version"),
        }
        return build_sensitive_preview(
            params,
            summary=f"更正入职材料 #{iid} 档案分类字段（{params['category']}）",
            impact=impact,
            target_type="material_intake",
            target_id=str(iid),
            bindings={"intake_id": iid, "version": current_version},
        )
    if command_id in {
        "hr.onboarding.company-account.request",
        "hr.onboarding.exit",
        "hr.onboarding.registration.retry",
        "hr.onboarding.work-location.apply",
    }:
        oid = params["onboarding_id"]
        row = _require_onboarding_visible(actor, oid)
        current_status = (
            row.get("processing_status")
            if isinstance(row, dict)
            else getattr(row, "processing_status", None)
        )
        impact = {"command_id": command_id, "onboarding_id": oid}
        if "expected_version" in params:
            impact["expected_version"] = params["expected_version"]
        if "department_id" in params:
            impact["department_id"] = params["department_id"]
        if "position_id" in params:
            impact["position_id"] = params["position_id"]
        labels = {
            "hr.onboarding.company-account.request": f"为入职个案 #{oid} 发起公司账号申请",
            "hr.onboarding.exit": f"办理入职个案 #{oid} 退出入职",
            "hr.onboarding.registration.retry": f"重试入职个案 #{oid} 正式建档",
            "hr.onboarding.work-location.apply": f"确认生效入职个案 #{oid} 工作地点",
        }
        return build_sensitive_preview(
            params,
            summary=labels[command_id],
            impact=impact,
            target_type="onboarding",
            target_id=str(oid),
            bindings={"onboarding_id": oid, "processing_status": current_status},
        )
    if command_id in {
        "hr.onboarding-contract.recover-task",
        "hr.onboarding-contract.verify-retry",
        "hr.onboarding-contract.relaunch",
        "hr.onboarding-contract.termination",
        "hr.onboarding-contract.terms",
    }:
        oid = params["onboarding_id"]
        row = _require_onboarding_contract_visible(actor, oid)
        launch_status = (
            row.get("launch_status")
            if isinstance(row, dict)
            else getattr(row, "launch_status", None)
        )
        impact = {"command_id": command_id, "onboarding_id": oid}
        labels = {
            "hr.onboarding-contract.recover-task": f"恢复入职合同 #{oid} 签署任务",
            "hr.onboarding-contract.verify-retry": f"核验通过入职合同 #{oid} 重发",
            "hr.onboarding-contract.relaunch": f"重新发起入职合同 #{oid} 签署",
            "hr.onboarding-contract.termination": f"登记入职合同 #{oid} 终止",
            "hr.onboarding-contract.terms": f"登记入职合同 #{oid} 期限条款",
        }
        return build_sensitive_preview(
            params,
            summary=labels[command_id],
            impact=impact,
            target_type="onboarding_contract",
            target_id=str(oid),
            bindings={"onboarding_id": oid, "launch_status": launch_status},
        )
    if command_id in {"hr.historical-contract.delete", "hr.historical-contract.restore"}:
        cid = params["contract_id"]
        changes = services.list_historical_contract_changes(actor, cid, offset=0)
        change_count = (
            changes.get("count") if isinstance(changes, dict) else getattr(changes, "count", None)
        )
        impact = {
            "command_id": command_id,
            "contract_id": cid,
            "expected_revision": params["expected_revision"],
        }
        action_zh = "删除" if command_id.endswith(".delete") else "恢复"
        return build_sensitive_preview(
            params,
            summary=f"{action_zh}历史合同 #{cid}",
            impact=impact,
            target_type="historical_contract",
            target_id=str(cid),
            bindings={"contract_id": cid, "change_count": change_count},
        )
    if command_id in {
        "hr.renewal.signing",
        "hr.renewal.transfer-to-hr",
        "hr.renewal.employee-decision",
        "hr.renewal.pm-decision",
        "hr.renewal.restart",
        "hr.renewal.manual-result",
        "hr.renewal.manual-complete",
    }:
        rid = params["renewal_id"]
        if command_id in _DECISION_PARTICIPANTS:
            detail = services.contract_renewal_decision_preview(
                actor, **params, participant=_DECISION_PARTICIPANTS[command_id], lock=lock
            )
        else:
            detail = services.contract_renewal_detail(actor, rid)
        # 计划只绑定阶段、轮次和版本，薪资金额仅供业务域办理。
        impact = {
            "command_id": command_id,
            "renewal_id": rid,
            "current_stage": detail.get("stage"),
        }
        if "action" in params:
            impact["action"] = params["action"]
        if "decision" in params:
            impact["decision"] = params["decision"]
        if "result" in params:
            impact["result"] = params["result"]
        if "contract_id" in params:
            impact["contract_id"] = params["contract_id"]
        return build_sensitive_preview(
            params,
            summary=f"办理合同续签 #{rid}（{command_id.rsplit('.', 1)[-1]}）",
            impact=impact,
            target_type="contract_renewal",
            target_id=str(rid),
            bindings={
                "renewal_id": rid,
                "stage": detail.get("stage"),
                "version": detail.get("version"),
                "round_no": detail.get("round_no"),
            },
        )
    raise ValueError(f"Unknown hr onboarding/contracts sensitive preview: {command_id}")


def handle_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    if command_id in _DECISION_PARTICIPANTS:
        from . import services

        return services.contract_renewal_decision_preview(
            actor, **params, participant=_DECISION_PARTICIPANTS[command_id], allow_recorded=True
        )
    return handle_sensitive_preview(actor, command_id, params, lock=False)


def handle_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "hr.onboarding.company-account.request":
        out = services.request_onboarding_company_account(actor, params["onboarding_id"])
        return {"onboarding_id": params["onboarding_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding-material.offer-sources.sync":
        out = services.sync_onboarding_offer_sources_action(actor)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding-material.profile-corrections.create":
        body = {k: v for k, v in params.items() if k not in {"intake_id", "category"}}
        out = services.correct_material_profile(
            actor,
            params["intake_id"],
            MaterialProfileCorrectionInput.model_validate(body),
            category=params["category"],
        )
        return {"intake_id": params["intake_id"], "version": out["version"]}, out
    if command_id == "hr.onboarding.exit":
        out = services.request_local_onboarding_exit(
            actor, params["onboarding_id"], reason=params["reason"]
        )
        return {"onboarding_id": params["onboarding_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding.registration.retry":
        out = services.process_formal_onboarding_registration(
            params["onboarding_id"], actor=actor, expected_version=params["expected_version"]
        )
        return {"onboarding_id": params["onboarding_id"], "snapshot": to_json_safe(out)}, out
    if command_id == "hr.onboarding.work-location.apply":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        out = services.apply_onboarding_work_location(actor, params["onboarding_id"], body)
        return {"onboarding_id": params["onboarding_id"]}, out
    if command_id == "hr.onboarding-contract.recover-task":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        ok = bool(services.recover_direct_contract(actor, params["onboarding_id"], **body))
        return {"onboarding_id": params["onboarding_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.onboarding-contract.verify-retry":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        ok = bool(services.approve_direct_contract_retry(actor, params["onboarding_id"], **body))
        return {"onboarding_id": params["onboarding_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.onboarding-contract.relaunch":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        ok = bool(services.retry_terminal_direct_contract(actor, params["onboarding_id"], **body))
        return {"onboarding_id": params["onboarding_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.onboarding-contract.termination":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        ok = bool(
            services.record_local_onboarding_contract_termination(
                actor, params["onboarding_id"], LocalContractTerminationInput.model_validate(body)
            )
        )
        return {"onboarding_id": params["onboarding_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.onboarding-contract.terms":
        body = {k: v for k, v in params.items() if k != "onboarding_id"}
        ok = bool(
            services.record_local_onboarding_contract_terms(
                actor, params["onboarding_id"], LocalContractTermsInput.model_validate(body)
            )
        )
        return {"onboarding_id": params["onboarding_id"], "ok": ok}, {"ok": ok}
    if command_id == "hr.historical-contract.delete":
        body = {k: v for k, v in params.items() if k != "contract_id"}
        out = services.set_historical_contract_deleted(
            actor, params["contract_id"], deleted=True, **body
        )
        return {"contract_id": params["contract_id"]}, out
    if command_id == "hr.historical-contract.restore":
        body = {k: v for k, v in params.items() if k != "contract_id"}
        out = services.set_historical_contract_deleted(
            actor, params["contract_id"], deleted=False, **body
        )
        return {"contract_id": params["contract_id"]}, out
    if command_id == "hr.renewal.signing":
        body = {k: v for k, v in params.items() if k != "renewal_id"}
        out = services.manage_renewal_signing(actor, params["renewal_id"], **body)
        receipt = {"queued": out["queued"]}
        return {"renewal_id": params["renewal_id"], "snapshot": receipt}, receipt
    if command_id == "hr.renewal.transfer-to-hr":
        out = services.restricted_renewal_detail(
            services.transfer_contract_renewal_to_hr(actor, params["renewal_id"], params["reason"])
        )
        return {"renewal_id": params["renewal_id"]}, out
    if command_id in _DECISION_PARTICIPANTS:
        body = {k: v for k, v in params.items() if k != "renewal_id"}
        record_decision = (
            services.record_contract_renewal_employee_decision
            if _DECISION_PARTICIPANTS[command_id] == "employee"
            else services.record_contract_renewal_pm_decision
        )
        out = services.restricted_renewal_detail(
            record_decision(actor, params["renewal_id"], **body)
        )
        return {
            "renewal_id": params["renewal_id"],
            "round_no": out["round_no"],
            "version": out["version"],
        }, out
    if command_id == "hr.renewal.restart":
        out = services.restricted_renewal_detail(
            services.restart_contract_renewal(actor, params["renewal_id"], params["reason"])
        )
        return {"renewal_id": params["renewal_id"]}, out
    if command_id == "hr.renewal.manual-result":
        out = services.restricted_renewal_detail(
            services.record_contract_renewal_manual_result(
                actor, params["renewal_id"], result=params["result"], reason=params["reason"]
            )
        )
        return {"renewal_id": params["renewal_id"]}, out
    if command_id == "hr.renewal.manual-complete":
        out = services.restricted_renewal_detail(
            services.complete_contract_renewal_from_contract(
                actor,
                params["renewal_id"],
                contract_id=params["contract_id"],
                reason=params["reason"],
                salary_amount=params.get("salary_amount"),
                salary_unit=params.get("salary_unit"),
                signing_company=params.get("signing_company"),
            )
        )
        return {"renewal_id": params["renewal_id"]}, out
    raise ValueError(f"Unknown hr onboarding/contracts sensitive execute: {command_id}")


def handle_sensitive_result(actor, command_id: str, reference: dict):
    from django.core.exceptions import PermissionDenied

    from . import services
    from .use_cases.onboarding_access import (
        permits_material_review,
        permits_offer_material_issuance,
    )

    if command_id == "hr.onboarding-material.offer-sources.sync":
        if not (permits_material_review(actor) or permits_offer_material_issuance(actor)):
            raise PermissionDenied
        return reference["snapshot"]
    if command_id == "hr.onboarding-material.profile-corrections.create":
        detail = services.submitted_material_detail(actor, reference["intake_id"])
        return {"version": reference["version"], "material_check": detail["material_check"]}
    if command_id in {
        "hr.onboarding.company-account.request",
        "hr.onboarding.exit",
        "hr.onboarding.registration.retry",
    }:
        _require_onboarding_visible(actor, reference["onboarding_id"])
        return reference["snapshot"]
    if command_id == "hr.onboarding.work-location.apply":
        return services.onboarding_work_location(actor, reference["onboarding_id"])
    if command_id in {
        "hr.onboarding-contract.recover-task",
        "hr.onboarding-contract.verify-retry",
        "hr.onboarding-contract.relaunch",
        "hr.onboarding-contract.termination",
        "hr.onboarding-contract.terms",
    }:
        _require_onboarding_contract_visible(actor, reference["onboarding_id"])
        return {"ok": bool(reference.get("ok", True))}
    if command_id in {"hr.historical-contract.delete", "hr.historical-contract.restore"}:
        services.list_historical_contract_changes(actor, reference["contract_id"], offset=0)
        return {"id": reference["contract_id"]}
    if command_id == "hr.renewal.signing":
        services.contract_renewal_detail(actor, reference["renewal_id"])
        return {"queued": reference["snapshot"]["queued"]}
    if command_id in _DECISION_PARTICIPANTS:
        return services.contract_renewal_decision_receipt(
            actor,
            reference["renewal_id"],
            participant=_DECISION_PARTICIPANTS[command_id],
            round_no=reference.get("round_no"),
            version=reference.get("version"),
        )
    if command_id in {
        "hr.renewal.transfer-to-hr",
        "hr.renewal.restart",
        "hr.renewal.manual-result",
        "hr.renewal.manual-complete",
    }:
        return services.restricted_renewal_detail(
            services.contract_renewal_detail(actor, reference["renewal_id"])
        )
    raise ValueError(f"Unknown hr onboarding/contracts sensitive result: {command_id}")
