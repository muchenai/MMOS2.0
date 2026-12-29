"""薪资核准例外与一期原生交接：无发生不得和缺少凭据混为一谈。"""

from decimal import Decimal
from uuid import uuid4

import pytest
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START
from tests.test_salary_closing import prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.payroll import models as m
from modules.payroll import services

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


def test_collect_records_first_phase_referral_and_real_training(prepared_case, identity):
    actor, p, pay, _ = prepared_case
    grant_operation(identity[1], "payroll.view_subsidy_ledgers")
    m.PayrollReferralBonusRecord.objects.create(
        person=p, payout_month=START, amount="123.45", dedup_key="simulated-123"
    )
    args = dict(
        month=MONTH,
        expected_revision=services.close_dashboard(actor, month=MONTH)["revision"],
        source_ref="ledger-crosscheck",
        training_payable_ids=[pay.pk],
        attest_complete=True,
        idempotency_key=uuid4(),
    )
    result = services.collect_native_inputs(actor, **args)
    assert services.collect_native_inputs(actor, **args) == result
    item = services.monthly_salary_trial(actor, month=MONTH)["items"][0]
    assert item["columns"]["AJ"] == "123.45" and Decimal(item["columns"]["AO"]) == 160
    assert item["source_refs"]["benefits"].startswith("erp-subsidies:")
    assert m.PayrollNativeInputs.objects.count() == 1
    pay.refresh_from_db()
    assert pay.downstream_locked_at is None
    assert not m.PayrollApprovedCost.objects.exists()


@pytest.mark.parametrize("prepared_case", [("TAX", "FUND")], indirect=True)
def test_missing_is_unknown_unless_explicit_finance_decisions(prepared_case, settings):
    actor, p, _, ev = prepared_case
    item = services.monthly_salary_trial(actor, month=MONTH)["items"][0]
    assert item["columns"]["AV"] is None and item["columns"]["AZ"] is None
    cfg = settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]
    cfg["fund_not_applicable"] = {
        "fee_month": "2027-01",
        "source_ref": "explicit-nonparticipant-test",
        "person_ids": [p.pk],
    }
    args = dict(
        month=MONTH,
        person_id=p.pk,
        reason="合成核定",
        authority_ref="test-waiver",
        idempotency_key=uuid4(),
        active=True,
        expected_revision=services.close_dashboard(actor, month=MONTH)["revision"],
    )
    services.set_tax_waiver(actor, **args)
    prepared = prep(actor)
    ev["waived"] = {"digest": prepared["digest"]}
    services.close_salary_month(actor, **prepared, approval_ref="waived")
    row = services.locked_salary_snapshot(MONTH)["rows"][0]
    assert row["columns"]["AV"] == row["columns"]["AZ"] == "0.00"
    assert (
        row["columns"]["BB"] == "7769.45"
        and row["fee_months"]["fund"] == "2027-01"
        and "tax" not in row["fee_months"]
    )
    assert (
        row["cost_allocations"][0]["employer_fund"] == "0.00" and "tax_waiver" in row["source_refs"]
    )


def test_noncontributor_decision_cannot_override_payment_or_wrong_fee_month(
    prepared_case, settings
):
    actor, p, _, _ = prepared_case
    rule = {"fee_month": MONTH, "source_ref": "simulated-not-contributing", "person_ids": [p.pk]}
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["fund_not_applicable"] = rule
    item = services.monthly_salary_trial(actor, month=MONTH)["items"][0]
    assert "AZ" in item["missing_columns"] and item["columns"]["BB"] is None
    with pytest.raises(HttpError, match="算薪资料不完整.*缺少公积金"):
        prep(actor)
    rule["fee_month"] = "2026-11"
    with pytest.raises(HttpError, match="非缴存"):
        prep(actor)


def test_zero_cash_and_confirmed_previous_month_exit_move_all_social_without_deduction_order(
    prepared_case,
):
    from datetime import UTC, date, datetime

    from modules.hr import services as hr
    from modules.hr.models import PersonnelChange, Resignation
    from modules.payroll.use_cases.close_exceptions import apply_exceptions, exceptions_context
    from modules.payroll.use_cases.monthly_salary_trial import COLUMNS

    _, person, _, _ = prepared_case
    person.employment_status = "LEFT"
    person.save(update_fields=["employment_status"])
    stamp = datetime(
        2026, 11, 30, 16, tzinfo=UTC
    )  # 上海 12 月 1 日零点，最后工作日是 11 月 30 日。
    event = PersonnelChange.objects.create(
        person=person,
        change_type="RESIGNATION",
        effective_at=stamp,
        applied_at=stamp,
        status="APPLIED",
    )
    Resignation.objects.create(
        person=person, change=event, last_working_date=date(2026, 11, 30), status="APPLIED"
    )
    assert hr.payroll_confirmed_exits([person.pk]) == {person.pk: date(2026, 11, 30)}
    columns = dict.fromkeys(COLUMNS, "0.00")
    columns.update(AW="20.00", AX="5.00", AY="1.00", BB=None)
    row = {
        "columns": columns,
        "person_id": person.pk,
        "source_refs": {"social_fee_month": MONTH},
        "missing_columns": [],
        "issues": [],
    }
    apply_exceptions(
        row, {}, exceptions_context(m.PayrollAttendanceCycle.objects.get(), [person.pk])
    )
    assert columns["BB"] == "0.00" and row["company_borne_social"] == "26.00"
