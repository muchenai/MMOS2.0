"""Customer ledger (chapter 4) and confirmation-must-not-create-income (chapter 1.3/5.4).

The income assertion is the delivery gate: confirming an invoice may only move the invoice
status, the acceptance billing request and the project master status.  Any settlement
receipt or receipt allocation created by confirmation would be a real-money record that the
business never authorised.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from tests.test_acceptance_v2 import setup_v2
from tests.test_controlled_files import PNG
from tests.test_quotations import post

from modules.annotation.invoice_money import split_gross
from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, Customer
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
)
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.project_flow import ProjectWorkItem
from modules.annotation.models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)

pytestmark = pytest.mark.django_db
GROUP_URL = "/api/v1/annotation-projects/settlement/invoices/from-group"


@pytest.fixture(autouse=True)
def finance_settings(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def one_acceptance_project(*, customer=None, amount="100.00"):
    """A single accepted rev7 acceptance, exactly what PMO approval produces."""
    pmo, pm, project, initial, _ = setup_v2()
    project.customer.customer_full_name = "示例客户有限公司"
    project.customer.taxpayer_id = "TEST-TAX-001"
    project.customer.save(update_fields=["customer_full_name", "taxpayer_id"])
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    project.flow_revision = 7
    project.status = "CLOSED"
    project.save()
    batch = AcceptanceBatch.objects.get(pk=initial["acceptance_id"])
    at = timezone.now()
    batch.status = "ACCEPTED"
    batch.approved_at = batch.effective_at = at
    batch.approved_by = actor
    batch.acceptance_no = f"S{batch.pk:09d}"
    batch.period_start = date(2026, 10, 1)
    batch.period_end = date(2026, 10, 8)
    batch.amount = Decimal(amount)
    batch.save()
    snapshot = {
        "project_id": project.project_id,
        "customer_id": project.customer_id,
        "pm_id": project.pm_id,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_name": project.customer.customer_name,
        "pm_name": project.pm.name,
        "acceptance_no": batch.acceptance_no,
        "amount": str(batch.amount),
        "is_final": batch.is_final,
        "period_start": "2026-10-01",
        "period_end": "2026-10-08",
        "approved_at": at.isoformat(),
        "evidence_file_id": batch.evidence_file_id,
    }
    event = AcceptanceEvent.objects.create(
        batch=batch, action="APPROVE", after={"billing_snapshot": snapshot}, recorded_by=actor
    )
    # A one-member group is how the existing rev7 path represents a single acceptance.
    group = AcceptanceApprovalGroup.objects.create(
        customer=project.customer,
        total_amount=batch.amount,
        approved_by=actor,
        approved_at=at,
        idempotency_key=str(uuid4()),
        request_hash="a" * 64,
    )
    AcceptanceApprovalMember.objects.create(
        group=group, batch=batch, amount=batch.amount, snapshot=snapshot, source_event=event
    )
    request = AcceptanceBillingRequest.objects.create(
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
        acceptance_no=batch.acceptance_no,
        amount=batch.amount,
        approved_at=at,
        source_event=event,
        created_by=actor,
    )
    work = ProjectWorkItem.objects.create(
        project=project,
        kind="ACCEPTANCE_GROUP_FINANCE",
        audience="FINANCE",
        source_key=f"acceptance-group:{group.pk}:finance",
        title="合并开票",
        evidence={
            "approval_group_id": group.pk,
            "customer_id": project.customer_id,
            "total_amount": str(batch.amount),
            "member_count": 1,
            "members": [
                {
                    "billing_request_id": request.pk,
                    "batch_id": batch.pk,
                    "project_code": request.project_code,
                    "project_name": request.project_name,
                    "acceptance_no": request.acceptance_no,
                    "amount": str(batch.amount),
                    "current_target_amount": str(batch.amount),
                    "customer_name": request.customer_name,
                    "customer_full_name": request.customer_full_name,
                    "taxpayer_id": request.taxpayer_id,
                    "invoice_project_name": request.invoice_project_name,
                    "tax_classification_code": request.tax_classification_code,
                    "payment_terms_days": project.customer.payment_terms_days,
                    "pm_name": request.pm_name,
                    "status": "PENDING",
                }
            ],
        },
    )
    AcceptanceGroupHandoff.objects.create(group=group, status="READY", finance_work_item=work)
    uploaded = pmo.post(
        "/api/v1/integrations/files",
        {
            "project_id": project.pk,
            "purpose": "INVOICE",
            "file": SimpleUploadedFile("invoice.png", PNG),
        },
    )
    assert uploaded.status_code == 200, uploaded.content
    body = {
        "group_id": group.pk,
        "invoice_no": f"INV-{group.pk}",
        "issued_on": "2026-10-20",
        "amount": str(batch.amount),
        "invoice_file_id": uploaded.json()["file_id"],
        "evidence_url": "https://example.com/invoice",
        "idempotency_key": f"key-{group.pk}",
        "allocations": [
            {"batch_id": batch.pk, "amount": str(batch.amount), "due_date": "2026-11-20"}
        ],
    }
    return pmo, pm, project, batch, group, request, work, body


# --------------------------------------------------------------------------- chapter 4


def test_customer_billing_fields_are_optional_and_read_back():
    customer = Customer.objects.create(
        customer_code="KH900001",
        customer_name="账期为空客户",
        customer_full_name="账期为空客户有限公司",
        taxpayer_id="91310000MA1K3XYZ12",
        contact_name="王敏",
        invoice_project_name="数字化平台建设",
        tax_classification_code="3040101",
        payment_terms_days=None,
    )
    assert customer.contact_name == "王敏"
    assert customer.invoice_project_name == "数字化平台建设"
    assert customer.tax_classification_code == "3040101"
    # An empty term still allows the customer to exist and to be invoiced.
    assert customer.payment_terms_days is None
    assert customer.version == 1


def test_customer_code_is_generated_and_never_reused_on_rename():
    pmo, _, project, *_ = one_acceptance_project()
    original_code = project.customer.customer_code
    response = pmo.patch(
        f"/api/v1/annotation-projects/customers/{project.customer_id}",
        {
            "customer_name": "改名后的客户",
            "customer_full_name": "改名后的客户有限公司",
            "version": project.customer.version,
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["customer_code"] == original_code
    assert row["customer_name"] == "改名后的客户"


def test_duplicate_customer_name_is_rejected_and_original_row_survives():
    pmo, _, project, *_ = one_acceptance_project()
    Customer.objects.create(customer_code="KH900002", customer_name="唯一客户名")
    before = Customer.objects.get(pk=project.customer_id).customer_name
    response = pmo.patch(
        f"/api/v1/annotation-projects/customers/{project.customer_id}",
        {"customer_name": "唯一客户名", "version": project.customer.version},
        content_type="application/json",
    )
    assert response.status_code == 409
    assert Customer.objects.get(pk=project.customer_id).customer_name == before


def test_stale_version_is_rejected_instead_of_overwriting():
    pmo, _, project, *_ = one_acceptance_project()
    customer = Customer.objects.get(pk=project.customer_id)
    stale = customer.version
    first = pmo.patch(
        f"/api/v1/annotation-projects/customers/{customer.pk}",
        {"customer_name": "并发客户甲", "version": stale},
        content_type="application/json",
    )
    assert first.status_code == 200, first.content
    second = pmo.patch(
        f"/api/v1/annotation-projects/customers/{customer.pk}",
        {"customer_name": "并发客户乙", "version": stale},
        content_type="application/json",
    )
    assert second.status_code == 409
    assert Customer.objects.get(pk=customer.pk).customer_name == "并发客户甲"


def test_customer_edit_syncs_pending_request_but_never_a_confirmed_invoice():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    before_tax = request.taxpayer_id
    Customer.objects.filter(pk=project.customer_id).update(taxpayer_id="NEW-TAX-999")

    from modules.annotation.use_cases.catalog import sync_pending_billing_customer

    sync_pending_billing_customer(Customer.objects.get(pk=project.customer_id))
    request.refresh_from_db()
    assert request.taxpayer_id == "NEW-TAX-999"

    # Confirm the invoice, then edit the customer again.
    assert post(pmo, GROUP_URL, body).status_code == 200
    request.refresh_from_db()
    assert request.status == "COMPLETED"
    issued_tax = request.taxpayer_id
    Customer.objects.filter(pk=project.customer_id).update(taxpayer_id="LATER-TAX-000")
    sync_pending_billing_customer(Customer.objects.get(pk=project.customer_id))
    request.refresh_from_db()
    assert request.taxpayer_id == issued_tax
    assert before_tax != issued_tax


def test_pm_and_pmo_only_see_three_customer_fields():
    pmo, pm, project, *_ = one_acceptance_project()
    response = pm.get("/api/v1/annotation-projects/customers/summary-fields")
    assert response.status_code == 200, response.content
    item = response.json()["items"][0]
    assert set(item) == {"customer_id", "customer_code", "customer_name", "customer_full_name"}


# ---------------------------------------------------------- confirmation creates no income


def test_confirming_invoice_creates_no_receipt_and_no_allocation():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    assert SettlementReceipt.objects.count() == 0

    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 200, response.content

    # The delivery gate: confirmation is not money.
    assert CashJournalEntry.objects.count() == 0
    assert SettlementReceipt.objects.count() == 0
    assert ReceiptAllocation.objects.count() == 0
    # Only receivable facts are created, one per positive acceptance.
    assert SettlementReceivable.objects.count() == 1
    assert InvoiceAllocation.objects.count() == 1

    request.refresh_from_db()
    work.refresh_from_db()
    assert request.status == "COMPLETED"
    assert work.status == "DONE"


def test_confirming_invoice_updates_project_master_invoice_status():
    from modules.annotation.use_cases.delivery import project_progress

    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    assert post(pmo, GROUP_URL, body).status_code == 200
    project.refresh_from_db()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    progress = project_progress(actor, project)
    assert progress["invoice_status"] == "COMPLETED"
    # Issuing creates a receivable, so the receipt side reads "unpaid" - which is correct.
    # What must never happen is any actual money record.
    assert progress["receipt_status"] == "UNPAID"
    assert SettlementReceipt.objects.count() == 0
    assert ReceiptAllocation.objects.count() == 0


def test_confirmation_is_idempotent_and_creates_one_invoice():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    first = post(pmo, GROUP_URL, body)
    assert first.status_code == 200
    second = post(pmo, GROUP_URL, body)
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert SettlementInvoice.objects.count() == 1
    assert SettlementReceipt.objects.count() == 0


def test_single_invoice_override_freezes_buyer_without_changing_customer_or_request():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    body["allocations"][0].update(
        customer_full_name="实际购买方",
        taxpayer_id="REAL-TAX",
        invoice_project_name="实际项目名称",
        tax_classification_code="REAL-CODE",
    )
    before_customer = Customer.objects.get(pk=project.customer_id)
    invalid = dict(body)
    invalid["allocations"] = [body["allocations"][0] | {"taxpayer_id": " "}]
    assert post(pmo, GROUP_URL, invalid).status_code == 422
    assert not SettlementInvoice.objects.exists()
    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 200, response.content
    line = response.json()["allocations"][0]
    assert line["customer_full_name"] == "实际购买方"
    assert line["taxpayer_id"] == "REAL-TAX"
    assert line["invoice_project_name"] == "实际项目名称"
    assert line["tax_classification_code"] == "REAL-CODE"
    request.refresh_from_db()
    project.customer.refresh_from_db()
    assert request.customer_full_name == before_customer.customer_full_name
    assert project.customer.taxpayer_id == before_customer.taxpayer_id
    work.refresh_from_db()
    assert work.evidence["members"][0]["customer_full_name"] == "实际购买方"
    assert work.evidence["members"][0]["taxpayer_id"] == "REAL-TAX"


def test_missing_historical_buyer_requires_correction_before_confirmation():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    AcceptanceBillingRequest.objects.filter(pk=request.pk).update(
        customer_full_name="", taxpayer_id=""
    )
    assert post(pmo, GROUP_URL, body).status_code == 422
    assert not SettlementInvoice.objects.exists()
    body["allocations"][0].update(customer_full_name="实际购买方", taxpayer_id="ACTUAL-TAX")
    assert post(pmo, GROUP_URL, body).status_code == 200


@pytest.mark.parametrize("legacy", [False, True])
def test_invoice_file_cannot_be_reused_by_another_active_invoice(legacy):
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    SettlementInvoice.objects.create(
        project=project,
        actor=actor,
        invoice_no="ALREADY-ISSUED",
        issued_on=date(2026, 10, 20),
        amount=Decimal("100.00"),
        invoice_file_id=body["invoice_file_id"],
        evidence_url="",
        idempotency_key="already-issued",
        request_hash="existing",
    )
    if legacy:
        type(project).objects.filter(pk=project.pk).update(flow_revision=6)
        url = "/api/v1/annotation-projects/settlement/invoices"
        body = {
            "project_id": project.pk,
            "invoice_no": "NEW-ISSUED",
            "issued_on": "2026-10-20",
            "amount": "100.00",
            "idempotency_key": "new-issued",
            "invoice_file_id": body["invoice_file_id"],
            "allocations": [{"batch_id": batch.pk, "amount": "100.00"}],
        }
    else:
        url = GROUP_URL
    assert post(pmo, url, body).status_code == 409
    assert SettlementInvoice.objects.count() == 1


def test_old_invoice_entry_requires_real_file_and_effective_full_acceptance():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    Project = type(project)
    Project.objects.filter(pk=project.pk).update(flow_revision=6)
    url = "/api/v1/annotation-projects/settlement/invoices"
    legacy = {
        "project_id": project.pk,
        "invoice_no": "OLD-FLOW-1",
        "issued_on": body["issued_on"],
        "amount": "100.00",
        "invoice_file_id": body["invoice_file_id"],
        "idempotency_key": "old-flow-1",
        "allocations": [{"batch_id": batch.pk, "amount": "100.00"}],
    }
    missing = {key: value for key, value in legacy.items() if key != "invoice_file_id"}
    assert post(pmo, url, missing).status_code == 422
    unsupported = dict(legacy)
    unsupported["allocations"] = [legacy["allocations"][0] | {"taxpayer_id": "IGNORED"}]
    assert post(pmo, url, unsupported).status_code == 422
    AcceptanceBillingRequest.objects.filter(pk=request.pk).update(taxpayer_id="")
    assert post(pmo, url, legacy).status_code == 422
    AcceptanceBillingRequest.objects.filter(pk=request.pk).update(taxpayer_id="TEST-TAX-001")
    batch.status = "DRAFT"
    batch.save(update_fields=["status"])
    assert post(pmo, url, legacy).status_code == 409
    batch.status = "ACCEPTED"
    batch.save(update_fields=["status"])
    partial = legacy | {
        "amount": "50.00",
        "allocations": [{"batch_id": batch.pk, "amount": "50.00"}],
    }
    assert post(pmo, url, partial).status_code == 409
    first = post(pmo, url, legacy)
    assert first.status_code == 200, first.content
    assert first.json()["invoice_file_id"] == body["invoice_file_id"]
    assert post(pmo, url, legacy).json()["id"] == first.json()["id"]
    assert not CashJournalEntry.objects.exists()
    assert not SettlementReceipt.objects.exists()


@pytest.mark.parametrize("target", ["80.00", "120.00"])
def test_legacy_invoice_uses_adjusted_target_and_rejects_second_invoice(target):
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    type(project).objects.filter(pk=project.pk).update(flow_revision=6)
    AcceptanceBillingRequest.objects.filter(pk=request.pk).update(current_target_amount=target)
    url = "/api/v1/annotation-projects/settlement/invoices"
    payload = {
        "project_id": project.pk,
        "invoice_no": "TARGET-INVOICE",
        "issued_on": body["issued_on"],
        "amount": target,
        "invoice_file_id": body["invoice_file_id"],
        "idempotency_key": "target-invoice",
        "allocations": [{"batch_id": batch.pk, "amount": target}],
    }
    options = pmo.get(
        "/api/v1/annotation-projects/settlement/invoice-options", {"project_id": project.pk}
    )
    assert options.status_code == 200, options.content
    assert options.json()["items"][0]["available_amount"] == target
    wrong = payload | {
        "amount": "100.00",
        "allocations": [{"batch_id": batch.pk, "amount": "100.00"}],
    }
    assert post(pmo, url, wrong).status_code == 409
    response = post(pmo, url, payload)
    assert response.status_code == 200, response.content
    assert post(pmo, url, payload).json()["id"] == response.json()["id"]
    assert (
        pmo.get(
            "/api/v1/annotation-projects/settlement/invoice-options", {"project_id": project.pk}
        ).json()["items"]
        == []
    )
    assert not SettlementReceipt.objects.exists()


def test_inactive_customer_blocks_new_invoice_but_keeps_history():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 409
    assert SettlementInvoice.objects.count() == 0
    assert SettlementReceipt.objects.count() == 0


def test_invoice_file_of_wrong_type_is_refused():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    from django.core.files.uploadedfile import SimpleUploadedFile

    fake = SimpleUploadedFile("x.csv", b"a,b\n1,2\n", content_type="text/csv")
    response = pmo.post(
        "/api/v1/integrations/files",
        {"project_id": project.pk, "purpose": "INVOICE", "file": fake},
    )
    assert response.status_code == 422


def test_tax_split_matches_the_requirement_example():
    net, tax = split_gross(Decimal("1000.00"), Decimal("6"))
    assert str(net) == "943.40"
    assert str(tax) == "56.60"
    # A missing rate is unknown, not zero.
    assert split_gross(Decimal("1000.00"), None) == (None, None)


def test_missing_invoice_file_is_rejected_and_rate_remains_unknown():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    missing = {key: value for key, value in body.items() if key != "invoice_file_id"}
    assert post(pmo, GROUP_URL, missing).status_code == 422
    assert not SettlementInvoice.objects.exists()
    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["invoice_file_id"] == body["invoice_file_id"]
    assert row["tax_rate"] is None
    assert row["net_amount"] is None
    assert row["tax_amount"] is None


def test_missing_stored_invoice_or_wrong_purpose_does_not_confirm():
    from django.core.files.storage import default_storage

    from modules.integration.models import FileObject

    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    file = FileObject.objects.get(pk=body["invoice_file_id"])
    file.purpose = "EVIDENCE"
    file.save(update_fields=["purpose"])
    assert post(pmo, GROUP_URL, body).status_code == 422
    file.purpose = "INVOICE"
    file.save(update_fields=["purpose"])
    default_storage.delete(file.storage_key)
    assert post(pmo, GROUP_URL, body).status_code == 422
    assert not SettlementInvoice.objects.exists()
    assert not SettlementReceipt.objects.exists()


@pytest.mark.parametrize("terms,expected", [(None, None), (30, "2026-11-19")])
def test_invoice_due_date_uses_customer_terms_not_input(terms, expected):
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    Customer.objects.filter(pk=project.customer_id).update(payment_terms_days=terms)
    body.pop("evidence_url")
    body["allocations"][0].pop("due_date")
    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 200, response.content
    assert response.json()["allocations"][0]["due_date"] == expected
    assert pmo.get("/api/v1/annotation-projects/settlement/receivables").status_code == 200
    assert not SettlementReceipt.objects.exists()


@pytest.mark.parametrize(
    "quantity,inclusive,unit_price,source",
    [
        ("2", True, "50.0000", "CALCULATED"),
        ("0", True, None, ""),
        ("2", None, None, ""),
        ("2", False, None, ""),
    ],
)
def test_invoice_price_derivation_requires_known_inclusive_basis(
    quantity, inclusive, unit_price, source
):
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    body.update(quantity=quantity, is_tax_inclusive=inclusive, invoice_serial_number="serial-1")
    response = post(pmo, GROUP_URL, body)
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["invoice_serial_number"] == "serial-1"
    assert result["unit_price"] == unit_price
    assert result["unit_price_source"] == source


def test_invoice_file_is_finance_only_in_legacy_permissions():
    pmo, pm, project, batch, group, request, work, body = one_acceptance_project()
    file_url = f"/api/v1/integrations/files/{body['invoice_file_id']}/download"
    assert pm.get(file_url).status_code in {403, 404}
    assert pmo.get(file_url).status_code == 200


def test_finance_work_item_carries_the_invoice_facts():
    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    response = pmo.get("/api/v1/annotation-projects/project-work-items")
    assert response.status_code == 200, response.content
    items = [item for item in response.json()["items"] if item["acceptance_task"]]
    assert items, "finance invoice to-do must be visible"
    member = items[0]["members"][0]
    assert member["acceptance_no"] == batch.acceptance_no
    assert member["taxpayer_id"] == request.taxpayer_id
    assert member["invoice_project_name"] == request.invoice_project_name
    assert items[0]["total_amount"] == str(batch.amount)


def test_pm_never_sees_finance_invoice_todos():
    from modules.annotation.use_cases.project_work_items import project_work_items

    pmo, pm, project, batch, group, request, work, body = one_acceptance_project()
    pm_user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    result = project_work_items(pm_user)
    kinds = {item["kind"] for item in result["items"]}
    # Proposing a billing need from the acceptance side grants no ledger access.
    assert "ACCEPTANCE_BILLING_FINANCE" not in kinds
    assert "ACCEPTANCE_GROUP_FINANCE" not in kinds


def test_single_acceptance_handoff_creates_its_own_finance_todo():
    """A standalone acceptance uses the same finance to-do, not a parallel mechanism."""
    from modules.annotation.use_cases.acceptance_billing import handoff_batch, try_handoff

    pmo, _, project, batch, group, request, work, body = one_acceptance_project()
    # Approval facts are immutable, so build the standalone case instead of unpicking one:
    # a second acceptance on the same project that never joined a group.
    standalone = AcceptanceBatch.objects.create(
        project=project,
        sequence=2,
        title="独立验收",
        amount=Decimal("80.00"),
        workflow_version=2,
        recorded_by=request.created_by,
        delivery_scope="独立交付",
        status="PROCESSING",
        acceptance_no=f"T{batch.pk:09d}",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 9),
        approved_at=timezone.now(),
    )
    snapshot = {
        "project_id": project.project_id,
        "customer_id": project.customer_id,
        "pm_id": project.pm_id,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_name": project.customer.customer_name,
        "pm_name": project.pm.name,
        "acceptance_no": standalone.acceptance_no,
        "amount": str(standalone.amount),
        "is_final": False,
        "period_start": "2026-10-01",
        "period_end": "2026-10-09",
        "approved_at": timezone.now().isoformat(),
        "evidence_file_id": None,
    }
    AcceptanceEvent.objects.create(
        batch=standalone,
        action="APPROVE",
        after={"billing_snapshot": snapshot},
        recorded_by=request.created_by,
    )

    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    try_handoff(actor, standalone.pk)
    standalone.refresh_from_db()
    assert standalone.status == "PROCESSING"
    assert standalone.billing_error_code == "CUSTOMER_INACTIVE"
    assert not AcceptanceBillingRequest.objects.filter(batch=standalone).exists()
    Customer.objects.filter(pk=project.customer_id).update(status="ACTIVE")
    fresh = handoff_batch(actor, standalone.pk)
    assert fresh.status == "PENDING"
    detail = pmo.get(
        "/api/v1/annotation-projects/billing-requests", {"billing_request_id": fresh.pk}
    ).json()["items"][0]
    assert detail["invoice_facts"]["acceptance_no"] == fresh.acceptance_no
    assert detail["invoice_facts"]["taxpayer_id"] == fresh.taxpayer_id
    todo = ProjectWorkItem.objects.get(kind="ACCEPTANCE_BILLING_FINANCE")
    assert todo.status == "OPEN"
    assert todo.audience == "FINANCE"
    # The snapshot reaches the to-do, so finance sees buyer data without a second lookup.
    member = todo.evidence["members"][0]
    assert member["billing_request_id"] == fresh.pk
    assert member["taxpayer_id"] == fresh.taxpayer_id
    assert member["invoice_project_name"] == fresh.invoice_project_name
    assert member["acceptance_no"] == standalone.acceptance_no
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    assert handoff_batch(actor, standalone.pk).pk == fresh.pk
    assert AcceptanceBillingRequest.objects.filter(batch=standalone).count() == 1
