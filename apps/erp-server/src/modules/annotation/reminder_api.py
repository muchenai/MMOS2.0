from datetime import datetime
from typing import Literal

from ninja import Router, Schema

from erp_server.business import ERRORS

from . import services

router = Router(tags=["reminders"])


class ReminderOut(Schema):
    id: int
    kind: str
    title: str
    reason: str
    project_id: int | None
    project_name: str
    first_occurred_at: datetime
    last_occurred_at: datetime
    resolved_at: datetime | None
    is_read: bool
    target_url: str
    action_label: str
    severity: Literal["warning", "error"]


class ReminderPage(Schema):
    count: int
    unread_count: int
    items: list[ReminderOut]


class ReminderUnreadCount(Schema):
    unread_count: int


class ReminderReadOut(Schema):
    ok: bool


@router.get("/reminders", response={200: ReminderPage, **ERRORS})
def reminders(
    request,
    status: Literal["open", "unread", "resolved", "all"] = "open",
    offset: int = 0,
    limit: int = 20,
):
    return services.reminder_list(request.auth, status=status, offset=offset, limit=limit)


@router.get("/reminders/unread-count", response={200: ReminderUnreadCount, **ERRORS})
def reminder_unread_count(request):
    return services.reminder_unread_count(request.auth)


@router.post("/reminders/read-all", response={200: ReminderReadOut, **ERRORS})
def reminder_read_all(request):
    return services.reminder_read_all(request.auth)


@router.post("/reminders/{incident_id}/read", response={200: ReminderReadOut, **ERRORS})
def reminder_read(request, incident_id: int):
    return services.reminder_read(request.auth, incident_id)
