from datetime import date, datetime
from typing import Literal
from uuid import UUID

from ninja import Schema
from pydantic import Field

from .candidate_sample_schemas import LocalContractExecution, LocalRegistrationOption


class HistoricalContractInput(Schema):
    person_id: int = Field(gt=0)
    request_key: UUID
    contract_type: str = Field(default="", max_length=100)
    contract_number: str = Field(default="", max_length=128)
    contract_form: str = Field(default="", max_length=100)
    affiliation: str = Field(default="", max_length=200)
    term_type: Literal["fixed", "open_ended"] | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    signed_at: datetime | None = None
    company_id: int | None = None
    contract_category: (
        Literal["MAIN", "AUXILIARY", "TERMINATION", "SPECIAL_CONFIRMATION"] | None
    ) = None
    replaces_contract_id: int | None = None
    terminates_contract_id: int | None = None
    pending_review: bool = False
    pending_review_reason: str = Field(default="", max_length=300)
    reason: str = Field(min_length=1, max_length=200)


class HistoricalContractUpdateInput(Schema):
    expected_revision: int = Field(ge=0)
    contract_type: str = Field(max_length=100)
    contract_number: str = Field(max_length=128)
    contract_form: str = Field(max_length=100)
    affiliation: str = Field(max_length=200)
    term_type: Literal["fixed", "open_ended"] | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    signed_at: datetime | None = None
    termination_effective_on: date | None = None
    company_id: int | None = None
    contract_category: (
        Literal["MAIN", "AUXILIARY", "TERMINATION", "SPECIAL_CONFIRMATION"] | None
    ) = None
    replaces_contract_id: int | None = None
    terminates_contract_id: int | None = None
    pending_review: bool | None = None
    pending_review_reason: str | None = Field(default=None, max_length=300)
    reason: str = Field(min_length=1, max_length=200)


class HistoricalContractStateInput(Schema):
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=200)


class HistoricalContractExportInput(Schema):
    contract_ids: list[int] = Field(min_length=1, max_length=30)


class HistoricalContractRow(Schema):
    id: int
    person_name: str
    employee_no: str | None
    contract_number: str | None
    contract_type: str
    contract_form: str
    affiliation: str
    company_id: int | None = None
    company_name: str = ""
    contract_category: str = ""
    replaces_contract_id: int | None = None
    terminates_contract_id: int | None = None
    pending_review: bool = False
    pending_review_reason: str = ""
    signed_at: datetime | None
    execution: LocalContractExecution
    contractual_ends_on: date | None = None
    provider_managed: bool = False
    has_original: bool
    can_view_original: bool
    can_download_original: bool
    revision: int = 0
    can_edit: bool = False
    can_replace_original: bool = False
    deleted: bool = False
    can_restore: bool = False


class HistoricalContractPage(Schema):
    items: list[HistoricalContractRow]
    count: int
    can_add: bool
    contract_types: list[str] = Field(default_factory=list)


class HistoricalContractCreated(Schema):
    id: int


class HistoricalContractPersonOption(LocalRegistrationOption):
    pass


class HistoricalFieldChange(Schema):
    field: str
    before: str | None
    after: str | None


class HistoricalContractChange(Schema):
    id: int
    actor_id: int | None
    actor_name: str | None = None
    created_at: datetime
    revision: int | None
    reason: str
    changes: list[HistoricalFieldChange]


class HistoricalContractChangePage(Schema):
    items: list[HistoricalContractChange]
    count: int
