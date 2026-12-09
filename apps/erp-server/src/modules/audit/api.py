from datetime import date, datetime
from uuid import UUID

from ninja import Query, Router, Schema
from pydantic import Field

from .services import security_event_page

router = Router(tags=["audit"])


class SecurityEvent(Schema):
    id: int
    actor_id: int | None
    actor_name: str = "姓名未维护"
    target_user_id: int | None
    target_user_name: str = "—"
    action: str
    outcome: str
    request_id: UUID | None
    created_at: datetime


class SecurityEvents(Schema):
    items: list[SecurityEvent]
    total: int


class EventQuery(Schema):
    page: int = Field(default=1, ge=1, le=10000)
    actor: str = Field(default="", max_length=100)
    action: str = Field(default="", max_length=64)
    outcome: str = Field(default="", max_length=64)
    date_from: date | None = None
    date_to: date | None = None


@router.get("security-events", response=SecurityEvents)
def security_events(request, query: Query[EventQuery]):
    return security_event_page(
        request.user,
        page=query.page,
        actor_search=query.actor,
        action=query.action,
        outcome=query.outcome,
        date_from=query.date_from,
        date_to=query.date_to,
    )
