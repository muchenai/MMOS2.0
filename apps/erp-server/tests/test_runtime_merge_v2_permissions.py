from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import AcceptanceBatch
from modules.audit.models import BusinessOperation

pytestmark = pytest.mark.django_db


def context(settings):
    ctx = create_settlement_context(settings, suffix="runtime-v2")
    ctx.project.commercial_workflow_version = 2
    ctx.project.save(update_fields=["commercial_workflow_version"])
    ctx.batch.workflow_version = 2
    ctx.batch.save(update_fields=["workflow_version"])
    return ctx


def payload(ctx):
    return {
        "project_id": ctx.project.pk,
        "idempotency_key": "runtime-v2-create",
        "amount": "100.00",
        "is_final": False,
        "period_start": "2026-10-01",
        "period_end": "2026-10-08",
        "quantity_description": "100",
        "tax_basis": "EXCLUSIVE",
    }


def test_v2_create_uses_exact_grant_and_rechecks_expiry(settings):
    ctx = context(settings)
    before = (AcceptanceBatch.objects.count(), BusinessOperation.objects.count())
    with pytest.raises(PermissionDenied):
        services.acceptance_create(ctx.actor, payload(ctx))
    assert before == (AcceptanceBatch.objects.count(), BusinessOperation.objects.count())
    grant = grant_operation(ctx.person, "annotation.create_acceptance")
    created = services.acceptance_create(ctx.actor, payload(ctx))
    assert created["workflow_version"] == 2
    grant.valid_until = timezone.now() - timedelta(seconds=1)
    grant.save(update_fields=["valid_until"])
    before = (AcceptanceBatch.objects.count(), BusinessOperation.objects.count())
    with pytest.raises(PermissionDenied):
        services.acceptance_create(ctx.actor, payload(ctx))
    assert before == (AcceptanceBatch.objects.count(), BusinessOperation.objects.count())


def test_v2_return_does_not_require_approve_or_legacy_project_edit(settings):
    ctx = context(settings)
    ctx.batch.status = "SUBMITTED"
    ctx.batch.submitted_by = ctx.other
    ctx.batch.submission_number = 1
    ctx.batch.save(update_fields=["status", "submitted_by", "submission_number"])
    grant_operation(ctx.person, "annotation.view_acceptance")
    grant_operation(ctx.person, "annotation.return_acceptance")
    from modules.approval.services import open_business_task

    open_business_task(
        approval_type="PROJECT_ACCEPTANCE",
        object_type="acceptance_batch",
        object_id=ctx.batch.pk,
        initiator_id=ctx.other.pk,
        round=1,
        snapshot={},
    )
    detail = services.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert detail["can_return"]
    assert not detail["can_approve"]
    result = services.acceptance_review(
        ctx.actor,
        ctx.batch.pk,
        {"version": ctx.batch.version, "approve": False, "reason": "补齐资料"},
    )
    assert result["status"] == "NEEDS_CHANGES"
    assert not result["revisions"]


@pytest.mark.parametrize("action", ["PAUSE", "RESUME"])
def test_retired_start_permission_cannot_authorize_maintenance_actions(settings, action):
    ctx = context(settings)
    grant_operation(ctx.person, "annotation.start_project_execution")
    before = ctx.project.version
    with pytest.raises(PermissionDenied):
        services.project_delivery_action(
            ctx.actor, ctx.project.pk, {"version": before, "action": action, "reason": "合成操作"}
        )
    ctx.project.refresh_from_db()
    assert ctx.project.version == before


@pytest.mark.parametrize("write", [False, True])
def test_controlled_files_do_not_fall_back_to_old_project_rights(settings, write):
    ctx = context(settings)
    from django.contrib.auth.models import Permission

    ctx.actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation", codename__in=["view_project", "change_project"]
        )
    )
    with pytest.raises(PermissionDenied):
        services.project_file_access(ctx.actor, ctx.project.pk, write=write)


def test_v2_todos_scope_projects_not_colliding_batch_primary_keys(settings):
    ctx = context(settings)
    from modules.annotation.models import Project
    from modules.approval import services as approvals
    from modules.approval.services import open_business_task

    def project(pk, pm):
        return Project.objects.create(
            project_id=pk,
            project_code=f"scope-{pk}",
            project_name=f"范围项目-{pk}",
            customer=ctx.project.customer,
            requirement=ctx.project.requirement,
            pm=pm,
            status="OPERATING",
            commercial_workflow_version=2,
            is_legacy=False,
        )

    own = project(50000, ctx.person)
    other = project(50001, ctx.other_person)
    grant_operation(ctx.person, "annotation.view_acceptance", "all")
    grant_operation(ctx.person, "annotation.return_acceptance", "self")
    tasks = []
    for pk, owner, sequence in [(51000, own, 1), (51001, own, 2), (50000, other, 1)]:
        row = AcceptanceBatch.objects.create(
            id=pk,
            project=owner,
            sequence=sequence,
            title="范围批次",
            delivery_scope="范围",
            amount="100.00",
            workflow_version=2,
            status="SUBMITTED",
            recorded_by=ctx.other,
            submitted_by=ctx.other,
        )
        tasks.append(
            open_business_task(
                approval_type="PROJECT_ACCEPTANCE",
                object_type="acceptance_batch",
                object_id=row.pk,
                initiator_id=ctx.other.pk,
                round=1,
                snapshot={"project_id": owner.pk},
            )
        )
    pending = approvals.todos(ctx.actor)
    assert pending["count"] == 2
    assert {row["id"] for row in pending["items"]} == {tasks[0].pk, tasks[1].pk}
    assert all(row["can_review"] for row in pending["items"])
    assert approvals.todo_count(ctx.actor) == {"count": 2}
    assert approvals.todo_detail(ctx.actor, tasks[1].pk)["can_review"]
    with pytest.raises(PermissionDenied):
        approvals.todo_detail(ctx.actor, tasks[2].pk)
    for task in [tasks[0], tasks[2]]:
        task.status = "RETURNED"
        task.handled_by = ctx.actor
        task.save(update_fields=["status", "handled_by"])
    handled = approvals.todos(ctx.actor, tab="HANDLED")
    assert handled["count"] == 1
    assert [row["id"] for row in handled["items"]] == [tasks[0].pk]
    assert not handled["items"][0]["can_review"]
    assert not approvals.todo_detail(ctx.actor, tasks[0].pk)["can_review"]
    assert approvals.todo_count(ctx.actor) == {"count": 1}


def test_project_plan_projection_does_not_expose_quote_or_finance(settings):
    ctx = context(settings)
    ctx.project.execution_plan = "授权可读执行计划"
    ctx.project.save(update_fields=["execution_plan"])
    row = services.project_detail(ctx.actor, ctx.project.pk)
    assert row["execution_plan"] == "授权可读执行计划"
    assert not row["can_view_finance"]
    assert row["invoice_status"] == "HIDDEN"
    assert row["overdue_amount"] is None
    assert (
        not {"unit_price", "pricing_method", "profit_url", "profit_file_id", "quotation"}
        & row.keys()
    )
    with pytest.raises(PermissionDenied):
        services.project_detail(ctx.other, ctx.project.pk)
