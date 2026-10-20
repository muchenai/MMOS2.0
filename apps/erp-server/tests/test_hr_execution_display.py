"""Execution projections preserve receipt history and object scope before pagination."""

from datetime import timedelta

import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.integration import services
from modules.integration.models import ApprovalExecutionJob, ApprovalExecutionPolicy
from test_hr_display import allow, event, map_person, metadata_client
from test_hr_display import roster as display_roster  # noqa: F401
from test_sync_queries import sync_roster  # noqa: F401

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/approvals"


@pytest.fixture
def roster(request):
    return request.getfixturevalue("display_roster")


def job_for(r, row, state="WAITING", error=""):
    policy, _ = ApprovalExecutionPolicy.objects.get_or_create(
        config=r.config,
        defaults={"started_at": timezone.now() - timedelta(hours=1)},
    )
    return ApprovalExecutionJob.objects.create(
        policy=policy,
        config=r.config,
        instance_code=row.instance_code,
        approval_code=row.approval_code,
        observation=row,
        state=state,
        source_created_at=timezone.now(),
        effective_at=timezone.now() + timedelta(days=1),
        error_code=error,
    )


def test_execution_job_state_is_filtered_and_counted_before_pagination(roster):
    r = roster
    allow(r)
    older = event(r, instance="before-cutoff")
    job_for(r, older, state="BEFORE_CUTOFF", error="approval_before_activation")
    event(r, instance="newer-observation")
    response = r.client.get(BASE, {"erp_status": "BEFORE_CUTOFF", "limit": 1})
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert data["summary"] == {"BEFORE_CUTOFF": 1}
    assert data["items"][0]["instance_code"] == "before-cutoff"
    assert "启用" in data["items"][0]["execution_error"]
    assert data["statistics"]["observed"] == 0


def test_detail_displays_job_state_without_rewriting_observed_timeline(roster):
    r = roster
    allow(r)
    row = event(r)
    job = job_for(r, row, state="PENDING_APPROVAL")
    detail = r.client.get(f"{BASE}/{row.instance_code}").json()
    assert detail["erp_status"] == "PENDING_APPROVAL"
    assert detail["execution_job_id"] == job.pk
    assert detail["execution_started_at"] is not None
    assert detail["timeline"][0]["erp_status"] == "OBSERVED"
    row.refresh_from_db()
    assert row.status == "OBSERVED"


def test_error_projection_drops_arbitrary_upstream_text(roster):
    r = roster
    allow(r)
    row = event(r)
    job_for(r, row, state="FAILED", error="private-token-and-form-body")
    data = r.client.get(BASE).json()
    assert "private-token-and-form-body" not in str(data)
    assert data["items"][0]["execution_error"]


def test_job_state_never_expands_department_scope(roster, settings):
    r = roster
    allow(r, "all", "department")
    visible = event(r)
    hidden = event(r, instance="hidden-job")
    map_person(r)
    map_person(r, r.outsider, "ou_hidden")
    services.enrich_approval_display(visible.pk, client=metadata_client(settings))
    # No current subject proof for the hidden receipt, so restricted readers cannot see its job.
    job_for(r, hidden, state="FAILED", error="approval_read_unavailable")
    data = r.client.get(BASE, {"erp_status": "FAILED"}).json()
    assert data["count"] == 0
    assert data["summary"] == {}
    assert r.client.get(f"{BASE}/hidden-job").status_code == 404


def test_execution_retry_is_disabled_without_configuration_permission(roster):
    r = roster
    allow(r)
    row = event(r)
    job_for(r, row, state="FAILED", error="approval_read_unavailable")
    assert r.client.get(BASE).json()["items"][0]["can_retry_execution"] is False


def test_execution_retry_button_requires_current_permission_and_retryable_policy(roster, settings):
    from modules.iam.models import User

    r = roster
    allow(r)
    grant_operation(r.person, "integration.configure_hr_approvals")
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    row = event(r)
    job = job_for(r, row, state="FAILED", error="approval_read_unavailable")
    principal = User(username="display-test-principal", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    job.policy.enabled = True
    job.policy.principal = principal
    job.policy.valid_until = timezone.now() + timedelta(days=1)
    job.policy.save()
    assert r.client.get(BASE).json()["items"][0]["can_retry_execution"] is True
    grant_operation(r.person, "integration.configure_hr_approvals", "all", effect="deny")
    assert r.client.get(BASE).json()["items"][0]["can_retry_execution"] is False
