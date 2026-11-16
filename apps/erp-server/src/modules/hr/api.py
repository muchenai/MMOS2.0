from datetime import date
from typing import Annotated, Literal

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.views.decorators.debug import sensitive_variables
from ninja import File, Form, Query, Router
from ninja.errors import HttpError
from ninja.files import UploadedFile
from pydantic import Field

from erp_server.business import ERRORS
from modules.iam.services import business_permissions_enabled

from . import services
from .candidate_sample_schemas import (
    CandidateCopySupplementInput,
    CandidateCopySupplementResult,
    CandidateSampleConfirmationInput,
    CandidateSampleConfirmations,
    LocalContractExportInput,
    LocalContractLaunch,
    LocalContractLaunchInput,
    LocalContractReceiptInput,
    LocalContractRecoveryInput,
    LocalContractResult,
    LocalContractRetryInput,
    LocalContractTerminationInput,
    LocalContractTermsInput,
    LocalOnboardingAccount,
    LocalOnboardingContractRow,
    LocalOnboardingExit,
    LocalOnboardingExitInput,
    LocalOnboardingRegistrationInput,
    LocalOnboardingRegistrationResult,
    LocalOnboardingRow,
    LocalOnboardingSimulationInput,
    LocalRegistrationOption,
    LocalTrainingAction,
    LocalTrainingRow,
    LocalTrainingScopeInput,
    MaterialIntakeLink,
    MaterialOfferSource,
    MaterialReviewPage,
    SubmittedMaterial,
)
from .historical_contract_schemas import (
    HistoricalContractChangePage,
    HistoricalContractCreated,
    HistoricalContractInput,
    HistoricalContractPage,
    HistoricalContractPersonOption,
    HistoricalContractUpdateInput,
)
from .material_intake_form import MaterialIntakeForm
from .schemas import (
    AssignmentSubmissionOut,
    CompanyAssignmentHistoryPage,
    CompanyAssignmentInput,
    CompanyAssignmentOptions,
    CompanyAssignmentPreview,
    CompanyAssignmentSubmitInput,
    HistoricalPersonCheck,
    HistoricalPersonInput,
    HistoricalPersonPreview,
    HistoricalPersonResult,
    HistoricalPersonSubmit,
    PeoplePage,
    PersonDetail,
    PersonInput,
    PersonnelChangeDetail,
    PersonnelChangeQuery,
    PersonnelChangesPage,
    PersonOut,
    PersonUpdateInput,
)
from .types import AssignmentCommand
from .work_location_schemas import (
    OnboardingWorkLocationApplyInput,
    OnboardingWorkLocationInput,
    OnboardingWorkLocationOut,
)

router = Router(tags=["hr"])

from .recruitment_api import router as recruitment_router  # noqa: E402

router.add_router("/recruitment-requests", recruitment_router)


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


@router.get("people/{person_id}", response={200: PersonDetail, **ERRORS})
def person_detail(request, person_id: int):
    return services.person_detail(request.auth, person_id)


@router.get("personnel-changes", response={200: PersonnelChangesPage, **ERRORS})
def personnel_changes(request, query: Query[PersonnelChangeQuery]):
    return services.personnel_changes_page(request.auth, **query.model_dump())


@router.get("personnel-changes/{change_id}", response={200: PersonnelChangeDetail, **ERRORS})
def personnel_change_detail(request, change_id: int):
    return services.personnel_change_detail(request.auth, change_id)


@router.get("people", response={200: PeoplePage, **ERRORS}, exclude_unset=True)
def people(
    request,
    search: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 50,
    employment_status: Literal["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"] | None = None,
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None = None,
    department_id: Annotated[int, Field(gt=0)] | None = None,
    position_id: Annotated[int, Field(gt=0)] | None = None,
    work_location_id: Annotated[int, Field(gt=0)] | None = None,
    employment_type: Annotated[str, Field(min_length=1, max_length=32)] | None = None,
    include_filter_options: bool = False,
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
        department_id=department_id,
        position_id=position_id,
        work_location_id=work_location_id,
        employment_type=employment_type,
        include_filter_options=include_filter_options,
        hire_from=hire_from,
        hire_to=hire_to,
    )


@router.get("historical-person-check", response={200: HistoricalPersonCheck, **ERRORS})
def historical_person_check(
    request, employee_no: Annotated[str, Field(pattern=r"^MCE[0-9]+$", max_length=64)]
):
    return services.historical_person_check(request.auth, employee_no)


@router.post("historical-people/preview", response={200: HistoricalPersonPreview, **ERRORS})
def preview_historical_person(request, payload: HistoricalPersonInput):
    return services.preview_historical_person(request.auth, payload)


@router.post("historical-people", response={200: HistoricalPersonResult, **ERRORS})
def apply_historical_person(request, payload: HistoricalPersonSubmit):
    return services.apply_historical_person(request.auth, payload)


@router.post("people", response={200: PersonOut, **ERRORS})
def create_person(request, payload: PersonInput):
    # 新版主库通过受控入职和历史补录流程建档。
    if business_permissions_enabled():
        raise PermissionDenied
    return services.save_person(request.auth, payload.model_dump())


@router.patch("people/{person_id}", response={200: PersonOut, **ERRORS})
def update_person(request, person_id: int, payload: PersonUpdateInput):
    if business_permissions_enabled():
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
def list_local_onboarding_accounts(request):
    return services.list_local_onboarding_accounts(request.auth)


@router.get(
    "onboarding-contract-samples",
    response={200: list[LocalOnboardingContractRow], **ERRORS},
    operation_id="localOnboardingContracts",
)
def list_local_onboarding_contracts(request):
    return services.list_local_onboarding_contracts(request.auth)


@router.get(
    "onboarding-samples/{onboarding_id}/registration-options",
    response={200: list[LocalRegistrationOption], **ERRORS},
    operation_id="localRegistrationOptions",
)
def local_registration_options(
    request,
    onboarding_id: int,
    kind: Literal["departments", "positions", "work_locations", "managers"],
    department_id: int | None = None,
    search: Annotated[str, Field(max_length=128)] = "",
):
    return services.local_registration_options(
        request.auth, onboarding_id, kind=kind, department_id=department_id, search=search
    )


@router.get(
    "historical-contracts",
    response={200: HistoricalContractPage, **ERRORS},
    operation_id="listHistoricalEmploymentContracts",
)
def historical_contracts(request, search: str = "", offset: Annotated[int, Field(ge=0)] = 0):
    return services.list_historical_contracts(
        request.auth, search=search.strip()[:200], offset=offset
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
def view_historical_contract_pdf(request, contract_id: int, download: bool = True):
    return services.view_historical_contract_pdf(request.auth, contract_id, download=download)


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
def local_training_candidates(request):
    return services.local_training_candidates(request.auth)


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
    "onboarding-materials/offer-sources/{source_id}/link",
    response={200: MaterialIntakeLink, **ERRORS},
    operation_id="issueOnboardingMaterialOfferLink",
)
@sensitive_variables()
def issue_offer_material_link(request, source_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.issue_offer_material_link(request.auth, source_id)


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


@router.get(
    "onboarding-materials/{intake_id}/",
    response={200: SubmittedMaterial, **ERRORS},
    operation_id="readOnboardingMaterials",
)
@sensitive_variables()
def onboarding_materials(request, intake_id: int, response: HttpResponse):
    intake = services.read_submitted_material(request.auth, intake_id)
    if intake is None:
        raise HttpError(404, "未找到已提交的入职资料")
    response["Cache-Control"] = "private, no-store"
    return {
        "recruitment_number": intake.recruitment_number,
        "match_status": intake.receipt.get_match_status_display(),
        "match_issue": intake.receipt.match_issue,
        "has_registered_binding": intake.receipt.bound_person_id is not None,
        "submitted_at": intake.submitted_at,
        "fields": [
            {"label": item.label, "value": intake.materials.get(key)}
            for key, item in MaterialIntakeForm.base_fields.items()
            if key in intake.materials
        ],
        "attachments": list(intake.attachment_paths),
    }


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
    else:
        day, outcome = {
            "day_one": (1, "passed"),
            "day_two": (2, "passed"),
            "day_one_eliminated": (1, "eliminated"),
            "day_two_eliminated": (2, "eliminated"),
            "day_two_reserve": (2, "reserve"),
        }[payload.action]
        services.record_local_training_pass(
            request.auth,
            candidate_id,
            day=day,
            outcome=outcome,
            subsidy_days=payload.subsidy_days,
            reserve_requirement=payload.reserve_requirement,
            correction_reason=payload.correction_reason,
        )
    return True
