from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, StrictBool, StrictInt

from erp_server.business import NonEmpty, StrictSchema


class HistoricalPersonSourceEvidence(StrictSchema):
    status: Literal[
        "verified",
        "not_found",
        "ambiguous",
        "inactive_in_source",
        "account_missing",
        "account_mismatch",
        "account_unverified",
        "unavailable",
    ]
    issue: str | None = None
    source_reference: str | None = None
    account_evidence_reference: str | None = None
    name: str | None = None
    hire_date: date | None = None
    employment_type: str | None = None
    employment_status: str | None = None
    company_name: str | None = None
    department_name: str | None = None
    position_name: str | None = None


class HistoricalPersonCheck(StrictSchema):
    already_recorded: bool
    source_ready: bool
    source_evidence: HistoricalPersonSourceEvidence | None = None


class HistoricalPersonCompanyOption(StrictSchema):
    id: int
    name: str


class HistoricalPersonDepartmentOption(StrictSchema):
    id: int
    name: str
    company_id: int


class HistoricalPersonPositionOption(StrictSchema):
    id: int
    name: str
    company_id: int
    department_id: int | None = None


class HistoricalPersonOptions(StrictSchema):
    companies: list[HistoricalPersonCompanyOption]
    departments: list[HistoricalPersonDepartmentOption]
    positions: list[HistoricalPersonPositionOption]


class HistoricalPersonInput(StrictSchema):
    employee_no: NonEmpty = Field(pattern=r"^MCE[0-9]+$", max_length=64)
    name: NonEmpty = Field(max_length=128)
    employment_type: NonEmpty = Field(max_length=32)
    company_id: StrictInt = Field(gt=0)
    department_id: StrictInt = Field(gt=0)
    position_id: StrictInt = Field(gt=0)
    hire_date: date
    assignment_date: date
    source_reference: NonEmpty = Field(max_length=128)
    account_evidence_reference: NonEmpty = Field(max_length=128)
    confirmed_prelaunch_employment: Literal[True]


class HistoricalPersonPreview(StrictSchema):
    company: str
    department: str
    position: str
    preview_token: str


class HistoricalPersonSubmit(HistoricalPersonInput):
    preview_token: NonEmpty = Field(max_length=2048)


class HistoricalPersonResult(StrictSchema):
    person_id: int
    assignment_id: int


class PersonInput(StrictSchema):
    employee_no: NonEmpty = Field(max_length=64)
    name: NonEmpty = Field(max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"


class PersonUpdateInput(StrictSchema):
    employee_no: NonEmpty = Field(default=None, max_length=64)
    name: NonEmpty = Field(default=None, max_length=128)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default=None)


class MinimalOption(StrictSchema):
    id: int
    name: str


class PersonOut(PersonInput):
    person_id: int
    person_type: str
    employee_no: str | None
    status: str
    employment_status: Literal["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"] | None = None
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] = "UNKNOWN"
    organization_id: int | None
    position_id: int | None
    position_name: str | None = None
    manager_id: int | None


class CurrentAssignmentResource(MinimalOption):
    code: str


class MonthlyCostLabel(StrictSchema):
    month: date
    label: str
    delivery_line: str
    version: int
    pending: bool
    source: Literal["FEISHU", "MANUAL", "NONE"]
    status: str | None = None
    write_source: str | None = None
    reason: str | None = None
    special_daily_rate: str | None = None
    requires_functional_confirmation: bool | None = None


class MonthlyCostLabelInput(StrictSchema):
    month: date
    label: NonEmpty = Field(max_length=128)
    expected_version: StrictInt = Field(ge=0)
    reason: str = Field(min_length=5, max_length=200)
    confirm_functional_override: StrictBool | None = None


class PersonnelDirectoryEntry(PersonOut):
    avatar_url: str | None = None
    monthly_cost_label: MonthlyCostLabel | None = None
    probation_start_date: date | None = None
    first_work_date: date | None = None
    special_plans: list[str] = Field(default_factory=list)
    conversion_date: date | None
    personnel_stage: Literal["INTERNSHIP", "PROBATION", "REGULAR", "REEMPLOYED"] | None = None
    onboarding_contract_status: Literal["UNSIGNED", "SIGNED"] | None = None
    current_company: CurrentAssignmentResource | None
    current_department: CurrentAssignmentResource | None
    current_position: CurrentAssignmentResource | None
    current_work_location: CurrentAssignmentResource | None = None
    current_manager: MinimalOption | None = None
    hire_date: date | None = None
    on_duty_days: int | None = None
    employment_type: str | None = None
    assignment_version: int
    assignment_status: Literal[
        "VALID",
        "PERSON_INELIGIBLE",
        "COMPANY_UNCONFIRMED",
        "NO_CURRENT_ASSIGNMENT",
        "ASSIGNMENT_CONFLICT",
        "PROJECTION_CONFLICT",
        "STRUCTURE_INVALID",
        "READ_CHANGED",
    ]
    assignment_issue: str | None


class PeopleFilterOptions(StrictSchema):
    departments: list[CurrentAssignmentResource]
    positions: list[CurrentAssignmentResource]
    work_locations: list[CurrentAssignmentResource]
    managers: list[CurrentAssignmentResource] = Field(default_factory=list)
    employment_types: list[str]


class PeoplePage(StrictSchema):
    items: list[PersonnelDirectoryEntry]
    count: int
    filter_options: PeopleFilterOptions | None = None


class PersonDossierFields(StrictSchema):
    gender: str | None
    phone: str | None
    address: str | None
    emergency_name: str | None
    emergency_relationship: str | None
    emergency_phone: str | None
    education: str | None
    school: str | None
    major: str | None
    graduation: str | None
    english: str | None
    ethnicity: str | None = None
    political_status: str | None = None
    birthday: str | None = None
    native_place: str | None = None
    has_previous_name: bool | None = None
    previous_name: str | None = None
    institution_tier: str | None = None
    major_type: str | None = None
    resume_supplement: str | None = None
    ability_tags: str | None = None
    identity_type: str | None = None
    identity_number: str | None = None
    entered_on: str | None = None
    leaves_on: str | None = None


class PersonSourceAttachmentView(StrictSchema):
    name: str
    download_url: str
    state: Literal["PENDING", "ARCHIVED", "FAILED"] | None = None
    observed_at: datetime | None = None
    current_source_available: bool | None = None


class PersonDossier(StrictSchema):
    state: Literal["AVAILABLE", "NOT_CONNECTED", "NEEDS_REVIEW"]
    submitted_at: datetime | None = None
    approved_info_at: datetime | None = None
    approved_info_review_required: bool = False
    approval_attachments: list[PersonSourceAttachmentView] = []
    values: PersonDossierFields | None = None
    intake_id: int | None = None
    attachment_fields: list[Literal["identity_file", "education_file", "bank_file"]] = []


class PersonSensitiveDossierRevealOut(StrictSchema):
    identity_number: str | None = None
    identity_card_number: str | None = None
    return_permit_number: str | None = None
    taiwan_permit_number: str | None = None
    passport_number: str | None = None


class PersonBankAccountRevealOut(StrictSchema):
    account_id: int
    account_number: str


class PersonBankAccountSourceView(StrictSchema):
    reference: str
    bank_name: str | None = None
    branch_name: str | None = None
    has_attachment: bool = False
    attachments: list[PersonSourceAttachmentView] = []
    read_at: datetime | None = None


class PersonBankAccountView(StrictSchema):
    account_id: int | None = None
    bank_name: str | None = None
    account_number: str | None = None
    branch_name: str | None = None
    attachment: str | None = None
    attachment_url: str | None = None
    source: str
    state: Literal["VERIFIED", "NEEDS_REVIEW"]
    is_payroll_card: bool = False
    reason: str | None = None
    source_records: list[str] = []
    source_details: list[PersonBankAccountSourceView] = []


class PersonBenefits(StrictSchema):
    bank: dict[str, str | None] | None = None
    bank_accounts: list[PersonBankAccountView] | None = None
    benefits: dict[str, str] | None = None


class PersonFeishuSourceField(StrictSchema):
    name: str
    field_id: str | None = None
    value: Any | None = None
    redacted: bool = False


class PersonFeishuSource(StrictSchema):
    state: Literal["UNCONFIGURED", "NOT_READ", "AVAILABLE", "STALE", "FAILED"]
    source: str
    source_record_id: str | None = None
    mapped_field_count: int = 0
    mapping_digest: str | None = None
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    failure_reason: str | None = None
    fields: list[PersonFeishuSourceField] = []


class PersonnelSourceBatchSyncOut(StrictSchema):
    job_id: int | None = None
    state: Literal["queued", "running", "completed", "unconfigured", "failed"]
    total_people: int = 0
    source_records: int = 0
    synced: int = 0
    unmatched: int = 0
    ambiguous: int = 0
    synced_at: datetime | None = None
    error_message: str | None = None


class OnboardingOfferSourceSyncOut(StrictSchema):
    job_id: int | None = None
    state: Literal["queued", "running", "completed", "failed"]
    synced: int = 0
    needs_review: int = 0
    deactivated: int = 0
    error_message: str | None = None


class FeishuEmploymentSyncIn(StrictSchema):
    batch_key: str = Field(min_length=1, max_length=64)
    app_profile: Literal["directory", "hr"] = "directory"
    expected_digest: str | None = Field(default=None, max_length=128)


class FeishuEmploymentSyncIssue(StrictSchema):
    person_id: int
    employee_no: str = ""
    person_name: str = ""
    reason: str


class FeishuEmploymentSyncOut(StrictSchema):
    batch_key: str
    app_id: str
    read_at: str
    digest: str
    counts: dict[str, int]
    updated: int
    issues: list[FeishuEmploymentSyncIssue] = []


class WorkExperienceBackfillIn(StrictSchema):
    kind: Literal["person", "candidate"] = "person"
    after_id: int = Field(default=0, ge=0)
    page_size: int = Field(default=200, ge=1, le=500)
    max_pages: int = Field(default=5, ge=1, le=20)


class WorkExperienceBackfillOut(StrictSchema):
    kind: Literal["person", "candidate"]
    pages: int
    scanned: int
    scheduled: int
    last_id: int
    has_more: bool


class PersonnelAttachmentBackfillIn(StrictSchema):
    apply: bool = False
    after_id: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=1000)


class PersonnelAttachmentBackfillOut(StrictSchema):
    apply: bool
    matched: int
    after_id: int
    has_more: bool


class PersonProjectAssociation(StrictSchema):
    project_id: int
    project_code: str
    project_name: str
    project_status: str
    project_manager: str | None = None
    delivery_line: str | None = None
    delivery_line_auto: str | None = None
    delivery_line_backup: str | None = None
    delivery_line_note: str | None = None
    roles: list[str]
    source: str
    membership_status: Literal["CURRENT", "HISTORICAL"] = "CURRENT"


class PersonProjectManagerEntry(StrictSchema):
    key: str
    manager_name: str
    project_names: list[str]
    starts_on: date | None
    ends_on: date | None
    status: Literal["CURRENT", "HISTORICAL", "UNCONFIRMED"]


class PersonAttendanceDay(StrictSchema):
    date: str
    status: str | None = None
    values: dict[str, Any] = {}


class PersonAttendanceSummary(StrictSchema):
    actual_days: str | None = None
    required_days: str | None = None
    leave_days: str | None = None
    leave_hours: str | None = None
    overtime_hours: str | None = None
    late_count: str | None = None
    early_count: str | None = None
    lack_count: str | None = None
    absent_days: str | None = None


class PersonAttendanceHistoryEntry(StrictSchema):
    read_at: datetime
    total_hours: str | None = None
    total_days: str | None = None
    raw_total_hours: str | None = None
    raw_total_days: str | None = None
    summary: PersonAttendanceSummary | None = None
    source: str
    read_mode: Literal["MANUAL", "PREVIOUS_MONTH", "REREAD", "DAILY_REFRESH"] | None = None
    version: int | None = None
    state: str | None = None
    is_original_snapshot: bool | None = None
    failure_reason: str | None = None
    daily: list[PersonAttendanceDay] | None = None


class PersonAttendance(StrictSchema):
    can_refresh: bool | None = None
    state: Literal["AVAILABLE", "NOT_CONNECTED", "FAILED"]
    month: str
    total_hours: str | None = None
    total_days: str | None = None
    raw_total_hours: str | None = None
    raw_total_days: str | None = None
    summary: PersonAttendanceSummary | None = None
    read_at: datetime | None = None
    daily: list[PersonAttendanceDay] = []
    history: list[PersonAttendanceHistoryEntry] = []
    source: str
    failure_reason: str | None = None
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None


class ContractRenewalRow(StrictSchema):
    id: int
    person_id: int | None = None
    person_name: str | None = None
    employee_no: str | None = None
    employee_type: str | None = None
    original_contract_id: int | None = None
    original_contract_number: str | None = None
    original_starts_on: date | None = None
    original_ends_on: date | None = None
    expiry_delta_days: int | None = None
    renewal_type: str | None = None
    renewal_starts_on: date | None = None
    renewal_ends_on: date | None = None
    stage: str
    assignee_name: str | None = None
    assignee_kind: str | None = None
    round_no: int
    version: int
    decision: str | None = None
    source_status: str | None = None


class ContractRenewalHistoryEntry(StrictSchema):
    id: int
    action: str
    created_at: datetime
    reason: str
    before_stage: str | None = None
    after_stage: str | None = None
    result: str | None = None
    decision: str | None = None


class ContractRenewalReminder(StrictSchema):
    key: str
    kind: str
    due_days: int
    original_ends_on: date
    stage: str
    recipient_kind: str
    recipient_name: str
    scheduled_for: datetime
    state: str
    reasons: list[str] = []


class RenewalSigningField(StrictSchema):
    key: str
    label: str
    value: str | None
    redacted: bool


class RenewalNoticeView(StrictSchema):
    id: int
    recipient_role: str
    recipient_id: int
    state: str
    scheduled_for: datetime
    sent_at: datetime | None
    attempts: int
    issue: str
    reasons: list[str]
    delivery_history: list[dict] = []


class RenewalRoundView(StrictSchema):
    round_no: int | None = None
    stage: str | None = None
    employee_decision: str | None = None
    pm_decision: str | None = None
    reason: str | None = None
    restarted_at: str | None = None


class ContractRenewalDetail(ContractRenewalRow):
    salary_basis: str | None = None
    salary_amount: str | None = None
    salary_unit: str | None = None
    salary_captured_at: str | None = None
    salary_issue: str | None = None
    signing_fields: list[RenewalSigningField] = []
    signing_attempt_state: str | None = None
    signing_issue: str | None = None
    signing_task_id: str | None = None
    pdf_url: str | None = None
    notifications: list[RenewalNoticeView] = []
    notification_issue: str | None = None
    round_history: list[RenewalRoundView] = []
    can_manage_signing: bool = False
    can_record_manual_salary: bool = False
    missing_items: list[str] = []
    history: list[ContractRenewalHistoryEntry] = []
    reminders: list[ContractRenewalReminder] = []
    can_record_employee_decision: bool = False
    can_record_pm_decision: bool = False
    department_name: str | None = None
    position_name: str | None = None
    work_location: str | None = None
    manager_name: str | None = None
    contract_affiliation: str | None = None
    signing_company: str | None = None
    employee_decision: str | None = None
    employee_decided_at: datetime | None = None
    pm_decision: str | None = None
    pm_name: str | None = None
    pm_decided_at: datetime | None = None
    signing_task_status: str | None = None
    contract_number: str | None = None
    new_contract_id: int | None = None
    replacement_effective_on: date | None = None
    replacement_status: str | None = None
    contract_completed_at: datetime | None = None
    file_state: str | None = None
    discovery_state: str | None = None
    discovery_issues: list[str] = []
    initial_reminder_at: datetime | None = None
    original_contract_url: str | None = None


class ContractRenewalTransferInput(StrictSchema):
    reason: NonEmpty = Field(max_length=200)


class RenewalSigningActionInput(StrictSchema):
    action: Literal["retry", "recover_task", "request_non_renewal", "retry_notifications"]
    expected_round: StrictInt = Field(ge=1)
    expected_version: StrictInt = Field(ge=1)
    reason: NonEmpty = Field(max_length=1000)
    task_id: str | None = Field(default=None, max_length=128)


class RenewalConfirmerInput(StrictSchema):
    person_id: StrictInt = Field(gt=0)
    expected_round: StrictInt = Field(ge=1)
    expected_version: StrictInt = Field(ge=1)
    reason: NonEmpty = Field(max_length=1000)


class RenewalActionResult(StrictSchema):
    queued: bool


class ContractRenewalEmployeeDecisionInput(StrictSchema):
    expected_salary_basis: str | None = Field(default=None, max_length=64)
    decision: Literal["renew", "not_renewed"]
    expected_round: StrictInt = Field(ge=1)
    expected_version: StrictInt = Field(ge=1)


class ContractRenewalPmDecisionInput(StrictSchema):
    decision: Literal["approve", "not_renewed"]
    expected_round: StrictInt = Field(ge=1)
    expected_version: StrictInt = Field(ge=1)


class ContractRenewalRestartInput(StrictSchema):
    reason: NonEmpty = Field(max_length=200)


class ContractRenewalManualResultInput(StrictSchema):
    result: Literal["not_renewed"]
    reason: NonEmpty = Field(max_length=200)


class ContractRenewalManualCompleteInput(StrictSchema):
    contract_id: StrictInt = Field(gt=0)
    reason: NonEmpty = Field(max_length=200)
    salary_amount: str | None = Field(default=None, max_length=32)
    salary_unit: str | None = Field(default=None, max_length=32)
    signing_company: str | None = Field(default=None, max_length=200)


class ContractRenewalPage(StrictSchema):
    items: list[ContractRenewalRow]
    count: int
    source_state: Literal["AVAILABLE", "NO_RECORDS"]
    can_discover: bool = False
    review_items: list[ContractRenewalRow] = []
    review_count: int = 0


class ContractRenewalDiscoveryResult(StrictSchema):
    state: Literal["COMPLETED", "PARTIAL"]
    scanned: int
    created: int
    updated: int
    existing: int
    skipped: int
    needs_review: int
    failed: int


class PeopleDashboardQuery(StrictSchema):
    preset: Literal["today", "week", "month", "year", "all", "custom"] = "month"
    date_from: date | None = None
    date_to: date | None = None
    dimension: Literal["department", "employment_type", "position"] = "department"
    granularity: Literal["day", "week", "month"] = "month"


class PeopleDashboardDetailsQuery(PeopleDashboardQuery):
    event_type: Literal["active", "hire", "leave"] = "hire"
    # 结构图分组键（与当前统计维度一致），用于点击图表后只看该分组人员。
    group_key: str | None = Field(default=None, max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class PeopleDashboardCard(StrictSchema):
    people_count: int
    event_count: int


class PeopleDashboardGroup(StrictSchema):
    key: str
    label: str
    people_count: int
    ratio: float
    state: Literal["VALID", "UNFILLED", "HISTORY_UNVERIFIED"]


class PeopleDashboardTrendPoint(StrictSchema):
    period_start: date
    period_end: date
    hire_people: int
    leave_people: int


class PeopleDashboardIssueObject(StrictSchema):
    """One record that needs checking; out-of-scope people are never named."""

    person_id: int | None
    employee_no: str | None
    name: str | None
    source_type: str | None
    source_id: int | None
    detail: str | None


class PeopleDashboardIssue(StrictSchema):
    code: str
    count: int
    message: str
    # 最多列出前20个待核实对象，count仍是全部数量。
    objects: list[PeopleDashboardIssueObject]


class PeopleDashboardPeriod(StrictSchema):
    date_from: date
    date_to: date
    available_until: date
    timezone: str


class PeopleDashboardOut(StrictSchema):
    period: PeopleDashboardPeriod
    computed_at: datetime
    data_state: Literal["COMPLETE", "INCOMPLETE"]
    source_status: Literal["AVAILABLE", "PARTIAL", "NEEDS_CONFIRMATION"]
    source_fields: dict[str, str]
    source_field_status: dict[str, Literal["VERIFIED", "NEEDS_CONFIRMATION"]]
    cards: dict[str, PeopleDashboardCard]
    dimension: Literal["department", "employment_type", "position"]
    structure: list[PeopleDashboardGroup]
    trend: list[PeopleDashboardTrendPoint]
    issues: list[PeopleDashboardIssue]


class PeopleDashboardDetail(StrictSchema):
    person_id: int
    employee_no: str | None
    name: str
    event_type: Literal["ACTIVE", "HIRE", "LEAVE"]
    business_date: date
    period: str
    on_duty_days: int | None
    # 人员主库建档日期（北京时间），不代表入职日期。
    person_created_on: date | None
    department_id: int | None
    department_name: str | None
    position_id: int | None
    position_name: str | None
    employment_type: str | None
    attribution: Literal["ASSIGNMENT", "PERSON_CURRENT", "MISSING"]
    source_type: str
    source_id: int | None
    source_version: int | None
    validity: Literal["VALID", "UNFILLED", "HISTORY_UNVERIFIED"]


class PeopleDashboardDetailsPage(StrictSchema):
    count: int
    people_count: int
    data_state: Literal["COMPLETE", "INCOMPLETE"]
    issues: list[PeopleDashboardIssue]
    items: list[PeopleDashboardDetail]


class PersonDetail(PersonnelDirectoryEntry):
    can_edit_monthly_cost_label: bool = False
    monthly_cost_label_options: list[str] = Field(default_factory=list)
    workExperienceSummary: str | None = Field(json_schema_extra={"readOnly": True})
    dossier: PersonDossier | None = None
    benefits: PersonBenefits | None = None
    projects: list[PersonProjectAssociation] = []
    project_manager_history: list[PersonProjectManagerEntry] | None = None
    feishu_source: PersonFeishuSource | None = None
    hire_date: date | None
    employment_type: str
    job_level: str
    created_at: datetime


class PersonnelChangeQuery(StrictSchema):
    q: str = Field(default="", max_length=128)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)
    person_id: int | None = Field(default=None, gt=0)
    change_type: (
        Literal[
            "RESIGNATION",
            "PROBATION_CONVERSION",
            "POSITION_TRANSFER",
            "WORK_LOCATION_CHANGE",
            "ASSIGNMENT",
        ]
        | None
    ) = None
    status: (
        Literal[
            "WAITING",
            "APPLIED",
            "REVIEW_REQUIRED",
            "CONFLICT",
            "CANCELED",
            "COMPENSATION_REQUIRED",
            "UNCHANGED",
        ]
        | None
    ) = None


class PersonnelChangeEntry(StrictSchema):
    id: int
    person_id: int
    employee_no: str | None
    person_name: str
    change_type: str
    change_source: str | None = None
    status: str
    source_instance_code: str | None
    effective_at: datetime | None
    applied_at: datetime | None
    created_at: datetime
    result_version: int | None


class PersonnelChangesPage(StrictSchema):
    count: int
    items: list[PersonnelChangeEntry]


class PersonnelChangeSummary(StrictSchema):
    company_id: int | None
    company_name: str | None
    department_id: int | None
    department_name: str | None
    position_id: int | None
    position_name: str | None
    manager_id: int | None
    manager_name: str | None
    work_location_id: int | None = None
    work_location_name: str | None = None
    employment_status: str | None
    probation_status: Literal["UNKNOWN", "PROBATION", "REGULAR"] | None
    conversion_date: date | None


class PersonnelChangeDetail(PersonnelChangeEntry):
    before: PersonnelChangeSummary
    after: PersonnelChangeSummary
    result_available: bool
    unprocessed_reason: str | None
    late_kind: Literal["backfill", "runtime_late", "unknown"] | None = None
    can_release: bool = False


class PersonnelChangeReleaseInput(StrictSchema):
    reason: NonEmpty = Field(max_length=1000)
    effective_from: date | None = None


class CompanyAssignmentInput(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    department_id: StrictInt = Field(gt=0)
    position_id: StrictInt | None = Field(default=None, gt=0)
    manager_id: StrictInt | None = Field(default=None, gt=0)
    expected_version: StrictInt = Field(ge=0)
    idempotency_key: NonEmpty = Field(max_length=128)
    reason: NonEmpty = Field(max_length=1000)


class CompanyAssignmentSubmitInput(CompanyAssignmentInput):
    preview_token: NonEmpty = Field(max_length=8192)


class AssignmentCoordinates(StrictSchema):
    company_id: int
    department_id: int
    position_id: int | None
    manager_id: int | None


class PreviousAssignmentCoordinates(StrictSchema):
    company_id: int | None = None
    department_id: int | None = None
    position_id: int | None = None
    manager_id: int | None = None


class AssignmentOperationImpact(StrictSchema):
    permission_code: str
    effective_scope: Literal["none", "self", "all", "all_except_self", "restricted"]


class AssignmentPotentialPermission(StrictSchema):
    permission_code: str
    scope: Literal["self", "department", "department_tree", "departments", "people", "all"]


class CompanyAssignmentPreview(StrictSchema):
    person_id: int
    assignment_version: int
    authorization_revision: int
    preview_token: str
    before: PreviousAssignmentCoordinates
    after: AssignmentCoordinates
    operations_before: list[AssignmentOperationImpact]
    operations_after: list[AssignmentOperationImpact]
    login_ready: bool
    potential_permissions: list[AssignmentPotentialPermission]


class CompanyAssignmentOptionsInput(StrictSchema):
    search: str = Field(default="", max_length=128)
    limit: StrictInt = Field(default=50, ge=1, le=100)


class CompanyResourceOption(StrictSchema):
    id: int
    name: str
    code: str
    version: int


class CompanyManagerOption(MinimalOption):
    employee_no: str | None


class CompanyAssignmentOptions(StrictSchema):
    company_id: int
    company_name: str
    assignment_version: int
    current_department_id: int | None = None
    current_position_id: int | None = None
    current_manager_id: int | None = None
    current_manager_name: str | None = None
    manager_locked: bool = False
    manager_lock_reason: str | None = None
    departments: list[CompanyResourceOption]
    positions: list[CompanyResourceOption]
    managers: list[CompanyManagerOption]


class CompanyAssignmentHistoryEntry(StrictSchema):
    assignment_id: int
    company_id: int | None
    department_id: int
    position_id: int | None
    manager_id: int | None
    effective_from: date
    effective_to: date | None
    status: str
    changed_by_id: int | None
    change_reason: str
    change_source: str | None = None
    created_at: datetime
    company_name_snapshot: str | None
    department_name_snapshot: str | None
    position_name_snapshot: str | None
    manager_name_snapshot: str | None
    work_location_id: int | None = None
    work_location_name_snapshot: str | None = None
    source_change_id: int | None = None


class CompanyAssignmentHistoryPage(StrictSchema):
    items: list[CompanyAssignmentHistoryEntry]


class AssignmentSubmissionOut(StrictSchema):
    assignment_id: int
    company_id: int
    department_id: int
    position_id: int | None
    manager_id: int | None
    effective_from: date
    effective_to: date | None
    status: str
    changed_by_id: int | None
    change_reason: str
    result_version: int
