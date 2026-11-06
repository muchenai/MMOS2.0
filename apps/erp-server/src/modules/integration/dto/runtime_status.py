from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field


class RuntimeIssue(Schema):
    code: Literal["queue_backlog", "stalled_jobs", "task_observation_unavailable"]
    count: int


class RuntimeComponent(Schema):
    key: str
    label: str
    state: Literal["ready", "unavailable", "unknown", "not_integrated"]
    revision: str | None
    config_version: str | None
    observed_at: datetime | None
    reason_code: str | None


class RuntimeJobSummary(Schema):
    key: Literal["output", "attendance"]
    label: str
    state: Literal["ready", "unknown"]
    observed_at: datetime | None
    queued: int | None = Field(description="Current QUEUED tasks at observed_at")
    running: int | None = Field(description="Current RUNNING tasks at observed_at")
    failed: int | None = Field(
        description=(
            "FAILED/PARTIAL tasks finished within the last 24 hours. "
            "Historical, including recovered sources"
        )
    )
    last_success_at: datetime | None = Field(
        description="Latest SUCCEEDED completion within the last 24 hours"
    )
    last_failure_at: datetime | None = Field(
        description="Latest FAILED/PARTIAL completion within the last 24 hours"
    )
    issues: list[RuntimeIssue] = Field(
        description=(
            "Current queue backlog and expired leases only. "
            "Historical failures are not ongoing incidents"
        )
    )


class SystemRuntimeStatus(Schema):
    checked_at: datetime
    backend_revision: str | None
    config_version: str | None
    components: list[RuntimeComponent]
    consistency: Literal["match", "mismatch", "unknown"]
    consistency_reasons: list[str]
    jobs: list[RuntimeJobSummary]
