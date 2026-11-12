"""Routing preserves per-person decisions while reading the candidate pool once."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.approval.use_cases.routing import resolve_candidates
from modules.iam import services
from modules.iam.models import LoginGrant
from test_operating_weekly_reports import setup as weekly_setup

setup = weekly_setup

pytestmark = pytest.mark.django_db


def test_supervision_preloaded_managers_cannot_bypass_public_permission(setup):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.services import operating_supervision_business_todos

    pm, person, *_ = setup
    with pytest.raises(PermissionDenied):
        operating_supervision_business_todos(
            pm, managers=[{"pm_id": person.pk, "pm__name": person.name}]
        )


@pytest.mark.parametrize("size", [10, 50])
def test_routing_candidate_pool_has_bounded_queries_and_reloads_revocation(settings, size):
    activate_granular_permissions()
    people = []
    for index in range(size):
        actor, person = create_ready_actor(settings, suffix=f"batch-routing-{index}")
        for operation in ("view_application", "approve_application", "return_application"):
            grant_operation(person, "annotation." + operation, "assigned")
        people.append((actor, person))
    with CaptureQueriesContext(connection) as small:
        first = resolve_candidates(dict(person_ids=[people[0][1].pk], departments=[]), owner_id=-1)
    with CaptureQueriesContext(connection) as large:
        result = resolve_candidates(
            dict(person_ids=[p.pk for _, p in people], departments=[]), owner_id=-1
        )
    assert result[0] == first[0]
    assert len(result) == size and all(row["eligible"] and row["can_approve"] for row in result)
    print(f"routing_candidates size=1/{size} queries={len(small)}/{len(large)}")
    assert len(large) <= len(small) + 3, (len(small), len(large))
    LoginGrant.objects.filter(user=people[0][0]).update(is_active=False)
    result = resolve_candidates(dict(person_ids=[people[0][1].pk], departments=[]), owner_id=-1)
    assert result[0]["exclusion_reason"] == "员工、登录绑定或租户无效"


@pytest.mark.parametrize("granular", [False, True])
def test_project_batch_summary_matches_independent_fresh_decisions(settings, granular):
    if granular:
        activate_granular_permissions()
    actors = [create_ready_actor(settings, suffix=f"summary-{index}")[0] for index in range(3)]
    expected = {
        actor.pk: services.project_authorization_summary(actor, granular=granular)
        for actor in actors
    }
    batch = getattr(services, "project_authorization_summaries", None)
    assert callable(batch), "Missing fresh batched project authorization projection"
    with CaptureQueriesContext(connection) as queries:
        actual = batch(actors, granular=granular)
    assert actual == expected
    assert len(queries) <= 35, len(queries)


@pytest.mark.parametrize(
    "change", ["inactive", "integration", "grant", "resigned", "superuser", "deny"]
)
def test_batch_authorization_keeps_scalar_identity_and_deny_fences(settings, change):
    from modules.iam.models import UserPersonLink

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="batch-fences")
    grant_operation(person, "annotation.view_project", "self")
    grant_operation(person, "annotation.view_application", "assigned")
    if change == "inactive":
        type(actor).objects.filter(pk=actor.pk).update(is_active=False)
    elif change == "integration":
        type(actor).objects.filter(pk=actor.pk).update(
            is_integration_principal=True, password="!synthetic"
        )
    elif change == "grant":
        LoginGrant.objects.filter(user=actor).update(is_active=False)
    elif change == "resigned":
        type(person).objects.filter(pk=person.pk).update(status="RESIGNED")
    elif change == "superuser":
        type(actor).objects.filter(pk=actor.pk).update(is_superuser=True)
        UserPersonLink.objects.filter(user=actor).delete()
    elif change == "deny":
        grant_operation(person, "annotation.view_project", "self", effect="deny")
        grant_operation(person, "annotation.view_application", "assigned", effect="deny")
    expected = services.project_authorization_summary(actor, granular=True)
    assert services.project_authorization_summaries([actor], granular=True)[actor.pk] == expected


def test_supervision_empty_approval_queues_do_not_repeat_per_manager(setup, settings):
    from modules.annotation.models import Project
    from modules.approval.services import project_manager_todos

    _, _, _, _, pmo, project, _ = setup
    with CaptureQueriesContext(connection) as small:
        first = project_manager_todos(pmo)
    for index in range(8):
        _, person = create_ready_actor(settings, suffix=f"supervision-budget-{index}")
        Project.objects.create(
            project_code=f"supervision-budget-{index}",
            project_name=f"Scoped project {index}",
            customer=project.customer,
            pm=person,
            status="OPERATING",
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
    with CaptureQueriesContext(connection) as large:
        actual = project_manager_todos(pmo)
    assert actual == first == {"count": 0, "items": []}
    assert len(large) <= len(small) + 3, (len(small), len(large))


@pytest.mark.parametrize("extra", [8, 48])
def test_supervision_pending_queue_uses_each_manager_scope_and_pages_before_hydration(
    setup, settings, extra
):
    from datetime import date
    from uuid import uuid4

    from django.utils import timezone

    from modules.annotation.models import MonthlyAttendanceSubmission, Project
    from modules.approval.models import ApprovalInstance, ApprovalTask
    from modules.approval.services import project_manager_todos

    pm, person, other, other_person, pmo, project, foreign = setup
    activate_granular_permissions()
    pmo.is_superuser = True
    pmo.save()
    grant_operation(person, "annotation.review_monthly_attendance", "self")
    grant_operation(other_person, "annotation.review_monthly_attendance", "self")
    tasks = []
    for target in (project, foreign):
        submission = MonthlyAttendanceSubmission.objects.create(
            project=target,
            month=date(2026, 11, 1),
            actor=pmo,
            submitted_at=timezone.now(),
            source_kind="MANUAL",
            intent={},
            idempotency_key=uuid4(),
        )
        instance = ApprovalInstance.objects.create(
            approval_type="PROJECT_MONTHLY_ATTENDANCE",
            object_type="monthly_attendance",
            object_id=submission.pk,
        )
        tasks.append(
            ApprovalTask.objects.create(instance=instance, initiator=pmo, status="PENDING")
        )
    with CaptureQueriesContext(connection) as small:
        initial = project_manager_todos(pmo, limit=1)
    assert initial["count"] == 2
    second = project_manager_todos(pmo, offset=1, limit=1)
    assert {(row["pm_id"], row["task_id"]) for row in initial["items"] + second["items"]} == {
        (person.pk, tasks[0].pk),
        (other_person.pk, tasks[1].pk),
    }
    for index in range(extra):
        actor, owner = create_ready_actor(settings, suffix=f"pending-manager-{index}")
        grant_operation(owner, "annotation.review_monthly_attendance", "self")
        Project.objects.create(
            project_code=f"pending-manager-{index}",
            project_name=f"Pending manager {index}",
            customer=project.customer,
            pm=owner,
            status="OPERATING",
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
    with CaptureQueriesContext(connection) as large:
        expanded = project_manager_todos(pmo, limit=1)
    print(f"supervision_pending managers=2/{2 + extra} queries={len(small)}/{len(large)}")
    assert expanded == initial
    assert len(large) <= len(small) + 3, (len(small), len(large))
    grant_operation(person, "annotation.review_monthly_attendance", "all", effect="deny")
    assert project_manager_todos(pmo, pm_id=person.pk)["count"] == 0
