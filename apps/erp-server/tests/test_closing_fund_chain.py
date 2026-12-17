"""同一个合成工资月把正常及补缴回执、单位成本、正式工资和导出底表联在一起。"""

from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from ninja.errors import HttpError
from openpyxl import load_workbook
from tests.granular_helpers import grant_operation
from tests.test_salary_closing import MONTH, START, prep
from tests.test_salary_closing import prepared_case as prepared_case

from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests import test_statutory_batches as statutory
from modules.payroll.tests.test_benefit_coverage import DAY, generate, set_fund, success, write
from modules.payroll.tests.test_statutory_import import chengdu
from modules.payroll.use_cases import coverage_tasks, funding_estimates
from modules.payroll.use_cases.close_notice_preflight import Kind, inspect_month
from modules.payroll.use_cases.payslip_settlement import settlement_file

pytest_plugins = ["tests.test_monthly_salary_trial"]
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("prepared_case", [("FUND", "TAX")], indirect=True)
def test_receipted_backpay_to_forecast_salary_cost_and_tax_sheet(
    prepared_case, identity, settings, monkeypatch
):
    actor, p, _, ev = prepared_case
    ent = m.PayrollPersonProfile.objects.get(person=p).payroll_entity
    p.hire_date = START
    p.employment_status = "EMPLOYED"
    p.save(update_fields=["hire_date", "employment_status"])
    for perm in (
        "view_housing_fund",
        "manage_housing_fund",
        "manage_statutory_imports",
        "confirm_statutory_imports",
        "view_funding_estimates",
        "generate_funding_estimates",
    ):
        grant_operation(identity[1], "payroll." + perm)
    monkeypatch.setattr(coverage_tasks, "current_day", lambda: DAY)
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {
        "months": {
            MONTH: {
                "FUND": {
                    "version": "sim1",
                    "source_ref": "synthetic-approval",
                    "source_entities": {f"payroll:{ent.pk}": ent.pk},
                    "variance_amount": "10.00",
                }
            }
        }
    }
    generate(actor, "FUND")
    profile = m.CoverageProfile.objects.get(kind="FUND", person=p)
    set_fund(actor, profile)
    success(actor, "FUND", profile.tasks.get())
    profile.refresh_from_db()
    req = write(
        actor,
        "FUND",
        "request",
        profile_id=profile.pk,
        expected_version=profile.version,
        action="BACKPAY",
        event_on=DAY,
        fee_month=MONTH,
        reason="合成补缴回执",
    )
    success(actor, "FUND", m.CoverageTask.objects.get(pk=req["object_id"]))
    files = [
        chengdu(doc="PASS001234", name=p.name, amounts=a)
        for a in [("7.00", "5.00", "12.00"), ("3.00", "2.00", "5.00")]
    ]
    cfg = statutory.configure(settings, ent, files, kind="FUND", members=[])
    cfg["periods"][0]["fund_types"] = {
        sha256(f.content).hexdigest(): k for f, k in zip(files, ["NORMAL", "BACKPAY"], strict=True)
    }
    data = (actor, m.PayrollAttendanceCycle.objects.get(), ent)
    services.set_tax_waiver(
        actor,
        month=MONTH,
        person_id=p.pk,
        expected_revision=services.close_dashboard(actor, month=MONTH)["revision"],
        reason="合成公积金关账用例已核个税豁免",
        authority_ref="synthetic-fund-test-waiver",
        active=True,
        idempotency_key=uuid4(),
    )
    settings.PAYROLL_FORECAST_CONFIG = {"employer_fund": True}
    staged = statutory.stage(data, files[1])
    assert staged["can_confirm"], staged["issues"]
    statutory.confirm(actor, staged)
    trial = services.monthly_salary_trial(actor, month=MONTH)["items"][0]
    assert trial["columns"]["AZ"] is None and trial["columns"]["BB"] is None
    assert Kind.BENEFIT_DIFFERENCE in inspect_month(START, reason=Kind.BENEFIT_DIFFERENCE).reasons
    partial = services.funding.generate(actor, month=MONTH, idempotency_key=uuid4())
    group = services.funding.detail(actor, estimate_id=partial["id"])["groups"][0]
    assert "AZ" not in group["components"] and group["extras"]["employer_fund"] is None
    assert group["withheld"] is group["net"] is None
    assert group["pending"]["本期公积金实缴未齐，个人与单位合计待核"] == 1
    assert "公积金：本期已确认" not in group["sources"]
    with monkeypatch.context() as baseline:
        prior_row = {
            "person_id": p.pk,
            "employee_no": p.employee_no,
            "entity_id": ent.pk,
            "entity_name": ent.name,
            "columns": {"AZ": "15.00", "BB": "950.00"},
        }
        prior = {"id": 37, "version": 3, "rows": [prior_row]}
        baseline.setattr(
            funding_estimates, "current_locked", lambda month: prior if month < START else None
        )
        estimated = services.funding.generate(actor, month=MONTH, idempotency_key=uuid4())
        group = services.funding.detail(actor, estimate_id=estimated["id"])["groups"][0]
        assert group["components"]["AZ"] == "15.00" and group["extras"]["employer_fund"] is None
        assert group["sources"]["公积金：上月同人锁账 V3"] == 1
        assert group["pending"]["本期公积金实缴未齐，个人与单位合计待核"] == 1
    with pytest.raises(HttpError, match="缺项"):
        prep(actor)
    assert not m.PayrollCalculation.objects.exists()

    staged = statutory.stage(data, files[0], key="stage-normal")
    assert staged["can_confirm"], staged["issues"]
    statutory.confirm(actor, staged, key="confirm-normal")
    assert (
        Kind.BENEFIT_DIFFERENCE not in inspect_month(START, reason=Kind.BENEFIT_DIFFERENCE).reasons
    )
    forecast = services.funding.generate(actor, month=MONTH, idempotency_key=uuid4())
    company = services.funding.detail(actor, estimate_id=forecast["id"])["groups"][0]
    assert company["components"]["AZ"] == "7.00" and company["extras"]["employer_fund"] == "10.00"
    args = prep(actor)
    ev["fund-combined"] = {"digest": args["digest"]}
    closed = services.close_salary_month(actor, **args, approval_ref="fund-combined")
    snap = services.locked_salary_snapshot(MONTH)
    row = snap["rows"][0]
    assert row["columns"]["AZ"] == "7.00" and row["cost_allocations"][0]["employer_fund"] == "10.00"
    assert services.approved_pay_facts([p.pk], [START])["monthly"][p.pk, START] == Decimal(
        "7882.95"
    )
    columns = ["document_number", "AU", "AV", "AW", "AX", "AY", "AZ", "fund_fee_month"]
    conf = {
        "approval_ref": "fixture-only",
        "layout": "SHEETS",
        "fields": [{"key": code, "title": code} for code in columns],
    }
    _, data = settlement_file(
        snap, "TAX", conf, services.locked_export_identities(actor, closed["reference"], [p.pk])
    )
    workbook = load_workbook(BytesIO(data))
    values = list(workbook.active.values)
    assert values[1][0] == "PASS001234" and values[1][-2:] == (7, MONTH)


@pytest.mark.parametrize("prepared_case", [("FUND", "TAX")], indirect=True)
def test_mispointed_noncontributor_fee_month_cannot_bypass_m_plus_1_fund_requirement(
    prepared_case, identity, settings, monkeypatch
):
    actor, p, _, _ = prepared_case
    ent = m.PayrollPersonProfile.objects.get(person=p).payroll_entity
    p.hire_date = START
    p.employment_status = "EMPLOYED"
    p.save(update_fields=["hire_date", "employment_status"])
    for perm in (
        "view_housing_fund",
        "manage_housing_fund",
        "manage_statutory_imports",
        "confirm_statutory_imports",
        "view_funding_estimates",
        "generate_funding_estimates",
    ):
        grant_operation(identity[1], "payroll." + perm)
    from modules.payroll.use_cases import coverage_notices, coverage_read

    next_fee = "2027-01"
    next_day = START.replace(year=2027, month=1, day=5)
    for mod in (coverage_tasks, coverage_read, coverage_notices):
        monkeypatch.setattr(mod, "current_day", lambda: next_day)
    settings.PAYROLL_BENEFIT_COVERAGE_CONFIG = {
        "months": {
            next_fee: {
                "FUND": {
                    "version": "sim-m1",
                    "source_ref": "synthetic-m1-approval",
                    "source_entities": {f"payroll:{ent.pk}": ent.pk},
                    "variance_amount": "10.00",
                }
            }
        }
    }
    generate(actor, "FUND")
    profile = m.CoverageProfile.objects.get(kind="FUND", person=p)
    set_fund(actor, profile)
    success(actor, "FUND", profile.tasks.get())
    # 未映射主体且 0 行过账时：预检仍须识别 M+1 回执缺口，备资不得沿用上月 0.00 判就绪。
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {}
    assert Kind.BENEFIT_DIFFERENCE in inspect_month(START, reason=Kind.BENEFIT_DIFFERENCE).reasons
    with monkeypatch.context() as baseline:
        prior_zero = {
            "id": 36,
            "version": 1,
            "rows": [
                {
                    "person_id": p.pk,
                    "employee_no": p.employee_no,
                    "entity_id": ent.pk,
                    "entity_name": ent.name,
                    "columns": {
                        "AV": "0.00",
                        "AW": "20.00",
                        "AX": "5.00",
                        "AY": "1.00",
                        "AZ": "0.00",
                        "BB": "950.00",
                    },
                }
            ],
        }
        baseline.setattr(
            funding_estimates, "current_locked", lambda month: prior_zero if month < START else None
        )
        est_zero = services.funding.generate(actor, month=MONTH, idempotency_key=uuid4())
        grp_zero = services.funding.detail(actor, estimate_id=est_zero["id"])["groups"][0]
        assert grp_zero["ready_people"] == 0 and grp_zero["net"] is None
        assert "AZ" not in grp_zero["components"]
        assert grp_zero["pending"]["本期公积金实缴未齐，个人与单位合计待核"] == 1
    file_normal = chengdu(doc="PASS001234", name=p.name, amounts=("5.00", "5.00", "10.00"))
    statutory.configure(settings, ent, [file_normal], kind="FUND", fee=next_fee, members=[])
    services.set_tax_waiver(
        actor,
        month=MONTH,
        person_id=p.pk,
        expected_revision=services.close_dashboard(actor, month=MONTH)["revision"],
        reason="合成 M+1 公积金非缴存绕过测试豁免",
        authority_ref="synthetic-fund-m1-waiver",
        active=True,
        idempotency_key=uuid4(),
    )
    # 误把非缴存声明指向费款月 M（2026-12），不能跳过映射到本月工资的 M+1（2027-01）在缴事实。
    settings.PAYROLL_CLOSE_CONFIG["periods"][MONTH]["fund_not_applicable"] = {
        "fee_month": MONTH,
        "source_ref": "mispointed-noncontributor-m",
        "person_ids": [p.pk],
    }
    assert Kind.BENEFIT_DIFFERENCE in inspect_month(START, reason=Kind.BENEFIT_DIFFERENCE).reasons
    trial = services.monthly_salary_trial(actor, month=MONTH)["items"][0]
    assert trial["columns"]["AZ"] is None and "AZ" in trial["missing_columns"]
    assert any("公积金非缴存核准" in msg for msg in trial["issues"])
    est = services.funding.generate(actor, month=MONTH, idempotency_key=uuid4())
    group = services.funding.detail(actor, estimate_id=est["id"])["groups"][0]
    assert group["pending"]["公积金非缴存声明与当期权威事实冲突"] == 1
    assert "财务已核本月不适用公积金" not in group["sources"]
    with pytest.raises(HttpError, match="缺项"):
        prep(actor)
