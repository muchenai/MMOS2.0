from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from modules.annotation.use_cases.output_queries import job_waiting_state


def test_queue_retry_estimate_and_error_exhaustion_are_separate():
    now = datetime(2026, 11, 4, tzinfo=UTC)
    row = SimpleNamespace(
        status="QUEUED",
        attempt=0,
        dispatch_attempt=1,
        error_code="",
        dispatch_status="SENT",
        requested_at=now,
        dispatched_at=now,
        lease_expires_at=None,
    )
    state = job_waiting_state(row, now=now)
    assert state["waiting_reason"] == "queued"
    row.attempt, row.error_code = 2, "feishu_unavailable"
    state = job_waiting_state(row, now=now)
    assert state["waiting_reason"] == "retry_wait"
    assert state["next_retry_at"] == now + timedelta(minutes=5)
    row.status, row.attempt = "FAILED", 4
    state = job_waiting_state(row, now=now)
    assert state["retry_exhausted"] and state["next_retry_at"] is None
    assert row.error_code == "feishu_unavailable"


def test_stale_unstarted_queue_is_distinct_from_backoff():
    now = datetime(2026, 11, 4, tzinfo=UTC)
    row = SimpleNamespace(
        status="QUEUED",
        attempt=0,
        dispatch_attempt=1,
        error_code="",
        dispatch_status="SENT",
        requested_at=now - timedelta(minutes=11),
        dispatched_at=now - timedelta(minutes=11),
        lease_expires_at=None,
    )
    assert job_waiting_state(row, now=now)["waiting_reason"] == "stalled"
