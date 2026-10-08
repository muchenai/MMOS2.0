from datetime import datetime
from typing import Literal

from ninja import Router, Schema
from pydantic import Field

from erp_server.business import ERRORS, StrictSchema

from . import services

router = Router(tags=["project-notifications"])


class ProjectNoticeOut(Schema):
    id: int
    project_id: int
    project_name: str
    event: str
    reason: str
    actor_name: str
    created_at: datetime
    is_read: bool


class ProjectNoticeList(Schema):
    count: int
    unread_count: int
    items: list[ProjectNoticeOut]


class NoticeReadOut(Schema):
    ok: bool


class OutputConfigurationInput(StrictSchema):
    version: int = Field(ge=0)
    table_url: str = Field(default="", max_length=2000)


class OutputConfigurationOut(Schema):
    project_id: int
    version: int
    table_url: str
    can_edit: bool
    collection_status: Literal["NOT_CONNECTED"]


@router.get("/project-notifications", response={200: ProjectNoticeList, **ERRORS})
def list_notices(request, offset: int = 0, limit: int = 20):
    from ninja.errors import HttpError

    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    return services.project_notification_list(request.auth, offset=offset, limit=limit)


@router.post(
    "/project-notifications/{notification_id}/read", response={200: NoticeReadOut, **ERRORS}
)
def read_notice(request, notification_id: int):
    return services.project_notification_read(request.auth, notification_id)


@router.get(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def get_output_config(request, project_id: int):
    return services.project_output_configuration(request.auth, project_id)


@router.put(
    "/projects/{project_id}/output-config", response={200: OutputConfigurationOut, **ERRORS}
)
def put_output_config(request, project_id: int, payload: OutputConfigurationInput):
    return services.update_project_output_configuration(
        request.auth, project_id, payload.model_dump()
    )
