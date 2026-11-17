"""Explicit, non-sensitive contract for the first object diagnosis release."""

from datetime import datetime
from typing import Literal, Self

from ninja import Schema
from pydantic import model_validator

from erp_server.business import PositiveId, StrictSchema

DiagnosisObjectType = Literal["application", "project"]
DiagnosisOperation = Literal[
    "application.approve", "application.return", "quotation.submit", "project_cost.view"
]


class PermissionDiagnosisInput(StrictSchema):
    person_id: PositiveId
    object_type: DiagnosisObjectType
    object_id: PositiveId
    operation: DiagnosisOperation

    @model_validator(mode="after")
    def compatible_operation(self) -> Self:
        if self.operation.startswith("application.") != (self.object_type == "application"):
            raise ValueError("操作与对象类型不匹配")
        return self


class DiagnosisCheck(Schema):
    key: str
    layer: Literal["identity", "permission", "scope", "business", "input"]
    state: Literal["pass", "fail", "pending"]
    reason_code: str
    label: str
    detail: str = ""
    blocking: bool = True


class DiagnosisSource(Schema):
    reference: str
    kind: str
    label: str
    effect: Literal["allow", "deny"]
    scope: str
    state: Literal[
        "effective",
        "expired",
        "not_started",
        "inactive",
        "not_applicable",
        "legacy_ignored",
        "unavailable",
    ]
    matches_object: bool | None
    valid_from: datetime | None
    valid_until: datetime | None


class DiagnosisPermission(Schema):
    code: str
    label: str
    effective_scope: str
    allowed: bool
    sources: list[DiagnosisSource]


class DiagnosisVersion(Schema):
    kind: str
    id: int
    version: int | None


class DiagnosisField(Schema):
    key: str
    label: str
    allowed: bool
    reason_codes: list[str]


class PermissionDiagnosisOut(Schema):
    evaluated_at: datetime
    evaluator_id: int
    person_id: int
    person_name: str
    subject_user_id: int | None
    permissions_mode: Literal["LEGACY", "GRANULAR"]
    authorization_revision: int | None
    object_type: DiagnosisObjectType
    object_id: int
    object_label: str
    object_version: int | None
    operation: DiagnosisOperation
    outcome: Literal["allowed", "blocked", "conditional"]
    entry: str | None
    submission_mode: Literal["direct", "review"] | None
    checks: list[DiagnosisCheck]
    permissions: list[DiagnosisPermission]
    versions: list[DiagnosisVersion]
    field_access: list[DiagnosisField]
    pending_checks: list[str]
    suggestions: list[str]


class DiagnosisOption(Schema):
    id: int
    label: str


class PermissionDiagnosisOptions(Schema):
    count: int
    items: list[DiagnosisOption]
