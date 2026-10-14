from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema


class OutputConfigurationInput(StrictSchema):
    version: int = Field(ge=0)
    kind: Literal["FEISHU", "FILE"] = "FEISHU"
    table_url: str = Field(default="", max_length=2000)
    file_id: int | None = Field(default=None, gt=0)
    sheet_name: str = Field(default="", max_length=255)


class OutputConfigurationOut(Schema):
    project_id: int
    version: int
    table_url: str
    kind: Literal["FEISHU", "FILE"]
    status: Literal["UNCONFIGURED", "CONFIGURED", "DISABLED", "NEEDS_VALIDATION"]
    collection_status: Literal["NOT_CONNECTED"]
    can_edit: bool
    sync_ready: bool
    logical_source_id: str
    resource_kind: str
    document_id: str
    table_id: str
    view_id: str
    present_columns: list[str]
    missing_columns: list[str]
    file_id: int | None
    file_name: str
    sheet_name: str
    validated_at: datetime | None


class OutputSourceOut(OutputConfigurationOut):
    project_code: str
    project_name: str
    pm_name: str
    pa_name: str


class OutputSourcePage(Schema):
    count: int
    items: list[OutputSourceOut]


class OutputProjectOption(Schema):
    project_id: int
    project_code: str
    project_name: str
    can_edit: bool


class OutputProjectOptions(Schema):
    count: int
    items: list[OutputProjectOption]
