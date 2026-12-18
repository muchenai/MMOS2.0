"""离职正式生效后结束主合同执行的联动规则。"""

from datetime import date
from uuid import uuid4

import pytest
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.historical_contract_schemas import (
    HistoricalContractInput,
    HistoricalContractUpdateInput,
)
from modules.hr.models import (
    EmploymentContract,
    PendingOnboarding,
    Person,
    PersonnelChange,
    Resignation,
)
from modules.hr.use_cases import contract_exit


def _person(**overrides):
    values = {
        "name": "合成离职人员",
        "employment_status": Person.EmploymentStatus.LEFT,
        "employment_type": "FULL_TIME",
    }
    values.update(overrides)
    return Person.objects.create(**values)


def _contract(person, **overrides):
    details = {
        "source": "fadada_direct",
        "person_id": person.pk,
        "state": "archived",
        "signed_at": "2026-11-01T09:00:00+08:00",
        "contract_category": "MAIN",
        "contract_type": "劳动合同",
        "terms": {
            "term_type": "fixed",
            "starts_on": "2026-11-01",
            "ends_on": "2027-10-31",
            "revision": 3,
        },
    }
    details.update(overrides)
    return EmploymentContract.objects.create(details=details)


@pytest.mark.django_db
def test_main_contract_detection_uses_category_then_type_then_onboarding_link():
    assert contract_exit.is_main_contract({"contract_category": "MAIN"}) is True
    assert contract_exit.is_main_contract({"contract_category": "AUXILIARY"}) is False
    assert contract_exit.is_main_contract({"contract_type": "保密协议"}) is False
    # 知识产权、竞业等约定按自身期限继续履行，不随离职终止。
    assert contract_exit.is_main_contract({"contract_type": "知识产权归属协议"}) is False
    assert contract_exit.is_main_contract({"contract_type": "竞业限制协议"}) is False
    assert contract_exit.is_main_contract({"contract_type": "劳动合同"}) is True
    assert contract_exit.is_main_contract({"source": "fadada_direct"}) is True
    assert (
        contract_exit.is_main_contract({"contract_type": "", "source": "historical_manual"}) is None
    )


@pytest.mark.django_db
def test_exit_terminates_only_main_contracts():
    person = _person()
    main = _contract(person)
    auxiliary = _contract(person, contract_category="AUXILIARY", contract_type="保密协议", terms={})

    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=71, reason="离职正式生效"
    )

    main.refresh_from_db()
    auxiliary.refresh_from_db()
    assert result["applied"] == 1
    assert main.details["terms"]["termination_effective_on"] == "2026-11-22"
    assert main.details["terms"]["termination_source"] == "resignation_link"
    assert main.details["terms"]["revision"] == 4
    assert main.details["exit_link"]["change_id"] == 71
    assert main.details["exit_link"]["state"] == "applied"
    assert "termination_effective_on" not in auxiliary.details["terms"]


@pytest.mark.django_db
def test_repeated_exit_link_applies_the_same_fact_once():
    person = _person()
    contract = _contract(person)

    first = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=72, reason="离职正式生效"
    )
    second = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=72, reason="离职正式生效"
    )

    contract.refresh_from_db()
    assert first["applied"] == 1
    assert second["applied"] == 0
    assert second["already_applied"] == 1
    assert contract.details["terms"]["revision"] == 4
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.terminated_by_exit", object_id=contract.pk
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_contract_expiring_before_the_exit_date_keeps_its_own_boundary():
    person = _person()
    contract = _contract(
        person,
        terms={
            "term_type": "fixed",
            "starts_on": "2026-10-01",
            "ends_on": "2026-11-10",
            "revision": 1,
        },
    )

    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=73, reason="离职正式生效"
    )

    contract.refresh_from_db()
    assert result["already_expired"] == 1
    assert "termination_effective_on" not in contract.details["terms"]


@pytest.mark.django_db
def test_renewal_replacement_boundary_is_kept_instead_of_stacking_a_termination():
    person = _person()
    contract = _contract(
        person,
        terms={
            "term_type": "fixed",
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-31",
            "replacement_effective_on": "2026-11-01",
            "revision": 2,
        },
    )

    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=77, reason="离职正式生效"
    )

    contract.refresh_from_db()
    assert result["already_superseded"] == 1
    assert "termination_effective_on" not in contract.details["terms"]


@pytest.mark.django_db
def test_unsigned_contract_records_no_termination():
    person = _person()
    contract = _contract(person, state="launched", signed_at=None)

    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=74, reason="离职正式生效"
    )

    contract.refresh_from_db()
    assert result["unsigned"] == 1
    assert contract.details["state"] == "launched"
    assert "termination_effective_on" not in contract.details.get("terms", {})


@pytest.mark.django_db
def test_unknown_contract_type_is_left_for_review():
    person = _person()
    contract = _contract(
        person, source="historical_manual", contract_category=None, contract_type=""
    )

    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=75, reason="离职正式生效"
    )

    contract.refresh_from_db()
    assert result["unknown"] == 1
    assert "exit_link" not in contract.details


@pytest.mark.django_db
def test_terminated_contract_stops_on_the_exit_date():
    person = _person()
    contract = _contract(person)
    contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=76, reason="离职正式生效"
    )
    contract.refresh_from_db()
    terms = contract.details["terms"]

    assert contract_execution("signed", terms, today=date(2026, 11, 21))["state"] == "in_effect"
    assert contract_execution("signed", terms, today=date(2026, 11, 22))["state"] == "terminated"


@pytest.mark.django_db
@pytest.mark.parametrize("registered_on", ["2026-11-20", "2026-11-22", "2026-12-31"])
def test_exit_keeps_earliest_termination_and_original_evidence(registered_on):
    person = _person()
    contract = _contract(person)
    registration = {
        "termination_effective_on": registered_on,
        "termination_source": "manual",
    }
    contract.details["terms"].update(registration)
    contract.save(update_fields=["details"])
    result = contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=78, reason="离职正式生效"
    )
    contract.refresh_from_db()
    terms = contract.details["terms"]
    assert contract_execution("signed", terms, today=date(2026, 11, 22))["state"] == "terminated"
    if registered_on <= "2026-11-22":
        assert result["already_terminated"] == 1
        assert terms["termination_effective_on"] == registered_on
        assert terms["termination_source"] == "manual"
        assert terms["revision"] == 3
    else:
        assert result["applied"] == 1
        assert terms["termination_effective_on"] == "2026-11-22"
        assert terms["termination_source"] == "resignation_link"
        assert terms["revision"] == 4
        assert contract.details["exit_link"]["previous_termination"] == registration
        assert contract_execution("signed", terms, today=date(2026, 11, 21))["state"] == "in_effect"


@pytest.mark.django_db
@pytest.mark.parametrize("existing", [None, "2026-11-20", "2026-11-22"])
def test_historical_edit_cannot_postpone_an_applied_exit(django_user_model, settings, existing):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-exit")
    person = _person()
    contract = _contract(person, source="hr_historical_material")
    if existing:
        contract.details["terms"]["termination_effective_on"] = existing
        contract.save(update_fields=["details"])
    contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 11, 22), change_id=79, reason="离职正式生效"
    )
    contract.refresh_from_db()
    assert contract.details["historical_revision"] == 1
    payload = HistoricalContractUpdateInput(
        expected_revision=1,
        contract_type="劳动合同",
        contract_number="TEST-EXIT",
        contract_form="",
        affiliation="",
        term_type="fixed",
        starts_on=date(2026, 11, 1),
        ends_on=date(2027, 10, 31),
        signed_at=contract.details["signed_at"],
        termination_effective_on=date(2026, 12, 31),
        reason="补录终止日期",
    )
    with pytest.raises(HttpError, match="离职日期"):
        services.update_historical_contract(actor, contract.pk, payload, None)
    contract.refresh_from_db()
    assert contract.details["terms"]["termination_effective_on"] == (existing or "2026-11-22")


@pytest.mark.django_db
@pytest.mark.parametrize("original", [True, False])
def test_correction_cannot_move_a_recorded_replacement_boundary(
    django_user_model, settings, original
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-replacement")
    contract = _contract(_person(), source="hr_historical_material")
    if original:
        contract.details["terms"]["replacement_effective_on"] = "2026-11-21"
    else:
        contract.details.update(
            replaces_contract_id=contract.pk + 1, replacement_effective_on="2026-11-01"
        )
    contract.save(update_fields=["details"])
    correction = HistoricalContractUpdateInput(
        expected_revision=0,
        contract_type="劳动合同",
        contract_number="REPLACEMENT",
        contract_form="",
        affiliation="",
        term_type="fixed",
        starts_on=date(2026, 11, 21),
        ends_on=date(2027, 10, 31),
        signed_at=contract.details["signed_at"],
        reason="更正开始日",
    )
    with pytest.raises(HttpError, match="替代生效日") as exc:
        services.update_historical_contract(actor, contract.pk, correction, None)
    assert exc.value.status_code == 409
    assert EmploymentContract.objects.get(pk=contract.pk).details == contract.details


@pytest.mark.django_db
@pytest.mark.parametrize("operation", ["add", "correct"])
def test_historical_signed_main_contract_applies_its_first_effective_exit(
    django_user_model, settings, operation
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-after-exit")
    person = _person()
    first = PersonnelChange.objects.create(
        person=person, change_type="RESIGNATION", status="APPLIED"
    )
    Resignation.objects.create(
        person=person, change=first, status="APPLIED", last_working_date=date(2026, 11, 21)
    )
    Resignation.objects.create(
        person=person, status="APPLIED", last_working_date=date(2026, 12, 10)
    )
    payload = HistoricalContractInput(
        person_id=person.pk,
        request_key=uuid4(),
        contract_type="劳动合同",
        contract_number="HIS-1",
        term_type="fixed",
        starts_on=date(2026, 11, 1),
        ends_on=date(2027, 10, 31),
        signed_at="2026-11-01T10:00:00+08:00",
        reason="补录原合同",
    )
    if operation == "add":
        created = services.add_historical_contract(actor, payload, None)
        assert services.add_historical_contract(actor, payload, None) == created
        contract = EmploymentContract.objects.get(pk=created["id"])
    else:
        contract = _contract(
            person,
            source="hr_historical_material",
            state="unknown",
            signed_at=None,
            contract_type="",
            contract_category=None,
        )
        correction = HistoricalContractUpdateInput(
            expected_revision=0, **payload.model_dump(exclude={"request_key", "person_id"})
        )
        services.update_historical_contract(actor, contract.pk, correction, None)
        contract.refresh_from_db()

    terms = contract.details["terms"]
    assert terms["termination_effective_on"] == "2026-11-22"
    assert contract.details["exit_link"]["change_id"] == first.pk
    assert contract.details["historical_revision"] == 1
    assert contract.details["signed_at"] == payload.signed_at.isoformat()
    assert terms["ends_on"] == "2027-10-31"
    assert contract_execution("signed", terms, today=date(2026, 11, 21))["state"] == "in_effect"
    assert contract_execution("signed", terms, today=date(2026, 11, 22))["state"] == "terminated"
    assert (
        BusinessOperation.objects.filter(
            action="employment_contract.terminated_by_exit", object_id=contract.pk
        ).count()
        == 1
    )
    contract_exit.terminate_main_contracts_for_exit(
        person, effective_on=date(2026, 12, 11), change_id=first.pk + 1, reason="复聘后再次离职"
    )
    contract.refresh_from_db()
    assert contract.details["exit_link"]["change_id"] == first.pk
    assert contract.details["historical_revision"] == 1


@pytest.mark.django_db
def test_direct_ledger_correction_checks_exit_using_corrected_period_without_changing_receipt(
    django_user_model, settings
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-direct")
    person = _person()
    Resignation.objects.create(
        person=person, status="APPLIED", last_working_date=date(2026, 11, 21)
    )
    case = PendingOnboarding.objects.create(person=person)
    contract = _contract(
        person,
        onboarding_id=case.pk,
        task_id="signed-original",
        formal_task_completed=True,
        terms={"term_type": "fixed", "starts_on": "2026-11-01", "ends_on": "2026-11-10"},
    )
    case.details = {"direct_contract_id": contract.pk}
    case.save(update_fields=["details"])
    payload = HistoricalContractUpdateInput(
        expected_revision=0,
        contract_type="劳动合同",
        contract_number="HIS-DIRECT",
        contract_form="电子",
        affiliation="",
        term_type="fixed",
        starts_on=date(2026, 11, 1),
        ends_on=date(2027, 10, 31),
        reason="核实原件后更正期限",
    )
    services.update_historical_contract(actor, contract.pk, payload, None)
    contract.refresh_from_db()
    assert contract.details["task_id"] == "signed-original"
    assert contract.details["terms"]["ends_on"] == "2026-11-10"
    assert contract.details["ledger_correction"]["terms"]["ends_on"] == "2027-10-31"
    assert contract.details["terms"]["termination_effective_on"] == "2026-11-22"
    [view] = services.list_historical_contracts(actor, search="", offset=0)["items"]
    assert view["execution"]["state"] == "terminated" and view["revision"] == 1


@pytest.mark.django_db
@pytest.mark.parametrize("case", ["expired", "auxiliary", "unsigned", "rehired", "earlier"])
def test_historical_contract_correction_respects_independent_boundaries(
    django_user_model, settings, case
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-boundaries")
    person = _person(employment_status="EMPLOYED" if case == "rehired" else "LEFT")
    Resignation.objects.create(
        person=person, status="APPLIED", last_working_date=date(2026, 11, 21)
    )
    contract = _contract(
        person,
        source="hr_historical_material",
        state="unknown",
        signed_at=None,
        contract_category=None,
    )
    payload = HistoricalContractUpdateInput(
        expected_revision=0,
        contract_type="保密协议" if case == "auxiliary" else "劳动合同",
        contract_number="TEST-HISTORY",
        contract_form="",
        affiliation="",
        term_type="fixed",
        starts_on=date(2026, 11, 22) if case == "rehired" else date(2026, 11, 1),
        ends_on=date(2026, 11, 21) if case == "expired" else date(2027, 10, 31),
        signed_at=None if case == "unsigned" else "2026-11-01T10:00:00+08:00",
        termination_effective_on=date(2026, 11, 20) if case == "earlier" else None,
        reason="核对历史材料",
    )
    services.update_historical_contract(actor, contract.pk, payload, None)
    contract.refresh_from_db()
    if case == "earlier":
        assert contract.details["terms"]["termination_effective_on"] == "2026-11-20"
        assert contract.details["exit_link"]["effective_on"] == "2026-11-22"
    else:
        assert "termination_effective_on" not in contract.details["terms"]
        assert "exit_link" not in contract.details


@pytest.mark.django_db
def test_late_signature_reapplies_the_effective_resignation():
    person = _person(employment_status=Person.EmploymentStatus.LEFT)
    change = PersonnelChange.objects.create(
        person=person, change_type="RESIGNATION", status="APPLIED"
    )
    Resignation.objects.create(
        person=person,
        change=change,
        status="APPLIED",
        last_working_date=date(2026, 11, 21),
    )
    contract = _contract(person, state="signed")
    contract.details["terms"]["termination_effective_on"] = "2026-12-31"
    contract.save(update_fields=["details"])

    outcome = contract_exit.apply_late_signature_exit(
        contract, person_id=person.pk, reason="离职后收到迟到签署结果"
    )

    contract.refresh_from_db()
    assert outcome == "applied"
    assert contract.details["terms"]["termination_effective_on"] == "2026-11-22"
    assert contract.details["terms"]["termination_source"] == "resignation_link_late_signature"
    assert contract.details["exit_link"]["change_id"] == change.pk
    assert contract.details["exit_link"]["previous_termination"] == {
        "termination_effective_on": "2026-12-31"
    }


@pytest.mark.django_db
def test_late_signature_without_a_resignation_fact_stays_untouched():
    person = _person()
    contract = _contract(person, state="signed")

    assert (
        contract_exit.apply_late_signature_exit(
            contract, person_id=person.pk, reason="离职后收到迟到签署结果"
        )
        is None
    )
    contract.refresh_from_db()
    assert "exit_link" not in contract.details


def test_contract_type_follows_the_employment_type():
    def contract_type(value):
        return contract_exit.contract_type_for_person(Person(employment_type=value))

    assert contract_type("FULL_TIME") == "劳动合同"
    assert contract_type("全职员工") == "劳动合同"
    assert contract_type("STUDENT_INTERN") == "实习生协议"
    assert contract_type("在校实习生") == "实习生协议"
    assert contract_type("FORMER_INTERN") == "兼职劳务合同"
    assert contract_type("往届实习生") == "兼职劳务合同"
    assert contract_type("PART_TIME_LABOR") == "兼职劳务合同"
    assert contract_type("CONTRACTOR") == "劳务协议"
    assert contract_type("REEMPLOYED") == "劳务协议"
    assert contract_type("LABOR_REHIRED") == "劳务协议"
    assert contract_type("INTERN") == ""
    assert contract_type("实习生") == ""
    assert contract_type("") == ""
