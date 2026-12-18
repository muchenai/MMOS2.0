from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from tests.legacy_cash_helpers import seed_allocation, seed_receipt, seed_reversed_allocation
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_finance_1030_cash import default_cash_account
from tests.test_quotation_amendments import BASE, approved, grant, plan, post, preview, submit
from tests.test_settlements import reverse_payload

from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceEvent,
    Project,
    ProjectQuote,
    QuotationAdjustment,
)
from modules.annotation.models.billing_requests import AcceptanceBillingRequest
from modules.annotation.models.settlement import (
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
)
from modules.annotation.use_cases import settlements as ledger
from modules.iam.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def financial_project(*, paid=True):
    pmo, pm, project, quote = approved()
    grant(
        pmo, "apply_quotation_amendment", "adjust_quotation_history", "resolve_quotation_adjustment"
    )
    actor = User.objects.get(pk=pmo.session["_auth_user_id"])
    from modules.annotation.models import CustomerCompany
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    company = CustomerCompany.objects.create(
        customer=project.customer,
        company_code=f"QUOTE-CASH-{project.pk}",
        short_name="合成主体",
        full_name="合成主体有限公司",
        taxpayer_id=f"QUOTE-CASH-TAX-{project.pk}",
    )
    project.company = company
    project.save(update_fields=["company"])
    snapshot = basic_company_snapshot(company)
    actor.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_cash_journal", "manage_cash_journal"])
    )
    project.test_invoice_actor = actor
    project.test_invoice_files = {}
    customer = project.customer
    customer.customer_full_name = customer.customer_full_name or "合成客户有限公司"
    customer.taxpayer_id = customer.taxpayer_id or "SYNTHETIC-TAX"
    customer.save(update_fields=["customer_full_name", "taxpayer_id"])
    actor.user_permissions.add(
        *Permission.objects.filter(
            codename__in=["view_settlement", "manage_settlement", "record_receipt"]
        )
    )
    batch = AcceptanceBatch.objects.create(
        company=company,
        company_snapshot=snapshot,
        project=project,
        sequence=1,
        title="已通过",
        delivery_scope="全量",
        amount="100.00",
        workflow_version=2,
        status="ACCEPTED",
        is_final=True,
        recorded_by=actor,
    )
    event = AcceptanceEvent.objects.create(
        batch=batch, action="APPROVE", after={"amount": "100.00"}, recorded_by=actor
    )
    request = AcceptanceBillingRequest.objects.create(
        company=company,
        company_snapshot=snapshot,
        batch=batch,
        project=project,
        customer=project.customer,
        pm=project.pm,
        project_code=project.project_code,
        project_name=project.project_name,
        customer_name=project.customer.customer_name,
        customer_full_name=project.customer.customer_full_name,
        taxpayer_id=project.customer.taxpayer_id,
        invoice_project_name=project.customer.invoice_project_name,
        tax_classification_code=project.customer.tax_classification_code,
        pm_name=project.pm.name,
        acceptance_no="2610000001",
        amount="100.00",
        approved_at=timezone.now(),
        source_event=event,
        created_by=actor,
    )
    invoice = seed_invoice(actor, invoice_data(project, batch, "100.00", "first"))
    if not paid:
        return pmo, pm, actor, project, quote, batch, request, invoice, None
    receipt = seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="100.00",
            reference="BANK-REAL",
            evidence_url="https://example.com/bank",
            idempotency_key="cash",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    return pmo, pm, actor, project, quote, batch, request, invoice, receipt


def invoice_data(project, batch, amount, key):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.integration import services as file_services

    files = project.test_invoice_files
    if key not in files:
        files[key] = file_services.upload_file(
            project.test_invoice_actor,
            project.pk,
            "INVOICE",
            SimpleUploadedFile(f"invoice-{key}.png", PNG, content_type="image/png"),
        ).pk
    return dict(
        project_id=project.pk,
        invoice_no=key,
        issued_on=date.today(),
        amount=amount,
        invoice_file_id=files[key],
        evidence_url="https://example.com/invoice",
        idempotency_key=key,
        allocations=[dict(batch_id=batch.pk, amount=amount, due_date=date.today())],
    )


def amend(pmo, project, quote, batch, target):
    payload = plan(quote)
    payload["history"] = [dict(batch_id=batch.pk, target_amount=target)]
    response = submit(pmo, project, payload, direct=True, key="amend-" + str(quote["version"]))
    assert response.status_code == 200, response.content
    return QuotationAdjustment.objects.get(batch=batch, status="OPEN")


def resolve(pmo, row, **changes):
    row.refresh_from_db()
    return post(
        pmo,
        f"{BASE}/quotation-adjustments/{row.pk}/resolve",
        dict(
            version=row.version,
            method="RECONCILE",
            amount="0.00",
            reference="RESOLVE",
            evidence_url="https://example.com/evidence",
            reason="已核对财务事实",
            idempotency_key="resolve",
        )
        | changes,
    )


def test_lower_target_preserves_facts_and_reconcile_requires_actual_refund():
    pmo, _, actor, project, quote, batch, request, invoice, receipt = financial_project()
    row = amend(pmo, project, quote, batch, "80.00")
    request.refresh_from_db()
    assert request.amount == Decimal("100.00")
    assert request.current_target_amount == Decimal("80.00")
    assert request.status == "PENDING"
    assert request.source_event.after == {"amount": "100.00"}
    assert SettlementInvoice.objects.get(pk=invoice["id"]).amount == Decimal("100.00")
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("100.00")
    assert resolve(pmo, row).status_code == 409
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    ledger.settlement_reverse_invoice(actor, invoice["id"], reverse_payload())
    replacement = seed_invoice(actor, invoice_data(project, batch, "80.00", "replacement"))
    receipt_row = SettlementReceipt.objects.get(pk=receipt["id"])
    seed_allocation(
        actor,
        receipt_row.pk,
        dict(
            version=receipt_row.version,
            allocations=[
                dict(receivable_id=replacement["allocations"][0]["receivable_id"], amount="80.00")
            ],
        ),
    )
    assert resolve(pmo, row).status_code == 409
    row.refresh_from_db()
    refund = dict(
        version=row.version,
        method="REFUND",
        amount="20.00",
        receipt_id=receipt["id"],
        bank_account_id=default_cash_account().pk,
        reference="REFUND-REAL",
        evidence_url="https://example.com/refund",
        reason="银行实际退回20",
        idempotency_key="refund",
    )
    path = f"{BASE}/quotation-adjustments/{row.pk}/resolve"
    response = post(pmo, path, refund)
    assert response.status_code == 200, response.content
    assert post(pmo, path, refund).status_code == 200
    assert row.resolutions.count() == 1
    from modules.annotation.models.cash_journal import CashJournalEntry

    cash = CashJournalEntry.objects.get(source_kind="QUOTATION_REFUND")
    assert cash.expense == Decimal("20.00")
    assert row.resolutions.get().facts["cash_entry_id"] == cash.pk
    assert (
        ledger.settlement_receipts(actor, project_id=project.pk)["items"][0]["unallocated_amount"]
        == "0.00"
    )
    assert resolve(pmo, row).status_code == 200
    row.refresh_from_db()
    assert row.status == "RESOLVED"
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("100.00")
    assert not QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    detail = pmo.get(f"{BASE}/projects/{project.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["receipt_status"] == "PAID"
    retired_close = post(
        pmo,
        f"{BASE}/projects/{project.pk}/delivery-action",
        dict(version=project.version, action="CLOSE", reason="已结清"),
    )
    assert retired_close.status_code == 422, retired_close.content


@pytest.mark.parametrize("workflow_version", [1, 2])
@pytest.mark.parametrize(
    "target,amount,expected",
    [
        ("80.00", "120.00", 409),
        ("80.00", "80.00", 200),
        ("0.00", "120.00", 409),
        ("0.00", "0.00", 200),
        ("80.00", "0.00", 409),
    ],
)
def test_open_adjustment_blocks_amount_edit_but_allows_same_amount_metadata(
    workflow_version, target, amount, expected
):
    pmo, pm, _, project, quote, batch, _, _, _ = financial_project(paid=False)
    project.status = "OPERATING"
    project.commercial_workflow_version = workflow_version
    project.save(update_fields=["status", "commercial_workflow_version"])
    batch.status = "DRAFT"
    batch.workflow_version = workflow_version
    batch.save(update_fields=["status", "workflow_version"])
    adjustment = amend(pmo, project, quote, batch, target)
    batch.refresh_from_db()
    before_version = batch.version
    before_adjustment = QuotationAdjustment.objects.filter(pk=adjustment.pk).values().get()
    before_events = batch.events.count()
    response = pm.patch(
        f"{BASE}/acceptances/{batch.pk}",
        dict(
            version=batch.version,
            title="资料补充",
            delivery_scope="全量",
            amount=amount,
            is_final=True,
        ),
        content_type="application/json",
    )
    # Historical V1 batches are strictly read-only regardless of amount.
    effective_expected = 409 if workflow_version == 1 else expected
    assert response.status_code == effective_expected, response.content
    batch.refresh_from_db()
    assert batch.amount == Decimal(target)
    assert batch.version == before_version + int(effective_expected == 200)
    assert batch.events.count() == before_events + int(effective_expected == 200)
    assert QuotationAdjustment.objects.filter(pk=adjustment.pk).values().get() == before_adjustment
    if effective_expected == 200:
        assert batch.title == "资料补充"


def test_preview_invalidated_by_financial_fact_even_when_amount_unchanged():
    pmo, _, actor, project, quote, batch, _, invoice, receipt = financial_project()
    payload = plan(quote)
    payload["history"] = [dict(batch_id=batch.pk, target_amount="90.00")]
    impact = preview(pmo, project, payload)
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    response = post(
        pmo,
        f"{BASE}/projects/{project.pk}/quotation-amendments",
        dict(
            **payload,
            direct=True,
            idempotency_key="stale-finance",
            preview_fingerprint=impact["fingerprint"],
        ),
    )
    assert response.status_code == 409
    batch.refresh_from_db()
    assert batch.amount == Decimal("100.00")


def test_repeated_amendment_supersedes_difference_without_duplicate_cash():
    pmo, _, _, project, quote, batch, _, _, _ = financial_project()
    first = amend(pmo, project, quote, batch, "80.00")
    current = ProjectQuote.objects.get(pk=quote["quote_id"])
    second = amend(pmo, project, {**quote, "version": current.version}, batch, "60.00")
    first.refresh_from_db()
    assert first.status == "SUPERSEDED"
    assert second.target_amount == Decimal("60.00")
    result = pmo.get(f"{BASE}/projects/{project.pk}/quotation-adjustments").json()
    assert result["items"][0]["invoice_difference"] == "-40.00"
    assert resolve(pmo, first).status_code == 409


def test_transfer_creates_usable_same_customer_advance_and_no_fake_bank_receipt():
    pmo, _, actor, project, quote, batch, _, _, receipt = financial_project()
    row = amend(pmo, project, quote, batch, "80.00")
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    target = Project.objects.create(
        project_code="TRANSFER-1",
        project_name="转入项目",
        customer=project.customer,
        pm=project.pm,
        requirement=project.requirement,
        is_legacy=False,
        status="OPERATING",
    )
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{row.pk}/resolve",
        dict(
            version=row.version,
            method="TRANSFER_ADVANCE",
            amount="20.00",
            receipt_id=receipt["id"],
            target_project_id=target.pk,
            reference="TRANSFER-REAL",
            evidence_url="https://example.com/customer-transfer",
            reason="客户确认转下一项目预收",
            idempotency_key="transfer",
        ),
    )
    assert response.status_code == 200, response.content
    result = ledger.settlement_receipts(actor, project_id=target.pk)["items"][0]
    assert result["amount"] == "20.00"
    assert result["unallocated_amount"] == "20.00"
    assert result["source_kind"] == "INTERNAL_TRANSFER"
    from modules.annotation.models.cash_journal import CashJournalEntry

    assert not CashJournalEntry.objects.exists()
    assert result["can_reverse"] is False
    # Current cash authority still exposes no independent receipt-reversal
    # command. These remain real denial checks, not historical fixture writes.
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="annotation",
            codename__in=["view_cash_journal", "manage_cash_journal"],
        )
    )
    from ninja.errors import HttpError

    with pytest.raises(HttpError):
        ledger.settlement_reverse_receipt(actor, result["id"], reverse_payload())
    source = SettlementReceipt.objects.get(pk=receipt["id"])
    with pytest.raises(HttpError):
        ledger.settlement_reverse_receipt(actor, source.pk, reverse_payload(source.version))
    context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
    assert context.status_code == 200, context.content
    assert context.json()["max_outgoing_amount"] == "0.00"
    assert context.json()["receipts"][0]["available_amount"] == "80.00"
    assert (
        ledger.settlement_receipts(actor, project_id=project.pk)["items"][0]["unallocated_amount"]
        == "80.00"
    )


def test_pending_adjustment_keeps_project_receipt_status_pending_even_when_totals_match():
    pmo, _, _, project, quote, batch, _, _, _ = financial_project()
    amend(pmo, project, quote, batch, "100.00")
    assert QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    detail = pmo.get(f"{BASE}/projects/{project.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["receipt_status"] == "ADJUSTMENT_PENDING"
    retired_close = post(
        pmo,
        f"{BASE}/projects/{project.pk}/delivery-action",
        dict(version=project.version, action="CLOSE", reason="不能绕过差额"),
    )
    assert retired_close.status_code == 422, retired_close.content


def test_repeated_amendment_during_invoice_reversal_retains_refundable_bank_balance():
    pmo, _, actor, project, quote, batch, _, invoice, receipt = financial_project()
    first = amend(pmo, project, quote, batch, "80.00")
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    ledger.settlement_reverse_invoice(actor, invoice["id"], reverse_payload())
    current = ProjectQuote.objects.get(pk=quote["quote_id"])
    second = amend(pmo, project, {**quote, "version": current.version}, batch, "60.00")
    first.refresh_from_db()
    assert first.status == "SUPERSEDED"
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{second.pk}/resolve",
        dict(
            version=second.version,
            method="REFUND",
            amount="40.00",
            receipt_id=receipt["id"],
            bank_account_id=default_cash_account().pk,
            reference="REFUND-MID",
            evidence_url="https://example.com/refund",
            reason="真实退回40",
            idempotency_key="refund-mid",
        ),
    )
    assert response.status_code == 200, response.content
    assert (
        ledger.settlement_receipts(actor, project_id=project.pk)["items"][0]["unallocated_amount"]
        == "60.00"
    )


def test_oversized_duplicate_or_unreleased_refund_rejected_and_source_kind_cannot_be_forged():
    pmo, _, actor, project, quote, batch, _, _, receipt = financial_project()
    row = amend(pmo, project, quote, batch, "80.00")
    payload = dict(
        version=row.version,
        method="REFUND",
        amount="20.00",
        receipt_id=receipt["id"],
        bank_account_id=default_cash_account().pk,
        reference="REFUND-X",
        evidence_url="https://example.com/refund",
        reason="真实退款",
        idempotency_key="refund",
    )
    path = f"{BASE}/quotation-adjustments/{row.pk}/resolve"
    assert post(pmo, path, payload).status_code == 409
    seed_reversed_allocation(actor, receipt["allocations"][0]["id"], reverse_payload())
    assert post(pmo, path, {**payload, "amount": "20.01"}).status_code == 409
    assert post(pmo, path, payload).status_code == 200
    row.refresh_from_db()
    assert (
        post(
            pmo,
            path,
            {**payload, "version": row.version, "idempotency_key": "new", "reference": "REFUND-X"},
        ).status_code
        == 409
    )
    forged = post(
        pmo,
        f"{BASE}/settlement/receipts",
        dict(
            project_id=project.pk,
            amount="20.00",
            received_on=date.today().isoformat(),
            reference="FORGED",
            evidence_url="https://example.com/proof",
            idempotency_key="forged",
            source_kind="INTERNAL_TRANSFER",
        ),
    )
    assert forged.status_code == 422


def correct_invoice_and_reallocate(
    actor, project, batch, invoice, receipt_id, allocation_id, target, key
):
    seed_reversed_allocation(actor, allocation_id, reverse_payload())
    ledger.settlement_reverse_invoice(actor, invoice["id"], reverse_payload())
    replacement = seed_invoice(actor, invoice_data(project, batch, target, key))
    receipt = SettlementReceipt.objects.get(pk=receipt_id)
    seed_allocation(
        actor,
        receipt_id,
        dict(
            version=receipt.version,
            allocations=[
                dict(receivable_id=replacement["allocations"][0]["receivable_id"], amount=target)
            ],
        ),
    )
    return replacement


def refund_payload(row, receipt_id, amount, key):
    row.refresh_from_db()
    return dict(
        version=row.version,
        method="REFUND",
        amount=amount,
        receipt_id=receipt_id,
        bank_account_id=default_cash_account().pk,
        reference=key,
        evidence_url="https://example.com/actual-refund",
        reason="银行退款凭证已核验",
        idempotency_key=key,
    )


def test_shared_receipt_refund_is_attributed_only_to_its_own_batch():
    pmo, _, actor, project, quote, batch_a, _, invoice_a, _ = financial_project(paid=False)
    batch_b = AcceptanceBatch.objects.create(
        project=project,
        sequence=2,
        title="第二批次",
        delivery_scope="第二批",
        amount="100.00",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    invoice_b = seed_invoice(actor, invoice_data(project, batch_b, "100.00", "second"))
    receipt = seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="200.00",
            reference="SHARED-BANK",
            evidence_url="https://example.com/bank-200",
            idempotency_key="shared-bank",
            allocations=[
                dict(receivable_id=invoice_a["allocations"][0]["receivable_id"], amount="100.00"),
                dict(receivable_id=invoice_b["allocations"][0]["receivable_id"], amount="100.00"),
            ],
        ),
    )
    first = amend(pmo, project, quote, batch_a, "50.00")
    correct_invoice_and_reallocate(
        actor,
        project,
        batch_a,
        invoice_a,
        receipt["id"],
        receipt["allocations"][0]["id"],
        "50.00",
        "replacement-a",
    )
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{first.pk}/resolve",
        refund_payload(first, receipt["id"], "50.00", "refund-a"),
    )
    assert response.status_code == 200, response.content
    current = ProjectQuote.objects.get(pk=quote["quote_id"])
    second = amend(pmo, project, {**quote, "version": current.version}, batch_b, "50.00")
    correct_invoice_and_reallocate(
        actor,
        project,
        batch_b,
        invoice_b,
        receipt["id"],
        receipt["allocations"][1]["id"],
        "50.00",
        "replacement-b",
    )
    context = pmo.get(f"{BASE}/quotation-adjustments/{second.pk}/resolution-context")
    assert context.status_code == 200, context.content
    assert context.json()["max_outgoing_amount"] == "50.00"
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{second.pk}/resolve",
        refund_payload(second, receipt["id"], "50.00", "refund-b"),
    )
    assert response.status_code == 200, response.content
    assert (
        ledger.settlement_receipts(actor, project_id=project.pk)["items"][0]["unallocated_amount"]
        == "0.00"
    )
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("200.00")
    assert first.resolutions.get().amount == Decimal("50.00")
    assert second.resolutions.get().amount == Decimal("50.00")
    assert (
        resolve(pmo, first, reference="reconcile-a", idempotency_key="reconcile-a").status_code
        == 200
    )
    assert (
        resolve(pmo, second, reference="reconcile-b", idempotency_key="reconcile-b").status_code
        == 200
    )
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == second.status == "RESOLVED"


def test_receipt_after_amendment_can_refund_excess_without_rewriting_snapshot():
    pmo, _, actor, project, quote, batch, _, invoice, _ = financial_project(paid=False)
    row = amend(pmo, project, quote, batch, "80.00")
    frozen_before = dict(row.before)
    assert frozen_before["cash_basis"] == "0.00"
    receipt = seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="100.00",
            reference="LATER-BANK",
            evidence_url="https://example.com/later-bank",
            idempotency_key="later-bank",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    correct_invoice_and_reallocate(
        actor,
        project,
        batch,
        invoice,
        receipt["id"],
        receipt["allocations"][0]["id"],
        "80.00",
        "replacement-later",
    )
    context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
    assert context.status_code == 200, context.content
    assert context.json()["max_outgoing_amount"] == "20.00"
    assert context.json()["receipts"][0]["available_amount"] == "20.00"
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{row.pk}/resolve",
        refund_payload(row, receipt["id"], "20.00", "refund-later"),
    )
    assert response.status_code == 200, response.content
    assert row.resolutions.get().facts["cash_basis"] == "100.00"
    context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
    assert context.json()["max_outgoing_amount"] == "0.00"
    excessive = post(
        pmo,
        f"{BASE}/quotation-adjustments/{row.pk}/resolve",
        refund_payload(row, receipt["id"], "0.01", "refund-extra"),
    )
    assert excessive.status_code == 409
    assert resolve(pmo, row).status_code == 200
    row.refresh_from_db()
    assert row.before == frozen_before
    assert row.status == "RESOLVED"
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("100.00")


def test_refund_then_increased_allocation_retains_cash_for_later_refund_and_close():
    pmo, _, actor, project, quote, batch, request, invoice, _ = financial_project(paid=False)
    original_invoice_id = invoice["id"]
    receipt = seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="200.00",
            reference="REAL-BANK-200",
            evidence_url="https://example.com/bank-200",
            idempotency_key="bank-200",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    original_allocation_id = receipt["allocations"][0]["id"]
    rows = []
    snapshots = []
    historical_invoice_ids = []
    for target, key in [
        ("50.00", "reduce-50"),
        ("150.00", "increase-150"),
        ("100.00", "reduce-100"),
    ]:
        current = ProjectQuote.objects.get(pk=quote["quote_id"])
        row = amend(pmo, project, {**quote, "version": current.version}, batch, target)
        rows.append(row)
        snapshots.append(dict(row.before))
        historical_invoice_ids.append(invoice["id"])
        allocation = ReceiptAllocation.objects.get(receipt_id=receipt["id"], status="POSTED")
        invoice = correct_invoice_and_reallocate(
            actor, project, batch, invoice, receipt["id"], allocation.pk, target, key
        )
        if target == "50.00":
            response = post(
                pmo,
                f"{BASE}/quotation-adjustments/{row.pk}/resolve",
                refund_payload(row, receipt["id"], "50.00", "first-real-refund-50"),
            )
            assert response.status_code == 200, response.content
            first_evidence = row.resolutions.values().get()

    context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
    assert context.status_code == 200, context.content
    assert context.json()["max_outgoing_amount"] == "50.00"
    assert context.json()["receipts"][0]["available_amount"] == "50.00"
    assert row.before["cash_basis"] == "150.00"  # Preview uses the same chronological facts.
    assert (
        post(
            pmo,
            f"{BASE}/quotation-adjustments/{row.pk}/resolve",
            refund_payload(row, receipt["id"], "50.01", "over-refund-before"),
        ).status_code
        == 409
    )
    payload = refund_payload(row, receipt["id"], "50.00", "second-real-refund-50")
    response = post(pmo, f"{BASE}/quotation-adjustments/{row.pk}/resolve", payload)
    assert response.status_code == 200, response.content
    assert post(pmo, f"{BASE}/quotation-adjustments/{row.pk}/resolve", payload).status_code == 200
    assert row.resolutions.count() == 1
    assert (
        post(
            pmo,
            f"{BASE}/quotation-adjustments/{row.pk}/resolve",
            refund_payload(row, receipt["id"], "0.01", "over-refund-after"),
        ).status_code
        == 409
    )
    assert resolve(pmo, row).status_code == 200
    assert not QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    assert rows[0].resolutions.values().get() == first_evidence
    for adjustment, snapshot in zip(rows, snapshots, strict=True):
        adjustment.refresh_from_db()
        assert adjustment.before == snapshot
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("200.00")
    assert SettlementInvoice.objects.get(pk=original_invoice_id).amount == Decimal("100.00")
    assert list(
        SettlementInvoice.objects.filter(pk__in=historical_invoice_ids)
        .order_by("pk")
        .values_list("amount", "status")
    ) == [
        (Decimal("100.00"), "REVERSED"),
        (Decimal("50.00"), "REVERSED"),
        (Decimal("150.00"), "REVERSED"),
    ]
    assert list(
        ReceiptAllocation.objects.filter(receipt_id=receipt["id"])
        .order_by("pk")
        .values_list("amount", "status")
    ) == [
        (Decimal("100.00"), "REVERSED"),
        (Decimal("50.00"), "REVERSED"),
        (Decimal("150.00"), "REVERSED"),
        (Decimal("100.00"), "POSTED"),
    ]
    assert ReceiptAllocation.objects.get(pk=original_allocation_id).amount == Decimal("100.00")
    request.refresh_from_db()
    assert request.amount == Decimal("100.00")
    assert request.source_event.after == {"amount": "100.00"}
    assert not QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    detail = pmo.get(f"{BASE}/projects/{project.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["receipt_status"] == "PAID"


def split_allocations_after_refund():
    pmo, _, actor, project, quote, batch, request, invoice, _ = financial_project(paid=False)
    receipt = seed_receipt(
        actor,
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="200.00",
            reference="SPLIT-BANK-200",
            evidence_url="https://example.com/bank-200",
            idempotency_key="split-bank",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="40.00")
            ],
        ),
    )
    receipt = seed_allocation(
        actor,
        receipt["id"],
        dict(
            version=receipt["version"],
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="60.00")
            ],
        ),
    )
    assert [line["amount"] for line in receipt["allocations"]] == ["40.00", "60.00"]
    assert receipt["unallocated_amount"] == "100.00"
    row = amend(pmo, project, quote, batch, "50.00")
    response = post(
        pmo,
        f"{BASE}/quotation-adjustments/{row.pk}/resolve",
        refund_payload(row, receipt["id"], "50.00", "split-actual-refund-50"),
    )
    assert response.status_code == 200, response.content
    return pmo, actor, project, batch, request, invoice, receipt, row


def test_split_reversals_after_refund_do_not_reopen_outgoing_and_can_close():
    pmo, actor, project, batch, request, invoice, receipt, row = split_allocations_after_refund()
    frozen_before = dict(row.before)
    first_evidence = row.resolutions.values().get()
    maxima = []
    for allocation in receipt["allocations"]:
        seed_reversed_allocation(actor, allocation["id"], reverse_payload())
        context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
        assert context.status_code == 200, context.content
        maxima.append(context.json()["max_outgoing_amount"])
    assert maxima == ["0.00", "0.00"]
    assert (
        post(
            pmo,
            f"{BASE}/quotation-adjustments/{row.pk}/resolve",
            refund_payload(row, receipt["id"], "10.00", "split-invalid-second-refund"),
        ).status_code
        == 409
    )
    target = Project.objects.create(
        project_code="SPLIT-TRANSFER",
        project_name="合法同客户目标项目",
        customer=project.customer,
        pm=project.pm,
        requirement=project.requirement,
        is_legacy=False,
        status="OPERATING",
    )
    assert (
        post(
            pmo,
            f"{BASE}/quotation-adjustments/{row.pk}/resolve",
            refund_payload(row, receipt["id"], "10.00", "split-invalid-transfer")
            | dict(method="TRANSFER_ADVANCE", target_project_id=target.pk),
        ).status_code
        == 409
    )
    assert not SettlementReceipt.objects.filter(project=target).exists()
    assert row.resolutions.values().get() == first_evidence
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("200.00")
    assert SettlementInvoice.objects.get(pk=invoice["id"]).amount == Decimal("100.00")
    response = post(pmo, f"{BASE}/settlement/invoices/{invoice['id']}/reverse", reverse_payload())
    assert response.status_code == 200, response.content
    replacement = seed_invoice(actor, invoice_data(project, batch, "50.00", "split-reissue"))
    seed_allocation(
        actor,
        receipt["id"],
        dict(
            version=SettlementReceipt.objects.get(pk=receipt["id"]).version,
            allocations=[
                dict(receivable_id=replacement["allocations"][0]["receivable_id"], amount="50.00")
            ],
        ),
    )
    # The original unrelated advance100 must still be allocated, not silently refunded.
    assert resolve(pmo, row).status_code == 409
    batch_b = AcceptanceBatch.objects.create(
        project=project,
        sequence=2,
        title="原预收对应的另一批次",
        delivery_scope="第二批",
        amount="100.00",
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    invoice_b = seed_invoice(actor, invoice_data(project, batch_b, "100.00", "advance-b"))
    seed_allocation(
        actor,
        receipt["id"],
        dict(
            version=SettlementReceipt.objects.get(pk=receipt["id"]).version,
            allocations=[
                dict(receivable_id=invoice_b["allocations"][0]["receivable_id"], amount="100.00")
            ],
        ),
    )
    from modules.annotation.use_cases.quotation_cash import current_cash_by_receipt

    assert current_cash_by_receipt(project.pk, batch.pk) == {receipt["id"]: Decimal("50.00")}
    assert current_cash_by_receipt(project.pk, batch_b.pk) == {receipt["id"]: Decimal("100.00")}
    assert resolve(pmo, row).status_code == 200
    assert row.resolutions.filter(method="REFUND").count() == 1
    assert row.resolutions.filter(method="REFUND").values().get() == first_evidence
    row.refresh_from_db()
    assert row.before == frozen_before
    assert row.status == "RESOLVED"
    assert not QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    request.refresh_from_db()
    assert request.amount == Decimal("100.00")
    assert request.source_event.after == {"amount": "100.00"}
    assert SettlementReceipt.objects.get(pk=receipt["id"]).amount == Decimal("200.00")
    assert SettlementInvoice.objects.get(pk=invoice["id"]).amount == Decimal("100.00")
    assert list(
        ReceiptAllocation.objects.filter(receipt_id=receipt["id"])
        .order_by("pk")
        .values_list("amount", "status")
    ) == [
        (Decimal("40.00"), "REVERSED"),
        (Decimal("60.00"), "REVERSED"),
        (Decimal("50.00"), "POSTED"),
        (Decimal("100.00"), "POSTED"),
    ]
    assert not QuotationAdjustment.objects.filter(project=project, status="OPEN").exists()
    detail = pmo.get(f"{BASE}/projects/{project.pk}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["receipt_status"] == "PAID"


def test_partial_reallocation_after_refund_cannot_attribute_more_than_new_amount():
    pmo, actor, _, _, _, invoice, receipt, row = split_allocations_after_refund()
    first_evidence = row.resolutions.values().get()
    allocation = receipt["allocations"][0]
    seed_reversed_allocation(actor, allocation["id"], reverse_payload())
    seed_allocation(
        actor,
        receipt["id"],
        dict(
            version=SettlementReceipt.objects.get(pk=receipt["id"]).version,
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="40.00")
            ],
        ),
    )
    context = pmo.get(f"{BASE}/quotation-adjustments/{row.pk}/resolution-context")
    assert context.status_code == 200, context.content
    assert context.json()["max_outgoing_amount"] == "40.00"  # cash50 + new40 - target50.
    assert context.json()["receipts"][0]["available_amount"] == "50.00"
    assert (
        post(
            pmo,
            f"{BASE}/quotation-adjustments/{row.pk}/resolve",
            refund_payload(row, receipt["id"], "40.01", "partial-over-refund"),
        ).status_code
        == 409
    )
    assert row.resolutions.values().get() == first_evidence


@pytest.mark.parametrize(("target", "cleared"), [("5.00", True), ("6.00", False)])
def test_quotation_drop_rechecks_exclusive_tax(target, cleared):
    pmo, _, reviewer, project, quote, batch, *_ = financial_project(paid=False)
    batch.tax_amount = Decimal("6.00")
    batch.tax_basis = "EXCLUSIVE"
    batch.tax_confirmed_by = reviewer
    batch.tax_confirmed_at = timezone.now()
    batch.save()
    amend(pmo, project, quote, batch, target)
    batch.refresh_from_db()
    assert batch.amount == Decimal(target)
    assert batch.tax_amount == (None if cleared else Decimal("6.00"))
    assert (batch.tax_confirmed_at is None) == cleared
    event = AcceptanceEvent.objects.get(batch=batch, action="QUOTATION_AMEND")
    assert event.before["tax_amount"] == "6.00"
