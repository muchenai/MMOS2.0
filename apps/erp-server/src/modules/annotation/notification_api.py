from datetime import datetime

from ninja import Router, Schema

from erp_server.business import ERRORS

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


@router.get("/project-notifications", response={200: ProjectNoticeList, **ERRORS})
def list_notices(request, offset: int = 0, limit: int = 20):
    from ninja.errors import HttpError

    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "鍒嗛〉鍙傛暟鏃犳晥")
    return services.project_notification_list(request.auth, offset=offset, limit=limit)


@router.post(
    "/project-notifications/{notification_id}/read", response={200: NoticeReadOut, **ERRORS}
)
def read_notice(request, notification_id: int):
    return services.project_notification_read(request.auth, notification_id)
