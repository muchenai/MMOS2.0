from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation
from tests.test_monthly_salary_batch2 import MONTH, START, _source_fixture, payload
from tests.test_monthly_salary_trial import _attendance, _employee
from tests.test_monthly_salary_trial import identity as identity
from tests.test_payroll_217_gaps_2_3_5 import _confirm, _setup_month_env, _upload
from tests.test_salary_closing import prep, release
from tests.test_salary_closing import prepared_case as prepared_case

from modules.hr import services as hr
from modules.payroll import models as m
from modules.payroll import services
from modules.payroll.tests.test_payslip_files import config
from modules.payroll.tests.test_statutory_import import chengdu, tax_file
from modules.payroll.use_cases.monthly_salary_trial import taxable_wages_for_people
from modules.payroll.use_cases.payroll_identity import save_person_identity

pytestmark = pytest.mark.django_db


def test_profile_outdates_preapproval_bankfile(prepared_case, identity, settings):
    user, p, _, _ = prepared_case
    for code in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(identity[1], "payroll." + code, scope="all")
    settings.PAYROLL_FINAL_EXPORT_CONFIG = {"BANK": config("BANK", "SHEETS")}
    prep(user)
    old = services.payslips.request_export(
        user, month=MONTH, kind="BANK", formal=True, idempotency_key=uuid4()
    )
    services.payslips.render_job(old["id"])
    assert services.payslips.status(user, old["id"], formal=True)["state"] == "READY"
    amount = services.locked_salary_snapshot(MONTH)["rows"][0]["columns"]["AU"]
    profile = m.PayrollPersonProfile.objects.get(person=p)
    services.create_payroll_profile_version(
        user,
        p.pk,
        effective_from=START,
        change_type="MANUAL_ADJUSTMENT",
        expected_version=profile.version,
        p_amount=D("7000"),
        a_amount=D("1000"),
        m_amount=D("500"),
        reason="合成当月调薪",
    )
    row = services.monthly_salary_trial(user, month=MONTH)["items"][0]
    assert D(row["columns"]["AU"]) == D(amount) + 1000
    assert row["columns"]["AV"] is None and row["columns"]["BB"] is None
    assert services.close_dashboard(user, month=MONTH)["state"] != "CALCULATED"
    with pytest.raises(HttpError) as rejected:
        services.payslips.download(user, old["id"], formal=True)
    assert rejected.value.status_code == 409


def setup_person(identity, settings, *, create_default=False):
    user, _, company, cycle = _setup_month_env(identity, settings)
    settings.PAYROLL_STATUTORY_IMPORT_CONFIG = {}
    settings.PAYROLL_CLOSE_CONFIG = {}
    if create_default:
        from modules.hr.models import EmploymentAssignment, Person

        p = Person.objects.create(
            name="合成薪资测试",
            employee_no="MCE-SYN-20261218",
            employment_type="FULL_TIME",
            company=company,
            hire_date=date(2026, 9, 1),
        )
        EmploymentAssignment.objects.create(
            person=p,
            organization=company,
            company=company,
            employment_type="FULL_TIME",
            effective_from=p.hire_date,
        )
        for code in ("view_salary_profiles", "manage_salary_profiles"):
            grant_operation(identity[1], "payroll." + code, scope="all")
        services.create_payroll_profile(
            user,
            person_id=p.pk,
            effective_from=p.hire_date,
            p_amount=D("6000"),
            a_amount=D("1000"),
            m_amount=D("500"),
            salary_line="PROJECT",
        )
        v = m.PayrollProfileVersion.objects.get(profile__person=p)
    else:
        p, v = _employee(company, no="MCE-SYN-20261218")
    _attendance(
        p,
        cycle,
        m=21,
        leave_annual_days=0,
        functional_source="RESIGNED_EXCEL_IMPORT",
        feishu_details_json={"annual_leave_observed": True},
    )
    _source_fixture(settings, p.pk)
    save_person_identity(person_id=p.pk, id_number="PASSSYNTH9", actor=user)
    hr.switch_person_payroll_bank_card(
        p.pk,
        bank_name="合成银行",
        branch_name="合成支行",
        account_number="6222000000000016",
    )
    release(settings, "training", {"rows": {str(p.pk): {"AO": "0.00", "payable_ids": []}}})
    release(
        settings,
        "insurance",
        {
            "rows": {str(p.pk): {"AW": "20", "AX": "5", "AY": "1", "employer_social": "65"}},
            "fee_month": MONTH,
            "mapping_ref": "approved-M",
        },
    )
    services.save_monthly_adjustment(user, p.pk, **payload())
    return user, p, v


def confirm(user, entity, source, **kwargs):
    st = _upload(user, entity_id=entity.pk, source=source, **kwargs)
    assert st["can_confirm"], (
        st["issues"],
        [r.get("issue") for r in st.get("rows", [])],
    )
    assert _confirm(user, st)["status"] == "CONFIRMED"


def fund(person, amt):
    return chengdu(
        month=MONTH,
        name=person.name,
        doc="PASSSYNTH9",
        status="正常",
        amounts=(str(amt), str(amt), str(amt * 2)),
    )


@pytest.mark.parametrize(
    ("template", "tax_class"),
    [("B2", "NON_CONTINUOUS_LABOR"), ("B3", "CONTINUOUS_LABOR")],
)
def test_unresolved_labor_entity(identity, settings, template, tax_class):
    user, p, v = setup_person(identity, settings)
    v.tax_type = tax_class
    v.save(update_fields=["tax_type"])
    for idx in (1, 2):
        m.PayrollEntity.objects.create(code=f"weiming-{idx}", name=f"未明新域合成{idx}")
    wage = taxable_wages_for_people(START, [p.pk])[p.pk]
    source = tax_file(template, rows=[(p.name, str(wage), "77.35")], entity=v.payroll_entity_id)
    stage = _upload(user, entity_id=v.payroll_entity_id, source=source)
    assert not stage["can_confirm"]


@pytest.mark.parametrize("unresolved", ["disabled", "missing", "conflict"])
def test_mid_month_unmatched_latest_contract(identity, settings, unresolved):
    from modules.hr.models import EmploymentContract

    user, p, v = setup_person(identity, settings, create_default=True)
    if unresolved in {"disabled", "conflict"}:
        m.PayrollEntity.objects.create(
            code="SYN-NEW", name="合成乙公司", is_enabled=unresolved == "conflict"
        )
    confirm(user, v.payroll_entity, fund(p, 120))
    confirm(
        user,
        v.payroll_entity,
        tax_file("B1", rows=[(p.name, "PASSSYNTH9", "10.00")], entity=v.payroll_entity_id),
    )
    EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "person_id": p.pk,
            "contract_category": "MAIN",
            "contract_type": "劳动合同",
            "state": "signed",
            "signed_at": "2026-12-10T10:00:00+08:00",
            "signing_company": "合成乙公司",
            "terms": {"starts_on": "2026-12-10"},
        },
    )
    contract = hr.payroll_latest_contract_companies([p.pk], start=START, end=date(2026, 12, 31))[
        p.pk
    ]
    assert contract["company_name"] == "合成乙公司"
    if unresolved == "conflict":
        other = EmploymentContract.objects.get(
            details__person_id=p.pk, details__signing_company="合成乙公司"
        )
        other.pk = None
        other.details["signing_company"] = v.payroll_entity.name
        other.save()
    with pytest.raises(HttpError) as exc:
        prep(user)
        services.materialize_calculated_close(user, month=MONTH)
    assert exc.value.status_code == 409


def register_historical_contract(identity, settings, person, affiliation, starts_on):
    from modules.hr.historical_contract_schemas import HistoricalContractInput

    user, actor, _ = identity
    settings.HR_ONBOARDING_ENABLED = True
    for code in ("hr.view_people", "hr.view_employmentcontract", "hr.add_employmentcontract"):
        grant_operation(actor, code)
    hr.add_historical_contract(
        user,
        HistoricalContractInput(
            person_id=person.pk,
            request_key=uuid4(),
            contract_type="劳动合同",
            affiliation=affiliation,
            signed_at="2025-11-01T10:00:00+08:00",
            starts_on=starts_on,
            reason="已核对纸质主合同",
        ),
        None,
    )


def test_mid_month_historical_affiliation_owns_the_whole_bank_payment(identity, settings):
    user, p, v = setup_person(identity, settings, create_default=True)
    target = m.PayrollEntity.objects.create(code="HISTORICAL", name="合成乙公司")
    confirm(user, v.payroll_entity, fund(p, 120))
    confirm(
        user,
        v.payroll_entity,
        tax_file("B1", rows=[(p.name, "PASSSYNTH9", "10.00")], entity=v.payroll_entity_id),
    )
    register_historical_contract(identity, settings, p, target.name, date(2026, 12, 10))
    prep(user)
    services.materialize_calculated_close(user, month=MONTH)
    row = services.locked_salary_snapshot(MONTH)["rows"][0]
    bank = row["settlement_allocations"]["BANK"]
    assert len(bank) == 1 and bank[0]["entity_id"] == target.pk
    assert bank[0]["columns"]["BB"] == row["columns"]["BB"]
    assert row["settlement_allocations"]["TAX"][0]["entity_id"] == v.payroll_entity_id


@pytest.mark.parametrize("matching_name", [True, False])
def test_historical_contract_affiliation_requires_exact_payroll_entity(
    identity, settings, matching_name
):
    from modules.hr.models import EmploymentAssignment, Person

    user, actor, company = identity
    for code in ("payroll.view_salary_profiles", "payroll.manage_salary_profiles"):
        grant_operation(actor, code)
    m.PayrollEntity.objects.create(code="FIRST", name="合成甲公司")
    target = m.PayrollEntity.objects.create(code="HISTORICAL", name="合成乙公司")
    p = Person.objects.create(
        name="合成补录",
        employee_no="MCE-SYN-HIST",
        employment_type="FULL_TIME",
        company=company,
        hire_date=START,
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        employment_type="FULL_TIME",
        effective_from=START,
    )
    affiliation = target.name if matching_name else "合成乙"
    register_historical_contract(identity, settings, p, affiliation, START)
    values = dict(person_id=p.pk, effective_from=START, p_amount=D("6000"), salary_line="PROJECT")
    if not matching_name:
        with pytest.raises(HttpError) as exc:
            services.create_payroll_profile(user, **values)
        assert exc.value.status_code == 422
        assert not m.PayrollPersonProfile.objects.filter(person=p).exists()
        return
    services.create_payroll_profile(user, **values)
    assert m.PayrollPersonProfile.objects.get(person=p).payroll_entity_id == target.pk


@pytest.mark.parametrize("source", ["matched", "ambiguous", "blank"])
def test_profile_default_follows_current_signed_contract(identity, source):
    from modules.hr.models import EmploymentAssignment, EmploymentContract, Person

    user, actor, company = identity
    for code in ("view_salary_profiles", "manage_salary_profiles"):
        grant_operation(actor, "payroll." + code, scope="all")
    new = m.PayrollEntity.objects.create(code="SIGNED-NEW", name="合成乙公司")
    p = Person.objects.create(
        name="合成绩酬",
        employee_no="MCE-SYN-TA-001",
        employment_type="FULL_TIME",
        company=company,
        hire_date=START,
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        employment_type="FULL_TIME",
        effective_from=START,
    )
    details = {
        "person_id": p.pk,
        "contract_category": "MAIN",
        "contract_type": "劳动合同",
        "state": "signed",
        "signed_at": "2026-12-01T10:00:00+08:00",
        "signing_company": new.name if source != "blank" else "",
        "terms": {"starts_on": "2026-12-01"},
    }
    EmploymentContract.objects.create(status="ACTIVE", details=details)
    if source == "ambiguous":
        EmploymentContract.objects.create(
            status="ACTIVE", details={**details, "signing_company": "合成甲公司"}
        )
    values = dict(person_id=p.pk, effective_from=START, p_amount=D("6000"), salary_line="PROJECT")
    if source != "matched":
        with pytest.raises(HttpError) as exc:
            services.create_payroll_profile(user, **values)
        assert exc.value.status_code == 422
        assert not m.PayrollPersonProfile.objects.filter(person=p).exists()
        values["payroll_entity_id"] = new.pk
    services.create_payroll_profile(user, **values)
    profile = m.PayrollPersonProfile.objects.get(person=p)
    assert profile.payroll_entity_id == new.pk


def test_unresolved_pm_guarantee_not_finalized(identity, settings):
    from modules.hr.models import EmploymentAssignment, Person

    user, actor, company, _ = _setup_month_env(identity, settings)
    for code in (
        "view_salary_profiles",
        "manage_salary_profiles",
        "view_commission_ledgers",
        "manage_commission_ledgers",
    ):
        grant_operation(actor, "payroll." + code, scope="all")
    owner = m.PayrollEntity.objects.create(code="SYNTH-GUARANTEE", name="合成保底主体")
    p = Person.objects.create(
        name="合成经理",
        employee_no="MCE-SYN-TA-002",
        employment_type="FULL_TIME",
        company=company,
        hire_date=START,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=p,
        organization=company,
        company=company,
        employment_type="FULL_TIME",
        effective_from=START,
    )
    base = dict(
        effective_from=START,
        payroll_entity_id=owner.pk,
        p_amount=D("6000"),
        salary_line="PROJECT",
        pm_guaranteed_until=date(2026, 12, 31),
    )
    services.create_payroll_profile(
        user, person_id=p.pk, pm_guaranteed_performance=D("5000"), **base
    )
    profile = m.PayrollPersonProfile.objects.get(person=p)
    services.create_payroll_profile_version(
        user,
        p.pk,
        change_type="MANUAL_ADJUSTMENT",
        expected_version=profile.version,
        pm_guaranteed_performance=D("2000"),
        **base,
    )
    assert (
        m.PayrollProfileVersion.objects.filter(profile=profile, status="CONFLICT_PENDING").count()
        == 2
    )
    assert not m.PayrollProfileVersion.objects.filter(profile=profile, status="EFFECTIVE").exists()
    with pytest.raises(HttpError) as exc:
        services.calculate_commissions_for_month(user, month=MONTH)
    assert exc.value.status_code == 409
    results = m.PayrollCommissionFinalResult.objects.filter(person=p, month=START)
    assert not results.exists()
    profile.refresh_from_db()
    services.resolve_same_day_conflict(
        user,
        p.pk,
        conflict_date=START,
        ordered_version_ids=list(
            m.PayrollProfileVersion.objects.filter(profile=profile)
            .order_by("version_no")
            .values_list("pk", flat=True)
        ),
        expected_version=profile.version,
        reason="按核定更新顺序生效",
    )
    services.calculate_commissions_for_month(user, month=MONTH)
    assert results.get().final_commission == D("2000")
