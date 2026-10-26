from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class StartupLinkInput(StrictSchema):
    kind: Literal["MANAGEMENT", "OUTPUT"]
    url: str = Field(min_length=1, max_length=2000)
    version: int = Field(strict=True, gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class StartupLinkOut(Schema):
    url: str
    submitted_by_id: int
    submitted_at: datetime


class ProjectStartupOut(Schema):
    management_document_url: str = ""
    latest_attendance_url: str = ""
    project_id: int
    project_version: int
    flow_revision: int
    project_status: str
    first_started_at: datetime | None
    links: dict[str, StartupLinkOut]
    missing_conditions: list[str]
    progression_status: str
    can_submit: bool
    can_retry: bool = False


class ProjectWorkItemOut(Schema):
    id: int
    project_id: int
    project_name: str
    kind: str
    title: str
    status: str
    created_at: datetime
    completed_at: datetime | None
    target_url: str


class ProjectWorkItemPage(Schema):
    count: int
    items: list[ProjectWorkItemOut]
