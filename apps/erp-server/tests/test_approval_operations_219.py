import pytest
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_project_approval_routing import publish
from tests.test_project_approval_routing import routing_case as _routing_case
from tests.trial_history_helpers import legacy_trial_task

from modules.annotation.models import ProjectRoleAssignment, ProjectWorkItem
from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.audit import services as audit
from modules.audit.api import OperationFilters
from modules.audit.models import BusinessOperation, OperationDelivery
from modules.integration import services as integration

pytestmark = pytest.mark.django_db
routing_case = _routing_case


def test_team_round_does_not_become_personal_history_or_grant_access_to_details(
    routing_case, settings
):
    c = routing_case
    other, person = create_ready_actor(settings, suffix="second-reviewer")
    grants = [
        grant_operation(person, "annotation." + op, "assigned")
        for op in ("view_application", "approve_application", "return_application")
    ]
    publish(
        c,
        person_ids=[person.pk],
        departments=[{"id": c.person.organization_id, "include_descendants": False}],
    )
    task = approval.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    assert task.progress["assignee_scope_mode"] == "DEPARTMENT_POOL"
    assert {row["user_id"] for row in task.progress["pending_candidates"]} == {
        other.pk,
        c.reviewer.pk,
    }
    at = timezone.now()
    approval.record_project_review(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        decision="RETURNED",
        reason="须补证",
        version=1,
        round=1,
        decided_at=at,
    )
    approval.finish_project_task(
        application_id=c.application.pk, actor_id=c.reviewer.pk, status="RETURNED", at=at
    )
    assert approval.todos(other, tab="HANDLED")["count"] == 0
    (row,) = approval.todos(other, tab="TEAM_HANDLED", result="RETURNED")["items"]
    assert row["handled_by"] == c.reviewer.pk
    assert not row["can_review"]
    detail = approval.todo_detail(other, task.pk)
    assert detail["history_only"] and detail["decision_reason"] == "须补证"
    assert detail["submitted_snapshot"] == {} and detail["application"] is None
    grants[0].delete()
    assert not approval.todos(other, tab="TEAM_HANDLED")["items"]
    with pytest.raises(PermissionDenied):
        approval.todo_detail(other, task.pk)


def test_personal_assignment_and_renewal_do_not_enter_team_history(routing_case):
    c = routing_case
    publish(c)
    task = approval.open_project_task(
        application_id=c.application.pk,
        initiator_id=c.initiator.pk,
        round=1,
        snapshot=c.application.snapshot,
    )
    assert task.progress["assignee_scope_mode"] == "PERSON"
    approval.finish_project_task(
        application_id=c.application.pk,
        actor_id=c.reviewer.pk,
        status="RETURNED",
        at=timezone.now(),
    )
    assert approval.todos(c.reviewer, tab="TEAM_HANDLED")["count"] == 0
    assert approval.todos(c.reviewer, tab="HANDLED")["count"] == 1


def test_delegated_card_claim_and_replay_are_independent_of_inbox(routing_case, monkeypatch):
    from modules.audit.use_cases.deliveries import queue_notices

    c = routing_case
    project = c.application.parent
    project.is_legacy = False
    project.project_origin = "HISTORICAL_IMPORT"
    project.save(update_fields=["is_legacy", "project_origin"])
    grant_operation(c.owner, "annotation.delegate_project_member_trial_review", "self")
    ProjectRoleAssignment.objects.create(person=c.person, project=project, role="PA")
    event = audit.record_business_operation(
        actor=c.reviewer,
        action="trial.failure_reviewed",
        object_type="project_trial",
        object_id=9,
        after={
            "failure_category": "EXTERNAL_NO_REVIEW",
            "project_id": project.pk,
            "evidence_text": "绝密证据",
        },
    )
    assert event.acting_mode == "PA_DELEGATED" and event.on_behalf_of_person_id == c.owner.pk
    assert event.delegation_basis["permission"] == "trial_review"
    queue_notices(event, [c.owner.pk], sensitive=True)
    assert event.deliveries.count() == 2
    sent = []

    def send(person_id, card, *, message_key):
        sent.append(message_key)
        assert person_id == c.owner.pk
        assert "绝密证据" not in str(card)
        if len(sent) == 1:
            raise ValueError("unavailable")
        return "om_test"

    monkeypatch.setattr(integration, "send_project_operation_card", send)
    delivery = event.deliveries.get(channel="FEISHU")
    assert audit.deliver_card(delivery.pk) == "FAILED"
    assert audit.deliver_card(delivery.pk) == "SENT"
    assert audit.deliver_card(delivery.pk) == "SENT"
    assert len(sent) == 2 and len(set(sent)) == 1
    notice = audit.operation_notifications(c.initiator).get()
    assert not notice.is_read and notice.batch_count == 1
    assert not audit.operation_notifications(c.reviewer).exists()
    query = OperationFilters(source="MESSAGE", batch_key=notice.batch_key).model_dump()
    assert audit.operation_page(c.initiator, query)["items"][0]["changes"] == []
    assert audit.operation_page(c.reviewer, query)["total"] == 0
    audit.read_operation_notifications(c.initiator, notice.batch_key)
    assert not audit.operation_notifications(c.initiator).filter(is_read=False).exists()


def test_unknown_card_waits_for_reconciliation_and_rollback_leaves_no_event(
    routing_case, monkeypatch
):
    c = routing_case

    def withdraw():
        return audit.record_business_operation(
            actor=c.reviewer,
            action="requirement.withdrawn",
            object_type="requirement",
            object_id=1,
            after={"application_id": c.application.pk},
        )

    with pytest.raises(ValueError, match="rolled back"), transaction.atomic():
        withdraw()
        raise ValueError("rolled back")
    assert not OperationDelivery.objects.exists()
    assert not BusinessOperation.objects.filter(action="requirement.withdrawn").exists()
    event = withdraw()
    assert event.acting_mode == "PMO_INTERVENTION"
    delivery = event.deliveries.get(channel="FEISHU")

    def unknown(*args, **kwargs):
        raise integration.PersonnelDeliveryUnconfirmed

    monkeypatch.setattr(integration, "send_project_operation_card", unknown)
    assert audit.deliver_card(delivery.pk) == "UNCONFIRMED"
    monkeypatch.setattr(
        integration,
        "send_project_operation_card",
        lambda *_args, **_kwargs: pytest.fail("automatic resend"),
    )
    assert audit.deliver_card(delivery.pk) == "UNCONFIRMED"


def test_operation_audit_redacts_other_domains_and_requires_export_permission(routing_case):
    c = routing_case
    event = audit.record_business_operation(
        actor=c.initiator,
        action="project.updated",
        object_type="project",
        object_id=c.application.parent_id,
        after={"project_name": "敏感的项目名称", "version": 3},
    )
    filters = OperationFilters(source="AUDIT", event_id=event.event_id).model_dump()
    with pytest.raises(PermissionDenied):
        audit.operation_page(c.reviewer, filters)
    grant_operation(c.person, "audit.view_auditevent", "all")
    grant_operation(c.person, "audit.view_businessoperation", "all")
    page = audit.operation_page(c.reviewer, filters)
    assert page["total"] == 1
    assert "敏感的项目名称" not in str(page)
    with pytest.raises(PermissionDenied):
        audit.operation_page(c.reviewer, filters, export=True)


def test_completed_quotation_work_has_a_distinct_readonly_history(routing_case):
    from modules.annotation.use_cases.project_work_items import record_shared_completion

    c = routing_case
    project = c.application.parent
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="PROJECT_QUOTATION",
        title="待报价",
        source_key="quote:1",
        audience="PMO",
        status="DONE",
        completed_at=timezone.now(),
    )
    record_shared_completion(item, c.reviewer)
    event = BusinessOperation.objects.get(object_type="project_work_item", object_id=item.pk)
    assert event.actor == c.reviewer and event.after["source_key"] == "quote:1"
    assert not approval.todos(c.reviewer, tab="TEAM_HANDLED")["items"]


def test_web_trial_submission_links_actual_pmo_and_cost_by_request_id(settings):
    from tests.test_project_member_actions import member
    from tests.test_project_trials import _record_result
    from tests.test_rev7_trial_review import trial_setup
    from tests.test_trial_failure_219 import EXTERNAL

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    admin, pm, project, trial = trial_setup()
    pa = member(admin, project)
    assert _record_result(pa, trial, **EXTERNAL).status_code == 403
    response = _record_result(admin, trial, **EXTERNAL)
    assert response.status_code == 200, response.content
    operations = BusinessOperation.objects.filter(
        request_id=response["X-Request-ID"], object_type="project_trial"
    )
    recorded = operations.get(action="trial.failure_registered")
    assert recorded.actor_id == int(admin.session["_auth_user_id"])
    assert recorded.acting_mode not in {"PA_DELEGATED", "QA_DELEGATED"}
    assert operations.get(action="trial.cost_transferred").acting_mode == "SYSTEM_AUTOMATION"
    from modules.audit.models import AuditEvent

    assert not ApprovalTask.objects.filter(
        instance__approval_type="TRIAL_FAILURE_CONFIRM", instance__object_id=trial.pk
    ).exists()
    legacy_trial_task(
        trial,
        initiator_id=int(pa.session["_auth_user_id"]),
        status="CANCELLED",
        handled_by_id=int(admin.session["_auth_user_id"]),
        progress={"submitted_by_name": "MEMBER-PA", "represented_pm_id": project.pm_id},
    )
    denied = pm.get(
        "/api/v1/approvals/progress", {"kind": "TRIAL_FAILURE_CONFIRM", "object_id": trial.pk}
    )
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(
        action="business_request_rejected", request_id=denied["X-Request-ID"]
    ).exists()
    grant_operation(project.pm, "annotation.view_project", "self")
    grant_operation(project.pm, "annotation.view_trial", "self")
    response = pm.get(
        "/api/v1/approvals/progress", {"kind": "TRIAL_FAILURE_CONFIRM", "object_id": trial.pk}
    )
    assert response.status_code == 200, response.content
    (task,) = response.json()["items"]
    assert task["round"] == 1 and task["can_review"] is False
    assert task["status"] == "CANCELLED" and task["history_only"]
    assert task["submitted_by_name"] == "MEMBER-PA"
    page = pa.get(
        "/api/v1/audit/operations",
        {"source": "OBJECT", "object_type": "project_trial", "object_id": trial.pk},
    )
    assert page.status_code == 200, page.content
    assert {row["action"] for row in page.json()["items"]} >= {"登记试标失败", "试标成本转公司"}


def test_review_edit_and_decision_share_reference_and_price_card_only_for_intervention(
    routing_case,
):
    c = routing_case
    edit = audit.record_business_operation(
        actor=c.reviewer,
        action="application.approved",
        object_type="project_initiation_request",
        object_id=c.application.pk,
        before={"pm_id": c.owner.pk, "project_fields": {"project_name": "初稿"}},
        after={
            "pm_id": c.owner.pk,
            "project_fields": {"project_name": "生效稿"},
            "price_changed": True,
            "round": 2,
            "decision": "APPROVED",
        },
    )
    assert edit.acting_mode == "PMO_INTERVENTION"
    decision = BusinessOperation.objects.get(
        request_id=edit.request_id, acting_mode="SHARED_POOL_CLAIM"
    )
    assert decision.round == edit.round == 2
    assert decision.deliveries.count() == 0
    assert edit.deliveries.count() == 2
    ordinary = audit.record_business_operation(
        actor=c.reviewer,
        action="application.returned",
        object_type="project_initiation_request",
        object_id=c.application.pk,
        after={"round": 3, "decision": "RETURNED"},
    )
    assert list(ordinary.deliveries.values_list("channel", flat=True)) == ["IN_APP"]


def test_cli_preserves_acting_person_and_groups_only_ordinary_batch_messages(routing_case):
    from uuid import uuid4

    c = routing_case
    execution_id = uuid4()
    with audit.cli_audit_context(
        request_id=uuid4(),
        command_id="attendance.month.submit",
        execution_id=execution_id,
        grant_id=uuid4(),
    ):
        for i in range(3):
            audit.record_business_operation(
                actor=c.reviewer,
                action="attendance.month_submitted",
                object_type="attendance_month_change",
                object_id=i + 1,
                after={"owner_pm_id": c.owner.pk, "month_id": 3, "status": "APPLIED"},
            )
    (event,) = audit.operation_notifications(c.initiator)
    assert event.batch_count == 3 and event.operation.channel == "CLI"
    assert (
        event.operation.actor_id == c.reviewer.pk and event.operation.execution_id == execution_id
    )
    assert event.operation.acting_mode == "PA_DELEGATED"
    assert not OperationDelivery.objects.filter(channel="FEISHU").exists()


def test_history_reconciliation_only_uses_frozen_evidence_without_side_effects(routing_case):
    c = routing_case
    publish(
        c,
        person_ids=[],
        departments=[{"id": c.person.organization_id, "include_descendants": False}],
    )
    task = approval.open_project_task(
        application_id=c.application.pk, initiator_id=c.initiator.pk, round=1, snapshot={}
    )
    original = task.progress["pending_candidates"]
    ApprovalTask.objects.filter(pk=task.pk).update(progress={})
    c.person.name = "后改的姓名"
    c.person.save(update_fields=["name"])
    before = BusinessOperation.objects.count()
    assert approval.reconcile_approval_progress() == {"eligible": 1, "unverified": 0, "updated": 0}
    task.refresh_from_db()
    assert task.progress == {}
    assert approval.reconcile_approval_progress(apply=True)["updated"] == 1
    assert approval.reconcile_approval_progress(apply=True)["updated"] == 0
    task.refresh_from_db()
    assert task.progress["pending_candidates"] == original
    assert "handled_by_name" not in task.progress
    assert not OperationDelivery.objects.exists() and BusinessOperation.objects.count() == before
