import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.use_cases.operations import work_items
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.approval.services import todo_count
from modules.approval.use_cases import todos
from modules.approval.use_cases.todos import _renewal_tasks
from modules.hr.models import ContractRenewal, Person
from modules.iam.models import User
from modules.iam.services import read_scope
from modules.iam.use_cases import project_authorization
from test_approval_read_performance import approval_context
from test_operating_todo_ownership import queues as owner_queues
from test_operating_todo_ownership import setup as owner_setup

queues = owner_queues
setup = owner_setup

pytestmark = pytest.mark.django_db


def test_badge_skips_absent_task_types_and_refreshes_pending_approvals(settings, mocker):
    actor, _, _, tasks = approval_context(settings, True)
    renewal = mocker.spy(todos, "_renewal_tasks")
    instance = ApprovalInstance.objects.create(approval_type="LEGACY_OTHER")
    ApprovalTask.objects.create(instance=instance, status="PENDING", round=1)

    assert todo_count(actor) == {"count": 2}
    ApprovalTask.objects.filter(pk__in=[t.pk for t in tasks]).update(status="APPROVED")
    assert todo_count(actor) == {"count": 0}
    assert renewal.call_count == 0


def test_empty_approval_queue_preserves_legacy_permission_denial(settings):
    actor, _, _, _ = approval_context(settings, False)
    ApprovalTask.objects.update(status="APPROVED")
    actor.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        todo_count(actor)


def test_pending_types_do_not_grant_access_across_tenants(settings):
    actor, _, _, _ = approval_context(settings, True)
    assert todo_count(actor) == {"count": 2}
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["different-tenant"]
    assert todo_count(actor) == {"count": 0}


def test_empty_approval_queue_preserves_training_access_cutoff(settings, mocker):
    settings.HR_ONBOARDING_ENABLED = True
    actor, _, _, _ = approval_context(settings, True)
    ApprovalTask.objects.update(status="APPROVED")
    mocker.patch("modules.iam.services.person_access_ended", return_value=True)
    with pytest.raises(PermissionDenied):
        todo_count(actor)


def test_badge_without_request_middleware_reuses_permissions_across_its_five_sources(queues):
    actor = queues[3]
    with read_scope(), CaptureQueriesContext(connection) as scoped:
        expected = todo_count(actor)
    with CaptureQueriesContext(connection) as standalone:
        assert todo_count(actor) == expected == {"count": 1}
    assert len(standalone) <= len(scoped)


def test_badge_reuses_one_fresh_permission_context(queues, mocker):
    actor = queues[3]
    context = mocker.spy(project_authorization, "evaluation_context")
    assert todo_count(actor)["count"] == 1
    assert context.call_count == 1
    context.reset_mock()
    assert todo_count(actor)["count"] == 1
    assert context.call_count == 1


def test_operating_count_does_not_build_week_or_item_projections(queues, mocker):
    actor = queues[3]
    weeks = mocker.spy(work_items, "project_week_scopes")
    projection = mocker.spy(work_items, "issue_result")
    assert services.operating_issue_count(actor) == 1
    assert weeks.call_count == 0
    assert projection.call_count == 0


def test_next_badge_call_observes_owner_change(queues):
    actor, project = queues[3], queues[6]
    assert todo_count(actor)["count"] == 1
    project.pm = queues[1]
    project.save(update_fields=["pm"])
    assert todo_count(actor)["count"] == 0


def test_pending_renewal_queries_are_bounded_with_or_without_open_tasks():
    actor = User.objects.create(username="renewal-badge")
    manager, employee = Person.objects.bulk_create([Person(name="主管"), Person(name="员工")])
    Person.objects.filter(pk=employee.pk).update(manager_id=manager.pk)
    details = {"stage": "待PM确认", "personId": str(employee.pk), "employee_opinion": "同意续签"}
    renewals = ContractRenewal.objects.bulk_create(
        [ContractRenewal(details=details) for _ in range(50)]
    )
    instances = ApprovalInstance.objects.bulk_create(
        [
            ApprovalInstance(approval_type="HR_CONTRACT_RENEWAL", object_id=renewal.pk)
            for renewal in renewals
        ]
    )
    ApprovalTask.objects.bulk_create(
        [ApprovalTask(instance=instance, status="APPROVED", round=1) for instance in instances]
    )
    for count in (0, 1, 10, 50):
        ApprovalTask.objects.filter(instance__in=instances[:count]).update(status="PENDING")
        with CaptureQueriesContext(connection) as captured:
            found = _renewal_tasks(actor, "PENDING", {"person_id": manager.pk}).count()
        assert found == count
        assert len(captured) <= (1 if count == 0 else 3)


def test_pending_renewals_use_current_confirmer_round_and_unambiguous_person():
    actor = User.objects.create(username="renewal-routing")
    manager, delegate, employee = Person.objects.bulk_create(
        [
            Person(name="主管"),
            Person(name="经办人"),
            Person(name="员工"),
        ]
    )
    Person.objects.filter(pk=employee.pk).update(manager=manager)
    details = {
        "stage": "待PM确认",
        "person_id": employee.pk,
        "employee_opinion": "同意续签",
        "current_round": "2",
        "assigned_confirmer": {
            "person_id": delegate.pk,
            "manager_id_at_assignment": manager.pk,
            "round_no": 2,
        },
    }

    def task(*, round_no=2, self_review=False, status="ACTIVE", **overrides):
        renewal = ContractRenewal.objects.create(status=status, details={**details, **overrides})
        instance = ApprovalInstance.objects.create(
            approval_type="HR_CONTRACT_RENEWAL", object_id=renewal.pk
        )
        return ApprovalTask.objects.create(
            instance=instance,
            status="PENDING",
            round=round_no,
            initiator=actor if self_review else None,
        )

    valid = task(personId=str(employee.pk))
    task(round_no=1)
    task(self_review=True)
    task(status="CLOSED")
    task(employee_decision_round=1)
    task(personId=delegate.pk)
    task(person_id=True)
    task(person_id="broken")
    task(person_id=employee.pk + 0.5)
    task(person_id=f"+{employee.pk}")
    task(person_id="9" * 4301)
    task(discovery={"issues": ["unresolved"]})
    task(discovery=["unverified"])
    task(assigned_confirmer="unverified")
    task(current_round="unknown")
    task(employee_opinion="不续签")
    null_instance = ApprovalInstance.objects.create(
        approval_type="HR_CONTRACT_RENEWAL", object_id=None
    )
    ApprovalTask.objects.create(instance=null_instance, status="PENDING", round=2)

    def pending(person_id):
        return list(
            _renewal_tasks(actor, "PENDING", {"person_id": person_id}).values_list("pk", flat=True)
        )

    assert pending(manager.pk) == []
    assert pending(delegate.pk) == [valid.pk]
    new_manager = Person.objects.bulk_create([Person(name="新主管")])[0]
    Person.objects.filter(pk=employee.pk).update(manager=new_manager)
    assert pending(delegate.pk) == []
    assert pending(new_manager.pk) == [valid.pk]
