from datetime import date
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja import File, Form, Query, Router, Status
from ninja.errors import HttpError
from ninja.files import UploadedFile
from pydantic import Field

from erp_server.business import ERRORS, Error

from . import services
from .candidate_sample_schemas import (
    AttachmentCorrectionReceipt,
    CandidateCopySupplementInput,
    CandidateCopySupplementResult,
    CandidateSampleConfirmationInput,
    CandidateSampleConfirmations,
    CompanyAccountRequestOut,
    ContactCorrectionHistory,
    ContactCorrectionInput,
    ContactCorrectionReceipt,
    EducationCorrectionInput,
    FormalRegistrationResult,
    FormalRegistrationRetry,
    LocalContractExportInput,
    LocalContractLaunch,
    LocalContractLaunchInput,
    LocalContractReceiptInput,
    LocalContractRecoveryInput,
    LocalContractRelaunchInput,
    LocalContractResult,
    LocalContractRetryInput,
    LocalContractTerminationInput,
    LocalContractTermsInput,
    LocalOnboardingAccount,
    LocalOnboardingAccountPage,
    LocalOnboardingContractPage,
    LocalOnboardingContractRow,
    LocalOnboardingExit,
    LocalOnboardingExitInput,
    LocalOnboardingRegistrationInput,
    LocalOnboardingRegistrationResult,
    LocalOnboardingRow,
    LocalOnboardingSimulationInput,
    LocalRegistrationOption,
    LocalTrainingAction,
    LocalTrainingHistoryCorrection,
    LocalTrainingRow,
    LocalTrainingScopeInput,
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
from .candidate_schemas import CandidateDetail, CandidatePage, CandidatePageQuery
from .certificate_schemas import (
    CertificateApplicationCreateIn,
    CertificateApplicationListOut,
    CertificateApplicationOut,
    CertificateBaseplateListOut,
    CertificateBaseplateOut,
    CertificateBaseplateStatusUpdateIn,
    CertificateBatchDetailOut,
    CertificateBatchDispatchIn,
    CertificateBatchPreflightIn,
    CertificateBatchPreflightOut,
    CertificateBatchPreviewPdfIn,
    CertificateDeliveryQueryIn,
    CertificateDispatchTemplateOptionsOut,
    CertificateRecordListOut,
    CertificateRecordOut,
    CertificateTemplateDeleteIn,
    CertificateTemplateDeleteOut,
    CertificateTemplateDetailOut,
    CertificateTemplateListOut,
    CertificateTemplatePreviewIn,
    CertificateTemplateUpdateIn,
    CertificateVariableCatalogOut,
    ResignationCertificateTriggerIn,
    ResignationCertificateTriggerOut,
    SchoolDocumentListOut,
    SchoolDocumentOut,
)
from .contract_dispatch_schemas import (
    ContractBatchDispatchIn,
    ContractBatchPreflightIn,
    ContractBatchPreflightOut,
    ContractBatchPreviewPdfIn,
    ContractBatchTemplateOptionsOut,
    ContractDispatchBatchDetailOut,
    ContractDispatchBatchListOut,
    ContractSigningCancelIn,
    ContractSigningCancelOut,
    ContractSigningUrlOut,
    ExternalFadadaClaimIn,
    ExternalFadadaClaimOut,
    ResolveBatchPeopleIn,
    ResolveBatchPeopleOut,
)
from .contract_scenarios_schemas import (
    ContractScenarioOptionsOut,
    CrossCompanyResignBatchDispatchIn,
    CrossCompanyResignBatchDispatchOut,
    CrossCompanyResignBatchPreflightIn,
    CrossCompanyResignBatchPreflightOut,
    CrossCompanyResignDispatchIn,
    CrossCompanyResignDispatchOut,
    CrossCompanyResignPreflightIn,
    CrossCompanyResignPreflightOut,
    HistoricalBackfillBatchIn,
    HistoricalBackfillBatchOut,
    InternRetentionDraftCreateIn,
    InternRetentionDraftListOut,
    InternRetentionDraftOut,
    InternRetentionDraftUpdateIn,
    MissingMainContractListOut,
    PartTimeExceptionBatchSubmitIn,
    PartTimeExceptionBatchSubmitOut,
    PartTimeExceptionListOut,
    PartTimeExceptionOut,
    PartTimeExceptionReviewIn,
    PersonScenarioContractListOut,
    ResolveContractCompanyIn,
    ResolveContractCompanyOut,
    SocialSecurityConfirmationBatchCreateIn,
    SocialSecurityConfirmationBatchCreateOut,
    SocialSecurityConfirmationCreateIn,
    SocialSecurityConfirmationListOut,
    SocialSecurityConfirmationOut,
)
from .contract_template_schemas import (
    ContractDispatchRuleCreateIn,
    ContractDispatchRuleListOut,
    ContractDispatchRuleOut,
    ContractDispatchRuleSimulateIn,
    ContractDispatchRuleSimulateOut,
    ContractDispatchRuleToggleIn,
    ContractDispatchRuleUpdateIn,
    ContractSigningEntityCreateIn,
    ContractSigningEntityListOut,
    ContractSigningEntityOut,
    ContractSigningEntityUpdateIn,
    ContractSigningEntityVerifyOut,
    ContractTemplateDeleteIn,
    ContractTemplateDeleteOut,
    ContractTemplateDetailOut,
    ContractTemplatePageOut,
    ContractTemplatePreviewIn,
    ContractTemplateUpdateIn,
    ContractVariableCatalogOut,
)
from .historical_assignment_schemas import (
    HistoricalAssignmentInput,
    HistoricalAssignmentOption,
    HistoricalAssignmentOptionQuery,
    HistoricalAssignmentPage,
    HistoricalAssignmentReceipt,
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
    AssignmentSubmissionOut,
    CompanyAssignmentHistoryPage,
    CompanyAssignmentInput,
    CompanyAssignmentOptions,
    CompanyAssignmentPreview,
    CompanyAssignmentSubmitInput,
    ContractRenewalDetail,
    ContractRenewalDiscoveryResult,
    ContractRenewalEmployeeDecisionInput,
    ContractRenewalManualCompleteInput,
    ContractRenewalManualResultInput,
    ContractRenewalPage,
    ContractRenewalPmDecisionInput,
    ContractRenewalRestartInput,
    ContractRenewalTransferInput,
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
    OnboardingOfferSourceSyncOut,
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
    RenewalActionResult,
    RenewalConfirmerInput,
    RenewalSigningActionInput,
    WorkExperienceBackfillIn,
    WorkExperienceBackfillOut,
)
from .types import AssignmentCommand
from .work_location_schemas import (
    OnboardingWorkLocationApplyInput,
    OnboardingWorkLocationInput,
    OnboardingWorkLocationOut,
)

router = Router(tags=["hr"])
from .project_training_api import router as project_training_router  # noqa: E402

router.add_router("", project_training_router)
from .attendance_records_api import router as attendance_records_router  # noqa: E402

router.add_router("", attendance_records_router)

from .recruitment_api import router as recruitment_router  # noqa: E402

router.add_router("/recruitment-requests", recruitment_router)


@router.get("candidates", response={200: CandidatePage, **ERRORS}, operation_id="candidatePage")
def candidate_page(request, query: Query[CandidatePageQuery]):
    return services.candidate_page(request.auth, query=query)


@router.get(
    "candidates/{candidate_id}",
    response={200: CandidateDetail, **ERRORS},
    operation_id="candidateDetail",
)
def candidate_detail(
    request, candidate_id: int, response: HttpResponse, refresh_source: bool = False
):
    response["Cache-Control"] = "private, no-store"
    return services.candidate_detail(request.auth, candidate_id, refresh_source=refresh_source)


@router.get(
    "candidates/{candidate_id}/attachments/{field}/{key}",
    response={200: None, **ERRORS},
    operation_id="candidateAttachment",
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        }
    },
)
def candidate_attachment(
    request,
    candidate_id: int,
    field: Literal["resume_attachment", "minor_certificate", "written_test"],
    key: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")],
):
    file = services.candidate_attachment(request.auth, candidate_id, field, key)
    response = FileResponse(
        BytesIO(file["content"]),
        as_attachment=True,
        filename=file["name"],
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.get(
    "onboarding/{onboarding_id}/work-location", response={200: OnboardingWorkLocationOut, **ERRORS}
)
def onboarding_work_location(request, onboarding_id: int):
    return services.onboarding_work_location(request.auth, onboarding_id)


@router.put(
    "onboarding/{onboarding_id}/work-location", response={200: OnboardingWorkLocationOut, **ERRORS}
)
def save_onboarding_work_location(
    request, onboarding_id: int, payload: OnboardingWorkLocationInput
):
    return services.save_onboarding_work_location(request.auth, onboarding_id, payload.model_dump())


@router.post(
    "onboarding/{onboarding_id}/work-location/apply",
    response={200: OnboardingWorkLocationOut, **ERRORS},
)
def apply_onboarding_work_location(
    request, onboarding_id: int, payload: OnboardingWorkLocationApplyInput
):
    return services.apply_onboarding_work_location(
        request.auth, onboarding_id, payload.model_dump()
    )


@router.get(
    "people/{person_id}/onboarding-work-locations",
    response={200: list[OnboardingWorkLocationOut], **ERRORS},
)
def person_onboarding_work_locations(request, person_id: int):
    return services.person_onboarding_work_locations(request.auth, person_id)


@router.get(
    "people/{person_id}/monthly-cost-label",
    response={200: MonthlyCostLabel, **ERRORS},
    operation_id="getPersonMonthlyCostLabel",
)
def get_person_monthly_cost_label(request, person_id: int, month: date):
    return services.person_monthly_cost_label(request.auth, person_id, month=month)


@router.put(
    "people/{person_id}/monthly-cost-label",
    response={200: MonthlyCostLabel, **ERRORS},
    operation_id="savePersonMonthlyCostLabel",
)
def save_person_monthly_cost_label(request, person_id: int, payload: MonthlyCostLabelInput):
    return services.save_person_monthly_cost_label(request.auth, person_id, **payload.model_dump())


@router.post(
    "people/feishu-source/sync",
    response={200: PersonnelSourceBatchSyncOut, 503: Error, **ERRORS},
    operation_id="syncPeopleFeishuSources",
)
@sensitive_variables()
def sync_people_feishu_sources(request):
    return services.sync_all_personnel_sources(request.auth)


@router.get(
    "people/feishu-source/sync/{job_id}",
    response={200: PersonnelSourceBatchSyncOut, **ERRORS},
    operation_id="peopleFeishuSourceSyncStatus",
)
@sensitive_variables()
def people_feishu_source_sync_status(request, job_id: int):
    return services.personnel_source_sync_status(request.auth, job_id)


@router.post(
    "people/feishu-employment/sync",
    response={200: FeishuEmploymentSyncOut, 503: Error, **ERRORS},
    operation_id="syncPeopleFeishuEmployment",
)
@sensitive_variables()
def sync_people_feishu_employment(request, payload: FeishuEmploymentSyncIn):
    return services.sync_feishu_employment_action(
        request.auth,
        batch_key=payload.batch_key,
        app_profile=payload.app_profile,
        expected_digest=payload.expected_digest,
    )


@router.post(
    "work-experience/backfill",
    response={200: WorkExperienceBackfillOut, **ERRORS},
    operation_id="backfillWorkExperience",
)
@sensitive_variables()
def backfill_work_experience(request, payload: WorkExperienceBackfillIn):
    return services.backfill_work_experience_action(
        request.auth,
        kind=payload.kind,
        after_id=payload.after_id,
        page_size=payload.page_size,
        max_pages=payload.max_pages,
    )


@router.post(
    "people/feishu-source/attachments/backfill",
    response={200: PersonnelAttachmentBackfillOut, **ERRORS},
    operation_id="backfillPersonnelSourceAttachments",
)
@sensitive_variables()
def backfill_personnel_source_attachments(request, payload: PersonnelAttachmentBackfillIn):
    return services.backfill_personnel_attachment_archives_action(
        request.auth,
        apply=payload.apply,
        after_id=payload.after_id,
        limit=payload.limit,
    )


@router.get("people/{person_id}", response={200: PersonDetail, **ERRORS})
@sensitive_variables()
def person_detail(request, person_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.person_detail(request.auth, person_id)


@router.post(
    "people/{person_id}/dossier/sensitive/reveal",
    response={200: PersonSensitiveDossierRevealOut, **ERRORS},
    operation_id="revealPersonSensitiveDossier",
)
@sensitive_variables()
def reveal_person_sensitive_dossier(request, person_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.reveal_person_sensitive_dossier(request.auth, person_id)


@router.post(
    "people/{person_id}/feishu-source/refresh",
    response={200: PersonFeishuSource, **ERRORS},
    operation_id="refreshPersonFeishuSource",
)
@sensitive_variables()
def refresh_person_feishu_source(request, person_id: int):
    return services.refresh_personnel_source(request.auth, person_id)


@router.get(
    "people/{person_id}/feishu-source/attachments/{field_id}/{key}",
    response={200: None, **ERRORS},
    operation_id="downloadPersonFeishuSourceAttachment",
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        }
    },
)
def personnel_source_attachment(
    request,
    person_id: int,
    field_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")],
    key: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")],
):
    file = services.personnel_source_attachment(request.auth, person_id, field_id, key)
    response = FileResponse(
        BytesIO(file["content"]),
        as_attachment=True,
        filename=file["name"],
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.get(
    "people/{person_id}/bank-accounts",
    response={200: list[PersonBankAccountView], **ERRORS},
    operation_id="listPersonBankAccounts",
)
def person_bank_accounts(request, person_id: int):
    result = services.person_bank_accounts(request.auth, person_id)
    if result is None:
        raise PermissionDenied
    return result


@router.post(
    "people/{person_id}/bank-accounts/{account_id}/reveal",
    response={200: PersonBankAccountRevealOut, **ERRORS},
    operation_id="revealPersonBankAccount",
)
@sensitive_variables()
def reveal_person_bank_account(request, person_id: int, account_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.reveal_person_bank_account(request.auth, person_id, account_id)


@router.get("people/{person_id}/attendance", response={200: PersonAttendance, **ERRORS})
def person_attendance(request, person_id: int, month: str = ""):
    from datetime import datetime

    try:
        selected = (
            datetime.strptime(month, "%Y-%m").date()
            if month
            else timezone.localdate().replace(day=1)
        )
    except ValueError as exc:
        raise HttpError(422, "月份格式应为 YYYY-MM") from exc
    return services.person_attendance(request.auth, person_id, selected)


@router.post(
    "people/{person_id}/attendance/sync",
    response={200: PersonAttendance, **ERRORS},
    operation_id="refreshPersonAttendance",
)
@sensitive_variables()
def refresh_person_attendance(request, person_id: int, month: str = ""):
    from datetime import datetime

    try:
        selected = (
            datetime.strptime(month, "%Y-%m").date()
            if month
            else timezone.localdate().replace(day=1)
        )
    except ValueError as exc:
        raise HttpError(422, "月份格式应为 YYYY-MM") from exc
    return services.refresh_personal_attendance(request.auth, person_id, selected)


@router.get("personnel-changes", response={200: PersonnelChangesPage, **ERRORS})
def personnel_changes(request, query: Query[PersonnelChangeQuery]):
    return services.personnel_changes_page(request.auth, **query.model_dump())


@router.get("personnel-changes/{change_id}", response={200: PersonnelChangeDetail, **ERRORS})
def personnel_change_detail(request, change_id: int):
    return services.personnel_change_detail(request.auth, change_id)


@router.post(
    "personnel-changes/{change_id}/release",
    response={200: PersonnelChangeDetail, **ERRORS},
    operation_id="releasePastPersonnelChange",
)
def release_past_personnel_change(request, change_id: int, payload: PersonnelChangeReleaseInput):
    """Confirm a past-dated change that arrived before the integration boundary."""
    change = services.release_past_change(request.auth, change_id, **payload.model_dump())
    return services.personnel_change_detail(request.auth, change.pk)


@router.get("people", response={200: PeoplePage, **ERRORS}, exclude_unset=True)
def people(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
    employment_status: Literal["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"] | None = None,
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None = None,
    personnel_stage: Literal["UNKNOWN", "INTERNSHIP", "PROBATION", "REGULAR", "REEMPLOYED"]
    | None = None,
    onboarding_contract_status: Literal["UNSIGNED"] | None = None,
    department_id: Annotated[int, Field(gt=0)] | None = None,
    position_id: Annotated[int, Field(gt=0)] | None = None,
    work_location_id: Annotated[int, Field(gt=0)] | None = None,
    manager_id: Annotated[int, Field(gt=0)] | None = None,
    employment_type: Annotated[str, Field(min_length=1, max_length=32)] | None = None,
    include_filter_options: bool = False,
    cost_label_pending: bool = False,
    cost_month: date | None = None,
    hire_from: date | None = None,
    hire_to: date | None = None,
):
    return services.people_page(
        request.auth,
        search=search,
        offset=offset,
        limit=limit,
        employment_status=employment_status,
        probation_status=probation_status,
        personnel_stage=personnel_stage,
        onboarding_contract_status=onboarding_contract_status,
        department_id=department_id,
        position_id=position_id,
        work_location_id=work_location_id,
        manager_id=manager_id,
        employment_type=employment_type,
        include_filter_options=include_filter_options,
        cost_label_pending=cost_label_pending,
        cost_month=cost_month,
        hire_from=hire_from,
        hire_to=hire_to,
    )


@router.get("people-dashboard", response={200: PeopleDashboardOut, **ERRORS})
def people_dashboard(request, query: Query[PeopleDashboardQuery]):
    return services.people_dashboard(request.auth, query)


@router.get("people-dashboard/details", response={200: PeopleDashboardDetailsPage, **ERRORS})
def people_dashboard_details(request, query: Query[PeopleDashboardDetailsQuery]):
    return services.people_dashboard_details(request.auth, query)


@router.get("historical-person-check", response={200: HistoricalPersonCheck, **ERRORS})
def historical_person_check(
    request, employee_no: Annotated[str, Field(pattern=r"^MCE[0-9]+$", max_length=64)]
):
    return services.historical_person_check(request.auth, employee_no)


@router.get("historical-people/options", response={200: HistoricalPersonOptions, **ERRORS})
def historical_person_options(request):
    return services.historical_person_options(request.auth)


@router.post("historical-people/preview", response={200: HistoricalPersonPreview, **ERRORS})
def preview_historical_person(request, payload: HistoricalPersonInput):
    return services.preview_historical_person(request.auth, payload)


@router.post("historical-people", response={200: HistoricalPersonResult, **ERRORS})
def apply_historical_person(request, payload: HistoricalPersonSubmit):
    return services.apply_historical_person(request.auth, payload)


@router.post("people", response={200: PersonOut, **ERRORS})
def create_person(request, payload: PersonInput):
    # 新版主库通过受控入职和历史补录流程建档。
    if services.business_permissions_enabled():
        raise PermissionDenied
    return services.save_person(request.auth, payload.model_dump())


@router.patch("people/{person_id}", response={200: PersonOut, **ERRORS})
def update_person(request, person_id: int, payload: PersonUpdateInput):
    if services.business_permissions_enabled():
        raise PermissionDenied
    return services.save_person(
        request.auth, payload.model_dump(exclude_unset=True), person_id=person_id
    )


@router.get("assignment-options", response={200: CompanyAssignmentOptions, **ERRORS})
def assignment_options(
    request,
    person_id: Annotated[int, Field(gt=0)],
    search: Annotated[str, Field(max_length=128)] = "",
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
):
    return services.assignment_options(request.auth, person_id, search=search, limit=limit)


@router.post(
    "people/{person_id}/assignments/preview", response={200: CompanyAssignmentPreview, **ERRORS}
)
def preview_assignment(request, person_id: int, payload: CompanyAssignmentInput):
    return services.preview_assignment(
        request.auth, person_id, AssignmentCommand(**payload.model_dump())
    )


@router.post("people/{person_id}/assignments", response={200: AssignmentSubmissionOut, **ERRORS})
def change_assignment(request, person_id: int, payload: CompanyAssignmentSubmitInput):
    return services.submit_assignment(
        request.auth,
        person_id,
        AssignmentCommand(**payload.model_dump(exclude={"preview_token"})),
        preview_token=payload.preview_token,
    )


@router.get(
    "people/{person_id}/assignments", response={200: CompanyAssignmentHistoryPage, **ERRORS}
)
def get_assignment_history(request, person_id: int):
    return services.assignment_history(request.auth, person_id)


@router.get(
    "people/{person_id}/historical-assignments",
    response={200: HistoricalAssignmentPage, **ERRORS},
)
def historical_assignments(request, person_id: int):
    return services.historical_assignments(request.auth, person_id)


@router.post(
    "people/{person_id}/historical-assignments",
    response={200: HistoricalAssignmentReceipt, **ERRORS},
)
def save_historical_assignment(request, person_id: int, payload: HistoricalAssignmentInput):
    return services.save_historical_assignment(request.auth, person_id, payload.model_dump())


@router.get(
    "people/{person_id}/historical-assignment-options",
    response={200: list[HistoricalAssignmentOption], **ERRORS},
)
def historical_assignment_options(
    request, person_id: int, query: Query[HistoricalAssignmentOptionQuery]
):
    return services.historical_assignment_options(request.auth, person_id, **query.model_dump())


@router.get(
    "candidate-samples/confirmations",
    response={200: CandidateSampleConfirmations, **ERRORS},
    operation_id="candidateSampleConfirmations",
)
def candidate_sample_confirmations(request):
    return services.candidate_sample_confirmations(request.auth)


@router.post(
    "candidate-samples/confirmations",
    response={200: CandidateSampleConfirmations, **ERRORS},
    operation_id="confirmCandidateSamples",
)
def confirm_candidate_samples(request, payload: CandidateSampleConfirmationInput):
    return services.confirm_candidate_samples(
        request.auth, payload.source_ids, recruitment_number=payload.recruitment_number
    )


@router.post(
    "candidate-samples/copy-supplement",
    response={200: list[CandidateCopySupplementResult], **ERRORS},
    operation_id="candidateCopySupplement",
)
def candidate_copy_supplement(request, payload: CandidateCopySupplementInput):
    try:
        return services.supplement_candidate_copy_by_dates(
            request.auth,
            payload.records,
            arrival_from=payload.arrival_from,
            arrival_through=payload.arrival_through,
            apply=payload.apply,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@router.get(
    "onboarding-samples",
    response={200: list[LocalOnboardingRow], **ERRORS},
    operation_id="localOnboardingAccounts",
)
def list_local_onboarding_accounts(
    request,
    person_id: Annotated[int, Field(ge=1)] | None = None,
    onboarding_id: Annotated[int, Field(ge=1)] | None = None,
):
    return services.list_local_onboarding_accounts(
        request.auth, person_id=person_id, onboarding_id=onboarding_id
    )


@router.get(
    "onboarding-samples/page",
    response={200: LocalOnboardingAccountPage, **ERRORS},
    operation_id="localOnboardingAccountsPage",
)
def list_local_onboarding_account_page(
    request,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    q: str = "",
    processing_status: str | None = None,
    contract_status: str | None = None,
    materials_status: str | None = None,
    project: str | None = None,
):
    return services.list_local_onboarding_account_page(
        request.auth,
        page=page,
        page_size=page_size,
        q=q,
        processing_status=processing_status,
        contract_status=contract_status,
        materials_status=materials_status,
        project=project,
    )


@router.post(
    "onboarding-anomalies/refresh",
    response={200: list[OnboardingAnomalyView], **ERRORS},
    operation_id="refreshOnboardingAnomalies",
)
def refresh_onboarding_anomalies(request, run_date: date | None = None):
    return services.refresh_onboarding_anomalies(request.auth, run_date=run_date)


@router.get(
    "onboarding-cases/{onboarding_id}/anomalies",
    response={200: list[OnboardingAnomalyView], **ERRORS},
    operation_id="listOnboardingAnomalies",
)
def list_onboarding_anomalies(request, onboarding_id: int):
    return services.list_onboarding_anomalies(request.auth, onboarding_id)


@router.post(
    "onboarding-anomalies/{anomaly_id}/recheck",
    response={200: OnboardingAnomalyView, **ERRORS},
    operation_id="recheckOnboardingAnomaly",
)
def recheck_onboarding_anomaly(request, anomaly_id: Annotated[int, Field(ge=1)]):
    return services.recheck_onboarding_anomaly(request.auth, anomaly_id)


@router.post(
    "onboarding-anomalies/{anomaly_id}/resolve",
    response={200: OnboardingAnomalyView, **ERRORS},
    operation_id="resolveOnboardingAnomaly",
)
def resolve_onboarding_anomaly(request, anomaly_id: Annotated[int, Field(ge=1)]):
    return services.resolve_onboarding_anomaly(request.auth, anomaly_id)


@router.get(
    "onboarding-handoffs",
    response={200: list[OnboardingHandoffView], **ERRORS},
    operation_id="listOnboardingHandoffs",
)
def list_onboarding_handoffs(
    request,
    project_id: Annotated[int, Field(ge=1)] | None = None,
    onboarding_id: Annotated[int, Field(ge=1)] | None = None,
):
    return services.list_onboarding_handoffs(
        request.auth, project_id=project_id, onboarding_id=onboarding_id
    )


@router.get(
    "onboarding-contract-samples",
    response={200: list[LocalOnboardingContractRow], **ERRORS},
    operation_id="localOnboardingContracts",
)
def list_local_onboarding_contracts(request, person_id: Annotated[int, Field(ge=1)] | None = None):
    return services.list_local_onboarding_contracts(request.auth, person_id=person_id)


@router.get(
    "onboarding-contract-samples/page",
    response={200: LocalOnboardingContractPage, **ERRORS},
    operation_id="localOnboardingContractsPage",
)
def list_local_onboarding_contract_page(
    request,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
    q: str = "",
    contract_status: str | None = None,
    execution_state: str | None = None,
    contract_type: str | None = None,
    signed_from: date | None = None,
    signed_to: date | None = None,
):
    return services.list_local_onboarding_contract_page(
        request.auth,
        page=page,
        page_size=page_size,
        q=q,
        contract_status=contract_status,
        execution_state=execution_state,
        contract_type=contract_type,
        signed_from=signed_from,
        signed_to=signed_to,
    )


@router.get(
    "onboarding-samples/{onboarding_id}/registration-options",
    response={200: list[LocalRegistrationOption], **ERRORS},
    operation_id="localRegistrationOptions",
)
def local_registration_options(
    request,
    onboarding_id: int,
    kind: RegistrationOptionKind,
    department_id: int | None = None,
    search: Annotated[str, Field(max_length=128)] = "",
):
    return services.local_registration_options(
        request.auth, onboarding_id, kind=kind, department_id=department_id, search=search
    )


@router.post(
    "onboarding-cases/{onboarding_id}/company-account",
    response={202: CompanyAccountRequestOut, **ERRORS},
    operation_id="requestOnboardingCompanyAccount",
)
def request_onboarding_company_account(request, onboarding_id: int):
    return Status(202, services.request_onboarding_company_account(request.auth, onboarding_id))


@router.post(
    "onboarding-cases/{onboarding_id}/registration/retry",
    response={200: FormalRegistrationResult, **ERRORS},
    operation_id="retryFormalOnboardingRegistration",
)
def retry_formal_onboarding_registration(
    request, onboarding_id: int, payload: FormalRegistrationRetry
):
    return services.process_formal_onboarding_registration(
        onboarding_id, actor=request.auth, expected_version=payload.expected_version
    )


@router.get(
    "onboarding-cases/{onboarding_id}/preparation",
    response={200: OnboardingPreparation, **ERRORS},
    operation_id="onboardingPreparation",
)
def onboarding_preparation(request, onboarding_id: int):
    return services.onboarding_preparation(request.auth, onboarding_id)


@router.put(
    "onboarding-cases/{onboarding_id}/preparation",
    response={200: OnboardingPreparation, **ERRORS},
    operation_id="saveOnboardingPreparation",
)
def save_onboarding_preparation(request, onboarding_id: int, payload: OnboardingPreparationInput):
    return services.save_onboarding_preparation(request.auth, onboarding_id, payload)


@router.get(
    "onboarding-cases/{onboarding_id}/preparation/options",
    response={200: list[LocalRegistrationOption], **ERRORS},
    operation_id="onboardingPreparationOptions",
)
def onboarding_preparation_options(
    request,
    onboarding_id: int,
    kind: RegistrationOptionKind,
    department_id: Annotated[int, Field(ge=1)] | None = None,
    search: Annotated[str, Field(max_length=128)] = "",
):
    return services.onboarding_preparation_options(
        request.auth, onboarding_id, kind=kind, department_id=department_id, search=search
    )


@router.get(
    "historical-contracts",
    response={200: HistoricalContractPage, **ERRORS},
    operation_id="listHistoricalEmploymentContracts",
)
def historical_contracts(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    person_id: Annotated[int, Field(ge=1)] | None = None,
    include_deleted: bool = False,
    contract_type: str = "",
    signing_status: Literal["unknown", "unsigned", "signed"] | None = None,
    execution_state: str = "",
):
    return services.list_historical_contracts(
        request.auth,
        search=search.strip()[:200],
        offset=offset,
        person_id=person_id,
        include_deleted=include_deleted,
        contract_type=contract_type.strip()[:100],
        signing_status=signing_status,
        execution_state=execution_state.strip()[:32],
    )


@router.post(
    "historical-contracts/{contract_id}/delete",
    response={200: HistoricalContractCreated, **ERRORS},
    operation_id="deleteHistoricalEmploymentContract",
)
def delete_historical_contract(request, contract_id: int, payload: HistoricalContractStateInput):
    return services.set_historical_contract_deleted(
        request.auth, contract_id, deleted=True, **payload.model_dump()
    )


@router.post(
    "historical-contracts/{contract_id}/restore",
    response={200: HistoricalContractCreated, **ERRORS},
    operation_id="restoreHistoricalEmploymentContract",
)
def restore_historical_contract(request, contract_id: int, payload: HistoricalContractStateInput):
    return services.set_historical_contract_deleted(
        request.auth, contract_id, deleted=False, **payload.model_dump()
    )


@router.get(
    "contract-renewals",
    response={200: ContractRenewalPage, **ERRORS},
    operation_id="listContractRenewals",
)
def contract_renewals(
    request,
    search: str = "",
    stage: str = "",
    employee_type: str = "",
    original_ends_from: date | None = None,
    original_ends_to: date | None = None,
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
):
    if original_ends_from and original_ends_to and original_ends_from > original_ends_to:
        raise HttpError(422, "原合同到期日期起点不能晚于终点")
    return services.contract_renewals_page(
        request.auth,
        search=search.strip()[:200],
        stage=stage.strip()[:32],
        employee_type=employee_type.strip()[:32],
        original_ends_from=original_ends_from,
        original_ends_to=original_ends_to,
        offset=offset,
        limit=limit,
    )


@router.post(
    "contract-renewals/discover",
    response={200: ContractRenewalDiscoveryResult, **ERRORS},
    operation_id="discoverContractRenewals",
)
def discover_contract_renewals(request):
    return services.discover_contract_renewals(request.auth)


@router.get(
    "contract-renewals/{renewal_id}",
    response={200: ContractRenewalDetail, **ERRORS},
    operation_id="getContractRenewal",
)
def contract_renewal(request, renewal_id: Annotated[int, Field(ge=1)]):
    return services.contract_renewal_detail(request.auth, renewal_id)


@router.post(
    "contract-renewals/{renewal_id}/signing", response={200: RenewalActionResult, **ERRORS}
)
def manage_renewal_signing(request, renewal_id: int, payload: RenewalSigningActionInput):
    return services.manage_renewal_signing(request.auth, renewal_id, **payload.model_dump())


@router.post(
    "contract-renewals/{renewal_id}/confirmer", response={200: RenewalActionResult, **ERRORS}
)
def assign_renewal_confirmer(request, renewal_id: int, payload: RenewalConfirmerInput):
    return services.assign_renewal_confirmer(request.auth, renewal_id, **payload.model_dump())


@router.get("contract-renewals/{renewal_id}/pdf", response={200: None, **ERRORS})
def renewal_pdf(request, renewal_id: int, download: bool = False):
    return services.renewal_pdf(request.auth, renewal_id, download=download)


@router.post(
    "contract-renewals/{renewal_id}/transfer-to-hr",
    response={200: ContractRenewalDetail, **ERRORS},
    operation_id="transferContractRenewalToHr",
)
def transfer_contract_renewal_to_hr(
    request, renewal_id: Annotated[int, Field(ge=1)], payload: ContractRenewalTransferInput
):
    return services.transfer_contract_renewal_to_hr(request.auth, renewal_id, payload.reason)


@router.post(
    "contract-renewals/{renewal_id}/employee-decision",
    response={200: ContractRenewalDetail, **ERRORS},
)
def record_contract_renewal_employee_decision(
    request, renewal_id: Annotated[int, Field(ge=1)], payload: ContractRenewalEmployeeDecisionInput
):
    return services.record_contract_renewal_employee_decision(
        request.auth, renewal_id, **payload.model_dump()
    )


@router.post(
    "contract-renewals/{renewal_id}/pm-decision",
    response={200: ContractRenewalDetail, **ERRORS},
)
def record_contract_renewal_pm_decision(
    request, renewal_id: Annotated[int, Field(ge=1)], payload: ContractRenewalPmDecisionInput
):
    return services.record_contract_renewal_pm_decision(
        request.auth, renewal_id, **payload.model_dump()
    )


@router.post(
    "contract-renewals/{renewal_id}/restart",
    response={200: ContractRenewalDetail, **ERRORS},
)
def restart_contract_renewal(
    request, renewal_id: Annotated[int, Field(ge=1)], payload: ContractRenewalRestartInput
):
    return services.restart_contract_renewal(request.auth, renewal_id, payload.reason)


@router.post(
    "contract-renewals/{renewal_id}/manual-result",
    response={200: ContractRenewalDetail, **ERRORS},
    operation_id="recordContractRenewalManualResult",
)
def record_contract_renewal_manual_result(
    request,
    renewal_id: Annotated[int, Field(ge=1)],
    payload: ContractRenewalManualResultInput,
):
    return services.record_contract_renewal_manual_result(
        request.auth, renewal_id, result=payload.result, reason=payload.reason
    )


@router.post(
    "contract-renewals/{renewal_id}/manual-complete",
    response={200: ContractRenewalDetail, **ERRORS},
    operation_id="completeContractRenewalFromContract",
)
def complete_contract_renewal_from_contract(
    request,
    renewal_id: Annotated[int, Field(ge=1)],
    payload: ContractRenewalManualCompleteInput,
):
    return services.complete_contract_renewal_from_contract(
        request.auth,
        renewal_id,
        contract_id=payload.contract_id,
        reason=payload.reason,
        salary_amount=payload.salary_amount,
        salary_unit=payload.salary_unit,
        signing_company=payload.signing_company,
    )


@router.get(
    "historical-contracts/people",
    response={200: list[HistoricalContractPersonOption], **ERRORS},
    operation_id="historicalEmploymentContractPeople",
)
def historical_contract_people(request, search: str = ""):
    return services.historical_contract_people(request.auth, search=search.strip()[:200])


@router.post(
    "historical-contracts",
    response={200: HistoricalContractCreated, **ERRORS},
    operation_id="addHistoricalEmploymentContract",
)
def add_historical_contract(
    request, payload: Form[HistoricalContractInput], file: File[UploadedFile | None] = None
):
    return services.add_historical_contract(request.auth, payload, file)


@router.post(
    "historical-contracts/{contract_id}/update",
    response={200: HistoricalContractCreated, **ERRORS},
    operation_id="updateHistoricalEmploymentContract",
)
def update_historical_contract(
    request,
    contract_id: int,
    payload: Form[HistoricalContractUpdateInput],
    file: File[UploadedFile | None] = None,
):
    return services.update_historical_contract(request.auth, contract_id, payload, file)


@router.post(
    "historical-contracts/export",
    response={200: None, **ERRORS},
    operation_id="exportHistoricalEmploymentContracts",
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
)
def export_historical_contracts(request, payload: HistoricalContractExportInput):
    return services.export_historical_contracts(request.auth, payload.contract_ids)


@router.get(
    "historical-contracts/{contract_id}/changes",
    response={200: HistoricalContractChangePage, **ERRORS},
    operation_id="listHistoricalEmploymentContractChanges",
)
def historical_contract_changes(
    request, contract_id: int, response: HttpResponse, offset: Annotated[int, Field(ge=0)] = 0
):
    response["Cache-Control"] = "private, no-store"
    return services.list_historical_contract_changes(request.auth, contract_id, offset=offset)


@router.get(
    "historical-contracts/{contract_id}/pdf",
    response={200: None, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
    operation_id="viewHistoricalEmploymentContractPdf",
)
def view_historical_contract_pdf(
    request,
    contract_id: int,
    download: bool = True,
    version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None,
):
    return services.view_historical_contract_pdf(
        request.auth, contract_id, download=download, version=version
    )


@router.post(
    "onboarding-contract-samples/{onboarding_id}/recover-task",
    response={200: bool, **ERRORS},
    operation_id="recoverOnboardingContractTask",
)
def recover_onboarding_contract_task(
    request, onboarding_id: int, payload: LocalContractRecoveryInput
):
    return services.recover_direct_contract(request.auth, onboarding_id, **payload.model_dump())


@router.post(
    "onboarding-contract-samples/{onboarding_id}/verify-retry",
    response={200: bool, **ERRORS},
    operation_id="verifyOnboardingContractRetry",
)
def verify_onboarding_contract_retry(request, onboarding_id: int, payload: LocalContractRetryInput):
    return services.approve_direct_contract_retry(
        request.auth, onboarding_id, **payload.model_dump()
    )


@router.post(
    "onboarding-contract-samples/{onboarding_id}/relaunch",
    response={200: bool, **ERRORS},
    operation_id="relaunchOnboardingContract",
)
def relaunch_onboarding_contract(request, onboarding_id: int, payload: LocalContractRelaunchInput):
    """Re-issue a contract that Fadada ended without a signature (rejected/expired)."""
    return services.retry_terminal_direct_contract(
        request.auth, onboarding_id, **payload.model_dump()
    )


@router.post(
    "onboarding-contract-samples/export",
    response={200: None, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
    operation_id="exportLocalOnboardingContracts",
)
def export_local_onboarding_contracts(request, payload: LocalContractExportInput):
    return services.export_local_onboarding_contracts(request.auth, payload.onboarding_ids)


@router.get(
    "onboarding-contract-samples/{onboarding_id}/pdf",
    response={200: None, **ERRORS},
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                }
            }
        }
    },
    operation_id="viewLocalOnboardingContractPdf",
)
def view_local_onboarding_contract_pdf(request, onboarding_id: int):
    return services.view_local_onboarding_contract_pdf(request.auth, onboarding_id)


@router.post(
    "onboarding-contract-samples/{onboarding_id}/termination",
    response={200: bool, **ERRORS},
    operation_id="recordLocalOnboardingContractTermination",
)
def record_local_onboarding_contract_termination(
    request, onboarding_id: int, payload: LocalContractTerminationInput
):
    return services.record_local_onboarding_contract_termination(
        request.auth, onboarding_id, payload
    )


@router.post(
    "onboarding-contract-samples/{onboarding_id}/terms",
    response={200: bool, **ERRORS},
    operation_id="recordLocalOnboardingContractTerms",
)
def record_local_onboarding_contract_terms(
    request, onboarding_id: int, payload: LocalContractTermsInput
):
    return services.record_local_onboarding_contract_terms(request.auth, onboarding_id, payload)


@router.post(
    "onboarding-samples/{onboarding_id}/register",
    response={200: LocalOnboardingRegistrationResult, **ERRORS},
    operation_id="registerLocalOnboardingPerson",
)
def register_local_onboarding_person(
    request, onboarding_id: int, payload: LocalOnboardingRegistrationInput
):
    return services.register_local_onboarding_person(request.auth, onboarding_id, payload)


@router.post(
    "onboarding-samples/{onboarding_id}/simulate",
    response={200: LocalOnboardingAccount, **ERRORS},
    operation_id="simulateLocalOnboardingAccount",
)
def simulate_local_onboarding_account(
    request, onboarding_id: int, payload: LocalOnboardingSimulationInput
):
    return services.simulate_local_onboarding_account(
        request.auth, onboarding_id, stage=payload.stage
    )


@router.post(
    "onboarding-samples/{onboarding_id}/contract-launch",
    response={200: LocalContractLaunch, **ERRORS},
    operation_id="simulateLocalContractLaunch",
)
def simulate_local_contract_launch(request, onboarding_id: int, payload: LocalContractLaunchInput):
    return services.simulate_local_contract_launch(
        request.auth, onboarding_id, action=payload.action
    )


@router.post(
    "onboarding-samples/{onboarding_id}/contract-receipt",
    response={200: LocalContractResult, **ERRORS},
    operation_id="simulateLocalContractReceipt",
)
def simulate_local_contract_receipt(
    request, onboarding_id: int, payload: LocalContractReceiptInput
):
    return services.simulate_local_contract_receipt(
        request.auth, onboarding_id, signed=payload.signed
    )


@router.get(
    "candidate-samples/training",
    response={200: list[LocalTrainingRow], **ERRORS},
    operation_id="localTrainingCandidates",
)
def local_training_candidates(request, recruitment_number: str | None = None):
    return services.local_training_candidates(request.auth, recruitment_number=recruitment_number)


@router.get(
    "candidate-samples/training/scope-options",
    response={200: list[LocalRegistrationOption], **ERRORS},
    operation_id="localTrainingScopeOptions",
)
def local_training_scope_options(request, kind: Literal["project", "department"], search: str = ""):
    return services.training_scope_options(request.auth, kind=kind, search=search.strip()[:200])


@router.post(
    "onboarding-samples/{onboarding_id}/exit",
    response={200: LocalOnboardingExit, **ERRORS},
    operation_id="requestLocalOnboardingExit",
)
def request_local_onboarding_exit(request, onboarding_id: int, payload: LocalOnboardingExitInput):
    return services.request_local_onboarding_exit(
        request.auth, onboarding_id, reason=payload.reason
    )


@router.get(
    "onboarding-materials/offer-sources",
    response={200: list[MaterialOfferSource], **ERRORS},
    operation_id="listOnboardingMaterialOfferSources",
)
def material_offer_sources(request, search: str = ""):
    return services.material_offer_sources(request.auth, search=search.strip()[:255])


@router.post(
    "onboarding-materials/offer-sources/sync",
    response={200: OnboardingOfferSourceSyncOut, 503: Error, **ERRORS},
    operation_id="syncOnboardingOfferSources",
)
@sensitive_variables()
def sync_onboarding_offer_sources(request):
    return services.sync_onboarding_offer_sources_action(request.auth)


@router.get(
    "onboarding-materials/offer-sources/sync/{job_id}",
    response={200: OnboardingOfferSourceSyncOut, **ERRORS},
    operation_id="onboardingOfferSourceSyncStatus",
)
@sensitive_variables()
def onboarding_offer_source_sync_status(request, job_id: int):
    return services.onboarding_offer_sync_status_action(request.auth, job_id)


@router.post(
    "onboarding-materials/offer-sources/{source_id}/link",
    response={200: MaterialIntakeLink, **ERRORS},
    operation_id="issueOnboardingMaterialOfferLink",
)
@sensitive_variables()
def issue_offer_material_link(request, source_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.issue_offer_material_link(request.auth, source_id)


@router.post(
    "onboarding-materials/manual-link",
    response={200: MaterialIntakeLink, **ERRORS},
    operation_id="issueManualOnboardingMaterialLink",
)
@sensitive_variables()
def issue_manual_material_link(request, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.issue_manual_material_link(request.auth)


@router.get(
    "onboarding-materials/submissions",
    response={200: MaterialReviewPage, **ERRORS},
    operation_id="listOnboardingMaterialSubmissions",
)
def material_submissions(
    request,
    response: HttpResponse,
    status: Literal["REVIEW", "PENDING", "MATCHED", "all"] = "REVIEW",
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
):
    response["Cache-Control"] = "private, no-store"
    return services.list_submitted_materials(
        request.auth, status=status, search=search.strip()[:255], offset=offset
    )


@router.post(
    "onboarding-materials/{intake_id}/retry-match",
    response={200: bool, **ERRORS},
    operation_id="retryOnboardingMaterialMatch",
)
def retry_material_match(request, intake_id: int):
    return services.retry_material_match(request.auth, intake_id)


@router.post(
    "onboarding-materials/{intake_id}/retry-match-result",
    response={200: MaterialMatchResult, **ERRORS},
    operation_id="retryOnboardingMaterialMatchResult",
)
def retry_material_match_result(request, intake_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.retry_material_match_result(request.auth, intake_id)


@router.post(
    "onboarding-materials/{intake_id}/sensitive/reveal",
    response={200: OnboardingMaterialSensitiveRevealOut, **ERRORS},
    operation_id="revealOnboardingMaterialSensitive",
)
@sensitive_variables()
def reveal_onboarding_material_sensitive(request, intake_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.reveal_submitted_material_sensitive(request.auth, intake_id)


@router.post(
    "onboarding-materials/{intake_id}/delete",
    response={200: OnboardingMaterialDeleteOut, **ERRORS},
    operation_id="deleteUnlinkedOnboardingMaterial",
)
@sensitive_variables()
def delete_unlinked_onboarding_material(
    request, intake_id: int, payload: OnboardingMaterialDeleteIn, response: HttpResponse
):
    response["Cache-Control"] = "private, no-store"
    return services.delete_unlinked_onboarding_material(
        request.auth, intake_id, reason=payload.reason
    )


@router.get(
    "onboarding-materials/{intake_id}/corrections",
    response={200: ContactCorrectionHistory, **ERRORS},
    operation_id="listOnboardingMaterialContactCorrections",
)
@sensitive_variables()
def material_contact_history(
    request, intake_id: int, response: HttpResponse, offset: Annotated[int, Field(ge=0)] = 0
):
    response["Cache-Control"] = "private, no-store"
    return services.contact_correction_history(request.auth, intake_id, offset=offset)


@router.post(
    "onboarding-materials/{intake_id}/corrections",
    response={200: ContactCorrectionReceipt, **ERRORS},
    operation_id="correctOnboardingMaterialContacts",
)
@sensitive_variables()
def material_contact_correction(
    request, intake_id: int, payload: ContactCorrectionInput, response: HttpResponse
):
    response["Cache-Control"] = "private, no-store"
    return services.correct_material_contacts(request.auth, intake_id, payload)


@router.get(
    "onboarding-materials/{intake_id}/education-corrections",
    response={200: ContactCorrectionHistory, **ERRORS},
    operation_id="listOnboardingMaterialEducationCorrections",
)
@sensitive_variables()
def material_education_history(
    request, intake_id: int, response: HttpResponse, offset: Annotated[int, Field(ge=0)] = 0
):
    response["Cache-Control"] = "private, no-store"
    return services.education_correction_history(request.auth, intake_id, offset=offset)


@router.post(
    "onboarding-materials/{intake_id}/education-corrections",
    response={200: ContactCorrectionReceipt, **ERRORS},
    operation_id="correctOnboardingMaterialEducation",
)
@sensitive_variables()
def material_education_correction(
    request, intake_id: int, payload: EducationCorrectionInput, response: HttpResponse
):
    response["Cache-Control"] = "private, no-store"
    return services.correct_material_education(request.auth, intake_id, payload)


@router.get(
    "onboarding-materials/{intake_id}/profile-corrections/{category}",
    response={200: ContactCorrectionHistory, **ERRORS},
    operation_id="listOnboardingMaterialProfileCorrections",
)
@sensitive_variables()
def material_profile_history(
    request,
    intake_id: int,
    category: MaterialProfileCategory,
    response: HttpResponse,
    offset: Annotated[int, Field(ge=0)] = 0,
):
    response["Cache-Control"] = "private, no-store"
    return services.material_profile_correction_history(
        request.auth, intake_id, category=category, offset=offset
    )


@router.post(
    "onboarding-materials/{intake_id}/profile-corrections/{category}",
    response={200: ContactCorrectionReceipt, **ERRORS},
    operation_id="correctOnboardingMaterialProfile",
)
@sensitive_variables()
def material_profile_correction(
    request,
    intake_id: int,
    category: MaterialProfileCategory,
    payload: MaterialProfileCorrectionInput,
    response: HttpResponse,
):
    response["Cache-Control"] = "private, no-store"
    return services.correct_material_profile(request.auth, intake_id, payload, category=category)


@router.get(
    "onboarding-materials/{intake_id}/attachment-corrections",
    response={200: ContactCorrectionHistory, **ERRORS},
    operation_id="listOnboardingMaterialAttachmentCorrections",
)
@sensitive_variables()
def material_attachment_history(
    request,
    intake_id: int,
    field: str,
    response: HttpResponse,
    offset: Annotated[int, Field(ge=0)] = 0,
):
    response["Cache-Control"] = "private, no-store"
    return services.attachment_history(request.auth, intake_id, field=field, offset=offset)


@router.post(
    "onboarding-materials/{intake_id}/attachment-corrections",
    response={200: AttachmentCorrectionReceipt, **ERRORS},
    operation_id="correctOnboardingMaterialAttachment",
)
@sensitive_variables()
def material_attachment_correction(
    request,
    intake_id: int,
    field: Form[str],
    expected_version: Form[int],
    reason: Form[str],
    request_id: Form[UUID],
    file: File[UploadedFile],
    response: HttpResponse,
):
    response["Cache-Control"] = "private, no-store"
    return services.correct_material_attachment(
        request.auth,
        intake_id,
        field=field,
        expected_version=expected_version,
        reason=reason,
        request_id=request_id,
        uploaded=file,
    )


@router.get(
    "onboarding-materials/{intake_id}/",
    response={200: SubmittedMaterial, **ERRORS},
    operation_id="readOnboardingMaterials",
)
@sensitive_variables()
def onboarding_materials(request, intake_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.submitted_material_detail(request.auth, intake_id)


@router.post(
    "candidate-samples/training/{candidate_id}/materials-link",
    response={200: MaterialIntakeLink, **ERRORS},
    operation_id="issueOnboardingMaterialsLink",
)
def issue_onboarding_materials_link(request, candidate_id: int):
    return services.issue_material_link(request.auth, candidate_id)


@router.post(
    "candidate-samples/training/{candidate_id}/scope",
    response={200: bool, **ERRORS},
    operation_id="assignLocalTrainingScope",
)
def assign_local_training_scope(request, candidate_id: int, payload: LocalTrainingScopeInput):
    return services.assign_training_scope(request.auth, candidate_id, **payload.model_dump())


@router.post(
    "candidate-samples/training/{candidate_id}",
    response={200: bool, **ERRORS},
    operation_id="recordLocalTrainingAction",
)
def record_local_training_action(request, candidate_id: int, payload: LocalTrainingAction):
    if payload.action == "verify":
        services.verify_local_recruitment_number(
            request.auth, candidate_id, recruitment_number=payload.recruitment_number
        )
    elif payload.action == "retry_link":
        return services.retry_formal_training_link(request.auth, candidate_id)
    elif payload.action == "retry_subsidy":
        return services.retry_training_subsidy(request.auth, candidate_id)
    else:
        day, outcome = {
            "day_one": (1, "passed"),
            "day_two": (2, "passed"),
            "day_three": (3, "passed"),
            "day_one_eliminated": (1, "eliminated"),
            "day_two_eliminated": (2, "eliminated"),
            "day_three_eliminated": (3, "eliminated"),
        }[payload.action]
        services.record_local_training_pass(
            request.auth,
            candidate_id,
            day=day,
            outcome=outcome,
            subsidy_days=payload.subsidy_days,
        )
    return True


@router.post(
    "candidate-samples/training/{candidate_id}/history-corrections",
    response={200: bool, **ERRORS},
    operation_id="correctLegacyTrainingHistory",
)
def correct_legacy_training_history(
    request, candidate_id: int, payload: LocalTrainingHistoryCorrection
):
    day, outcome = {
        "day_one_eliminated": (1, "eliminated"),
        "day_two_eliminated": (2, "eliminated"),
        "day_three_eliminated": (3, "eliminated"),
        "day_two_passed": (2, "passed"),
        "day_three_passed": (3, "passed"),
    }[payload.action]
    services.record_local_training_pass(
        request.auth,
        candidate_id,
        day=day,
        outcome=outcome,
        subsidy_days=payload.subsidy_days,
        correction_reason=payload.correction_reason,
    )
    return True


# ---------------------------------------------------------------------------
# MMOS 2.18.0 闭环 A：合同模板库、发送规则与签约主体电子签配置
# ---------------------------------------------------------------------------


@router.get(
    "contract-templates/variables",
    response={200: ContractVariableCatalogOut, **ERRORS},
    operation_id="listContractTemplateVariables",
)
def list_contract_template_variables(request):
    return services.get_contract_template_variables(request.auth)


@router.get(
    "contract-templates",
    response={200: ContractTemplatePageOut, **ERRORS},
    operation_id="listContractTemplates",
)
def list_contract_templates(
    request,
    status: str | None = None,
    contract_type: str | None = None,
    keyword: str | None = None,
    page: Annotated[int, Field(ge=1)] = 1,
    page_size: Annotated[int, Field(ge=1, le=100)] = 20,
):
    return services.list_contract_templates(
        request.auth,
        status=status,
        contract_type=contract_type,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )


@router.post(
    "contract-templates",
    response={200: ContractTemplateDetailOut, **ERRORS},
    operation_id="createContractTemplate",
)
def create_contract_template(
    request,
    name: Form[str],
    contract_type: Form[str],
    file: File[UploadedFile],
    code: Form[str] = "",
    signing_order: Form[str] = "EMPLOYEE_FIRST",
    enable_cross_page_seal: Form[bool] = False,
    allow_manual_select: Form[bool] = True,
    cross_page_seal_config_json: Form[str] = "",
    sign_anchors_json: Form[str] = "",
    default_term_config_json: Form[str] = "",
    field_mappings_json: Form[str] = "",
    change_note: Form[str] = "",
):
    return services.create_contract_template(
        request.auth,
        code=code,
        name=name,
        contract_type=contract_type,
        uploaded_file=file,
        signing_order=signing_order,
        enable_cross_page_seal=enable_cross_page_seal,
        allow_manual_select=allow_manual_select,
        cross_page_seal_config_raw=cross_page_seal_config_json,
        sign_anchors_raw=sign_anchors_json,
        default_term_config_raw=default_term_config_json,
        field_mappings_raw=field_mappings_json,
        change_note=change_note,
    )


@router.get(
    "contract-templates/{int:template_id}",
    response={200: ContractTemplateDetailOut, **ERRORS},
    operation_id="getContractTemplate",
)
def get_contract_template(request, template_id: int):
    return services.get_contract_template_detail(request.auth, template_id)


@router.patch(
    "contract-templates/{int:template_id}",
    response={200: ContractTemplateDetailOut, **ERRORS},
    operation_id="updateContractTemplate",
)
def update_contract_template(
    request,
    template_id: int,
    payload: ContractTemplateUpdateIn,
):
    return services.update_contract_template(
        request.auth, template_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "contract-templates/{int:template_id}/delete",
    response={200: ContractTemplateDeleteOut, **ERRORS},
    operation_id="deleteContractTemplateDraft",
)
def delete_contract_template_draft(
    request,
    template_id: int,
    payload: ContractTemplateDeleteIn,
):
    return services.delete_contract_template_draft(request.auth, template_id, reason=payload.reason)


@router.post(
    "contract-templates/{int:template_id}/versions",
    response={200: ContractTemplateDetailOut, **ERRORS},
    operation_id="uploadContractTemplateVersion",
)
def upload_contract_template_version(
    request,
    template_id: int,
    file: File[UploadedFile],
    change_note: Form[str] = "",
    publish_immediately: Form[bool] = False,
    field_mappings_json: Form[str] = "",
):
    return services.upload_contract_template_version(
        request.auth,
        template_id,
        uploaded_file=file,
        change_note=change_note,
        publish_immediately=publish_immediately,
        field_mappings_raw=field_mappings_json,
    )


@router.get(
    "contract-templates/{int:template_id}/versions/{int:version_id}/download",
    response=ERRORS,
    operation_id="downloadContractTemplateVersion",
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                }
            }
        }
    },
)
def download_contract_template_version(request, template_id: int, version_id: int):
    content, file_name = services.download_contract_template_version(
        request.auth, template_id, version_id
    )
    response = FileResponse(
        BytesIO(content),
        as_attachment=True,
        filename=file_name,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post(
    "contract-templates/{int:template_id}/versions/{int:version_id}/preview-pdf",
    response={503: Error, **ERRORS},
    operation_id="previewContractTemplateVersionPdf",
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
)
@sensitive_variables()
def preview_contract_template_version_pdf(
    request,
    template_id: int,
    version_id: int,
    payload: ContractTemplatePreviewIn | None = None,
):
    body = payload.model_dump() if payload is not None else {}
    rendered = services.preview_contract_template_version_pdf(
        request.auth,
        template_id,
        version_id,
        person_id=body.get("person_id"),
        field_overrides=body.get("field_overrides"),
    )
    response = HttpResponse(rendered["pdf_bytes"], content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{rendered["file_name"]}"'
    response["X-MMOS-Pdf-Pages"] = str(rendered["page_count"])
    response["X-MMOS-Pdf-Cache-Hit"] = "1" if rendered["cache_hit"] else "0"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post(
    "contract-dispatch-rules/simulate",
    response={200: ContractDispatchRuleSimulateOut, **ERRORS},
    operation_id="simulateContractDispatchRule",
)
@sensitive_variables()
def simulate_contract_dispatch_rule(request, payload: ContractDispatchRuleSimulateIn):
    return services.simulate_contract_dispatch_rule(request.auth, payload.model_dump())


@router.get(
    "contract-dispatch-rules",
    response={200: ContractDispatchRuleListOut, **ERRORS},
    operation_id="listContractDispatchRules",
)
def list_contract_dispatch_rules(
    request,
    scene: str | None = None,
    is_enabled: bool | None = None,
    template_id: int | None = None,
):
    return services.list_contract_dispatch_rules(
        request.auth,
        scene=scene,
        is_enabled=is_enabled,
        template_id=template_id,
    )


@router.post(
    "contract-dispatch-rules",
    response={200: ContractDispatchRuleOut, **ERRORS},
    operation_id="createContractDispatchRule",
)
def create_contract_dispatch_rule(request, payload: ContractDispatchRuleCreateIn):
    return services.create_contract_dispatch_rule(request.auth, payload.model_dump())


@router.patch(
    "contract-dispatch-rules/{int:rule_id}",
    response={200: ContractDispatchRuleOut, **ERRORS},
    operation_id="updateContractDispatchRule",
)
def update_contract_dispatch_rule(
    request,
    rule_id: int,
    payload: ContractDispatchRuleUpdateIn,
):
    return services.update_contract_dispatch_rule(
        request.auth, rule_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "contract-dispatch-rules/{int:rule_id}/toggle",
    response={200: ContractDispatchRuleOut, **ERRORS},
    operation_id="toggleContractDispatchRule",
)
def toggle_contract_dispatch_rule(
    request,
    rule_id: int,
    payload: ContractDispatchRuleToggleIn,
):
    return services.toggle_contract_dispatch_rule(
        request.auth,
        rule_id,
        is_enabled=payload.is_enabled,
        reason=payload.reason,
    )


@router.get(
    "contract-signing-entities",
    response={200: ContractSigningEntityListOut, **ERRORS},
    operation_id="listContractSigningEntities",
)
def list_contract_signing_entities(request):
    return services.list_contract_signing_entities(request.auth)


@router.post(
    "contract-signing-entities",
    response={200: ContractSigningEntityOut, **ERRORS},
    operation_id="createContractSigningEntity",
)
def create_contract_signing_entity(request, payload: ContractSigningEntityCreateIn):
    return services.create_contract_signing_entity(request.auth, payload.model_dump())


@router.patch(
    "contract-signing-entities/{int:config_id}",
    response={200: ContractSigningEntityOut, **ERRORS},
    operation_id="updateContractSigningEntity",
)
def update_contract_signing_entity(
    request,
    config_id: int,
    payload: ContractSigningEntityUpdateIn,
):
    return services.update_contract_signing_entity(
        request.auth, config_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "contract-signing-entities/{int:config_id}/verify",
    response={200: ContractSigningEntityVerifyOut, **ERRORS},
    operation_id="verifyContractSigningEntity",
)
def verify_contract_signing_entity(request, config_id: int):
    return services.verify_contract_signing_entity(request.auth, config_id)


# ---------------------------------------------------------------------------
# MMOS 2.18.0 闭环 B：批量发合同、样例预览、批次台账、外部认领、催签链接与人员解析
# （所有静态路径严格排在 {int:batch_id} / {int:contract_id} 之前）
# ---------------------------------------------------------------------------


@router.get(
    "contract-batches/template-options",
    response={200: ContractBatchTemplateOptionsOut, **ERRORS},
    operation_id="listContractBatchTemplateOptions",
)
def list_contract_batch_template_options(request):
    return services.list_dispatchable_contract_template_options(request.auth)


@router.post(
    "contract-batches/preflight",
    response={200: ContractBatchPreflightOut, **ERRORS},
    operation_id="preflightContractBatch",
)
@sensitive_variables()
def preflight_contract_batch(request, payload: ContractBatchPreflightIn):
    return services.preflight_contract_batch(request.auth, payload.model_dump())


@router.post(
    "contract-batches/preview-pdf",
    response={200: bytes, **ERRORS},
    operation_id="previewContractBatchPdf",
)
@sensitive_variables()
def preview_contract_batch_pdf(request, payload: ContractBatchPreviewPdfIn):
    pdf_bytes, page_count, fingerprint, sample_person_id, sample_item_key = (
        services.preview_contract_batch_pdf(request.auth, payload.model_dump())
    )
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="contract-batch-sample-preview.pdf"'
    response["X-MMOS-Pdf-Pages"] = str(page_count)
    response["X-MMOS-Preview-Fingerprint"] = fingerprint
    if sample_person_id is not None:
        response["X-MMOS-Sample-Person-Id"] = str(sample_person_id)
    if sample_item_key:
        response["X-MMOS-Sample-Item-Key"] = sample_item_key
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post(
    "contract-batches/dispatch",
    response={200: ContractDispatchBatchDetailOut, **ERRORS},
    operation_id="dispatchContractBatch",
)
@sensitive_variables()
def dispatch_contract_batch(request, payload: ContractBatchDispatchIn):
    return services.dispatch_contract_batch(request.auth, payload.model_dump())


@router.post(
    "contract-batches/resolve-people",
    response={200: ResolveBatchPeopleOut, **ERRORS},
    operation_id="resolveContractBatchPeople",
)
def resolve_contract_batch_people(request, payload: ResolveBatchPeopleIn):
    return services.resolve_contract_batch_people(request.auth, payload.model_dump())


@router.get(
    "contract-batches",
    response={200: ContractDispatchBatchListOut, **ERRORS},
    operation_id="listContractBatches",
)
def list_contract_batches(
    request,
    entry_source: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_contract_batches(
        request.auth,
        entry_source=entry_source,
        offset=offset,
        limit=limit,
    )


@router.get(
    "contract-batches/{int:batch_id}",
    response={200: ContractDispatchBatchDetailOut, **ERRORS},
    operation_id="getContractBatchDetail",
)
def get_contract_batch_detail(
    request,
    batch_id: int,
    item_status: str | None = None,
):
    return services.get_contract_batch_detail(
        request.auth,
        batch_id,
        item_status=item_status,
    )


@router.post(
    "contract-batches/{int:batch_id}/items/{int:item_id}/retry",
    response={200: ContractDispatchBatchDetailOut, **ERRORS},
    operation_id="retryContractBatchItem",
)
@sensitive_variables()
def retry_contract_batch_item(request, batch_id: int, item_id: int):
    return services.retry_contract_batch_item(request.auth, batch_id, item_id)


@router.post(
    "contract-batches/{int:batch_id}/items/{int:item_id}/rollback-source",
    response={200: ContractDispatchBatchDetailOut, **ERRORS},
    operation_id="rollbackContractBatchItemSource",
)
@sensitive_variables()
def rollback_contract_batch_item_source(request, batch_id: int, item_id: int):
    return services.rollback_contract_batch_item_source(request.auth, batch_id, item_id)


@router.post(
    "contracts/claim-external-fadada",
    response={200: ExternalFadadaClaimOut, **ERRORS},
    operation_id="claimExternalFadadaContract",
)
@sensitive_variables()
def claim_external_fadada_contract(request, payload: ExternalFadadaClaimIn):
    return services.claim_external_fadada_contract(request.auth, payload.model_dump())


@router.post(
    "contracts/{int:contract_id}/signing-url",
    response={200: ContractSigningUrlOut, **ERRORS},
    operation_id="getContractSigningUrl",
)
@sensitive_variables()
def get_contract_signing_url(request, contract_id: int):
    return services.get_contract_signing_url(request.auth, contract_id)


@router.post(
    "contracts/{int:contract_id}/cancel",
    response={200: ContractSigningCancelOut, **ERRORS},
    operation_id="cancelContractSigningTask",
)
@sensitive_variables()
def cancel_contract_signing_task(
    request,
    contract_id: int,
    payload: ContractSigningCancelIn,
    response: HttpResponse,
):
    response["Cache-Control"] = "private, no-store"
    return services.cancel_fadada_contract(request.auth, contract_id, reason=payload.reason)


# ---------------------------------------------------------------------------
# MMOS 2.18.0 闭环 C：主体反查、跨公司换签双文书、实习留任草稿、纯兼职例外、批量补录与社保专项确认书
# ---------------------------------------------------------------------------


@router.get(
    "contract-scenarios/options",
    response={200: ContractScenarioOptionsOut, **ERRORS},
    operation_id="listContractScenarioOptions",
)
def list_contract_scenario_options(request):
    return services.list_contract_scenario_options(request.auth)


@router.get(
    "contract-scenarios/people/{int:person_id}/contracts",
    response={200: PersonScenarioContractListOut, **ERRORS},
    operation_id="listPersonContractsForScenarios",
)
def list_person_contracts_for_scenarios(request, person_id: int):
    return services.list_person_contracts_for_scenarios(request.auth, person_id)


@router.post(
    "contract-scenarios/resolve-company",
    response={200: ResolveContractCompanyOut, **ERRORS},
    operation_id="resolveContractCompany",
)
def resolve_contract_company(request, payload: ResolveContractCompanyIn):
    return services.resolve_contract_company_api(request.auth, payload.model_dump())


@router.post(
    "contract-scenarios/cross-company-resign/preflight",
    response={200: CrossCompanyResignPreflightOut, **ERRORS},
    operation_id="preflightCrossCompanyResign",
)
@sensitive_variables()
def preflight_cross_company_resign(request, payload: CrossCompanyResignPreflightIn):
    return services.preflight_cross_company_resign(request.auth, payload.model_dump())


@router.post(
    "contract-scenarios/cross-company-resign/dispatch",
    response={200: CrossCompanyResignDispatchOut, **ERRORS},
    operation_id="dispatchCrossCompanyResign",
)
@sensitive_variables()
def dispatch_cross_company_resign(request, payload: CrossCompanyResignDispatchIn):
    return services.dispatch_cross_company_resign(request.auth, payload.model_dump())


@router.post(
    "contract-scenarios/cross-company-resign/batch-preflight",
    response={200: CrossCompanyResignBatchPreflightOut, **ERRORS},
    operation_id="preflightCrossCompanyResignBatch",
)
@sensitive_variables()
def preflight_cross_company_resign_batch(request, payload: CrossCompanyResignBatchPreflightIn):
    return services.preflight_cross_company_resign_batch(request.auth, payload.model_dump())


@router.post(
    "contract-scenarios/cross-company-resign/batch-dispatch",
    response={200: CrossCompanyResignBatchDispatchOut, **ERRORS},
    operation_id="dispatchCrossCompanyResignBatch",
)
@sensitive_variables()
def dispatch_cross_company_resign_batch(request, payload: CrossCompanyResignBatchDispatchIn):
    return services.dispatch_cross_company_resign_batch(request.auth, payload.model_dump())


@router.get(
    "contract-scenarios/intern-retentions",
    response={200: InternRetentionDraftListOut, **ERRORS},
    operation_id="listInternRetentionDrafts",
)
def list_intern_retention_drafts(
    request,
    status: str | None = None,
    search: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_intern_retention_drafts(
        request.auth,
        status=status,
        search=search.strip()[:200],
        offset=offset,
        limit=limit,
    )


@router.post(
    "contract-scenarios/intern-retentions",
    response={200: InternRetentionDraftOut, **ERRORS},
    operation_id="createInternRetentionDraft",
)
@sensitive_variables()
def create_intern_retention_draft(request, payload: InternRetentionDraftCreateIn):
    return services.create_intern_retention_draft(request.auth, payload.model_dump())


@router.patch(
    "contract-scenarios/intern-retentions/{int:draft_id}",
    response={200: InternRetentionDraftOut, **ERRORS},
    operation_id="updateInternRetentionDraft",
)
@sensitive_variables()
def update_intern_retention_draft(request, draft_id: int, payload: InternRetentionDraftUpdateIn):
    return services.update_intern_retention_draft(
        request.auth, draft_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "contract-scenarios/part-time-exceptions/submit",
    response={200: PartTimeExceptionBatchSubmitOut, **ERRORS},
    operation_id="submitPartTimeExceptionRequests",
)
@sensitive_variables()
def submit_part_time_exception_requests(request, payload: PartTimeExceptionBatchSubmitIn):
    return services.submit_part_time_exception_requests(request.auth, payload.model_dump())


@router.get(
    "contract-scenarios/part-time-exceptions",
    response={200: PartTimeExceptionListOut, **ERRORS},
    operation_id="listPartTimeExceptionRequests",
)
def list_part_time_exception_requests(
    request,
    project_id: int | None = None,
    status: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_part_time_exception_requests(
        request.auth,
        project_id=project_id,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.post(
    "contract-scenarios/part-time-exceptions/{int:request_id}/review",
    response={200: PartTimeExceptionOut, **ERRORS},
    operation_id="reviewPartTimeExceptionRequest",
)
@sensitive_variables()
def review_part_time_exception_request(
    request, request_id: int, payload: PartTimeExceptionReviewIn
):
    return services.review_part_time_exception_request(
        request.auth, request_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "contract-scenarios/historical-backfill",
    response={200: HistoricalBackfillBatchOut, **ERRORS},
    operation_id="batchBackfillHistoricalContracts",
)
@sensitive_variables()
def batch_backfill_historical_contracts(request, payload: HistoricalBackfillBatchIn):
    return services.batch_backfill_historical_contracts(request.auth, payload.model_dump())


@router.get(
    "contract-scenarios/missing-main-contracts",
    response={200: MissingMainContractListOut, **ERRORS},
    operation_id="listMissingMainContracts",
)
def list_missing_main_contracts(
    request,
    search: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_missing_main_contracts(
        request.auth,
        search=search.strip()[:200],
        offset=offset,
        limit=limit,
    )


@router.get(
    "contract-scenarios/social-security-confirmations",
    response={200: SocialSecurityConfirmationListOut, **ERRORS},
    operation_id="listSocialSecurityConfirmations",
)
def list_social_security_confirmations(
    request,
    person_id: int | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_social_security_confirmations(
        request.auth,
        person_id=person_id,
        offset=offset,
        limit=limit,
    )


@router.post(
    "contract-scenarios/social-security-confirmations",
    response={200: SocialSecurityConfirmationOut, **ERRORS},
    operation_id="createSocialSecurityConfirmation",
)
@sensitive_variables()
def create_social_security_confirmation(request, payload: SocialSecurityConfirmationCreateIn):
    return services.create_social_security_confirmation(request.auth, payload.model_dump())


@router.post(
    "contract-scenarios/social-security-confirmations/batch-create",
    response={200: SocialSecurityConfirmationBatchCreateOut, **ERRORS},
    operation_id="batchCreateSocialSecurityConfirmations",
)
@sensitive_variables()
def batch_create_social_security_confirmations(
    request, payload: SocialSecurityConfirmationBatchCreateIn
):
    return services.batch_create_social_security_confirmations(request.auth, payload.model_dump())


# ---------------------------------------------------------------------------
# MMOS 2.18.0 闭环 D：证明模板库、预盖章底板、5 步批量发证明、飞书单聊推送与学校原件
# ---------------------------------------------------------------------------


@router.get(
    "certificate-baseplates",
    response={200: CertificateBaseplateListOut, **ERRORS},
    operation_id="listCertificateBaseplates",
)
def list_certificate_baseplates(
    request,
    company_id: int | None = None,
    status: str | None = None,
):
    return services.list_certificate_baseplates(request.auth, company_id=company_id, status=status)


@router.post(
    "certificate-baseplates",
    response={200: CertificateBaseplateOut, **ERRORS},
    operation_id="createCertificateBaseplate",
)
def create_certificate_baseplate(
    request,
    company_id: Form[int],
    name: Form[str],
    file: File[UploadedFile],
    code: Form[str] = "",
    auto_approve: Form[bool] = False,
):
    return services.create_certificate_baseplate(
        request.auth,
        company_id=company_id,
        code=code,
        name=name,
        uploaded_file=file,
        approve_immediately=auto_approve,
    )


@router.patch(
    "certificate-baseplates/{int:baseplate_id}",
    response={200: CertificateBaseplateOut, **ERRORS},
    operation_id="updateCertificateBaseplateStatus",
)
def update_certificate_baseplate_status(
    request,
    baseplate_id: int,
    payload: CertificateBaseplateStatusUpdateIn,
):
    return services.update_certificate_baseplate_status(
        request.auth,
        baseplate_id,
        status=payload.status,
        reason=payload.reason,
    )


@router.get(
    "certificate-templates/variables",
    response={200: CertificateVariableCatalogOut, **ERRORS},
    operation_id="getCertificateVariables",
)
def get_certificate_variables(request):
    return services.get_certificate_variables(request.auth)


@router.get(
    "certificate-templates/dispatch-options",
    response={200: CertificateDispatchTemplateOptionsOut, **ERRORS},
    operation_id="listDispatchableCertificateTemplateOptions",
)
def list_dispatchable_certificate_template_options(request):
    return services.list_dispatchable_certificate_template_options(request.auth)


@router.get(
    "certificate-templates",
    response={200: CertificateTemplateListOut, **ERRORS},
    operation_id="listCertificateTemplates",
)
def list_certificate_templates(
    request,
    company_id: int | None = None,
    certificate_type: str = "",
    status: str | None = None,
    keyword: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_certificate_templates(
        request.auth,
        company_id=company_id,
        certificate_type=certificate_type.strip()[:64],
        status=status,
        keyword=keyword.strip()[:200],
        offset=offset,
        limit=limit,
    )


@router.post(
    "certificate-templates",
    response={200: CertificateTemplateDetailOut, **ERRORS},
    operation_id="createCertificateTemplate",
)
def create_certificate_template(
    request,
    company_id: Form[int],
    name: Form[str],
    certificate_type: Form[str],
    file: File[UploadedFile],
    code: Form[str] = "",
    baseplate_id: Form[int | None] = None,
    field_mappings_json: Form[str] = "",
    allow_manual_select: Form[bool] = True,
    change_note: Form[str] = "",
):
    return services.create_certificate_template(
        request.auth,
        company_id=company_id,
        code=code,
        name=name,
        certificate_type=certificate_type,
        uploaded_file=file,
        baseplate_id=baseplate_id,
        field_mappings_raw=field_mappings_json,
        allow_manual_select=allow_manual_select,
        change_note=change_note,
    )


@router.get(
    "certificate-templates/{int:template_id}",
    response={200: CertificateTemplateDetailOut, **ERRORS},
    operation_id="getCertificateTemplateDetail",
)
def get_certificate_template_detail(request, template_id: int):
    return services.get_certificate_template_detail(request.auth, template_id)


@router.patch(
    "certificate-templates/{int:template_id}",
    response={200: CertificateTemplateDetailOut, **ERRORS},
    operation_id="updateCertificateTemplate",
)
def update_certificate_template(
    request,
    template_id: int,
    payload: CertificateTemplateUpdateIn,
):
    return services.update_certificate_template(
        request.auth,
        template_id,
        payload.model_dump(exclude_unset=True),
    )


@router.post(
    "certificate-templates/{int:template_id}/delete",
    response={200: CertificateTemplateDeleteOut, **ERRORS},
    operation_id="deleteCertificateTemplateDraft",
)
def delete_certificate_template_draft(
    request,
    template_id: int,
    payload: CertificateTemplateDeleteIn,
):
    return services.delete_certificate_template_draft(
        request.auth,
        template_id,
        reason=payload.reason,
    )


@router.post(
    "certificate-templates/{int:template_id}/versions",
    response={200: CertificateTemplateDetailOut, **ERRORS},
    operation_id="uploadCertificateTemplateVersion",
)
def upload_certificate_template_version(
    request,
    template_id: int,
    file: File[UploadedFile],
    baseplate_id: Form[int | None] = None,
    field_mappings_json: Form[str] = "",
    change_note: Form[str] = "",
    publish_immediately: Form[bool] = False,
):
    return services.upload_certificate_template_version(
        request.auth,
        template_id,
        uploaded_file=file,
        baseplate_id=baseplate_id,
        field_mappings_raw=field_mappings_json,
        change_note=change_note,
        publish_immediately=publish_immediately,
    )


@router.get(
    "certificate-templates/{int:template_id}/versions/{int:version_id}/download",
    response=ERRORS,
    operation_id="downloadCertificateTemplateVersion",
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                }
            }
        }
    },
)
def download_certificate_template_version(request, template_id: int, version_id: int):
    return services.download_certificate_template_version(request.auth, template_id, version_id)


@router.post(
    "certificate-templates/{int:template_id}/versions/{int:version_id}/preview-pdf",
    response={503: Error, **ERRORS},
    operation_id="previewCertificateTemplateVersionPdf",
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
)
@sensitive_variables()
def preview_certificate_template_version_pdf(
    request,
    template_id: int,
    version_id: int,
    payload: CertificateTemplatePreviewIn | None = None,
):
    body = payload.model_dump() if payload is not None else {}
    pdf_bytes, page_count, baseplate_source = services.preview_certificate_template_version_pdf(
        request.auth,
        template_id,
        version_id,
        field_overrides=body.get("field_overrides"),
    )
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="certificate-template-preview.pdf"'
    response["X-MMOS-Pdf-Pages"] = str(page_count)
    response["X-MMOS-Baseplate-Applied"] = "true" if baseplate_source != "NONE" else "false"
    response["X-MMOS-Baseplate-Source"] = baseplate_source
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


@router.get(
    "certificate-applications",
    response={200: CertificateApplicationListOut, **ERRORS},
    operation_id="listCertificateApplications",
)
def list_certificate_applications(
    request,
    person_id: int | None = None,
    certificate_type: str = "",
    approval_status: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_certificate_applications(
        request.auth,
        person_id=person_id,
        certificate_type=certificate_type.strip()[:64],
        approval_status=approval_status,
        offset=offset,
        limit=limit,
    )


@router.post(
    "certificate-applications",
    response={200: CertificateApplicationOut, **ERRORS},
    operation_id="createCertificateApplication",
)
@sensitive_variables()
def create_certificate_application(request, payload: CertificateApplicationCreateIn):
    return services.create_certificate_application(request.auth, payload.model_dump())


@router.post(
    "certificate-batches/preflight",
    response={200: CertificateBatchPreflightOut, **ERRORS},
    operation_id="preflightCertificateBatch",
)
@sensitive_variables()
def preflight_certificate_batch(request, payload: CertificateBatchPreflightIn):
    return services.preflight_certificate_batch(request.auth, payload.model_dump())


@router.post(
    "certificate-batches/preview-pdf",
    response={503: Error, **ERRORS},
    operation_id="previewCertificateBatchPdf",
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
)
@sensitive_variables()
def preview_certificate_batch_pdf(request, payload: CertificateBatchPreviewPdfIn):
    (
        pdf_bytes,
        page_count,
        fingerprint,
        sample_person_id,
        sample_item_key,
        preview_token,
    ) = services.preview_certificate_batch_pdf(request.auth, payload.model_dump())
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="certificate-batch-sample-preview.pdf"'
    response["X-MMOS-Pdf-Pages"] = str(page_count)
    response["X-MMOS-Preview-Fingerprint"] = fingerprint
    response["X-MMOS-Preview-Token"] = preview_token
    response["X-MMOS-Sample-Person-Id"] = str(sample_person_id)
    if sample_item_key:
        response["X-MMOS-Sample-Item-Key"] = sample_item_key
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


@router.post(
    "certificate-batches/dispatch",
    response={200: CertificateBatchDetailOut, **ERRORS},
    operation_id="dispatchCertificateBatch",
)
@sensitive_variables()
def dispatch_certificate_batch(request, payload: CertificateBatchDispatchIn):
    return services.dispatch_certificate_batch(request.auth, payload.model_dump())


@router.get(
    "certificate-batches/{int:batch_id}",
    response={200: CertificateBatchDetailOut, **ERRORS},
    operation_id="getCertificateBatchDetail",
)
def get_certificate_batch_detail(request, batch_id: int):
    return services.get_certificate_batch_detail(request.auth, batch_id)


@router.post(
    "certificate-records/resignation-trigger",
    response={200: ResignationCertificateTriggerOut, **ERRORS},
    operation_id="triggerResignationCertificateEvaluation",
)
@sensitive_variables()
def trigger_resignation_certificate_evaluation(request, payload: ResignationCertificateTriggerIn):
    return services.trigger_resignation_certificate_evaluation_api(
        request.auth, payload.model_dump()
    )


@router.get(
    "certificate-records",
    response={200: CertificateRecordListOut, **ERRORS},
    operation_id="listCertificateRecords",
)
def list_certificate_records(
    request,
    person_id: int | None = None,
    certificate_type: str = "",
    status: str | None = None,
    search: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_certificate_records(
        request.auth,
        person_id=person_id,
        certificate_type=certificate_type.strip()[:64],
        status=status,
        search=search.strip()[:200],
        offset=offset,
        limit=limit,
    )


@router.get(
    "certificate-records/{int:record_id}",
    response={200: CertificateRecordOut, **ERRORS},
    operation_id="getCertificateRecordDetail",
)
def get_certificate_record_detail(request, record_id: int):
    return services.get_certificate_record_detail(request.auth, record_id)


@router.get(
    "certificate-records/{int:record_id}/pdf",
    response=ERRORS,
    operation_id="downloadCertificateRecordPdf",
    openapi_extra={
        "responses": {
            200: {
                "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}
            }
        }
    },
)
def download_certificate_record_pdf(request, record_id: int):
    return services.download_certificate_record_pdf(request.auth, record_id)


@router.post(
    "certificate-records/{int:record_id}/query-delivery",
    response={200: CertificateRecordOut, **ERRORS},
    operation_id="queryCertificateDeliveryStatus",
)
def query_certificate_delivery_status(
    request,
    record_id: int,
    payload: CertificateDeliveryQueryIn | None = None,
):
    body = payload.model_dump() if payload is not None else {}
    return services.query_certificate_delivery_status(
        request.auth,
        record_id,
        resolved_status=body.get("resolved_status"),
        confirmed_message_id=body.get("confirmed_message_id", ""),
        note=body.get("note", ""),
    )


@router.post(
    "certificate-records/{int:record_id}/retry-delivery",
    response={200: CertificateRecordOut, **ERRORS},
    operation_id="retryCertificateDelivery",
)
@sensitive_variables()
def retry_certificate_delivery(request, record_id: int):
    return services.retry_certificate_delivery(request.auth, record_id)


@router.post(
    "certificate-records/{int:record_id}/reverify",
    response={200: CertificateRecordOut, **ERRORS},
    operation_id="reverifyCertificateRecord",
)
@sensitive_variables()
def reverify_certificate_record(request, record_id: int):
    return services.reverify_certificate_record(request.auth, record_id)


@router.get(
    "school-documents",
    response={200: SchoolDocumentListOut, **ERRORS},
    operation_id="listSchoolDocuments",
)
def list_school_documents(
    request,
    person_id: int | None = None,
    doc_type: str | None = None,
    seal_status: str | None = None,
    search: str = "",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    return services.list_school_documents(
        request.auth,
        person_id=person_id,
        doc_type=doc_type,
        seal_status=seal_status,
        search=search.strip()[:200],
        offset=offset,
        limit=limit,
    )


@router.post(
    "school-documents",
    response={200: SchoolDocumentOut, **ERRORS},
    operation_id="uploadSchoolDocument",
)
def upload_school_document(
    request,
    person_id: Form[int],
    doc_type: Form[str],
    file: File[UploadedFile],
    internship_period_start: Form[date | None] = None,
    internship_period_end: Form[date | None] = None,
    remark: Form[str] = "",
):
    return services.upload_school_document(
        request.auth,
        person_id=person_id,
        doc_type=doc_type,
        upload=file,
        internship_period_start=internship_period_start,
        internship_period_end=internship_period_end,
        remark=remark,
    )


@router.post(
    "school-documents/{int:doc_id}/seal",
    response={200: SchoolDocumentOut, **ERRORS},
    operation_id="updateSchoolDocumentSeal",
)
def update_school_document_seal(
    request,
    doc_id: int,
    seal_requested: Form[bool | None] = None,
    seal_status: Form[str | None] = None,
    seal_approval_ref: Form[str | None] = None,
    company_id: Form[int | None] = None,
    remark: Form[str | None] = None,
    file: File[UploadedFile] | None = None,
):
    return services.update_school_document_seal(
        request.auth,
        doc_id,
        seal_requested=seal_requested,
        seal_status=seal_status,
        seal_approval_ref=seal_approval_ref,
        company_id=company_id,
        final_upload=file,
        remark=remark,
    )


@router.get(
    "school-documents/{int:doc_id}/file",
    response=ERRORS,
    operation_id="downloadSchoolDocumentFile",
    openapi_extra={
        "responses": {
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            }
        }
    },
)
def download_school_document_file(
    request,
    doc_id: int,
    kind: Literal["original", "final"] = "original",
):
    return services.download_school_document_file(request.auth, doc_id, kind=kind)
