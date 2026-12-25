"""Contracts shared by candidate, public checkout and project task entry points."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field, StrictInt

from erp_server.business import PositiveId, StrictSchema


class TrainingPolicy(Schema):
    project_id: int
    days: int
    version: int
    can_configure: bool


class TrainingPolicyItem(TrainingPolicy):
    project_code: str
    project_name: str
    project_status: str
    updated_at: datetime | None = None


class TrainingPolicyListOut(Schema):
    items: list[TrainingPolicyItem]


MAX_TRAINING_POLICY_DAYS = 365


class TrainingPolicyInput(StrictSchema):
    days: StrictInt = Field(ge=1, le=MAX_TRAINING_POLICY_DAYS)
    expected_version: int = Field(ge=0)


class ProjectTrainingOut(Schema):
    id: int
    version: int
    project_id: int | None = None
    department_id: int | None = None
    state: Literal["training", "passed", "eliminated"]
    locked_days: int
    started_on: date
    deadline_on: date | None
    calendar_issue: str
    overdue: bool
    assessed_at: datetime | None
    assessed_day: int | None = None
    schedule_dates: list[date] = Field(default_factory=list)
    can_assess: bool
    subsidy_days: str | None
    subsidy_amount: str | None
    writeback_state: str | None
    writeback_error: str
    can_retry_writeback: bool
    can_repair_schedule: bool


class ProjectTrainingDetail(Schema):
    id: int
    name: str | None
    first_day_status: str | None
    candidate_status: str | None = None
    configured_training_days: int | None = None
    project_training: ProjectTrainingOut | None = None
    writeback_state: str | None = None
    writeback_error: str = ""
    can_retry_writeback: bool = False
    onboarding_id: int | None
    onboarding_link_issue: str | None
    can_retry_training_link: bool


class ProjectTrainingAssessment(StrictSchema):
    outcome: Literal["passed", "eliminated"]
    expected_version: PositiveId
    subsidy_days: str | None = Field(default=None, max_length=40)
    day: PositiveId | None = None


class TrainingCheckoutInput(StrictSchema):
    name: str = Field(min_length=1, max_length=128)
    phone: str = Field(min_length=1, max_length=64)
    training_location: str = Field(min_length=1, max_length=64)
    intention: Literal["participate", "decline"]
    decline_reason: str = Field(default="", max_length=2000)
    language: str = Field(default="", max_length=64)


class PersonalTrainingCheckout(Schema):
    id: UUID
    name: str
    phone: str
    training_location: str
    intention: Literal["participate", "decline"]
    decline_reason: str
    language: str
    submitted_at: datetime
    match_state: Literal["pending", "matched"]
    match_issue: str


class TrainingCheckoutRow(PersonalTrainingCheckout):
    writeback_state: str | None = None
    can_retry_writeback: bool = False
    version: int
    candidate_id: int | None
    project: str | None
    work_location: str | None
    group_link: Any = None


class TrainingCheckoutFilterOptions(Schema):
    projects: list[str] = Field(default_factory=list)
    training_locations: list[str] = Field(default_factory=list)


class TrainingCheckoutPage(Schema):
    total: int
    can_resolve: bool
    items: list[TrainingCheckoutRow]
    filter_options: TrainingCheckoutFilterOptions = Field(
        default_factory=TrainingCheckoutFilterOptions
    )


class TrainingCheckoutSession(Schema):
    authenticated: bool
    configured: bool
    locations: list[str]
    languages: list[str]
    submission: PersonalTrainingCheckout | None


class CheckoutResolveInput(StrictSchema):
    candidate_id: PositiveId
    expected_version: PositiveId
    reason: str = Field(min_length=1, max_length=2000)


class ArrivalCandidate(Schema):
    id: int
    name: str | None
    recruitment_number: str | None = None
    project: str | None
    project_owner: Any = None
    recruiter: str | None
    role: str | None
    arrival_date: date | None
    first_day_status: str | None


class ArrivalCandidateFilterOptions(Schema):
    projects: list[str] = Field(default_factory=list)
    recruiters: list[str] = Field(default_factory=list)
    first_day_statuses: list[str] = Field(default_factory=list)


class ArrivalCandidatePage(Schema):
    day: date
    total: int
    items: list[ArrivalCandidate]
    filter_options: ArrivalCandidateFilterOptions = Field(
        default_factory=ArrivalCandidateFilterOptions
    )


class TrainingReminderPerson(Schema):
    candidate_id: int
    name: str | None
    locked_days: int
    version: int


class TrainingReminderDetail(Schema):
    id: int
    project_id: int
    project_name: str
    deadline_on: date
    overdue: bool
    remaining_count: int
    items: list[TrainingReminderPerson]


class ProjectCandidateCounts(Schema):
    all: int
    pending: int
    training: int
    passed: int
    eliminated: int
    abandoned: int


class ProjectCandidateItem(Schema):
    id: int
    candidate_id: int
    name: str | None
    recruitment_number: str | None
    role: str | None
    work_location: str | None
    arrival_date: str | None
    actual_arrival_date: str | None
    checkout_state: str
    checkout_submitted_at: datetime | None
    training_location: str | None
    decline_reason: str | None
    candidate_status: str
    first_day_status: str | None
    training_flow: str
    configured_training_days: int
    project_training: ProjectTrainingOut | None
    assessed_outcome: str | None
    assessed_at: datetime | None
    writeback_state: str | None
    writeback_error: str
    onboarding_status: str | None
    onboarding_id: int | None
    onboarding_link_issue: str | None
    can_assess: bool
    can_retry_writeback: bool
    can_update_status: bool


class ProjectCandidatePage(Schema):
    project_id: int
    project_status: str
    is_terminal: bool
    total: int
    page: int
    page_size: int
    counts: ProjectCandidateCounts
    items: list[ProjectCandidateItem]
