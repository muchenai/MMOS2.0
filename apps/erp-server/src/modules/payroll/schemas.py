import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field, StrictStr, ValidationInfo, field_validator, model_validator

from erp_server.business import StrictSchema
from modules.iam.types import FinanceFieldAccessMap


class PositionCostQuery(StrictSchema):
    mode: Literal["current", "history"] = "current"
    month: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    search: str = Field("", max_length=128)
    position_name: str | None = Field(None, min_length=1, max_length=128)
    position_id: int | None = Field(None, gt=0, lt=2**63)
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class CostGradeRate(Schema):
    label: str
    daily_rate: str | None
    hourly_rate: str | None
    effective_month: str | None
    version: str


class CostGradeRates(Schema):
    month: str
    can_edit: bool
    items: list[CostGradeRate]


class CostGradeRateUpdate(StrictSchema):
    month: StrictStr = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    daily_rate: StrictStr = Field(pattern=r"^[0-9]{1,10}(\.[0-9]{1,2})?$")
    expected_version: StrictStr = Field(min_length=1, max_length=32)


class PositionCostRow(Schema):
    field_access: FinanceFieldAccessMap
    id: int
    position_name: str | None
    effective_month: str | None
    daily_cost: str | None
    hourly_cost: str | None
    hourly_cost_display: str | None
    status: Literal["available", "missing"] | None
    source_reference: str | None
    position_id: int | None = None
    version: int = 1
    is_carried: bool | None = False
    change_kind: str | None = "LEGACY"
    restores_id: int | None = None


class PositionCostPage(Schema):
    field_access: FinanceFieldAccessMap
    items: list[PositionCostRow]
    total: int
    offset: int
    limit: int
    month: str | None
    mode: str


class PositionCostCreate(StrictSchema):
    model_config = {"extra": "forbid", "str_strip_whitespace": False}
    position_name: StrictStr = Field(min_length=1, max_length=128)
    effective_month: StrictStr
    daily_cost: StrictStr

    @field_validator("daily_cost")
    @classmethod
    def nonempty_cost(cls, value):
        if value is not None and not value.strip():
            raise ValueError("日成本不可为空字符串")
        return value


class PositionCostImport(StrictSchema):
    model_config = {"str_strip_whitespace": False}

    content: StrictStr = Field(max_length=1048576)
    apply: bool = False
    preview_digest: StrictStr | None = None
    archive_id: UUID | None = None

    @field_validator("content")
    @classmethod
    def byte_limit(cls, value):
        if len(value.encode("utf-8")) > 1048576:
            raise ValueError("导入内容超过1MB")
        return value


class PositionCostImportOut(Schema):
    field_access: FinanceFieldAccessMap
    preview: bool
    created_count: int
    unchanged_count: int
    missing_count: int
    total_count: int
    digest: str
    archive_id: UUID | None = None
    original_file_id: int | None = None
    submitted_file_id: int | None = None


class PositionCostImportFileOut(Schema):
    field_access: FinanceFieldAccessMap
    archive_id: UUID
    original_file_id: int | None
    original_name: str | None


class PositionCostImportArchiveQuery(StrictSchema):
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class PositionCostImportArchiveRow(Schema):
    field_access: FinanceFieldAccessMap
    id: UUID
    original_name: str | None
    created_at: str
    actor_name: str | None
    original_file_id: int | None
    submitted_file_id: int | None


class PositionCostImportArchivePage(Schema):
    field_access: FinanceFieldAccessMap
    items: list[PositionCostImportArchiveRow]
    total: int
    offset: int
    limit: int


class PositionCostCommand(StrictSchema):
    position_id: int = Field(strict=True, gt=0, lt=2**63)
    operation: Literal["CREATE", "UPDATE", "DELETE"]
    month: StrictStr
    mode: Literal["FORWARD", "MONTH_ONLY"] | None = None
    daily_cost: StrictStr | None = None
    expected_version: int = Field(strict=True, ge=0, lt=2**31)

    @field_validator("month")
    @classmethod
    def valid_month(cls, value):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
            raise ValueError("月份必须为 YYYY-MM")
        date.fromisoformat(value + "-01")
        return value

    @field_validator("daily_cost")
    @classmethod
    def valid_cost(cls, value):
        if value is None:
            return None
        if len(value) > 32:
            raise ValueError("金额超出存储范围")
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("金额无效") from exc
        if (
            not amount.is_finite()
            or amount < 0
            or amount >= Decimal("1e16")
            or amount.as_tuple().exponent < -2
        ):
            raise ValueError("金额超出存储范围或精度")
        return format(amount, ".2f")

    @model_validator(mode="after")
    def valid_operation(self, info: ValidationInfo):
        if self.operation == "DELETE":
            if self.mode is not None or self.daily_cost is not None or self.expected_version == 0:
                raise ValueError("删除只接受记录版本")
        elif (
            self.mode is None
            or self.daily_cost is None
            and not (info.context or {}).get("historical_import")
        ):
            raise ValueError("新增和修改必须填写日成本与模式")
        if self.operation == "CREATE" and self.expected_version != 0:
            raise ValueError("新增版本必须为零")
        if self.operation == "UPDATE" and self.expected_version == 0:
            raise ValueError("修改需要现有版本")
        return self


class PositionCostEnvelopeCommand(StrictSchema):
    position_id: int = Field(strict=True, gt=0, lt=2**63)
    operation: Literal["CREATE", "UPDATE", "DELETE"]
    month: StrictStr = Field(max_length=32)
    mode: StrictStr | None = Field(None, max_length=32)
    daily_cost: StrictStr | None = Field(None, max_length=64)
    expected_version: int = Field(strict=True)


class PositionCostBatchPreview(StrictSchema):
    commands: list[PositionCostEnvelopeCommand] = Field(min_length=1, max_length=300)


class PositionCostBatchApply(PositionCostBatchPreview):
    preview_digest: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: UUID


class PositionCostInterval(Schema):
    field_access: FinanceFieldAccessMap
    start: str | None
    end: str | None


class PositionCostSnapshot(Schema):
    field_access: FinanceFieldAccessMap
    id: int | None
    month: str | None
    daily_cost: str | None
    version: int
    change_kind: str | None
    change_reference: str | None
    restores_id: int | None
    deleted_at: str | None
    position_name: str | None
    source_reference: str | None
    restores_month: str | None = None


class PositionCostImpact(Schema):
    field_access: FinanceFieldAccessMap
    affected_project_count: int | None
    saved_report_count: int | None
    unsubmitted_week_count: int | None
    blocked_source_count: int | None


class PositionCostGroupPreview(Schema):
    field_access: FinanceFieldAccessMap
    position_id: int | None
    before_version: str
    before: list[PositionCostSnapshot]
    after: list[PositionCostSnapshot]
    intervals: list[PositionCostInterval]
    error: str | None
    impact: PositionCostImpact | None = None


class PositionCostPreviewCommand(Schema):
    field_access: FinanceFieldAccessMap
    position_id: int | None
    operation: Literal["CREATE", "UPDATE", "DELETE"]
    month: str | None
    mode: str | None
    daily_cost: str | None
    expected_version: int


class PositionCostBatchPreviewOut(Schema):
    field_access: FinanceFieldAccessMap
    digest: str
    commands: list[PositionCostPreviewCommand]
    groups: list[PositionCostGroupPreview]


class PositionCostGroupResult(Schema):
    position_id: int
    status: Literal["APPLIED", "FAILED"]
    change_id: str | None = None
    error: str | None = None
    recalculation_status: str | None = None


class PositionCostBatchResult(Schema):
    groups: list[PositionCostGroupResult]


class PositionCostOptionsQuery(StrictSchema):
    search: str = Field("", max_length=128)
    position_id: int | None = Field(None, gt=0, lt=2**63)
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class PositionCostOption(Schema):
    field_access: FinanceFieldAccessMap
    id: int
    position_code: str | None
    position_name: str | None
    company_id: int
    company_name: str | None
    status: str | None


class PositionCostOptionsOut(Schema):
    field_access: FinanceFieldAccessMap
    items: list[PositionCostOption]
    total: int
    offset: int
    limit: int


class PositionCostSummaryQuery(StrictSchema):
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class PositionCostSummaryRow(Schema):
    field_access: FinanceFieldAccessMap
    position_name: str | None
    month: str | None
    daily_cost: str | None
    hourly_cost: str | None


class PositionCostSummaryOut(Schema):
    field_access: FinanceFieldAccessMap
    items: list[PositionCostSummaryRow]
    total: int
    offset: int
    limit: int


class PositionCostChangesQuery(PositionCostSummaryQuery):
    position_id: int | None = Field(None, gt=0, lt=2**63)


class PositionCostRecordedCommand(Schema):
    field_access: FinanceFieldAccessMap
    position_id: int | None
    operation: Literal["CREATE", "UPDATE", "DELETE"]
    month: str | None
    mode: Literal["FORWARD", "MONTH_ONLY"] | None
    daily_cost: str | None
    expected_version: int


class PositionCostChangeRow(Schema):
    field_access: FinanceFieldAccessMap
    change_id: str
    position_id: int | None
    company_id: int
    actor_id: int | None
    actor_name: str | None
    commands: list[PositionCostRecordedCommand]
    before: list[PositionCostSnapshot]
    after: list[PositionCostSnapshot]
    intervals: list[PositionCostInterval]
    before_version: str
    after_version: str
    recalculation_status: str
    recalculation_generation: int
    recalculation_summary: dict[str, int]
    recalculation_error_code: str
    created_at: str


class PositionCostChangesOut(Schema):
    field_access: FinanceFieldAccessMap
    items: list[PositionCostChangeRow]
    total: int
    offset: int
    limit: int


class PositionCostRetryOut(Schema):
    change_id: str
    status: str
    generation: int
