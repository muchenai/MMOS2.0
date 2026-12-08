from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from django.db import close_old_connections
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import ContractRenewal, EmploymentContract, PendingOnboarding, Person
from modules.hr.tests.test_contract_renewals import _actor, _renewal
from modules.hr.use_cases import renewal_discovery, renewal_signing_basis
from modules.hr.use_cases.renewal_policy import renewal_period
from modules.iam.models import FeishuIdentity

TEST_SALARY = {
    "amount": "182.73",
    "unit": "元/天",
    "source_record_id": "test-salary",
    "mapping_digest": "test-mapping",
}
TEST_SALARY_BASIS = renewal_signing_basis.salary_basis_digest(TEST_SALARY)

DAY = date(2026, 11, 15)
NOW = datetime(2026, 11, 15, 9, tzinfo=renewal_discovery.BJ)


@pytest.fixture
def discovery_setup(settings, monkeypatch):
    settings.HR_CONTRACT_RENEWALS_ENABLED = True
    monkeypatch.setattr(renewal_signing_basis, "current_salary", lambda person: dict(TEST_SALARY))
    monkeypatch.setattr(renewal_discovery.timezone, "now", lambda: NOW)
    actor, person = _actor(settings, suffix="renewal-discovery")
    grant_operation(person, "hr.change_employmentcontract")
    person.employment_status = "EMPLOYED"
    person.employment_type = "在校实习生"
    person.save(update_fields=["employment_status", "employment_type"])

    def contract(owner=None, ends_on=DAY + timedelta(days=30), **overrides):
        owner = owner or person
        return EmploymentContract.objects.create(
            details={
                "source": "hr_historical_material",
                "person_id": owner.pk,
                "contract_type": "实习生协议",
                "contract_category": "MAIN",
                "contract_number": f"DISCOVERY-{owner.pk}",
                "signed_at": "2026-01-01T10:00:00+08:00",
                "terms": {
                    "term_type": "fixed",
                    "starts_on": "2026-01-01",
                    "ends_on": ends_on.isoformat() if ends_on else None,
                },
                **overrides,
            }
        )

    return SimpleNamespace(actor=actor, person=person, contract=contract)


@pytest.mark.parametrize(
    "original_end,expected_start,expected_end",
    [
        (date(2026, 12, 15), date(2026, 12, 16), date(2027, 3, 15)),
        (date(2026, 11, 29), date(2026, 11, 30), date(2027, 2, 27)),
        (date(2027, 11, 29), date(2027, 11, 30), date(2028, 2, 28)),
        (date(2028, 2, 28), date(2028, 2, 29), date(2028, 5, 28)),
        (date(2026, 12, 31), date(2027, 1, 1), date(2027, 3, 31)),
    ],
)
def test_renewal_period_uses_edate_calendar_months(original_end, expected_start, expected_end):
    assert renewal_period(original_end) == (expected_start, expected_end)


@pytest.mark.django_db
@pytest.mark.parametrize("days,created", [(31, 0), (30, 1), (12, 1), (0, 1), (-1, 1)])
def test_discovery_covers_threshold_today_and_overdue(discovery_setup, days, created):
    f = discovery_setup
    contract = f.contract(ends_on=DAY + timedelta(days=days))
    result = services.scan_contract_renewals(now=NOW)
    assert result["failed"] == 0
    assert result["created"] == created
    assert ContractRenewal.objects.count() == created
    if created:
        row = ContractRenewal.objects.get()
        assert row.discovery_key == f"contract:{contract.pk}"
        assert row.details["stage"] == "待员工确认"
        assert row.details["original_contract"]["id"] == contract.pk


@pytest.mark.django_db
@pytest.mark.parametrize(
    "kind,stage,contract_type",
    [
        ("在校实习生", "待员工确认", "实习生协议"),
        ("STUDENT_INTERN", "待员工确认", "实习生协议"),
        ("往届实习生", "待员工确认", "兼职劳务合同"),
        ("FORMER_INTERN", "待员工确认", "兼职劳务合同"),
        ("FULL_TIME", "待人事办理", "劳动合同"),
        ("INTERN", "待人事核对", None),
        ("", "待人事核对", None),
    ],
)
def test_discovery_uses_confirmed_employee_type(discovery_setup, kind, stage, contract_type):
    f = discovery_setup
    Person.objects.filter(pk=f.person.pk).update(employment_type=kind)
    f.contract()
    result = services.scan_contract_renewals(now=NOW)
    assert result["failed"] == 0
    row = ContractRenewal.objects.get()
    assert row.details["stage"] == stage
    assert row.details["renewal_type"] == contract_type
    if kind == "FULL_TIME":
        assert row.details["renewal_starts_on"] is None
        assert row.details["renewal_ends_on"] is None
    page = services.contract_renewals_page(f.actor, employee_type="INTERN")
    if kind in {"在校实习生", "STUDENT_INTERN", "往届实习生", "FORMER_INTERN"}:
        assert page["count"] == 1
        assert page["items"][0]["id"] == row.pk
    elif not kind:
        assert page["count"] == 0
        assert page["review_count"] == 1
        assert page["review_items"][0]["id"] == row.pk


@pytest.mark.django_db
def test_legacy_contract_fields_and_string_person_id_are_supported(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    contract.details = {
        "personId": str(f.person.pk),
        "contract_type": "劳务合同",
        "signing_status": "signed",
        "term_type": "fixed",
        "starts_on": "2026-01-01",
        "ends_on": "2026-12-15",
    }
    contract.save(update_fields=["details"])
    assert services.scan_contract_renewals(now=NOW)["created"] == 1
    row = ContractRenewal.objects.get()
    assert row.details["original_contract_id"] == contract.pk
    assert row.details["renewal_ends_on"] == "2027-03-15"


@pytest.mark.django_db
def test_repeated_scan_keeps_same_record_version_and_one_audit(discovery_setup):
    f = discovery_setup
    f.contract()
    assert services.scan_contract_renewals(now=NOW)["created"] == 1
    first = ContractRenewal.objects.get()
    result = services.scan_contract_renewals(now=NOW + timedelta(hours=5))
    assert result["existing"] == 1 and result["updated"] == 0
    first.refresh_from_db()
    assert first.details["record_version"] == 1
    assert first.details["initial_reminder_at"] == "2026-11-15T10:00:00+08:00"
    assert ContractRenewal.objects.count() == 1
    assert (
        BusinessOperation.objects.filter(action="contract_renewal.discovery_created").count() == 1
    )


@pytest.mark.django_db
def test_existing_confirmation_and_completed_round_are_preserved(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    original = {
        "id": contract.pk,
        "number": contract.details["contract_number"],
        "starts_on": "2026-01-01",
        "ends_on": "2026-12-15",
    }
    record = _renewal(
        f.person,
        original_contract=original,
        stage="待PM确认",
        employee_decision="同意续签",
        round_no=3,
    )
    assert services.scan_contract_renewals(now=NOW)["updated"] == 1
    record.refresh_from_db()
    assert record.details["stage"] == "待PM确认"
    assert record.details["employee_decision"] == "同意续签"
    assert record.details["round_no"] == 3
    assert record.details["discovery"]["state"] == "eligible"
    record.details = {**record.details, "stage": "已完成", "new_contract_id": 900}
    record.save(update_fields=["details"])
    assert services.scan_contract_renewals(now=NOW)["created"] == 0
    record.refresh_from_db()
    assert record.details["new_contract_id"] == 900
    assert record.details["stage"] == "已完成"
    assert ContractRenewal.objects.count() == 1


@pytest.mark.django_db
def test_missing_end_is_repaired_into_same_workflow(discovery_setup):
    f = discovery_setup
    contract = f.contract(ends_on=None)
    assert services.scan_contract_renewals(now=NOW)["needs_review"] == 1
    record = ContractRenewal.objects.get()
    assert "end_date_missing" in record.details["discovery"]["issues"]
    contract.details["terms"]["ends_on"] = "2026-12-15"
    contract.save(update_fields=["details"])
    assert services.scan_contract_renewals(now=NOW)["updated"] == 1
    record.refresh_from_db()
    assert record.details["stage"] == "待员工确认"
    assert not record.details["discovery"]["issues"]
    assert ContractRenewal.objects.count() == 1


@pytest.mark.django_db
def test_missing_main_contract_can_be_linked_after_material_is_added(discovery_setup):
    f = discovery_setup
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    assert record.discovery_key == f"person:{f.person.pk}:review"
    contract = f.contract()
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.discovery_key == f"contract:{contract.pk}"
    assert record.details["stage"] == "待员工确认"
    assert ContractRenewal.objects.count() == 1


@pytest.mark.django_db
def test_multiple_main_contracts_and_duplicate_renewals_are_not_arbitrarily_selected(
    discovery_setup,
):
    f = discovery_setup
    first = f.contract()
    second = f.contract(contract_number="SECOND")
    assert services.scan_contract_renewals(now=NOW)["needs_review"] == 1
    record = ContractRenewal.objects.get()
    assert record.details["original_contract_id"] is None
    assert record.details["discovery"]["issues"] == ["main_contract_ambiguous"]
    second.status = "DELETED"
    second.save(update_fields=["status"])
    original = {"id": first.pk, "starts_on": "2026-01-01", "ends_on": "2026-12-15"}
    _renewal(f.person, original_contract=original)
    _renewal(f.person, original_contract=original)
    assert services.scan_contract_renewals(now=NOW)["needs_review"] == 1
    record.refresh_from_db()
    assert "existing_renewal_conflict" in record.details["discovery"]["issues"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "case",
    ["open_ended", "terminated", "future", "replacement", "auxiliary", "simulation", "unsigned"],
)
def test_contract_exclusions_preserve_actual_facts(discovery_setup, case):
    f = discovery_setup
    contract = f.contract()
    facts = contract.details
    if case == "open_ended":
        facts["terms"].update(term_type="open_ended", ends_on=None)
    elif case == "terminated":
        facts["terms"]["termination_effective_on"] = "2026-11-14"
    elif case == "future":
        facts["terms"].update(starts_on="2026-12-01", ends_on="2027-02-28")
    elif case == "replacement":
        f.contract(
            terms={"term_type": "fixed", "starts_on": "2026-12-16", "ends_on": "2027-03-15"},
            replaces_contract_id=contract.pk,
        )
    elif case == "auxiliary":
        facts.update(contract_category="AUXILIARY", contract_type="保密协议")
    elif case == "simulation":
        facts["source"] = "local_onboarding_simulation"
    else:
        facts.update(signed_at=None, signing_status="unsigned")
    contract.save(update_fields=["details"])
    result = services.scan_contract_renewals(now=NOW)
    assert result["failed"] == 0
    assert not ContractRenewal.objects.filter(details__stage="待员工确认").exists()
    assert result["needs_review"] == (1 if case in {"auxiliary", "simulation", "unsigned"} else 0)


@pytest.mark.django_db
def test_stale_source_and_version_cannot_confirm_then_recheck_updates_dates(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    contract.details["terms"]["ends_on"] = "2026-12-14"
    contract.save(update_fields=["details"])
    with pytest.raises(HttpError) as error:
        services.record_contract_renewal_employee_decision(
            f.actor,
            record.pk,
            decision="renew",
            expected_round=1,
            expected_version=1,
            expected_salary_basis=TEST_SALARY_BASIS,
        )
    assert error.value.status_code == 409
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.details["original_ends_on"] == "2026-12-14"
    assert record.details["renewal_starts_on"] == "2026-12-15"
    with pytest.raises(HttpError):
        services.record_contract_renewal_employee_decision(
            f.actor,
            record.pk,
            decision="renew",
            expected_round=1,
            expected_version=1,
            expected_salary_basis=TEST_SALARY_BASIS,
        )
    assert (
        services.record_contract_renewal_employee_decision(
            f.actor,
            record.pk,
            decision="renew",
            expected_round=1,
            expected_version=record.details["record_version"],
            expected_salary_basis=TEST_SALARY_BASIS,
        )["stage"]
        == "待PM确认"
    )


@pytest.mark.django_db
def test_left_employee_is_deactivated_and_cannot_confirm(discovery_setup):
    f = discovery_setup
    f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    Person.objects.filter(pk=f.person.pk).update(employment_status="LEFT")
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.status == "INACTIVE"
    assert record.details["discovery"]["state"] == "ineligible"
    assert not ContractRenewal.objects.filter(details__employee_decision="同意续签").exists()


@pytest.mark.django_db
def test_manual_http_scan_requires_operation_and_filters_people_scope(discovery_setup, client):
    f = discovery_setup
    grant_operation(f.person, "hr.view_people", "self")
    # The original all grant is replaced explicitly for this scope assertion.
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(
        person=f.person, permission__codename="view_people", scope="all"
    ).delete()
    outsider = Person.objects.create(
        name="范围外人员",
        employee_no="OUT-DISCOVERY",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
    )
    f.contract()
    f.contract(outsider)
    client.force_login(f.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.actor).pk
    session["iam_auth_version"] = f.actor.auth_version
    session.save()
    response = client.post("/api/v1/hr/contract-renewals/discover")
    assert response.status_code == 200, response.content
    assert response.json()["created"] == 1
    assert not ContractRenewal.objects.filter(details__person_id=outsider.pk).exists()
    page_response = client.get("/api/v1/hr/contract-renewals?employee_type=INTERN")
    assert page_response.status_code == 200, page_response.content
    page = page_response.json()
    assert page["can_discover"] is True
    assert page["count"] == 1
    projected = page["items"][0]
    assert projected["original_ends_on"] == "2026-12-15"
    assert projected["renewal_starts_on"] == "2026-12-16"
    assert projected["renewal_ends_on"] == "2027-03-15"
    detail_response = client.get(f"/api/v1/hr/contract-renewals/{projected['id']}")
    assert detail_response.status_code == 200, detail_response.content
    detail = detail_response.json()
    assert detail["discovery_state"] == "eligible"
    assert detail["initial_reminder_at"].startswith("2026-11-15T10:00:00")
    assert detail["original_contract_url"].endswith("/pdf?download=false")
    grant_operation(f.person, "hr.change_employmentcontract", effect="deny")
    assert client.post("/api/v1/hr/contract-renewals/discover").status_code == 403


@pytest.mark.django_db
def test_failure_for_one_person_keeps_other_results_and_does_not_log_payload(
    discovery_setup, monkeypatch, caplog
):
    f = discovery_setup
    other = Person.objects.create(
        name="其他人员",
        employee_no="OTHER-DISCOVERY",
        employment_status="EMPLOYED",
        employment_type="FULL_TIME",
    )
    f.contract(other)
    source = renewal_discovery._source

    def read(person, today):
        if person.pk == f.person.pk:
            raise ValueError("private_source_payload")
        return source(person, today)

    monkeypatch.setattr(renewal_discovery, "_source", read)
    result = services.scan_contract_renewals(now=NOW)
    assert (result["state"], result["failed"], result["created"]) == ("PARTIAL", 1, 1)
    assert "private_source_payload" not in caplog.text
    monkeypatch.setattr(renewal_discovery, "_source", source)
    recovered = services.scan_contract_renewals(now=NOW)
    assert recovered["failed"] == 0
    assert recovered["existing"] == 1
    assert ContractRenewal.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_scans_only_create_one_current_record(discovery_setup):
    f = discovery_setup
    f.contract()

    def scan(_):
        close_old_connections()
        try:
            return services.scan_contract_renewals(now=NOW)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(scan, range(3)))
    assert sum(result["created"] for result in results) == 1
    assert all(result["failed"] == 0 for result in results)
    assert ContractRenewal.objects.count() == 1


@pytest.mark.django_db
def test_duplicate_legacy_rows_and_conflicting_aliases_cannot_be_confirmed(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    original = {"id": contract.pk, "starts_on": "2026-01-01", "ends_on": "2026-12-15"}
    first = _renewal(f.person, original_contract=original)
    second = _renewal(f.person, original_contract=original)
    result = services.scan_contract_renewals(now=NOW)
    assert result["needs_review"] == 1
    for row in (first, second):
        row.refresh_from_db()
        assert row.details["stage"] == "待员工确认"
        assert not services.contract_renewal_detail(f.actor, row.pk)["can_record_employee_decision"]
        with pytest.raises(HttpError) as error:
            services.record_contract_renewal_employee_decision(
                f.actor,
                row.pk,
                decision="renew",
                expected_round=1,
                expected_version=row.details["record_version"],
                expected_salary_basis=TEST_SALARY_BASIS,
            )
        assert error.value.status_code == 409
    audits = BusinessOperation.objects.count()
    services.scan_contract_renewals(now=NOW + timedelta(hours=1))
    assert BusinessOperation.objects.count() == audits


@pytest.mark.django_db
def test_conflicting_original_contract_aliases_require_review(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    record = _renewal(
        f.person, original_contract={"id": contract.pk}, original_contract_id=contract.pk + 100
    )
    assert services.scan_contract_renewals(now=NOW)["needs_review"] == 1
    record.refresh_from_db()
    assert "existing_renewal_conflict" in record.details["discovery"]["issues"]


@pytest.mark.django_db
def test_legacy_string_original_id_and_round_alias_are_preserved(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    record = _renewal(
        f.person,
        original_contract={
            "id": str(contract.pk),
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-15",
        },
        employee_decision="同意续签",
        stage="待PM确认",
    )
    record.details.pop("round_no")
    record.details["current_round"] = 4
    record.save(update_fields=["details"])
    assert services.scan_contract_renewals(now=NOW)["updated"] == 1
    record.refresh_from_db()
    assert record.details["discovery"]["state"] == "eligible"
    assert services.contract_renewal_detail(f.actor, record.pk)["round_no"] == 4


@pytest.mark.django_db
def test_changed_terms_after_consent_are_retained_until_hr_restarts(discovery_setup, settings):
    f = discovery_setup
    manager_actor, manager = _actor(settings, suffix="discovery-manager")
    Person.objects.filter(pk=f.person.pk).update(manager=manager)
    contract = f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    result = services.record_contract_renewal_employee_decision(
        f.actor,
        record.pk,
        decision="renew",
        expected_round=1,
        expected_version=1,
        expected_salary_basis=TEST_SALARY_BASIS,
    )
    assert result["assignee_kind"] == "PM"
    assert result["assignee_name"] == manager.name
    contract.details["terms"]["ends_on"] = "2026-12-14"
    contract.save(update_fields=["details"])
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.details["employee_decision"] == "同意续签"
    assert record.details["original_ends_on"] == "2026-12-15"
    assert "contract_source_changed" in record.details["discovery"]["issues"]
    with pytest.raises(HttpError):
        services.record_contract_renewal_pm_decision(
            manager_actor,
            record.pk,
            decision="approve",
            expected_round=1,
            expected_version=record.details["record_version"],
        )
    services.sync_contract_renewal_pm_tasks()
    restarted = services.restart_contract_renewal(f.actor, record.pk, "按更正后的合同日期重新确认")
    assert restarted["round_no"] == 2
    assert restarted["renewal_starts_on"] == date(2026, 12, 15)
    assert restarted["employee_decision"] is None
    assert not restarted["discovery_issues"]
    services.scan_contract_renewals(now=NOW)
    assert (
        services.record_contract_renewal_employee_decision(
            f.actor,
            record.pk,
            decision="renew",
            expected_round=2,
            expected_version=restarted["version"],
            expected_salary_basis=TEST_SALARY_BASIS,
        )["stage"]
        == "待PM确认"
    )
    record.refresh_from_db()
    assert record.details["round_history"][0]["renewal_starts_on"] == "2026-12-16"


@pytest.mark.django_db
def test_leaving_person_remains_eligible_until_effective_exit(discovery_setup):
    f = discovery_setup
    f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    services.record_contract_renewal_employee_decision(
        f.actor,
        record.pk,
        decision="renew",
        expected_round=1,
        expected_version=1,
        expected_salary_basis=TEST_SALARY_BASIS,
    )
    Person.objects.filter(pk=f.person.pk).update(employment_status="LEAVING")
    assert services.scan_contract_renewals(now=NOW)["existing"] == 1
    record.refresh_from_db()
    assert record.status == "ACTIVE"
    assert record.details["discovery"]["state"] == "eligible"


@pytest.mark.django_db
@pytest.mark.parametrize("completed,expected_review", [(False, 1), (True, 0)])
def test_direct_formal_contract_requires_company_task_completion(
    discovery_setup, completed, expected_review
):
    f = discovery_setup
    onboarding = PendingOnboarding.objects.create(
        person=f.person, details={"formal_candidate_source": {"record_id": "TEST"}}
    )
    contract = f.contract(
        source="fadada_direct",
        onboarding_id=onboarding.pk,
        task_id="verified-test-task",
        formal_task_completed=completed,
    )
    onboarding.details["direct_contract_id"] = contract.pk
    onboarding.save(update_fields=["details"])
    result = services.scan_contract_renewals(now=NOW)
    assert result["needs_review"] == expected_review
    assert ContractRenewal.objects.get().details["stage"] == (
        "待人事核对" if expected_review else "待员工确认"
    )
    if completed:
        detail = services.contract_renewal_detail(f.actor, ContractRenewal.objects.get().pk)
        assert detail["original_contract_url"] == (
            f"/api/v1/hr/onboarding-contract-samples/{onboarding.pk}/pdf"
        )


@pytest.mark.django_db
def test_new_contract_predecessor_date_does_not_mark_it_superseded(discovery_setup):
    f = discovery_setup
    old = f.contract(ends_on=date(2026, 10, 31))
    new = f.contract(
        terms={"term_type": "fixed", "starts_on": "2026-11-01", "ends_on": "2026-12-15"},
        replaces_contract_id=old.pk,
        replacement_effective_on="2026-11-01",
    )
    assert services.scan_contract_renewals(now=NOW)["created"] == 1
    assert ContractRenewal.objects.get().details["original_contract_id"] == new.pk


@pytest.mark.django_db
@pytest.mark.parametrize("hour,day_offset", [(9, 0), (10, 0), (11, 1)])
def test_first_inclusion_uses_next_executable_ten_oclock(discovery_setup, hour, day_offset):
    f = discovery_setup
    f.contract(ends_on=DAY + timedelta(days=12))
    now = NOW.replace(hour=hour)
    services.scan_contract_renewals(now=now)
    record = ContractRenewal.objects.get()
    scheduled_on = DAY + timedelta(days=day_offset)
    assert record.details["initial_reminder_at"] == f"{scheduled_on}T10:00:00+08:00"
    if day_offset:
        assert services.refresh_contract_renewal_reminders(today=DAY)["created"] == 0
    assert services.refresh_contract_renewal_reminders(today=scheduled_on)["created"] == 1
    services.refresh_contract_renewal_reminders(today=scheduled_on)
    record.refresh_from_db()
    assert len(record.details["reminders"]) == 1
    assert record.details["reminders"][0]["reasons"] == ["initial"]


@pytest.mark.django_db
def test_first_reminder_and_expiry_checkpoint_are_combined(discovery_setup):
    f = discovery_setup
    f.contract()
    services.scan_contract_renewals(now=NOW)
    assert services.refresh_contract_renewal_reminders(today=DAY)["created"] == 1
    services.refresh_contract_renewal_reminders(today=DAY)
    record = ContractRenewal.objects.get()
    assert len(record.details["reminders"]) == 1
    assert record.details["reminders"][0]["reasons"] == ["initial", "expiry"]


@pytest.mark.django_db
def test_disabled_flag_has_no_discovery_writes(discovery_setup, settings):
    f = discovery_setup
    f.contract()
    settings.HR_CONTRACT_RENEWALS_ENABLED = False
    assert services.scan_contract_renewals(now=NOW)["state"] == "SKIPPED"
    with pytest.raises(HttpError) as error:
        services.discover_contract_renewals(f.actor)
    assert error.value.status_code == 404
    assert not ContractRenewal.objects.exists()


def test_partial_scan_task_uses_bounded_retry(monkeypatch):
    from celery.exceptions import Retry

    from modules.hr.tasks import scan_contract_renewals_task

    monkeypatch.setattr(services, "scan_contract_renewals", lambda: {"failed": 1})
    with pytest.raises(Retry):
        scan_contract_renewals_task.apply(throw=True)
    assert scan_contract_renewals_task.max_retries == 3


@pytest.mark.django_db
def test_conflicting_person_aliases_do_not_expose_contract_or_renewal(discovery_setup):
    f = discovery_setup
    outsider = Person.objects.create(name="关联冲突人员", employee_no="CONFLICT-DISCOVERY")
    f.contract(personId=outsider.pk)
    record = _renewal(f.person, personId=outsider.pk)
    result = services.scan_contract_renewals(now=NOW)
    assert result["needs_review"] == 1
    review = ContractRenewal.objects.exclude(pk=record.pk).get()
    assert review.details["original_contract_id"] is None
    assert "contract_person_conflict" in review.details["discovery"]["issues"]
    assert not any(
        row["id"] == record.pk for row in services.contract_renewals_page(f.actor)["items"]
    )
    with pytest.raises(HttpError) as error:
        services.contract_renewal_detail(f.actor, record.pk)
    assert error.value.status_code == 404


@pytest.mark.django_db
def test_manual_transfer_and_completed_facts_survive_scans(discovery_setup):
    f = discovery_setup
    f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    services.transfer_contract_renewal_to_hr(f.actor, record.pk, "特殊条款由人事办理")
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.details["stage"] == "人事办理中"
    assert record.details["manual_processing"]["reason"] == "特殊条款由人事办理"
    services.record_contract_renewal_manual_result(
        f.actor, record.pk, result="not_renewed", reason="已核实不续签"
    )
    before = ContractRenewal.objects.get(pk=record.pk).details
    services.scan_contract_renewals(now=NOW)
    assert ContractRenewal.objects.get(pk=record.pk).details == before


@pytest.mark.django_db
def test_inactive_record_can_reopen_without_duplicate_workflow(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    services.scan_contract_renewals(now=NOW)
    record = ContractRenewal.objects.get()
    contract.details["terms"]["ends_on"] = "2027-01-01"
    contract.save(update_fields=["details"])
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.status == "INACTIVE"
    contract.details["terms"]["ends_on"] = "2026-12-15"
    contract.save(update_fields=["details"])
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.status == "ACTIVE"
    assert ContractRenewal.objects.count() == 1


def test_database_unavailable_uses_bounded_retry(monkeypatch):
    from celery.exceptions import Retry
    from django.db import OperationalError

    from modules.hr.tasks import scan_contract_renewals_task

    def unavailable():
        raise OperationalError("source_database_unavailable")

    monkeypatch.setattr(services, "scan_contract_renewals", unavailable)
    with pytest.raises(Retry):
        scan_contract_renewals_task.apply(throw=True)


def test_disabled_daily_task_does_not_generate_reminders(monkeypatch):
    from modules.hr.tasks import refresh_contract_renewal_reminders_task

    monkeypatch.setattr(services, "scan_contract_renewals", lambda: {"state": "SKIPPED"})
    called = []
    monkeypatch.setattr(services, "refresh_contract_renewal_reminders", lambda: called.append(True))
    assert refresh_contract_renewal_reminders_task()["state"] == "SKIPPED"
    assert not called


@pytest.mark.django_db
def test_existing_pending_issuance_and_full_time_terms_are_not_reset(discovery_setup):
    f = discovery_setup
    contract = f.contract()
    record = _renewal(
        f.person,
        original_contract={
            "id": contract.pk,
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-15",
        },
        stage="待发放合同",
        round_no=5,
    )
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.details["stage"] == "待发放合同"
    assert record.details["round_no"] == 5
    record.details.update(
        employee_type="FULL_TIME",
        stage="待人事办理",
        renewal_starts_on="2026-12-16",
        renewal_ends_on="2027-12-15",
    )
    record.save(update_fields=["details"])
    Person.objects.filter(pk=f.person.pk).update(employment_type="FULL_TIME")
    services.scan_contract_renewals(now=NOW)
    record.refresh_from_db()
    assert record.details["renewal_ends_on"] == "2027-12-15"
    assert record.details["stage"] == "待人事办理"
