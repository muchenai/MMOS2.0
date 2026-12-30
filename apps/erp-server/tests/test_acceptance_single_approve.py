"""REQ-0053 F04/F05：验收数据量、单条通过，以及 F05、F06 共用的审核规则（GRANULAR）。"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from finance_test_helpers import attach_company
from granular_helpers import create_ready_actor, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    Project,
    ProjectStatusHistory,
)
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.use_cases.acceptance_v2 import (
    REVIEW_HANDLED,
    REVIEW_STALE,
    REVIEW_TASK_MISMATCH,
)
from modules.approval import services as approvals
from modules.approval.models import ApprovalTask
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, PermissionScope
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/acceptances"
PM_CODES = ("view_acceptance", "create_acceptance", "edit_acceptance", "submit_acceptance")
REVIEW_CODES = (
    "view_project",
    "view_acceptance",
    "view_acceptance_history",
    "approve_acceptance",
    "return_acceptance",
)


def grant_reviewer(person):
    for code in REVIEW_CODES:
        grant_operation(person, "annotation." + code)


def evidence(project, uploader):
    count = FileObject.objects.count()
    return FileObject.objects.create(
        project=project,
        uploader=uploader,
        purpose="EVIDENCE",
        status="READY",
        storage_key=f"test/single-approve-{project.pk}-{count}.png",
        original_name="proof.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )


@pytest.fixture
def ctx(settings):
    settings.SESSION_COOKIE_SECURE = False
    ctx = create_settlement_context(settings, suffix="single-approve")
    Project.objects.filter(pk=ctx.project.pk).update(flow_revision=7, commercial_workflow_version=2)
    ctx.project.refresh_from_db()
    attach_company(ctx.project)
    for code in PM_CODES:
        grant_operation(ctx.person, "annotation." + code, "self")
    grant_reviewer(ctx.other_person)
    ctx.pm, ctx.pmo = ctx.actor, ctx.other
    ctx.evidence = evidence(ctx.project, ctx.pm)
    return ctx


def submit(ctx, *, actor=None, key="single", final=False, amount="3600.00", **fields):
    actor = actor or ctx.pm
    file = ctx.evidence if actor == ctx.pm else evidence(ctx.project, actor)
    created = services.acceptance_create(
        actor,
        {
            "project_id": ctx.project.pk,
            "idempotency_key": key,
            "amount": amount,
            "is_final": final,
            "period_start": "2026-12-01",
            "period_end": "2026-12-05",
            "quantity_description": "1200.5",
            "tax_basis": "INCLUSIVE",
            "tax_amount": "60.00",
            "evidence_file_id": file.pk,
            **fields,
        },
    )
    return services.acceptance_submit(
        actor, created["acceptance_id"], {"version": created["version"]}
    )


def review(actor, row, *, approve=True, **fields):
    return services.acceptance_review(
        actor,
        row["acceptance_id"],
        {"version": row["version"], "approve": approve, "reason": "", **fields},
    )


def todo_id(ctx, row, actor=None):
    return services.acceptance_detail(actor or ctx.pmo, row["acceptance_id"])["review_todo_id"]


def facts():
    """A refused review keeps the batch, its history, tasks, project closure and audit."""
    return (
        list(AcceptanceBatch.objects.order_by("pk").values()),
        list(AcceptanceEvent.objects.order_by("pk").values()),
        list(ProjectStatusHistory.objects.order_by("pk").values()),
        list(ApprovalTask.objects.order_by("pk").values("pk", "status", "handled_by_id")),
        list(Project.objects.order_by("pk").values("pk", "status", "ended_on", "version")),
        BusinessOperation.objects.count(),
    )


def api_client(user):
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def test_list_and_detail_show_the_same_original_quantity(ctx):
    """F04/AC12：列表与详情同源，原样返回小数、空值和非数字历史文本，不补零、不合计。"""
    first = submit(ctx, key="q1")
    second = submit(ctx, key="q2", quantity_description="800")
    blank, text = (
        AcceptanceBatch.objects.create(
            project=ctx.project,
            sequence=sequence,
            title="历史批次",
            delivery_scope="历史",
            amount=Decimal("10.00"),
            recorded_by=ctx.pm,
            workflow_version=2,
            quantity_description=quantity,
        )
        for sequence, quantity in ((8, ""), (9, "100 条"))
    )
    expected = {
        first["acceptance_id"]: "1200.5",
        second["acceptance_id"]: "800",
        blank.pk: "",
        text.pk: "100 条",
        ctx.batch.pk: "",  # V1 批次没有数量
    }
    client = api_client(ctx.pmo)
    listing = client.get(BASE, {"project_id": ctx.project.pk})
    assert listing.status_code == 200, listing.content
    rows = {row["acceptance_id"]: row for row in listing.json()["items"]}
    assert rows.keys() == expected.keys()
    for pk, quantity in expected.items():
        detail = client.get(f"{BASE}/{pk}")
        assert detail.status_code == 200, detail.content
        assert rows[pk]["quantity_description"] == detail.json()["quantity_description"] == quantity
        assert rows[pk]["submitted_values"] == detail.json()["submitted_values"]
    assert rows[first["acceptance_id"]]["submitted_values"]["quantity_description"] == "1200.5"
    assert rows[blank.pk]["submitted_values"] is None
    assert not {key for key in listing.json()["summary"] if "quantity" in key}


def test_only_another_reviewer_gets_the_row_approve_entry(ctx):
    """AC13：待审核行仅向有审核权的非提交人下发通过入口；生效后入口消失。"""
    row = submit(ctx)
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_ACCEPTANCE", status="PENDING")
    own = services.acceptance_detail(ctx.pm, row["acceptance_id"])
    assert (own["can_approve"], own["can_return"], own["review_todo_id"]) == (False, False, None)
    reviewer = services.acceptance_detail(ctx.pmo, row["acceptance_id"])
    assert (reviewer["can_approve"], reviewer["review_todo_id"]) == (True, task.pk)
    listed = services.acceptance_list(ctx.pmo, project_id=ctx.project.pk)["items"]
    assert next(item for item in listed if item["acceptance_id"] == row["acceptance_id"])[
        "review_todo_id"
    ] == (task.pk)
    review(ctx.pmo, row, task_id=task.pk)
    accepted = services.acceptance_detail(ctx.pmo, row["acceptance_id"])
    assert (accepted["can_approve"], accepted["review_todo_id"]) == (False, None)


def test_original_values_respect_history_and_financial_redaction(ctx):
    row = submit(ctx)
    review(ctx.pmo, row, tax_basis="INCLUSIVE", tax_amount="50.00")
    assert services.acceptance_detail(ctx.pmo, row["acceptance_id"])["submitted_values"]
    grant_operation(ctx.other_person, "annotation.view_quotation", effect="deny")
    for actor in (ctx.pm, ctx.pmo):
        detail = services.acceptance_detail(actor, row["acceptance_id"])
        listing = services.acceptance_list(actor, project_id=ctx.project.pk)
        listed = next(r for r in listing["items"] if r["acceptance_id"] == row["acceptance_id"])
        for result in (detail, listed):
            assert result["can_view_history"] is False
            assert result["revisions"] == []
            assert result["submitted_values"] is None
            assert result["quantity_description"] == "1200.5"


@pytest.mark.parametrize(
    ("changes", "message"), [({"status": "CANCELLED"}, "已处理"), ({"round": 2}, "待办")]
)
def test_invalid_task_removes_row_actions_and_blocks_stale_confirmation(ctx, changes, message):
    row = submit(ctx)
    task_id = todo_id(ctx, row)
    ApprovalTask.objects.filter(pk=task_id).update(**changes)
    detail = services.acceptance_detail(ctx.pmo, row["acceptance_id"])
    assert detail["review_todo_id"] is None
    assert not any(detail[key] for key in ("can_approve", "can_return", "can_review"))
    before = facts()
    with pytest.raises(HttpError, match=message):
        review(ctx.pmo, row, task_id=task_id)
    assert facts() == before


def test_final_approval_leaves_unfinished_legacy_batches_untouched(ctx):
    row = submit(ctx, final=True)
    task_id = todo_id(ctx, row)
    legacy = AcceptanceBatch.objects.filter(pk=ctx.batch.pk, workflow_version=1, status="DRAFT")
    before = legacy.values().get()
    assert review(ctx.pmo, row, task_id=task_id)["status"] == "ACCEPTED"
    assert legacy.values().get() == before


def test_stage_approval_applies_reviewed_period_and_tax_and_keeps_submitted_values(ctx):
    """AC14：调整周期和税额后通过，生效值等于调整值，提交时的值仍可回查，项目状态不变。"""
    row = submit(ctx)
    task_id = todo_id(ctx, row)
    history = ProjectStatusHistory.objects.count()
    result = review(
        ctx.pmo,
        row,
        task_id=task_id,
        period_start="2026-12-02",
        tax_basis="INCLUSIVE",
        tax_amount="55.00",
        reason="已核对凭证",
    )
    assert result["status"] == "ACCEPTED"
    assert (str(result["period_start"]), str(result["period_end"])) == ("2026-12-02", "2026-12-05")
    assert (result["tax_basis"], Decimal(result["tax_amount"])) == ("INCLUSIVE", Decimal("55.00"))
    assert (result["quantity_description"], Decimal(result["amount"])) == (
        "1200.5",
        Decimal("3600.00"),
    )
    submitted = result["submitted_values"]
    assert (submitted["period_start"], submitted["period_end"]) == ("2026-12-01", "2026-12-05")
    assert (submitted["tax_basis"], submitted["tax_amount"]) == ("INCLUSIVE", "60.00")
    assert (submitted["quantity_description"], submitted["submitted_by_id"]) == (
        "1200.5",
        ctx.pm.pk,
    )
    ctx.project.refresh_from_db()
    assert ctx.project.status == "OPERATING"
    assert ProjectStatusHistory.objects.count() == history
    approve = AcceptanceEvent.objects.get(batch_id=row["acceptance_id"], action="APPROVE")
    assert (approve.before["period_start"], approve.after["period_start"]) == (
        "2026-12-01",
        "2026-12-02",
    )
    assert (approve.before["tax_amount"], approve.after["tax_amount"]) == ("60.00", "55.00")
    assert (approve.reason, approve.recorded_by_id) == ("已核对凭证", ctx.pmo.pk)
    assert ApprovalTask.objects.get(pk=task_id).status == "APPROVE"
    assert BusinessOperation.objects.filter(
        action="acceptance.approve", object_id=str(row["acceptance_id"])
    ).exists()
    assert AcceptanceBillingRequest.objects.filter(batch_id=row["acceptance_id"]).count() == 1


def test_final_approval_closes_the_open_project_once(ctx):
    """AC15：最终验收通过后项目结束，只产生一条结束记录，财务继续。"""
    row = submit(ctx, final=True)
    result = review(ctx.pmo, row, task_id=todo_id(ctx, row))
    assert result["status"] == "ACCEPTED"
    ctx.project.refresh_from_db()
    assert (ctx.project.status, ctx.project.ended_on) == ("CLOSED", timezone.localdate())
    closures = ProjectStatusHistory.objects.filter(project=ctx.project, to_status="CLOSED")
    assert [item.reason for item in closures] == ["最终验收通过，项目结束"]
    assert AcceptanceBillingRequest.objects.filter(batch_id=row["acceptance_id"]).count() == 1


def test_final_approval_on_an_already_closed_project_keeps_its_closure(ctx):
    """AC15：项目已结束时通过最终验收，不新增结束记录，原结束日期和原因不变。"""
    row = submit(ctx, final=True)
    ended = date(2026, 12, 10)
    Project.objects.filter(pk=ctx.project.pk).update(status="CLOSED", ended_on=ended)
    ProjectStatusHistory.objects.create(
        project=ctx.project,
        from_status="OPERATING",
        to_status="CLOSED",
        changed_by_id=ctx.pmo.pk,
        reason="客户缩减范围，提前结束",
    )
    closures = list(ProjectStatusHistory.objects.values())
    detail = services.acceptance_detail(ctx.pmo, row["acceptance_id"])
    assert (detail["project_status"], detail["can_approve"]) == ("CLOSED", True)
    assert review(ctx.pmo, row, task_id=detail["review_todo_id"])["status"] == "ACCEPTED"
    ctx.project.refresh_from_db()
    assert (ctx.project.status, ctx.project.ended_on) == ("CLOSED", ended)
    assert list(ProjectStatusHistory.objects.values()) == closures


@pytest.mark.parametrize(
    ("amount", "basis", "submitted_tax", "tax", "allowed"),
    [
        # AC16：含税 100 元，空值和等于金额被拦截，0 可过。
        ("100.00", "INCLUSIVE", "5.66", None, False),
        ("100.00", "INCLUSIVE", "5.66", "100.00", False),
        ("100.00", "INCLUSIVE", "5.66", "0.00", True),
        # AC16：含税 0 元只接受税额 0。
        ("0.00", "INCLUSIVE", "0.00", None, False),
        ("0.00", "INCLUSIVE", "0.00", "0.01", False),
        ("0.00", "INCLUSIVE", "0.00", "0.00", True),
        # AC17：不含税 100 元，空和 100 合法，101 被拦截。
        ("100.00", "EXCLUSIVE", None, None, True),
        ("100.00", "EXCLUSIVE", None, "100.00", True),
        ("100.00", "EXCLUSIVE", None, "101.00", False),
    ],
)
def test_single_review_applies_tax_boundaries(ctx, amount, basis, submitted_tax, tax, allowed):
    row = submit(ctx, amount=amount, tax_basis=basis, tax_amount=submitted_tax)
    data = {"task_id": todo_id(ctx, row), "tax_basis": basis, "tax_amount": tax}
    if allowed:
        result = review(ctx.pmo, row, **data)
        assert result["status"] == "ACCEPTED"
        assert result["tax_basis"] == basis
        assert (Decimal(result["tax_amount"]) if result["tax_amount"] else None) == (
            Decimal(tax) if tax else None
        )
        return
    before = facts()
    with pytest.raises(HttpError) as error:
        review(ctx.pmo, row, **data)
    assert error.value.status_code == 422
    assert facts() == before


@pytest.mark.parametrize(
    "period",
    [{"period_start": "2026-12-05", "period_end": "2026-12-01"}, {"period_end": "2026-11-30"}],
)
def test_single_review_rejects_an_inverted_period_without_writing(ctx, period):
    """AC17：结束日早于开始日（含只调结束日的情况）被拦截，修正后才能通过。"""
    row = submit(ctx)
    before = facts()
    with pytest.raises(HttpError) as error:
        review(ctx.pmo, row, **period)
    assert error.value.status_code == 422
    assert facts() == before
    assert review(ctx.pmo, row, period_end="2026-12-04")["status"] == "ACCEPTED"


def test_handled_stale_and_foreign_todo_conflicts_are_distinct_and_never_overwrite(ctx, settings):
    """AC20/AC21：先判状态再判版本；已处理、已更新、待办不一致三种提示可区分，均不写入。"""
    second, second_person = create_ready_actor(settings, suffix="single-approve-pmo-two")
    grant_reviewer(second_person)
    row = submit(ctx)
    seen_task = todo_id(ctx, row)
    returned = review(second, row, approve=False, reason="补充凭证")
    before = facts()
    with pytest.raises(HttpError) as handled:
        review(ctx.pmo, row, task_id=seen_task)
    assert (handled.value.status_code, str(handled.value)) == (409, REVIEW_HANDLED)
    assert facts() == before

    resubmitted = services.acceptance_submit(
        ctx.pm, row["acceptance_id"], {"version": returned["version"]}
    )
    current_task = todo_id(ctx, resubmitted)
    assert current_task not in {None, seen_task}
    before = facts()
    for task_id in (seen_task, None):
        with pytest.raises(HttpError) as stale:
            review(ctx.pmo, row, task_id=task_id)
        assert (stale.value.status_code, str(stale.value)) == (409, REVIEW_STALE)
    with pytest.raises(HttpError) as mismatch:
        review(ctx.pmo, resubmitted, task_id=seen_task)
    assert (mismatch.value.status_code, str(mismatch.value)) == (409, REVIEW_TASK_MISMATCH)
    assert facts() == before

    approved = review(ctx.pmo, resubmitted, task_id=current_task, period_end="2026-12-04")
    assert approved["status"] == "ACCEPTED"
    before = facts()
    with pytest.raises(HttpError) as late:
        review(second, resubmitted, approve=False, reason="迟到的退回")
    assert (late.value.status_code, str(late.value)) == (409, REVIEW_HANDLED)
    assert facts() == before
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    assert (batch.status, batch.approved_by_id, str(batch.period_end)) == (
        "ACCEPTED",
        ctx.pmo.pk,
        "2026-12-04",
    )


def test_review_api_checks_the_row_todo_and_reports_conflicts_in_detail(ctx):
    """接口入参 task_id 必须与当前开放待办一致；已处理与不一致分别返回各自的提示。"""
    row = submit(ctx)
    task_id = todo_id(ctx, row)
    client = api_client(ctx.pmo)
    url = f"{BASE}/{row['acceptance_id']}/review"
    body = {"version": row["version"], "approve": True, "reason": "已核对"}
    before = facts()
    wrong = client.post(url, body | {"task_id": task_id + 1000}, content_type="application/json")
    assert (wrong.status_code, wrong.json()) == (409, {"detail": REVIEW_TASK_MISMATCH})
    assert facts() == before
    accepted = client.post(url, body | {"task_id": task_id}, content_type="application/json")
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["status"] == "ACCEPTED"
    again = client.post(url, body | {"task_id": task_id}, content_type="application/json")
    assert (again.status_code, again.json()) == (409, {"detail": REVIEW_HANDLED})


@pytest.mark.parametrize("loss", ["revoked", "denied", "expired"])
def test_reviewer_losing_approval_permission_writes_nothing(ctx, loss):
    """AC21：打开窗口后失去审核权，提交被拒，记录不变。"""
    row = submit(ctx)
    detail = services.acceptance_detail(ctx.pmo, row["acceptance_id"])
    assert detail["can_approve"] is True
    grant = PermissionScope.objects.get(
        person=ctx.other_person, permission__codename="approve_acceptance"
    )
    if loss == "revoked":
        grant.is_active = False
        grant.save(update_fields=["is_active"])
    elif loss == "denied":
        grant_operation(ctx.other_person, "annotation.approve_acceptance", effect="deny")
    else:
        grant.valid_until = timezone.now() - timedelta(seconds=1)
        grant.save(update_fields=["valid_until"])
    before = facts()
    with pytest.raises(PermissionDenied):
        review(ctx.pmo, row, task_id=detail["review_todo_id"])
    assert facts() == before
    assert services.acceptance_detail(ctx.pmo, row["acceptance_id"])["can_approve"] is False


def test_first_and_latest_submitters_cannot_review_on_any_entry(ctx, settings):
    """AC24/D21：首次提交人和最近一次提交人都不能审核；其他有权的人正常办理。"""
    # 第 7 版之前的项目允许有提交权的 PMO 代为提交，才能构造“审核人也是提交人”。
    Project.objects.filter(pk=ctx.project.pk).update(flow_revision=1)
    for code in ("create_acceptance", "edit_acceptance", "submit_acceptance"):
        grant_operation(ctx.other_person, "annotation." + code)
    second, second_person = create_ready_actor(settings, suffix="single-approve-pmo-other")
    grant_reviewer(second_person)
    first = submit(ctx, actor=ctx.pmo, key="pmo-submitted")
    own = services.acceptance_detail(ctx.pmo, first["acceptance_id"])
    assert (own["can_approve"], own["can_return"], own["review_todo_id"]) == (False, False, None)
    before = facts()
    with pytest.raises(PermissionDenied):
        review(ctx.pmo, first)
    assert facts() == before

    returned = review(second, first, approve=False, reason="补充凭证")
    resubmitted = services.acceptance_submit(
        ctx.pm, first["acceptance_id"], {"version": returned["version"]}
    )
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_ACCEPTANCE", status="PENDING")
    assert task.initiator_id == ctx.pm.pk
    assert task.pk not in [item["id"] for item in approvals.todos(ctx.pmo)["items"]]
    assert task.pk in [item["id"] for item in approvals.todos(second)["items"]]
    own = services.acceptance_detail(ctx.pmo, first["acceptance_id"])
    assert (own["can_approve"], own["can_review"], own["review_todo_id"]) == (False, False, None)
    before = facts()
    with pytest.raises(PermissionDenied):
        review(ctx.pmo, resubmitted, task_id=task.pk)
    with pytest.raises(PermissionDenied):
        approvals.review_todo(
            ctx.pmo,
            task.pk,
            {
                "version": resubmitted["version"],
                "decision": "APPROVE",
                "reason": "",
                "period_start": None,
                "period_end": None,
            },
        )
    with pytest.raises(PermissionDenied):
        services.cli_approval_preview(
            ctx.pmo,
            "acceptance",
            first["acceptance_id"],
            {"version": resubmitted["version"], "reason": "", "task_id": task.pk},
            decision="APPROVE",
        )
    assert facts() == before

    assert services.acceptance_detail(second, first["acceptance_id"])["can_approve"] is True
    result = review(second, resubmitted, task_id=task.pk)
    assert result["status"] == "ACCEPTED"
    assert result["submitted_values"]["submission_number"] == 2
    assert result["submitted_values"]["submitted_by_id"] == ctx.pm.pk
