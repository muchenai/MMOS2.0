"""草稿手工项 + 已确认导入 → 按人/主体/全月对账。上游未发布的闭环在对算用例中显式模拟。"""

from datetime import date
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant

from modules.audit.models import BusinessOperation
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.organization.services import payroll_calendar_evidence
from modules.payroll.models import (
    MonthlyPayrollDraft,
    MonthlySalaryAdjustment,
    PayrollEntity,
    PayrollSensitiveAuditLog,
    PayrollStatutoryPosting,
)
from modules.payroll.tests.test_statutory_import import chengdu, tax_file
from modules.payroll.use_cases.attendance_fusion import _cross_month_annual_evidence
from modules.payroll.use_cases.monthly_adjustments import _formula_amount
from modules.payroll.use_cases.monthly_salary_trial import _annual
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
BASE = "/api/v1/payroll"
MONTH = "2026-12"
START = date(2026, 12, 1)


def payload(**changes):
    return {
        "month": MONTH,
        "expected_version": 0,
        "idempotency_key": str(uuid4()),
        "amounts": {"AM": None, "AQ": "0", "AR": "30.00", "AS": "12.50", "AT": "-4"},
        "reason": "按凭据核认差额",
        "approval_ref": "",
        "arrears_formula": "(8+2) × 3",
        "taxable_arrears_formula": "25/2",
        **changes,
    }


def submit(client, path, body):
    return client.post(path, body, content_type="application/json")


@pytest.mark.django_db
def test_manual_grants_rollback_replay_stale_version_and_immutable_history(identity, client):
    _grant(identity)
    p, _ = _employee(identity[2])
    url = f"{BASE}/monthly-trial/adjustments/{p.pk}"
    data = payload()
    assert submit(client, url, data).status_code == 403
    grant_operation(identity[1], "payroll.manage_monthly_salary_adjustments", scope="all")
    assert submit(client, url, data).status_code == 409 and not MonthlyPayrollDraft.objects.exists()
    cycle = _cycle()
    _attendance(p, cycle)
    assert submit(client, url, {**data, "arrears_formula": "3x10"}).status_code == 422
    assert submit(client, url, {**data, "taxable_arrears_formula": "1/3"}).status_code == 422
    assert (
        submit(client, url, {**data, "amounts": {**data["amounts"], "AT": "4.00"}}).status_code
        == 422
    )
    assert (
        submit(client, url, {**data, "amounts": {**data["amounts"], "AQ": "20.00"}}).status_code
        == 422
    )
    assert not MonthlySalaryAdjustment.objects.exists()
    good = submit(client, url, data)
    assert good.status_code == 200, good.content
    assert good.json()["amounts"] == {
        "AM": None,
        "AQ": "0.00",
        "AR": "30.00",
        "AS": "12.50",
        "AT": "-4.00",
    }
    assert submit(client, url, data).json() == good.json()
    assert submit(client, url, {**data, "reason": "有变化"}).status_code == 409
    assert submit(client, url, payload()).status_code == 409
    newer = submit(client, url, payload(expected_version=1))
    assert newer.json()["version"] == 2
    assert (
        MonthlySalaryAdjustment.objects.count() == 2
        and MonthlyPayrollDraft.objects.get().revision == 2
    )
    assert (
        PayrollSensitiveAuditLog.objects.filter(action="payroll.monthly_adjustment.revised").count()
        == 2
    )
    assert set(
        BusinessOperation.objects.filter(action="payroll.monthly_adjustment.revised").first().after
    ) == {"draft_id", "version", "audit_log_id"}
    with pytest.raises(DatabaseError), transaction.atomic():
        MonthlySalaryAdjustment.objects.filter(pk=good.json()["id"]).update(arrears=999)
    MonthlyPayrollDraft.objects.update(state="LOCKED")
    assert submit(client, url, payload(expected_version=2)).status_code == 409
    assert MonthlySalaryAdjustment.objects.count() == 2
    item = client.get(f"{BASE}/monthly-trial", {"month": MONTH}).json()["items"][0]
    assert item["adjustment_version"] == 2 and item["columns"]["AT"] == "-4.00"
    assert (
        item["columns"]["AU"] is None
        and "AH" in item["missing_columns"]
        and "AQ" not in item["missing_columns"]
    )


@pytest.mark.parametrize(
    "expr",
    ["1e2", "2**3", "=SUM(2,3)", "1/0", "1 2", "((1)", "2a", "1+", "(" * 15 + "1" + ")" * 15],
)
def test_formula_language_rejects_invalid_or_unbounded_input(expr):
    with pytest.raises(ValueError):
        _formula_amount(expr)


@pytest.mark.django_db
def test_confirmed_statutory_days_and_cross_month_annual(identity, settings):
    user, _, company = identity
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="f" * 64,
        source_url="https://example.invalid/holidays",
        papers=[],
        days=[],
    )
    for d in range(1, 32):
        CompanyCalendarDay.objects.create(
            company=company,
            day=date(2026, 12, d),
            is_working_day=d > 6,
            category="HOLIDAY" if d <= 6 else "WEEKDAY",
            source="HOLIDAY_CN",
            dataset=ds,
            updated_by=user,
        )
    first, last = date(2026, 12, 1), date(2026, 12, 31)
    settings.PAYROLL_STATUTORY_PAID_CALENDAR = {
        MONTH: {
            "source_ref": "synthetic-notice",
            "calendar_digest": "f" * 64,
            "paid_dates": ["2026-12-01", "2026-12-02"],
        }
    }
    assert payroll_calendar_evidence(first, last)[1] == 2
    settings.PAYROLL_STATUTORY_PAID_CALENDAR[MONTH]["paid_dates"] = ["2026-12-07"]
    assert payroll_calendar_evidence(first, last)[1] is None
    CompanyCalendarDay.objects.create(
        company=company, day=date(2027, 1, 1), is_working_day=True, updated_by=user
    )
    lo, hi = date(2026, 12, 31), date(2027, 1, 1)
    cache = {}
    ev = _cross_month_annual_evidence(lo, hi, Decimal(2), "DAY", cache)
    assert (
        ev["paid_workdates"] == ["2026-12-31", "2027-01-01"]
        and len(ev["work_calendar_digest"]) == 64
    )
    assert not _cross_month_annual_evidence(lo, hi, Decimal("1.5"), "DAY", cache)
    leave = {
        "category": "annual",
        "instance_code": "simulated-leave",
        "days": "2",
        "start_date": str(lo),
        "end_date": str(hi),
        **ev,
    }
    row = SimpleNamespace(
        functional_source="FEISHU_API",
        feishu_details_json={"leaves": [leave]},
        leave_annual_days=Decimal(2),
    )
    assert _annual(row, first, last) == _annual(row, hi, date(2027, 1, 31)) == 1
    row.feishu_details_json["leaves"].append(leave)
    assert _annual(row, first, last) is None


def _source_fixture(settings, pid):
    # 通过真实 Reader + 隔离 Storage 读取合成的内容寻址发布件，不替换业务函数或访问 TOS。
    import json

    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    fixtures = {
        "benefits": {
            "AJ": "0",
            "AK": "0",
            "commute_eligible": False,
            "retention_eligible": False,
            "trainee_eligible": False,
        },
        "performance": {"AH": "0", "AI": "0"},
        "training": {"AO": "0"},
        "insurance": {
            "AW": "20.00",
            "AX": "5",
            "AY": "1",
            "payment_details": [
                {"detail_id": f"synthetic-paid-line-{pid}", "AW": "20", "AX": "5", "AY": "1"}
            ],
        },
    }
    releases = {}
    for name, row in fixtures.items():
        header = {
            "source": name,
            "salary_month": MONTH,
            "state": "CONFIRMED",
            "source_ref": f"test-{name}",
            "version": 7,
            "rows": {str(pid): row},
        }
        if name == "insurance":
            header.update(fee_month=MONTH, mapping_ref="confirmed-M")
        content = json.dumps(header).encode()
        fingerprint = sha256(content).hexdigest()
        path = f"payroll/upstream-releases/{name}/{MONTH}/{fingerprint}.json"
        assert default_storage.save(path, ContentFile(content)) == path
        releases[name] = {"source_ref": header["source_ref"], "version": 7, "sha256": fingerprint}
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {MONTH: releases}


@pytest.mark.django_db
def test_synthetic_month_with_real_adjustment_tax_fund_transactions_and_full_roster(
    identity, client, settings
):
    user, actor, company = identity
    _grant(identity)
    for code in ("payroll.manage_monthly_salary_adjustments", "payroll.manage_statutory_imports"):
        grant_operation(actor, code, scope="all")
    p, v = _employee(company)
    cycle = _cycle()
    _attendance(
        p,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = "lookuptest" * 5
    save_person_identity(person_id=p.pk, id_number="00001234", actor=user)
    _source_fixture(settings, p.pk)
    assert submit(client, f"{BASE}/monthly-trial/adjustments/{p.pk}", payload()).status_code == 200
    item = client.get(f"{BASE}/monthly-trial", {"month": MONTH}).json()["items"][0]
    assert item["columns"]["AU"] == "7647.95" and item["columns"]["BB"] is None
    assert item["source_refs"]["insurance"].endswith("@7")
    tax_id = v.payroll_entity_id
    fund_id = PayrollEntity.objects.create(code="TRIAL_FUND", name="合成缴存主体").pk
    tax = tax_file("B1", rows=[(p.name, "00001234", "3.20")], entity=tax_id).content
    fund = chengdu(doc="00001234", name=p.name).content
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {
        "version": "test1",
        "rules": {
            "weiming_entity_id": tax_id,
            "chengdu_entity_id": fund_id,
            "chengdu_active_statuses": ["合成在缴"],
        },
        "periods": [
            {
                "kind": "TAX",
                "entity_id": tax_id,
                "salary_month": MONTH,
                "fee_month": MONTH,
                "source_ref": "tax-issued",
                "source_sha256": [sha256(tax).hexdigest()],
                "payroll_entity_ids": [tax_id],
            },
            {
                "kind": "FUND",
                "entity_id": fund_id,
                "salary_month": MONTH,
                "fee_month": MONTH,
                "source_ref": "fund-receipt",
                "source_sha256": [sha256(fund).hexdigest()],
                "person_ids": [p.pk],
            },
        ],
    }

    def stage(entity, blob):
        q = urlencode(
            {
                "salary_month": MONTH,
                "fee_month": MONTH,
                "entity_id": entity,
                "idempotency_key": str(uuid4()),
            }
        )
        r = client.post(
            f"{BASE}/statutory-batches/stage?{q}",
            {"files": [SimpleUploadedFile("sample.xlsx", blob)]},
        )
        assert r.status_code == 200, r.content
        return r.json()

    a = stage(tax_id, tax)
    b = stage(fund_id, fund)
    assert not PayrollStatutoryPosting.objects.exists()

    def confirm(batch):
        return submit(
            client,
            f"{BASE}/statutory-batches/{batch['id']}/confirm",
            {"expected_version": batch["version"], "idempotency_key": str(uuid4())},
        )

    assert confirm(a).status_code == 403
    grant_operation(actor, "payroll.confirm_statutory_imports", scope="all")
    r = confirm(b)
    assert r.status_code == 200, r.content
    # 另一张税单走真实 CLI → ERP Session 确认 → 原请求重放；不依赖 superuser。
    from django.test import Client
    from tests.test_cli_auth import pair

    machine = Client()
    settings.MMOS_CLI_INSTANCE_ID = "synthetic-salary-draft"
    _, tokens = pair(machine, client, ["payroll:statutory:confirm"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    params = {"batch_id": a["id"], "expected_version": a["version"]}

    def cli_post(path, data):
        return machine.post(
            f"/api/v1/assistant/{path}", data, content_type="application/json", **headers
        )

    direct = cli_post(
        "commands/payroll.statutory.confirm/invoke",
        {"params": params, "operation_revision": "1", "idempotency_key": "confirm-once"},
    )
    assert direct.status_code == 409 and direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
    plan = cli_post(
        "plans",
        {"command_id": "payroll.statutory.confirm", "operation_revision": "1", "params": params},
    )
    assert plan.status_code == 200, plan.content
    response = plan.json()["data"]
    assert response["params"] == params and "reported_tax" not in str(response)
    path = f"plans/{response['id']}"
    ok = submit(client, f"/api/v1/assistant/{path}/confirmation", {})
    assert ok.status_code == 200, ok.content
    for _ in range(2):
        posted = cli_post(f"{path}/execute", {"idempotency_key": "confirm-once"})
        assert posted.status_code == 200, posted.content
        assert posted.json()["data"]["status"] == "CONFIRMED"
    assert PayrollStatutoryPosting.objects.count() == 2
    from modules.payroll.models import PayrollStatutoryFile, PayrollStatutoryRow

    for qs, fields in (
        (PayrollStatutoryPosting.objects.filter(batch_id=a["id"]), {"personal": 1}),
        (PayrollStatutoryFile.objects.filter(batch_id=a["id"]), {"claimed": False}),
        (PayrollStatutoryRow.objects.filter(file__batch_id=a["id"]), {"reported_tax": 1}),
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            qs.update(**fields)
    row = client.get(f"{BASE}/monthly-trial", {"month": MONTH}).json()["items"][0]
    assert [row["columns"][k] for k in ("AU", "AS", "AV", "AZ", "BA", "BB")] == [
        "7647.95",
        "12.50",
        "3.20",
        "5.01",
        "34.21",
        "7601.24",
    ]
    report = client.get(f"{BASE}/monthly-trial/reconciliation", {"month": MONTH}).json()
    assert (
        report["state"] == "BALANCED"
        and not report["can_lock"]
        and report["entities"][0]["entity_id"] == tax_id
    )
    assert (
        report["company"]["totals"]["BB"] == "7601.24" and report["company"]["difference"] == "0.00"
    )
    _employee(company, no="MCE_SECOND")
    partial = client.get(f"{BASE}/monthly-trial/reconciliation", {"month": MONTH}).json()
    assert (
        partial["state"] == "INCOMPLETE"
        and partial["company"]["people"] == 2
        and partial["company"]["ready_people"] == 1
        and partial["company"]["totals"] is None
    )
