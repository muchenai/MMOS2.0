from datetime import date
from decimal import Decimal

from ninja import Schema


class ExternalRateInput(Schema):
    person_type: str
    pricing_method: str
    effective_from: date
    unit_rate: str
    version: int | None = None


class ExternalRateOut(Schema):
    id: int
    project_id: int
    person_type: str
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


class OperatingSourcesOut(Schema):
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
    pricing_methods: list[str]
