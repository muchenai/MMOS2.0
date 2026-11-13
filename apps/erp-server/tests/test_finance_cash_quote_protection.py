"""Quotation correction cannot detach or refund an already allocated cash projection."""

from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from tests.test_finance_1030_cash import default_cash_account
from tests.test_quotation_adjustments import amend, financial_project, resolve

from modules.annotation.models import Project
from modules.annotation.models.cash_journal import CashJournalAllocation, CashJournalEntry
from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceipt
from modules.annotation.services import cash_create_entry

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def local_login(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


@pytest.mark.parametrize("method", ["REFUND", "TRANSFER_ADVANCE"])
def test_quote_correction_keeps_new_cash_fact_and_projection_intact(method):
    pmo, _, actor, project, quote, batch, _, invoice, _ = financial_project(paid=False)
    actor.user_permissions.add(
        *Permission.objects.filter(codename__in=["view_cash_journal", "manage_cash_journal"])
    )
    cash = cash_create_entry(
        actor,
        {
            "bank_account_id": default_cash_account().pk,
            "business_date": timezone.localdate(),
            "payer": "合成客户",
            "summary": "报价更正保护测试",
            "income": "100.00",
            "expense": "0.00",
            "idempotency_key": "quote-protection",
            "allocations": [
                {"receivable_id": invoice["allocations"][0]["receivable_id"], "amount": "100.00"}
            ],
        },
    )
    receipt = SettlementReceipt.objects.get(cash_entry_id=cash["id"])
    adjustment = amend(pmo, project, quote, batch, "80.00")
    target = Project.objects.create(
        project_code="SYNTH-CASH-QUOTE-TARGET",
        project_name="合成转预收目标",
        customer=project.customer,
        requirement=project.requirement,
        pm=project.pm,
        status="OPERATING",
        is_legacy=False,
    )
    response = resolve(
        pmo,
        adjustment,
        method=method,
        amount="20.00",
        receipt_id=receipt.pk,
        target_project_id=target.pk if method == "TRANSFER_ADVANCE" else None,
    )
    assert response.status_code == 409, response.content
    assert "未分配余额" in response.json()["detail"]
    assert adjustment.resolutions.count() == 0
    assert SettlementReceipt.objects.filter(cash_entry_id=cash["id"]).count() == 1
    receipt.refresh_from_db()
    assert receipt.amount == Decimal("100.00") and receipt.status == "POSTED"
    assert CashJournalEntry.objects.get(pk=cash["id"]).income == Decimal("100.00")
    assert CashJournalAllocation.objects.get(entry_id=cash["id"]).amount == Decimal("100.00")
    assert ReceiptAllocation.objects.get(receipt=receipt).status == "POSTED"
