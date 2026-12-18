"""Authenticated API contracts preserve one cash fact through bank import and allocation."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from tests.test_bank_statement_parsers import RURAL, workbook
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_project_review import _actor

from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.settlement import ReceiptAllocation
from modules.payroll.models import PayrollEntity

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects"


@pytest.fixture
def client(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = str(tmp_path)
    return _actor("BANK-HTTP", admin=True)


def post(client, path, body):
    response = client.post(BASE + path, body, content_type="application/json")
    assert response.status_code == 200, response.content
    return response.json()


def prepare(client):
    company = PayrollEntity.objects.create(code="BANK-HTTP", name="合成公司")
    bank = post(client, "/banks", {"name": "合成银行"})
    account = post(
        client,
        "/bank-accounts",
        {
            "bank_id": bank["id"],
            "company_id": company.pk,
            "name": "合成账户",
            "holder_name": "合成公司",
            "account_number": "000999",
        },
    )
    post(
        client,
        f"/bank-accounts/{account['id']}/opening",
        {
            "opening_date": "2026-01-01",
            "opening_amount": "100.00",
            "version": account["version"],
            "reason": "核对",
            "evidence_reference": "合成期初凭证",
            "idempotency_key": "opening-http",
        },
    )
    return account


def preview(client, account):
    data = workbook(
        RURAL,
        [
            [
                1,
                "HTTP-REF",
                "2026-11-01 09:00:00",
                "CNY",
                "10.00",
                "",
                "110.00",
                "000999",
                "测试银行",
                "测试付款方",
                "000123",
                "",
                "",
                "",
                "合成收入",
            ]
        ],
    )
    response = client.post(
        BASE + "/bank-imports/preview",
        {
            "account_id": account["id"],
            "idempotency_key": "preview-http",
            "file": SimpleUploadedFile("synthetic.xlsx", data),
        },
    )
    assert response.status_code == 200, response.content
    return response.json(), data


def test_http_import_then_business_allocation_keeps_account_balance(client, debts):
    account = prepare(client)
    batch, data = preview(client, account)
    assert CashJournalEntry.objects.count() == 0
    assert batch["rows"][0]["status"] == "READY"
    assert (
        batch["rows"][0]["system_balance"] == "110.00"
        and batch["rows"][0]["balance_difference"] == "0.00"
    )
    command = {
        "version": batch["version"],
        "idempotency_key": "confirm-http",
        "decisions": [{"row_id": batch["rows"][0]["id"], "action": "POST"}],
    }
    posted = post(client, f"/bank-imports/{batch['id']}/confirm", command)
    assert post(client, f"/bank-imports/{batch['id']}/confirm", command)["id"] == batch["id"]
    entry_id = posted["rows"][0]["entry_id"]
    entry = client.get(BASE + f"/cash-journal/{entry_id}").json()
    assert entry["purpose"] == "UNCLASSIFIED"
    assert entry["bank_account_id"] == account["id"]
    assert entry["bank_import_batch_id"] == batch["id"]
    linked = post(
        client,
        f"/cash-journal/{entry_id}/allocations",
        {
            "version": entry["version"],
            "idempotency_key": "allocate-http",
            "allocations": [{"receivable_id": debts[0].pk, "amount": "10.00"}],
        },
    )
    assert linked["allocated_amount"] == "10.00"
    assert CashJournalEntry.objects.count() == 1
    assert ReceiptAllocation.objects.count() == 1
    assert client.get(BASE + "/bank-balances").json()["total_balance"] == "110.00"
    assert Client().get(BASE + f"/bank-imports/{batch['id']}/source").status_code == 401
    source = client.get(BASE + f"/bank-imports/{batch['id']}/source")
    assert source.status_code == 200
    assert b"".join(source.streaming_content) == data


def test_http_matches_existing_manual_cash_without_double_posting(client):
    account = prepare(client)
    entry = post(
        client,
        "/cash-journal",
        {
            "bank_account_id": account["id"],
            "business_date": "2026-11-01",
            "payer": "测试付款方",
            "summary": "先登记的收入",
            "income": "10.00",
            "purpose": "OTHER_INCOME",
            "evidence_reference": "合成收款凭证",
            "idempotency_key": "manual-http",
            "allocations": [],
        },
    )
    batch, _ = preview(client, account)
    assert batch["rows"][0]["status"] == "SUSPECT"
    assert batch["rows"][0]["candidate_entry_ids"] == [entry["id"]]
    result = post(
        client,
        f"/bank-imports/{batch['id']}/confirm",
        {
            "version": 1,
            "idempotency_key": "match-http",
            "decisions": [
                {"row_id": batch["rows"][0]["id"], "action": "MATCH", "entry_id": entry["id"]}
            ],
        },
    )
    assert result["rows"][0]["status"] == "MATCHED"
    assert CashJournalEntry.objects.count() == 1
    assert client.get(BASE + "/bank-balances").json()["total_balance"] == "110.00"


def test_retired_bank_balances_activate_endpoint_returns_404(client):
    prepare(client)
    response = client.post(
        BASE + "/bank-balances/activate",
        data={
            "opening_date": "2026-01-01",
            "version": 0,
            "reason": "启用",
            "evidence_reference": "合成切换凭证",
            "idempotency_key": "activate-http",
        },
        content_type="application/json",
    )
    assert response.status_code == 404


def test_retired_legacy_cash_channel_endpoint_returns_404(client):
    prepare(client)
    response = client.post(
        BASE + "/cash-journal/1/legacy-channel",
        data={
            "kind": "CASH",
            "version": 1,
            "reason": "核对原凭证",
            "idempotency_key": "legacy-channel-http",
        },
        content_type="application/json",
    )
    assert response.status_code == 404
