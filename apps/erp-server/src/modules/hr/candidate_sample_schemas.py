from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from ninja import Schema
from pydantic import AwareDatetime, Field

from erp_server.business import NonEmpty, StrictSchema


class CandidateSampleConfirmationInput(Schema):
    recruitment_number: str | None = Field(default=None, max_length=128)
    source_ids: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(
        min_length=1, max_length=36
    )


class CandidateSampleConfirmations(Schema):
    confirmed_ids: list[str]


class CandidateCopySupplementInput(Schema):
    records: list[Any] = Field(min_length=1, max_length=200)
    arrival_from: date
    arrival_through: date
    apply: bool = False


class CandidateCopySupplementResult(Schema):
    source_record_id: str
    outcome: Literal["internal", "external", "skip", "review"]
    recruitment_link: Literal["ready", "missing", "duplicate", "incomplete", "not_applicable"]
    created: bool
    source_row: int
    issue: str | None = None


class LocalOnboardingAccount(Schema):
    status: Literal["pending", "created", "activated"]
    created_at: datetime | None = None
    activated_at: datetime | None = None
    activation_state: Literal["waiting", "activated", "review"] | None = None
    evidence_source: (
        Literal["existing_binding", "directory_match", "original_request", "create_receipt"] | None
    ) = None
    activation_verified_at: datetime | None = None
    last_confirmed_activation_state: Literal["waiting", "activated"] | None = None
    last_confirmed_activation_at: datetime | None = None
    activation_check: Literal["continue", "review", "abandoned"] | None = None
    abandoned_at: datetime | None = None


class CompanyAccountRequestOut(Schema):
    state: Literal["queued", "checking", "review", "unknown", "bound"]
    reason: str | None = None
    reference: str


class LocalContractResult(Schema):
    contract_status: Literal["unknown", "unsigned", "signed"]


class LocalContractReceiptInput(Schema):
    signed: bool


class LocalContractExecution(Schema):
    state: Literal[
        "needs_review",
        "awaiting_signature",
        "not_effective",
        "expired",
        "in_effect",
        "terminated",
        "superseded",
    ]
    termination_effective_on: date | None = None
    replacement_effective_on: date | None = None
    term_type: Literal["fixed", "open_ended"] | None
    starts_on: date | None
    ends_on: date | None
    revision: int
    issue: (
        Literal[
            "signature_unknown",
            "term_type_missing",
            "start_date_missing",
            "end_date_missing",
            "term_conflict",
        ]
        | None
    )


class LocalContractExportInput(Schema):
    onboarding_ids: list[int] = Field(min_length=1, max_length=30)


class LocalContractTerminationInput(Schema):
    effective_on: date
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=200)


class LocalContractTermsInput(Schema):
    term_type: Literal["fixed", "open_ended"]
    starts_on: date
    ends_on: date | None = None
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=200)


class LocalContractRecoveryInput(Schema):
    task_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=200)


class LocalContractRetryInput(Schema):
    reference: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=200)


class LocalContractRelaunchInput(Schema):
    reason: str = Field(min_length=1, max_length=200)


class LocalOnboardingContractRow(LocalContractResult):
    execution: LocalContractExecution | None = None
    contract_type: str | None = None
    can_record_terms: bool | None = None
    recovery_reference: str | None = None
    can_verify_retry: bool = False
    can_relaunch: bool = False
    can_export_original: bool | None = None
    id: int | None
    onboarding_id: int
    person_name: str | None
    recruitment_number: str | None
    task_id: str | None
    launch_status: Literal["launched", "needs_review", "retry_ready"]
    contract_number: str | None = None
    signed_at: datetime | None = None
    archive_status: Literal["pending", "archived", "needs_review"] | None = None
    can_view_original: bool = False
    is_revoked: bool = False
    can_cancel_signing: bool = False


class LocalContractLaunchInput(Schema):
    action: Literal["prepare", "launch", "timeout"]


class LocalContractLaunch(Schema):
    status: Literal["pending", "launched", "needs_review", "retry_ready"]
    task_id: str | None
    missing: list[str]


class LocalOnboardingExitInput(Schema):
    reason: str = Field(min_length=1, max_length=200)


class LocalOnboardingExit(Schema):
    state: Literal["requires_approval", "terminated"]
    account_cleanup: Literal["pending", "not_required", "awaiting_approval"]
    subsidy_amount: float | None


class OnboardingMaterialCheck(Schema):
    state: Literal["UNLINKED", "REVIEW", "SUBMITTED", "INCOMPLETE", "COMPLETE"]
    missing_fields: list[str] | None = None


class OnboardingAnomalyDispatchView(Schema):
    id: int
    channel: Literal["INTERNAL_TODO"]
    recipient_key: str
    recipient_user_id: int | None = None
    state: Literal["QUEUED", "SENT", "FAILED", "BLOCKED", "NOT_REQUIRED"]
    attempt_count: int
    queued_at: datetime
    last_attempt_at: datetime | None = None
    sent_at: datetime | None = None
    provider_reference: str | None = None
    failure_reason: str | None = None


class OnboardingAnomalyView(Schema):
    id: int
    kind: Literal[
        "ACCOUNT_UNACTIVATED", "CONTRACT_UNSIGNED", "MATERIAL_INCOMPLETE", "INTENT_UNCONFIRMED"
    ]
    state: Literal["OPEN", "NEEDS_REVIEW", "RESOLVED"]
    recipient_role: Literal["PROJECT_MANAGER", "DEPARTMENT_MANAGER", "HR"]
    recipient_user_id: int | None = None
    recipient_name: str | None = None
    reminder_date: date
    priority: bool
    reason: str | None = None
    handoff_basis: str | None = None
    resolved_at: datetime | None = None
    dispatches: list[OnboardingAnomalyDispatchView] = Field(default_factory=list)


class OnboardingHandoffView(Schema):
    id: int
    project_id: int
    candidate_id: int
    onboarding_id: int | None
    item_kind: Literal["TRAINING", "ANOMALY"]
    trigger: Literal["RESPONSIBLE_CHANGED", "PROJECT_ENDED"]
    original_recipient_key: str | None = None
    original_recipient_user_id: int | None = None
    recipient_role: Literal["PROJECT_MANAGER", "HR"]
    recipient_key: str
    recipient_user_id: int | None = None
    state: Literal["OPEN", "NEEDS_REVIEW", "RESOLVED"]
    reason: str | None = None
    handoff_basis: str
    handed_off_at: datetime
    resolved_at: datetime | None = None


HiringIntent = Literal["PENDING", "CONFIRMED", "DECLINED"]
RegistrationOptionKind = Literal["departments", "positions", "work_locations", "managers"]


class FormalRegistrationRetry(StrictSchema):
    expected_version: AwareDatetime


class FormalRegistrationResult(Schema):
    state: Literal["registered", "waiting", "failed"]
    blockers: list[str]
    person_id: int | None = None


class FormalRegistrationInfo(Schema):
    state: Literal["registered", "waiting", "ready", "failed"]
    version: str
    can_retry: bool
    person_id: int | None = None


class LocalOnboardingTrainingSchedule(Schema):
    day_one: date | None = None
    day_two: date | None = None
    day_three: date | None = None
    issue: (
        Literal[
            "arrival_date_missing",
            "calendar_company_unknown",
            "calendar_incomplete",
            "next_workday_missing",
        ]
        | None
    ) = None


class TrainingSubsidyBasis(Schema):
    days: str
    amount: float
    basis: Literal[
        "day_one", "day_two", "day_three", "corrected", "confirmed_exit", "project_elimination"
    ]


class TrainingSubsidyRevision(Schema):
    before: TrainingSubsidyBasis | None
    after: TrainingSubsidyBasis
    actor_id: int
    actor_name: str = ""
    reason: str
    recorded_at: datetime


class TrainingSubsidyMoney(Schema):
    days: str
    unit_rate: int
    amount: float
    history: list[TrainingSubsidyRevision]


class TrainingSubsidyView(Schema):
    state: Literal[
        "missing_days",
        "not_generated",
        "failed",
        "generated",
        "downstream_locked",
        "review_required",
    ]
    basis: Literal[
        "day_one", "day_two", "day_three", "corrected", "confirmed_exit", "project_elimination"
    ]
    updated_at: datetime | None = None
    can_retry: bool = False
    money: TrainingSubsidyMoney | None = None


class TrainingAccountExitView(Schema):
    id: int
    state: Literal["verify_account", "verify_activation", "pending_cleanup", "awaiting_approval"]
    created_at: datetime
    updated_at: datetime


class LocalProjectTrainingSchedule(Schema):
    locked_days: int
    started_on: date
    deadline_on: date | None
    calendar_issue: str


class LocalOnboardingRow(LocalContractResult):
    project_training_schedule: LocalProjectTrainingSchedule | None = None
    anomalies: list[OnboardingAnomalyView] | None = None
    training_account_exit: TrainingAccountExitView | None = None
    training_subsidy: TrainingSubsidyView | None = None
    signing_table_lookup_missing: bool | None = None
    formal_registration: FormalRegistrationInfo | None = None
    exit: LocalOnboardingExit | None = None
    can_request_exit: bool | None = None
    can_confirm_signature: bool | None = None
    material_submitted: bool | None = None
    material_intake_id: int | None = None
    material_check: OnboardingMaterialCheck | None = None
    candidate_id: int | None = None
    contract_launch: LocalContractLaunch
    registration_blockers: list[str]
    recruitment_link_verified: bool
    id: int
    recruitment_number: str | None
    person_name: str | None
    employee_no: str | None
    project: str | None
    # Optional fields copied from the authorized candidate snapshot. Older
    # onboarding rows may not contain these source values.
    recruiter: str | None = None
    role: str | None = None
    work_location: str | None = None
    department: str | None = None
    arrival_date: date | None = None
    training_schedule: LocalOnboardingTrainingSchedule | None = None
    hiring_confirmed: bool
    hiring_intent: HiringIntent | None = None
    can_prepare: bool | None = None
    registration_completed: bool
    training_passed_date: date | None
    account: LocalOnboardingAccount
    account_request: CompanyAccountRequestOut | None = None
    can_request_account: bool | None = None
    can_manage: bool = False
    can_simulate: bool
    training_terminated_at: datetime | None = None
    training_account_followup_required: bool = False


class LocalOnboardingFilterOptions(Schema):
    projects: list[str] = Field(default_factory=list)


class LocalOnboardingAccountPage(Schema):
    items: list[LocalOnboardingRow]
    total: int
    page: int
    page_size: int
    filter_options: LocalOnboardingFilterOptions


class LocalOnboardingContractFilterOptions(Schema):
    contract_types: list[str] = Field(default_factory=list)


class LocalOnboardingContractPage(Schema):
    items: list[LocalOnboardingContractRow]
    total: int
    page: int
    page_size: int
    filter_options: LocalOnboardingContractFilterOptions


class LocalOnboardingSimulationInput(Schema):
    stage: Literal["create", "activate", "check_timeout", "confirm_hiring", "verify_materials"]


class LocalRegistrationOption(Schema):
    id: int
    label: str


class OnboardingPreparationInput(Schema):
    expected_version: AwareDatetime
    hiring_intent: HiringIntent
    employment_type: str | None = Field(default=None, max_length=64)
    department_id: int | None = Field(default=None, gt=0)
    position_id: int | None = Field(default=None, gt=0)
    work_location_id: int | None = Field(default=None, gt=0)
    manager_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=500)


class OnboardingPreparation(Schema):
    version: str
    hiring_intent: HiringIntent
    employment_type: str | None = None
    contract_type: str | None = None
    department: LocalRegistrationOption | None
    position: LocalRegistrationOption | None
    work_location: LocalRegistrationOption | None
    manager: LocalRegistrationOption | None
    fields_to_review: list[str]


class LocalOnboardingRegistrationInput(Schema):
    employee_no: str = Field(pattern=r"^MCE[0-9]+$", max_length=64)
    name: str = Field(min_length=1, max_length=128)
    employment_type: str | None = Field(default=None, max_length=64)
    department_id: int = Field(gt=0)
    position_id: int = Field(gt=0)
    work_location_id: int = Field(gt=0)
    manager_id: int = Field(gt=0)
    materials_confirmed: Literal[True]
    identity_confirmed: Literal[True]


class LocalOnboardingRegistrationResult(Schema):
    person_id: int


class LocalTrainingSchedule(Schema):
    day_one: date | None = None
    day_two: date | None = None
    day_three: date | None = None
    issue: (
        Literal[
            "arrival_date_missing",
            "calendar_company_unknown",
            "calendar_incomplete",
            "next_workday_missing",
        ]
        | None
    ) = None


class LocalTrainingRow(Schema):
    training_schedule: LocalTrainingSchedule | None = None
    last_assessed_at: datetime | None = None
    training_passed_date: date | None = None
    name: str | None = None
    role: str | None = None
    project: str | None = None
    department: str | None = None
    arrival_date: date | None = None
    first_day_status: str | None = None
    id: int
    source_record_id: str
    recruitment_number: str | None
    number_verified: bool
    day_one_passed: bool
    day_one_outcome: Literal["passed", "eliminated"] | None
    day_two_outcome: Literal["passed", "eliminated", "reserve"] | None
    day_two_own_outcome: Literal["passed", "eliminated", "reserve"] | None = None
    day_three_outcome: Literal["passed", "eliminated"] | None = None
    onboarding_link_issue: (
        Literal["number_missing", "number_unverified", "number_duplicate", "onboarding_conflict"]
        | None
    ) = None
    subsidy_days: str | None
    subsidy_amount: float | None
    training_subsidy: TrainingSubsidyView | None = None
    reserve_requirement: str | None
    onboarding_id: int | None
    can_edit: bool
    can_create_onboarding: bool
    can_correct: bool = False
    can_eliminate_first_day: bool | None = None
    can_verify_number: bool | None = None
    can_assign_scope: bool | None = None
    material_intake_id: int | None = None
    training_project_id: int | None = None
    training_project_name: str | None = None
    training_department_id: int | None = None
    training_department_name: str | None = None


ContactFieldKey = Literal[
    "phone", "address", "emergency_name", "emergency_relationship", "emergency_phone"
]


class ContactCorrectionInput(StrictSchema):
    request_id: UUID
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)
    changes: dict[ContactFieldKey, str] = Field(min_length=1, max_length=5)


class ContactCorrectionField(Schema):
    key: ContactFieldKey
    label: str
    value: str | None
    max_length: int


class ContactCorrectionAccess(Schema):
    version: int
    blocked_reason: str
    fields: list[ContactCorrectionField]
    has_history: bool | None = None


EducationFieldKey = Literal["education", "school", "major", "graduation", "english"]


class EducationCorrectionInput(StrictSchema):
    request_id: UUID
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)
    changes: dict[EducationFieldKey, str] = Field(min_length=1, max_length=5)


class EducationCorrectionField(Schema):
    key: EducationFieldKey
    label: str
    value: str | None
    max_length: int | None
    options: list[str]
    needs_review: bool


class EducationCorrectionAccess(Schema):
    version: int
    has_history: bool
    blocked_reason: str
    fields: list[EducationCorrectionField]


MaterialProfileFieldKey = Literal[
    "name",
    "identity_type",
    "gender",
    "political_status",
    "ethnicity",
    "native_place",
    "has_previous_name",
    "previous_name",
    "identity_number",
    "entered_on",
    "leaves_on",
    "bank",
    "bank_account",
    "bank_branch",
]
MaterialProfileCategory = Literal["personal", "bank"]


class MaterialProfileCorrectionInput(StrictSchema):
    request_id: UUID
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=300)
    changes: dict[MaterialProfileFieldKey, str] = Field(min_length=1, max_length=11)


class MaterialProfileCorrectionField(Schema):
    key: MaterialProfileFieldKey
    label: str
    value: str | None
    max_length: int | None
    options: list[str]
    option_labels: dict[str, str]
    needs_review: bool
    required: bool
    input_type: Literal["text", "date"]


class MaterialProfileCorrectionAccess(Schema):
    version: int
    has_history: bool
    blocked_reason: str
    fields: list[MaterialProfileCorrectionField]


class ContactCorrectionReceipt(Schema):
    version: int
    material_check: OnboardingMaterialCheck


class AttachmentCorrectionReceipt(Schema):
    field: Literal["identity_file", "education_file", "bank_file"]
    version: int
    material_check: OnboardingMaterialCheck


class ContactCorrectionChange(Schema):
    label: str
    before: str | None
    after: str


class ContactCorrectionHistoryItem(Schema):
    version: int
    reason: str
    created_at: datetime
    actor_id: int
    actor_name: str
    changes: list[ContactCorrectionChange]


class ContactCorrectionHistory(Schema):
    count: int
    items: list[ContactCorrectionHistoryItem]


class SubmittedMaterialField(Schema):
    label: str
    value: str | bool | None


class AttachmentCorrectionField(Schema):
    key: Literal["identity_file", "education_file", "bank_file"]
    version: int


class AttachmentCorrectionAccess(Schema):
    blocked_reason: str
    fields: list[AttachmentCorrectionField]


class SubmittedMaterial(Schema):
    contact_correction: ContactCorrectionAccess | None = None
    education_correction: EducationCorrectionAccess | None = None
    personal_correction: MaterialProfileCorrectionAccess | None = None
    bank_correction: MaterialProfileCorrectionAccess | None = None
    attachment_correction: AttachmentCorrectionAccess | None = None
    recruitment_number: str
    match_status: str
    match_issue: str = ""
    has_registered_binding: bool = False
    material_check: OnboardingMaterialCheck | None = None
    submitted_at: datetime
    can_reveal_identity: bool = False
    can_reveal_bank: bool = False
    fields: list[SubmittedMaterialField]
    attachments: list[Literal["identity_file", "education_file", "bank_file"]]


class OnboardingMaterialSensitiveRevealOut(Schema):
    identity_number: str | None = None
    bank_account: str | None = None


class MaterialReviewRow(Schema):
    id: int
    source_key: str | None
    recruitment_number: str
    submitted_at: datetime
    match_status: Literal["PENDING", "REVIEW", "MATCHED"]
    match_issue: str
    has_registered_binding: bool = False
    can_delete: bool = False
    material_check: OnboardingMaterialCheck | None = None
    name: str | None = None
    phone: str | None = None
    employee_no: str | None = None
    enterprise_account_linked: bool | None = None


class OnboardingMaterialDeleteIn(StrictSchema):
    reason: NonEmpty = Field(..., max_length=500)


class OnboardingMaterialDeleteOut(Schema):
    deleted: bool = True
    intake_id: int
    receipt_deleted: bool = False
    offer_source_deleted: bool = False


class MaterialMatchResult(Schema):
    intake_id: int
    match_status: Literal["PENDING", "REVIEW", "MATCHED"]
    match_issue: str
    reason: str
    changed: bool


class MaterialReviewPage(Schema):
    count: int
    items: list[MaterialReviewRow]
    offer_sync_available: bool = True


class MaterialOfferSource(Schema):
    id: int
    source_key: str
    submitted_at: datetime | None


class MaterialIntakeLink(Schema):
    path: str
    expires_at: datetime | None


class LocalTrainingScopeInput(Schema):
    kind: Literal["project", "department"]
    target_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=200)
    expected_version: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class LocalTrainingAction(Schema):
    action: Literal[
        "verify",
        "retry_link",
        "retry_subsidy",
        "day_one",
        "day_two",
        "day_three",
        "day_one_eliminated",
        "day_two_eliminated",
        "day_three_eliminated",
    ]
    subsidy_days: str | None = Field(default=None, max_length=8)
    recruitment_number: str | None = Field(default=None, max_length=128)


class LocalTrainingHistoryCorrection(StrictSchema):
    action: Literal[
        "day_one_eliminated",
        "day_two_eliminated",
        "day_three_eliminated",
        "day_two_passed",
        "day_three_passed",
    ]
    subsidy_days: str | None = Field(default=None, max_length=8)
    correction_reason: str = Field(min_length=1, max_length=200)
