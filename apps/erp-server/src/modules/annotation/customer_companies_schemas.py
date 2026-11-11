from datetime import datetime
from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field, StringConstraints, field_validator

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from modules.iam.finance_schemas import FinanceFieldAccessMap


class CustomerCompanyCreate(StrictSchema):
    customer_id: PositiveId
    short_name: NonEmpty = Field(max_length=200)
    full_name: NonEmpty = Field(max_length=200)
    taxpayer_id: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(
        min_length=1, max_length=64
    )
    invoice_project_name: str = Field(default="", max_length=200)
    tax_classification_code: str = Field(default="", max_length=64)
    payment_terms_days: int | None = Field(default=None, strict=True, ge=0, le=2147483647)
    idempotency_key: NonEmpty | None = Field(default=None, max_length=128)

    @field_validator("taxpayer_id")
    @classmethod
    def nonempty_taxpayer(cls, value):
        if not value.strip():
            raise ValueError("纳税人识别号不能为空")
        return value


class CustomerCompanyUpdate(StrictSchema):
    version: int = Field(strict=True, ge=1)
    customer_id: PositiveId | None = None
    short_name: NonEmpty | None = Field(default=None, max_length=200)
    full_name: NonEmpty | None = Field(default=None, max_length=200)
    taxpayer_id: Annotated[str, StringConstraints(strip_whitespace=False)] | None = Field(
        default=None, min_length=1, max_length=64
    )
    invoice_project_name: str | None = Field(default=None, max_length=200)
    tax_classification_code: str | None = Field(default=None, max_length=64)
    payment_terms_days: int | None = Field(default=None, strict=True, ge=0, le=2147483647)
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class CustomerCompanyVersion(StrictSchema):
    version: int = Field(strict=True, ge=1)


class CustomerCompanyBasic(Schema):
    company_id: int
    company_code: str
    customer_id: int
    customer_code: str
    customer_name: str
    short_name: str
    full_name: str
    status: str


class CustomerCompanyOut(Schema):
    sync_status: str = "COMPLETE"
    sync_error: str = ""
    can_retry_sync: bool = False
    company_id: int
    company_code: str | None = None
    customer_id: int
    customer_code: str | None = None
    customer_name: str | None = None
    short_name: str | None = None
    full_name: str | None = None
    taxpayer_id: str | None = None
    invoice_project_name: str | None = None
    tax_classification_code: str | None = None
    payment_terms_days: int | None = None
    status: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime
    field_access: FinanceFieldAccessMap
    warnings: list[str] = Field(default_factory=list)


class CustomerCompanyPage(Schema):
    count: int
    items: list[CustomerCompanyOut]


class CustomerCompanyOptions(Schema):
    count: int
    items: list[CustomerCompanyBasic]


class CustomerCompanyDeleteOut(Schema):
    company_id: int
    deleted: bool
