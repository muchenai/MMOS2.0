from datetime import date
from typing import Literal

from ninja import Schema
from pydantic import Field, StrictBool

from erp_server.business import PositiveId, StrictSchema

from .output_schemas import OutputFactPage


class ProjectPersonnelCostLabel(StrictSchema):
    month: date
    label: str
    pending: bool


class ProjectPersonnelOut(Schema):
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
