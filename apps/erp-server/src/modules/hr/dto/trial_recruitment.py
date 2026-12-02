from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema


class TrialRecruitmentPersonCommand(StrictSchema):
    person_id: PositiveId
    result_key: NonEmpty = Field(max_length=128)
