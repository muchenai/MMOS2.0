"""招聘 CLI 查询、计划和回执不得提前执行结束流程。"""

from datetime import timedelta

import pytest
from django.core.cache import cache
from django.http import Http404
from django.utils import timezone
from tests import test_recruitment_scope_denies
from tests.granular_helpers import grant_operation
from tests.test_cli_auth import pair, post

from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceEvent,
    Customer,
    Project,
    ProjectTrial,
)
from modules.annotation.models.billing_requests import AcceptanceBillingRequest
from modules.approval import services as approval
from modules.hr import services as hr
from modules.hr.models import RecruitmentDelivery

pytestmark = pytest.mark.django_db
recruitment_scope = test_recruitment_scope_denies.context
PLANS = "/api/v1/assistant/plans"


def _task_for(row):
    return approval.open_business_task(
        approval_type="RECRUITMENT_REQUEST",
        object_type="recruitment_request",
        object_id=row.pk,
        initiator_id=row.applicant_id,
        round=1,
        snapshot={"recruitment_request_id": row.pk, "version": 1},
    )


@pytest.mark.django_db(transaction=True)
def test_recruitment_cli_filters_scope_and_pages_before_projecting_capabilities(recruitment_scope):
    actor, person, (own, other), _, _ = recruitment_scope
    grant_operation(person, "hr.view_recruitment_requests", "self")
    grant_operation(person, "hr.review_recruitment_request")
    own.deadline = timezone.localdate() - timedelta(days=1)
    own.save(update_fields=["deadline"])
    page = hr.cli_read(
        actor, "hr.recruitment-request.list", {"status": "PENDING_REVIEW", "limit": 1}
    )
    assert [item["id"] for item in page["items"]] == [own.pk]
    assert page["count"] == 1 and page["next_offset"] is None
    assert page["items"][0]["status"] == "PENDING_REVIEW"
    assert not page["items"][0]["capabilities"]["can_review"]
    assert hr.cli_read(actor, "hr.recruitment-request.list", {"offset": 1})["items"] == []
    with pytest.raises(Http404):
        hr.cli_read(actor, "hr.recruitment-request.get", {"request_id": other.pk})
    batch = {
        "batch_id": 2,
        "results": [{"id": other.pk, "success": True, "request": {"id": other.pk}}],
    }
    with pytest.raises(Http404):
        hr.cli_write_result(actor, "hr.recruitment-request.assign", {"snapshot": batch})
    own.refresh_from_db()
    assert own.status == "PENDING_REVIEW" and own.ended_at is None


@pytest.mark.parametrize("end_via", ["maintenance", "review"])
def test_recruitment_plans_and_receipts_only_read_until_a_writer_ends_the_request(
    client,
    recruitment_scope,
    settings,
    django_capture_on_commit_callbacks,
    end_via,
):
    actor, person, rows, _, browser = recruitment_scope
    row = rows[1]
    task = _task_for(row)
    job = RecruitmentDelivery.objects.create(
        request=row, operation="CREATE", version=1, assignment_version=0
    )
    grant_operation(person, "hr.view_recruitment_requests")
    grant_operation(person, "hr.review_recruitment_request")
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = False
    settings.MMOS_CLI_INSTANCE_ID = "recruitment-read-test"
    cache.clear()
    decision = "approval.recruitment-request.approve"
    _, tokens = pair(
        client,
        browser,
        ["approval:read", "approval:recruitment-request:approve", "hr:recruitment:review"],
    )
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    review = {"version": 1, "idempotency_key": "test-review", "decision": "APPROVED"}
    hr_plan = {
        "command_id": "hr.recruitment-request.review",
        "operation_revision": "1",
        "params": {"request_id": row.pk, **review},
    }
    approval_plan = {
        "command_id": decision,
        "operation_revision": "1",
        "params": {"task_id": task.pk, "version": 1},
    }
    urls = []
    for plan in (hr_plan, approval_plan):
        response = post(client, PLANS, plan, **headers)
        assert response.status_code == 200, response.content
        urls.append(f"{PLANS}/{response.json()['data']['id']}")
    row.deadline = timezone.localdate() - timedelta(days=1)
    row.save(update_fields=["deadline"])
    reference = {"request_id": row.pk}
    with django_capture_on_commit_callbacks() as callbacks:
        detail = hr.cli_read(actor, "hr.recruitment-request.get", reference)
        assert not detail["capabilities"]["can_review"] and detail["status"] == "PENDING_REVIEW"
        assert not hr.cli_read(actor, "hr.recruitment-request.list", {"search": f"#{row.pk}"})[
            "items"
        ][0]["capabilities"]["can_review"]
        for command in ("create", "resubmit", "reassign", "retry"):
            assert (
                hr.cli_write_result(actor, f"hr.recruitment-request.{command}", reference) == detail
            )
        batch = {"batch_id": 1, "results": [{"id": row.pk, "success": True, "request": detail}]}
        assert (
            hr.cli_write_result(actor, "hr.recruitment-request.assign", {"snapshot": batch})[
                "batch_id"
            ]
            == 1
        )
        assert hr.cli_sensitive_result(actor, "hr.recruitment-request.review", reference) == detail
        approval_detail = approval.cli_read(actor, "approval.get", {"id": task.pk})
        assert (
            not approval_detail["can_review"] and approval_detail["recruitment_request"] == detail
        )
        assert (
            approval.cli_sensitive_result(actor, decision, {"task_id": task.pk})["status"]
            == "PENDING"
        )
        for url in urls:
            # 审批计划可重读已授权摘要，过期的招聘需求不能再确认。
            assert client.get(url, **headers).status_code == 200
            assert post(browser, url + "/confirmation", {}).status_code == 403
    assert callbacks == []
    row.refresh_from_db()
    job.refresh_from_db()
    task.refresh_from_db()
    assert (row.status, row.ended_at, row.end_reason, job.status, task.status) == (
        "PENDING_REVIEW",
        None,
        "",
        "PENDING",
        "PENDING",
    )
    assert row.events.count() == 0 and row.deliveries.count() == 1
    if end_via == "maintenance":
        assert hr.expire_recruitment_requests() == 1
    else:
        assert hr.review_recruitment_request(actor, row.pk, review)["status"] == "ENDED"
    row.refresh_from_db()
    task.refresh_from_db()
    job.refresh_from_db()
    assert (row.end_reason, task.status, job.status) == ("DEADLINE", "CANCELLED", "STOPPED")
    assert list(row.events.values_list("action", flat=True)) == ["ENDED"]


@pytest.mark.parametrize("end_reason", ["TRIAL_FAILED", "FINAL_ACCEPTANCE_INVOICED"])
def test_project_end_conditions_disable_review_until_maintenance(recruitment_scope, end_reason):
    actor, person, (row, _), _, _ = recruitment_scope
    grant_operation(person, "hr.view_recruitment_requests", "self")
    grant_operation(person, "hr.review_recruitment_request")
    customer = Customer.objects.create(customer_code="CLI-END", customer_name="测试客户")
    project = Project.objects.create(
        project_code="CLI-END",
        project_name="招聘结束条件测试",
        customer=customer,
        pm=person,
        is_legacy=False,
        status="TRIAL" if end_reason == "TRIAL_FAILED" else "DELIVERY_COMPLETED",
        project_origin="HISTORICAL_IMPORT",
    )
    row.project = project
    row.save(update_fields=["project"])
    command = "hr.recruitment-request.get"
    params = {"request_id": row.pk}
    assert hr.cli_read(actor, command, params)["capabilities"]["can_review"]
    if end_reason == "TRIAL_FAILED":
        row.trial = ProjectTrial.objects.create(project=project, status="FAILED", result="FAILURE")
        row.save(update_fields=["trial"])
    else:
        batch = AcceptanceBatch.objects.create(
            project=project,
            sequence=1,
            title="终验",
            delivery_scope="测试",
            amount=20,
            is_final=True,
            status="ACCEPTED",
            effective_at=timezone.now(),
            recorded_by=actor,
        )
        event = AcceptanceEvent.objects.create(batch=batch, action="ACCEPT", recorded_by=actor)
        AcceptanceBillingRequest.objects.create(
            batch=batch,
            project=project,
            customer=customer,
            pm=person,
            amount=20,
            approved_at=timezone.now(),
            source_event=event,
            created_by=actor,
            status="COMPLETED",
        )
    detail = hr.cli_read(actor, command, params)
    page = hr.cli_read(actor, "hr.recruitment-request.list", {"search": f"#{row.pk}"})
    assert page["items"] == [detail]
    assert detail["status"] == "PENDING_REVIEW" and not detail["capabilities"]["can_review"]
    assert not row.events.exists()
    assert hr.expire_recruitment_requests() == 1
    row.refresh_from_db()
    assert row.status == "ENDED" and row.end_reason == end_reason
