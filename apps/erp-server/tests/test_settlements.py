from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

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
def ledger_project(db):
    user = User.objects.create_superuser(username="finance-admin", password="test")
    customer = Customer.objects.create(customer_name="Finance customer")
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
            amount="100.00",
            recorded_by=user,
        )
        for i in (1, 2)
    ]
    return user, project, batches


def invoice_payload(project, batches, **changes):
    payload = dict(
        project_id=project.pk,
        invoice_no="INV-001",
        issued_on=date.today(),
        amount="150.00",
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


def test_invoice_spans_unaccepted_batches_and_receipt_keeps_advance(ledger_project):
    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    assert len(invoice["allocations"]) == 2
    receipt = ledger.settlement_create_receipt(user, receipt_payload(project))
    assert receipt["unallocated_amount"] == "180.00"
    receipt = ledger.settlement_allocate_receipt(
        user,
        receipt["id"],
        dict(
            version=1,
            allocations=[
                dict(receivable_id=invoice["allocations"][0]["receivable_id"], amount="40.00"),
                dict(receivable_id=invoice["allocations"][1]["receivable_id"], amount="50.00"),
            ],
        ),
    )
    assert receipt["unallocated_amount"] == "90.00"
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
        unallocated_amount=Decimal("90.00"),
    )
    assert ledger.settlement_receivables(user, outstanding_only=True)["count"] == 1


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
        ledger.settlement_create_receipt(
            user,
            receipt_payload(
                project,
                allocations=[
                    dict(receivable_id=ids[0], amount="100.00"),
                    dict(receivable_id=ids[1], amount="51.00"),
                ],
            ),
        )
    assert SettlementReceipt.objects.count() == 0
    assert ReceiptAllocation.objects.count() == 0
    receipt = ledger.settlement_create_receipt(user, receipt_payload(project, amount="30.00"))
    with pytest.raises(HttpError):
        ledger.settlement_allocate_receipt(
            user,
            receipt["id"],
            dict(version=1, allocations=[dict(receivable_id=ids[0], amount="31.00")]),
        )
    assert ReceiptAllocation.objects.count() == 0


def test_reversal_preserves_history_and_prevents_repeated_commands(ledger_project):
    user, project, batches = ledger_project
    invoice = ledger.settlement_create_invoice(user, invoice_payload(project, batches))
    receipt = ledger.settlement_create_receipt(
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
    updated = ledger.settlement_reverse_allocation(
        user, receipt["allocations"][0]["id"], reverse_payload()
    )
    assert updated["version"] == 2
    assert updated["unallocated_amount"] == "180.00"
    with pytest.raises(HttpError):
        ledger.settlement_reverse_receipt(user, receipt["id"], reverse_payload())
    assert (
        ledger.settlement_reverse_receipt(user, receipt["id"], reverse_payload(2))["status"]
        == "REVERSED"
    )
    assert (
        ledger.settlement_reverse_invoice(user, invoice["id"], reverse_payload())["status"]
        == "REVERSED"
    )
    assert ledger.settlement_receivables(user)["count"] == 0
    allocation = ReceiptAllocation.objects.get()
    assert allocation.status == "REVERSED"
    assert allocation.reason and allocation.evidence_url and allocation.reversed_by_id == user.pk
    assert ledger.settlement_project_totals(project)["invoiced_amount"] == 0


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
    payload = invoice_payload(
        project,
        batches,
        amount="10.00",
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
    with pytest.raises(HttpError) as caught:
        if kind == "invoice":
            ledger.settlement_create_invoice(
                user, invoice_payload(project, batches, issued_on=future)
            )
        else:
            ledger.settlement_create_receipt(user, receipt_payload(project, received_on=future))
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
def test_prepayment_remains_available_in_commercial_stages(ledger_project, status):
    user, project, _ = ledger_project
    project.status = status
    project.save(update_fields=["status"])
    row = ledger.settlement_create_receipt(user, receipt_payload(project))
    assert row["status"] == "POSTED"
    assert row["unallocated_amount"] == "180.00"


def test_legacy_projects_cannot_register_financial_documents(ledger_project):
    from django.http import Http404

    user, project, batches = ledger_project
    project.is_legacy = True
    project.save(update_fields=["is_legacy"])
    with pytest.raises(Http404):
        ledger.settlement_create_receipt(user, receipt_payload(project))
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
        "count": 1,
        "items": [
            {"id": batches[1].pk, "sequence": 2, "title": "Batch 2", "available_amount": "50.00"}
        ],
    }
    assert services.settlement_allocation_options(user, project_id=project.pk)["count"] == 2
    assert invoice["can_reverse"] is True
