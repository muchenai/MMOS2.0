from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema

ScopeKind = Literal[
    "assigned", "self", "department", "department_tree", "departments", "people", "all"
]


class AuthorizationScopeInput(StrictSchema):
    permission_code: str
    scope: ScopeKind
    department_ids: list[PositiveId] = Field(default_factory=list)
    person_ids: list[PositiveId] = Field(default_factory=list)


class AuthorizationChange(StrictSchema):
    kind: Literal["role", "binding", "exception"]
    id: PositiveId | None = None
    name: str = Field(default="", max_length=150)
    description: str = Field(default="", max_length=1000)
    is_active: bool = True
    permission_codes: list[str] = Field(default_factory=list)
    role_id: PositiveId | None = None
    target_type: Literal["department", "position", "department_position", "person"] = "person"
    department_id: PositiveId | None = None
    position_id: PositiveId | None = None
    person_id: PositiveId | None = None
    person_ids: list[PositiveId] = Field(default_factory=list, max_length=100)
    sync_existing_bindings: bool = Field(default_factory=bool)
    sync_scopes: list[AuthorizationScopeInput] = Field(default_factory=list)
    sync_binding_ids: list[PositiveId] = Field(default_factory=list, max_length=200)
    include_descendants: bool = False
    scopes: list[AuthorizationScopeInput] = Field(default_factory=list)
    effect: Literal["allow", "deny"] = "allow"
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    reason: str = Field(min_length=1, max_length=1000)


class AuthorizationSave(AuthorizationChange):
    preview_token: str


class AuthorizationBatchItem(AuthorizationChange):
    # 批量项可省略单条 reason，留空时继承顶层批量原因
    reason: str = Field(default="", max_length=1000)


class AuthorizationBatchChange(StrictSchema):
    items: list[AuthorizationBatchItem] = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=1000)


class AuthorizationBatchSave(AuthorizationBatchChange):
    preview_token: str


class AuthorizationBatchSavedItem(Schema):
    kind: Literal["role", "binding", "exception"]
    id: int


class AuthorizationBatchSaved(Schema):
    revision: int
    applied_count: int
    items: list[AuthorizationBatchSavedItem]


class AuthorizationDelete(StrictSchema):
    kind: Literal["binding", "exception"]
    id: PositiveId
    reason: str = Field(min_length=1, max_length=1000)


class AuthorizationDeleteSave(AuthorizationDelete):
    preview_token: str


PermissionKind = Literal[
    "entry", "operation", "field", "module_gate", "scope_extension", "delegation"
]


class AuthorizationCatalogItem(Schema):
    finance_resource: str | None = None
    finance_field: str | None = None
    finance_action: str | None = None
    # Display-only location metadata (iam.permission_locations); never grants access.
    kind: PermissionKind = "operation"
    kind_label: str = ""
    page_key: str = "unmapped"
    page_area: str = ""
    also_on_pages: list[str] = Field(default_factory=list)
    description: str = ""
    finance_resource_label: str | None = None
    finance_field_name: str | None = None
    finance_action_label: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    dependency_names: list[str] = Field(default_factory=list)
    scope_description: str = ""
    conditions: list[str] = Field(default_factory=list)
    code: str
    name: str
    module: str
    supported_scopes: list[str]
    integration_status: str
    object: str
    action: str
    deprecated: bool
    high_risk: bool = False


class AuthorizationRole(Schema):
    id: int
    name: str
    description: str
    is_active: bool
    permission_codes: list[str]
    version: int


class AuthorizationRecord(AuthorizationChange):
    # Historical/imported records may lack a reason. New writes remain required.
    reason: str = Field(max_length=1000)
    is_legacy_source: bool


class AuthorizationOption(Schema):
    id: int
    name: str
    status: str
    parent_id: int | None = None
    department_id: int | None = None
    employee_no: str | None = None
    organization_type: str | None = None


class AuthorizationPersonOption(AuthorizationOption):
    avatar_url: str | None = None


class AuthorizationLegacy(Schema):
    display_name: str = "姓名未维护"
    user_id: int
    username: str
    is_active: bool
    is_superuser: bool
    groups: list[str]
    permissions: list[str]


class AuthorizationEvent(Schema):
    actor_name: str = "姓名未维护"
    person_names: dict[int, str] = Field(default_factory=dict)
    id: int
    actor_id: int | None
    action: str
    object_id: int
    object_label: str = ""
    before: dict
    after: dict
    reason: str
    created_at: datetime


class AuthorizationMenuPage(Schema):
    key: str
    section: str
    menu_path: list[str]
    route: str | None = None
    labels: list[str] = Field(default_factory=list)
    entry: list[list[str]] = Field(default_factory=list)
    note: str = ""
    in_navigation: bool = True
    order: int


class AuthorizationState(Schema):
    revision: int
    notice: str
    catalog: list[AuthorizationCatalogItem]
    menu_pages: list[AuthorizationMenuPage] = Field(default_factory=list)
    roles: list[AuthorizationRole]
    bindings: list[AuthorizationRecord]
    exceptions: list[AuthorizationRecord]
    people: list[AuthorizationPersonOption]
    departments: list[AuthorizationOption]
    positions: list[AuthorizationOption]
    legacy: list[AuthorizationLegacy]
    events: list[AuthorizationEvent]


class AuthorizationSource(Schema):
    person_names: dict[int, str] = Field(default_factory=dict)
    scope: str
    department_ids: list[int]
    person_ids: list[int]
    source: str
    valid_until: datetime | None


class AuthorizationOperation(Schema):
    effective_scope: Literal["none", "self", "all", "all_except_self", "restricted"]
    permission_code: str
    allows: list[AuthorizationSource]
    denies: list[AuthorizationSource]


class AuthorizationExplanation(Schema):
    person_id: int
    name: str
    status: str
    notice: str
    login_ready: bool
    is_superuser: bool
    operations: list[AuthorizationOperation]


class AuthorizationImpact(Schema):
    person_id: int
    name: str
    before: list[AuthorizationOperation]
    after: list[AuthorizationOperation]


class AuthorizationPreview(Schema):
    preview_token: str
    revision: int
    affected_count: int
    changes: list[AuthorizationImpact]
    notice: str


class AuthorizationSaved(Schema):
    id: int
    revision: int


class AuthorizationLegacyPage(Schema):
    count: int
    items: list[AuthorizationLegacy]


class AuthorizationEventPage(Schema):
    count: int
    items: list[AuthorizationEvent]
