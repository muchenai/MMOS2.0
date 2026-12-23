"""批次 DTO：财务可见的金额为十进制文本；列表不传明细，未核实的金额保留 null。"""

from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class StatutoryBatchListQuery(StrictSchema):
    salary_month: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class StatutoryRowReviewIn(StrictSchema):
    row_id: int = Field(gt=0)
    expected_version: int = Field(gt=0)
    decision: Literal["SELECT_CANDIDATE", "MERGE_TAX_SLIPS", "VERIFY_TAX_SLIPS", "SELECT_PART"]
    filing_part_id: str | None = Field(default=None, min_length=1, max_length=64)
    person_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=128)


class StatutoryBatchConfirmIn(StrictSchema):
    expected_version: int = Field(gt=0)
    corrects_version: int | None = Field(default=None, ge=0)
    expected_draft_revision: int | None = Field(default=None, ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class StatutoryCandidateOut(Schema):
    person_id: int
    employee_no: str | None
    document_tail: str | None
    taxable_wage: str | None
    selectable: bool
    filing_amount: str | None = None


class StatutoryPartOut(Schema):
    id: str
    tax_type: str
    project: str
    amount: str


class RelatedTaxSlipOut(Schema):
    batch_id: int
    entity_id: int
    entity_name: str = ""
    template: str
    project: str
    amount: str
    tax: str


class StatutoryRowOut(Schema):
    id: int
    file_index: int
    template: str
    number: int
    original_issue: str | None
    issue: str | None
    person_id: int | None
    employee_no: str = ""
    candidates: list[StatutoryCandidateOut]
    allowed_decisions: list[
        Literal["SELECT_CANDIDATE", "MERGE_TAX_SLIPS", "VERIFY_TAX_SLIPS", "SELECT_PART"]
    ]
    filing_part_id: str | None = None
    filing_parts: list[StatutoryPartOut] = Field(default_factory=list)
    related_slips: list[RelatedTaxSlipOut] = Field(default_factory=list)
    income_project: str | None = None
    filing_difference: str | None = None
    retained: bool = False
    sealed: bool
    reported_wage: str | None
    reported_tax: str | None
    reported_personal: str | None
    reported_employer: str | None


class StatutoryFileOut(Schema):
    contribution_type: Literal["NORMAL", "BACKPAY"] | None = None
    index: int
    fingerprint: str
    template: str | None
    issue: str | None
    issues: list[str]


class StatutoryTotalsOut(Schema):
    tax: str | None
    personal_fund: str | None
    employer_fund: str | None


class StatutoryBatchSummaryOut(Schema):
    id: int
    salary_month: str
    fee_month: str
    entity_id: int
    entity_name: str = ""
    corrects_version: int | None = None
    status: Literal["REVIEW", "CONFIRMED"]
    version: int
    file_count: int
    row_count: int


class StatutoryBatchOut(StatutoryBatchSummaryOut):
    can_confirm: bool
    issues: list[str]
    files: list[StatutoryFileOut]
    rows: list[StatutoryRowOut]
    totals: StatutoryTotalsOut


class StatutoryBatchListOut(Schema):
    count: int
    items: list[StatutoryBatchSummaryOut]
