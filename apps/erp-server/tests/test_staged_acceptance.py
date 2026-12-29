from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.legacy_cash_helpers import seed_receipt, seed_reversed_receipt
from tests.test_project_trials import _approved_trial

from modules.annotation.models.acceptance import AcceptanceBatch, AcceptanceEvent
from modules.annotation.use_cases.acceptances import acceptance_submit
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/acceptances"


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _evidence_file(pm, project):
    return FileObject.objects.create(
        project=project,
        uploader_id=pm.session["_auth_user_id"],
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/staged-acceptance.png",
        original_name="proof.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )


def seed_legacy_v1_batch(
    *,
    status="DRAFT",
    is_final=False,
    amount="1000.00",
    confirmed_on=None,
    evidence_url="",
):
    pmo, pm, project, _ = _approved_trial()
    from tests.finance_test_helpers import attach_company

    attach_company(project)
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    batch = AcceptanceBatch.objects.create(
        project=project,
        workflow_version=1,
        sequence=1,
        title="历史V1批次",
        delivery_scope="历史样本 1 至 100",
        amount=Decimal(amount),
        tax_basis="EXCLUSIVE",
        status=status,
        is_final=is_final,
        confirmed_on=confirmed_on,
        evidence_url=evidence_url,
        recorded_by_id=pm.session["_auth_user_id"],
    )
    return pmo, pm, project, batch


def setup_batch():
    pmo, pm, project, _ = _approved_trial(commercial_workflow_version=2)
    from tests.finance_test_helpers import attach_company

    attach_company(project)
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    evidence = _evidence_file(pm, project)
    data = {
        "project_id": project.pk,
        "idempotency_key": "staged-v2-create",
        "title": "第一批",
        "delivery_scope": "样本 1 至 100",
        "amount": "1000.00",
        "tax_basis": "EXCLUSIVE",
        "period_start": "2026-11-01",
        "period_end": "2026-11-10",
        "quantity_description": "100",
        "evidence_file_id": evidence.pk,
    }
    response = pm.post(BASE, data, content_type="application/json")
    assert response.status_code == 200, response.content
    return pmo, pm, project, response.json(), data


def action(client, row, name, **data):
    return client.post(
        f"{BASE}/{row['acceptance_id']}/{name}",
        {"version": row["version"], **data},
        content_type="application/json",
    )


def test_historical_v1_acceptance_is_read_only_and_v1_endpoints_are_removed():
    pmo, pm, project, batch = seed_legacy_v1_batch(status="DRAFT")
    row = {"acceptance_id": batch.pk, "version": batch.version}

    # Explicit workflow_version=1 creation is rejected with 409.
    rejected_create = pm.post(
        BASE,
        {
            "project_id": project.pk,
            "workflow_version": 1,
            "idempotency_key": "forbid-v1",
            "amount": "100.00",
            "tax_basis": "EXCLUSIVE",
        },
        content_type="application/json",
    )
    assert rejected_create.status_code == 409, rejected_create.content

    # Historical V1 rows remain readable via list/detail with all write flags False.
    detail = pm.get(f"{BASE}/{batch.pk}")
    assert detail.status_code == 200, detail.content
    body = detail.json()
    assert body["workflow_version"] == 1
    for flag in (
        "can_edit",
        "can_submit",
        "can_withdraw",
        "can_review",
        "can_approve",
        "can_return",
        "can_confirm",
        "can_customer_return",
        "can_void",
        "can_retry_billing",
    ):
        assert body[flag] is False, flag
    assert pm.get(BASE, {"project_id": project.pk}).json()["count"] == 1

    # Write operations on historical V1 rows are rejected with 409; /confirm and /void are 404.
    assert (
        pm.patch(
            f"{BASE}/{batch.pk}",
            {"version": batch.version, "amount": "200.00"},
            content_type="application/json",
        ).status_code
        == 409
    )
    assert action(pm, row, "submit").status_code == 409
    assert action(pmo, row, "review", approve=True).status_code == 409
    assert (
        action(
            pmo,
            row,
            "confirm",
            accepted=True,
            evidence_url="https://example.com/proof",
            confirmed_on=timezone.localdate().isoformat(),
        ).status_code
        == 404
    )
    assert action(pm, row, "void", reason="撤销").status_code == 404


def test_stage_acceptance_rework_and_approval_keep_project_operating():
    pmo, pm, project, row, _ = setup_batch()
    submitted = action(pm, row, "submit").json()
    assert action(pm, submitted, "review", approve=True).status_code == 403
    rejected = action(pmo, submitted, "review", approve=False, reason="补充说明").json()
    resubmitted = action(pm, rejected, "submit").json()
    assert resubmitted["sequence"] == 1
    assert resubmitted["submission_number"] == 2
    approved = action(pmo, resubmitted, "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "ACCEPTED"
    assert approved.json()["can_edit"] is False
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert action(pm, approved.json(), "submit").status_code == 409
    event = AcceptanceEvent.objects.filter(batch_id=row["acceptance_id"], action="APPROVE").first()
    assert event is not None
    with pytest.raises(ValueError):
        event.save()


def test_versions_and_database_uniqueness():
    pmo, pm, project, row, data = setup_batch()
    submitted = action(pm, row, "submit").json()
    assert action(pm, row, "submit").status_code == 409
    assert action(pmo, submitted, "review", approve=False, reason="重新准备").status_code == 200
    second = pm.post(
        BASE, {**data, "idempotency_key": "staged-v2-second"}, content_type="application/json"
    ).json()
    assert second["sequence"] == 2
    batch = AcceptanceBatch.objects.get(pk=second["acceptance_id"])
    batch.pk = None
    with pytest.raises(IntegrityError), transaction.atomic():
        batch.save()


def test_live_actor_and_project_status_enforced_for_service():
    _, pm, project, row, _ = setup_batch()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    project.status = "CLOSED"
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        acceptance_submit(actor, row["acceptance_id"], {"version": row["version"]})
    assert error.value.status_code == 409
    get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        acceptance_submit(actor, row["acceptance_id"], {"version": row["version"]})


def test_other_pm_cannot_read_or_mutate_batch():
    from tests.test_project_review import _actor

    _, _, _, row, _ = setup_batch()
    stranger = _actor(
        "OTHER-ACCEPTANCE-PM", permissions=("annotation.view_project", "annotation.change_project")
    )
    assert stranger.get(BASE).json()["count"] == 0
    assert stranger.get(f"{BASE}/{row['acceptance_id']}").status_code == 404
    assert action(stranger, row, "submit").status_code == 404


def test_other_pm_gets_404_not_409_for_invisible_historical_v1_batch():
    from tests.test_project_review import _actor

    _, _, _, batch = seed_legacy_v1_batch()
    stranger = _actor(
        "OTHER-LEGACY-V1-PM", permissions=("annotation.view_project", "annotation.change_project")
    )
    assert stranger.get(f"{BASE}/{batch.pk}").status_code == 404
    assert (
        action(
            stranger, {"acceptance_id": batch.pk, "version": batch.version}, "submit"
        ).status_code
        == 404
    )


def test_api_requires_login_and_live_change_permission():
    from django.contrib.auth.models import Permission
    from django.test import Client

    _, pm, _, row, data = setup_batch()
    anonymous = Client()
    assert anonymous.get(BASE).status_code == 401
    assert anonymous.post(BASE, data, content_type="application/json").status_code == 401
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    actor.user_permissions.remove(
        Permission.objects.get(content_type__app_label="annotation", codename="change_project")
    )
    detail = pm.get(f"{BASE}/{row['acceptance_id']}")
    assert detail.status_code == 200
    assert detail.json()["can_submit"] is False
    assert action(pm, row, "submit").status_code == 403
    assert (
        pm.post(
            BASE, {**data, "idempotency_key": "no-perm"}, content_type="application/json"
        ).status_code
        == 403
    )
    assert AcceptanceEvent.objects.filter(batch_id=row["acceptance_id"]).count() == 1


def test_waiting_quote_trial_correction_requires_prepayment_reversal():
    from tests.test_project_trials import _record_result
    from tests.test_settlements import receipt_payload, reverse_payload

    pmo, pm, project, trial = _approved_trial()
    succeeded = _record_result(pmo, trial).json()
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    receipt = seed_receipt(actor, receipt_payload(project))
    payload = {
        "version": succeeded["version"],
        "result": "FAILURE",
        "reason": "复核发现问题",
        "failure_reason": "准确率不达标",
        "retrospective_content": "复检样本",
        "lessons_learned": "补充检查",
        "improvement_actions": "复检样本",
    }
    route = f"/api/v1/annotation-projects/trials/{trial.pk}/correction"
    blocked = pmo.post(route, payload, content_type="application/json")
    assert blocked.status_code == 409, blocked.content
    project.refresh_from_db()
    trial.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    assert trial.result == "SUCCESS"
    assert trial.version == succeeded["version"]
    seed_reversed_receipt(actor, receipt["id"], reverse_payload())
    corrected = pmo.post(route, payload, content_type="application/json")
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["project_status"] == "ENDED"


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_both_modes_keep_v2_amount_version_sequence_submission_and_append_only_history(
    settings, mode
):
    from django.contrib.auth.models import Group

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.iam.models import (
        AuthorizationBinding,
        BusinessPermissionCutover,
        ProjectAuthorizationPolicy,
        RoleProfile,
    )

    ctx = create_settlement_context(settings)
    from tests.finance_test_helpers import attach_company

    attach_company(ctx.project)
    evidence = FileObject.objects.create(
        project=ctx.project,
        uploader=ctx.actor,
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/both-modes.png",
        original_name="proof.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )
    ctx.batch.workflow_version = 2
    ctx.batch.tax_basis = "EXCLUSIVE"
    ctx.batch.period_start = timezone.localdate() - timedelta(days=7)
    ctx.batch.period_end = timezone.localdate()
    ctx.batch.quantity_description = "100"
    ctx.batch.evidence_file = evidence
    ctx.batch.save(
        update_fields=[
            "workflow_version",
            "tax_basis",
            "period_start",
            "period_end",
            "quantity_description",
            "evidence_file",
        ]
    )
    BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
    codes = (
        ("change_project", "manage_all_projects")
        if mode == "LEGACY"
        else (
            "view_acceptance",
            "view_acceptance_history",
            "create_acceptance",
            "edit_acceptance",
            "submit_acceptance",
            "approve_acceptance",
            "return_acceptance",
        )
    )
    for code in codes:
        grant_operation(ctx.person, "annotation." + code)
        grant_operation(ctx.other_person, "annotation." + code)
    grant_operation(ctx.other_person, "annotation.view_project", "all")
    if mode == "LEGACY":
        role = RoleProfile.objects.create(group=Group.objects.create(name="acceptance-reviewer"))
        ProjectAuthorizationPolicy.objects.create(
            pk=1, department=ctx.other_person.organization, role=role
        )
        AuthorizationBinding.objects.create(
            role=role, person=ctx.other_person, target_type="person", reason="test"
        )
    submitted = services.acceptance_submit(ctx.actor, ctx.batch.pk, {"version": 1})
    assert submitted["submission_number"] == 1
    with pytest.raises(HttpError) as error:
        services.acceptance_submit(ctx.actor, ctx.batch.pk, {"version": 1})
    assert error.value.status_code == 409
    review = {"version": 2, "approve": False, "reason": "更正范围"}
    with pytest.raises(PermissionDenied):
        services.acceptance_review(ctx.actor, ctx.batch.pk, review)
    rejected = services.acceptance_review(ctx.other, ctx.batch.pk, review)
    resubmitted = services.acceptance_submit(ctx.actor, ctx.batch.pk, {"version": 3})
    assert (resubmitted["sequence"], resubmitted["submission_number"]) == (1, 2)
    accepted = services.acceptance_review(
        ctx.other, ctx.batch.pk, {"version": 4, "approve": True, "tax_basis": "EXCLUSIVE"}
    )
    assert (rejected["status"], accepted["status"], accepted["version"]) == (
        "NEEDS_CHANGES",
        "ACCEPTED",
        5,
    )
    assert accepted["amount"] == "100.00"
    assert [row["action"] for row in accepted["revisions"]] == [
        "SUBMIT",
        "RETURN",
        "SUBMIT",
        "TAX_CONFIRM",
        "APPROVE",
    ]
    with pytest.raises(ValueError):
        AcceptanceEvent.objects.filter(batch=ctx.batch).first().save()
    created = services.acceptance_create(
        ctx.actor,
        {
            "project_id": ctx.project.pk,
            "idempotency_key": "second-v2-batch",
            "amount": "12.34",
            "tax_basis": "EXCLUSIVE",
            "period_start": (timezone.localdate() - timedelta(days=3)).isoformat(),
            "period_end": timezone.localdate().isoformat(),
            "quantity_description": "50",
            "evidence_file_id": evidence.pk,
        },
    )
    assert (
        created["sequence"],
        created["amount"],
        created["version"],
        created["workflow_version"],
    ) == (
        2,
        "12.34",
        1,
        2,
    )
    with pytest.raises(HttpError) as error:
        services.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "idempotency_key": "bad-amount",
                "amount": "1.001",
            },
        )
    assert error.value.status_code == 422
