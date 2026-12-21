from datetime import datetime
from typing import Literal

from ninja import Router, Schema

from erp_server.business import ERRORS

from . import services

router = Router(tags=["notifications"])


class NotificationOut(Schema):
    id: str
    kind: str
    category: Literal["project", "output", "operating", "system", "delegated"]
    title: str
    reason: str
    project_id: int | None
    project_name: str
    first_occurred_at: datetime
    last_occurred_at: datetime
    resolved_at: datetime | None
    is_anomaly: bool
    is_read: bool
    target_url: str
    action_label: str
    severity: Literal["info", "warning", "error"]


class NotificationPage(Schema):
    count: int
    unread_count: int
    category_unread_count: int = 0
    items: list[NotificationOut]


class NotificationUnreadCount(Schema):
    unread_count: int


class NotificationReadOut(Schema):
    ok: bool


@router.get("/notifications", response={200: NotificationPage, **ERRORS})
def notifications(
    request,
    status: Literal["all", "unread", "open", "resolved"] = "all",
    category: Literal["all", "project", "output", "operating", "system", "delegated"] = "all",
    offset: int = 0,
    limit: int = 20,
):
    return services.notification_center_list(
        request.auth, status=status, category=category, offset=offset, limit=limit
    )


@router.get("/notifications/unread-count", response={200: NotificationUnreadCount, **ERRORS})
def notification_unread_count(request):
    return services.notification_center_unread_count(request.auth)


@router.post("/notifications/read-all", response={200: NotificationReadOut, **ERRORS})
def notification_read_all(
    request,
    category: Literal["all", "project", "output", "operating", "system", "delegated"] = "all",
):
    return services.notification_center_read_all(request.auth, category=category)


@router.post("/notifications/{notification_id}/read", response={200: NotificationReadOut, **ERRORS})
def notification_read(request, notification_id: str):
    return services.notification_center_read(request.auth, notification_id)
