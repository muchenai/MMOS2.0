import pytest
from django.utils import timezone
from tests.granular_helpers import grant_operation
from tests.test_team_history_access_219 import history_case as history_case
from tests.test_team_history_access_219 import routing_case as routing_case

from modules.annotation.models import Project, ProjectWorkItem
from modules.annotation.use_cases.project_work_items import record_shared_completion
from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.audit import services as audit
from modules.audit.api import OperationFilters
from modules.audit.models import BusinessOperation
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


def test_delegated_acceptance_requires_current_domain_access_for_both_receipts(settings):
    from tests.test_acceptance_v2 import BASE, action, post, setup_v2
    from tests.test_project_member_actions import delegate, member

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    admin, pm, project, _, payload = setup_v2()
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    pa = member(admin, project)
    delegate(pm, project, "acceptance")
    file = FileObject.objects.get(pk=payload["evidence_file_id"])
    file.pk = None
    file.uploader_id = pa.session["_auth_user_id"]
    file.storage_key = "test/pa-acceptance-review.png"
    file.save()
    created = post(pa, BASE, {**payload, "evidence_file_id": file.pk, "idempotency_key": "pa-own"})
    assert created.status_code == 200, created.content
    submitted = action(pa, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    event = BusinessOperation.objects.get(action="acceptance.submit")
    assert event.acting_mode == "PA_DELEGATED"
    assert set(event.deliveries.values_list("channel", flat=True)) == {"IN_APP", "FEISHU"}
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_ACCEPTANCE")
    path = "/api/v1/approvals/todos"
    query = {"tab": "INITIATED", "task_type": "PROJECT_ACCEPTANCE"}
    grant_operation(project.pm, "annotation.view_project", "self")
    assert not pm.get(path, query).json()["items"]
    assert pm.get(f"{path}/{task.pk}").status_code == 403
    view = grant_operation(project.pm, "annotation.view_acceptance", "self")
    for client in (pm, pa):
        (receipt,) = client.get(path, query).json()["items"]
        assert receipt["submitted_by_name"] == "MEMBER-PA"
        detail = client.get(f"{path}/{task.pk}").json()
        assert detail["history_only"] and not detail["can_review"]
        assert detail["submitted_snapshot"] == {}
    view.delete()
    delegate(pm, project)
    for client in (pm, pa):
        assert not client.get(path, query).json()["items"]
        assert client.get(f"{path}/{task.pk}").status_code == 403


def test_project_timeline_cannot_disclose_trial_data_after_revocation(history_case):
    c = history_case
    project = c.application.parent
    grant_operation(c.owner, "annotation.view_project", "self")
    grant_operation(c.owner, "annotation.view_project_history", "self")
    view = grant_operation(c.owner, "annotation.view_trial", "self")
    event = audit.record_business_operation(
        actor=c.initiator,
        action="trial.failure_registered",
        object_type="project_trial",
        object_id=9,
        after={"project_id": project.pk, "failure_reason_code": "SELF_QUALITY_FAIL"},
    )
    filters = OperationFilters(
        source="PROJECT", project_id=project.pk, event_id=event.event_id
    ).model_dump()
    assert "SELF_QUALITY_FAIL" in str(audit.operation_page(c.initiator, filters))
    view.delete()
    assert "SELF_QUALITY_FAIL" not in str(audit.operation_page(c.initiator, filters))


def test_shared_work_filters_match_number_customer_and_actual_time(history_case):
    c = history_case
    project = c.application.parent
    project.customer.customer_name = "合成历史客户"
    project.customer.save(update_fields=["customer_name"])
    grant_operation(c.person, "annotation.view_project")
    grant_operation(c.person, "annotation.view_quotation")
    grant_operation(c.person, "approval.view_project_team_history")
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="PROJECT_QUOTATION",
        title="待报价",
        source_key="quote-history",
        audience="PMO",
        status="DONE",
        completed_at=timezone.now(),
    )
    record_shared_completion(item, c.reviewer)
    for search in ("合成历史客户", project.project_code, project.project_name):
        (receipt,) = approval.todos(
            c.reviewer, tab="TEAM_HANDLED", search=search, task_type="PENDING_QUOTATION"
        )["items"]
        assert receipt["customer_name"] == "合成历史客户"
        assert receipt["work_item_id"] == item.pk
