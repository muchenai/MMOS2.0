from datetime import timedelta

import pytest
from django.utils import timezone

from modules.integration.use_cases.runtime_simulation import simulation_components

ROLES = ("project", "attendance", "hr_display", "hr_execution", "finance", "reminders")
PREFIX = "local-simulation-a85d145d-"


def observations(now):
    rows = {}
    for role in ROLES:
        rows[f"local-simulation:heartbeat:worker:{role}"] = {
            "simulation": True,
            "role": role,
            "ready": True,
            "timestamp": now.isoformat(),
            "revision": "release-1",
            "queues": [PREFIX + role],
        }
        rows[f"local-simulation:last-completed:{role}"] = {
            "simulation": True,
            "role": role,
            "business_effects": False,
            "queue": PREFIX + role,
            "timestamp": now.isoformat(),
        }
    rows["local-simulation:heartbeat:beat"] = {
        "simulation": True,
        "ready": True,
        "revision": "release-1",
        "timestamp": now.isoformat(),
        "schedules": ["simulation-" + r for r in ROLES],
    }
    return rows


def test_simulation_requires_all_real_roles_and_explicit_labels():
    now = timezone.now()
    rows = simulation_components(observations(now).get, now, PREFIX)
    assert len(rows) == 4
    assert all(row["state"] == "ready" and "本地模拟" in row["label"] for row in rows)
    assert {row["reason_code"] for row in rows} == {"local_simulation_ready"}


@pytest.mark.parametrize(
    "failure", ["missing", "stale", "future", "not_ready", "wrong_queue", "no_result", "real_event"]
)
def test_incomplete_hr_simulation_is_never_ready(failure):
    now = timezone.now()
    data = observations(now)
    key = "local-simulation:heartbeat:worker:hr_execution"
    if failure == "missing":
        del data[key]
    elif failure == "stale":
        data[key]["timestamp"] = (now - timedelta(seconds=31)).isoformat()
    elif failure == "future":
        data[key]["timestamp"] = (now + timedelta(seconds=6)).isoformat()
    elif failure == "not_ready":
        data[key]["ready"] = False
    elif failure == "wrong_queue":
        data[key]["queues"] = ["production"]
    elif failure == "no_result":
        del data["local-simulation:last-completed:hr_execution"]
    else:
        data[key]["simulation"] = False
    result = simulation_components(data.get, now, PREFIX)
    assert next(row for row in result if row["key"] == "hr_tasks")["state"] != "ready"


def test_cache_failure_is_unknown_without_leaking_error():
    def read(key):
        raise ConnectionError("private-connection-secret")

    rows = simulation_components(read, timezone.now(), PREFIX)
    assert len(rows) == 4
    assert all(row["state"] == "unknown" for row in rows)
    assert "private-connection-secret" not in str(rows)


@pytest.mark.parametrize(
    "kind", ["stale_result", "wrong_role", "business_effect", "extra_schedule", "mixed_revision"]
)
def test_synthetic_execution_evidence_cannot_be_replaced_by_unrelated_activity(kind):
    now = timezone.now()
    data = observations(now)
    key = "project_worker"
    result = data["local-simulation:last-completed:attendance"]
    if kind == "stale_result":
        result["timestamp"] = (now - timedelta(seconds=121)).isoformat()
    elif kind == "wrong_role":
        result["role"] = "project"
    elif kind == "business_effect":
        result["business_effects"] = True
    elif kind == "mixed_revision":
        data["local-simulation:heartbeat:worker:attendance"]["revision"] = "release-2"
    else:
        key = "project_beat"
        data["local-simulation:heartbeat:beat"]["schedules"].append("recover-real-jobs")
    assert (
        next(row for row in simulation_components(data.get, now, PREFIX) if row["key"] == key)[
            "state"
        ]
        != "ready"
    )
