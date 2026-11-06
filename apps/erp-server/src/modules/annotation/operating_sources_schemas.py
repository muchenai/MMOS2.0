from datetime import date
from decimal import Decimal
from typing import Literal

from ninja import Schema
from pydantic import Field

from .operating_amount_schemas import OperatingAmountPermissions


class ExternalRateInput(Schema):
    person_type: str
    work_stage: Literal["TRIAL", "PRODUCTION"] = "PRODUCTION"
    pricing_method: str
    effective_from: date
    unit_rate: str
    version: int | None = None


class ExternalRateOut(Schema):
    id: int
    project_id: int
    person_type: str
    work_stage: Literal["TRIAL", "PRODUCTION"]
    pricing_method: str
    effective_from: date
    unit_rate: Decimal
    version: int


class MonthDaysInput(Schema):
    month: date
    required_days: str
    version: int | None = None


class MonthDaysOut(Schema):
    id: int
    project_id: int
    month: date
    required_days: Decimal
    version: int


class OperatingApprovedQuote(Schema):
    id: int
    pricing_method: str
    unit_price: Decimal | None


class OperatingPersonTypeOption(Schema):
    value: str
    label: str
    enabled: bool


class OperatingSourcesOut(Schema):
    amount_permissions: OperatingAmountPermissions = Field(
        default_factory=OperatingAmountPermissions
    )
    project_code: str
    project_name: str
    pricing_method: str | None = None
    can_manage: bool
    can_manage_external_rates: bool = False
    can_manage_month_days: bool = False
    approved_quote: OperatingApprovedQuote | None
    person_types: list[str]
    person_type_options: list[OperatingPersonTypeOption] = Field(default_factory=list)
    pricing_methods: list[str]
    work_stages: list[str]
    rates: list[ExternalRateOut]
    monthly_days: list[MonthDaysOut]
    logical_source_id: str | None
    source_version: int | None
    present_columns: list[str]


class OperatingSourceOption(Schema):
    id: int
    label: str


class OperatingSourceOptionsOut(Schema):
    projects: list[OperatingSourceOption]
    companies: list[OperatingSourceOption]
    person_types: list[str]
    person_type_options: list[OperatingPersonTypeOption] = Field(default_factory=list)
    pricing_methods: list[str]
    work_stages: list[str]
