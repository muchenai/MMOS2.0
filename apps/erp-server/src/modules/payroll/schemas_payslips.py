"""工资条及两类正式底表 DTO；员工版与内部核对版永不共用响应模型。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field, model_validator

from erp_server.business import PositiveId, StrictSchema

from .schemas_monthly_trial import MonthText


class SlipMonthIn(StrictSchema):
    month: MonthText


class SlipPeriodOut(Schema):
    month: str
    close_id: int | None
    version: int | None
    ready: bool = False
    state: str = "COLLECTING"
    calculation_id: int | None = None


class SlipQuery(SlipMonthIn):
    version: PositiveId | None = None
    department: str = Field(default="", max_length=300)
    search: str = Field(default="", max_length=100)
    employment_status: str = Field(default="", max_length=64)
    offset: int = Field(default=0, ge=0, le=1000000)
    limit: int = Field(default=30, ge=1, le=100)


class SlipEntryOut(Schema):
    id: int
    person_id: int
    employee_no: str
    name: str
    department: str
    employment_status: str
    close_version: int
    slip_id: int | None
    version: int | None
    state: str


class SlipLedgerOut(Schema):
    count: int
    items: list[SlipEntryOut]


class SlipKeyIn(StrictSchema):
    idempotency_key: UUID


class SlipGenerateIn(SlipKeyIn):
    close_id: PositiveId | None = None
    month: MonthText | None = None
    reason: str | None = Field(default=None, max_length=500)
    all_staff: bool = False

    @model_validator(mode="after")
    def _require_target(self):
        if self.close_id is None and self.month is None:
            raise ValueError("close_id 与 month 至少提供一个")
        return self


class SlipCountOut(Schema):
    receipt_id: int
    count: int


class SlipRegisterIn(SlipKeyIn):
    expected_slip_id: PositiveId
    action: Literal["DELIVERED", "OPEN", "RESOLVE"]
    note: str = Field(default="", max_length=500)


class SlipItemOut(Schema):
    key: str
    label: str
    value: str


class SlipGroupOut(Schema):
    title: str
    items: list[SlipItemOut]


class EmployeeSlipOut(Schema):
    month: str
    version: int
    reason: str
    groups: list[SlipGroupOut]


class SlipEventOut(Schema):
    action: str
    actor_id: int
    at: datetime
    note: str


class InternalSlipOut(EmployeeSlipOut):
    as_difference: str
    internal_reason: str
    state: str
    events: list[SlipEventOut]


class SlipSummaryOut(Schema):
    month: str
    version: int
    people: int
    states: dict[str, int]
    AU: str
    BA: str
    BB: str


class SlipExportIn(SlipKeyIn):
    close_id: PositiveId | None = None
    month: MonthText | None = None
    kind: Literal["SINGLE", "ZIP", "EXCEL"]
    file_format: Literal["PNG", "PDF", "XLSX"]
    person_id: PositiveId | None = None
    department: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _require_target(self):
        if self.close_id is None and self.month is None:
            raise ValueError("close_id 与 month 至少提供一个")
        return self


class SalarySettlementIn(SlipKeyIn):
    close_id: PositiveId | None = None
    month: MonthText | None = None
    reason: str | None = Field(default=None, max_length=500)
    kind: Literal["BANK", "TAX"]

    @model_validator(mode="after")
    def _require_target(self):
        if self.close_id is None and self.month is None:
            raise ValueError("close_id 与 month 至少提供一个")
        return self


class SlipExportOut(Schema):
    id: int
    close_id: int
    kind: str
    state: str
    filename: str
    sha256: str
    error_code: str
    people: int
    attempts: int


class SlipExportListOut(Schema):
    items: list[SlipExportOut]


class SlipExportReceiptOut(SlipExportOut):
    receipt_id: int


class SlipDownloadMeta(Schema):
    path: str
    size: int
    content_type: str | None = None
