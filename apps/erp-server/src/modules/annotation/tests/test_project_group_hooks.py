"""Real manual review transitions and durable feature outbox boundaries."""

from uuid import uuid4

import pytest
from django.db import transaction
from tests.granular_helpers import grant_operation

from modules.annotation import services as annotation
from modules.annotation.models import (
    Project,
    ProjectGroupApprovalEvent,
    ProjectInitiationRequest,
    ProjectRequirement,
)
from modules.integration import services
from modules.integration.models import ProjectGroupRequest
from modules.integration.tests import test_project_groups as group_tests

group_fixture = group_tests.group_fixture
subproject_fixture = group_tests.subproject_fixture
review_fixture = group_tests.review_fixture

pytestmark = pytest.mark.django_db


def ordinary(f):
    for code in ("claim_requirement", "view_available_requirements", "edit_application"):
        grant_operation(
            f.person,
            "annotation." + code,
            "all" if code == "view_available_requirements" else "self",
        )
    requirement = ProjectRequirement.objects.create(
        customer=f.customer,
        name="普通项目",
        business_type="文本",
        is_legacy=False,
        status="AVAILABLE",
        resource_start_date="2026-10-01",
    )
    claimed = annotation.claim_requirement(
        f.creator, requirement.pk, {"version": requirement.version, "idempotency_key": "ordinary"}
    )
    return annotation.submit_application(f.creator, claimed["id"], {"version": claimed["version"]})


def test_ordinary_manual_review_creates_trial_and_single_group_event(group_fixture):
    f = group_fixture
    submitted = ordinary(f)
    assert "main_project_name" not in submitted["snapshot"]
    app = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    assert "main_project_name" not in app.details["submissions"][-1]["group_audience"]
    assert not ProjectGroupRequest.objects.exists()
    approved = annotation.review_application(
        f.reviewer, submitted["id"], {"version": submitted["version"], "decision": "APPROVE"}
    )
    assert Project.objects.get(pk=approved["project_id"]).status == "TRIAL"
    assert ProjectGroupApprovalEvent.objects.count() == 1
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    assert row.group_name == f"主项目客户 · 普通项目 · {approved['project_code']}"


def test_old_pending_without_audience_fails_group_but_approves_business(group_fixture):
    f = group_fixture
    submitted = ordinary(f)
    app = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    del app.details["submissions"][-1]["group_audience"]
    app.save(update_fields=["details"])
    approved = annotation.review_application(
        f.reviewer, app.pk, {"version": submitted["version"], "decision": "APPROVE"}
    )
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert row.state == "FAILED" and row.reason_code == "snapshot_missing"
    assert approved["status"] == "APPROVED"
    assert Project.objects.get(pk=row.project_id).status == "TRIAL"
    assert not f.calls


def test_old_approved_without_feature_event_is_never_backfilled(group_fixture):
    f = group_fixture
    submitted = ordinary(f)
    approved = annotation.review_application(
        f.reviewer, submitted["id"], {"version": submitted["version"], "decision": "APPROVE"}
    )
    ProjectGroupApprovalEvent.objects.all().delete()
    assert services.recover_project_group_deliveries() == 0
    assert not ProjectGroupRequest.objects.filter(project_id=approved["project_id"]).exists()


def test_rollback_discards_event_and_all_callbacks(
    group_fixture, django_capture_on_commit_callbacks
):
    f = group_fixture
    submitted = f.submit()
    with (
        django_capture_on_commit_callbacks(execute=True) as callbacks,
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        f.approve(submitted)
        raise RuntimeError("rollback")
    assert not callbacks
    services.recover_project_group_deliveries()
    assert not ProjectGroupRequest.objects.exists()
    assert ProjectInitiationRequest.objects.get(pk=submitted["id"]).status == "SUBMITTED"


def test_failed_publisher_is_recovered_from_durable_event(
    group_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    f = group_fixture
    original = services.schedule_project_group_creation

    def unavailable(*args, **kwargs):
        raise RuntimeError("simulated unavailable integration")

    monkeypatch.setattr(services, "schedule_project_group_creation", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        approved = f.approve(f.submit())
    assert approved["status"] == "APPROVED"
    assert not ProjectGroupRequest.objects.exists()
    monkeypatch.setattr(services, "schedule_project_group_creation", original)
    services.recover_project_group_deliveries()
    assert ProjectGroupRequest.objects.get(project_id=approved["project_id"]).state == "PENDING"


def test_return_and_withdraw_have_no_group_and_resubmit_freezes_latest(group_fixture):
    f = group_fixture
    submitted = f.submit()
    returned = annotation.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "调整",
            "idempotency_key": str(uuid4()),
        },
    )
    assert services.recover_project_group_deliveries() == 0
    services.update_project_group_configuration(
        f.reviewer,
        f.sync.pk,
        {
            "version": 1,
            "idempotency_key": "disable",
            "enabled": False,
            "person_ids": [f.reviewer_person.pk],
            "department_ids": [f.department.pk],
        },
    )
    second = f.submit(returned)
    approved = f.approve(second)
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert row.approval_round == 2 and row.reason_code == "configuration_missing"


def test_historical_direct_ordinary_does_not_trigger_group(group_fixture):
    f = group_fixture
    submitted = ordinary(f)
    # Preserve the legacy conversion fixture, not the new PM entry which requires review.
    historical = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    historical.details.pop("initiation_entry")
    historical.save(update_fields=["details"])
    f.creator.is_superuser = True
    f.creator.save()
    from django.contrib.auth.models import Group

    from modules.iam.models import ProjectAuthorizationPolicy, RoleProfile

    role = RoleProfile.objects.create(group=Group.objects.create(name="direct-policy"))
    ProjectAuthorizationPolicy.objects.update_or_create(
        pk=1, defaults={"department_id": f.person.organization_id, "role": role}
    )
    approved = annotation.direct_initiate_application(
        f.creator, submitted["id"], {"version": submitted["version"]}
    )
    assert approved["status"] == "APPROVED"
    assert services.recover_project_group_deliveries() == 0
    assert not ProjectGroupRequest.objects.exists()


def test_failed_event_delivery_has_finite_budget_and_visible_result(
    group_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    f = group_fixture
    attempts = []

    def unavailable(*args, **kwargs):
        attempts.append(1)
        raise RuntimeError("unavailable integration")

    monkeypatch.setattr(services, "schedule_project_group_creation", unavailable)
    with django_capture_on_commit_callbacks(execute=True):
        approved = f.approve(f.submit())
    for _ in range(5):
        services.recover_project_group_deliveries()
    assert len(attempts) == 3
    result = services.project_group_result(f.creator, approved["project_id"])
    assert result["state"] == "FAILED"
    assert result["reason"] and not f.calls
