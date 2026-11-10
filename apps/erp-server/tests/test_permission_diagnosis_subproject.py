"""Real child/composite approval paths keep diagnosis separate from execution."""

import json
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.models import ProjectInitiationRequest
from modules.annotation.tests.test_subproject_reviews import (
    review_fixture as review_fixture,
)
from modules.annotation.tests.test_subproject_reviews import (
    subproject_fixture as subproject_fixture,
)
from modules.annotation.use_cases.applications import application_review_decision
from modules.approval import services as approvals
from modules.approval.models import ApprovalTask
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def evaluator():
    return User.objects.create(username="child-diagnosis-admin", is_superuser=True)


def composite(f, evaluator):
    data = dict(
        version=0,
        mode="REQUIRED",
        person_ids=[f.reviewer_person.pk],
        departments=[],
        reason="诊断组合审批测试",
    )
    preview = approvals.preview_quotation_policy(evaluator, "SUBPROJECT_INITIAL", data)
    approvals.save_quotation_policy(
        evaluator, "SUBPROJECT_INITIAL", data | {"preview_token": preview["preview_token"]}
    )
    submitted = f.submit()
    application = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    task = ApprovalTask.objects.get(pk=submitted["todo_id"])
    assert task.quotation_policy_version_id is not None
    return application, task


def diagnose(evaluator, subject, application, action):
    return services.permission_diagnosis_facts(
        evaluator,
        subject,
        object_type="application",
        object_id=application.pk,
        operation="application." + action,
    )


def by_key(result, key):
    return next(row for row in result["checks"] if row["key"] == key)


def test_composite_approval_facts_are_read_only_and_include_frozen_versions(
    review_fixture, evaluator
):
    f = review_fixture
    application, task = composite(f, evaluator)
    with CaptureQueriesContext(connection) as queries:
        approve = diagnose(evaluator, f.reviewer, application, "approve")
        returned = diagnose(evaluator, f.reviewer, application, "return")
    assert approve["qualified"] is True and returned["qualified"] is True
    assert approve["assigned"] is True and returned["assigned"] is True
    assert "business.project_construction" in approve["pending_checks"]
    assert "business.project_construction" not in returned["pending_checks"]
    assert "concurrency.review_idempotency" in returned["pending_checks"]
    assert by_key(approve, "approval.frozen_candidate")["state"] == "pass"
    assert by_key(approve, "approval.current_candidate")["state"] == "pass"
    assert {
        "kind": "quotation_policy",
        "id": task.quotation_policy_version_id,
        "version": 1,
    } in approve["versions"]
    assert {
        "kind": "approval_assignment",
        "id": task.assignments.get().pk,
        "version": 1,
    } in approve["versions"]
    assert {"kind": "approval_task", "id": task.pk, "version": task.round} in approve["versions"]
    assert "2.125000" not in json.dumps(approve)
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)
    application.refresh_from_db()
    task.refresh_from_db()
    assert application.status == "SUBMITTED" and application.project_id is None
    assert task.status == "PENDING"


@pytest.mark.parametrize("subproject_fixture", ["GRANULAR"], indirect=True)
@pytest.mark.parametrize("granted_action", ["approve", "return"])
def test_composite_operation_permissions_remain_independent(
    review_fixture, evaluator, granted_action
):
    f = review_fixture
    application, _ = composite(f, evaluator)
    User.objects.filter(pk=f.reviewer.pk).update(is_superuser=False)
    f.reviewer.refresh_from_db()
    for code in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(f.reviewer_person, "annotation." + code)
    for code in ("view_application", granted_action + "_application"):
        grant_operation(f.reviewer_person, "annotation." + code, "assigned")
    for action in ("approve", "return"):
        result = diagnose(evaluator, f.reviewer, application, action)
        assert result["qualified"] is (action == granted_action)
        assert (
            result["qualified"]
            == application_review_decision(f.reviewer, application, action + "_application").allowed
        )
        assert by_key(result, "approval.frozen_candidate")["state"] == "pass"
        assert by_key(result, "approval.current_candidate")["state"] == "pass"


def test_inactive_frozen_reviewer_keeps_historical_membership_but_loses_qualification(
    review_fixture, evaluator
):
    f = review_fixture
    application, task = composite(f, evaluator)
    User.objects.filter(pk=f.reviewer.pk).update(is_active=False)
    result = diagnose(evaluator, f.reviewer, application, "return")
    assert result["qualified"] is False and result["assigned"] is False
    assert by_key(result, "approval.frozen_candidate")["state"] == "pass"
    assert by_key(result, "approval.current_candidate")["state"] == "fail"
    assert {"kind": "approval_task", "id": task.pk, "version": 1} in result["versions"]


def test_pre_policy_child_return_does_not_require_creator_identity_or_project_construction(
    review_fixture, evaluator
):
    f = review_fixture
    submitted = f.legacy_submit()
    application = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    User.objects.filter(pk=f.creator.pk).update(is_active=False)
    result = diagnose(evaluator, f.reviewer, application, "return")
    assert result["qualified"] is True
    assert "business.project_construction" not in result["pending_checks"]
    with CaptureQueriesContext(connection) as queries:
        approve = diagnose(evaluator, f.reviewer, application, "approve")
    assert approve["qualified"] is True
    assert "business.project_construction" in approve["pending_checks"]
    assert all(row["sql"].lstrip().upper().startswith("SELECT") for row in queries)
    returned = services.review_subproject_application(
        f.reviewer,
        application.pk,
        {
            "version": application.version,
            "decision": "RETURN",
            "reason": "补充资料",
            "idempotency_key": str(uuid4()),
        },
    )
    assert returned["status"] == "RETURNED"
