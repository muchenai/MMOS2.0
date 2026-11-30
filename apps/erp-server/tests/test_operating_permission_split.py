"""Ordinary actors cannot borrow another operating administration capability."""

from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.finance_test_helpers import grant_finance
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import Customer, Project
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.operating_sources import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
)
from modules.annotation.use_cases.operations import access, source_maintenance
from modules.iam.models import BusinessPermissionCutover
from modules.organization import services as organization
from modules.organization.models import CompanyCalendarDay

pytestmark = pytest.mark.django_db
VIEW = "annotation.view_cash_journal"
CREATE = "annotation.create_cash_entry"
ALLOCATE = "annotation.allocate_cash_entry"
RATES = "annotation.manage_operating_external_rates"
DAYS = "annotation.manage_operating_month_days"
CALENDAR = "organization.manage_operating_calendar"


@pytest.fixture
def context(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="operating-split")
    company = attach_company_fixture(person)
    customer = Customer.objects.create(customer_code="OPERATING-SPLIT", customer_name="Split")
    project = Project.objects.create(
        project_code="OPERATING-SPLIT",
        project_name="Split",
        customer=customer,
        pm=person,
        status="OPERATING",
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    grant_operation(person, "annotation.view_operating_reports", "self")
    return actor, person, company, project


@pytest.mark.parametrize(
    "granted,expected",
    [
        (RATES, (True, False, False)),
        (DAYS, (False, True, False)),
        (CALENDAR, (False, False, True)),
        ("annotation.manage_operating_sources", (False, False, False)),
    ],
)
def test_source_actions_are_independent_and_legacy_grant_does_not_leak(context, granted, expected):
    actor, person, company, project = context
    grant_operation(person, granted)
    caps = services.operating_capabilities(actor)
    assert (
        tuple(
            caps[k]
            for k in ("can_manage_external_rates", "can_manage_month_days", "can_manage_calendar")
        )
        == expected
    )
    for index, operation in enumerate(("rates", "month_days", "calendar")):
        if expected[index]:
            access.require_source_permission(actor, operation)
        else:
            with pytest.raises(PermissionDenied):
                access.require_source_permission(actor, operation)
    if not expected[1]:
        with pytest.raises(PermissionDenied):
            source_maintenance.save_month_days(
                actor, project.pk, month=date(2026, 11, 1), required_days="20"
            )
        assert not OperatingCustomerMonthDays.objects.exists()
    if not expected[0]:
        with pytest.raises(PermissionDenied):
            source_maintenance.save_external_rate(
                actor,
                project.pk,
                person_type="兼职",
                pricing_method="包时",
                effective_from=date(2026, 11, 1),
                unit_rate="10",
            )
        assert not OperatingExternalRate.objects.exists()
    if not expected[2]:
        with pytest.raises(PermissionDenied):
            organization.save_calendar_day(
                actor, company_id=company.pk, day=date(2026, 11, 1), is_working_day=True
            )
        assert not CompanyCalendarDay.objects.exists()
    else:
        row = organization.save_calendar_day(
            actor, company_id=company.pk, day=date(2026, 11, 1), is_working_day=True
        )
        assert row.is_working_day
        assert source_maintenance.operating_source_options(actor)["projects"] == []


def test_month_days_only_can_save_days_but_not_calendar(context):
    actor, person, _, project = context
    grant_operation(person, DAYS)
    row = source_maintenance.save_month_days(
        actor, project.pk, month=date(2026, 11, 1), required_days="20"
    )
    assert row.required_days == 20
    response = source_maintenance.list_operating_sources(actor, project.pk)
    assert response["can_manage_month_days"] and not response["can_manage_external_rates"]
    assert source_maintenance.operating_source_options(actor)["companies"] == []


@pytest.mark.parametrize(
    "codes,create,allocate",
    [
        ([], False, False),
        ([CREATE], False, False),
        ([ALLOCATE], False, False),
        # Create-only records unlinked cash; linking it still needs allocate.
        ([VIEW, CREATE], True, False),
        ([VIEW, ALLOCATE], False, True),
        ([VIEW, CREATE, ALLOCATE], True, True),
        ([VIEW, "annotation.manage_cash_journal"], False, False),
    ],
)
def test_cash_create_and_allocate_are_separate_and_require_read(context, codes, create, allocate):
    actor, person, _, _ = context
    # Capabilities also need editable cash fields; operation grants stay the only variable.
    grant_finance(person, "cash")
    for code in codes:
        grant_operation(person, code)
    caps = services.operating_capabilities(actor)
    assert caps["can_create_cash"] is create
    assert caps["can_allocate_cash"] is allocate
    for operation, allowed in (("create", create), ("allocate", allocate)):
        if allowed:
            access.require_cash_permission(actor, write=True, operation=operation)
        else:
            with pytest.raises(PermissionDenied):
                access.require_cash_permission(actor, write=True, operation=operation)
    if not create:
        with pytest.raises(PermissionDenied):
            services.cash_create_entry(actor, {})
        assert not CashJournalEntry.objects.exists()
    elif not allocate:
        with pytest.raises(PermissionDenied):
            services.cash_create_entry(
                actor,
                {
                    "business_date": timezone.localdate(),
                    "payer": "客户",
                    "summary": "实际收入",
                    "income": "1.00",
                    "idempotency_key": "create-only-linked",
                    "allocations": [{"receivable_id": 999, "amount": "1.00"}],
                },
            )
        assert not CashJournalEntry.objects.exists()
    if not allocate:
        with pytest.raises(PermissionDenied):
            services.cash_append_allocations(actor, 999, {})


def test_old_operating_and_cash_grants_remain_legacy_only(context):
    actor, person, _, _ = context
    for code in (VIEW, "annotation.manage_cash_journal", "annotation.manage_operating_sources"):
        grant_operation(person, code)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    caps = services.operating_capabilities(actor)
    assert caps["can_create_cash"] and caps["can_allocate_cash"]
    assert all(
        caps[k]
        for k in ("can_manage_external_rates", "can_manage_month_days", "can_manage_calendar")
    )


def test_explicit_deny_revokes_only_its_source_action(context):
    actor, person, _, _ = context
    for code in (RATES, DAYS, CALENDAR):
        grant_operation(person, code)
    grant_operation(person, RATES, effect="deny")
    caps = services.operating_capabilities(actor)
    assert not caps["can_manage_external_rates"]
    assert caps["can_manage_month_days"] and caps["can_manage_calendar"]
