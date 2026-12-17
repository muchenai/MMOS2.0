from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema


class RoutingDepartment(StrictSchema):
    id: PositiveId
    include_descendants: bool = False


class RoutingSources(StrictSchema):
    version: int = Field(ge=0)
    person_ids: list[PositiveId] = Field(default_factory=list, max_length=200)
    departments: list[RoutingDepartment] = Field(default_factory=list, max_length=100)
    reason: str = Field(min_length=1, max_length=1000)


class RoutingPolicyInput(RoutingSources):
    enabled: bool


class RoutingPolicySave(RoutingPolicyInput):
    preview_token: str = Field(min_length=1)


class RoutingReassignmentSave(RoutingSources):
    preview_token: str = Field(min_length=1)


class RoutingSourceOut(Schema):
    name: str
    kind: Literal["person", "department"]
    id: int
    include_descendants: bool = False


class RoutingCandidate(Schema):
    person_id: int
    user_id: int | None
    name: str
    sources: list[RoutingSourceOut]
    eligible: bool
    exclusion_reason: str
    can_approve: bool
    can_return: bool


class RoutingPreview(Schema):
    candidates: list[RoutingCandidate]
    preview_token: str


class RoutingHistory(Schema):
    version: int
    enabled: bool
    reason: str
    actor_id: int
    actor_name: str = ""
    created_at: datetime


class RoutingOption(Schema):
    id: int
    name: str


class RoutingPolicyOut(Schema):
    project_type: Literal["ORDINARY", "SUBPROJECT"]
    configured: bool
    enabled: bool
    version: int
    person_ids: list[int]
    departments: list[RoutingDepartment]
    department_labels: list[RoutingOption] = Field(default_factory=list)
    candidates: list[RoutingCandidate]
    history: list[RoutingHistory]


class RoutingPolicyPage(Schema):
    items: list[RoutingPolicyOut]


class RoutingOptionPage(Schema):
    count: int
    items: list[RoutingOption]


class RoutingAssignmentOut(Schema):
    routing_mode: Literal["LEGACY", "CONFIGURED", "QUOTATION_POLICY"] = "LEGACY"
    quotation_policy_kind: (
        Literal["ORDINARY_QUOTATION", "SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"] | None
    ) = None
    quotation_policy_mode: Literal["REQUIRED", "AUTHORIZED_BYPASS"] | None = None
    assignment_version: int = 0
    candidates: list[RoutingCandidate] = Field(default_factory=list)
    can_reassign: bool = False


class RoutingTaskOut(RoutingAssignmentOut):
    id: int
    title: str
    application_id: int
    object_type: Literal["project_initiation_request", "project_quote", "quotation_amendment"] = (
        "project_initiation_request"
    )
    object_id: int | None = None
    initiator_id: int
    initiator_name: str = ""
    created_at: datetime
    owner_person_id: int | None = None


class RoutingTaskPage(Schema):
    count: int
    items: list[RoutingTaskOut]
