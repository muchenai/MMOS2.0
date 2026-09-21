from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema


class RecommendationRequestInput(StrictSchema):
    pool: Literal["IDLE", "OTHER_PROJECT"]
    idempotency_key: NonEmpty = Field(max_length=128)


class RecommendationRequestOut(StrictSchema):
    request_id: int
    trial_id: int
    pool: str
    status: str
    dispatch_status: str
    candidate_count: int
    can_retry: bool
    error_code: str
    external_request_id: str
    version: int
    created_at: datetime
    expires_at: datetime | None
    candidates: list["RecommendationCandidateOut"]


class RecommendationCandidateOut(StrictSchema):
    candidate_id: int
    person_id: int
    display_name: str
    employee_no: str | None
    source_pool: str


class RecommendationCandidateInput(StrictSchema):
    person_id: PositiveId
    source_project_id: PositiveId | None = None


class RecommendationResultInput(StrictSchema):
    result_key: NonEmpty = Field(max_length=128)
    status: Literal["SUCCEEDED", "FAILED"]
    error_code: str = Field(default="", max_length=64)
    candidates: list[RecommendationCandidateInput] = Field(default_factory=list, max_length=50)


class SecondmentRequestInput(StrictSchema):
    candidate_id: PositiveId | None = None
    recruitment_person_id: PositiveId | None = None
    idempotency_key: NonEmpty = Field(max_length=128)

    @model_validator(mode="after")
    def validate_exactly_one_source(self):
        if (self.candidate_id is None) == (self.recruitment_person_id is None):
            raise ValueError("candidate_id 与 recruitment_person_id 必须且只能填写一个")
        return self


class SecondmentResultInput(StrictSchema):
    result_key: NonEmpty = Field(max_length=128)
    status: Literal["APPROVED", "REJECTED"]
    reason: str = Field(default="", max_length=1000)


class SecondmentRequestOut(StrictSchema):
    request_id: int
    trial_id: int
    candidate_id: int | None
    recruitment_person_id: int | None
    person_id: int
    status: str
    dispatch_status: str
    can_retry: bool
    error_code: str
    project_member_id: int | None
    resolved_at: datetime | None
    version: int
    created_at: datetime


class TrialRecruitmentInput(StrictSchema):
    headcount: int = Field(gt=0, le=10000)
    requirement_text: NonEmpty = Field(max_length=4000)
    idempotency_key: NonEmpty = Field(max_length=128)


class TrialRecruitmentOut(StrictSchema):
    demand_id: int
    demand_type: str
    project_id: int
    trial_id: int
    application_id: int
    headcount: int
    requirement_text: str
    status: str
    dispatch_status: str
    can_retry: bool
    error_code: str
    confirmed_count: int
    version: int
    created_at: datetime
