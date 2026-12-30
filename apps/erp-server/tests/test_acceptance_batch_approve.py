"""REQ-0053 F06：批量通过、审批回避及分批记账。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from tests.test_acceptance_single_approve import (
    BASE,
    api_client,
    evidence,
    facts,
    grant_reviewer,
    review,
    submit,
    todo_id,
)
from tests.test_acceptance_single_approve import ctx as ctx

from granular_helpers import create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    Project,
    ProjectStatusHistory,
)
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.approval.models import ApprovalTask
from modules.iam.models import PermissionScope

pytestmark = pytest.mark.django_db
URL = f"{BASE}/batch-approve"


def other_project(ctx, code):
    project = Project.objects.create(
        project_name=f"项目{code}",
        project_code=code,
        customer=ctx.project.customer,
        requirement=ctx.project.requirement,
        pm=ctx.person,
        status="OPERATING",
        is_legacy=False,
        flow_revision=7,
        commercial_workflow_version=2,
    )
    return SimpleNamespace(
        project=project, pm=ctx.pm, pmo=ctx.pmo, evidence=evidence(project, ctx.pm)
    )


def item(ctx, row):
    return {
        "acceptance_id": row["acceptance_id"],
        "version": row["version"],
        "task_id": todo_id(ctx, row),
        "tax_basis": row["tax_basis"],
        "tax_amount": str(row["tax_amount"]) if row["tax_amount"] is not None else None,
    }


def preview(client, items):
    fields = ("acceptance_id", "version", "task_id")
    response = client.post(
        f"{URL}/preview",
        {"items": [{k: row[k] for k in fields} for row in items]},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def approve(client, items, *, key="approval"):
    response = client.post(
        URL, {"items": items, "idempotency_key": key}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    return response.json()


def test_cross_project_preview_review_and_replay(ctx):
    """AC18、AC22 变更：只结束未结束项目，历史未办结的 V1 记录保持原样。"""
    other = other_project(ctx, "乙")
    ended = other_project(ctx, "丙")
    final = item(ctx, submit(ctx, key="final", final=True))
    stage = item(other, submit(other, key="stage"))
    already_closed = item(ended, submit(ended, key="closed", final=True))
    Project.objects.filter(pk=ended.project.pk).update(status="CLOSED", ended_on=date(2026, 12, 12))
    client = api_client(ctx.pmo)
    items = [
        stage,
        final | {"period_start": "2026-12-02", "tax_amount": "45.10", "reason": "已核对"},
        already_closed,
    ]
    before = facts()
    proposed = preview(client, items)
    assert [row["status"] for row in proposed["items"]] == ["READY"] * 3
    expected = [{"project_id": ctx.project.pk, "project_name": ctx.project.project_name}]
    assert proposed["projects_to_close"] == expected
    assert facts() == before

    result = approve(client, items)
    assert (result["success_count"], result["failure_count"]) == (3, 0)
    assert result["closed_projects"] == expected
    assert [row["acceptance_id"] for row in result["items"]] == [r["acceptance_id"] for r in items]
    assert [row["status"] for row in result["items"]] == ["APPROVED"] * 3
    other.project.refresh_from_db()
    assert other.project.status == "OPERATING"
    ctx.project.refresh_from_db()
    assert ctx.project.status == "CLOSED"
    ended.project.refresh_from_db()
    assert (ended.project.status, ended.project.ended_on) == ("CLOSED", date(2026, 12, 12))
    assert list(ProjectStatusHistory.objects.values_list("project_id", flat=True)) == [
        ctx.project.pk
    ]
    ctx.batch.refresh_from_db()
    assert ctx.batch.status == "DRAFT"
    assert AcceptanceBillingRequest.objects.count() == 3
    assert AcceptanceEvent.objects.filter(action="APPROVE").count() == 3
    assert ApprovalTask.objects.filter(status="APPROVE").count() == 3
    updated = AcceptanceBatch.objects.get(pk=final["acceptance_id"])
    untouched = AcceptanceBatch.objects.get(pk=stage["acceptance_id"])
    assert (updated.period_start, updated.tax_amount) == (date(2026, 12, 2), Decimal("45.10"))
    assert (untouched.period_start, untouched.tax_amount) == (date(2026, 12, 1), Decimal("60"))
    assert updated.events.get(action="APPROVE").reason == "已核对"

    after = facts()
    assert approve(client, items) == result
    assert approve(client, [final])["items"][0]["status"] == "CONFLICT"
    assert approve(client, items, key="again")["success_count"] == 0
    assert facts() == after


def test_invalid_input_stops_the_whole_batch_and_locates_each_field(ctx):
    """AC16、AC17、AC19：含税零元、不含税、日期倒置的边界。"""
    client = api_client(ctx.pmo)
    items = [
        item(ctx, submit(ctx, key="first", amount="100")),
        item(ctx, submit(ctx, key="second", amount="0", tax_amount="0")),
        item(ctx, submit(ctx, key="third", amount="100", tax_basis="EXCLUSIVE")),
        item(ctx, submit(ctx, key="fourth")),
    ]
    before = facts()
    response = client.post(
        URL,
        {
            "idempotency_key": "approval",
            "items": [
                items[0] | {"tax_amount": "100"},
                items[1] | {"tax_amount": None},
                items[2] | {"tax_amount": "101", "period_end": "2026-11-30"},
                items[3],
            ],
        },
        content_type="application/json",
    )
    assert response.status_code == 422
    assert {tuple(error["loc"][-3:]) for error in response.json()["detail"]} == {
        ("items", 0, "tax_amount"),
        ("items", 1, "tax_amount"),
        ("items", 2, "tax_amount"),
        ("items", 2, "period_end"),
    }
    for invalid in [[], [items[0], items[0]], [items[0]] * 101, [items[0] | {"approve": False}]]:
        response = client.post(
            URL, {"idempotency_key": "approval", "items": invalid}, content_type="application/json"
        )
        assert response.status_code == 422
    assert facts() == before
    items[0]["tax_amount"] = "0"
    items[2]["tax_amount"] = "100"
    assert approve(client, items)["success_count"] == 4


def test_previewed_final_returned_elsewhere_is_not_closed(ctx, settings):
    """AC20、AC21、AC25：他人退回和待办失效的行不回滚其他项目。"""
    reviewer, person = create_ready_actor(settings, suffix="concurrent-approval")
    grant_reviewer(person)
    other = other_project(ctx, "other")
    current = submit(ctx, key="current", final=True)
    returned = submit(other, key="returned", final=True)
    mismatch = submit(other, key="wrong-todo")
    stale = submit(other, key="stale")
    items = [item(ctx, row) for row in (current, returned, mismatch, stale)]
    client = api_client(ctx.pmo)
    assert len(preview(client, items)["projects_to_close"]) == 2
    review(reviewer, returned, approve=False, reason="修正金额")
    items[2]["task_id"] = items[1]["task_id"]
    items[3]["version"] -= 1
    result = approve(client, items)
    assert (result["success_count"], result["failure_count"]) == (1, 3)
    assert [row["status"] for row in result["items"]] == [
        "APPROVED",
        "ALREADY_HANDLED",
        "STALE",
        "STALE",
    ]
    assert [p["project_id"] for p in result["closed_projects"]] == [ctx.project.pk]
    other.project.refresh_from_db()
    assert other.project.status == "OPERATING"
    assert AcceptanceBatch.objects.get(pk=returned["acceptance_id"]).status == "NEEDS_CHANGES"
    assert AcceptanceBillingRequest.objects.count() == 1


def test_no_access_or_self_approval_and_no_hidden_project_names(ctx):
    """AC21、AC24：打开弹窗后失权，提交人即使被授予审批权也不能自审。"""
    row = submit(ctx, final=True)
    items = [item(ctx, row)]
    client = api_client(ctx.pmo)
    assert preview(client, items)["projects_to_close"]
    PermissionScope.objects.filter(
        person=ctx.other_person, permission__codename="approve_acceptance"
    ).update(is_active=False)
    before = facts()
    assert approve(client, items)["items"][0]["status"] == "FORBIDDEN"
    grant_operation(ctx.person, "annotation.approve_acceptance")
    pm = api_client(ctx.pm)
    assert approve(pm, items)["items"][0]["status"] == "SELF_SUBMITTED"
    assert preview(pm, items)["projects_to_close"] == []
    grant_operation(ctx.other_person, "annotation.view_project", effect="deny")
    masked = preview(client, items)
    assert masked["projects_to_close"] == []
    assert masked["items"][0]["status"] == "FORBIDDEN"
    assert facts() == before


def test_review_rolls_back_only_the_failed_billing_handoff(ctx):
    """财务快照缺必要编号时，已写入该行的审核、项目结束和待办也必须回滚。"""
    valid = item(ctx, submit(ctx, key="valid"))
    invalid = item(ctx, submit(ctx, key="invalid", final=True))
    other = other_project(ctx, "handoff")
    following = item(other, submit(other, key="following"))
    AcceptanceBatch.objects.filter(pk=invalid["acceptance_id"]).update(acceptance_no=None)
    result = services.acceptance_batch_approve(
        ctx.pmo, {"items": [invalid, valid, following], "idempotency_key": "handoff-failure"}
    )
    assert [row["status"] for row in result["items"]] == ["CONFLICT", "APPROVED", "APPROVED"]
    assert result["closed_projects"] == []
    ctx.project.refresh_from_db()
    assert ctx.project.status == "OPERATING"
    assert not ProjectStatusHistory.objects.filter(project=ctx.project).exists()
    assert ApprovalTask.objects.get(pk=invalid["task_id"]).status == "PENDING"
    assert not AcceptanceEvent.objects.filter(
        batch_id=invalid["acceptance_id"], action="APPROVE"
    ).exists()
    assert set(AcceptanceBillingRequest.objects.values_list("batch_id", flat=True)) == {
        valid["acceptance_id"],
        following["acceptance_id"],
    }


@pytest.mark.django_db(transaction=True)
def test_two_reviewers_cannot_book_the_same_batch_twice(ctx, settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    reviewer, person = create_ready_actor(settings, suffix="second-approver")
    grant_reviewer(person)
    pending = item(ctx, submit(ctx, final=True))
    barrier = Barrier(2)

    def attempt(actor):
        try:
            barrier.wait(timeout=10)
            result = services.acceptance_batch_approve(
                actor, {"idempotency_key": f"review-{actor.pk}", "items": [pending]}
            )
            return result["items"][0]["status"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, [ctx.pmo, reviewer]))
    assert sorted(outcomes) == ["ALREADY_HANDLED", "APPROVED"]
    assert AcceptanceEvent.objects.filter(action="APPROVE").count() == 1
    assert ProjectStatusHistory.objects.filter(to_status="CLOSED").count() == 1
    assert AcceptanceBillingRequest.objects.count() == 1
