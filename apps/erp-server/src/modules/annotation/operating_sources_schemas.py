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


class SourceMappingInput(Schema):
    logical_source_id: str
    source_version: int
    quantity_unit: str = ""
    qc_passed_field: str = ""
    external_person_type_field: str = ""
    calendar_company_id: int | None = None
    version: int | None = None


class SourceMappingOut(SourceMappingInput):
    id: int
    project_id: int


class OperatingSourcesOut(Schema):
    rates: list[ExternalRateOut]
    monthly_days: list[MonthDaysOut]
    mapping: SourceMappingOut | None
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
    normalized_quantity_fields: list[str]
    quantity_units: list[str]
    raw_quantity_fields: list[str]
    external_type_fields: list[str]
