"""已封口薪资试算：金额以十进制文本返回，未就绪的列保留 null。"""

from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class MonthlySalaryTrialQuery(StrictSchema):
    month: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    employee_no: str = Field(default="", max_length=64)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class MonthlySalaryTrialRow(Schema):
    person_id: int
    employee_no: str
    name: str
    salary_line: str
    profile_versions: list[int]
    columns: dict[str, str | None]
    issues: list[str]


class MonthlySalaryTrialOut(Schema):
    month: str
    state: Literal["NOT_SEALED", "EMPTY", "PREVIEW"]
    cycle_version: int | None
    sealed_at: datetime | None
    total: int
    items: list[MonthlySalaryTrialRow]
    missing_sources: list[str]
    can_lock: Literal[False]
