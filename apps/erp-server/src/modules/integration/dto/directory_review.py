from datetime import date, datetime
from typing import Literal

from pydantic import Field, StrictInt

from erp_server.business import NonEmpty, StrictSchema


class DepartmentPreview(StrictSchema):
    external_id: str
    name: str
    parent_external_id: str
    classification: str
    organization_id: int | None
    decision: str


class UserPreview(StrictSchema):
    open_id: str
    employee_no: str
    name: str
    status: str
    department_ids: list[str]
    job_title: str
    classification: str
    person_id: int | None
    decision: str
    chosen_department_id: str | None
    chosen_position_id: int | None
    chosen_position_name: str | None


class DirectoryBatchOut(StrictSchema):
    id: int
    status: str
    mode: str
    tenant_key: str
    requested_by_id: int | None
    confirmed_by_id: int | None
    confirmed_at: datetime | None
    error_code: str
    created_at: datetime
    scope: dict
    summary: dict[str, int]
    account_sync: dict | None = None
    departments: list[DepartmentPreview]
    items: list[UserPreview]
    schema_version: int = 1
    config_id: int | None = None
    direction: str | None = None
    version: int = 1
    read_only: bool = True
    restricted: bool = False
    config_version: int | None = None
    preview_digest: str = ""


class DirectoryPreviewInput(StrictSchema):
    config_id: int = Field(gt=0)
    config_version: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")


class SyncPageQuery(StrictSchema):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    q: str = Field(default="", max_length=128)


class SyncBatchQuery(SyncPageQuery):
    status: (
        Literal[
            "PENDING",
            "READING",
            "PREVIEW",
            "CONFIRMED",
            "RUNNING",
            "SUCCEEDED",
            "PARTIAL_FAILED",
            "FAILED",
            "CANCELLED",
        ]
        | None
    ) = None
    created_from: date | None = None
    created_to: date | None = None


class SyncQuery(SyncPageQuery):
    status: (
        Literal[
            "PENDING",
            "CONFLICT",
            "READY",
            "SKIPPED",
            "PROCESSING",
            "SUCCEEDED",
            "FAILED",
            "UNKNOWN_RESULT",
        ]
        | None
    ) = None
    entity_kind: Literal["PERSON", "DEPARTMENT", "POSITION"] | None = None


class DirectoryItemValues(StrictSchema):
    name: str | None = None
    employee_no: str | None = None
    department_id: int | None = None
    position_id: int | None = None
    parent_id: int | None = None


class DirectoryItemDisplayValues(StrictSchema):
    department_name: str | None = None
    position_name: str | None = None
    parent_name: str | None = None


class SyncItemOut(StrictSchema):
    id: int
    batch_id: int
    entity_kind: str
    item_key: str
    target_id: int | None
    target_name: str | None
    employee_no: str | None
    external_id: str
    action: str
    status: str
    version: int
    expected_version: int | None
    attempt_count: int
    error_code: str
    created_at: datetime
    updated_at: datetime
    classification: str = ""
    decision: str = ""
    decided_by_id: int | None = None
    decided_at: datetime | None = None
    before_values: DirectoryItemValues | None = None
    proposed_values: DirectoryItemValues | None = None
    before_display: DirectoryItemDisplayValues | None = None
    proposed_display: DirectoryItemDisplayValues | None = None


class DirectoryEvidenceInput(StrictSchema):
    expected_version: int = Field(gt=0)
    preview_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class DirectoryItemDecisionInput(DirectoryEvidenceInput):
    item_version: int = Field(gt=0)
    decision: Literal["APPLY", "KEEP", "SKIP"]


class DirectoryDecisionOut(StrictSchema):
    batch_id: int
    version: int
    preview_digest: str
    item: SyncItemOut


class DirectoryPreflightOut(StrictSchema):
    batch_id: int
    version: int
    preview_digest: str
    preparation_passed: bool
    execution_enabled: bool = False
    can_confirm: bool = False
    blocked_reasons: list[str]


class DirectoryConfirmInput(StrictSchema):
    expected_version: StrictInt = Field(gt=0)
    preview_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: NonEmpty = Field(max_length=128, pattern=r"^\S+$")


class DirectoryCancelInput(StrictSchema):
    expected_version: StrictInt = Field(gt=0)


class SyncItemPage(StrictSchema):
    items: list[SyncItemOut]
    total: int


class MappingInput(StrictSchema):
    config_version: int = Field(gt=0)
    expected_version: int | None = Field(default=None, gt=0)
    target_version: int = Field(ge=0)


class PersonMappingInput(MappingInput):
    # Compatibility no-op: version is the owning batch's stored confirmed version.
    preview_item_id: StrictInt | None = Field(default=None, gt=0)
    preview_version: StrictInt | None = Field(default=None, gt=0)
    open_id: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    employee_no: str = Field(min_length=1, max_length=64, pattern=r"^\S+$")
    user_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^\S+$")
    union_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^\S+$")


class DepartmentMappingInput(MappingInput):
    external_id: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")


class PositionMappingInput(MappingInput):
    external_value: str = Field(min_length=1, max_length=128)
    external_value_type: Literal["JOB_TITLE"] = "JOB_TITLE"


class MappingOut(StrictSchema):
    id: int
    kind: str
    target_id: int
    target_name: str
    employee_no: str | None
    external_value: str
    external_value_type: str
    version: int
    config_version: int
    user_id: str | None = None
    union_id: str | None = None


class MappingPage(StrictSchema):
    items: list[MappingOut]
    total: int


class ItemResolution(StrictSchema):
    action: Literal["IMPORT", "SKIP"]
    department_id: str | None = None
    position_id: int | None = Field(default=None, gt=0)
    position_name: str | None = Field(default=None, max_length=128)


class DepartmentResolution(StrictSchema):
    action: Literal["CREATE", "USE"]
    organization_id: int | None = Field(default=None, gt=0)
