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

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/acceptances"


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def setup_batch():
    pmo, pm, project, _ = _approved_trial()
    from tests.finance_test_helpers import attach_company

    attach_company(project)
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    data = {
        "project_id": project.pk,
        "title": "第一批",
        "delivery_scope": "样本 1 至 100",
        "amount": "1000.00",
        "tax_basis": "EXCLUSIVE",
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


@pytest.mark.parametrize("unchanged_amended_zero", [False, True])
def test_v1_zero_without_open_adjustment_stays_invalid(unchanged_amended_zero):
    _, pm, project, row, data = setup_batch()
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    if unchanged_amended_zero:
        batch.amount = Decimal("0.00")
        batch.quotation_amended = True
        batch.save(update_fields=["amount", "quotation_amended"])
    original_amount = batch.amount
    assert not batch.quotationadjustment_set.filter(status="OPEN").exists()
    response = pm.post(BASE, {**data, "amount": "0.00"}, content_type="application/json")
    assert response.status_code == 422, response.content
    changed = pm.patch(
        f"{BASE}/{batch.pk}",
        {
            **{key: value for key, value in data.items() if key != "project_id"},
            "version": row["version"],
            "amount": "0.00",
            "title": "资料补充",
        },
        content_type="application/json",
    )
    assert changed.status_code == 422, changed.content
    batch.refresh_from_db()
    assert batch.amount == original_amount
    assert batch.version == row["version"]
    assert batch.title == data["title"]
    assert AcceptanceBatch.objects.filter(project=project).count() == 1


def test_stage_acceptance_rework_and_customer_confirmation_keep_project_operating():
    pmo, pm, project, row, _ = setup_batch()
    submitted = action(pm, row, "submit").json()
    assert action(pm, submitted, "review", approve=True).status_code == 403
    rejected = action(pmo, submitted, "review", approve=False, reason="补充说明").json()
    resubmitted = action(pm, rejected, "submit").json()
    assert resubmitted["sequence"] == 1
    assert resubmitted["submission_number"] == 2
    approved = action(pmo, resubmitted, "review", approve=True).json()
    assert action(pmo, approved, "confirm", accepted=True).status_code == 422
    assert (
        action(
            pmo,
            approved,
            "confirm",
            accepted=True,
            evidence_url="https://example.com/proof",
            confirmed_on=(timezone.localdate() + timedelta(days=1)).isoformat(),
        ).status_code
        == 422
    )
    accepted = action(
        pmo,
        approved,
        "confirm",
        accepted=True,
        evidence_url="https://example.com/proof",
        confirmed_on=timezone.localdate().isoformat(),
    )
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["status"] == "ACCEPTED"
    assert accepted.json()["can_edit"] is False
    assert len(accepted.json()["revisions"]) == 7
    assert any(event["action"] == "TAX_CONFIRM" for event in accepted.json()["revisions"])
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert action(pm, accepted.json(), "submit").status_code == 409
    event = AcceptanceEvent.objects.get(batch_id=row["acceptance_id"], action="CONFIRM")
    assert event.after["evidence_url"] == "https://example.com/proof"
    from modules.audit.models import BusinessOperation

    assert (
        BusinessOperation.objects.filter(
            object_type="acceptance_batch",
            object_id=row["acceptance_id"],
            action="acceptance.confirm",
        ).count()
        == 1
    )
    with pytest.raises(ValueError):
        event.save()


def test_versions_void_numbers_and_database_uniqueness():
    pmo, pm, project, row, data = setup_batch()
    submitted = action(pm, row, "submit").json()
    assert action(pm, row, "submit").status_code == 409
    rejected = action(pmo, submitted, "review", approve=False, reason="重新准备").json()
    assert action(pm, rejected, "void", reason="撤销").status_code == 200
    new = pm.post(BASE, data, content_type="application/json").json()
    assert new["sequence"] == 2
    batch = AcceptanceBatch.objects.get(pk=new["acceptance_id"])
    batch.pk = None
    with pytest.raises(IntegrityError), transaction.atomic():
        batch.save()
    assert pm.get(BASE, {"project_id": project.pk, "status": "VOIDED"}).json()["count"] == 1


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


def test_issued_invoice_blocks_reduction_and_void_until_reversed():
    from modules.annotation.models.settlement import InvoiceAllocation, SettlementInvoice

    _, pm, project, row, data = setup_batch()
    actor_id = pm.session["_auth_user_id"]
    invoice = SettlementInvoice.objects.create(
        project=project,
        amount="500.00",
        actor_id=actor_id,
        evidence_url="https://example.com/invoice",
        idempotency_key="test-invoice",
        request_hash="test",
        invoice_no="INV-ACCEPTANCE-1",
        issued_on=timezone.localdate(),
    )
    InvoiceAllocation.objects.create(
        invoice=invoice, batch_id=row["acceptance_id"], amount="500.00"
    )
    assert action(pm, row, "void", reason="撤销").status_code == 409
    update = {key: value for key, value in data.items() if key != "project_id"}
    update.update(version=row["version"], amount="499.99")
    assert (
        pm.patch(
            f"{BASE}/{row['acceptance_id']}", update, content_type="application/json"
        ).status_code
        == 409
    )
    invoice.status = "REVERSED"
    invoice.save(update_fields=["status"])
    assert action(pm, row, "void", reason="撤销").status_code == 200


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
    assert pm.post(BASE, data, content_type="application/json").status_code == 403
    assert AcceptanceEvent.objects.filter(batch_id=row["acceptance_id"]).count() == 1


@pytest.mark.parametrize("rejection_step", ["review", "confirm"])
def test_final_rejection_reopens_and_resubmits_same_batch(rejection_step):
    pmo, pm, project, row, data = setup_batch()
    update = {key: value for key, value in data.items() if key != "project_id"}
    update.update(version=row["version"], is_final=True)
    edited = pm.patch(f"{BASE}/{row['acceptance_id']}", update, content_type="application/json")
    assert edited.status_code == 200, edited.content
    submitted = action(pm, edited.json(), "submit").json()
    lifecycle = f"/api/v1/annotation-projects/projects/{project.pk}/delivery-action"
    review = pm.post(
        lifecycle,
        {
            "version": project.version,
            "action": "FINAL_REVIEW",
            "scope_complete": True,
            "reason": "交付完毕",
        },
        content_type="application/json",
    )
    assert review.status_code == 200, review.content
    assert review.json()["project_status"] == "ACCEPTING"
    if rejection_step == "review":
        rejected = action(pmo, submitted, "review", approve=False, reason="补齐范围")
    else:
        approved = action(pmo, submitted, "review", approve=True).json()
        rejected = action(pmo, approved, "confirm", accepted=False, reason="客户要求返工")
    assert rejected.status_code == 200, rejected.content
    assert rejected.json()["project_status"] == "OPERATING"
    assert rejected.json()["status"] == "NEEDS_CHANGES"
    resubmitted = action(pm, rejected.json(), "submit")
    assert resubmitted.status_code == 200, resubmitted.content
    assert resubmitted.json()["acceptance_id"] == row["acceptance_id"]
    assert resubmitted.json()["sequence"] == row["sequence"]
    assert resubmitted.json()["submission_number"] == 2
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert AcceptanceBatch.objects.filter(project=project).count() == 1


def test_quoting_trial_correction_requires_prepayment_reversal():
    from tests.test_project_trials import _record_result
    from tests.test_settlements import receipt_payload, reverse_payload

    pmo, pm, project, trial = _approved_trial()
    succeeded = _record_result(pm, trial).json()
    project.refresh_from_db()
    assert project.status == "QUOTING"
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
    assert project.status == "QUOTING"
    assert trial.result == "SUCCESS"
    assert trial.version == succeeded["version"]
    seed_reversed_receipt(actor, receipt["id"], reverse_payload())
    corrected = pmo.post(route, payload, content_type="application/json")
    assert corrected.status_code == 200, corrected.content
    assert corrected.json()["project_status"] == "ENDED"


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_both_modes_keep_amount_version_sequence_submission_and_append_only_history(settings, mode):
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
            "confirm_acceptance",
            "void_acceptance",
        )
    )
    for code in codes:
        grant_operation(ctx.person, "annotation." + code)
        grant_operation(ctx.other_person, "annotation." + code)
    # Reviews belong to an independent reviewer; legacy reviewers also hold the
    # project review policy role.
    grant_operation(ctx.other_person, "annotation.view_project", "all")
    if mode == "LEGACY":
        role = RoleProfile.objects.create(group=Group.objects.create(name="acceptance-reviewer"))
        ProjectAuthorizationPolicy.objects.create(
            pk=1, department=ctx.other_person.organization, role=role
        )
        AuthorizationBinding.objects.create(
            role=role, person=ctx.other_person, target_type="person", reason="test"
        )
    # Submission needs no review-policy role; only the reviewer above holds it.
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
    approved = services.acceptance_review(
        ctx.other, ctx.batch.pk, {"version": 4, "approve": True, "tax_basis": "EXCLUSIVE"}
    )
    with pytest.raises(HttpError) as error:
        services.acceptance_confirm(ctx.actor, ctx.batch.pk, {"version": 5, "accepted": True})
    assert error.value.status_code == 422
    accepted = services.acceptance_confirm(
        ctx.actor,
        ctx.batch.pk,
        {
            "version": 5,
            "accepted": True,
            "evidence_url": "https://example.com/proof",
            "confirmed_on": timezone.localdate().isoformat(),
        },
    )
    assert (rejected["status"], approved["status"], accepted["status"], accepted["version"]) == (
        "NEEDS_CHANGES",
        "INTERNAL_APPROVED",
        "ACCEPTED",
        6,
    )
    assert accepted["amount"] == "100.00"
    assert [row["action"] for row in accepted["revisions"]] == [
        "SUBMIT",
        "REJECT",
        "SUBMIT",
        "TAX_CONFIRM",
        "APPROVE",
        "CONFIRM",
    ]
    with pytest.raises(ValueError):
        AcceptanceEvent.objects.filter(batch=ctx.batch).first().save()
    created = services.acceptance_create(
        ctx.actor,
        {
            "project_id": ctx.project.pk,
            "title": "第二期",
            "delivery_scope": "范围",
            "amount": "12.34",
        },
    )
    assert (created["sequence"], created["amount"], created["version"]) == (2, "12.34", 1)
    with pytest.raises(HttpError) as error:
        services.acceptance_create(
            ctx.actor,
            {
                "project_id": ctx.project.pk,
                "title": "错误金额",
                "delivery_scope": "范围",
                "amount": "1.001",
            },
        )
    assert error.value.status_code == 422
    voided = services.acceptance_void(
        ctx.actor,
        created["acceptance_id"],
        {
            "version": 1,
            "reason": "撤销",
        },
    )
    assert (voided["status"], voided["sequence"]) == ("VOIDED", 2)
