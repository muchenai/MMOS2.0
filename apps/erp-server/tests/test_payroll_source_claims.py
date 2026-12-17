"""只用合成审批及费款回执，覆盖月度供数、预检、锁账更正和 PostgreSQL 并发首占。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.db import close_old_connections, connections, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START
from tests.test_salary_closing import prep, release
from tests.test_salary_closing import prepared_case as prepared_case

from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.use_cases.close_notice_preflight import inspect_month
from modules.payroll.use_cases.funding_sources import _ledger_inputs
from modules.payroll.use_cases.salary_source_claims import reserve_source_details

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db
JAN = date(2027, 1, 1)
NEXT = "2027-01"


def _collect(user, month):
    return services.collect_native_inputs(
        user,
        month=month,
        expected_revision=services.close_dashboard(user, month=month)["revision"],
        source_ref="synthetic-approval-register",
        training_payable_ids=[],
        attest_complete=True,
        idempotency_key=uuid4(),
    )


def _cycle(month):
    return m.PayrollAttendanceCycle.objects.create(
        month=month, status="SEALED", sealed_at=timezone.now()
    )


def _special(person, first):
    return m.PayrollSpecialSubsidyRecord.objects.create(
        person=person,
        approval_code="SYN-SPECIAL",
        instance_code="SYN-APP",
        detail_index=3,
        beneficiary_index=1,
        amount="80",
        first_payout_month=first,
    )


def _social(settings, person, period, detail_ids, *, ref="SYN-PUBLISHED", version=1):
    line = {"AW": "10", "AX": "2", "AY": "1", "employer_social": "15"}
    summary = {col: str(Decimal(value) * len(detail_ids)) for col, value in line.items()}
    row = {**summary, "payment_details": [{"detail_id": key, **line} for key in detail_ids]}
    release(
        settings,
        "insurance",
        {
            "source_ref": ref,
            "version": version,
            "salary_month": period,
            "fee_month": NEXT,
            "mapping_ref": "SYN-M+1" if period == MONTH else "SYN-M",
            "rows": {str(person.pk): row},
        },
    )


def _lock(user, evidence, ref):
    args = prep(user)
    evidence[ref] = {"digest": args["digest"]}
    return services.close_salary_month(user, **args, approval_ref=ref)


def test_missing_first_month_refuses_even_preexisting_positive_month_check(prepared_case, identity):
    user, person, _, _ = prepared_case
    grant_operation(identity[1], "payroll.view_subsidy_ledgers")
    grant_operation(identity[1], "payroll.manage_subsidy_ledgers")
    item = _special(person, None)
    m.PayrollSpecialSubsidyMonthlyCheck.objects.create(
        record=item, month=START, eligible_to_receive=True
    )
    for period in (MONTH, NEXT):
        report = services.list_special_subsidies(user, month=period)
        assert report["active_count"] == 0 and not report["items"][0]["month_eligible_to_receive"]
        with pytest.raises(HttpError, match="发放月"):
            services.confirm_special_subsidy_monthly_check(
                user, record_id=item.pk, month=period, eligible_to_receive=True
            )
        _, amounts, pending = _ledger_inputs(date.fromisoformat(f"{period}-01"))
        assert person.pk not in amounts and "发放月" in pending[person.pk]
    with pytest.raises(HttpError, match="发放月"):
        _collect(user, MONTH)
    assert not m.PayrollNativeInputs.objects.exists()
    assert not m.PayrollSourceClaim.objects.exists()


@pytest.mark.parametrize("prepared_case", [("TAX", "FUND")], indirect=True)
def test_native_approval_and_insurance_inherit_first_close_after_rollback_and_correction(
    prepared_case, identity, settings, monkeypatch
):
    user, person, _, ev = prepared_case
    grant_operation(identity[1], "payroll.view_subsidy_ledgers")
    ledger = _special(person, START)
    _collect(user, MONTH)
    _social(settings, person, MONTH, ["SYN-PAYMENT:3", "SYN-BACKPAY:2"])
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["fund_not_applicable"] = {
        "source_ref": "SYN-NONCONTRIBUTOR",
        "fee_month": MONTH,
        "person_ids": [person.pk],
    }
    services.set_tax_waiver(
        user,
        month=MONTH,
        person_id=person.pk,
        reason="合成豁免依据",
        authority_ref="SYN-WAIVER",
        active=True,
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        idempotency_key=uuid4(),
    )
    args = prep(user)
    assert not m.PayrollSourceClaim.objects.exists()
    ev["syn-first"] = {"digest": args["digest"]}

    def fail(_):
        raise RuntimeError("合成下游失败")

    with monkeypatch.context() as patch:
        patch.setattr(services.payslips, "open_generation", fail)
        with pytest.raises(RuntimeError, match="合成下游失败"):
            services.close_salary_month(user, **args, approval_ref="syn-first")
    assert not m.PayrollSourceClaim.objects.exists() and not m.PayrollCloseVersion.objects.exists()
    first = services.close_salary_month(user, **args, approval_ref="syn-first")
    assert services.close_salary_month(user, **args, approval_ref="syn-first") == first
    origins = dict(m.PayrollSourceClaim.objects.values_list("detail_key", "first_row__close_id"))
    assert origins == dict.fromkeys(
        ("SYN-APP:3:1", "SYN-PAYMENT:3", "SYN-BACKPAY:2"), first["reference"]
    )
    row = services.locked_salary_snapshot(MONTH)["rows"][0]
    assert Decimal(row["columns"]["AK"]) == 80 and Decimal(row["columns"]["AW"]) == 20
    assert (
        len(row["source_details"]["payment_details"]) == 2 and row["fee_months"]["social"] == NEXT
    )
    assert row["source_details"]["special_details"][0]["payout_month"] == MONTH
    assert (
        row["source_details"]["insurance_digest"]
        == settings.PAYROLL_MONTHLY_SOURCE_RELEASES[MONTH]["insurance"]["sha256"]
    )
    assert row["source_details"]["benefits_digest"] == m.PayrollNativeInputs.objects.get().digest
    ev["syn-reopen"] = {"code": "correction-approved", "digest": args["digest"]}
    services.reopen_salary_month(
        user,
        month=MONTH,
        version=1,
        reason="合成更正",
        approval_ref="syn-reopen",
        expected_revision=services.close_dashboard(user, month=MONTH)["revision"],
        idempotency_key=uuid4(),
    )
    _social(settings, person, MONTH, ["SYN-PAYMENT:3"], ref="REISSUED", version=2)
    assert _lock(user, ev, "syn-second")["reference"] != first["reference"]
    assert Decimal(services.locked_salary_snapshot(MONTH)["rows"][0]["columns"]["AW"]) == 10
    assert (
        dict(m.PayrollSourceClaim.objects.values_list("detail_key", "first_row__close_id"))
        == origins
    )
    assert services.locked_salary_snapshot(MONTH, version=1, current_only=False)["rows"][0] == row

    _cycle(JAN)
    m.PayrollSpecialSubsidyRecord.objects.filter(pk=ledger.pk).update(first_payout_month=JAN)
    with pytest.raises(HttpError, match="认领"):
        _collect(user, NEXT)
    _, amounts, pending = _ledger_inputs(JAN)
    assert person.pk in pending and person.pk not in amounts
    _social(settings, person, NEXT, ["SYN-BACKPAY:2"], ref="NEW-SOURCE", version=9)
    preview = services.monthly_salary_trial(user, month=NEXT)["items"][0]
    assert preview["columns"]["AW"] is None and any("认领" in issue for issue in preview["issues"])
    difference = m.PayrollClosingNotice.Kind.BENEFIT_DIFFERENCE
    assert difference in inspect_month(JAN, reason=difference).reasons
    _social(settings, person, NEXT, ["SYN-BACKPAY:7"], ref="NEW-SOURCE", version=10)
    preview = services.monthly_salary_trial(user, month=NEXT)["items"][0]
    assert Decimal(preview["columns"]["AW"]) == 10
    assert difference not in inspect_month(JAN, reason=difference).reasons


def test_conflicting_confirmed_releases_block_both_previews_before_first_lock(
    prepared_case, settings
):
    user, person, _, _ = prepared_case
    _cycle(JAN)
    _social(settings, person, MONTH, ["SYN-ONE-RECEIPT"])
    _social(settings, person, NEXT, ["SYN-ONE-RECEIPT"], ref="DIFFERENT-FILE")
    for period in (MONTH, NEXT):
        row = services.monthly_salary_trial(user, month=period)["items"][0]
        assert row["columns"]["AW"] is None and any("相邻" in s for s in row["issues"])
    assert not m.PayrollSourceClaim.objects.exists()
    _social(settings, person, NEXT, ["SYN-ANOTHER-RECEIPT"], version=2)
    for period in (MONTH, NEXT):
        row = services.monthly_salary_trial(user, month=period)["items"][0]
        assert Decimal(row["columns"]["AW"]) == 10


def test_published_ak_and_old_native_generation_need_reconcilable_approval_lines(
    prepared_case, settings
):
    user, person, _, _ = prepared_case
    source = {"rows": {str(person.pk): {"AK": "80"}}}
    release(settings, "benefits", source)
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AK"] is None
    source["rows"][str(person.pk)]["special_details"] = [
        {
            "instance_code": "SYN-APP",
            "detail_index": 0,
            "beneficiary_index": 1,
            "kind": "ONE_TIME",
            "payout_month": MONTH,
            "amount": "80.00",
        }
    ]
    release(settings, "benefits", {**source, "version": 10})
    assert (
        Decimal(services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AK"]) == 80
    )
    # 已确认的旧原生版本只有总额，不能借外部发布件补写它的明细。
    m.PayrollNativeInputs.objects.create(
        draft=m.MonthlyPayrollDraft.objects.get(cycle__month=START),
        generation=1,
        actor=user,
        source_ref="SYN-OLD",
        snapshot={"benefits": {str(person.pk): {"AK": "80"}}, "training": {}},
        digest="a" * 64,
    )
    assert services.monthly_salary_trial(user, month=MONTH)["items"][0]["columns"]["AK"] is None
    assert not m.PayrollSourceClaim.objects.exists()


def _calculation(user, month):
    draft = m.MonthlyPayrollDraft.objects.create(cycle=_cycle(month), state="LOCKED")
    return m.PayrollCalculation.objects.create(
        draft=draft, version=1, revision=0, digest="a" * 64, snapshot={}, actor=user
    )


def _archive(calculation, user, person, month, snapshot):
    close = m.PayrollCloseVersion.objects.create(
        draft_id=calculation.draft_id,
        calculation=calculation,
        month=month,
        version=1,
        digest=calculation.digest,
        approval_ref=f"syn-{month}",
        totals={},
        approval_evidence={},
        locked_by=user,
    )
    row = m.PayrollCloseRow.objects.create(
        close=close,
        person=person,
        snapshot=snapshot,
        identity_ciphertext="synthetic",
        key_version="test",
    )
    return close, row


def test_opaque_locked_legacy_cost_blocks_adjacent_fee_even_after_reopen(prepared_case, settings):
    user, person, _, _ = prepared_case
    calc = _calculation(user, JAN)
    _archive(
        calc,
        user,
        person,
        JAN,
        {
            "fee_months": {"social": NEXT},
            "columns": {"AW": "0", "AX": "0", "AY": "0", "AK": "0"},
            "company_borne_social": "0",
            "cost_allocations": [{"employer_social": "30"}],
        },
    )
    m.MonthlyPayrollDraft.objects.filter(pk=calc.draft_id).update(state="CALCULATED")
    _social(settings, person, MONTH, ["SYN-BACKPAY:42"])
    preview = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert preview["columns"]["AW"] is None and any("旧锁账" in s for s in preview["issues"])
    with pytest.raises(HttpError, match="历史依据"):
        prep(user)
    assert not m.PayrollSourceClaim.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("group", ["insurance", "benefits"])
def test_two_months_concurrently_claim_same_original_only_one_transaction_commits(identity, group):
    user, person, _ = identity
    months = (START, JAN)
    calcs = {month: _calculation(user, month) for month in months}
    gate = Barrier(2)

    def acquire(month):
        close_old_connections()
        try:
            with transaction.atomic():
                ds = {"version": 1, "payment_details": [], "special_details": []}
                if group == "insurance":
                    ds["payment_details"] = [
                        {"detail_id": "SYN-ORIGINAL"},
                        {"detail_id": f"SYN-EXTRA-{month}"},
                    ]
                else:
                    ds["special_details"] = [
                        {
                            "kind": "ONE_TIME",
                            "instance_code": "SYN-APP",
                            "detail_index": i,
                            "beneficiary_index": 0,
                        }
                        for i in (0, month.month)
                    ]
                close, row = _archive(
                    calcs[month],
                    user,
                    person,
                    month,
                    {"source_details": ds, "fee_months": {"social": NEXT}},
                )
                gate.wait(timeout=20)
                reserve_source_details(close, [row])
            return month
        except HttpError as exc:
            assert exc.status_code == 409
            return None
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(acquire, months))
    assert results.count(None) == 1
    winner = next(m for m in results if m)
    assert list(m.PayrollCloseVersion.objects.values_list("month", flat=True)) == [winner]
    assert list(m.PayrollSourceClaim.objects.values_list("first_row__close__month", flat=True)) == [
        winner,
        winner,
    ]
