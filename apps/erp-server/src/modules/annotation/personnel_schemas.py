from datetime import date, datetime
from typing import Literal

from ninja import Schema
from pydantic import Field, StrictBool

from erp_server.business import PositiveId, StrictSchema

from .output_schemas import OutputFactPage


class ProjectPersonnelCostLabel(StrictSchema):
    month: date
    label: str
    pending: bool


class RosterCost(StrictSchema):
    month: date
    daily_rate: str | None


class ProjectPersonnelOut(Schema):
    roster_employment_type: str = ""
    roster_is_part_time: bool = False
    roster_cost: RosterCost | None = None
    person_id: int | None = None
    candidate_id: int | None = None
    onboarding_id: int | None = None
    can_assess_training: bool = False
    key: str
    employee_no: str
    name: str
    position: str
    member_type: str = "INTERNAL"
    external_subject_id: int | None = None
    identity_status: str | None = None
    training_stage: str | None = None
    onboarding_anomalies: list[str] = Field(default_factory=list)
    special_plans: list[str] = Field(default_factory=list)
    monthly_cost_label: ProjectPersonnelCostLabel | None = None
    current_member: bool = False
    roles: list[str]
    sources: list[str] = Field(default_factory=list)
    work_types: list[str] = Field(default_factory=list)
    first_work_date: date | None = None
    last_work_date: date | None = None
    relation_review_state: Literal["NORMAL", "HISTORICAL", "PENDING_REVIEW"] = "NORMAL"


class ProjectPersonnelSummaryRow(ProjectPersonnelOut):
    project_id: int
    project_code: str
    project_name: str


class ProjectPersonnelSummary(Schema):
    count: int
    people_count: int
    items: list[ProjectPersonnelSummaryRow]


class ProjectPersonnelHistoryProject(Schema):
    id: int
    name: str
    logical_source_id: str | None = None


class ProjectPersonnelHistory(OutputFactPage):
    projects: list[ProjectPersonnelHistoryProject]


class ProjectPersonnelEducationAttachmentOut(StrictSchema):
    name: str
    download_url: str
    state: Literal["PENDING", "ARCHIVED", "FAILED"] | None = None
    observed_at: datetime | None = None
    current_source_available: bool | None = None


class ProjectPersonnelBackgroundOut(StrictSchema):
    education: str | None = None
    institution_tier: str | None = None
    school: str | None = None
    major: str | None = None
    major_type: str | None = None
    graduation: str | None = None
    english: str | None = None
    ability_tags: str | None = None
    work_experience_summary: str | None = None
    resume_supplement: str | None = None
    education_attachments: list[ProjectPersonnelEducationAttachmentOut] = Field(
        default_factory=list
    )


class ProjectPersonnelProfileOut(StrictSchema):
    roster_employment_type: str = ""
    roster_is_part_time: bool = False
    key: str
    person_id: int | None = None
    employee_no: str
    name: str
    position: str
    member_type: str = "INTERNAL"
    identity_status: str | None = None
    current_member: bool = False
    roles: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    work_types: list[str] = Field(default_factory=list)
    first_work_date: date | None = None
    last_work_date: date | None = None
    relation_review_state: Literal["NORMAL", "HISTORICAL", "PENDING_REVIEW"] = "NORMAL"
    training_stage: str | None = None
    onboarding_anomalies: list[str] = Field(default_factory=list)
    special_plans: list[str] = Field(default_factory=list)
    monthly_cost_label: ProjectPersonnelCostLabel | None = None
    has_master_profile: bool = False
    employment_status: Literal["PENDING_ONBOARDING", "EMPLOYED", "LEAVING", "LEFT"] | None = None
    department_name: str | None = None
    position_name: str | None = None
    work_location_name: str | None = None
    manager_name: str | None = None
    gender: str | None = None
    work_email: str | None = None
    company_feishu_account: str | None = None
    company_feishu_account_conflict: bool = False
    employment_type: str | None = None
    personnel_stage: Literal["INTERNSHIP", "PROBATION", "REGULAR", "REEMPLOYED"] | None = None
    job_level: str | None = None
    hire_date: date | None = None
    on_duty_days: int | None = None
    onboarding_contract_status: Literal["UNSIGNED", "SIGNED"] | None = None
    background: ProjectPersonnelBackgroundOut | None = None


class ProjectMemberAction(Schema):
    key: str
    label: str
    kind: Literal["read", "write", "amount"]
    delegable: bool
    pa_allowed: bool
    qa_allowed: bool


class ProjectMemberDefaults(StrictSchema):
    PA: list[str]
    QA: list[str]


class ProjectMemberOverride(StrictSchema):
    person_id: PositiveId
    overrides: dict[str, StrictBool]


class ProjectMemberAccess(ProjectMemberOverride):
    name: str
    roles: list[Literal["PA", "QA"]]
    effective: list[str]
    blocked: list[str]
    independent: list[str]


class ProjectMemberPermissionsOut(Schema):
    version: int
    actions: list[ProjectMemberAction]
    defaults: ProjectMemberDefaults
    members: list[ProjectMemberAccess]


class ProjectMemberPermissionsInput(StrictSchema):
    version: PositiveId
    defaults: ProjectMemberDefaults
    members: list[ProjectMemberOverride]
