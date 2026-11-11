"""人员地点预检及入职办理请求。"""

from datetime import date, datetime

from pydantic import Field, StrictInt

from erp_server.business import StrictSchema


class WorkLocationPreparationInput(StrictSchema):
    work_location_id: StrictInt = Field(gt=0)
    business_day: date
    expected_assignment_version: StrictInt = Field(ge=0)


class OnboardingWorkLocationInput(StrictSchema):
    work_location_id: StrictInt = Field(gt=0)
    expected_version: StrictInt = Field(ge=0)


class OnboardingWorkLocationApplyInput(StrictSchema):
    expected_version: StrictInt = Field(ge=0)


class OnboardingWorkLocationOut(StrictSchema):
    onboarding_id: int
    work_location_id: int | None
    version: int
    applied_at: datetime | None = None
