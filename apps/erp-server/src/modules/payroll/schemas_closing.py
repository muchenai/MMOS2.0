from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema

from .schemas_monthly_trial import MonthText


class CloseMonth(StrictSchema):
    month: MonthText


class ClosePrepare(CloseMonth):
    expected_revision: int = Field(ge=0)
    idempotency_key: UUID


class CloseApprovalLink(ClosePrepare):
    approval_ref: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    reason: str | None = Field(default=None, max_length=500)


class CloseLock(ClosePrepare):
    calculation_id: PositiveId
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approval_ref: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")


class CloseReopen(ClosePrepare):
    version: PositiveId
    reason: str = Field(min_length=1, max_length=500)
    approval_ref: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")


class CloseCollect(ClosePrepare):
    attest_complete: Literal[True]
    source_ref: str = Field(min_length=1, max_length=128)
    training_payable_ids: list[PositiveId] = Field(max_length=20000)


class CloseWaiver(ClosePrepare):
    person_id: PositiveId
    reason: str = Field(min_length=1, max_length=500)
    authority_ref: str = Field(min_length=1, max_length=128)
    active: bool


class ClosingReceipt(Schema):
    month: str
    action: str
    receipt_id: int
    reference: int


class ClosingHistory(Schema):
    id: int
    version: int
    locked_at: datetime
    digest: str
    approval_ref: str
    mode: str = "ARCHIVED"


class CloseNoticeRetry(CloseMonth):
    idempotency_key: UUID
    notice_id: PositiveId


class CloseNotice(Schema):
    id: int
    kind: str
    state: str
    attempts: int
    error_code: str


class ClosingStatus(Schema):
    notices: list[CloseNotice]
    month: str
    state: str
    revision: int
    next_version: int
    active_close_id: int | None = None
    active_version: int | None = None
    linked_approval_ref: str = ""
    calculation_id: int | None
    digest: str | None
    history: list[ClosingHistory]


class ClosingRevisionItem(Schema):
    id: str
    action: str
    action_label: str
    actor_name: str
    target: str = ""
    reason: str = ""
    evidence_ref: str = ""
    created_at: datetime


class ClosingRevisionListOut(Schema):
    month: str
    revision: int
    items: list[ClosingRevisionItem]


class ClosingTrainingOption(Schema):
    payable_id: int
    person_id: int
    name: str
    employee_no: str
    basis: str
    basis_label: str
    days: str
    amount: str
    selected: bool = False


class ClosingTrainingOptionsOut(Schema):
    month: str
    items: list[ClosingTrainingOption]


class ClosingWaiverCandidate(Schema):
    person_id: int
    name: str
    employee_no: str
    currently_waived: bool = False


class ClosingWaiverCandidatesOut(Schema):
    month: str
    items: list[ClosingWaiverCandidate]
