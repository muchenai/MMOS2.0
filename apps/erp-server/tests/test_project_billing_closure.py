from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.legacy_cash_helpers import seed_receipt
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_acceptance_v2 import BASE, action, post, setup_v2
from tests.test_finance_1030_cash import default_cash_account

from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    ProjectStatusHistory,
)
from modules.annotation.use_cases import settlements as ledger
from modules.annotation.use_cases.acceptance_billing import complete_zero_request, handoff_batch
from modules.annotation.use_cases.settlement_options import settlement_allocation_options

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configured_login(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def actor_for(client):
    return get_user_model().objects.get(pk=client.session["_auth_user_id"])


def approve(pmo, pm, row):
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200, submitted.content
    result = action(pmo, submitted.json(), "review", approve=True)
    assert result.status_code == 200, result.content
    return result.json()


def invoice(actor, project, batch_id, amount, key, *, _seed=False):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.integration import services as file_services

    files = getattr(project, "test_invoice_files", {})
    if key not in files:
        files[key] = file_services.upload_file(
            actor,
            project.pk,
            "INVOICE",
            SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
        ).pk
        project.test_invoice_files = files
    return (seed_invoice if _seed else ledger.settlement_create_invoice)(
        actor,
        dict(
            project_id=project.pk,
            invoice_no=key,
            issued_on=timezone.localdate(),
            amount=amount,
            invoice_file_id=files[key],
            evidence_url="https://example.com/invoice",
            idempotency_key=key,
            allocations=[dict(batch_id=batch_id, amount=amount, due_date=timezone.localdate())],
        ),
    )


def test_final_acceptance_closes_before_invoices_and_receipts():
    pmo, pm, project, phase, payload = setup_v2()
    actor = actor_for(pmo)
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_cash_journal", "manage_cash_journal"],
        )
    )
    final = post(pm, BASE, {**payload, "is_final": True, "idempotency_key": "final"}).json()
    approve(pmo, pm, phase)
    approve(pmo, pm, final)
    historical_invoice(actor, project, final["acceptance_id"], "100", "final")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert project.ended_on == timezone.localdate()
    with pytest.raises(HttpError) as partial:
        invoice(actor, project, phase["acceptance_id"], "40", "phase-part")
    assert partial.value.status_code == 409
    last = historical_invoice(actor, project, phase["acceptance_id"], "100", "phase-full")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert project.ended_on == timezone.localdate()
    assert ProjectStatusHistory.objects.filter(project=project, to_status="CLOSED").count() == 1
    assert post(pm, BASE, {**payload, "idempotency_key": "after-close"}).status_code == 409
    assert action(pm, phase, "submit").status_code == 409
    # Replay and a retried handover must neither bump versions nor duplicate transitions.
    version = project.version
    handoff_batch(actor, final["acceptance_id"])
    project.refresh_from_db()
    assert project.version == version
    candidates = settlement_allocation_options(actor, project_id=project.pk)["items"]
    assert candidates
    from modules.annotation.services import cash_create_entry

    paid = cash_create_entry(
        actor,
        dict(
            business_date=timezone.localdate(),
            payer="合成客户",
            summary="项目结束后实际回款",
            bank_account_id=default_cash_account().pk,
            income="30.00",
            idempotency_key="post-close-payment",
            allocations=[
                dict(
                    receivable_id=last["allocations"][0]["receivable_id"],
                    amount="30",
                )
            ],
        ),
    )
    assert Decimal(paid["unallocated_amount"]) == 0
    project.refresh_from_db()
    assert project.status == "CLOSED"
    # PM cannot gain finance authority because the project is closed.
    with pytest.raises(PermissionDenied):
        ledger.settlement_create_receipt(
            actor_for(pm),
            dict(
                project_id=project.pk,
                received_on=timezone.localdate(),
                amount="10",
                reference="forbidden",
                evidence_url="https://example.com/bank",
                idempotency_key="forbidden",
            ),
        )


def test_closed_project_replays_existing_creation_but_rejects_new_or_revoked_requests():
    pmo, pm, project, final, payload = setup_v2(final=True)
    approve(pmo, pm, final)
    historical_invoice(actor_for(pmo), project, final["acceptance_id"], "100", "after-acceptance")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    version = project.version
    request = {**payload, "idempotency_key": "setup-v2"}
    replay = post(pm, BASE, request)
    assert replay.status_code == 200, replay.content
    assert replay.json()["acceptance_id"] == final["acceptance_id"]
    assert post(pm, BASE, {**request, "idempotency_key": "new-after-close"}).status_code == 409
    pm_actor = actor_for(pm)
    pm_actor.user_permissions.clear()
    pm_actor.groups.clear()
    assert post(pm, BASE, request).status_code in {403, 404}
    project.refresh_from_db()
    assert project.version == version
    assert AcceptanceBatch.objects.filter(project=project).count() == 1
    assert ProjectStatusHistory.objects.filter(project=project, to_status="CLOSED").count() == 1


def test_unaccepted_final_cannot_be_invoiced_and_closes_after_approval():
    pmo, pm, project, final, _ = setup_v2(final=True)
    with pytest.raises(HttpError) as error:
        invoice(actor_for(pmo), project, final["acceptance_id"], "100", "prebilled")
    assert error.value.status_code == 409
    project.refresh_from_db()
    assert project.status == "OPERATING"
    approve(pmo, pm, final)
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_zero_final_closes_while_finance_confirmation_and_submitted_phase_continue():
    pmo, pm, project, phase, payload = setup_v2(amount="0")
    final = post(pm, BASE, {**payload, "is_final": True, "idempotency_key": "final"}).json()
    phase = action(pm, phase, "submit").json()
    approve(pmo, pm, final)
    request = AcceptanceBillingRequest.objects.get(batch_id=final["acceptance_id"])
    project.refresh_from_db()
    assert project.status == "CLOSED"
    complete_zero_application(actor_for(pmo), request)
    project.refresh_from_db()
    assert project.status == "CLOSED"  # Finance does not control project closure.
    assert action(pmo, phase, "review", approve=True).status_code == 200
    phase_request = AcceptanceBillingRequest.objects.get(batch_id=phase["acceptance_id"])
    complete_zero_application(actor_for(pmo), phase_request)
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_invoice_reversal_and_rebilling_keep_project_closed():
    pmo, pm, project, final, payload = setup_v2(final=True)
    approve(pmo, pm, final)
    actor = actor_for(pmo)
    issued = historical_invoice(actor, project, final["acceptance_id"], "100", "issued")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    ledger.settlement_reverse_invoice(
        actor,
        issued["id"],
        dict(
            version=issued["version"],
            reason="更正发票",
            evidence_url="https://example.com/reverse",
        ),
    )
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert project.ended_on == timezone.localdate()
    assert post(pm, BASE, {**payload, "idempotency_key": "after-close"}).status_code == 409
    historical_invoice(actor, project, final["acceptance_id"], "100", "reissued")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert ProjectStatusHistory.objects.filter(project=project, to_status="CLOSED").count() == 1


def test_closed_v1_still_rejects_deprecated_receipt_writes():
    pmo, _, project, _, _ = setup_v2()
    project.commercial_workflow_version = 1
    project.status = "CLOSED"
    project.save(update_fields=["commercial_workflow_version", "status"])
    actor = actor_for(pmo)
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_cash_journal", "manage_cash_journal"],
        )
    )
    with pytest.raises(HttpError):
        ledger.settlement_create_receipt(
            actor,
            dict(
                project_id=project.pk,
                received_on=timezone.localdate(),
                amount="10",
                reference="blocked-v1",
                evidence_url="https://example.com/bank",
                idempotency_key="blocked-v1",
            ),
        )


def test_stage_only_invoicing_does_not_close_project():
    pmo, pm, project, phase, _ = setup_v2()
    approve(pmo, pm, phase)
    historical_invoice(actor_for(pmo), project, phase["acceptance_id"], "100", "phase-only")
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_closure_audit_failure_rolls_back_final_approval(monkeypatch):
    from modules.annotation.use_cases import delivery

    pmo, pm, project, final, _ = setup_v2(final=True)
    submitted = action(pm, final, "submit").json()

    def fail_closure(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(delivery, "_transition", fail_closure)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        action(pmo, submitted, "review", approve=True)
    project.refresh_from_db()
    assert project.status == "OPERATING"
    batch = AcceptanceBatch.objects.get(pk=final["acceptance_id"])
    assert batch.status == "SUBMITTED"
    assert batch.effective_at is None
    assert not AcceptanceBillingRequest.objects.filter(batch=batch).exists()


def test_unreviewed_phase_cannot_be_invoiced_before_or_after_final_closure():
    pmo, pm, project, phase, payload = setup_v2()
    actor = actor_for(pmo)
    final = post(pm, BASE, {**payload, "is_final": True, "idempotency_key": "final"}).json()
    phase = action(pm, phase, "submit").json()
    with pytest.raises(HttpError) as error:
        invoice(actor, project, phase["acceptance_id"], "100", "pending-phase")
    assert error.value.status_code == 409
    approve(pmo, pm, final)
    historical_invoice(actor, project, final["acceptance_id"], "100", "pending-final")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert action(pmo, phase, "review", approve=True).status_code == 200
    historical_invoice(actor, project, phase["acceptance_id"], "100", "approved-phase")
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_voided_batch_does_not_block_completion():
    pmo, pm, project, phase, payload = setup_v2()
    final = post(pm, BASE, {**payload, "is_final": True, "idempotency_key": "final"}).json()
    # Preserve compatibility with existing voided data; V2 exposes no new void action.
    AcceptanceBatch.objects.filter(pk=phase["acceptance_id"]).update(status="VOIDED")
    approve(pmo, pm, final)
    historical_invoice(actor_for(pmo), project, final["acceptance_id"], "100", "voided-phase")
    project.refresh_from_db()
    assert project.status == "CLOSED"


def assert_financial_projection(pmo, project, settings, invoice_status):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation import services
    from modules.iam.models import BusinessPermissionCutover

    for suffix in ("", "/settlement-summary"):
        response = pmo.get(f"/api/v1/annotation-projects/projects/{project.pk}{suffix}")
        assert response.status_code == 200, response.content
        assert response.json()["invoice_status"] == invoice_status
        assert response.json()["receipt_status"] == "ADJUSTMENT_PENDING"
    viewer, person = create_ready_actor(settings, suffix="closure-summary")
    grant_operation(person, "annotation.view_project", "all")
    grant_operation(person, "annotation.view_settlement_summary", "all")
    grant_operation(person, "annotation.view_settlement_invoice", "all")
    grant_operation(person, "annotation.view_settlement_receipt", "all")
    activate_granular_permissions()
    for read in (services.project_detail, services.project_settlement_summary):
        result = read(viewer, project.pk)
        assert result["invoice_status"] == invoice_status
        assert result["receipt_status"] == "ADJUSTMENT_PENDING"
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")


def test_open_receipt_adjustment_does_not_block_invoiced_closure_and_can_resolve_afterwards(
    settings,
):
    from tests.test_quotation_adjustments import amend, financial_project

    from modules.annotation.use_cases.acceptance_billing import billing_request_out
    from modules.annotation.use_cases.quotation_adjustments import (
        adjustment_out,
        quotation_adjustment_resolve,
    )

    pmo, _, actor, project, quote, batch, request, first, _ = financial_project(paid=False)
    adjustment = amend(pmo, project, quote, batch, "120.00")
    batch.effective_at = timezone.now()
    batch.save(update_fields=["effective_at"])
    project.status = "DELIVERY_COMPLETED"
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as duplicate:
        invoice(actor, project, batch.pk, "20", "amend-extra")
    assert duplicate.value.status_code == 409
    ledger.settlement_reverse_invoice(
        actor,
        first["id"],
        dict(
            version=first["version"],
            reason="按新金额重开",
            evidence_url="https://example.com/reverse",
        ),
    )
    corrected = historical_invoice(actor, project, batch.pk, "120", "amend-corrected")
    project.refresh_from_db()
    assert project.status == "CLOSED"
    request.refresh_from_db()
    assert request.status == "COMPLETED"
    assert billing_request_out(request, actor)["invoice_status"] == "COMPLETED"
    assert_financial_projection(pmo, project, settings, "COMPLETED")
    adjustment.refresh_from_db()
    assert adjustment.status == "OPEN"
    assert adjustment_out(actor, adjustment)["can_resolve"]
    payload = dict(
        version=adjustment.version,
        method="RECONCILE",
        amount="0.00",
        reference="closure-resolve",
        evidence_url="https://example.com/evidence",
        reason="票款核对完成",
        idempotency_key="closure-resolve",
    )
    with pytest.raises(HttpError):
        quotation_adjustment_resolve(actor, adjustment.pk, payload)
    seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=timezone.localdate(),
            amount="120.00",
            reference="closure-payment",
            evidence_url="https://example.com/bank",
            idempotency_key="closure-payment",
            allocations=[
                dict(receivable_id=corrected["allocations"][0]["receivable_id"], amount="120"),
            ],
        ),
    )
    quotation_adjustment_resolve(actor, adjustment.pk, payload)
    quotation_adjustment_resolve(actor, adjustment.pk, payload)
    assert adjustment.resolutions.count() == 1
    project.refresh_from_db()
    assert project.status == "CLOSED"


@pytest.mark.parametrize("target", ["80.00", "0.00"])
def test_excess_invoice_blocks_zero_confirmation_but_not_project_closure(settings, target):
    from tests.test_quotation_adjustments import amend, financial_project
    from tests.test_settlements import reverse_payload

    from modules.annotation.use_cases.acceptance_billing import billing_request_out
    from modules.annotation.use_cases.billing_closure import sync_project_billing_closure

    pmo, _, actor, project, quote, batch, request, original, _ = financial_project(paid=False)
    amend(pmo, project, quote, batch, target)
    batch.effective_at = timezone.now()
    batch.save(update_fields=["effective_at"])
    project.status = "DELIVERY_COMPLETED"
    project.save(update_fields=["status"])
    sync_project_billing_closure(actor, project.pk)
    project.refresh_from_db()
    assert project.status == "CLOSED"
    request.refresh_from_db()
    result = billing_request_out(request, actor)
    assert result["invoice_status"] == "ADJUSTMENT_PENDING"
    assert not result["can_complete_zero"]
    if Decimal(target) == 0:
        with pytest.raises(HttpError):
            complete_zero_request(actor, request.pk, {"reason": "尚未冲销"})
    assert_financial_projection(pmo, project, settings, "ADJUSTMENT_PENDING")
    ledger.settlement_reverse_invoice(actor, original["id"], reverse_payload())
    if Decimal(target) == 0:
        request.refresh_from_db()
        assert not billing_request_out(request, actor)["can_complete_zero"]
        complete_zero_application(actor, request)
    else:
        historical_invoice(actor, project, batch.pk, target, "corrected-amount")
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_final_approval_closes_even_if_financial_handoff_fails(monkeypatch):
    from modules.annotation.use_cases import acceptance_billing

    pmo, pm, project, final, _ = setup_v2(final=True)
    original = acceptance_billing.handoff_batch

    def unavailable(*args, **kwargs):
        raise RuntimeError("finance temporarily unavailable")

    monkeypatch.setattr(acceptance_billing, "handoff_batch", unavailable)
    accepted = approve(pmo, pm, final)
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert project.ended_on == timezone.localdate()
    assert accepted["status"] == "ACCEPTED"
    assert not accepted["can_retry_billing"]
    monkeypatch.setattr(acceptance_billing, "handoff_batch", original)
    retried = action(pmo, accepted, "retry-billing")
    assert retried.status_code == 409, retried.content
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert ProjectStatusHistory.objects.filter(project=project, to_status="CLOSED").count() == 1


def test_historical_closure_repair_checks_permission_version_evidence_and_is_idempotent():
    from modules.annotation import services

    pmo, pm, project, final, _ = setup_v2(final=True)
    approve(pmo, pm, final)
    project.refresh_from_db()
    project.status = "DELIVERY_COMPLETED"
    original_end = timezone.localdate() - timezone.timedelta(days=3)
    project.ended_on = original_end
    project.save(update_fields=["status", "ended_on"])
    before = ProjectStatusHistory.objects.filter(project=project).count()
    with pytest.raises(PermissionDenied):
        services.reconcile_final_acceptance_closure(
            actor_for(pm), project.pk, version=project.version
        )
    with pytest.raises(HttpError):
        services.reconcile_final_acceptance_closure(
            actor_for(pmo), project.pk, version=project.version - 1
        )
    result = services.reconcile_final_acceptance_closure(
        actor_for(pmo), project.pk, version=project.version
    )
    assert result["status"] == "CLOSED"
    project.refresh_from_db()
    assert project.ended_on == original_end
    assert ProjectStatusHistory.objects.filter(project=project).count() == before + 1
    services.reconcile_final_acceptance_closure(
        actor_for(pmo), project.pk, version=result["version"]
    )
    assert ProjectStatusHistory.objects.filter(project=project).count() == before + 1


def test_historical_closure_repair_requires_effective_final_acceptance():
    from modules.annotation import services

    pmo, _, project, _, _ = setup_v2(final=True)
    project.status = "DELIVERY_COMPLETED"
    project.save(update_fields=["status"])
    result = services.reconcile_final_acceptance_closure(
        actor_for(pmo), project.pk, version=project.version
    )
    assert result["status"] == "DELIVERY_COMPLETED"


def historical_invoice(actor, project, batch_id, amount, key):
    result = invoice(actor, project, batch_id, amount, key, _seed=True)
    from modules.annotation.use_cases.billing_closure import sync_project_billing_closure

    sync_project_billing_closure(actor, project.pk)
    return result


def complete_zero_application(actor, request):
    from modules.annotation import services

    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_billing_applications"
        )
    )
    request.batch.refresh_from_db()
    application = services.billing_application_create(
        actor,
        {
            "items": [{"acceptance_id": request.batch_id, "version": request.batch.version}],
            "idempotency_key": f"closure-zero-{request.pk}",
            "reason": "PMO arranged zero amount",
        },
    )
    return services.billing_application_action(
        actor,
        application["id"],
        {
            "version": application["version"],
            "idempotency_key": f"closure-complete-{request.pk}",
            "reason": "No invoice needed",
        },
        action="COMPLETED_ZERO",
    )
