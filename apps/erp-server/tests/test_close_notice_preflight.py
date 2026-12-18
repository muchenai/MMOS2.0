"""在隔离工资月上核对 §11 的来源、去重、消息边界与原事件恢复。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant
from tests.test_salary_closing import release

from modules.hr import services as hr
from modules.hr.models import PersonnelChange, Resignation
from modules.payroll import models as m
from modules.payroll import services, tasks
from modules.payroll.use_cases import close_notices as notices
from modules.payroll.use_cases.close_notice_preflight import (
    Kind,
    inspect_month,
    require_reconciled_benefits,
)
from modules.payroll.use_cases.monthly_salary_trial import _build_trial_rows, _month_queries
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


@pytest.fixture
def case(identity, settings, monkeypatch):
    user, actor, company = identity
    _grant(identity)
    for code in (
        "prepare_monthly_salary",
        "manage_monthly_salary_adjustments",
        "waive_monthly_income_tax",
    ):
        grant_operation(actor, "payroll." + code)
    p, ver = _employee(company)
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
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v1": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v1"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = Fernet.generate_key().decode()
    services.save_monthly_adjustment(user, p.pk, **payload())
    monkeypatch.setattr(tasks.deliver_close_notice, "delay", lambda _: None)
    monkeypatch.setattr(
        notices, "send_hr_user_notice", lambda *a, **kw: pytest.fail("未替换通知发送桩")
    )
    return user, p, ver.payroll_entity, m.MonthlyPayrollDraft.objects.get(cycle=cycle)


def _row(user):
    return services.monthly_salary_trial(user, month=MONTH)["items"][0]


def _reasons():
    return inspect_month(START).reasons


def _posting(case, kind, amount, *, reported=None, settings=None):
    user, p, entity, draft = case
    if kind == "TAX":
        from modules.payroll.tests.test_statutory_batches import post_synthetic_b1

        post_synthetic_b1(settings, p, entity, amount)
        draft.refresh_from_db()
        return
    b = m.PayrollStatutoryBatch.objects.create(
        salary_month=START,
        fee_month=START,
        entity=entity,
        staged_by=user,
        config_digest="c" * 64,
        roster_digest="d" * 64,
    )
    if reported is not None:
        f = m.PayrollStatutoryFile.objects.create(
            batch=b, index=1, fingerprint="e" * 64, template="FUND_CHENGDU"
        )
        m.PayrollStatutoryRow.objects.create(
            file=f, number=3, person=p, reported_personal=reported, reported_employer=2
        )
        f.claimed = True
        f.save(update_fields=("claimed",))
    m.PayrollStatutoryPosting.objects.create(
        batch=b,
        salary_month=START,
        fee_month=START,
        person=p,
        kind=kind,
        personal=amount,
        employer=2 if kind == "FUND" else None,
    )
    b.status, b.confirmed_at, b.confirmed_by = "CONFIRMED", timezone.now(), user
    b.save()


def test_period_cause_recipient_revision_duplicate_and_permissions(
    case, settings, monkeypatch, django_capture_on_commit_callbacks
):
    user, p, _, draft = case
    other, po = create_ready_actor(settings, suffix="other-preparer")
    grant_operation(po, "payroll.view_monthly_salary_trial")
    grant_operation(po, "payroll.prepare_monthly_salary")
    viewer, pv = create_ready_actor(settings, suffix="viewer")
    grant_operation(pv, "payroll.view_monthly_salary_trial")
    grant_operation(pv, "hr.view_people")
    queued = []
    monkeypatch.setattr(tasks.deliver_close_notice, "delay", queued.append)
    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(ValueError, match="回滚"), transaction.atomic():
            assert tasks.scan_close_preflight.run() == 4
            raise ValueError("回滚")
        assert not queued and not m.PayrollClosingNotice.objects.exists()
        assert tasks.scan_close_preflight.run() == 4
        assert tasks.scan_close_preflight.run() == 0
        assert not queued
    events = m.PayrollClosingNotice.objects.all()
    assert set(queued) == set(events.values_list("pk", flat=True))
    assert set(events.values_list("user_id", flat=True)) == {user.pk, other.pk}
    assert set(events.values_list("kind", flat=True)) == {
        Kind.TAX_MISSING,
        Kind.IDENTITY_UNVERIFIED,
    }
    assert services.close_dashboard(viewer, month=MONTH)["notices"] == []
    note = events.get(kind=Kind.TAX_MISSING, user=user)
    with pytest.raises(IntegrityError), transaction.atomic():
        m.PayrollClosingNotice.objects.create(
            draft=draft, revision=draft.revision, user=user, kind=note.kind
        )
    for actor in (viewer, other):
        with pytest.raises(HttpError) as failure:
            services.retry_close_notice(
                actor, month=MONTH, notice_id=note.pk, idempotency_key=uuid4()
            )
        assert failure.value.status_code == 404
    sent = []
    monkeypatch.setattr(
        notices,
        "send_hr_user_notice",
        lambda uid, text, *, message_key: not sent.append((uid, text, message_key)),
    )
    assert not notices.deliver_close_notice(note.pk)
    assert not notices.deliver_close_notice(note.pk)
    assert sent == [
        (
            user.pk,
            f"{MONTH} 算薪前提醒（草稿版本 {draft.revision}）："
            "当期个税未齐且无有效豁免。请前往「月薪核对归档」查看。",
            f"payroll-preflight:{note.pk}",
        )
    ]
    services.save_monthly_adjustment(user, p.pk, **payload(expected_version=1))
    assert tasks.scan_close_preflight.run() == 4
    assert len(services.close_dashboard(user, month=MONTH)["notices"]) == 2
    draft.state = "LOCKED"
    draft.save(update_fields=("state",))
    assert tasks.scan_close_preflight.run() == 0
    assert services.close_dashboard(user, month=MONTH)["notices"] == []


def test_first_scan_before_draft_and_duplicate_identity(identity, settings, monkeypatch):
    user, actor, company = identity
    _grant(identity)
    cycle = _cycle()
    first, _ = _employee(company, no="PREFLIGHT-ONE")
    second, _ = _employee(company, no="PREFLIGHT-TWO")
    settings.PAYROLL_MONTHLY_SOURCE_RELEASES = {}
    settings.PAYROLL_IDENTITY_ENCRYPTION_KEYS = {"v": Fernet.generate_key().decode()}
    settings.PAYROLL_IDENTITY_ACTIVE_KEY = "v"
    settings.PAYROLL_IDENTITY_LOOKUP_KEY = Fernet.generate_key().decode()
    for p in (first, second):
        save_person_identity(person_id=p.pk, id_number="SYNTHDUP109", actor=user)
    monkeypatch.setattr(tasks.deliver_close_notice, "delay", lambda _: None)
    assert not m.MonthlyPayrollDraft.objects.exists()
    assert services.scan_close_preflight() == 0  # 单纯试算查看者不是预警收件人。
    assert not m.MonthlyPayrollDraft.objects.exists()
    grant_operation(actor, "payroll.prepare_monthly_salary")
    assert services.scan_close_preflight() == 1
    notice = m.PayrollClosingNotice.objects.get()
    assert (notice.kind, notice.user_id, notice.draft.cycle_id, notice.revision) == (
        Kind.IDENTITY_UNVERIFIED,
        user.pk,
        cycle.pk,
        0,
    )
    assert not m.PayrollCalculation.objects.exists() and not m.PayrollCloseAction.objects.exists()


def test_waiver_current_au_only_and_exact_threshold(case, settings):
    user, p, _, draft = case
    assert Kind.TAX_MISSING in _reasons()
    au = Decimal(_row(user)["columns"]["AU"])

    def waive(active):
        draft.refresh_from_db()
        services.set_tax_waiver(
            user,
            month=MONTH,
            person_id=p.pk,
            expected_revision=draft.revision,
            reason="合成财务依据",
            authority_ref="synthetic-waiver",
            active=active,
            idempotency_key=uuid4(),
        )

    waive(True)
    assert _row(user)["source_refs"]["tax_waiver"] and Kind.TAX_MISSING not in _reasons()
    waive(False)
    assert Kind.TAX_MISSING in _reasons()
    # 原 AU 豁免不覆盖修改后的 AU；刚好 5000 不触发，超一分才触发。
    waive(True)
    for version, target in ((1, "5000.00"), (2, "5000.01")):
        values = payload(expected_version=version)
        values["amounts"]["AT"] = format(Decimal("-4") + Decimal(target) - au, ".2f")
        services.save_monthly_adjustment(user, p.pk, **values)
        assert _row(user)["columns"]["AU"] == target
        assert (Kind.TAX_MISSING in _reasons()) == (target == "5000.01")
    _posting(case, "TAX", 0, settings=settings)
    assert Kind.TAX_MISSING not in _reasons()


def test_negative_net_before_and_after_authorized_company_assumption(case, settings):
    user, p, _, _ = case
    _posting(case, "TAX", 0, settings=settings)
    _posting(case, "FUND", 2)
    release(
        settings,
        "insurance",
        {
            "rows": {str(p.pk): {"AW": "12000", "AX": "6", "AY": "2"}},
            "fee_month": "2027-01",
            "mapping_ref": "approved-next",
        },
    )
    assert _row(user)["columns"]["BB"] is None
    assert Kind.NEGATIVE_NET in _reasons() and Kind.MONTH_DIFFERENCE not in _reasons()
    p.employment_status = "LEFT"
    p.save(update_fields=("employment_status",))
    stamp = datetime(2026, 12, 25, tzinfo=UTC)
    change = PersonnelChange.objects.create(
        person=p, change_type="RESIGNATION", status="APPLIED", applied_at=stamp, effective_at=stamp
    )
    Resignation.objects.create(
        person=p, change=change, last_working_date=stamp.date(), status="APPLIED"
    )
    assert hr.payroll_confirmed_exits([p.pk]).get(p.pk) == stamp.date()
    settings.PAYROLL_CLOSE_CONFIG = {
        "periods": {
            MONTH: {
                "source_ref": "confirmed-order",
                "late_social_collection_order": ["AW", "AX", "AY"],
            }
        }
    }
    assert _row(user)["columns"]["BB"] == "0.00"
    # 公司承担分项是内部对账证据，公开试算 DTO 不披露。核对 _assemble 实际消费的行。
    cycle, versions, people, end = _month_queries(START)
    (row,) = _build_trial_rows(cycle, versions, list(people.filter(pk=p.pk)), START, end)
    assert row["source_refs"].get("social_fee_month") == "2027-01"
    assert Decimal(row["company_borne_social"]) > 0
    assert _reasons().isdisjoint(
        {Kind.NEGATIVE_NET, Kind.BENEFIT_DIFFERENCE, Kind.MONTH_DIFFERENCE}
    )
    assert require_reconciled_benefits(START, [row]) is None
    row["columns"]["AW"] = str(Decimal(row["columns"]["AW"]) + 1)
    with pytest.raises(HttpError, match="五险或公积金对账有差额") as error:
        require_reconciled_benefits(START, [row])
    assert error.value.status_code == 409 and not m.PayrollClosingNotice.objects.exists()


def test_proven_fund_difference_versus_missing_amount(case):
    user, _, _, _ = case
    assert Kind.BENEFIT_DIFFERENCE not in _reasons()
    assert require_reconciled_benefits(MONTH, [_row(user)]) is None
    _posting(case, "FUND", 51, reported=52)
    assert Kind.BENEFIT_DIFFERENCE in _reasons()
    with pytest.raises(HttpError, match="对账有差额"):
        require_reconciled_benefits(MONTH, [_row(user)])
    assert services.scan_close_preflight() > 0
    assert m.PayrollClosingNotice.objects.filter(user=user, kind=Kind.BENEFIT_DIFFERENCE).exists()


def test_only_published_current_import_mismatch_blocks_even_before_posting(case, settings):
    user, p, owner, _ = case
    batch = m.PayrollStatutoryBatch.objects.create(
        salary_month=START,
        fee_month=START,
        entity=owner,
        staged_by=user,
        config_digest="c" * 64,
        roster_digest="d" * 64,
    )
    file = m.PayrollStatutoryFile.objects.create(
        batch=batch, index=1, fingerprint="e" * 64, template="FUND_CHENGDU"
    )
    m.PayrollStatutoryRow.objects.create(file=file, number=3, issue="fund_amount_mismatch")
    rows = [_row(user)]
    assert require_reconciled_benefits(START, rows) is None
    approved = {
        "kind": "FUND",
        "entity_id": owner.pk,
        "salary_month": MONTH,
        "fee_month": MONTH,
        "source_ref": "synthetic-source",
        "source_sha256": [file.fingerprint],
        "person_ids": [p.pk],
    }
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {"version": "v1", "rules": {}, "periods": [approved]}
    assert Kind.BENEFIT_DIFFERENCE in _reasons()
    with pytest.raises(HttpError, match="对账有差额"):
        require_reconciled_benefits(START, rows)
    approved["source_sha256"] = ["f" * 64]
    assert require_reconciled_benefits(START, rows) is None
    assert not m.PayrollClosingNotice.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_scans_and_workers_use_one_event_and_one_delivery(case, monkeypatch):
    user, *_ = case
    barrier = Barrier(2, timeout=20)

    def synchronized_check(*args, **kwargs):
        result = inspect_month(*args, **kwargs)
        barrier.wait()
        return result

    monkeypatch.setattr(notices, "inspect_month", synchronized_check)
    queued, delivered = [], []
    monkeypatch.setattr(tasks.deliver_close_notice, "delay", queued.append)
    monkeypatch.setattr(
        notices,
        "send_hr_user_notice",
        lambda uid, text, *, message_key: not delivered.append(message_key),
    )

    def run_twice(fn):
        def run(_):
            try:
                return fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, range(2)))

    assert sorted(run_twice(lambda: notices._scan_month(START))) == [0, 2]
    assert len(set(queued)) == len(queued) == 2
    n = m.PayrollClosingNotice.objects.get(kind=Kind.TAX_MISSING, user=user)
    assert run_twice(lambda: notices.deliver_close_notice(n.pk)) == [False, False]
    n.refresh_from_db()
    assert delivered == [f"payroll-preflight:{n.pk}"] and (n.state, n.attempts) == ("SENT", 1)


def test_verification_failure_is_bounded_and_crashed_sender_is_not_blindly_retried(
    case, monkeypatch
):
    user, *_ = case
    services.scan_close_preflight()
    event = m.PayrollClosingNotice.objects.get(kind=Kind.TAX_MISSING, user=user)

    def unavailable(*args, **kwargs):
        raise ValueError("仅用作测试的来源错误")

    monkeypatch.setattr(notices, "inspect_month", unavailable)
    assert [notices.deliver_close_notice(event.pk) for _ in range(4)] == [True, True, False, False]
    event.refresh_from_db()
    assert (event.state, event.error_code, event.attempts) == ("FAILED", "preflight_unavailable", 3)
    m.PayrollClosingNotice.objects.filter(pk=event.pk).update(
        state="SENDING", updated_at=timezone.now() - timedelta(minutes=16)
    )
    assert services.recover_close_notices() == 0
    event.refresh_from_db()
    assert event.state == "UNKNOWN" and not notices.deliver_close_notice(event.pk)


def test_current_frozen_month_totals_but_not_incomplete_roster(case, settings):
    user, p, _, draft = case
    _posting(case, "TAX", 0, settings=settings)
    _posting(case, "FUND", 1)
    row = _row(user)
    totals = {k: row["columns"][k] for k in ("AU", "AS", "BA", "BB")}
    assert totals["BB"] is not None and Kind.MONTH_DIFFERENCE not in _reasons()
    # 真实落盘的当前修订内制造整表报合计差一分，不拿缺项或缺个人税单来冒充不平。
    totals["BB"] = str(Decimal(totals["BB"]) + Decimal(".01"))
    m.PayrollCalculation.objects.create(
        draft=draft,
        version=1,
        revision=draft.revision,
        digest="a" * 64,
        snapshot={"rows": [row], "totals": totals},
        actor=user,
    )
    draft.state = "CALCULATED"
    draft.save(update_fields=("state",))
    assert Kind.MONTH_DIFFERENCE in _reasons()
    services.scan_close_preflight()
    assert m.PayrollClosingNotice.objects.filter(user=user, kind=Kind.MONTH_DIFFERENCE).exists()
    release(
        settings, "training", {"rows": {str(p.pk): {"AO": "0"}, "9223372036854775806": {"AO": "0"}}}
    )
    assert Kind.MONTH_DIFFERENCE not in _reasons()


def test_identity_repair_revocation_and_unverifiable_cipher(case, identity, monkeypatch):
    user, p, _, _ = case
    services.scan_close_preflight()
    n = m.PayrollClosingNotice.objects.get(user=user, kind=Kind.IDENTITY_UNVERIFIED)
    doc = save_person_identity(person_id=p.pk, id_number="SYNTHDOC01", actor=user)
    assert not notices.deliver_close_notice(n.pk)
    n.refresh_from_db()
    assert n.resolved_at and n.attempts == 0 and Kind.IDENTITY_UNVERIFIED not in _reasons()
    mask = doc.id_number_masked
    doc.id_number_masked = "不一致的掩码"
    doc.save(update_fields=("id_number_masked",))
    assert Kind.IDENTITY_UNVERIFIED in _reasons()
    doc.id_number_masked = mask
    doc.save(update_fields=("id_number_masked",))
    doc.id_number_ciphertext = "broken-test-cipher"
    doc.save(update_fields=("id_number_ciphertext",))
    assert Kind.IDENTITY_UNVERIFIED in _reasons() and services.scan_close_preflight() == 0
    n.refresh_from_db()
    assert n.resolved_at is None
    grant_operation(identity[1], "payroll.prepare_monthly_salary", effect="deny")
    assert not notices.deliver_close_notice(n.pk)
    n.refresh_from_db()
    assert n.state == "REVOKED" and services.close_dashboard(user, month=MONTH)["notices"] == []
    with pytest.raises(HttpError) as error:
        services.retry_close_notice(user, month=MONTH, notice_id=n.pk, idempotency_key=uuid4())
    assert error.value.status_code == 404


def test_finite_retry_recovery_and_uncertain_original_replay(
    case, monkeypatch, django_capture_on_commit_callbacks
):
    user, _, _, _ = case

    def broker_failure(_):
        raise RuntimeError("合成传输错误")

    monkeypatch.setattr(tasks.deliver_close_notice, "delay", broker_failure)
    with django_capture_on_commit_callbacks(execute=True):
        services.scan_close_preflight()
    event = m.PayrollClosingNotice.objects.get(user=user, kind=Kind.TAX_MISSING)
    assert (
        event.state == "FAILED" and event.error_code == "queue_unavailable" and event.attempts == 1
    )

    def age():
        m.PayrollClosingNotice.objects.filter(pk=event.pk).update(
            updated_at=timezone.now() - timedelta(minutes=16)
        )

    for expected in (1, 1, 0):
        age()
        with django_capture_on_commit_callbacks(execute=True):
            assert services.recover_close_notices() == expected
    event.refresh_from_db()
    assert event.attempts == 3
    queued = []
    monkeypatch.setattr(tasks.deliver_close_notice, "delay", queued.append)
    args = dict(month=MONTH, notice_id=event.pk, idempotency_key=uuid4())
    with django_capture_on_commit_callbacks(execute=True):
        receipt = services.retry_close_notice(user, **args)
        assert receipt == services.retry_close_notice(user, **args)
        assert not queued
    assert queued == [event.pk] and receipt["reference"] == event.pk
    calls = []

    def uncertain(uid, text, *, message_key):
        calls.append(message_key)
        raise TimeoutError("含敏感内容的底层错误不应留存")

    monkeypatch.setattr(notices, "send_hr_user_notice", uncertain)
    assert not notices.deliver_close_notice(event.pk)
    event.refresh_from_db()
    assert (event.state, event.error_code) == ("UNKNOWN", "delivery_unconfirmed")
    age()
    assert services.recover_close_notices() == 0 and not notices.deliver_close_notice(event.pk)
    services.retry_close_notice(user, **{**args, "idempotency_key": uuid4()})
    monkeypatch.setattr(
        notices,
        "send_hr_user_notice",
        lambda uid, text, *, message_key: not calls.append(message_key),
    )
    assert not notices.deliver_close_notice(event.pk)
    event.refresh_from_db()
    assert event.state == "SENT" and calls == [f"payroll-preflight:{event.pk}"] * 2
    assert (
        m.PayrollCloseAction.objects.filter(action="RETRY_NOTICE", reference=event.pk).count() == 2
    )
