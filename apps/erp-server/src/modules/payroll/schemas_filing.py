"""申报准备和申报文件。所有输入与输出均限定在已授权的主体范围。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema

from .schemas_monthly_trial import CentText, MonthText

TaxType = Literal["工资薪金", "连续劳务", "非连续劳务", "一次性补偿"]


class FilingPart(StrictSchema):
    entity_id: PositiveId
    tax_type: Literal["工资薪金", "连续劳务", "非连续劳务"]
    project: str = Field(default="", max_length=40)
    amount: CentText


class FilingDecision(StrictSchema):
    month: MonthText
    person_id: PositiveId
    expected_version: int = Field(ge=0)
    source_digest: str = Field(pattern="^[0-9a-f]{64}$")
    document_type: str = Field(max_length=40)
    compensation: CentText | None
    compensation_entity_id: PositiveId | None
    compensation_tax_type: str | None = Field(default=None, max_length=16)
    compensation_project: str = Field(default="", max_length=40)
    parts: list[FilingPart] = Field(min_length=1, max_length=100)
    reason: str = Field(default="", max_length=500)
    idempotency_key: UUID


class FilingEntity(Schema):
    id: int
    name: str
    can_prepare: bool
    can_export: bool
    can_confirm_compensation: bool


class FilingHistory(Schema):
    version: int
    confirmed_by_id: int
    confirmed_by_name: str = ""
    confirmed_at: datetime
    au: str
    aq: str
    compensation: str | None
    parts: list[FilingPart]
    reason: str
    source_digest: str


class FilingRow(Schema):
    history: list[FilingHistory]
    person_id: int
    name: str
    employee_no: str
    document_tail: str
    document_type: str
    entity_id: int | None
    tax_type: str
    au: str | None
    aq: str
    compensation: str | None
    compensation_entity_id: int | None
    compensation_tax_type: str | None
    compensation_project: str
    parts: list[FilingPart]
    version: int
    source_digest: str
    state: Literal["PENDING", "CONFIRMED", "STALE"]
    issues: list[str]
    can_edit: bool
    reason: str


class FilingFile(Schema):
    entity_id: int
    tax_type: TaxType
    state: Literal["PENDING", "READY", "EXPORTED"]
    people: int
    total: str
    issues: list[str]
    digest: str
    job_id: int | None


class FilingLedger(Schema):
    month: str
    entities: list[FilingEntity]
    document_types: list[str]
    projects: dict[str, list[str]]
    items: list[FilingRow]
    files: list[FilingFile]


class FilingReceipt(Schema):
    version: int


class FilingRequest(StrictSchema):
    month: MonthText
    entity_id: PositiveId
    tax_type: TaxType
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    idempotency_key: UUID


class FilingJob(Schema):
    id: int
    state: Literal["QUEUED", "RUNNING", "READY", "FAILED"]
    error: str
