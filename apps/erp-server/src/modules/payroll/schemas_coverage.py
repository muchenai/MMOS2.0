from datetime import date, datetime
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema

from .schemas_monthly_trial import CentText, MonthText

Kind = Literal["FUND", "LIABILITY"]
Key = Annotated[str, Field(min_length=1, max_length=128)]
Sha = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Round = Literal["MID_MONTH", "EARLY_MONTH", "MONTH"]


class CoverageKindIn(StrictSchema):
    kind: Kind


class CoverageQuery(CoverageKindIn):
    month: MonthText
    person_id: PositiveId | None = None
    search: str = Field(default="", max_length=100)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=50, ge=1, le=100)


class CoverageGenerateIn(CoverageKindIn):
    preview_digest: Sha


class CoverageProfileIn(CoverageKindIn):
    profile_id: PositiveId
    expected_version: PositiveId
    city: str = Field(min_length=1, max_length=80)
    account: str = Field(min_length=1, max_length=80)
    base: CentText
    personal_rate: str = Field(pattern=r"^\d{1,3}(\.\d{1,4})?$")
    employer_rate: str = Field(pattern=r"^\d{1,3}(\.\d{1,4})?$")
    # 未提供不更新；空串才表示经办人明确清空。
    note: str | None = Field(default=None, max_length=500)


class CoverageRequestIn(CoverageKindIn):
    profile_id: PositiveId
    expected_version: PositiveId
    action: Literal["ADD", "STOP", "DEFER", "BACKPAY"]
    event_on: date
    fee_month: MonthText
    reason: str = Field(min_length=1, max_length=500)


class CoverageSubmitIn(CoverageKindIn):
    task_id: PositiveId
    expected_version: PositiveId


class CoverageReceiptIn(CoverageSubmitIn):
    evidence_id: PositiveId
    success: bool
    effective_on: date | None = None
    fee_month: MonthText | None = None


class CoverageBillItemIn(StrictSchema):
    employee_no: str = Field(min_length=1, max_length=64)
    premium: CentText
    refund: CentText


class CoverageBillImportIn(CoverageKindIn):
    kind: Literal["LIABILITY"] = "LIABILITY"
    month: MonthText
    entity_id: PositiveId
    declared_premium: CentText
    declared_refund: CentText


class CoverageBillStageIn(CoverageBillImportIn):
    rows: list[CoverageBillItemIn] = Field(min_length=1, max_length=5000)


class CoverageBillConfirmIn(CoverageKindIn):
    kind: Literal["LIABILITY"] = "LIABILITY"
    bill_id: PositiveId
    expected_version: PositiveId


class CoverageExportIn(CoverageKindIn):
    month: MonthText
    entity_id: PositiveId
    round: Round | None = None


class CoverageRetryIn(CoverageKindIn):
    notice_id: PositiveId
    expected_attempts: int = Field(ge=0, le=8)
    verified_not_delivered: bool


class CoverageRuleConfigIn(CoverageKindIn):
    effective_from_month: MonthText
    version_label: str = Field(min_length=1, max_length=64)
    source_ref: str = Field(min_length=1, max_length=128)
    source_entities: dict[str, PositiveId]
    opt_in_person_ids: list[PositiveId] = Field(default_factory=list, max_length=1000)
    billing_mode: Literal["FIXED", "ITEMIZED_ACTUAL"] | None = None
    refund_mode: Literal["SAME_MONTH_ACTUAL", "NEXT_MONTH_CREDIT", "CALENDAR_PRORATA"] | None = None
    refund_starts: Literal["STOP_DAY", "DAY_AFTER_STOP"] | None = None
    cutoff_day: int | None = Field(default=None, ge=1, le=31)
    warn_before_days: int | None = Field(default=None, ge=0, le=31)
    monthly_premium: CentText | None = None
    variance_threshold: CentText | None = None
    change_columns: dict[str, str] | None = None
    bill_columns: dict[str, str] | None = None


class CoverageIncidentIn(CoverageKindIn):
    kind: Literal["LIABILITY"] = "LIABILITY"
    profile_id: PositiveId
    note: str = Field(min_length=1, max_length=500)


class CoverageIncidentOut(Schema):
    id: int
    note: str
    attachment_name: str = ""
    fingerprint: str = ""
    archive: str = "NONE"
    created_at: datetime


class CoverageResult(Schema):
    id: int
    object_id: int | None
    status: str
    version: int | None
    count: int
    fingerprint: str | None = None


class CoverageExportOut(CoverageResult):
    month: str
    entity_id: int
    round: str | None
    content: str


class CoverageIssue(Schema):
    code: str
    person_id: int | None = None
    person_name: str = ""
    employee_no: str = ""
    entity_id: int | None = None
    entity_name: str = ""
    source_id: int | None = None


class CoverageProposal(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    entity_id: int
    entity_name: str = ""
    event_on: date
    action: str
    batch_month: date
    round: str
    source: str
    pending_id: int | None


class CoveragePrecheckOut(Schema):
    day: date
    digest: str
    rows: list[CoverageProposal]
    issues: list[CoverageIssue]
    person_labels: dict[str, str] = Field(default_factory=dict)
    entity_labels: dict[str, str] = Field(default_factory=dict)


class CoveragePersonOut(Schema):
    id: int
    person_id: int
    employee_no: str = ""
    name: str = ""
    work_no: str = ""
    document_tail: str = ""
    company_name: str = ""
    department: str = ""
    position: str = ""
    location: str = ""
    employment_type: str = ""
    employment_status: str = ""
    entity_id: int
    entity_name: str
    entity_enabled: bool = True
    workflow_state: str = ""
    display_state: str = ""
    note: str | None = None
    incidents: list[CoverageIncidentOut] = Field(default_factory=list)
    state: str
    version: int
    created_at: datetime
    city: str
    account_tail: str
    base: str | None
    personal_rate: str | None
    employer_rate: str | None
    start_month: date | None
    stop_month: date | None
    effective_on: date | None


class CoverageEvidenceOut(Schema):
    id: int
    version: int
    archive: str
    outcome: str
    fingerprint: str


class CoverageTaskOut(Schema):
    id: int
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    entity_id: int
    entity_name: str = ""
    action: str
    status: str
    round: str
    event_on: date
    fee_month: date | None
    effective_on: date | None
    source: str
    version: int
    receipts: list[CoverageEvidenceOut]


class CoverageBillLineOut(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    premium: str
    refund: str


class CoverageBillOut(Schema):
    id: int
    entity_id: int
    entity_name: str = ""
    version: int
    status: str
    source: str
    fingerprint: str
    lines: list[CoverageBillLineOut]


class CoverageFundLine(Schema):
    person_id: int
    person_name: str = ""
    employee_no: str = ""
    entity_id: int
    entity_name: str = ""
    personal: str
    employer: str
    source_id: int
    type: str


class CoveragePersonOptionOut(Schema):
    person_id: int
    name: str
    employee_no: str


class CoveragePersonOptionsOut(Schema):
    items: list[CoveragePersonOptionOut]


class CoverageEntityOut(Schema):
    id: int
    name: str


class CoverageNoticeOut(Schema):
    id: int
    day: date
    code: str
    count: int
    status: str
    attempts: int
    error: str


class CoverageWorkspaceOut(Schema):
    version: str | None
    profiles: list[CoveragePersonOut]
    tasks: list[CoverageTaskOut]
    bills: list[CoverageBillOut]
    alerts: list[CoverageIssue]
    fund_ledger: list[CoverageFundLine]
    notices: list[CoverageNoticeOut]
    entities: list[CoverageEntityOut]
    count: int
    rule_config: dict | None = None
    all_entities: list[CoverageEntityOut] = Field(default_factory=list)
    companies: list[CoverageEntityOut] = Field(default_factory=list)
