from datetime import datetime
from uuid import UUID

from ninja import Query, Router, Schema
from pydantic import Field

from .services import visible_security_events

router = Router(tags=["audit"])


class SecurityEvent(Schema):
    id: int
    actor_id: int | None
    target_user_id: int | None
    action: str
    outcome: str
    request_id: UUID | None
    created_at: datetime


class SecurityEvents(Schema):
    items: list[SecurityEvent]
    total: int


class EventQuery(Schema):
    page: int = Field(default=1, ge=1, le=10000)


@router.get("security-events", response=SecurityEvents)
def security_events(request, query: Query[EventQuery]):
    events = visible_security_events(request.user)
    offset = (query.page - 1) * 20
    return {"items": list(events[offset : offset + 20]), "total": events.count()}
