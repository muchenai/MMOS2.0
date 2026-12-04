"""Capped, throttled sliding lifetime management for interactive ERP sessions."""

from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.utils import timezone

SESSION_STARTED_AT_KEY = "iam_session_started_at"
SESSION_RENEWED_AT_KEY = "iam_session_renewed_at"
USER_ACTIVE_HEADER = "X-MMOS-User-Active"

NEVER_RENEW_PATHS = frozenset(
    {
        "/api/v1/iam/session",
        "/api/v1/iam/logout",
        "/admin/logout/",
    }
)
PASSIVE_FALLBACK_PATHS = frozenset(
    {
        "/api/v1/annotation-projects/notifications/unread-count",
        "/api/v1/approvals/todos/count",
        "/api/v1/integrations/runtime-status",
    }
)


def _utc_now(now=None):
    return (now or timezone.now()).astimezone(UTC)


def _parse_utc_timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _current_expiry(session):
    raw = session.get("_session_expiry")
    if isinstance(raw, datetime):
        return raw.astimezone(UTC) if raw.tzinfo is not None else None
    if isinstance(raw, str):
        return _parse_utc_timestamp(raw)
    return None


def _policy_seconds():
    idle_age = max(1, int(settings.SESSION_COOKIE_AGE))
    absolute_max_age = max(1, int(settings.SESSION_ABSOLUTE_MAX_AGE))
    renew_interval = max(0, int(settings.SESSION_RENEW_INTERVAL))
    return idle_age, absolute_max_age, renew_interval


def initialize_interactive_session(session, *, now=None):
    """Record login timestamp and clamp initial expiry to both idle TTL and absolute cap."""
    current = _utc_now(now)
    idle_age, absolute_max_age, _ = _policy_seconds()
    initial_expiry = current + timedelta(seconds=min(idle_age, absolute_max_age))
    iso_now = current.isoformat()
    session[SESSION_STARTED_AT_KEY] = iso_now
    session[SESSION_RENEWED_AT_KEY] = iso_now
    session.set_expiry(initial_expiry)
    return initial_expiry


def session_past_absolute_cap(session, *, now=None):
    """Return True when a tracked interactive session has reached its absolute cap."""
    raw_started = session.get(SESSION_STARTED_AT_KEY)
    if raw_started is None:
        return False
    started_at = _parse_utc_timestamp(raw_started)
    if started_at is None:
        return True
    current = _utc_now(now)
    _, absolute_max_age, _ = _policy_seconds()
    return current >= started_at + timedelta(seconds=absolute_max_age)


def request_eligible_for_renewal(request):
    """Distinguish active user interactions from passive polling and session/logout endpoints."""
    path = getattr(request, "path", "") or ""
    if path in NEVER_RENEW_PATHS:
        return False
    headers = getattr(request, "headers", None)
    signal = headers.get(USER_ACTIVE_HEADER) if headers is not None else None
    if signal == "1":
        return True
    if signal == "0":
        return False
    return path not in PASSIVE_FALLBACK_PATHS


def maybe_renew_interactive_session(request, *, now=None):
    """Extend a tracked interactive session in memory when active and past the throttle window.

    Mutates only ``request.session`` so the database UPDATE runs in ``SessionMiddleware``
    after ``ReadRequestScopeMiddleware`` exits its read scope.
    """
    session = getattr(request, "session", None)
    if session is None:
        return False
    raw_started = session.get(SESSION_STARTED_AT_KEY)
    if raw_started is None:
        return False
    started_at = _parse_utc_timestamp(raw_started)
    if started_at is None:
        return False
    current = _utc_now(now)
    idle_age, absolute_max_age, renew_interval = _policy_seconds()
    absolute_deadline = started_at + timedelta(seconds=absolute_max_age)
    if current >= absolute_deadline:
        return False
    target_expiry = min(current + timedelta(seconds=idle_age), absolute_deadline)
    existing_expiry = _current_expiry(session)
    eligible = request_eligible_for_renewal(request)
    if existing_expiry is not None and existing_expiry > absolute_deadline:
        if eligible:
            session[SESSION_RENEWED_AT_KEY] = current.isoformat()
            session.set_expiry(target_expiry)
        else:
            session.set_expiry(absolute_deadline)
        return True
    if not eligible:
        return False
    if existing_expiry is not None and target_expiry <= existing_expiry:
        return False
    renewed_at = _parse_utc_timestamp(session.get(SESSION_RENEWED_AT_KEY))
    if renewed_at is not None:
        elapsed = (current - renewed_at).total_seconds()
        if 0 <= elapsed < renew_interval:
            return False
    session[SESSION_RENEWED_AT_KEY] = current.isoformat()
    session.set_expiry(target_expiry)
    return True
