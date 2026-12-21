"""合成的月薪终审—锁账—更正，覆盖真实数据库事务与飞书官方响应适配，不接生产。"""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import DatabaseError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant

from modules.hr import services as hr
from modules.hr.models import Candidate, CandidateNumberReservation
from modules.integration import services as integration
from modules.integration.feishu.payroll_approval import read_payroll_terminal_approval
from modules.organization.models import CompanyCalendarDay, HolidayCalendarDataset
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases.close_attribution import allocations, prepare_entity_context
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def release(settings, group, header):
    h = {
        "source": group,
        "salary_month": MONTH,
        "state": "CONFIRMED",
        "source_ref": "synthetic-" + group,
        "version": 9,
        **header,
    }
    if group == "insurance":
        # 旧合成夹具每人一条实缴。拒绝或多笔补缴用例可显式传入自己的明细列表。
        h["rows"] = {
            pid: {"payment_details": [{"detail_id": f"synthetic-receipt-line-{pid}", **row}], **row}
            for pid, row in h["rows"].items()
        }
    raw = json.dumps(h, sort_keys=True).encode()
    sig = sha256(raw).hexdigest()
    period = h["salary_month"]
    path = f"payroll/upstream-releases/{group}/{period}/{sig}.json"
    if not default_storage.exists(path):
        assert default_storage.save(path, ContentFile(raw)) == path
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES.setdefault(period, {})[group] = {
        "source_ref": h["source_ref"],
        "version": h["version"],
        "sha256": sig,
    }


@pytest.fixture
def prepared_case(identity, settings, monkeypatch, request):
    user, actor, company = identity
    _grant(identity)
    for code in (
        "manage_monthly_salary_adjustments",
        "prepare_monthly_salary",
        "lock_monthly_salary",
        "reopen_monthly_salary",
        "waive_monthly_income_tax",
        "view_payslips",
        "manage_payslips",
        "export_salary_bank",
    ):
        grant_operation(actor, "payroll." + code, scope="all")
    p, v = _employee(company, no="MCE-SYN-001")
    cycle = _cycle()
    _attendance(
        p,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    _source_fixture(settings, p.pk)
    for key, lookup in [
        ("PAYROLL_IDENTITY", True),
        ("HR_BANK_ACCOUNT", True),
        ("PAYROLL_CLOSE", False),
    ]:
        setattr(settings, key + "_ENCRYPTION_KEYS", {"test": Fernet.generate_key().decode()})
        setattr(settings, key + "_ACTIVE_KEY", "test")
        if lookup:
            setattr(settings, key + "_LOOKUP_KEY", "synthetic-lookup-" + ("x" * 32))
    save_person_identity(person_id=p.pk, id_number="PASS001234", actor=user)
    hr.switch_person_payroll_bank_card(
        p.pk, bank_name="合成银行", branch_name="合成支行", account_number="6222000000000016"
    )
    ds = HolidayCalendarDataset.objects.create(
        year=2026,
        digest="a" * 64,
        source_url="https://example.invalid/calendar",
        papers=[],
        days=[],
    )
    CompanyCalendarDay.objects.bulk_create(
        [
            CompanyCalendarDay(
                company=company,
                day=date(2026, 12, d),
                is_working_day=d <= 21,
                category="WEEKDAY" if d <= 21 else "WEEKEND",
                source="HOLIDAY_CN",
                dataset=ds,
                updated_by=user,
            )
            for d in range(1, 32)
        ]
    )
    candidate = Candidate.objects.create(
        source_key="synthetic-close-candidate", details={"name": p.name}
    )
    CandidateNumberReservation.objects.create(
        source_key=candidate.source_key, person=p, employee_no=p.employee_no, sequence=991
    )
    pay = m.TrainingSubsidyPayable.objects.create(
        candidate=candidate, basis="confirmed_exit", days=2, amount=160
    )
    release(settings, "training", {"rows": {str(p.pk): {"AO": "160.00", "payable_ids": [pay.pk]}}})
    release(
        settings,
        "insurance",
        {
            "rows": {str(p.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "65"}},
            "fee_month": MONTH,
            "mapping_ref": "approved-M",
        },
    )
    if "FUND" not in getattr(request, "param", ()):
        kind, amount, employer = "FUND", D("5.01"), D("45.02")
        b = m.PayrollStatutoryBatch.objects.create(
            salary_month=START,
            fee_month=START,
            entity=v.payroll_entity,
            staged_by=user,
            config_digest="c" * 64,
            roster_digest="d" * 64,
        )
        m.PayrollStatutoryPosting.objects.create(
            batch=b,
            person=p,
            kind=kind,
            salary_month=START,
            fee_month=START,
            personal=amount,
            employer=employer,
        )
        b.status = "CONFIRMED"
        b.confirmed_by = user
        b.confirmed_at = timezone.now()
        b.save()
    services.save_monthly_adjustment(user, p.pk, **payload())
    settings.FEISHU_FINANCE_APP_ID = "synthetic-finance"
    settings.FEISHU_FINANCE_APP_SECRET = "test-only"
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = "test-tenant"
    settings.PAYROLL_CLOSE_CONFIG = {
        "lock_user_ids": [user.pk],
        "approval": {
            "callback_enabled": True,
            "application": "finance",
            "app_id": "synthetic-finance",
            "tenant_key": "test-tenant",
            "definition_code": "salary-approved",
            "correction_code": "correction-approved",
            "month_control": "month",
            "digest_control": "digest",
        },
        "periods": {
            MONTH: {
                "source_ref": "policy-01",
                "cost_basis": "TAXABLE_PLUS_EMPLOYER",
                "bank": {"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
                "tax": {"basis": "PAYROLL_PROFILE", "switch": "MONTH_END"},
            }
        },
    }
    if "TAX" not in getattr(request, "param", ()):
        from modules.payroll.tests.test_statutory_batches import post_synthetic_b1

        post_synthetic_b1(settings, p, v.payroll_entity, D("3.20"))
    evidence = {}

    def transport(req):
        if req.method == "POST":
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "synthetic-test-only"}
            )
        assert req.url.host == "open.feishu.cn"
        ref = req.url.path.rsplit("/", 1)[-1]
        e = evidence[ref]
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_code": ref,
                    "approval_code": e.get("code", "salary-approved"),
                    "status": e.get("status", "APPROVED"),
                    "reverted": e.get("reverted", False),
                    "serial_number": "SIM-01",
                    "end_time": str(e.get("end_time", int(timezone.now().timestamp() * 1000))),
                    "form": json.dumps(
                        [
                            {"id": "month", "type": "input", "value": e.get("month", MONTH)},
                            {"id": "digest", "type": "input", "value": e["digest"]},
                        ]
                    ),
                },
            },
        )

    monkeypatch.setattr(
        integration,
        "read_payroll_terminal_approval",
        lambda ref, **kwargs: read_payroll_terminal_approval(
            ref, **kwargs, transport=httpx.MockTransport(transport)
        ),
    )
    return user, p, pay, evidence


def prep(u):
    state = services.close_dashboard(u, month=MONTH)
    services.prepare_salary(
        u, month=MONTH, expected_revision=state["revision"], idempotency_key=uuid4()
    )
    snap = services.calculated_salary_snapshot(MONTH)
    return {
        "month": MONTH,
        "expected_revision": snap["revision"],
        "calculation_id": snap["id"],
        "digest": snap["digest"],
        "idempotency_key": uuid4(),
    }


def test_final_approval_atomic_close_reopen_and_correct_only_changed(
    prepared_case, settings, monkeypatch, django_capture_on_commit_callbacks
):
    u, p, pay, ev = prepared_case
    args = {**prep(u), "approval_ref": "approval-v1"}
    ev["approval-v1"] = {"digest": args["digest"], "status": "PENDING"}
    with pytest.raises(HttpError, match="未终审"):
        services.close_salary_month(u, **args)
    ev["approval-v1"] = {"digest": "0" * 64}
    with pytest.raises(HttpError, match="指纹"):
        services.close_salary_month(u, **args)
    ev["approval-v1"] = {"digest": args["digest"]}

    def fail(_):
        raise RuntimeError("模拟工资条资格落盘失败")

    with monkeypatch.context() as patch:
        patch.setattr(services.payslips, "open_generation", fail)
        with pytest.raises(RuntimeError):
            services.close_salary_month(u, **args)
    pay.refresh_from_db()
    assert (
        not pay.downstream_locked_at
        and not m.PayrollCloseVersion.objects.exists()
        and not m.PayrollApprovedCost.objects.exists()
        and not m.PayslipEligibility.objects.exists()
    )
    with django_capture_on_commit_callbacks(execute=True):
        locked = services.close_salary_month(u, **args)
    assert services.close_salary_month(u, **args) == locked
    close_id = locked["reference"]
    snap = services.locked_salary_snapshot(MONTH)
    row = snap["rows"][0]
    c = row["columns"]
    assert c["AU"] == "7807.95" and c["BB"] == "7761.24" and snap["version"] == 1
    assert m.PayslipEligibility.objects.filter(close_id=close_id).count() == 1
    assert m.PayslipVersion.objects.filter(close_id=close_id).count() == 1
    entry = m.PayslipEligibility.objects.get(close_id=close_id)
    emp = services.payslips.preview(u, entry.pk)
    assert (
        "PASS001234" not in str(emp)
        and "6222000000000016" not in str(emp)
        and "补发应报税" not in str(emp)
    )
    pay.refresh_from_db()
    assert (
        pay.downstream_locked_at
        and m.PayrollTrainingReservation.objects.get().row.close_id == close_id
    )
    assert services.approved_pay_facts([p.pk], [START])["monthly"][p.pk, START] == D("7917.97")
    hr.switch_person_payroll_bank_card(
        p.pk, bank_name="新合成银行", account_number="6222000000000024"
    )
    assert (
        services.locked_export_identities(u, close_id, [p.pk], entity_id=row["entity_id"])[p.pk][
            "bank_number"
        ]
        == "6222000000000016"
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        m.PayrollCloseRow.objects.all().update(identity_ciphertext="change")
    d = services.close_dashboard(u, month=MONTH)
    ev["correct-v1"] = {"code": "correction-approved", "digest": args["digest"]}
    reopen = {
        "month": MONTH,
        "expected_revision": d["revision"],
        "version": 1,
        "reason": "合成更正依据",
        "approval_ref": "correct-v1",
        "idempotency_key": uuid4(),
    }
    done = services.reopen_salary_month(u, **reopen)
    assert (
        services.reopen_salary_month(u, **reopen) == done
        and services.locked_salary_snapshot(MONTH) is None
    )
    with pytest.raises(HttpError):
        services.locked_export_identities(u, close_id, [p.pk], entity_id=row["entity_id"])
    assert (
        services.locked_salary_snapshot(MONTH, version=1, current_only=False)["rows"][0][
            "bank_last4"
        ]
        == "0016"
    )
    release(
        settings,
        "training",
        {"version": 10, "rows": {str(p.pk): {"AO": "0.00", "payable_ids": []}}},
    )
    args2 = {**prep(u), "approval_ref": "approval-v2"}
    ev["approval-v2"] = {"digest": args2["digest"]}
    with django_capture_on_commit_callbacks(execute=True):
        v2 = services.close_salary_month(u, **args2)
    pay.refresh_from_db()
    assert pay.downstream_locked_at is None and not m.PayrollTrainingReservation.objects.exists()
    assert (
        services.locked_salary_snapshot(MONTH)["version"] == 2
        and m.PayrollCloseVersion.objects.count() == 2
    )
    assert services.approved_pay_facts([p.pk], [START])["monthly"][p.pk, START] == D("7757.97")
    assert m.PayslipVersion.objects.get(close_id=v2["reference"]).version == 2
    assert m.PayslipVersion.objects.count() == 2


def test_snapshot_correction_requires_final_approval_and_lock(prepared_case, monkeypatch, settings):
    user, person, _, evidence = prepared_case
    settings.PAYROLL_CLOSE_CONFIG["approval"].pop("callback_enabled")
    args = prep(user)
    snapshot_at = timezone.now()
    final_at = snapshot_at + timedelta(minutes=10)
    lock_at = snapshot_at + timedelta(minutes=15)

    class ApprovalClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return timezone.now().astimezone(tz)

    monkeypatch.setattr(timezone, "now", lambda: lock_at)
    monkeypatch.setattr("modules.integration.feishu.payroll_approval.datetime", ApprovalClock)
    evidence["final"] = {
        "digest": args["digest"],
        "end_time": int(final_at.timestamp() * 1000),
    }
    services.bind_salary_approval(
        user,
        month=MONTH,
        expected_revision=args["expected_revision"],
        approval_ref="final",
        idempotency_key=uuid4(),
    )
    assert not m.PayrollCloseVersion.objects.exists()
    option = services.payslips.bank_options(user, MONTH)["items"][0]
    job = services.payslips.request_export(
        user,
        month=MONTH,
        entity_id=option["entity_id"],
        calculation_id=args["calculation_id"],
        approval_ref="final",
        kind="BANK",
        formal=True,
        idempotency_key=uuid4(),
    )
    close_id = job["close_id"]
    dashboard = services.close_dashboard(user, month=MONTH)
    assert dashboard["state"] == "LOCKED"
    assert dashboard["linked_approval_ref"] == "final"
    cost = services.approved_pay_facts([person.pk], [START])["monthly"][person.pk, START]
    reopen = {
        "month": MONTH,
        "version": dashboard["active_version"],
        "expected_revision": dashboard["revision"],
        "reason": "重新核对更正依据",
    }
    for ref, at in (
        ("before-final", final_at - timedelta(minutes=5)),
        ("before-lock", lock_at - timedelta(milliseconds=1)),
    ):
        evidence[ref] = {
            "code": "correction-approved",
            "digest": args["digest"],
            "end_time": int(at.timestamp() * 1000),
        }
        with pytest.raises(HttpError, match="审批早于") as exc:
            services.reopen_salary_month(user, **reopen, approval_ref=ref, idempotency_key=uuid4())
        assert exc.value.status_code == 409
        assert not m.PayrollCloseAction.objects.filter(action="REOPEN").exists()
        assert services.close_dashboard(user, month=MONTH)["state"] == "LOCKED"
        assert services.locked_salary_snapshot(MONTH)["id"] == close_id
        assert (
            services.approved_pay_facts([person.pk], [START])["monthly"][person.pk, START] == cost
        )
        assert person.pk in services.locked_export_identities(
            user, close_id, [person.pk], entity_id=option["entity_id"]
        )

    monkeypatch.setattr(timezone, "now", lambda: lock_at + timedelta(minutes=1))
    evidence["after-lock"] = {"code": "correction-approved", "digest": args["digest"]}
    services.reopen_salary_month(user, **reopen, approval_ref="after-lock", idempotency_key=uuid4())
    assert services.close_dashboard(user, month=MONTH)["state"] == "CALCULATED"


def test_prepared_amounts_cannot_survive_changed_source_or_employee_card(prepared_case, settings):
    u, p, _, ev = prepared_case
    args = {**prep(u), "approval_ref": "stale-source"}
    ev["stale-source"] = {"digest": args["digest"]}
    release(
        settings,
        "insurance",
        {
            "version": 10,
            "rows": {str(p.pk): {"AW": "21", "AX": "5", "AY": "1", "employer_social": "65"}},
            "fee_month": MONTH,
            "mapping_ref": "new",
        },
    )
    with pytest.raises(HttpError, match="来源或核算依据"):
        services.close_salary_month(u, **args)
    assert not m.PayrollCloseVersion.objects.exists()


def test_historical_bank_split_configuration_cannot_override_latest_entity(prepared_case, settings):
    _, p, _, _ = prepared_case
    v = m.PayrollProfileVersion.objects.get(profile__person=p)
    v.effective_to = date(2026, 12, 10)
    v.save(update_fields=["effective_to"])
    other = m.PayrollEntity.objects.create(code="SYN-SECOND", name="合成新主体")
    m.PayrollProfileVersion.objects.create(
        profile=v.profile,
        payroll_entity=other,
        version_no=2,
        effective_from=date(2026, 12, 11),
        salary_line="PROJECT",
        change_type="TRANSFER",
    )
    cfg = settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]
    cfg["bank"] = {
        "basis": "PAYROLL_PROFILE",
        "switch": "EFFECTIVE_DATE_SPLIT",
        "allocation": "CONFIRMED_WORKDAY_WEIGHTS",
    }
    vals = {
        "L": "21",
        "O": "21",
        "AU": "1000.00",
        "AS": "0",
        "AV": "0",
        "AW": "0",
        "AX": "0",
        "AY": "0",
        "AZ": "0",
        "J": "工资薪金",
    }
    split = allocations({"columns": vals}, p, START, prepare_entity_context(START, [p.pk]))
    assert (
        sum(D(a["columns"]["BB"]) for a in split["BANK"]) == 1000
        and len(split["BANK"]) == 1
        and split["BANK"][0]["entity_id"] == other.pk
        and len(split["TAX"]) == 1
    )
    del cfg["bank"]["allocation"]
    assert (
        allocations({"columns": vals}, p, START, prepare_entity_context(START, [p.pk]))["BANK"]
        == split["BANK"]
    )


def test_approved_finance_observation_rechecks_link_fingerprint_and_archives_once(
    prepared_case, identity, settings, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.integration.feishu.finance_approval_channel import _persist_finance_channel_event
    from modules.integration.models import FeishuSyncConfig, FeishuTenant
    from modules.integration.tasks import verify_salary_approval_task

    user, _, _, evidence = prepared_case
    _, _, company = identity
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = True
    settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS = {"EXPENSE_CLAIM": "test-finance"}
    settings.PAYROLL_CLOSE_CONFIG["approval"]["callback_enabled"] = True
    tenant, _ = FeishuTenant.objects.get_or_create(tenant_key="test-tenant")
    FeishuSyncConfig.objects.create(
        app_id="synthetic-finance",
        tenant=tenant,
        company=company,
        read_enabled=True,
        approval_enabled=True,
    )
    args = prep(user)
    ref = "linked-salary-finance"
    evidence[ref] = {"digest": args["digest"], "status": "PENDING"}
    services.bind_salary_approval(
        user,
        month=MONTH,
        expected_revision=args["expected_revision"],
        approval_ref=ref,
        idempotency_key=uuid4(),
    )
    option = services.payslips.bank_options(user, MONTH)["items"][0]
    with pytest.raises(HttpError, match="回执"):
        services.payslips.request_export(
            user,
            month=MONTH,
            entity_id=option["entity_id"],
            calculation_id=option["calculation_id"],
            approval_ref=ref,
            kind="BANK",
            formal=True,
            idempotency_key=uuid4(),
        )
    now = int(timezone.now().timestamp())
    notification = json.dumps(
        {
            "type": "event_callback",
            "ts": str(now),
            "uuid": "synthetic-salary-01",
            "event": {
                "type": "approval_instance",
                "app_id": "synthetic-finance",
                "tenant_key": "test-tenant",
                "approval_code": "salary-approved",
                "instance_code": ref,
                "status": "APPROVED",
                "operate_time": str(now * 1000),
            },
        }
    ).encode()
    posted = []
    monkeypatch.setattr(
        verify_salary_approval_task, "apply_async", lambda **kw: posted.extend(kw["args"])
    )
    with django_capture_on_commit_callbacks(execute=True):
        event = _persist_finance_channel_event(
            notification, integration.observe_finance_approval_event
        )
        duplicate = _persist_finance_channel_event(
            notification, integration.observe_finance_approval_event
        )
        assert event.pk == duplicate.pk
    assert posted == [event.pk]
    with pytest.raises(HttpError, match="未终审"):
        integration.verify_salary_approval(event.pk)
    evidence[ref] = {"digest": "0" * 64}
    with pytest.raises(HttpError, match="指纹"):
        integration.verify_salary_approval(event.pk)
    assert not m.PayrollCloseVersion.objects.exists() and not m.PayslipVersion.objects.exists()
    evidence[ref] = {"digest": args["digest"]}
    with django_capture_on_commit_callbacks(execute=True):
        assert verify_salary_approval_task.run(event.pk)
        assert not verify_salary_approval_task.run(event.pk)
    assert m.PayrollCloseVersion.objects.get().approval_evidence["event_id"] == event.pk
    assert m.PayslipVersion.objects.get().version == 1


@pytest.mark.parametrize("status", ["PENDING", "REJECTED"])
def test_bank_confirmation_without_callback_never_accepts_unapproved_evidence(
    prepared_case, status, settings
):
    user, _, pay, evidence = prepared_case
    settings.PAYROLL_CLOSE_CONFIG["approval"].pop("callback_enabled")
    args = prep(user)
    evidence["bank-confirm"] = {"digest": args["digest"], "status": status}
    option = services.payslips.bank_options(user, MONTH)["items"][0]
    with pytest.raises(HttpError, match="未终审"):
        services.payslips.request_export(
            user,
            month=MONTH,
            entity_id=option["entity_id"],
            kind="BANK",
            formal=True,
            calculation_id=args["calculation_id"],
            approval_ref="bank-confirm",
            idempotency_key=uuid4(),
        )
    pay.refresh_from_db()
    assert pay.downstream_locked_at is None and not m.PayrollCloseVersion.objects.exists()
    assert not m.PayslipExport.objects.exists() and not m.PayslipVersion.objects.exists()


def test_no_callback_blocks_manual_legacy_lock_and_cli_before_remote_read(prepared_case, settings):
    from modules.payroll import cli_closing

    user, _, _, evidence = prepared_case
    settings.PAYROLL_CLOSE_CONFIG["approval"].pop("callback_enabled")
    args = {**prep(user), "approval_ref": "verified-but-manual"}
    evidence[args["approval_ref"]] = {"digest": args["digest"]}
    with pytest.raises(HttpError, match="确认导出发薪表"):
        services.close_salary_month(user, **args)
    with pytest.raises(HttpError, match="确认导出发薪表"):
        cli_closing.cli_sensitive_prepare(user, "payroll.closing.lock", args)
    with pytest.raises(HttpError, match="确认导出发薪表"):
        cli_closing.cli_sensitive_execute(
            user, "payroll.closing.lock", args, key=args["idempotency_key"], prepared=None
        )
    assert not m.PayrollCloseVersion.objects.exists()
