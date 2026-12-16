"""已封口薪资试算：金额以十进制文本返回，未就绪的列保留 null。"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class MonthlySalaryTrialQuery(StrictSchema):
    month: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    employee_no: str = Field(default="", max_length=64)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


MonthText = Annotated[str, Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")]
CentText = Annotated[str, Field(pattern=r"^-?(0|[1-9][0-9]{0,11})(\.[0-9]{1,2})?$", max_length=16)]


class AdjustmentAmounts(StrictSchema):
    AM: CentText | None
    AQ: CentText
    AR: CentText
    AS: CentText
    AT: CentText


class SalaryAdjustmentDetails(StrictSchema):
    amounts: AdjustmentAmounts
    reason: str = Field(min_length=1, max_length=500)
    approval_ref: str = Field(default="", max_length=128)
    arrears_formula: str = Field(default="", max_length=200)
    taxable_arrears_formula: str = Field(default="", max_length=200)


class SalaryAdjustmentIn(SalaryAdjustmentDetails):
    month: MonthText
    expected_version: int = Field(ge=0, le=2_147_483_646)
    idempotency_key: UUID


class SalaryAdjustmentOut(SalaryAdjustmentDetails):
    id: int
    person_id: int
    month: str
    version: int


class MonthlySalaryTrialRow(Schema):
    person_id: int
    employee_no: str
    name: str
    salary_line: str
    profile_versions: list[int]
    adjustment_version: int
    adjustment: SalaryAdjustmentOut | None
    missing_columns: list[str]
    source_refs: dict[str, str]
    columns: dict[str, str | None]
    issues: list[str]


class ReconciliationGroup(Schema):
    entity_id: int | None
    name: str
    people: int
    ready_people: int
    totals: dict[str, str] | None
    difference: str | None


class DraftEntity(Schema):
    id: int
    name: str


class DraftEntityList(Schema):
    items: list[DraftEntity]


class SalaryReconciliationOut(Schema):
    month: str
    state: Literal["NOT_SEALED", "EMPTY", "INCOMPLETE", "BALANCED"]
    company: ReconciliationGroup
    notes: list[str]
    entities: list[ReconciliationGroup]
    can_lock: Literal[False]


class MonthlySalaryTrialOut(Schema):
    month: str
    state: Literal["NOT_SEALED", "EMPTY", "PREVIEW"]
    cycle_version: int | None
    sealed_at: datetime | None
    total: int
    items: list[MonthlySalaryTrialRow]
    missing_sources: list[str]
    can_lock: Literal[False]
