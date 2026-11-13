"""Creation capabilities match direction-specific actual command inputs."""

import pytest
from django.utils import timezone
from tests.test_finance_1030_cash import default_cash_account

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalEntry
from test_finance_annotation_fields import finance_grants
from test_granular_settlement import facts, grant_cash

pytestmark = pytest.mark.django_db


def test_optional_defaults_remain_omittable_in_input_contract():
    from modules.annotation.cash_schemas import CashAllocationInput, CashEntryCreate
    from modules.annotation.schemas import CustomerCreate

    for schema, names in (
        (CashEntryCreate, ("income", "expense", "is_opening", "remarks")),
        (CashAllocationInput, ("category", "object_key")),
        (CustomerCreate, ("status", "requires_quotation_signing")),
    ):
        properties = schema.model_json_schema()["properties"]
        assert all("default" not in properties[name] for name in names)
    customer = CustomerCreate(
        customer_name="合成客户",
        project_prefix="SYN",
        customer_full_name="合成客户全称",
        taxpayer_id="SYNTHETIC-TAX",
    )
    assert customer.status == "ACTIVE" and customer.requires_quotation_signing is False
    assert "status" not in customer.model_dump(exclude_unset=True)
    cash = CashEntryCreate(
        business_date=timezone.localdate(),
        payer="合成付款人",
        summary="合成收入",
        income="10.00",
        allocations=[{"receivable_id": 1, "amount": "10.00"}],
        idempotency_key="synthetic-schema",
    )
    assert cash.expense == 0 and cash.is_opening is False and cash.remarks == ""
    assert not {"expense", "is_opening", "remarks"}.intersection(
        cash.model_dump(exclude_unset=True)
    )


def test_income_only_edit_keeps_manual_and_invoice_receipt_creation(settings):
    ctx = create_settlement_context(settings)
    invoice, due, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    grant_operation(ctx.person, "iam.fin_cash_expense_edit", effect="deny")
    assert services.operating_capabilities(ctx.actor)["can_create_cash"]
    assert services.capabilities(ctx.actor)["operations"]["annotation.create_cash_entry"]
    assert services.settlement_invoice_detail(ctx.actor, invoice.pk)["can_record_receipt"]
    result = services.register_invoice_receipt(
        ctx.actor,
        invoice.pk,
        {
            "bank_account_id": default_cash_account().pk,
            "version": invoice.version,
            "cumulative_amount": "20.00",
            "received_on": timezone.localdate(),
            "payer": "合成付款人",
            "summary": "合成回款",
            "allocations": [{"receivable_id": due.pk, "amount": "20.00"}],
            "idempotency_key": "partial-income-receipt",
        },
    )
    assert result["received_amount"] == "20.00"
    entry = CashJournalEntry.objects.get(source_kind="INVOICE_LEDGER")
    assert entry.income == 10 and entry.expense == 0
    assert entry.allocations.count() == 1
    grant_operation(ctx.person, "iam.fin_cash_income_edit", effect="deny")
    assert not services.operating_capabilities(ctx.actor)["can_create_cash"]
    assert not services.settlement_invoice_detail(ctx.actor, invoice.pk)["can_record_receipt"]


def test_cash_http_omits_derived_defaults_and_rejects_explicit_source_fields(settings, client):
    from modules.iam.models import FeishuIdentity

    ctx = create_settlement_context(settings)
    _, due, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    grant_operation(ctx.person, "iam.fin_cash_expense_edit", effect="deny")
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    body = {
        "bank_account_id": default_cash_account().pk,
        "business_date": str(timezone.localdate()),
        "payer": "合成付款人",
        "summary": "合成收入",
        "income": "10.00",
        "allocations": [{"receivable_id": due.pk, "amount": "10.00"}],
        "idempotency_key": "synthetic-http",
    }
    url = "/api/v1/annotation-projects/cash-journal"
    response = client.post(url, body, content_type="application/json")
    assert response.status_code == 200, response.content
    entry = CashJournalEntry.objects.get(pk=response.json()["id"])
    assert entry.expense == 0 and entry.is_opening is False and entry.remarks == ""
    count = CashJournalEntry.objects.count()
    body["idempotency_key"] = "synthetic-forged-derived"
    body["allocations"][0]["category"] = ""
    assert client.post(url, body, content_type="application/json").status_code == 403
    assert CashJournalEntry.objects.count() == count
