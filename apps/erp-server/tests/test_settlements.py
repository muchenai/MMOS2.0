from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError
from tests.legacy_cash_helpers import seed_receipt

from modules.annotation import services
from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.annotation.models.acceptance import AcceptanceBatch
from modules.annotation.models.settlement import (
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
)
from modules.annotation.settlement_schemas import SettlementReceiptCreate
from modules.annotation.use_cases import settlements as ledger
from modules.hr.models import Person
from modules.iam.models import User


@pytest.mark.parametrize("amount", ["0", "-1", "1.001", "NaN", "Infinity", 1.25])
def test_receipt_rejects_invalid_money(amount):
    with pytest.raises(ValidationError):
        SettlementReceiptCreate.model_validate(
            dict(
                project_id=1,
                amount=amount,
                received_on=date.today(),
                reference="bank",
                evidence_url="https://example.com/a",
                idempotency_key="key",
            )
        )


def test_receipt_allows_unallocated_prepayment():
    payload = SettlementReceiptCreate.model_validate(
        dict(
            project_id=1,
            amount="100.00",
            received_on=date.today(),
            reference="bank",
            evidence_url="https://example.com/a",
            idempotency_key="key",
        )
    )
    assert payload.allocations == []


@pytest.fixture
def ledger_project(db, settings, tmp_path):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.integration import services as file_services

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    user = User.objects.create_superuser(username="finance-admin", password="test")
    customer = Customer.objects.create(
        customer_name="Finance customer",
        customer_full_name="Synthetic Finance Customer Ltd",
        taxpayer_id="SYNTHETIC-FINANCE-TAX",
        payment_terms_days=0,
    )
    person = Person.objects.create(employee_no="FIN-PM", name="Finance PM")
    requirement = ProjectRequirement.objects.create(name="Finance requirement")
    project = Project.objects.create(
        project_code="FIN-1",
        project_name="Finance project",
        customer=customer,
        requirement=requirement,
        pm=person,
        is_legacy=False,
        status="OPERATING",
    )
    batches = [
        AcceptanceBatch.objects.create(
            project=project,
            sequence=i,
            title=f"Batch {i}",
            delivery_scope="Scope",
            amount="100.00" if i == 1 else "50.00",
            status="ACCEPTED",
            recorded_by=user,
        )
        for i in (1, 2)
    ]
    invoice_file = file_services.upload_file(
        user,
        project.pk,
        "INVOICE",
        SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
    )
    project.test_invoice_file_id = invoice_file.pk
    return user, project, batches


def invoice_payload(project, batches, **changes):
    payload = dict(
        project_id=project.pk,
        invoice_no="INV-001",
        issued_on=timezone.localdate() - timedelta(days=1),
        amount="150.00",
        invoice_file_id=project.test_invoice_file_id,
        evidence_url="https://example.com/invoice",
        idempotency_key="invoice-key",
        allocations=[
            dict(
                batch_id=batches[0].pk, amount="100.00", due_date=date.today() - timedelta(days=1)
            ),
            dict(batch_id=batches[1].pk, amount="50.00", due_date=date.today() + timedelta(days=5)),
        ],
    )
    return payload | changes


@pytest.mark.parametrize("change", ["none", "file", "revoke"])
def test_invoice_storage_probe_is_outside_lock_and_rechecks_state(
    ledger_project, monkeypatch, change
):
    from django.db import connection

    from modules.integration.models import FileObject
    from modules.integration.use_cases import controlled_files

    user, project, batches = ledger_project
    depth = len(connection.atomic_blocks)
    observed = []
    storage = controlled_files.get_file_storage(
        FileObject.objects.get(pk=project.test_invoice_file_id)
    )
    original = storage.exists

    def exists(key):
        observed.append(len(connection.atomic_blocks))
        if change == "file":
            FileObject.objects.filter(pk=project.test_invoice_file_id).update(checksum="f" * 64)
        if change == "revoke":
            User.objects.filter(pk=user.pk).update(is_active=False)
        return original(key)

    monkeypatch.setattr(controlled_files, "get_file_storage", lambda row: storage)
    monkeypatch.setattr(storage, "exists", exists)
    if change == "none":
        assert (
            ledger.settlement_create_invoice(user, invoice_payload(project, batches))["status"]
            == "ISSUED"
        )
    else:
        with pytest.raises((HttpError, PermissionDenied)):
            ledger.settlement_create_invoice(user, invoice_payload(project, batches))
        assert not SettlementInvoice.objects.exists()
    assert observed == [depth]


def test_invoice_replay_does_not_require_new_storage_probe(ledger_project, monkeypatch):
    from modules.integration.use_cases import controlled_files

    user, project, batches = ledger_project
    data = invoice_payload(project, batches)
    first = ledger.settlement_create_invoice(user, data)
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *a: pytest.fail("replay probed storage")
    )
    assert ledger.settlement_create_invoice(user, data)["id"] == first["id"]


def receipt_payload(project, **changes):
    return (
        dict(
            project_id=project.pk,
            received_on=date.today(),
            amount="180.00",
            reference="BANK-001",
            evidence_url="https://example.com/bank",
            idempotency_key="receipt-key",
        )
        | changes
    )


def reverse_payload(version=1):
    return dict(
        version=version,
        reason="Correction with supporting evidence",
        evidence_url="https://example.com/reversal",
    )


def test_invoice_spans_accepted_batches_and_cash_keeps_unallocated_amount(ledger_project):
    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    assert len(invoice["allocations"]) == 2
    entry = services.cash_create_entry(
        user,
        dict(
            business_date=timezone.localdate(),
            payer="真实客户",
            summary="实际到账",
            income="180.00",
            idempotency_key="cash-receipt",
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="40.00"),
                dict(receivable_id=invoice["allocations"][1]["receivable_id"], amount="50.00"),
            ],
        ),
    )
    assert entry["unallocated_amount"] == "90.00"
    assert SettlementReceipt.objects.get().amount == Decimal("90.00")
    rows = ledger.settlement_receivables(user, project_id=project.pk)["items"]
    assert [(r["outstanding_amount"], r["overdue_amount"]) for r in rows] == [
        ("0.00", "0.00"),
        ("60.00", "60.00"),
    ]
    assert ledger.settlement_project_totals(project) == dict(
        invoiced_amount=Decimal("150.00"),
        received_amount=Decimal("90.00"),
        outstanding_amount=Decimal("60.00"),
        overdue_amount=Decimal("60.00"),
        unallocated_amount=Decimal("0.00"),
    )
    assert ledger.settlement_receivables(user, outstanding_only=True)["count"] == 1


def test_unaccepted_batch_cannot_be_invoiced(ledger_project):
    user, project, batches = ledger_project
    batches[0].status = "DRAFT"
    batches[0].save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    assert error.value.status_code == 409
    assert not SettlementInvoice.objects.exists()


def _process_customer_syncs(customer):
    from modules.annotation.use_cases.customer_finance_sync import process_customer_finance_sync

    for job in customer.finance_syncs.exclude(status="COMPLETE"):
        process_customer_finance_sync(job.pk)


def test_customer_terms_recalculate_unpaid_and_partial_but_preserve_paid_dates(ledger_project):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.annotation import services
    from modules.annotation.models.settlement import SettlementReceivable
    from modules.audit.models import BusinessOperation
    from modules.integration import services as file_services

    user, project, batches = ledger_project
    first = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    third = AcceptanceBatch.objects.create(
        project=project,
        sequence=3,
        title="Unpaid batch",
        delivery_scope="Scope",
        amount="30.00",
        status="ACCEPTED",
        recorded_by=user,
    )
    second_file = file_services.upload_file(
        user, project.pk, "INVOICE", SimpleUploadedFile("second.png", PNG, content_type="image/png")
    )
    second = ledger.settlement_create_invoice(
        user,
        invoice_payload(
            project,
            batches,
            invoice_no="INV-002",
            invoice_file_id=second_file.pk,
            idempotency_key="invoice-key-2",
            amount="30.00",
            allocations=[dict(batch_id=third.pk, amount="30.00")],
        ),
    )
    ids = [line["receivable_id"] for line in first["allocations"]]
    ids.append(second["allocations"][0]["receivable_id"])
    seed_receipt(
        user,
        receipt_payload(
            project,
            amount="90.00",
            allocations=[
                dict(receivable_id=ids[0], amount="40.00"),
                dict(receivable_id=ids[1], amount="50.00"),
            ],
        ),
    )
    customer = project.customer
    old_due = timezone.localdate() - timedelta(days=1)
    assert list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True)) == [
        old_due,
        old_due,
        old_due,
    ]
    before_receipts = list(SettlementReceipt.objects.values_list("id", "amount"))
    before_allocations = list(ReceiptAllocation.objects.values_list("id", "amount"))
    services.save_customer(
        user,
        {
            "customer_name": customer.customer_name,
            "version": customer.version,
            "payment_terms_days": 10,
        },
        customer_id=customer.pk,
    )
    _process_customer_syncs(customer)
    assert list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True)) == [
        old_due + timedelta(days=10),
        old_due,
        old_due + timedelta(days=10),
    ]
    assert list(SettlementReceipt.objects.values_list("id", "amount")) == before_receipts
    assert list(ReceiptAllocation.objects.values_list("id", "amount")) == before_allocations
    assert (
        BusinessOperation.objects.filter(
            action="settlement.receivable_due_date_recalculated"
        ).count()
        == 2
    )
    customer.refresh_from_db()
    services.save_customer(
        user,
        {
            "customer_name": customer.customer_name,
            "version": customer.version,
            "payment_terms_days": None,
        },
        customer_id=customer.pk,
    )
    _process_customer_syncs(customer)
    assert list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True)) == [
        None,
        old_due,
        None,
    ]


def test_customer_term_date_overflow_retains_customer_and_failed_sync(ledger_project):
    from modules.annotation import services
    from modules.annotation.models.settlement import SettlementReceivable
    from modules.audit.models import BusinessOperation

    user, project, batches = ledger_project
    ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    customer = project.customer
    before_dates = list(
        SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True)
    )
    before_audit = BusinessOperation.objects.count()
    services.save_customer(
        user,
        {
            "customer_name": customer.customer_name,
            "version": customer.version,
            "payment_terms_days": 2147483647,
        },
        customer_id=customer.pk,
    )
    _process_customer_syncs(customer)
    from modules.annotation.use_cases.customer_finance_sync import customer_sync_result

    assert customer_sync_result(customer).sync_status == "FAILED"
    customer.refresh_from_db()
    assert customer.payment_terms_days == 2147483647
    assert customer.version == 2
    assert (
        list(SettlementReceivable.objects.order_by("pk").values_list("due_date", flat=True))
        == before_dates
    )
    assert BusinessOperation.objects.count() > before_audit
    assert not SettlementReceipt.objects.exists()
    assert not ReceiptAllocation.objects.exists()


@pytest.mark.parametrize(
    "change",
    [
        dict(amount="149.00"),
        dict(allocations=[]),
        dict(
            allocations=[
                dict(batch_id=1, amount="75.00", due_date=date.today()),
                dict(batch_id=1, amount="75.00", due_date=date.today()),
            ]
        ),
    ],
)
def test_invoice_requires_exact_allocation_total_and_unique_batches(ledger_project, change):
    user, project, batches = ledger_project
    with pytest.raises(HttpError):
        ledger.settlement_create_invoice(user, invoice_payload(project, batches, **change))
    assert SettlementInvoice.objects.count() == 0


def test_invoice_cap_and_replay_conflict(ledger_project):
    user, project, batches = ledger_project
    payload = invoice_payload(project, batches)
    invoice = ledger.settlement_create_invoice(user, payload)
    assert ledger.settlement_create_invoice(user, payload)["id"] == invoice["id"]
    for changes in (
        dict(invoice_no="OTHER"),
        dict(invoice_no="OTHER", idempotency_key="new-key"),
        dict(idempotency_key="new-key"),
    ):
        with pytest.raises(HttpError) as caught:
            ledger.settlement_create_invoice(user, payload | changes)
        assert caught.value.status_code == 409
    assert SettlementInvoice.objects.count() == 1


def test_receipt_cannot_overpay_and_allocation_rollback_is_atomic(ledger_project):
    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    ids = [line["receivable_id"] for line in invoice["allocations"]]
    with pytest.raises(HttpError):
        services.cash_create_entry(
            user,
            dict(
                business_date=timezone.localdate(),
                payer="客户",
                summary="实际回款",
                income="180.00",
                idempotency_key="overpaid",
                allocations=[
                    dict(receivable_id=ids[0], amount="100.00"),
                    dict(receivable_id=ids[1], amount="51.00"),
                ],
            ),
        )
    assert SettlementReceipt.objects.count() == 0
    assert ReceiptAllocation.objects.count() == 0
    entry = services.cash_create_entry(
        user,
        dict(
            business_date=timezone.localdate(),
            payer="客户",
            summary="实际回款",
            income="30.00",
            idempotency_key="partial-cash",
            allocations=[dict(receivable_id=ids[0], amount="20.00")],
        ),
    )
    with pytest.raises(HttpError):
        services.cash_append_allocations(
            user,
            entry["id"],
            dict(
                version=1,
                idempotency_key="over-append",
                allocations=[dict(receivable_id=ids[0], amount="11.00")],
            ),
        )
    assert ReceiptAllocation.objects.count() == 1
    assert ReceiptAllocation.objects.get().amount == Decimal("20.00")


def test_saved_receipt_links_cannot_be_reversed_through_old_endpoints(ledger_project):
    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    receipt = seed_receipt(
        user,
        receipt_payload(
            project,
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="20.00")
            ],
        ),
    )
    with pytest.raises(HttpError):
        ledger.settlement_reverse_invoice(user, invoice["id"], reverse_payload())
    with pytest.raises(HttpError):
        ledger.settlement_reverse_receipt(user, receipt["id"], reverse_payload())
    with pytest.raises(HttpError):
        ledger.settlement_reverse_allocation(
            user, receipt["allocations"][0]["id"], reverse_payload()
        )
    with pytest.raises(HttpError):
        ledger.settlement_reverse_receipt(user, receipt["id"], reverse_payload())
    assert ledger.settlement_receivables(user)["count"] == 2
    allocation = ReceiptAllocation.objects.get()
    assert allocation.status == "POSTED"
    assert allocation.amount == Decimal("20.00")
    assert ledger.settlement_project_totals(project)["invoiced_amount"] == Decimal("150.00")


def test_financial_permissions_required_even_for_project_viewer(ledger_project):
    from django.contrib.auth.models import Permission

    user, project, batches = ledger_project
    viewer = User.objects.create_user(username="viewer", password="test")
    for codename in ["view_project", "manage_all_projects"]:
        viewer.user_permissions.add(
            Permission.objects.get(codename=codename, content_type__app_label="annotation")
        )
    with pytest.raises(PermissionDenied):
        ledger.settlement_invoices(viewer)
    with pytest.raises((PermissionDenied, HttpError)):
        ledger.settlement_create_invoice(viewer, invoice_payload(project, batches))
    project.status = "CLOSED"
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as caught:
        ledger.settlement_create_receipt(user, receipt_payload(project))
    assert caught.value.status_code == 409


def test_future_receivable_is_not_overdue_before_acceptance(ledger_project):
    user, project, batches = ledger_project
    project.customer.payment_terms_days = 1
    project.customer.save(update_fields=["payment_terms_days"])
    batches[0].amount = Decimal("10.00")
    batches[0].save(update_fields=["amount"])
    payload = invoice_payload(
        project,
        batches,
        amount="10.00",
        issued_on=timezone.localdate(),
        allocations=[
            dict(
                batch_id=batches[0].pk,
                amount="10.00",
                due_date=timezone.localdate() + timedelta(days=1),
            )
        ],
    )
    ledger.settlement_create_invoice(user, payload)
    item = ledger.settlement_receivables(user)["items"][0]
    assert item["is_overdue"] is False
    assert item["outstanding_amount"] == "10.00"
    assert item["overdue_amount"] == "0.00"


def test_scope_denial_blocks_finance_read_and_write(ledger_project, settings):
    from django.contrib.auth.models import Permission

    from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, UserPersonLink

    root, project, batches = ledger_project
    settings.FEISHU_CLIENT_ID = "scope-finance"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    user = User.objects.create_user(username="scoped-finance", password="test")
    LoginGrant.objects.create(
        user=user, tenant_key="tenant", employee_no="FIN-PM", display_name="PM"
    )
    FeishuIdentity.objects.create(
        user=user,
        app_id="scope-finance",
        tenant_key="tenant",
        employee_no="FIN-PM",
        open_id="finance-open",
    )
    UserPersonLink.objects.create(user=user, person=project.pm, created_by=root)
    for code in ["view_project", "view_settlement", "manage_settlement", "record_receipt"]:
        PermissionScope.objects.create(
            person=project.pm,
            permission=Permission.objects.get(codename=code),
            effect="allow",
            scope="self",
        )
    assert (
        ledger.settlement_create_invoice(user, invoice_payload(project, batches))["project_id"]
        == project.pk
    )
    assert ledger.settlement_invoices(user)["count"] == 1
    PermissionScope.objects.create(
        person=project.pm,
        permission=Permission.objects.get(codename="view_settlement"),
        effect="deny",
        scope="self",
    )
    with pytest.raises(PermissionDenied):
        ledger.settlement_invoices(user)
    with pytest.raises(PermissionDenied):
        ledger.settlement_create_receipt(user, receipt_payload(project))


def test_api_validates_money_and_serializes_finance_rows(ledger_project, settings):
    from django.test import Client

    from modules.iam.models import FeishuIdentity, LoginGrant

    user, project, batches = ledger_project
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "settlement-api"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    settings.SESSION_COOKIE_SECURE = False
    LoginGrant.objects.create(
        user=user,
        tenant_key="tenant",
        employee_no="finance-api",
        display_name="finance-api",
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id="settlement-api",
        tenant_key="tenant",
        employee_no="finance-api",
        open_id="finance-api",
    )
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    base = "/api/v1/annotation-projects/settlement/"
    payload = receipt_payload(project, amount=1.23)
    assert (
        client.post(base + "receipts", payload, content_type="application/json").status_code == 422
    )
    response = client.post(
        base + "invoices", invoice_payload(project, batches), content_type="application/json"
    )
    assert response.status_code == 200, response.content
    invoice = response.json()
    assert invoice["currency"] == "CNY"
    assert invoice["amount"] == "150.00"
    rows = client.get(base + "receivables", {"project_id": project.pk}).json()
    assert rows["count"] == 2
    assert client.get(base + "invoices").json()["items"][0]["can_reverse"] is True
    assert Client().get(base + "invoices").status_code == 401


@pytest.mark.parametrize("kind", ["invoice", "receipt"])
def test_future_financial_facts_rejected(ledger_project, kind):
    user, project, batches = ledger_project
    future = timezone.localdate() + timedelta(days=1)
    invoice = (
        ledger.settlement_create_invoice(user, invoice_payload(project, batches))
        if kind == "receipt"
        else None
    )
    with pytest.raises(HttpError) as caught:
        if kind == "invoice":
            ledger.settlement_create_invoice(
                user, invoice_payload(project, batches, issued_on=future)
            )
        else:
            services.cash_create_entry(
                user,
                dict(
                    business_date=future,
                    payer="客户",
                    summary="实际回款",
                    income="1.00",
                    idempotency_key="future-cash",
                    allocations=[
                        dict(
                            receivable_id=invoice["allocations"][0]["receivable_id"], amount="1.00"
                        )
                    ],
                ),
            )
    assert caught.value.status_code == 422


@pytest.mark.parametrize(
    "status",
    [
        "WAITING_TRIAL",
        "TRIAL",
        "TRIAL_SUCCEEDED",
        "TRIAL_FAILED",
        "RETROSPECTIVE",
        "ENDED",
        "VOIDED",
        "CANCELLED",
        "CLOSED",
    ],
)
def test_financial_registration_rejects_noncommercial_stages(ledger_project, status):
    user, project, batches = ledger_project
    project.status = status
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as receipt_error:
        ledger.settlement_create_receipt(user, receipt_payload(project))
    assert receipt_error.value.status_code == 409
    with pytest.raises(HttpError) as invoice_error:
        ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    assert invoice_error.value.status_code == 409
    assert not SettlementReceipt.objects.exists()
    assert not SettlementInvoice.objects.exists()


@pytest.mark.parametrize("status", ["QUOTING", "ESTABLISHED", "OPERATING", "ACCEPTING", "SETTLING"])
def test_old_prepayment_endpoint_is_blocked_in_commercial_stages(ledger_project, status):
    user, project, _ = ledger_project
    project.status = status
    project.save(update_fields=["status"])
    with pytest.raises(HttpError) as caught:
        ledger.settlement_create_receipt(user, receipt_payload(project))
    assert caught.value.status_code == 409
    assert not SettlementReceipt.objects.exists()


def test_legacy_projects_cannot_register_financial_documents(ledger_project):
    from django.http import Http404

    user, project, batches = ledger_project
    project.is_legacy = True
    project.save(update_fields=["is_legacy"])
    with pytest.raises(HttpError) as caught:
        ledger.settlement_create_receipt(user, receipt_payload(project))
    assert caught.value.status_code == 409
    with pytest.raises(Http404):
        ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    assert not SettlementReceipt.objects.exists()
    assert not SettlementInvoice.objects.exists()


def test_legacy_summary_keeps_hidden_finance_and_options_match_ledger(ledger_project):
    from django.contrib.auth.models import Permission

    from modules.annotation import services

    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    viewer = User.objects.create_user(username="summary-viewer", password="test")
    for code in ("view_project", "manage_all_projects"):
        viewer.user_permissions.add(
            Permission.objects.get(codename=code, content_type__app_label="annotation")
        )
    summary = services.project_settlement_summary(viewer, project.pk)
    assert summary["can_view_finance"] is False
    assert summary["invoiced_amount"] is None
    assert len(summary["batches"]) == 2
    assert summary["batches"][0]["invoice_status"] == "HIDDEN"
    assert services.settlement_invoice_options(user, project_id=project.pk) == {
        "count": 0,
        "items": [],
    }
    assert services.settlement_allocation_options(user, project_id=project.pk)["count"] == 2
    assert invoice["can_reverse"] is True
