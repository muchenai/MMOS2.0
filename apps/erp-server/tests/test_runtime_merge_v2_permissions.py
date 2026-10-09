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
        "amount": "100.00",
        "is_final": False,
        "period_start": "2026-10-01",
        "period_end": "2026-10-08",
        "quantity_description": "合成交付",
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
    ctx.batch.save(update_fields=["status", "submitted_by"])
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


@pytest.mark.parametrize("action", ["PAUSE", "RESUME", "UPDATE_PLAN"])
def test_unmapped_v2_actions_fail_closed_until_task2(settings, action):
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
