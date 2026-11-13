from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field


class CandidateSampleConfirmationInput(Schema):
    recruitment_number: str | None = Field(default=None, max_length=128)
    source_ids: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(
        min_length=1, max_length=36
    )


class CandidateSampleConfirmations(Schema):
    confirmed_ids: list[str]


class CandidateCopyRecord(Schema):
    record_id: str = Field(min_length=1, max_length=128)
    fields: dict[str, str | int | None] = Field(max_length=100)


class CandidateCopySupplementInput(Schema):
    records: list[CandidateCopyRecord] = Field(min_length=1, max_length=200)
    arrival_from: date
    arrival_through: date
    apply: bool = False


class CandidateCopySupplementResult(Schema):
    source_record_id: str
    outcome: Literal["internal", "external", "skip", "review"]
    recruitment_link: Literal["ready", "missing", "duplicate", "incomplete", "not_applicable"]
    created: bool


class LocalOnboardingAccount(Schema):
    status: Literal["pending", "created", "activated"]
    created_at: datetime | None = None
    activated_at: datetime | None = None
    activation_check: Literal["continue", "review", "abandoned"] | None = None
    abandoned_at: datetime | None = None


class LocalContractResult(Schema):
    contract_status: Literal["unknown", "unsigned", "signed"]


class LocalContractReceiptInput(Schema):
    signed: bool


class LocalOnboardingContractRow(LocalContractResult):
    id: int | None
    onboarding_id: int
    person_name: str | None
    recruitment_number: str | None
    task_id: str | None
    launch_status: Literal["launched", "needs_review"]


class LocalContractLaunchInput(Schema):
    action: Literal["prepare", "launch", "timeout"]


class LocalContractLaunch(Schema):
    status: Literal["pending", "launched", "needs_review"]
    task_id: str | None
    missing: list[str]


class LocalOnboardingRow(LocalContractResult):
    contract_launch: LocalContractLaunch
    registration_blockers: list[str]
    recruitment_link_verified: bool
    id: int
    recruitment_number: str | None
    person_name: str | None
    employee_no: str | None
    project: str | None
    hiring_confirmed: bool
    registration_completed: bool
    training_passed_date: date | None
    account: LocalOnboardingAccount
    can_simulate: bool


class LocalOnboardingSimulationInput(Schema):
    stage: Literal["create", "activate", "check_timeout", "confirm_hiring", "verify_materials"]


class LocalOnboardingRegistrationInput(Schema):
    employee_no: str = Field(pattern=r"^MCE[0-9]+$", max_length=64)
    name: str = Field(min_length=1, max_length=128)
    department_id: int = Field(gt=0)
    position_id: int = Field(gt=0)
    work_location_id: int = Field(gt=0)
    manager_id: int = Field(gt=0)
    materials_confirmed: Literal[True]
    identity_confirmed: Literal[True]


class LocalOnboardingRegistrationResult(Schema):
    person_id: int


class LocalTrainingRow(Schema):
    id: int
    source_record_id: str
    recruitment_number: str | None
    number_verified: bool
    day_one_passed: bool
    day_one_outcome: Literal["passed", "eliminated"] | None
    day_two_outcome: Literal["passed", "eliminated", "reserve"] | None
    subsidy_days: str | None
    subsidy_amount: int | None
    reserve_requirement: str | None
    onboarding_id: int | None
    can_edit: bool
    can_create_onboarding: bool


class LocalTrainingAction(Schema):
    action: Literal[
        "verify",
        "day_one",
        "day_two",
        "day_one_eliminated",
        "day_two_eliminated",
        "day_two_reserve",
    ]
    subsidy_days: str | None = Field(default=None, max_length=8)
    reserve_requirement: str | None = Field(default=None, max_length=200)
    recruitment_number: str | None = Field(default=None, max_length=128)
