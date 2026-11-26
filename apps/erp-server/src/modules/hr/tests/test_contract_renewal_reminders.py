from datetime import date

import pytest

from modules.audit.models import BusinessOperation
from modules.hr.models import ContractRenewal
from modules.hr.services import refresh_contract_renewal_reminders

pytestmark = pytest.mark.django_db


def test_contract_renewal_reminder_is_checkpointed_and_idempotent():
    record = ContractRenewal.objects.create(
        details={
            "person_id": 7,
            "original_contract": {"ends_on": "2026-12-15"},
            "stage": "待PM确认",
            "assignee_kind": "PM",
            "assignee_name": "当前PM",
        }
    )

    first = refresh_contract_renewal_reminders(today=date(2026, 11, 15))
    second = refresh_contract_renewal_reminders(today=date(2026, 11, 15))

    assert first["created"] == 1
    assert first["items"][0]["due_days"] == 30
    assert second["created"] == 0
    assert second["existing"] == 1
    record.refresh_from_db()
    assert len(record.details["reminders"]) == 1
    assert record.details["reminders"][0]["recipient_kind"] == "PM"
    assert (
        BusinessOperation.objects.filter(
            action="contract_renewal.reminder_scheduled", object_id=record.pk
        ).count()
        == 1
    )


def test_contract_renewal_overdue_reminder_is_daily():
    record = ContractRenewal.objects.create(
        details={
            "person_id": 8,
            "original_contract": {"ends_on": "2026-11-14"},
            "stage": "待人事办理",
        }
    )

    result = refresh_contract_renewal_reminders(today=date(2026, 11, 16))

    assert result["created"] == 1
    assert result["items"][0]["due_days"] == -2
    assert result["items"][0]["recipient_kind"] == "HR"
    record.refresh_from_db()
    assert record.details["reminders"][0]["key"].endswith("overdue-2026-11-16:待人事办理")


def test_contract_renewal_reminder_uses_nested_assignee_owner():
    ContractRenewal.objects.create(
        details={
            "person_id": 9,
            "original_contract": {"ends_on": "2026-12-15"},
            "stage": "待负责人确认",
            "assignee": {"kind": "EMPLOYEE", "name": "员工本人"},
        }
    )

    result = refresh_contract_renewal_reminders(today=date(2026, 11, 15))

    assert result["items"][0]["recipient_kind"] == "EMPLOYEE"
    assert result["items"][0]["recipient_name"] == "员工本人"
