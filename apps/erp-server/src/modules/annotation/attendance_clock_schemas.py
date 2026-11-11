from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from erp_server.business import StrictSchema


class AttendanceTestClockStatus(StrictSchema):
    enabled: bool
    mode: Literal["DISABLED", "ISOLATED_TEST", "BUSINESS"] = "DISABLED"
    active: bool
    can_manage: bool
    real_now: datetime
    business_now: datetime
    expires_at: datetime | None
    revision: int
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"


class AttendanceTestClockInput(StrictSchema):
    business_now: AwareDatetime
    duration_minutes: Annotated[int, Field(strict=True, ge=1, le=120)] = 120
    revision: Annotated[int, Field(strict=True, ge=0)]
    acknowledge_business_data: Annotated[bool, Field(strict=True)] = False


class AttendanceTestClockResetInput(StrictSchema):
    revision: Annotated[int, Field(strict=True, ge=0)]
