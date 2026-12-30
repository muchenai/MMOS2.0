from datetime import date
from io import BytesIO
from typing import Annotated, Literal

from django.http import FileResponse, HttpResponse
from django.views.decorators.debug import sensitive_variables
from ninja import File, Query, Router
from ninja.files import UploadedFile
from pydantic import Field

from erp_server.business import ERRORS, PositiveId

from . import services
from .acceptance_api import router as acceptance_router
from .attendance_api import router as attendance_router
from .bank_api import router as bank_router
from .bank_import_api import router as bank_import_router
from .cash_api import router as cash_router
from .contract_api import router as contract_router
from .customer_companies_api import router as customer_companies_router
from .customer_contacts_api import router as customer_contacts_router
from .delivery_api import router as delivery_router
from .execution_recruitment_api import router as execution_recruitment_router
from .expense_loan_offset_api import router as expense_loan_offset_router
from .external_people_api import router as external_people_router
from .initiation_schemas import UnifiedApplicationInput
from .maintenance_api import router as maintenance_router
from .models import TrialStatus
from .notification_api import router as notification_router
from .notification_center_api import router as notification_center_router
from .operating_sources_api import router as operating_sources_router
from .operations_api import router as operations_router
from .output_api import router as output_router
from .output_person_type_reclassification_api import (
    router as output_person_type_reclassification_router,
)
from .output_person_types_api import router as output_person_types_router
from .personnel_schemas import (
    ProjectMemberPermissionsInput,
    ProjectMemberPermissionsOut,
    ProjectPersonnelHistory,
    ProjectPersonnelOut,
    ProjectPersonnelProfileOut,
    ProjectPersonnelSummary,
)
from .project_cost_api import router as project_cost_router
from .project_incentive_api import router as project_incentive_router
from .project_status import ProjectStatusFilter
from .quotation_amendment_api import router as quotation_amendment_router
from .quotation_api import router as quotation_router
from .reminder_api import router as reminder_router
from .scheduling_api import router as scheduling_router
from .schemas import (
    ApplicationAction,
    ApplicationCandidatePage,
    ApplicationReview,
    ApplicationUpdate,
    ApplicationWithdraw,
    Capabilities,
    CustomerCreate,
    CustomerDeleteInput,
    CustomerDeleteOut,
    CustomerInput,
    CustomerOut,
    CustomerPage,
    CustomerSummaryPage,
    InitiationApplicationOut,
    InitiationApplicationPage,
    Limit,
    MemberProgressPage,
    Offset,
    Options,
    PmoApplicationCreate,
    PmoRequirementPage,
    ProjectChildPage,
    ProjectCreate,
    ProjectFilterOptions,
    ProjectHistory,
    ProjectManualClose,
    ProjectManualCloseResult,
    ProjectOut,
    ProjectOverviewPage,
    ProjectOverviewSummary,
    ProjectPage,
    ProjectUpdate,
    ReassignInput,
    RequirementAttachment,
    RequirementClaim,
    RequirementCreateInput,
    RequirementOut,
    RequirementPage,
    RequirementSubmit,
    RequirementUnpublish,
    RequirementUpdate,
    StagedRequirementFile,
    TrialCorrection,
    TrialOut,
    TrialPage,
    TrialResultInput,
    TrialRetrospectiveComplete,
    TrialRetrospectiveStart,
)
from .settlement_api import router as settlement_router
from .signing_api import router as signing_router
from .startup_api import router as startup_router
from .subproject_api import router as subproject_router
from .trial_resources_api import router as trial_resources_router
from .workflow_summary_schemas import ApplicationSummary, TrialSummary

router = Router(tags=["annotation-projects"])
_LIST_QUERY = Query(None)
router.add_router("", customer_contacts_router)
router.add_router("", cash_router)
router.add_router("", bank_router)
router.add_router("scheduling/", scheduling_router)
router.add_router("", bank_import_router)
router.add_router("", contract_router)
router.add_router("/operations", operations_router)
router.add_router("/operating-sources", operating_sources_router)
router.add_router("", project_cost_router)
router.add_router("/", maintenance_router)
router.add_router("", trial_resources_router)
router.add_router("", acceptance_router)
router.add_router("", settlement_router)
router.add_router("", delivery_router)
router.add_router("", quotation_router)
router.add_router("", signing_router)
router.add_router("", quotation_amendment_router)
router.add_router("", notification_router)
router.add_router("", notification_center_router)
router.add_router("", reminder_router)
router.add_router("", output_router)
router.add_router("", output_person_type_reclassification_router)
router.add_router("", output_person_types_router)
router.add_router("", attendance_router)
router.add_router("", execution_recruitment_router)
router.add_router("", external_people_router)
router.add_router("", subproject_router)
router.add_router("", startup_router)


@router.get("capabilities", response={200: Capabilities, **ERRORS})
def capabilities(request):
    return services.capabilities(request.auth)


@router.post("trials/{trial_id}/retrospective/retry", response={200: TrialOut, **ERRORS})
def retry_trial_review_work(request, trial_id: PositiveId):
    return services.retry_trial_review_work(request.auth, trial_id)


@router.get("customers", response={200: CustomerPage, **ERRORS})
def customers(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.customers(request.auth, search=search, offset=offset, limit=limit)


@router.get("customers/summary-fields", response={200: CustomerSummaryPage, **ERRORS})
def customer_summary_fields(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    """PM/PMO read-only projection limited to code, name and full name."""
    return services.customer_summary(request.auth, search=search, offset=offset, limit=limit)


@router.post("customers", response={200: CustomerOut, **ERRORS})
def create_customer(request, payload: CustomerCreate):
    return services.save_customer(request.auth, payload.model_dump(exclude_unset=True))


@router.delete("customers/{customer_id}", response={200: CustomerDeleteOut, **ERRORS})
def delete_customer(request, customer_id: int, payload: CustomerDeleteInput):
    return services.delete_customer(request.auth, customer_id, version=payload.version)


@router.get("customers/{customer_id}", response={200: CustomerOut, **ERRORS})
def customer_detail(request, customer_id: PositiveId):
    return services.customer_detail(request.auth, customer_id)


@router.patch("customers/{customer_id}", response={200: CustomerOut, **ERRORS})
def update_customer(request, customer_id: int, payload: CustomerInput):
    return services.save_customer(
        request.auth, payload.model_dump(exclude_unset=True), customer_id=customer_id
    )


@router.get("requirements", response={200: RequirementPage, **ERRORS})
def requirements(
    request,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
    customer_id: PositiveId | None = None,
    status: Literal["DRAFT", "INCOMPLETE", "AVAILABLE", "CLAIMING", "CLAIMED", "OFFLINE"]
    | None = None,
):
    return services.requirements(
        request.auth,
        search=search,
        offset=offset,
        limit=limit,
        status=status,
        customer_id=customer_id,
    )


@router.get("requirements/available", response={200: RequirementPage, **ERRORS})
def available_requirements(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.available_requirements(request.auth, search=search, offset=offset, limit=limit)


@router.get("requirements/customer-options", response={200: Options, **ERRORS})
def requirement_customer_options(
    request,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 20,
    customer_id: PositiveId | None = None,
):
    return services.requirement_customer_options(
        request.auth, search=search, offset=offset, limit=limit, customer_id=customer_id
    )


@router.post("requirement-attachments", response={200: StagedRequirementFile, **ERRORS})
def upload_requirement_attachment(
    request,
    file: File[UploadedFile],
    initiation: bool = False,
    application_id: PositiveId | None = None,
):
    return services.upload_requirement_attachment(
        request.auth, file, initiation=initiation, application_id=application_id
    )


@router.get(
    "requirements/{requirement_id}/attachments",
    response={200: list[RequirementAttachment], **ERRORS},
)
def requirement_attachments(
    request, requirement_id: int, response: HttpResponse, application_id: PositiveId | None = None
):
    response["Cache-Control"] = "private, no-store"
    return services.read_requirement_files(
        request.auth, requirement_id, application_id=application_id
    )


@router.get("requirements/{requirement_id}/attachments/{file_id}", response={200: None, **ERRORS})
def download_requirement_attachment(
    request,
    requirement_id: int,
    file_id: int,
    application_id: PositiveId | None = None,
    preview: bool = False,
):
    return services.read_requirement_files(
        request.auth,
        requirement_id,
        application_id=application_id,
        file_id=file_id,
        preview=preview,
    )


@router.get(
    "applications/{application_id}/attachments",
    response={200: list[RequirementAttachment], **ERRORS},
)
def application_attachments(
    request, application_id: int, response: HttpResponse, submission_round: PositiveId | None = None
):
    response["Cache-Control"] = "private, no-store"
    return services.read_requirement_files(
        request.auth, None, application_id=application_id, submission_round=submission_round
    )


@router.get("applications/{application_id}/attachments/{file_id}", response={200: None, **ERRORS})
def download_application_attachment(
    request,
    application_id: int,
    file_id: int,
    submission_round: PositiveId | None = None,
    preview: bool = False,
):
    return services.read_requirement_files(
        request.auth,
        None,
        application_id=application_id,
        submission_round=submission_round,
        file_id=file_id,
        preview=preview,
    )


@router.get("requirements/{requirement_id}", response={200: RequirementOut, **ERRORS})
def requirement_detail(request, requirement_id: int):
    return services.requirement_detail(request.auth, requirement_id)


@router.post("requirements", response={200: RequirementOut, **ERRORS})
def create_requirement(request, payload: RequirementCreateInput):
    return services.save_requirement(request.auth, payload.model_dump())


@router.patch("requirements/{requirement_id}", response={200: RequirementOut, **ERRORS})
def update_requirement(request, requirement_id: int, payload: RequirementUpdate):
    return services.save_requirement(
        request.auth, payload.model_dump(), requirement_id=requirement_id
    )


@router.post("requirements/{requirement_id}/submit", response={200: RequirementOut, **ERRORS})
def submit_requirement(request, requirement_id: int, payload: RequirementSubmit):
    return services.submit_requirement(request.auth, requirement_id, payload.model_dump())


@router.post("requirements/{requirement_id}/relist", response={200: RequirementOut, **ERRORS})
def relist_requirement(request, requirement_id: int, payload: RequirementSubmit):
    return services.relist_requirement(request.auth, requirement_id, payload.model_dump())


@router.post("requirements/{requirement_id}/unpublish", response={200: RequirementOut, **ERRORS})
def unpublish_requirement(request, requirement_id: int, payload: RequirementUnpublish):
    return services.unpublish_requirement(request.auth, requirement_id, payload.model_dump())


@router.post(
    "requirements/{requirement_id}/claim",
    response={200: InitiationApplicationOut, **ERRORS},
)
def claim_requirement(request, requirement_id: int, payload: RequirementClaim):
    return services.claim_requirement(request.auth, requirement_id, payload.model_dump())


@router.get("applications/candidates", response={200: ApplicationCandidatePage, **ERRORS})
def application_candidates(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.application_candidates(request.auth, search=search, offset=offset, limit=limit)


@router.get("applications/summary", response={200: ApplicationSummary, **ERRORS})
def application_summary(request):
    return services.application_summary(request.auth)


@router.get("trials/summary", response={200: TrialSummary, **ERRORS})
def trial_summary(request):
    return services.trial_summary(request.auth)


@router.get("applications/pmo/requirements", response={200: PmoRequirementPage, **ERRORS})
def pmo_requirements(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.pmo_requirement_options(request.auth, search=search, offset=offset, limit=limit)


@router.get("applications/pmo/pm-options", response={200: Options, **ERRORS})
def pmo_pm_options(
    request,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
    application_id: PositiveId | None = None,
):
    return services.pmo_pm_options(
        request.auth, search=search, offset=offset, limit=limit, application_id=application_id
    )


@router.post("applications/pmo", response={200: InitiationApplicationOut, **ERRORS})
def create_pmo_application(request, payload: PmoApplicationCreate):
    return services.create_pmo_application(request.auth, payload.model_dump())


@router.get("applications/new/people-options", response={200: Options, **ERRORS})
def new_initiation_people(request, search: str = "", offset: Offset = 0, limit: Limit = 20):
    return services.new_initiation_people(request.auth, search=search, offset=offset, limit=limit)


@router.post("applications/unified", response={200: InitiationApplicationOut, **ERRORS})
def write_unified_application(request, payload: UnifiedApplicationInput):
    return services.write_unified_application(request.auth, payload.model_dump(exclude_unset=True))


@router.get("applications/{application_id}", response={200: InitiationApplicationOut, **ERRORS})
def application_detail(request, application_id: int):
    return services.application_detail(request.auth, application_id)


@router.get("applications", response={200: InitiationApplicationPage, **ERRORS})
def applications(
    request,
    offset: Offset = 0,
    limit: Limit = 50,
    search: str = "",
    stage: Literal["ACTIONABLE", "PENDING", "APPROVED"] | None = None,
    pm_id: PositiveId | None = None,
):
    return services.applications(
        request.auth, offset=offset, limit=limit, search=search, stage=stage, pm_id=pm_id
    )


@router.patch("applications/{application_id}", response={200: InitiationApplicationOut, **ERRORS})
def update_application(request, application_id: int, payload: ApplicationUpdate):
    return services.save_application(
        request.auth, application_id, payload.model_dump(exclude_unset=True)
    )


@router.post(
    "applications/{application_id}/submit",
    response={200: InitiationApplicationOut, **ERRORS},
)
def submit_application(request, application_id: int, payload: ApplicationAction):
    return services.submit_application(request.auth, application_id, payload.model_dump())


@router.post(
    "applications/{application_id}/withdraw",
    response={200: InitiationApplicationOut, **ERRORS},
)
def withdraw_application(request, application_id: int, payload: ApplicationWithdraw):
    return services.withdraw_application(request.auth, application_id, payload.model_dump())


@router.post(
    "applications/{application_id}/force-withdraw",
    response={200: InitiationApplicationOut, **ERRORS},
)
def force_withdraw_application(request, application_id: int, payload: ApplicationWithdraw):
    return services.force_withdraw_application(request.auth, application_id, payload.model_dump())


@router.post(
    "applications/{application_id}/review",
    response={200: InitiationApplicationOut, **ERRORS},
)
def review_application(request, application_id: int, payload: ApplicationReview):
    return services.review_application(request.auth, application_id, payload.model_dump())


@router.get(
    "projects/{project_id}/member-progress/{section}", response={200: MemberProgressPage, **ERRORS}
)
def member_progress(
    request,
    project_id: int,
    section: Literal["acceptance", "recruitment", "output"],
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.member_progress(request.auth, project_id, section, offset=offset, limit=limit)


@router.get("projects/{project_id}/trial", response={200: TrialOut, **ERRORS})
def trial_detail(request, project_id: int):
    return services.trial_detail(request.auth, project_id)


@router.get("trials", response={200: TrialPage, **ERRORS})
def trials(
    request,
    offset: Offset = 0,
    limit: Limit = 50,
    status: TrialStatus | None = None,
    search: str = "",
    customer_id: PositiveId | None = None,
    pm_id: PositiveId | None = None,
    project_status: ProjectStatusFilter | None = None,
    started_from: date | None = None,
    started_to: date | None = None,
    updated_from: date | None = None,
    updated_to: date | None = None,
):
    return services.trials(
        request.auth,
        offset=offset,
        limit=limit,
        status=status,
        search=search,
        customer_id=customer_id,
        pm_id=pm_id,
        project_status=project_status,
        started_from=started_from,
        started_to=started_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )


@router.post("trials/{trial_id}/result", response={200: TrialOut, **ERRORS})
def record_trial_result(request, trial_id: int, payload: TrialResultInput):
    return services.record_trial_result(request.auth, trial_id, payload.model_dump())


@router.post(
    "trials/{trial_id}/retrospective/start",
    response={200: TrialOut, **ERRORS},
)
def start_trial_retrospective(request, trial_id: int, payload: TrialRetrospectiveStart):
    return services.start_trial_retrospective(request.auth, trial_id, payload.model_dump())


@router.post(
    "trials/{trial_id}/retrospective/complete",
    response={200: TrialOut, **ERRORS},
)
def complete_trial_retrospective(request, trial_id: int, payload: TrialRetrospectiveComplete):
    return services.complete_trial_retrospective(request.auth, trial_id, payload.model_dump())


@router.post("trials/{trial_id}/correction", response={200: TrialOut, **ERRORS})
def correct_trial_result(request, trial_id: int, payload: TrialCorrection):
    return services.correct_trial_result(request.auth, trial_id, payload.model_dump())


@router.get("projects", response={200: ProjectPage, **ERRORS})
def projects(
    request,
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
    project_type: Literal["ORDINARY", "SUBPROJECT"] | None = None,
    status: ProjectStatusFilter | None = None,
    statuses: list[ProjectStatusFilter] | None = _LIST_QUERY,
    stage: Literal["TRIAL", "QUOTING", "OPERATING", "ACCEPTING"] | None = None,
    customer_id: PositiveId | None = None,
    customer_ids: list[PositiveId] | None = _LIST_QUERY,
    pm_id: PositiveId | None = None,
    pm_ids: list[PositiveId] | None = _LIST_QUERY,
    risk_level: str | None = None,
    risk_levels: list[str] | None = _LIST_QUERY,
    confidentiality_level: str | None = None,
    confidentiality_levels: list[str] | None = _LIST_QUERY,
    date_from: date | None = None,
    date_to: date | None = None,
    pending_acceptance: bool = False,
    invoice_status: Literal["UNINVOICED", "PARTIAL", "INVOICED"] | None = None,
    invoice_statuses: list[Literal["UNINVOICED", "PARTIAL", "INVOICED"]] | None = _LIST_QUERY,
    receipt_status: Literal["UNPAID", "PARTIAL", "PAID"] | None = None,
    receipt_statuses: list[Literal["UNPAID", "PARTIAL", "PAID"]] | None = _LIST_QUERY,
    overdue_only: bool = False,
):
    return services.projects(
        request.auth,
        search=search,
        project_type=project_type,
        status=status,
        statuses=statuses,
        stage=stage,
        customer_id=customer_id,
        customer_ids=customer_ids,
        pm_id=pm_id,
        pm_ids=pm_ids,
        risk_level=risk_level,
        risk_levels=risk_levels,
        confidentiality_level=confidentiality_level,
        confidentiality_levels=confidentiality_levels,
        date_from=date_from,
        date_to=date_to,
        pending_acceptance=pending_acceptance,
        invoice_status=invoice_status,
        invoice_statuses=invoice_statuses,
        receipt_status=receipt_status,
        receipt_statuses=receipt_statuses,
        overdue_only=overdue_only,
        offset=offset,
        limit=limit,
    )


@router.get("projects/overview-summary", response={200: ProjectOverviewSummary, **ERRORS})
def project_overview_summary(
    request,
    mine: bool = False,
    search: str = "",
    status: ProjectStatusFilter | Literal["SUBMITTED"] | None = None,
):
    return services.project_overview_summary(request.auth, mine=mine, search=search, status=status)


@router.get("projects/overview", response={200: ProjectOverviewPage, **ERRORS})
def project_overview(
    request,
    mine: bool = False,
    search: str = "",
    stage: Literal[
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
    | None = None,
    status: ProjectStatusFilter | Literal["SUBMITTED"] | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.project_overview(
        request.auth,
        mine=mine,
        search=search,
        stage=stage,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.get("projects/filter-options/{kind}", response={200: ProjectFilterOptions, **ERRORS})
def project_filter_options(
    request,
    kind: Literal["customer", "pm", "risk", "security"],
    search: str = "",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return services.project_filter_options(
        request.auth,
        kind,
        search=search,
        offset=offset,
        limit=limit,
    )


@router.post("projects", response={200: ProjectOut, **ERRORS})
def create_project(request, payload: ProjectCreate):
    return services.create_project(request.auth, payload.model_dump())


@router.get("projects/{project_id}", response={200: ProjectOut, **ERRORS})
def project_detail(request, project_id: int):
    return services.project_detail(request.auth, project_id)


@router.post(
    "projects/{project_id}/manual-close", response={200: ProjectManualCloseResult, **ERRORS}
)
def close_project_manually(request, project_id: PositiveId, payload: ProjectManualClose):
    return services.close_project_manually(request.auth, project_id, payload.model_dump())


@router.get("projects/{project_id}/children", response={200: ProjectChildPage, **ERRORS})
def project_children(request, project_id: PositiveId, offset: Offset = 0, limit: Limit = 20):
    return services.project_children(request.auth, project_id, offset=offset, limit=limit)


@router.patch("projects/{project_id}", response={200: ProjectOut, **ERRORS})
def update_project(request, project_id: int, payload: ProjectUpdate):
    return services.update_project(request.auth, project_id, payload.model_dump(exclude_unset=True))


@router.get("projects/{project_id}/history", response={200: ProjectHistory, **ERRORS})
def project_history(request, project_id: int):
    return services.project_history(request.auth, project_id)


@router.get("projects/{project_id}/people-options", response={200: Options, **ERRORS})
def project_people_options(
    request, project_id: int, search: str = "", offset: Offset = 0, limit: Limit = 20
):
    return services.project_people_options(
        request.auth, project_id, search=search, offset=offset, limit=limit
    )


@router.get("projects/{project_id}/personnel", response={200: list[ProjectPersonnelOut], **ERRORS})
def project_personnel(request, project_id: int, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.project_personnel(request.auth, project_id)


@router.get(
    "projects/{project_id}/personnel/{key}/profile",
    response={200: ProjectPersonnelProfileOut, **ERRORS},
    operation_id="projectPersonnelProfile",
)
@sensitive_variables()
def project_personnel_profile(request, project_id: int, key: str, response: HttpResponse):
    response["Cache-Control"] = "private, no-store"
    return services.project_personnel_profile(request.auth, project_id, key)


@router.get(
    "projects/{project_id}/personnel/{key}/education-attachments/{attachment_key}",
    response={200: None, **ERRORS},
    operation_id="downloadProjectPersonnelEducationAttachment",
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
@sensitive_variables()
def download_project_personnel_education_attachment(
    request,
    project_id: int,
    key: str,
    attachment_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")],
):
    file = services.download_project_personnel_education_attachment(
        request.auth, project_id, key, attachment_key
    )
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
    "projects/{project_id}/personnel/{key}/output-history",
    response={200: ProjectPersonnelHistory, **ERRORS},
    operation_id="projectPersonnelOutputHistory",
)
def project_personnel_output_history(
    request,
    project_id: int,
    key: str,
    output_project_id: int | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return services.project_personnel_output_history(
        request.auth,
        project_id,
        key,
        output_project_id=output_project_id,
        offset=offset,
        limit=limit,
        request=request,
    )


@router.get("project-personnel", response={200: ProjectPersonnelSummary, **ERRORS})
def project_personnel_summary(
    request,
    project_id: int | None = None,
    project_ids: list[PositiveId] | None = _LIST_QUERY,
    search: str = "",
    member_type: str = "",
    member_types: list[str] | None = _LIST_QUERY,
    training_stage: str = "",
    training_stages: list[str] | None = _LIST_QUERY,
    anomaly: str = "",
    anomalies: list[str] | None = _LIST_QUERY,
    special_plan: str = "",
    special_plans: list[str] | None = _LIST_QUERY,
    work_type: str = "",
    work_types: list[str] | None = _LIST_QUERY,
    offset: int = 0,
    limit: int = 20,
):
    return services.project_personnel_summary(
        request.auth,
        project_id=project_id,
        project_ids=project_ids,
        search=search,
        member_type=member_type,
        member_types=member_types,
        training_stage=training_stage,
        training_stages=training_stages,
        anomaly=anomaly,
        anomalies=anomalies,
        special_plan=special_plan,
        special_plans=special_plans,
        work_type=work_type,
        work_types=work_types,
        offset=offset,
        limit=limit,
    )


@router.get(
    "projects/{project_id}/member-permissions",
    response={200: ProjectMemberPermissionsOut, **ERRORS},
)
def project_member_permissions(request, project_id: int):
    return services.project_member_permissions(request.auth, project_id)


@router.put(
    "projects/{project_id}/member-permissions",
    response={200: ProjectMemberPermissionsOut, **ERRORS},
)
def update_project_member_permissions(
    request, project_id: int, payload: ProjectMemberPermissionsInput
):
    return services.update_project_member_permissions(
        request.auth, project_id, payload.model_dump()
    )


@router.post("projects/{project_id}/reassign", response={200: ProjectOut, **ERRORS})
def reassign_project(request, project_id: int, payload: ReassignInput):
    return services.reassign_project(request.auth, project_id, payload.model_dump())


@router.get("options/people", response={200: Options, **ERRORS})
def people_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "people", search=search, offset=offset, limit=limit)


@router.get("applications/{application_id}/people-options", response={200: Options, **ERRORS})
def application_people_options(
    request, application_id: int, search: str = "", offset: Offset = 0, limit: Limit = 20
):
    return services.application_people_options(
        request.auth, application_id, search=search, offset=offset, limit=limit
    )


@router.get("options/customers", response={200: Options, **ERRORS})
def customer_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "customers", search=search, offset=offset, limit=limit)


@router.get("options/parents", response={200: Options, **ERRORS})
def parent_options(request, search: str = "", offset: Offset = 0, limit: Limit = 50):
    return services.options(request.auth, "parents", search=search, offset=offset, limit=limit)


@router.post(
    "applications/{application_id}/direct-initiate",
    response={200: InitiationApplicationOut, **ERRORS},
)
def direct_initiate_application(request, application_id: int, payload: ApplicationAction):
    return services.direct_initiate_application(request.auth, application_id, payload.model_dump())


@router.post("customers/{customer_id}/sync/retry", response={200: CustomerOut, **ERRORS})
def retry_customer_finance_sync(request, customer_id: int):
    return services.retry_customer_finance_sync(request.auth, customer_id)


router.add_router("", project_incentive_router)

from .attendance_month_api import router as attendance_month_router  # noqa: E402
from .attendance_scope_api import router as attendance_scope_router  # noqa: E402

router.add_router("", attendance_scope_router)
router.add_router("", attendance_month_router)

from .billing_application_api import router as billing_application_router  # noqa: E402

router.add_router("", billing_application_router)
router.add_router("", customer_companies_router)


router.add_router("", expense_loan_offset_router)

from .part_time_settlement_api import router as part_time_settlement_router  # noqa: E402

router.add_router("", part_time_settlement_router)
