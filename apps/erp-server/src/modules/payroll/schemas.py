from typing import Literal

from ninja import Schema
from pydantic import Field, StrictStr, field_validator

from erp_server.business import StrictSchema


class PositionCostQuery(Schema):
    mode: Literal["current", "history"] = "current"
    month: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    search: str = Field("", max_length=128)
    position_name: str | None = Field(None, min_length=1, max_length=128)
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class PositionCostRow(Schema):
    id: int
    position_name: str
    effective_month: str
    daily_cost: str | None
    hourly_cost: str | None
    hourly_cost_display: str | None
    status: Literal["available", "missing"]
    source_reference: str


class PositionCostPage(Schema):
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
    daily_cost: StrictStr | None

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

    @field_validator("content")
    @classmethod
    def byte_limit(cls, value):
        if len(value.encode("utf-8")) > 1048576:
            raise ValueError("导入内容超过1MB")
        return value


class PositionCostImportOut(Schema):
    preview: bool
    created_count: int
    unchanged_count: int
    missing_count: int
    total_count: int
    digest: str
