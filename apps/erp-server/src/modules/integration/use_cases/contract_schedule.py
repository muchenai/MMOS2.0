"""Bounded weekly schedule calculations; no implicit day or time."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

_ZONE = ZoneInfo("Asia/Shanghai")


def due_key(source, now):
    if (
        source.sync_enabled is not True
        or type(source.weekday) is not int
        or not 0 <= source.weekday <= 6
        or type(source.scheduled_time) is not time
        or source.scheduled_time.tzinfo is not None
        or now.tzinfo is None
    ):
        return None
    local = now.astimezone(_ZONE)
    scheduled_date = local.date() - timedelta(days=(local.weekday() - source.weekday) % 7)
    candidate = datetime.combine(scheduled_date, source.scheduled_time, tzinfo=_ZONE)
    if candidate > local:
        candidate -= timedelta(days=7)
    if local - candidate > timedelta(hours=24):
        return None
    suffix = candidate.strftime("%Y%m%d_%H%M%S")
    if candidate.microsecond:
        suffix += f"_{candidate.microsecond:06d}"
    return "weekly_" + suffix
