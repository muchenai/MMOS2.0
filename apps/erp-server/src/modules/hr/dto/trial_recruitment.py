from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema


class TrialRecruitmentCommand(StrictSchema):
    headcount: int = Field(gt=0, le=10000)
    requirement_text: NonEmpty = Field(max_length=4000)
    idempotency_key: NonEmpty = Field(max_length=128)


class TrialRecruitmentPersonCommand(StrictSchema):
    person_id: PositiveId
    result_key: NonEmpty = Field(max_length=128)
