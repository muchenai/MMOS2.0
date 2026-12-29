from datetime import date, datetime, timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.models import ContractRenewal, EmploymentContract, Person

pytestmark = pytest.mark.django_db


def _renewal(person, **overrides):
    details = {
        "person_id": person.pk,
        "employee_type": "在校实习生",
        "original_contract": {
            "id": 31,
            "number": "OLD-31",
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-15",
        },
        "renewal_type": "实习生协议",
        "renewal_starts_on": "2026-12-16",
        "renewal_ends_on": "2027-03-15",
        "stage": "待员工确认",
        "assignee": {"name": "林经理", "kind": "PM"},
        "round_no": 1,
        "decision": None,
        "source_status": "LOCAL_SOURCE",
        **overrides,
    }
    return ContractRenewal.objects.create(details=details)


def _actor(settings, suffix="renewal", view_scope="all"):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=suffix)
    grant_operation(person, "hr.view_people", view_scope)
    grant_operation(person, "hr.view_employmentcontract")
    return actor, person


@pytest.mark.parametrize(
    "ends_on", [datetime(2026, 11, 30, 18), " 2026-11-30T18:00:00 "], ids=["datetime", "spaces"]
)
def test_renewal_list_and_reminder_use_calendar_dates(ends_on):
    from modules.hr.use_cases.contract_renewals import _row
    from modules.hr.use_cases.renewal_reminders import _reminder_fact

    record = ContractRenewal(
        details={
            "original_ends_on": ends_on,
            "initial_reminder_at": datetime(2026, 11, 25, 9),
            "stage": "待员工确认",
        }
    )
    today = date(2026, 11, 25)
    row = _row(record, {}, today)
    assert row["original_ends_on"] == date(2026, 11, 30)
    assert row["expiry_delta_days"] == 5
    assert _reminder_fact(record, today)["due_days"] == 5
    assert _reminder_fact(record, today - timedelta(days=5)) is None


def test_contract_renewals_projects_confirmed_fields_and_filters(settings):
    actor, person = _actor(settings)
    record = _renewal(
        person,
        department_name="测试部门",
        position_name="测试岗位",
        manager_name="测试经理",
        employee_decision="同意续签",
        pm_decision="同意",
        signing_task_status="未发起",
    )
    result = services.contract_renewals_page(actor)

    assert result["count"] == 1
    assert result["source_state"] == "AVAILABLE"
    assert result["items"][0] == {
        "id": result["items"][0]["id"],
        "person_id": person.pk,
        "person_name": person.name,
        "employee_no": person.employee_no,
        "employee_type": "在校实习生",
        "original_contract_id": 31,
        "original_contract_number": "OLD-31",
        "original_starts_on": date(2026, 1, 1),
        "original_ends_on": date(2026, 12, 15),
        "expiry_delta_days": result["items"][0]["expiry_delta_days"],
        "renewal_type": "实习生协议",
        "renewal_starts_on": date(2026, 12, 16),
        "renewal_ends_on": date(2027, 3, 15),
        "stage": "待员工确认",
        "assignee_name": "林经理",
        "assignee_kind": "PM",
        "round_no": 1,
        "version": 1,
        "decision": None,
        "source_status": "LOCAL_SOURCE",
    }
    assert services.contract_renewals_page(actor, stage="待PM确认")["count"] == 0
    assert (
        services.contract_renewals_page(
            actor, original_ends_from=date(2026, 12, 1), original_ends_to=date(2026, 12, 31)
        )["count"]
        == 1
    )
    assert services.contract_renewals_page(actor, employee_type="FULL_TIME")["count"] == 0
    detail = services.contract_renewal_detail(actor, record.pk)
    assert detail["department_name"] == "测试部门"
    assert detail["position_name"] == "测试岗位"
    assert detail["employee_decision"] == "同意续签"
    assert detail["pm_decision"] == "同意"
    assert detail["signing_task_status"] == "未发起"
    assert detail["missing_items"] == []


def test_contract_renewal_detail_projects_local_reminders(settings):
    actor, person = _actor(settings, suffix="renewal-reminder-detail")
    record = _renewal(
        person,
        reminders=[
            {
                "key": "renewal:1:expiry:30:待员工确认",
                "kind": "contract_renewal_expiry",
                "due_days": 30,
                "original_ends_on": "2026-12-15",
                "stage": "待员工确认",
                "recipient_kind": "PM",
                "recipient_name": "林经理",
                "scheduled_for": "2026-11-15T10:00:00+08:00",
                "state": "SCHEDULED_LOCAL",
            }
        ],
    )

    detail = services.contract_renewal_detail(actor, record.pk)

    assert detail["reminders"] == [
        {
            "key": "renewal:1:expiry:30:待员工确认",
            "kind": "contract_renewal_expiry",
            "due_days": 30,
            "original_ends_on": date(2026, 12, 15),
            "stage": "待员工确认",
            "recipient_kind": "PM",
            "recipient_name": "林经理",
            "scheduled_for": detail["reminders"][0]["scheduled_for"],
            "state": "SCHEDULED_LOCAL",
        }
    ]


def test_contract_renewals_scope_and_empty_state(settings):
    actor, person = _actor(settings, suffix="renewal-empty", view_scope="self")
    other = Person.objects.create(employee_no="OTHER-RENEWAL", name="范围外人员")
    _renewal(other, stage="已完成")

    result = services.contract_renewals_page(actor)
    assert result["count"] == 0
    assert result["source_state"] == "NO_RECORDS"

    grant_operation(person, "hr.view_employmentcontract", effect="deny")
    with pytest.raises(PermissionDenied):
        services.contract_renewals_page(actor)


def test_contract_renewals_prioritize_due_unfinished_rows(settings):
    actor, person = _actor(settings, suffix="renewal-priority")
    today = timezone.localdate()
    overdue = _renewal(
        person,
        original_contract={"ends_on": str(today - timedelta(days=2))},
        stage="待人事办理",
    )
    soon = _renewal(
        person,
        original_contract={"ends_on": str(today + timedelta(days=2))},
        stage="待员工确认",
    )
    completed = _renewal(
        person,
        original_contract={"ends_on": str(today - timedelta(days=5))},
        stage="已完成",
    )

    rows = services.contract_renewals_page(actor)["items"]
    assert [row["id"] for row in rows[:3]] == [overdue.pk, soon.pk, completed.pk]


def test_contract_renewal_can_be_transferred_to_hr_once(settings):
    actor, person = _actor(settings, suffix="renewal-transfer")
    grant_operation(person, "hr.change_employmentcontract")
    record = _renewal(person, stage="待PM确认", manager_name="原PM")

    result = services.transfer_contract_renewal_to_hr(actor, record.pk, "特殊续签由人事线下办理")

    assert result["stage"] == "人事办理中"
    assert result["assignee_kind"] == "HR"
    assert result["assignee_name"] == "人事"
    assert len(result["history"]) == 1
    assert result["history"][0]["after_stage"] == "人事办理中"
    record.refresh_from_db()
    assert record.details["manual_processing"]["previous_stage"] == "待PM确认"
    assert record.details["manual_processing"]["reason"] == "特殊续签由人事线下办理"
    repeated = services.transfer_contract_renewal_to_hr(actor, record.pk, "重复点击")
    assert repeated["stage"] == "人事办理中"


def test_contract_renewal_employee_decision_is_bound_to_active_person(settings):
    actor, person = _actor(settings, suffix="renewal-employee-decision")
    record = _renewal(person)

    pending = services.contract_renewal_detail(actor, record.pk)
    assert pending["can_record_employee_decision"] is True

    result = services.record_contract_renewal_employee_decision(
        actor, record.pk, decision="renew", expected_round=1, expected_version=1
    )

    assert result["stage"] == "待PM确认"
    assert result["employee_decision"] == "同意续签"
    record.refresh_from_db()
    assert record.details["decision"] == "同意续签"
    assert record.details["employee_decided_at"]
    repeated = services.record_contract_renewal_employee_decision(
        actor, record.pk, decision="renew", expected_round=1, expected_version=1
    )
    assert repeated["stage"] == "待PM确认"


def test_contract_renewal_employee_decision_opens_pm_todo(settings):
    employee_actor, employee = _actor(settings, suffix="renewal-todo-employee")
    manager_actor, manager = _actor(settings, suffix="renewal-todo-manager")
    Person.objects.filter(pk=employee.pk).update(manager=manager)
    grant_operation(manager, "hr.view_people", "all")
    record = _renewal(employee)

    services.record_contract_renewal_employee_decision(
        employee_actor, record.pk, decision="renew", expected_round=1, expected_version=1
    )

    from modules.approval import services as approval_services
    from modules.approval.models import ApprovalTask

    task = ApprovalTask.objects.get(
        instance__approval_type="HR_CONTRACT_RENEWAL", instance__object_id=record.pk
    )
    pending = approval_services.todos(manager_actor)
    assert any(
        item["id"] == task.pk and item["renewal_id"] == record.pk for item in pending["items"]
    )
    detail = approval_services.todo_detail(manager_actor, task.pk)
    assert detail["can_review"] is True
    renewal_detail = services.contract_renewal_detail(manager_actor, record.pk)
    assert renewal_detail["can_record_pm_decision"] is True
    result = approval_services.review_todo(
        manager_actor,
        task.pk,
        {"version": 2, "decision": "APPROVE", "reason": "同意续签"},
    )
    assert result["stage"] == "待发放合同"
    task.refresh_from_db()
    assert task.status == "APPROVED"


def test_contract_renewal_pm_todo_follows_current_manager(settings):
    employee_actor, employee = _actor(settings, suffix="renewal-reassign-employee")
    old_manager_actor, old_manager = _actor(settings, suffix="renewal-reassign-old")
    new_manager_actor, new_manager = _actor(settings, suffix="renewal-reassign-new")
    Person.objects.filter(pk=employee.pk).update(manager=old_manager)
    grant_operation(old_manager, "hr.view_people", "all")
    grant_operation(new_manager, "hr.view_people", "all")
    record = _renewal(employee)
    services.record_contract_renewal_employee_decision(
        employee_actor, record.pk, decision="renew", expected_round=1, expected_version=1
    )
    Person.objects.filter(pk=employee.pk).update(manager=new_manager)

    result = services.sync_contract_renewal_pm_tasks()

    assert result["reassigned"] == 1
    from modules.approval import services as approval_services

    old_items = approval_services.todos(old_manager_actor)["items"]
    new_items = approval_services.todos(new_manager_actor)["items"]
    assert not any(item["renewal_id"] == record.pk for item in old_items)
    assert any(item["renewal_id"] == record.pk for item in new_items)


def test_contract_renewal_pm_decision_requires_current_manager(settings):
    employee_actor, employee = _actor(settings, suffix="renewal-pm-employee")
    manager_actor, manager = _actor(settings, suffix="renewal-pm-manager")
    manager.name = "实际确认经理"
    manager.save(update_fields=["name"])
    Person.objects.filter(pk=employee.pk).update(manager=manager)
    grant_operation(manager, "hr.view_people", "all")
    record = _renewal(employee, stage="待PM确认", employee_decision="同意续签")

    result = services.record_contract_renewal_pm_decision(
        manager_actor, record.pk, decision="approve", expected_round=1, expected_version=1
    )

    assert result["stage"] == "待发放合同"
    assert result["pm_decision"] == "同意"
    record.refresh_from_db()
    assert record.details["pm_name"] == manager.name
    with pytest.raises(HttpError) as error:
        services.record_contract_renewal_pm_decision(
            employee_actor, record.pk, decision="approve", expected_round=1, expected_version=1
        )
    assert error.value.status_code == 404


def test_contract_renewal_restart_preserves_previous_round(settings):
    actor, person = _actor(settings, suffix="renewal-restart")
    grant_operation(person, "hr.change_employmentcontract")
    record = _renewal(
        person,
        stage="待PM确认",
        employee_decision="同意续签",
        employee_decided_at="2026-11-20T10:00:00+08:00",
        pm_decision=None,
        round_no=2,
    )

    result = services.restart_contract_renewal(actor, record.pk, "续签条件已调整")

    assert result["stage"] == "待员工确认"
    assert result["round_no"] == 3
    assert result["assignee_kind"] == "EMPLOYEE"
    assert result["employee_decision"] is None
    record.refresh_from_db()
    assert record.details["round_history"][-1] == {
        "round_no": 2,
        "stage": "待PM确认",
        "employee_decision": "同意续签",
        "pm_decision": None,
        "restarted_at": record.details["restarted_at"],
        "reason": "续签条件已调整",
    }
    assert result["history"][0]["action"] == "contract_renewal.restarted"


def test_contract_renewal_can_record_manual_non_renewal(settings):
    actor, person = _actor(settings, suffix="renewal-non-renewal")
    grant_operation(person, "hr.change_employmentcontract")
    record = _renewal(person, stage="人事办理中")

    result = services.record_contract_renewal_manual_result(
        actor, record.pk, result="not_renewed", reason="人员已确定不再续签"
    )

    assert result["stage"] == "不续签"
    assert result["decision"] == "不续签"
    assert len(result["history"]) == 1
    assert result["history"][0]["result"] == "not_renewed"
    record.refresh_from_db()
    assert record.details["manual_processing"]["result"] == "not_renewed"
    assert record.details["manual_processing"]["reason"] == "人员已确定不再续签"
    repeated = services.record_contract_renewal_manual_result(
        actor, record.pk, result="not_renewed", reason="重复点击"
    )
    assert repeated["stage"] == "不续签"


def test_contract_renewal_can_complete_from_archived_person_contract(settings, monkeypatch):
    actor, person = _actor(settings, suffix="renewal-complete")
    grant_operation(person, "hr.change_employmentcontract")
    grant_operation(person, "hr.view_employmentcontract_original")
    original = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_number": "OLD-RENEWAL",
            "contract_type": "劳动合同",
            "signed_at": "2026-01-01T10:00:00+08:00",
            "terms": {"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2026-12-15"},
        }
    )
    record = _renewal(
        person,
        stage="人事办理中",
        original_contract={
            "id": original.pk,
            "number": "OLD-RENEWAL",
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-15",
        },
    )
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_number": "NEW-RENEWAL-1",
            "salary_snapshot": {"amount": "5000.00", "unit": "元/月"},
            "signing_company": "测试签署单位",
            "contract_type": "劳动合同",
            "signed_at": "2026-11-21T10:00:00+08:00",
            "starts_on": "2026-11-20",
            "ends_on": "2027-11-19",
            "pdf_path": "hr/direct-contracts/renewal-complete.pdf",
        }
    )
    archived_path = contract.details["pdf_path"]
    monkeypatch.setattr(default_storage, "exists", lambda path: path == archived_path)

    result = services.complete_contract_renewal_from_contract(
        actor, record.pk, contract_id=contract.pk, reason="已核验人员合同原件"
    )

    assert result["stage"] == "已完成"
    assert result["contract_number"] == "NEW-RENEWAL-1"
    assert result["file_state"] == "已归档"
    assert result["new_contract_id"] == contract.pk
    assert result["replacement_status"] == "已建立"
    assert result["replacement_effective_on"].isoformat() == "2026-11-20"
    assert result["history"][0]["result"] == "completed"


def test_contract_completion_closes_old_contract_on_effective_day_and_keeps_nda(
    settings, monkeypatch
):
    actor, person = _actor(settings, suffix="renewal-effective-day")
    grant_operation(person, "hr.change_employmentcontract")
    grant_operation(person, "hr.view_employmentcontract_original")
    old = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_number": "OLD-31",
            "contract_type": "劳动合同",
            "signed_at": "2026-01-01T10:00:00+08:00",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-01-01",
                "ends_on": "2026-12-31",
            },
        },
    )
    confidentiality = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_number": "NDA-31",
            "contract_type": "保密协议",
            "signed_at": "2026-01-01T10:00:00+08:00",
            "terms": {
                "term_type": "fixed",
                "starts_on": "2026-01-01",
                "ends_on": "2027-12-31",
            },
        },
    )
    record = _renewal(
        person,
        stage="人事办理中",
        original_contract={
            "id": old.pk,
            "number": "OLD-31",
            "starts_on": "2026-01-01",
            "ends_on": "2026-12-31",
        },
    )
    new_contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "contract_number": "NEW-31",
            "salary_snapshot": {"amount": "180.00", "unit": "元/天"},
            "signing_company": "测试签署单位",
            "contract_type": "劳动合同",
            "signed_at": "2026-11-23T10:00:00+08:00",
            "starts_on": "2026-11-20",
            "ends_on": "2027-11-19",
            "pdf_path": "hr/direct-contracts/new-31.pdf",
        }
    )
    monkeypatch.setattr(
        default_storage, "exists", lambda path: path == "hr/direct-contracts/new-31.pdf"
    )

    services.complete_contract_renewal_from_contract(
        actor, record.pk, contract_id=new_contract.pk, reason="补签合同已核验"
    )

    old.refresh_from_db()
    assert old.details["terms"]["replacement_effective_on"] == "2026-11-20"
    assert contract_execution("signed", old.details["terms"], today=date(2026, 11, 19))[
        "ends_on"
    ] == date(2026, 11, 19)
    assert (
        contract_execution("signed", old.details["terms"], today=date(2026, 11, 19))["state"]
        == "in_effect"
    )
    assert (
        contract_execution("signed", old.details["terms"], today=date(2026, 11, 20))["state"]
        == "superseded"
    )
    confidentiality.refresh_from_db()
    assert "replacement_effective_on" not in confidentiality.details["terms"]


def test_completed_renewal_with_only_contract_id_keeps_original_missing(settings):
    actor, person = _actor(settings, suffix="completed-legacy-id")
    record = ContractRenewal.objects.create(
        details={
            "person_id": person.pk,
            "employee_type": "全职",
            "stage": "已完成",
            "contract_id": 55,
            "renewal_type": "劳动合同",
            "source_status": "LOCAL_SOURCE",
        },
    )

    page = services.contract_renewals_page(actor)
    assert page["items"][0]["original_contract_id"] is None

    detail = services.contract_renewal_detail(actor, record.pk)
    assert detail["original_contract_id"] is None
    assert detail["new_contract_id"] == 55
    assert detail["original_contract_url"] is None
    assert detail["replacement_status"] == "待建立"

    conflicting = ContractRenewal.objects.create(
        details={
            "person_id": person.pk,
            "employee_type": "全职",
            "stage": "已完成",
            "original_contract_id": 31,
            "original_contract": {"id": 99},
            "contract_id": 56,
            "renewal_type": "劳动合同",
            "source_status": "LOCAL_SOURCE",
        },
    )
    conflicting_detail = services.contract_renewal_detail(actor, conflicting.pk)
    assert conflicting_detail["original_contract_id"] is None
    assert conflicting_detail["new_contract_id"] == 56
    assert conflicting_detail["original_contract_url"] is None
    assert conflicting_detail["replacement_status"] == "待建立"


def test_intern_to_full_time_renewal_matches_full_time_filter_only(settings):
    actor, person = _actor(settings, suffix="intern-to-full-time-filter")
    ContractRenewal.objects.create(
        details={
            "person_id": person.pk,
            "employee_type": "实习转全职",
            "stage": "待人事办理",
            "renewal_type": "劳动合同",
            "source_status": "LOCAL_SOURCE",
        },
    )

    assert services.contract_renewals_page(actor, employee_type="FULL_TIME")["count"] == 1
    assert services.contract_renewals_page(actor, employee_type="INTERN")["count"] == 0


def test_contract_renewal_pm_decision_persists_optional_reason(settings):
    pm_actor, pm_person = _actor(settings, suffix="renewal-pm-reason")
    employee = Person.objects.create(
        employee_no="EMP-REN-REASON", name="续签员工", manager=pm_person
    )
    record = _renewal(
        employee,
        stage="待PM确认",
        employee_opinion="同意续签",
        employee_decision="同意续签",
    )
    result = services.record_contract_renewal_pm_decision(
        pm_actor,
        record.pk,
        decision="not_renewed",
        expected_round=1,
        expected_version=1,
        reason="项目周期结束",
    )
    assert result["stage"] == "不续签"
    record.refresh_from_db()
    assert record.details["pm_decision"] == "不续签"
    assert record.details["pm_decision_reason"] == "项目周期结束"
