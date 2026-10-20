"""Public HTTP allowlists; worker provenance and receipts are never serialized."""

from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field, StrictInt, StringConstraints, field_validator

from erp_server.business import StrictSchema
from modules.hr.schemas import PersonnelDirectoryEntry

Profile = Literal["login", "hr"]
LinkState = Literal["UNLINKED", "LINKED", "REVIEW_REQUIRED", "CONFIG_UNAVAILABLE"]
PositiveStrictId = Annotated[StrictInt, Field(gt=0)]
RequestKey = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=False, min_length=1, max_length=128, pattern=r"^\S+$"
    ),
]


class PersonLinkPageQuery(StrictSchema):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class PersonLinkPeopleQuery(PersonLinkPageQuery):
    q: str = Field(default="", max_length=128)
    login_state: LinkState | Literal[""] = ""
    hr_state: LinkState | Literal[""] = ""


class PersonLinkPreviewInput(StrictSchema):
    person_ids: list[PositiveStrictId] = Field(min_length=1, max_length=100)
    profiles: list[Profile] = Field(min_length=1, max_length=2)
    idempotency_key: RequestKey

    @field_validator("person_ids", "profiles")
    @classmethod
    def unique_selection(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Selection must be unique")
        return values


class PersonLinkConfirmInput(StrictSchema):
    version: PositiveStrictId
    item_ids: list[PositiveStrictId] = Field(min_length=1, max_length=100)
    idempotency_key: RequestKey

    @field_validator("item_ids")
    @classmethod
    def unique_selection(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Selection must be unique")
        return values


class PersonLinkTechnicalOut(Schema):
    mapping_id: int
    app_id: str
    open_id: str
    user_id: str | None
    union_id: str | None
    version: int


class PersonLinkStateOut(Schema):
    state: LinkState
    verified_at: str | None
    reason: str
    technical: PersonLinkTechnicalOut | None = None


class PersonLinkProfilesOut(Schema):
    login: PersonLinkStateOut
    hr: PersonLinkStateOut


class PersonLinkPersonOut(Schema):
    person: PersonnelDirectoryEntry
    person_id: int
    name: str
    employee_no: str | None
    company_id: int | None
    links: PersonLinkProfilesOut
    login_access: Literal["NOT_PROVISIONED", "ENABLED", "DISABLED", "CONFLICT", "RESTRICTED"]
    can_preview: bool
    can_confirm: bool


class PersonLinkPeopleOut(Schema):
    count: int
    items: list[PersonLinkPersonOut]


class PersonLinkBatchOut(Schema):
    id: int
    company_id: int
    profiles: list[Profile]
    status: Literal[
        "READING", "READY", "CONFIRMED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "EXPIRED"
    ]
    version: int
    expires_at: str
    error_code: str
    count: int
    selected_item_ids: list[int]


class PersonLinkCandidateTechnicalOut(Schema):
    user_id: str
    open_id: str
    union_id: str | None = None
    app_id: str
    tenant_key: str


class PersonLinkCandidateOut(Schema):
    name: str
    employee_no: str
    department_labels: list[str]
    status: Literal["ACTIVE", "INACTIVE"]
    technical: PersonLinkCandidateTechnicalOut | None = None


class PersonLinkProfileResultOut(Schema):
    classification: Literal["READY", "UNCHANGED", "BLOCKED"]
    error_code: str
    candidate: PersonLinkCandidateOut | None = None
    checked_at: str | None = None
    retryable: bool = False


class PersonLinkItemOut(Schema):
    id: int
    person_id: int
    classification: Literal["READY", "UNCHANGED", "BLOCKED"]
    error_code: str
    profiles: dict[Profile, PersonLinkProfileResultOut]
    execution_status: Literal["PENDING", "RUNNING", "APPLIED", "UNCHANGED", "FAILED"]
    checked_at: str | None
    display_refresh_status: Literal["NOT_REQUESTED", "PENDING", "SUCCEEDED", "FAILED"]


class PersonLinkItemsOut(Schema):
    count: int
    items: list[PersonLinkItemOut]


class PersonLinkHistorySummaryOut(Schema):
    batch: int
    item: int
    person: int
    profile: list[Profile]
    config: list[int]
    version: int
    result: str
    error_code: str


class PersonLinkHistoryItemOut(Schema):
    id: int
    action: str
    summary: PersonLinkHistorySummaryOut
    created_at: str


class PersonLinkHistoryOut(Schema):
    count: int
    items: list[PersonLinkHistoryItemOut]
