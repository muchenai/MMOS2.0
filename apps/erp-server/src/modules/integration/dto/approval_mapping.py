from pydantic import Field, StrictInt

from erp_server.business import StrictSchema


class ApprovalTargetMappingInput(StrictSchema):
    config_version: StrictInt = Field(gt=0)
    target_id: StrictInt = Field(gt=0)
    target_version: StrictInt = Field(ge=0)
    external_value: str = Field(min_length=1, max_length=256, pattern=r"\S")
    expected_version: StrictInt | None = Field(default=None, gt=0)
