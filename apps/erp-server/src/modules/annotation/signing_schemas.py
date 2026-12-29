"""Independent project signing contract."""

from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import AwareDatetime, Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema

SigningState = Literal["CONFIRMED", "PENDING", "NOT_REQUIRED", "HISTORICAL"]


class ProjectSigningUpdate(StrictSchema):
    version: PositiveId
    idempotency_key: NonEmpty = Field(max_length=128)
    aidp_project_id: str = Field(default="", max_length=200)
    aidp_subproject_id: str = Field(default="", max_length=200)
    signing_confirmed_at: AwareDatetime
    signing_file_id: PositiveId
    remarks: str = Field(default="", max_length=4000)
    reason: str = Field(default="", max_length=1000)


class ProjectSigningSnapshot(Schema):
    required: bool
    state: SigningState
    version: int
    aidp_project_id: str = ""
    aidp_subproject_id: str = ""
    signing_confirmed_at: datetime | None = None
    signing_file_id: int | None = None
    signing_file_name: str = ""
    signing_file_content_type: str = ""
    remarks: str = ""


class ProjectSigningHistoryOut(Schema):
    id: int
    version: int
    action: str
    actor_name: str
    recorded_at: datetime
    reason: str
    source_quote_id: int | None
    before: ProjectSigningSnapshot | None
    after: ProjectSigningSnapshot


class ProjectSigningOut(ProjectSigningSnapshot):
    project_id: int
    evidence_restricted: bool
    updated_by_name: str
    updated_at: datetime | None
    can_manage: bool
    can_view_quotation: bool
    history: list[ProjectSigningHistoryOut]


class ProjectSigningTodoOut(Schema):
    id: int
    project_id: int
    project_code: str
    project_name: str
    customer_name: str
    pm_name: str
    created_at: datetime
    status: Literal["OPEN", "DONE", "CANCELLED"]
    target_url: str


class ProjectSigningTodoPage(Schema):
    count: int
    items: list[ProjectSigningTodoOut]
