import time
from unittest.mock import Mock

import pytest
from django.db import IntegrityError
from ninja.errors import HttpError

from modules.integration import services
from modules.integration.models import FeishuSyncConfig, FeishuTenant, IntegrationInboxEvent
from modules.organization.models import Organization
from test_approval_event_verifier import APP, KEY, TENANT, TOKEN, encrypted, envelope, headers

pytestmark = pytest.mark.django_db


@pytest.fixture
def approval_config(settings):
    settings.FEISHU_CLIENT_ID = APP
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    settings.FEISHU_EVENT_ENCRYPT_KEY = KEY
    settings.FEISHU_EVENT_VERIFICATION_TOKEN = TOKEN
    company = Organization.objects.create(
        organization_code="approval-company",
        organization_name="合成公司",
        organization_type="COMPANY",
    )
    tenant = FeishuTenant.objects.create(tenant_key=TENANT)
    return FeishuSyncConfig.objects.create(
        app_id=APP, tenant=tenant, company=company, authority_mode="ERP", approval_enabled=True
    )


def request(
    *, event_id="event-1", status="APPROVED", instance_code="instance-1", approval_code=None
):
    value = envelope()
    now = int(time.time())
    value.update(ts=str(now), uuid=event_id)
    value["event"].update(status=status, instance_code=instance_code, operate_time=str(now * 1000))
    if approval_code is not None:
        value["event"]["approval_code"] = approval_code
    body = encrypted(value)
    return body, headers(body, timestamp=str(now))


def ingest(body, h):
    handler = getattr(services, "receive_approval_request", None)
    assert callable(handler), "缺少自行验签的公开接收服务"
    return handler(body, h)


def test_verified_request_is_scoped_and_exact_retry_has_one_receipt(approval_config):
    body, h = request()
    first = ingest(body, h)
    again = ingest(body, h)
    assert first.pk == again.pk
    assert IntegrationInboxEvent.objects.count() == 1
    assert first.config_id == approval_config.pk
    assert first.external_event_id == "event-1"
    assert first.instance_code == "instance-1"
    assert first.approval_status == "APPROVED"
    assert first.verified_at
    assert first.details == {}


def test_status_notifications_for_one_instance_are_separate_events(approval_config):
    first = ingest(*request(event_id="pending", status="PENDING"))
    second = ingest(*request(event_id="approved", status="APPROVED"))
    assert first.pk != second.pk
    assert first.correlation_key == second.correlation_key


def test_same_event_id_different_payload_is_conflict_without_overwrite(approval_config):
    first = ingest(*request())
    with pytest.raises(HttpError) as error:
        ingest(*request(status="REJECTED"))
    assert error.value.status_code == 409
    first.refresh_from_db()
    assert first.approval_status == "APPROVED"
    assert IntegrationInboxEvent.objects.count() == 1


def test_concurrent_duplicate_insert_is_idempotent(approval_config, monkeypatch):
    # Reuse the same event. Rebuilding it across a second boundary changes operate_time.
    body, h = request(event_id="concurrent")
    existing = ingest(body, h)
    manager = IntegrationInboxEvent.objects
    real_filter = manager.filter
    calls = 0

    def filter_with_race(*args, **kwargs):
        nonlocal calls
        calls += 1
        query = real_filter(*args, **kwargs)
        # The first lookup observes no row. A concurrent transaction commits the
        # unique row before the insert raises, so the recovery lookup sees it.
        return query.none() if calls == 1 else query

    monkeypatch.setattr(manager, "filter", filter_with_race)
    monkeypatch.setattr(
        manager,
        "create",
        Mock(side_effect=IntegrityError("duplicate event_id")),
    )

    result = ingest(body, h)

    assert result.pk == existing.pk
    assert calls == 2
    assert IntegrationInboxEvent.objects.count() == 1


@pytest.mark.parametrize("problem", ["signature", "disabled", "initializing", "tenant_disabled"])
def test_invalid_or_disabled_request_writes_nothing(approval_config, problem):
    body, h = request()
    if problem == "signature":
        h["X-Lark-Signature"] = "0" * 64
    elif problem == "tenant_disabled":
        approval_config.tenant.status = "INACTIVE"
        approval_config.tenant.save()
    else:
        setattr(
            approval_config,
            "approval_enabled" if problem == "disabled" else "authority_mode",
            False if problem == "disabled" else "INITIALIZING",
        )
        approval_config.save()
    with pytest.raises((HttpError, ValueError)):
        ingest(body, h)
    assert not IntegrationInboxEvent.objects.exists()


def test_challenge_does_not_create_event(approval_config):
    body = encrypted(dict(type="url_verification", token=TOKEN, challenge="synthetic-challenge"))
    assert ingest(body, {}).challenge == "synthetic-challenge"
    assert not IntegrationInboxEvent.objects.exists()


def test_no_raw_dict_or_self_reported_verified_input(approval_config):
    with pytest.raises((HttpError, ValueError)):
        ingest({"verified": True, **envelope()}, {})
    assert not IntegrationInboxEvent.objects.exists()


def test_no_hr_writes_on_ingestion(approval_config, monkeypatch):
    from modules.hr import services as hr
    from modules.hr.models import EmploymentAssignment, Person, PersonnelChange, ProbationConversion

    write = Mock(side_effect=AssertionError("接收事件不能直接修改 HR"))
    monkeypatch.setattr(hr, "apply_approval_change", write)
    ingest(*request())
    write.assert_not_called()
    assert not Person.objects.exists()
    assert not PersonnelChange.objects.exists()
    assert not EmploymentAssignment.objects.exists()
    assert not ProbationConversion.objects.exists()


def test_queue_failure_preserves_received_event_and_safe_failure_receipt(
    approval_config, settings, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.models import IntegrationSyncFailure

    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True

    def unavailable(*args):
        raise ConnectionError("sensitive-broker-url")

    monkeypatch.setattr("modules.integration.tasks.process_approval_event_task.delay", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        event = ingest(*request())
    event.refresh_from_db()
    assert event.status == "RECEIVED"
    assert event.error_code == "approval_queue_unavailable"
    failure = IntegrationSyncFailure.objects.get(event=event)
    assert failure.details == {}
    assert failure.retryable
