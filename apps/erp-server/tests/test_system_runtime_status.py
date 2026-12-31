from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.iam.models import FeishuIdentity, User
from modules.integration import services

pytestmark = pytest.mark.django_db
URL = "/api/v1/integrations/runtime-status"
PERMISSION = "iam.view_system_status"


@pytest.fixture
def runtime(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    settings.MMOS_RELEASE_REVISION = "abc1234"
    settings.FEISHU_PROJECT_APP_CONFIG_VERSION = "project-v1"
    actor, person = create_ready_actor(settings, suffix="runtime-status")
    return actor, person


def service(actor):
    function = getattr(services, "system_runtime_status", None)
    assert callable(function), "Runtime status service must exist"
    return function(actor)


def login(client, actor):
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()


def heartbeat(role, *, age=0, **extra):
    payload = dict(
        timestamp=(timezone.now() - timedelta(seconds=age)).isoformat(),
        revision="abc1234",
        config_version="project-v1",
        ready=True,
        queues=["celery"],
        node="private-node",
        secret="private-secret",
    )
    payload.update(extra)
    cache.set(f"project-jobs:heartbeat:{role}", payload)


def test_anonymous_denied(client):
    assert client.get(URL).status_code == 401


@pytest.mark.parametrize("enabled", [False, True])
def test_simulation_is_explicit_optin_and_preserves_envelope(client, runtime, settings, enabled):
    from tests.test_runtime_simulation import PREFIX, observations

    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    settings.MMOS_LOCAL_SIMULATION_STATUS = enabled
    settings.MMOS_LOCAL_SIMULATION_QUEUE_PREFIX = PREFIX
    for key, value in observations(timezone.now()).items():
        cache.set(key, value, timeout=120)
    login(client, actor)
    response = client.get(URL)
    assert response.status_code == 200
    rows = {row["key"]: row for row in response.json()["components"]}
    assert rows["hr_tasks"]["state"] == ("ready" if enabled else "not_integrated")
    assert ("本地模拟" in rows["hr_tasks"]["label"]) is enabled
    assert ("备份记录" in response.json()["jobs"][0]["label"]) is enabled


def test_simulation_flag_never_grants_runtime_permission(client, runtime, settings):
    actor, _ = runtime
    settings.MMOS_LOCAL_SIMULATION_STATUS = True
    login(client, actor)
    assert client.get(URL).status_code == 403


@pytest.mark.parametrize("audit", [False, True])
def test_ordinary_and_audit_permission_denied(client, runtime, audit):
    actor, _ = runtime
    if audit:
        actor.user_permissions.add(Permission.objects.get(codename="view_all_audit_events"))
    login(client, actor)
    assert client.get(URL).status_code == 403


def test_superuser_route_and_safe_envelope(client, runtime):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    login(client, actor)
    response = client.get(URL)
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {
        "checked_at",
        "backend_revision",
        "config_version",
        "components",
        "consistency",
        "consistency_reasons",
        "jobs",
    }
    assert {row["key"] for row in data["components"]} == {
        "web",
        "database",
        "cache",
        "project_worker",
        "project_beat",
        "hr_tasks",
        "finance_tasks",
    }
    assert {row["key"] for row in data["jobs"]} == {"output", "attendance"}
    assert client.post(URL).status_code == 405


@pytest.mark.parametrize(
    "actor",
    [
        AnonymousUser(),
        SimpleNamespace(pk=1, is_superuser=True),
        User(username="unsaved", is_superuser=True),
    ],
)
def test_fake_actor_denied(actor, runtime):
    with pytest.raises(PermissionDenied):
        service(actor)


def test_fresh_superuser_authorization(runtime):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    assert service(actor)["checked_at"]
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        service(actor)


def test_explicit_grant_deny_and_revocation(runtime):
    actor, person = runtime
    activate_granular_permissions()
    grant = grant_operation(person, PERMISSION)
    assert service(actor)["checked_at"]
    grant.delete()
    with pytest.raises(PermissionDenied):
        service(actor)
    grant_operation(person, PERMISSION)
    grant_operation(person, PERMISSION, effect="deny")
    with pytest.raises(PermissionDenied):
        service(actor)


def test_explicit_grant_requires_identity(runtime):
    actor, person = runtime
    activate_granular_permissions()
    grant_operation(person, PERMISSION)
    FeishuIdentity.objects.filter(user=actor).update(is_active=False)
    with pytest.raises(PermissionDenied):
        service(actor)


def test_capability_uses_same_permission(runtime):
    from modules.annotation.services import capabilities

    actor, person = runtime
    activate_granular_permissions()
    assert capabilities(actor)["operations"][PERMISSION] is False
    grant_operation(person, PERMISSION)
    assert capabilities(actor)["operations"][PERMISSION] is True


def test_fresh_matching_heartbeats(runtime):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    heartbeat("worker")
    heartbeat("beat")
    result = service(actor)
    assert result["consistency"] == "match"
    assert result["consistency_reasons"] == []
    components = {row["key"]: row for row in result["components"]}
    assert components["project_worker"]["state"] == "ready"
    assert components["project_worker"]["observed_at"]
    assert components["hr_tasks"]["state"] == "not_integrated"
    assert "private-node" not in str(result)
    assert "private-secret" not in str(result)


@pytest.mark.parametrize("extra", [{"revision": "different"}, {"config_version": "project-v2"}])
def test_mismatch(runtime, extra):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    heartbeat("worker", **extra)
    heartbeat("beat")
    assert service(actor)["consistency"] == "mismatch"


def test_unobserved_process_is_not_a_confirmed_outage(runtime, settings):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    settings.FEISHU_PROJECT_APP_CONFIG_VERSION = ""
    result = service(actor)
    assert result["consistency"] == "unknown"
    rows = {row["key"]: row for row in result["components"]}
    for key in ("project_worker", "project_beat"):
        assert rows[key]["state"] == "unknown"
        assert rows[key]["reason_code"] == "heartbeat_missing"
        assert key + "_unavailable" not in result["consistency_reasons"]
    assert rows["hr_tasks"]["state"] == rows["finance_tasks"]["state"] == "not_integrated"


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ({"age": 121}, "heartbeat_expired"),
        ({"ready": False}, "heartbeat_not_ready"),
        ({"queues": ["hr-approval-execution"]}, "worker_queue_missing"),
    ],
)
def test_worker_faults_still_report_unavailable(runtime, extra, reason):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    heartbeat("worker", **extra)
    heartbeat("beat")
    result = service(actor)
    worker = next(row for row in result["components"] if row["key"] == "project_worker")
    assert (worker["state"], worker["reason_code"]) == ("unavailable", reason)
    assert result["consistency"] == "unknown"


@pytest.mark.parametrize("payload", [None, {}, "bad", {"ready": True, "timestamp": 1}])
def test_missing_malformed_heartbeat_unknown(runtime, payload):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    cache.set("project-jobs:heartbeat:worker", payload)
    heartbeat("beat")
    result = service(actor)
    assert result["consistency"] == "unknown"
    assert (
        next(row for row in result["components"] if row["key"] == "project_worker")["state"]
        != "ready"
    )


@pytest.mark.parametrize("age", [121, -6])
def test_stale_and_future_heartbeat(runtime, age):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    heartbeat("worker", age=age)
    heartbeat("beat")
    assert service(actor)["consistency"] == "unknown"


def test_dirty_revision_cannot_match(runtime, settings):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    settings.MMOS_RELEASE_REVISION = "abc1234-dirty"
    heartbeat("worker", revision="abc1234-dirty")
    heartbeat("beat", revision="abc1234-dirty")
    assert service(actor)["consistency"] == "unknown"


def test_job_counts_window_and_safe_issues(runtime):
    from modules.annotation.models import AttendanceMonth, AttendanceMonthChange

    actor, person = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    now = timezone.now()
    recent_read = now - timedelta(hours=2)
    old = now - timedelta(days=2)

    def job(number, status, *, kind="ONLINE", read_at=None, finished_at=None, **fields):
        month = AttendanceMonth.objects.create(owner_pm=person, month=date(2026, number, 1))
        return AttendanceMonthChange.objects.create(
            month=month,
            actor=actor,
            submitted_at=old,
            idempotency_key=uuid4(),
            kind=kind,
            status=status,
            finished_at=finished_at,
            source_snapshot={"read_at": read_at.isoformat()} if read_at else {},
            **fields,
        )

    job(1, "QUEUED", dispatch_status="FAILED", dispatched_at=now)
    job(2, "RUNNING", attempt=1, lease_token="leased", lease_expires_at=now - timedelta(seconds=1))
    job(3, "RUNNING", attempt=1, lease_token="leased", lease_expires_at=now + timedelta(minutes=4))
    job(4, "FAILED", finished_at=now - timedelta(hours=1), error_code="private-secret")
    job(5, "FAILED", finished_at=old)
    job(6, "REJECTED", read_at=recent_read, finished_at=now)
    job(7, "APPLIED", read_at=old, finished_at=now)
    job(8, "CANCELLED", finished_at=now)
    job(9, "FAILED", kind="ROSTER", finished_at=now)
    job(10, "APPLIED", kind="ROW_EDIT", read_at=now, finished_at=now)
    job(11, "QUEUED", attempt=1, dispatch_status="READY", finished_at=now)
    job(12, "QUEUED", dispatch_status="SENT", dispatched_at=now - timedelta(minutes=11))
    result = service(actor)
    attendance = next(row for row in result["jobs"] if row["key"] == "attendance")
    assert (attendance["queued"], attendance["running"], attendance["failed"]) == (3, 2, 1)
    assert attendance["last_success_at"] == recent_read
    assert attendance["last_failure_at"] == now - timedelta(hours=1)
    assert attendance["issues"] == [
        {"code": "queue_backlog", "count": 2},
        {"code": "stalled_jobs", "count": 2},
    ]
    assert "private-secret" not in str(result)


@pytest.mark.parametrize("stage", ["PREVIEW", "PENDING_REVIEW", "CANCELLED"])
def test_completed_source_read_is_not_a_queued_or_failed_business_stage(runtime, stage):
    from modules.annotation.models import AttendanceMonth, AttendanceMonthChange

    actor, person = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    now = timezone.now()
    read_at = now - timedelta(hours=2)
    AttendanceMonthChange.objects.create(
        month=AttendanceMonth.objects.create(owner_pm=person, month=date(2026, 10, 1)),
        actor=actor,
        kind="ONLINE",
        status=stage,
        idempotency_key=uuid4(),
        submitted_at=read_at - timedelta(minutes=1),
        finished_at=now,
        valid_count=1,
        error_count=int(stage == "PREVIEW"),
        source_snapshot={"read_at": read_at.isoformat()},
    )
    attendance = next(item for item in service(actor)["jobs"] if item["key"] == "attendance")
    assert (attendance["queued"], attendance["running"], attendance["failed"]) == (0, 0, 0)
    assert attendance["issues"] == [] and attendance["last_failure_at"] is None
    assert attendance["last_success_at"] == read_at


def test_authorize_before_cache(runtime, monkeypatch):
    actor, _ = runtime

    def reject(*args, **kwargs):
        pytest.fail("Denied request touched runtime cache")

    monkeypatch.setattr(cache, "get", reject)
    with pytest.raises(PermissionDenied):
        service(actor)


def test_cache_failure_is_unknown(runtime, monkeypatch):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)

    def fail(*args, **kwargs):
        raise ConnectionError("private-secret")

    monkeypatch.setattr(cache, "get", fail)
    result = service(actor)
    assert result["consistency"] == "unknown"
    assert (
        next(row for row in result["components"] if row["key"] == "cache")["state"] == "unavailable"
    )
    assert "private-secret" not in str(result)


def test_job_database_failure_remains_unknown(runtime, monkeypatch):
    from django.db import OperationalError

    from modules.annotation.models import ProjectOutputSyncJob

    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)

    def fail(*args, **kwargs):
        raise OperationalError("private-secret")

    monkeypatch.setattr(ProjectOutputSyncJob.objects, "filter", fail)
    result = service(actor)
    output = next(row for row in result["jobs"] if row["key"] == "output")
    assert output["state"] == "unknown"
    assert output["queued"] is None
    assert output["failed"] is None
    assert "private-secret" not in str(result)


def test_summary_cached_for_30_seconds(runtime):
    from modules.annotation.models import AttendanceMonth, AttendanceMonthChange
    from modules.annotation.use_cases.runtime_job_summary import CACHE_KEY

    actor, person = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    first = service(actor)
    AttendanceMonthChange.objects.create(
        actor=actor,
        month=AttendanceMonth.objects.create(owner_pm=person, month=date(2026, 10, 1)),
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
    )
    second = service(actor)
    assert first["jobs"] == second["jobs"]
    cache.delete(CACHE_KEY)
    assert next(job for job in service(actor)["jobs"] if job["key"] == "attendance")["queued"] == 1


@pytest.mark.parametrize(
    "value,expected",
    [
        ("release-1.2", "release-1.2"),
        ("abc1234-dirty", "abc1234-dirty"),
        ("https://secret/token", None),
        ("", None),
        ("x" * 129, None),
        ("版本", None),
        ("unknown", None),
    ],
)
def test_revision_identifier_validation(value, expected):
    from importlib import import_module

    try:
        metadata = import_module("erp_server.runtime_metadata")
    except ModuleNotFoundError:
        pytest.fail("Startup revision metadata resolver must exist")
    assert metadata.safe_identifier(value) == expected


def test_recovered_output_failures_are_history_not_current_issue(runtime):
    from modules.annotation.models import Customer, Project, ProjectOutputSyncJob

    actor, person = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    project = Project.objects.create(
        project_code="RUNTIME-1",
        project_name="Runtime",
        pm=person,
        customer=Customer.objects.create(customer_name="Runtime"),
    )
    now = timezone.now()
    for status, minutes in [("FAILED", 30), ("SUCCEEDED", 10)]:
        ProjectOutputSyncJob.objects.create(
            project=project,
            actor=actor,
            date_from=now.date(),
            date_to=now.date(),
            source_version=1,
            logical_source_id="source-one",
            status=status,
            error_code="source_permission_denied" if status == "FAILED" else "",
            finished_at=now - timedelta(minutes=minutes),
        )
    output = next(row for row in service(actor)["jobs"] if row["key"] == "output")
    assert output["failed"] == 1
    assert output["last_success_at"] > output["last_failure_at"]
    assert output["issues"] == []


def test_django_grant_is_not_granular_permission(runtime):
    actor, _ = runtime
    activate_granular_permissions()
    actor.user_permissions.add(Permission.objects.get(codename="view_system_status"))
    with pytest.raises(PermissionDenied):
        service(actor)


def test_integration_principal_denied_despite_stale_superuser_flag(runtime):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_integration_principal=True, password="!runtime")
    actor.is_superuser = True
    with pytest.raises(PermissionDenied):
        service(actor)


def test_route_observation_has_no_active_external_probes(runtime, monkeypatch):
    import subprocess

    from erp_server.celery import app

    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)

    def forbidden(*args, **kwargs):
        pytest.fail("Runtime observation initiated an external probe")

    monkeypatch.setattr(subprocess, "check_output", forbidden)
    monkeypatch.setattr(app.control, "inspect", forbidden)
    monkeypatch.setattr(app, "send_task", forbidden)
    heartbeat("worker")
    heartbeat("beat")
    assert service(actor)["consistency"] == "match"


@pytest.mark.parametrize(
    "extra", [{"revision": None}, {"revision": "https://private-secret"}, {"config_version": ""}]
)
def test_missing_or_invalid_heartbeat_metadata_is_unknown(runtime, extra):
    actor, _ = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    heartbeat("worker", **extra)
    heartbeat("beat")
    result = service(actor)
    worker = next(row for row in result["components"] if row["key"] == "project_worker")
    assert worker["state"] == "unknown"
    assert result["consistency"] == "unknown"
    assert "private-secret" not in str(result)


def test_runtime_permission_catalog_and_converter_are_explicit():
    from modules.iam.permission_catalog import BUSINESS_CATALOG, LEGACY_CATALOG
    from modules.iam.use_cases import permission_conversion as conversion

    definition = BUSINESS_CATALOG[PERMISSION]
    assert definition.integration_status == "integrated"
    assert definition.supported_scopes == ("all",)
    coverage = conversion.converter_coverage()
    assert PERMISSION in coverage["manual_only_operations"]
    assert PERMISSION not in coverage["implemented_operations"]
    assert not coverage["missing_operations"]
    for legacy in LEGACY_CATALOG:
        assert PERMISSION not in {
            code for code, _ in conversion.mapped_operations(legacy, "all", "allow")
        }


@pytest.mark.parametrize("kind", ["output", "attendance"])
def test_task_aggregate_bounds_history_and_uses_runtime_index(runtime, kind):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import (
        AttendanceMonth,
        AttendanceMonthChange,
        Customer,
        Project,
        ProjectOutputSyncJob,
    )

    actor, person = runtime
    User.objects.filter(pk=actor.pk).update(is_superuser=True)
    now = timezone.now()
    old = now - timedelta(days=90)
    project = Project.objects.create(
        project_code="RUNTIME-SQL",
        project_name="Runtime SQL",
        pm=person,
        customer=Customer.objects.create(customer_name="Runtime SQL"),
    )
    month = AttendanceMonth.objects.create(owner_pm=person, month=now.date().replace(day=1))
    model, expected_index = {
        "output": (ProjectOutputSyncJob, "out_job_state_finished_idx"),
        "attendance": (AttendanceMonthChange, "att_month_read_finished_idx"),
    }[kind]

    def task(state, finished_at):
        values = dict(actor=actor, status=state, finished_at=finished_at)
        if kind == "output":
            values.update(
                project=project,
                date_from=now.date(),
                date_to=now.date(),
                source_version=1,
                logical_source_id="runtime-sql",
            )
        else:
            values.update(month=month, submitted_at=old, kind="ONLINE", idempotency_key=uuid4())
            if state == "APPLIED":
                values["source_snapshot"] = {"read_at": finished_at.isoformat()}
        return model(**values)

    # A sparse current window among representative lifetime history must have a
    # real index access path, not just FILTER clauses on a lifetime aggregate.
    model.objects.bulk_create([task("FAILED", old) for _ in range(4096)])
    model.objects.bulk_create(
        [
            task("FAILED", now - timedelta(hours=1)),
            task("SUCCEEDED" if kind == "output" else "APPLIED", now - timedelta(hours=2)),
            task("QUEUED", None),
        ]
    )
    if kind == "output":
        model.objects.filter(status="QUEUED").update(requested_at=old)
    table = connection.ops.quote_name(model._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE " + table)
    with CaptureQueriesContext(connection) as queries:
        result = service(actor)
    statements = [q["sql"] for q in queries if f"FROM {table}" in q["sql"] and "COUNT(" in q["sql"]]
    assert len(statements) == 1
    sql = statements[0]
    outer_source = sql.partition(f"FROM {table}")[2]
    assert " WHERE " in outer_source, "Aggregate must bound source rows outside FILTER"
    assert '"status"' in outer_source
    if kind == "attendance":
        assert '"kind"' in outer_source and "ONLINE" in outer_source
    assert '"finished_at"' in outer_source
    with connection.cursor() as cursor:
        indexes = connection.introspection.get_constraints(cursor, model._meta.db_table)
        assert indexes[expected_index]["columns"] == ["status", "finished_at"]
        cursor.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql)
        plan = cursor.fetchone()[0][0]["Plan"]
    pending = [plan]
    used_indexes = set()
    while pending:
        node = pending.pop()
        if "Index Name" in node:
            used_indexes.add(node["Index Name"])
        pending.extend(node.get("Plans", []))
    assert expected_index in used_indexes, plan
    job_key = "output" if kind == "output" else "attendance"
    summary = next(row for row in result["jobs"] if row["key"] == job_key)
    assert summary["queued"] == 1
    assert summary["failed"] == 1
    assert summary["last_failure_at"] == now - timedelta(hours=1)
    assert summary["last_success_at"] == now - timedelta(hours=2)
