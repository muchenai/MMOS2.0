"""Bounded, explicit historical intake contract; never accepts payroll data."""

from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field, StrictBool, StringConstraints, field_validator, model_validator

from erp_server.business import StrictSchema

ImportId = Annotated[int, Field(strict=True, gt=0)]
RowKey = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=80)]


class ImportSafeSchema(StrictSchema):
    @field_validator("*", mode="before")
    @classmethod
    def serializable_text(cls, value):
        # Reject characters PostgreSQL text/JSONB and UTF-8 cannot represent before
        # normalization, SQL binding, signing or fingerprint generation can see them.
        if isinstance(value, str) and any(
            char == "\x00" or 0xD800 <= ord(char) <= 0xDFFF for char in value
        ):
            raise ValueError("文本包含无法存储的字符")
        return value


class HistoricalProjectImportRow(ImportSafeSchema):
    row_key: RowKey
    project_code: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=False, max_length=64)
    ]
    project_name: Annotated[str, StringConstraints(strict=True, max_length=200)]
    pm_id: ImportId | None
    source_url: Annotated[str, StringConstraints(strict=True, max_length=2000)]
    source_label: Annotated[str, StringConstraints(strict=True, max_length=200)]
    hold_reason: Annotated[str, StringConstraints(strict=True, max_length=1000)]
    selected: StrictBool


class HistoricalProjectImportPreviewInput(ImportSafeSchema):
    customer_id: ImportId
    rows: Annotated[list[HistoricalProjectImportRow], Field(min_length=1, max_length=500)]

    @model_validator(mode="after")
    def unique_rows(self):
        if len({row.row_key for row in self.rows}) != len(self.rows):
            raise ValueError("row_key必须唯一")
        return self


class HistoricalProjectImportPreviewRow(HistoricalProjectImportRow):
    pm_label: str
    issues: list[str]


class HistoricalProjectImportPreviewOut(Schema):
    rows: list[HistoricalProjectImportPreviewRow]
    ready_count: int
    blocked_count: int
    selected_count: int
    confirmation_token: str | None


class HistoricalProjectImportCapabilities(Schema):
    allowed: bool


class HistoricalProjectImportConfirmInput(ImportSafeSchema):
    confirmation_token: Annotated[str, StringConstraints(min_length=1, max_length=2000000)]
    idempotency_key: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128)]


class HistoricalProjectImportItem(Schema):
    row_key: str
    project_id: int
    project_code: str


class HistoricalProjectImportConfirmOut(Schema):
    created_count: int
    items: list[HistoricalProjectImportItem]
    replayed: bool


class HistoricalProjectImportMetadata(ImportSafeSchema):
    batch_id: ImportId
    row_key: RowKey
    source_url: Annotated[str, StringConstraints(max_length=2000)]
    source_label: Annotated[str, StringConstraints(max_length=200)]
    original_project_code: Annotated[str, StringConstraints(min_length=1, max_length=64)]


ProjectOriginValue = Literal["NATIVE", "HISTORICAL_IMPORT"]
