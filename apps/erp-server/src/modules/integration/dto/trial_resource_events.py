from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema


class RecommendationCandidateInput(StrictSchema):
    person_id: PositiveId
    source_project_id: PositiveId | None = None


class RecommendationEventPayload(StrictSchema):
    status: Literal["SUCCEEDED", "FAILED"]
    error_code: str = Field(default="", max_length=64)
    candidates: list[RecommendationCandidateInput] = Field(default_factory=list, max_length=50)


class SecondmentEventPayload(StrictSchema):
    status: Literal["APPROVED", "REJECTED"]
    reason: str = Field(default="", max_length=1000)


class RecruitmentEventPayload(StrictSchema):
    person_id: PositiveId


class TrialResourceEventEnvelope(StrictSchema):
    provider: NonEmpty = Field(max_length=64)
    event_key: NonEmpty = Field(max_length=256)
    resource_kind: Literal["recommendation", "secondment", "recruitment"]
    external_request_id: NonEmpty = Field(max_length=128)
    event_version: int = Field(gt=0)
    occurred_at: datetime
    normalized_payload: dict[str, object]

    @model_validator(mode="after")
    def validate_payload_for_resource_kind(self):
        schema = {
            "recommendation": RecommendationEventPayload,
            "secondment": SecondmentEventPayload,
            "recruitment": RecruitmentEventPayload,
        }[self.resource_kind]
        self.normalized_payload = schema.model_validate(self.normalized_payload).model_dump()
        return self
