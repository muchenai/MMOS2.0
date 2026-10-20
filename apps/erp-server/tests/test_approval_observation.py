"""长连接观察接收不能扩大为业务写授权；数据库是真实隔离 PostgreSQL。"""

import json
import time
from datetime import timedelta

import pytest
from django.utils import timezone

from modules.hr.models import PersonnelChange
from modules.integration import services
from modules.integration.models import IntegrationInboxEvent
from test_approval_event_verifier import envelope
from test_approval_inbox import approval_config, ingest  # noqa: F401 -- pytest fixture
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline  # noqa: F401 -- pytest fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def observation_config(request, settings, monkeypatch):
    config = request.getfixturevalue("approval_config")
    instant = time.time()
    monkeypatch.setattr(time, "time", lambda: instant)
    settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED = True
    settings.FEISHU_CLIENT_SECRET = "synthetic-app-secret"
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = False
    config.authority_mode = "INITIALIZING"
    config.approval_enabled = False
    config.read_enabled = True
    config.save()
    return config


def event_body(*, event_id="observe-1", status="APPROVED", **fields):
    value = envelope()
    now = int(time.time())
    value.update(ts=str(now), uuid=event_id)
    value["event"].update(status=status, operate_time=str(now * 1000))
    value["event"].update(fields)
    return json.dumps(value).encode()


def observe(body):
    receiver = getattr(services, "observe_approval_event", None)
    assert callable(receiver), "缺少仅观察的长连接接收服务"
    return receiver(body)


def test_hr_app_cutover_rejects_old_app_but_accepts_hr_observations(observation_config, settings):
    from modules.integration.models import FeishuSyncConfig

    source = observation_config
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_hr_new"
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr-secret"
    target = FeishuSyncConfig.objects.create(
        app_id="cli_hr_new",
        tenant=source.tenant,
        company=source.company,
        read_enabled=True,
    )
    with pytest.raises(ValueError):
        observe(event_body())
    row = observe(event_body(app_id="cli_hr_new"))
    assert row.config_id == target.pk
    assert row.status == "OBSERVED"
    assert not PersonnelChange.objects.exists()


def test_observe_in_initializing_is_idempotent_without_authority_or_hr_writes(observation_config):
    body = event_body()
    first = observe(body)
    second = observe(body)
    assert first.pk == second.pk
    assert first.status == "OBSERVED"
    assert first.transport == "SDK_WEBSOCKET"
    assert first.details == {}
    assert first.config_id == observation_config.pk
    assert first.verified_at is not None
    assert first.enqueue_attempts == first.attempt_count == 0
    assert IntegrationInboxEvent.objects.count() == 1
    assert not PersonnelChange.objects.exists()
    observation_config.refresh_from_db()
    assert observation_config.authority_mode == "INITIALIZING"
    assert not observation_config.approval_enabled


def test_execution_dispatch_is_post_commit_and_does_not_promote_receipt(
    observation_config,
    settings,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    from modules.integration.use_cases import approval_observation

    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = False
    queued = []
    monkeypatch.setattr(approval_observation, "_dispatch_execution_observation", queued.append)
    with django_capture_on_commit_callbacks(execute=True):
        row = observe(event_body(event_id="execution-callback"))
        observe(event_body(event_id="execution-callback"))
        assert queued == []
    assert queued == [row.pk]
    row.refresh_from_db()
    assert row.status == "OBSERVED" and row.attempt_count == 0 and row.details == {}
    assert not PersonnelChange.objects.exists()


@pytest.mark.parametrize(
    "fields",
    [
        {"app_id": "wrong"},
        {"tenant_key": "wrong"},
        {"approval_code": "unknown"},
        {"instance_code": ""},
        {"operate_time": True},
        {"operate_time": str(10**16)},
        {"type": "im.message.receive_v1"},
    ],
)
def test_invalid_event_cannot_create_observation(observation_config, fields):
    with pytest.raises(ValueError):
        observe(event_body(**fields))
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.parametrize(
    "body",
    [b"{}", b'{"uuid":"x","uuid":"y"}', b"x" * 262145, {"verified": True}],
    ids=["empty", "duplicate-key", "too-large", "self-reported"],
)
def test_malformed_or_self_reported_input_writes_nothing(observation_config, body):
    with pytest.raises(ValueError):
        observe(body)
    assert not IntegrationInboxEvent.objects.exists()


@pytest.mark.parametrize("disabled", ["switch", "read", "tenant", "company"])
def test_disabled_configuration_cannot_receive(observation_config, settings, disabled):
    if disabled == "switch":
        settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED = False
    elif disabled == "read":
        observation_config.read_enabled = False
        observation_config.save()
    elif disabled == "tenant":
        observation_config.tenant.status = "INACTIVE"
        observation_config.tenant.save()
    else:
        observation_config.company.status = "INACTIVE"
        observation_config.company.save()
    with pytest.raises(ValueError):
        observe(event_body())
    assert not IntegrationInboxEvent.objects.exists()


def test_same_uuid_changed_business_payload_never_overwrites(observation_config):
    row = observe(event_body())
    with pytest.raises(ValueError, match="approval_observation_conflict"):
        observe(event_body(status="REJECTED"))
    row.refresh_from_db()
    assert row.approval_status == "APPROVED"
    assert IntegrationInboxEvent.objects.count() == 1


def test_observation_stays_inert_even_if_all_processing_gates_open(observation_config, settings):
    row = observe(event_body())
    observation_config.authority_mode = "ERP"
    observation_config.approval_enabled = True
    observation_config.save()
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    # A manual config-version alignment still must not promote this record.
    IntegrationInboxEvent.objects.filter(pk=row.pk).update(
        config_version=observation_config.version,
        updated_at=timezone.now() - timedelta(minutes=10),
    )
    services.process_approval_inbox_event(row.pk)
    services.process_approval_inbox_event(row.pk, due=True)
    assert services.recover_approval_events() == 0
    from modules.integration.use_cases.approval_recovery import enqueue_approval_event

    enqueue_approval_event(row.pk)
    row.refresh_from_db()
    assert row.status == "OBSERVED"
    assert row.attempt_count == row.enqueue_attempts == 0
    assert not PersonnelChange.objects.exists()


def test_observed_notification_cannot_supersede_existing_executable_event(
    observation_config, settings
):
    observation_config.authority_mode = "ERP"
    observation_config.approval_enabled = True
    observation_config.save()
    executable = ingest(*signed_request(event_id="executable"))
    observe(event_body(event_id="only-observation", status="CANCELED"))
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    services.process_approval_inbox_event(executable.pk)
    executable.refresh_from_db()
    assert executable.status == "CONFLICT"  # No execution authority, not IGNORED_STALE.
    assert executable.error_code == "approval_authority_denied"


def test_cross_transport_duplicate_never_promotes_an_observation(observation_config):
    row = observe(event_body(event_id="same-id"))
    observation_config.authority_mode = "ERP"
    observation_config.approval_enabled = True
    observation_config.save()
    again = ingest(*signed_request(event_id="same-id"))
    assert again.pk == row.pk
    row.refresh_from_db()
    assert row.status == "OBSERVED"
    assert row.transport == "SDK_WEBSOCKET"


def test_observation_cannot_be_promoted_by_database_update(observation_config):
    from django.db import IntegrityError, transaction

    row = observe(event_body())
    with pytest.raises(IntegrityError), transaction.atomic():
        IntegrationInboxEvent.objects.filter(pk=row.pk).update(status="RECEIVED")
    row.refresh_from_db()
    assert row.status == "OBSERVED"


def test_mixed_v2_envelope_cannot_be_misclassified_as_v1(observation_config):
    value = json.loads(event_body())
    value["schema"] = "2.0"
    with pytest.raises(ValueError):
        observe(json.dumps(value).encode())
    assert not IntegrationInboxEvent.objects.exists()


def test_observed_cancellation_cannot_block_due_authorized_change(request, settings, monkeypatch):
    state = request.getfixturevalue("pipeline")
    settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED = True
    settings.FEISHU_CLIENT_SECRET = "synthetic-app-secret"
    state["config"].read_enabled = True
    state["config"].save()
    original = ingest(*signed_request(event_id="due-original"))
    services.process_approval_inbox_event(original.pk)
    change = PersonnelChange.objects.get(source_event=original)
    observed = observe(event_body(event_id="observed-cancel", status="CANCELED"))
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    services.process_due_approval_changes()
    change.refresh_from_db()
    observed.refresh_from_db()
    assert change.status == "APPLIED"
    assert observed.status == "OBSERVED"
    assert observed.attempt_count == 0


def test_migration_only_marks_existing_signed_approval_history(observation_config):
    import importlib

    from django.apps import apps
    from django.db import connection

    observation_config.authority_mode = "ERP"
    observation_config.approval_enabled = True
    observation_config.save()
    signed = ingest(*signed_request(event_id="old-signed"))
    IntegrationInboxEvent.objects.filter(pk=signed.pk).update(transport=None)
    legacy = IntegrationInboxEvent.objects.create(event_id="legacy-placeholder")
    observed = observe(event_body())
    migration = importlib.import_module(
        "modules.integration.migrations.0016_approval_observation_transport"
    )
    migration.backfill_http_transport(apps, connection.schema_editor())
    signed.refresh_from_db()
    legacy.refresh_from_db()
    observed.refresh_from_db()
    assert signed.transport == "HTTP_SIGNED"
    assert signed.status == "RECEIVED"
    assert legacy.transport is None
    assert observed.transport == "SDK_WEBSOCKET"
    assert observed.status == "OBSERVED"


def test_schema_rollback_refuses_to_expose_observed_events_to_old_worker(observation_config):
    import importlib

    from django.apps import apps
    from django.db import connection
    from django.db.migrations.exceptions import IrreversibleError

    row = observe(event_body())
    migration = importlib.import_module(
        "modules.integration.migrations.0016_approval_observation_transport"
    )
    reverse = getattr(migration, "guard_observation_rollback", None)
    assert callable(reverse), "回滚必须保护仅观察事件不进入旧 Worker"
    with pytest.raises(IrreversibleError):
        reverse(apps, connection.schema_editor())
    row.refresh_from_db()
    assert row.status == "OBSERVED"
    assert row.transport == "SDK_WEBSOCKET"
