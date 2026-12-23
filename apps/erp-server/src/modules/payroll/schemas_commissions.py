"""项目提成确认台契约；金额/比例用十进制文本，禁止传入伪造利润或税后产值。"""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

from .schemas_monthly_trial import MonthText

Number = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,13})(\.[0-9]{1,8})?$", max_length=24)]
SignedNumber = Annotated[
    str, Field(pattern=r"^-?(0|[1-9][0-9]{0,13})(\.[0-9]{1,8})?$", max_length=25)
]
Basis = Annotated[NonEmpty, Field(max_length=240)]
Sha = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Role = Literal["PM", "PA", "QA", "QC"]
CommissionPurpose = Literal["PROJECT", "PERFORMANCE_COMPLETION"]


class CommissionCostUpload(StrictSchema):
    idempotency_key: UUID
    sha256: Sha
    content_base64: Annotated[str, Field(min_length=4, max_length=1_400_000)]


class CommissionCostReceipt(Schema):
    audit_id: int
    month: MonthText
    sha256: str
    row_count: int


class CommissionOpening(StrictSchema):
    person_id: PositiveId
    balance: Number
    basis: Basis


class CommissionShare(StrictSchema):
    person_id: PositiveId
    percent: Number


class CommissionSplit(StrictSchema):
    project_id: PositiveId
    role: Role
    shares: list[CommissionShare] = Field(min_length=1, max_length=100)
    basis: Basis


class CommissionTeaching(StrictSchema):
    manager_id: PositiveId
    learner_income: Number
    learner_profit: SignedNumber
    # 财务核定金额：以独立带教档复核，与本人亏损绝不合并。
    amount: Number
    basis: Basis


class CommissionAward(StrictSchema):
    manager_id: PositiveId
    learner_id: PositiveId
    review_date: date
    passed_and_employed: Literal[True]
    basis: Basis


class CommissionQualityException(StrictSchema):
    project_id: PositiveId
    person_id: PositiveId
    approval_ref: Basis


class CommissionAssessment(StrictSchema):
    person_id: PositiveId | None = None
    employee_no: Annotated[str, Field(max_length=64)] | None = None
    no_project_commission: bool = False
    kind: Literal["MANAGER", "STAFF", "NOT_APPLICABLE", "PROJECT_ONLY"]
    leverage: Number | None = None
    base_score: Number | None = None
    evidence_score: Number | None = None
    # 专员/主管模板：绩效基数 × 考核系数必须与导入金额一致。
    base_amount: Number | None = None
    factor: Number | None = None
    amount: Number | None = None
    basis: Basis


class CommissionInputs(StrictSchema):
    cost_evidence_sha256: Sha | None = None
    openings: list[CommissionOpening] = Field(default_factory=list, max_length=2000)
    splits: list[CommissionSplit] = Field(default_factory=list, max_length=2000)
    teaching: list[CommissionTeaching] = Field(default_factory=list, max_length=2000)
    awards: list[CommissionAward] = Field(default_factory=list, max_length=2000)
    quality_exceptions: list[CommissionQualityException] = Field(
        default_factory=list, max_length=2000
    )
    assessments: list[CommissionAssessment] = Field(default_factory=list, max_length=10000)


class CommissionTrialIn(StrictSchema):
    purpose: CommissionPurpose = "PROJECT"
    expected_version: int = Field(ge=0)
    idempotency_key: UUID
    inputs: CommissionInputs = Field(default_factory=CommissionInputs)


class CommissionConfirmIn(StrictSchema):
    purpose: CommissionPurpose = "PROJECT"
    expected_version: int = Field(gt=0)
    idempotency_key: UUID


class CommissionLineOut(Schema):
    line: str
    source: str
    subject: str
    source_label: str = ""
    line_label: str = ""
    subject_label: str = ""
    project_id: int
    project_name: str
    parent_id: int
    parent_name: str
    day: str
    period_start: str | None
    period_end: str | None
    tax_basis: str
    face: str
    income: str | None
    costs: dict[str, str | None]
    profit: str | None
    margin: str | None
    sources: list[str]
    source_labels: list[str] = Field(default_factory=list)
    issues: list[str]


class CommissionProjectOut(Schema):
    project_id: int
    name: str
    parent_id: int
    parent_name: str
    income: str | None
    profit: str | None
    margin: str | None


class CommissionTotalOut(Schema):
    parent_id: int
    name: str
    income: str | None
    profit: str | None


class CommissionLossOut(Schema):
    person_id: int
    employee_no: str = ""
    name: str = ""
    opening: str | None
    profit: str
    offset: str | None
    closing: str | None
    rate: str
    mpr: str | None
    commission: str | None
    basis: str
    basis_label: str = ""


class CommissionResultOut(Schema):
    person_id: int
    employee_no: str
    name: str
    components: dict[str, str]
    salary_columns: dict[str, str]
    manager_sample: str | None
    guarantee: str | None
    basis: list[str]
    basis_labels: list[str] = Field(default_factory=list)


class CommissionAllocationOut(Schema):
    source: str
    line: str
    source_label: str = ""
    line_label: str = ""
    role: str
    project_id: int | None
    person_id: int
    employee_no: str = ""
    name: str = ""
    amount: str
    basis: str


class CommissionBatchOut(Schema):
    month: MonthText
    status: Literal["PENDING", "REVIEW", "CONFIRMED"]
    version: int
    revision_id: int | None
    project_version: int | None = None  # 冻结的项目过账版。之后的 V 号只用于绩效补充。
    period_start: str
    period_end_exclusive: str
    fingerprint: str
    inputs: CommissionInputs
    lines: list[CommissionLineOut]
    projects: list[CommissionProjectOut]
    parents: list[CommissionTotalOut]
    losses: list[CommissionLossOut]
    allocations: list[CommissionAllocationOut]
    results: list[CommissionResultOut]
    issues: list[str]
    issue_labels: list[str] = Field(default_factory=list)
    can_confirm: bool


class CommissionExportOut(Schema):
    filename: str
    csv_content: str
    sha256: str


class CommissionPersonOptionOut(Schema):
    person_id: int
    name: str
    employee_no: str


class CommissionPersonOptionsOut(Schema):
    items: list[CommissionPersonOptionOut]


class CommissionAssessmentsParseOut(Schema):
    rows: list[CommissionAssessment]
