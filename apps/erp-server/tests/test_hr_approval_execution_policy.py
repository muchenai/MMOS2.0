"""Approval execution is a separate, disabled-by-default policy, not a directory switch."""

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.integration import models


def test_execution_has_separate_persistent_policy_and_job():
    assert hasattr(models, "ApprovalExecutionPolicy")
    assert hasattr(models, "ApprovalExecutionJob")
    assert models.ApprovalExecutionPolicy._meta.get_field("enabled").default is False
    assert models.IntegrationInboxEvent.Transport.API_CONFIRMED == "API_CONFIRMED"


@pytest.fixture
def setup(settings):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.iam.models import FeishuIdentity

    # Transactional websocket tests flush migration-owned permissions; restore this
    # test's catalog entry without granting it to the actor.
    Permission.objects.get_or_create(
        content_type=ContentType.objects.get_for_model(models.IntegrationSyncBatch),
        codename="view_approval_events",
        defaults={"name": "查看人事审批"},
    )

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="hr-execution")
    company = attach_company_fixture(person)
    settings.FEISHU_HR_APP_ID = "hr-execution-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    tenant = models.FeishuTenant.objects.create(tenant_key="test-tenant")
    config = models.FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        tenant=tenant,
        company=company,
        read_enabled=True,
    )
    models.FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=tenant,
        person=person,
        open_id="ou_policy_employee",
        employee_no_snapshot=person.employee_no,
    )
    client = Client()
    client.force_login(actor)
    identity = FeishuIdentity.objects.get(user=actor)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return actor, person, config, client


BASE = "/api/v1/integrations/feishu/approval-execution/configurations"


def enable(client, config, *, version=0, key="enable", **extra):
    return client.put(
        BASE + f"/{config.pk}",
        {
            "version": version,
            "enabled": True,
            "enabled_types": ["PROBATION_CONVERSION"],
            "valid_until": (timezone.now() + timedelta(days=30)).isoformat(),
            "idempotency_key": key,
            **extra,
        },
        content_type="application/json",
    )


@pytest.mark.django_db
def test_activation_is_separate_from_directory_and_uses_noninteractive_authority(setup):
    from modules.iam.models import IntegrationAuthorityGrant

    actor, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    before = timezone.now()
    response = enable(client, config)
    assert response.status_code == 200, response.content
    row = models.ApprovalExecutionPolicy.objects.get(config=config)
    assert row.enabled and before <= row.started_at <= timezone.now()
    config.refresh_from_db()
    assert config.authority_mode == "INITIALIZING"
    assert config.approval_enabled is False and config.writeback_enabled is False
    principal = row.principal
    assert principal.is_integration_principal and not principal.is_superuser
    assert not principal.is_staff and not principal.has_usable_password()
    assert not principal.groups.exists() and not principal.user_permissions.exists()
    assert list(
        IntegrationAuthorityGrant.objects.filter(principal=principal, is_active=True).values_list(
            "operation", flat=True
        )
    ) == ["PROBATION_CONVERSION"]
    assert not models.ApprovalEvidence.objects.exists()


@pytest.mark.django_db
def test_ungranted_users_cannot_read_or_enable_execution(setup):
    _, _, config, client = setup
    assert client.get(BASE).status_code == 403
    assert enable(client, config).status_code == 403
    assert not models.ApprovalExecutionPolicy.objects.exists()


@pytest.mark.django_db
def test_cutoff_is_not_client_editable_and_versions_are_checked(setup):
    _, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    assert enable(client, config, started_at="2000-01-01T00:00:00Z").status_code == 422
    first = enable(client, config)
    assert first.status_code == 200, first.content
    assert enable(client, config, key="stale").status_code == 409
    paused = enable(client, config, version=first.json()["version"], key="pause", enabled=False)
    assert paused.status_code == 200
    assert paused.json()["started_at"] == first.json()["started_at"]


@pytest.mark.django_db
def test_transfer_cannot_enable_without_target_mappings(setup):
    _, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    response = enable(client, config, enabled_types=["POSITION_TRANSFER"])
    assert response.status_code == 409
    assert not models.ApprovalExecutionPolicy.objects.filter(enabled=True).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "gate,value",
    [("FEISHU_APPROVAL_PROCESSING_ENABLED", False), ("FEISHU_APPROVAL_APP_PROFILE", "login")],
)
def test_preflight_and_configuration_report_complete_runtime_gate(setup, settings, gate, value):
    _, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    setattr(settings, gate, value)
    assert client.get(BASE).json()["items"][0]["runtime_enabled"] is False
    assert (
        client.get(BASE + f"/{config.pk}/preflight?enabled_types=PROBATION_CONVERSION").json()[
            "can_enable"
        ]
        is False
    )
    assert enable(client, config).status_code == 409


@pytest.mark.django_db
def test_failed_first_read_can_retry_idempotently_but_before_cutoff_cannot(
    setup, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration import services
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    _, person, config, client = setup
    for code in [
        "integration.configure_hr_approvals",
        "integration.view_approval_events",
        "hr.view_people",
    ]:
        grant_operation(person, code)
    assert enable(client, config).status_code == 200
    policy = models.ApprovalExecutionPolicy.objects.get(config=config)
    job = models.ApprovalExecutionJob.objects.create(
        config=config,
        policy=policy,
        instance_code="failed-first-read",
        approval_code=MAPPINGS["PROBATION_CONVERSION"].approval_code,
        state="FAILED",
        error_code="approval_read_failed",
    )
    published = []
    monkeypatch.setattr(services, "enqueue_approval_execution_job", published.append)
    url = "/api/v1/integrations/feishu/approval-execution/instances/failed-first-read/retry"
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(
            url, {"idempotency_key": "retry-first-read"}, content_type="application/json"
        )
        assert response.status_code == 200, response.content
        repeated = client.post(
            url, {"idempotency_key": "retry-first-read"}, content_type="application/json"
        )
        assert repeated.status_code == 200
    assert published == [job.pk]
    job.refresh_from_db()
    assert job.source_created_at is None and job.state == "PENDING"
    job.state, job.source_created_at = "FAILED", policy.started_at - timedelta(seconds=1)
    job.save()
    blocked = client.post(url, {"idempotency_key": "retry-old"}, content_type="application/json")
    assert blocked.status_code == 409


@pytest.mark.django_db
def test_job_exceptions_require_approval_and_people_read_scopes(setup):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    _, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    assert enable(client, config).status_code == 200
    policy = models.ApprovalExecutionPolicy.objects.get(config=config)
    models.ApprovalExecutionJob.objects.create(
        config=config,
        policy=policy,
        instance_code="no-detail",
        approval_code=MAPPINGS["PROBATION_CONVERSION"].approval_code,
        state="FAILED",
    )
    url = BASE + f"/{config.pk}/jobs"
    assert client.get(url).status_code == 403
    for code in ["integration.view_approval_events", "hr.view_people"]:
        grant_operation(person, code)
    result = client.get(url)
    assert result.status_code == 200, result.content
    assert result.json()["total"] == 1
    assert result.json()["items"][0]["can_retry"] is True


@pytest.mark.django_db
def test_new_type_scan_restarts_at_original_boundary_without_moving_activation(setup):
    _, person, config, client = setup
    grant_operation(person, "integration.configure_hr_approvals")
    first = enable(client, config)
    assert first.status_code == 200
    policy = models.ApprovalExecutionPolicy.objects.get(config=config)
    models.ApprovalExecutionPolicy.objects.filter(pk=policy.pk).update(
        scan_cursor_at=timezone.now(),
        scan_state={"page_token": "previous-type"},
    )
    response = enable(
        client,
        config,
        version=policy.version,
        key="add-resignation",
        enabled_types=["PROBATION_CONVERSION", "RESIGNATION"],
    )
    assert response.status_code == 200, response.content
    policy.refresh_from_db()
    assert response.json()["started_at"] == first.json()["started_at"]
    assert policy.scan_cursor_at == policy.started_at and policy.scan_state == {}


@pytest.mark.django_db
def test_execution_jobs_endpoint_handles_legacy_and_unmapped_approval_codes(setup, settings):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    _, person, config, client = setup
    for code in (
        "integration.configure_hr_approvals",
        "integration.view_approval_events",
        "hr.view_people",
    ):
        grant_operation(person, code)
    assert enable(client, config).status_code == 200
    policy = models.ApprovalExecutionPolicy.objects.get(config=config)
    legacy_code = MAPPINGS["POSITION_TRANSFER"].approval_code
    settings.FEISHU_HR_APPROVAL_OVERRIDES = {
        "POSITION_TRANSFER": {"approval_code": "TEST-TRANSFER-CODE-001"},
    }
    models.ApprovalExecutionJob.objects.create(
        config=config,
        policy=policy,
        instance_code="legacy-job",
        approval_code=legacy_code,
        state="FAILED",
    )
    models.ApprovalExecutionJob.objects.create(
        config=config,
        policy=policy,
        instance_code="unknown-job",
        approval_code="COMPLETELY-UNKNOWN-CODE",
        state="FAILED",
    )
    response = client.get(BASE + f"/{config.pk}/jobs")
    assert response.status_code == 200, response.content
    by_code = {item["instance_code"]: item["approval_type"] for item in response.json()["items"]}
    assert by_code == {"legacy-job": "POSITION_TRANSFER", "unknown-job": "UNKNOWN"}
