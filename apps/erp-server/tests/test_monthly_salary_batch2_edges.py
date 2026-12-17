from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import BASE, MONTH, _source_fixture, payload, submit
from tests.test_monthly_salary_trial import _attendance, _cycle, _employee, _grant

from modules.hr.models import Person
from modules.payroll import services
from modules.payroll.models import (
    MonthlyPayrollDraft,
    MonthlySalaryAdjustment,
    PayrollSensitiveAuditLog,
)
from modules.payroll.use_cases.monthly_salary_inputs import SourceInputs, finish_trial_columns
from modules.payroll.use_cases.monthly_salary_trial import COLUMNS

pytest_plugins = ["tests.test_monthly_salary_trial"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_and_competing_new_versions(identity):
    user, actor, company = identity
    _grant(identity)
    grant_operation(actor, "payroll.manage_monthly_salary_adjustments")
    p, _ = _employee(company)
    _attendance(p, _cycle())

    def run_pair(bodies):
        barrier = Barrier(2)

        def work(body):
            close_old_connections()
            try:
                acting = get_user_model().objects.get(pk=user.pk)
                barrier.wait(10)
                return services.save_monthly_adjustment(acting, p.pk, **body)["version"]
            except HttpError as exc:
                return exc.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(work, bodies))

    common = payload()
    assert run_pair([common, common]) == [1, 1]
    assert run_pair([payload(expected_version=1), payload(expected_version=1)]) == [2, 409]
    assert (
        MonthlySalaryAdjustment.objects.count() == 2
        and MonthlyPayrollDraft.objects.get().revision == 2
    )
    assert (
        PayrollSensitiveAuditLog.objects.filter(action="payroll.monthly_adjustment.revised").count()
        == 2
    )


@pytest.mark.django_db
def test_authoritative_records_without_attendance_are_not_dropped(identity, client, settings):
    _grant(identity)
    grant_operation(identity[1], "payroll.manage_monthly_salary_adjustments")
    _cycle()
    p = Person.objects.create(name="仅来源有记录", employee_no="MCE-EXTRA", company=identity[2])
    _source_fixture(settings, p.pk)
    response = client.get(f"{BASE}/monthly-trial", {"month": MONTH})
    assert response.status_code == 200
    items = response.json()["items"]
    assert [r["person_id"] for r in items] == [p.pk]
    assert items[0]["columns"]["AO"] == "0" and items[0]["columns"]["AA"] is None
    assert submit(client, f"{BASE}/monthly-trial/adjustments/{p.pk}", payload()).status_code == 200
    orphan = p.pk + 99999
    _source_fixture(settings, orphan)
    report = client.get(f"{BASE}/monthly-trial/reconciliation", {"month": MONTH}).json()
    assert (
        report["state"] == "INCOMPLETE"
        and report["company"]["people"] == 2
        and report["company"]["totals"] is None
    )
    assert any("未匹配到人员档案" in n for n in report["notes"])


@pytest.mark.parametrize(
    ("after_au", "accepted"), [("100", True), ("99.99", False), ("100.01", False)]
)
def test_posted_labor_tax_is_not_reused_with_a_different_wage(after_au, accepted):
    vals = dict.fromkeys(COLUMNS, "0.00")
    vals.update(AA=after_au, AU=None, BA=None, BB=None)
    issues = []
    missing = finish_trial_columns(
        vals,
        SourceInputs(),
        None,
        {"AV": Decimal("9.00")},
        issues,
        eligible_period=True,
        labor_wages={Decimal("100.00")},
    )
    assert Decimal(vals["AU"]) == Decimal(after_au)
    if accepted:
        assert vals["BB"] == "91.00" and vals["AV"] == "9.00"
    else:
        assert (
            vals["AV"] is None
            and vals["BA"] is None
            and vals["BB"] is None
            and "AV" in missing
            and issues
        )
