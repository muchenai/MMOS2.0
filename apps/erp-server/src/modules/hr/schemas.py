from datetime import date, datetime
from typing import Literal

from pydantic import Field, StrictInt

from erp_server.business import NonEmpty, StrictSchema


class HistoricalPersonCheck(StrictSchema):
    already_recorded: bool
    source_ready: bool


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


class PersonnelDirectoryEntry(PersonOut):
    conversion_date: date | None
    personnel_stage: Literal["INTERNSHIP", "PROBATION", "REGULAR", "REEMPLOYED"] | None = None
    onboarding_contract_status: Literal["UNSIGNED", "SIGNED"] | None = None
    current_company: CurrentAssignmentResource | None
    current_department: CurrentAssignmentResource | None
    current_position: CurrentAssignmentResource | None
    current_work_location: CurrentAssignmentResource | None = None
    current_manager: MinimalOption | None = None
    hire_date: date | None = None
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
    employment_types: list[str]


class PeoplePage(StrictSchema):
    items: list[PersonnelDirectoryEntry]
    count: int
    filter_options: PeopleFilterOptions | None = None


class PersonDetail(PersonnelDirectoryEntry):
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
    created_at: datetime
    company_name_snapshot: str | None
    department_name_snapshot: str | None
    position_name_snapshot: str | None
    manager_name_snapshot: str | None
    work_location_id: int | None = None
    work_location_name_snapshot: str | None = None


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
