from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictInt, model_validator

from erp_server.business import NonEmpty, StrictSchema


class WorkLocationInput(StrictSchema):
    """MMOS-12地点字段；额外字段拒收，来源字段不开放人工改写。"""

    name: NonEmpty = Field(max_length=128)
    address: str = Field(default="", max_length=1000)
    status: Literal["IN_USE", "PREPARING", "ABANDONED"]
    validity_mode: Literal["DATE_RANGE", "ALWAYS_ENABLED", "ALWAYS_DISABLED"]
    valid_from: date | None = None
    valid_until: date | None = None

    @model_validator(mode="after")
    def check_dates(self):
        # 2.8.0：时间段必须完整，起止日可相同；永久模式不接受日期。
        if self.validity_mode == "DATE_RANGE":
            if (
                self.valid_from is None
                or self.valid_until is None
                or self.valid_from > self.valid_until
            ):
                raise ValueError("时间段须填写有效起止日期，起日不能晚于止日")
        elif self.valid_from is not None or self.valid_until is not None:
            raise ValueError("永久模式不接受起止日期")
        return self


class WorkLocationCreate(WorkLocationInput):
    idempotency_key: UUID


class WorkLocationUpdate(WorkLocationInput):
    expected_version: StrictInt = Field(ge=1)


class WorkLocationOut(WorkLocationInput):
    id: int
    code: str
    version: int
    selectable: bool
    source_code: str
    source_changed_location: str


class WorkLocationsOut(StrictSchema):
    items: list[WorkLocationOut]
    business_day: date
