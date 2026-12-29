import json
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.contract_execution_policy import contract_execution
from modules.hr.models import (
    ContractRenewal,
    EmploymentContract,
    RenewalNotification,
    RenewalSigningAttempt,
)
from modules.hr.tests.test_contract_renewals import _actor, _renewal
from modules.hr.use_cases import renewal_notifications, renewal_signing_basis
from modules.integration.direct_contract_types import DirectContractResult

pytestmark = pytest.mark.django_db


class Provider:
    def __init__(self):
        self.calls = 0
        self.completed = False
        self.download_fails = False
        self.timeout = False
        self.status = "signing"

    def build_renewal_payload(self, context):
        self.context = context
        return {"transReferenceId": context["renewal"]["reference"]}

    def launch(self, payload):
        self.calls += 1
        if self.timeout:
            raise TimeoutError
        return "test-renewal-task"

    def read_result(self, task_id):
        return DirectContractResult(
            task_id,
            self.context["person"]["id"],
            self.context["renewal"]["reference"],
            "task_finished" if self.completed else self.status,
            timezone.now() if self.completed else None,
            "RENEWED-TEST" if self.completed else None,
            self.completed,
        )

    def read_signed_pdf(self, task_id):
        if self.download_fails:
            raise TimeoutError
        output = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.write(output)
        return output.getvalue()


@pytest.fixture
def execution(settings, tmp_path):
    actor, person = _actor(settings, suffix="renewal-execution")
    from modules.hr.models import EmploymentAssignment
    from modules.organization.models import Organization

    company = Organization.objects.create(
        organization_code="RENEWAL-TEST-CORP",
        organization_name="测试签约公司",
        organization_type="COMPANY",
    )
    person.company = company
    person.organization.parent = company
    person.organization.company = company
    person.organization.save()
    person.position.company = company
    person.position.department = person.organization
    person.position.save()
    EmploymentAssignment.objects.filter(person=person).update(company=company)
    for code in ("hr.change_employmentcontract", "hr.view_employmentcontract_original"):
        grant_operation(person, code)
    person.employment_status = "EMPLOYED"
    person.save(update_fields=["employment_status", "company"])
    settings.HR_RENEWAL_ISSUANCE_ENABLED = True
    settings.HR_ONBOARDING_ENABLED = True
    settings.FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = False
    settings.FADADA_RENEWAL_COMPANY_ID = str(person.company_id)
    settings.MEDIA_ROOT = tmp_path
    record = _renewal(
        person,
        stage="待发放合同",
        employee_decision="同意续签",
        employee_decision_round=1,
        pm_decision="同意",
        pm_decision_round=1,
        salary_snapshot={"amount": "182.73", "unit": "元/天"},
    )
    return actor, person, record, Provider()


def test_unique_request_and_signed_pdf_recovery_preserve_completed_fact(execution):
    actor, _, record, provider = execution
    provider.completed = True
    provider.download_fails = True
    assert (
        services.process_renewal_signing(record.pk, provider=provider)["state"] == "RETRY_PENDING"
    )
    record.refresh_from_db()
    assert record.details["stage"] == "已完成"
    assert record.details["file_state"] == "待归档"
    attempt = RenewalSigningAttempt.objects.get()
    assert attempt.contract.details["state"] == "signed"
    provider.download_fails = False
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "已完成" and record.details["file_state"] == "已归档"
    attempt.refresh_from_db()
    assert default_storage.exists(attempt.contract.details["pdf_path"])
    services.process_renewal_signing(record.pk, provider=provider)
    assert provider.calls == 1
    assert RenewalSigningAttempt.objects.count() == 1
    assert (
        services.contract_renewal_detail(actor, record.pk)["signing_attempt_state"] == "COMPLETED"
    )


def test_launch_timeout_never_reissues_and_blocks_restart(execution):
    actor, _, record, provider = execution
    provider.timeout = True
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "NEEDS_REVIEW"
    services.process_renewal_signing(record.pk, provider=provider)
    assert provider.calls == 1
    attempt = RenewalSigningAttempt.objects.get()
    assert attempt.state == "UNKNOWN"
    with pytest.raises(HttpError, match="本轮合同"):
        services.restart_contract_renewal(actor, record.pk, "更改决定")
    with pytest.raises(HttpError):
        services.manage_renewal_signing(
            actor, record.pk, action="retry", expected_round=1, expected_version=1, reason="重试"
        )


def test_renewal_ledger_hide_preserves_real_signing_and_archive(execution):
    actor, person, record, provider = execution
    for code in (
        "hr.view_person_sensitive_profile",
        "hr.view_person_bank_details",
        "hr.view_person_salary",
    ):
        grant_operation(person, code)
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    attempt = RenewalSigningAttempt.objects.get(renewal=record)
    contract = attempt.contract
    task_id = attempt.task_id
    original_path = contract.details["pdf_path"]
    assert services.list_historical_contracts(actor, search="", offset=0)["items"][0]["can_edit"]
    services.set_historical_contract_deleted(
        actor,
        contract.pk,
        deleted=True,
        reason="隐藏正式续签台账",
        expected_revision=0,
    )
    assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 0
    services.process_renewal_signing(record.pk, provider=provider)
    contract.refresh_from_db()
    record.refresh_from_db()
    assert contract.status == "ACTIVE" and contract.details["pdf_path"] == original_path
    assert contract.details["task_id"] == task_id and record.details["stage"] == "已完成"
    response = services.renewal_pdf(actor, record.pk)
    try:
        services.set_historical_contract_deleted(
            actor,
            contract.pk,
            deleted=False,
            reason="恢复正式续签台账",
            expected_revision=1,
        )
        assert services.list_historical_contracts(actor, search="", offset=0)["count"] == 1
        assert b"".join(response.streaming_content).startswith(b"%PDF")
    finally:
        response.close()


def test_cancel_requires_real_terminal_result_and_late_results_do_not_revive(execution):
    actor, person, record, provider = execution
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    services.manage_renewal_signing(
        actor,
        record.pk,
        action="request_non_renewal",
        expected_round=1,
        expected_version=record.details["record_version"],
        reason="员工已说明不再续签",
    )
    record.refresh_from_db()
    assert record.details["stage"] == "签署中"
    provider.status = "abolishing"
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "签署中"
    provider.status = "revoked"
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "不续签"
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "不续签"
    assert person.employment_status == "EMPLOYED"


def test_signature_after_person_exit_preserves_workflow_and_archives_contract(execution):
    _, person, record, provider = execution
    services.process_renewal_signing(record.pk, provider=provider)
    person.employment_status = "LEFT"
    person.save(update_fields=["employment_status"])
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "签署中"
    attempt = RenewalSigningAttempt.objects.get()
    assert attempt.contract.details["state"] == "signed"
    assert attempt.contract.details.get("pdf_path")
    assert attempt.issue == "late_signature_requires_review"


def test_salary_comes_from_bound_source_and_keeps_decimal_precision(
    execution, settings, monkeypatch
):
    _, person, _, _ = execution
    settings.HR_RENEWAL_SALARY_UNIT = "元/天"
    monkeypatch.setattr(
        renewal_signing_basis,
        "personnel_contract_source",
        lambda pk: {
            "fields": {"薪资": "182.73"},
            "source_record_id": "test-record",
            "mapping_digest": "test-mapping",
            "read_at": timezone.now().isoformat(),
        },
    )
    basis = renewal_signing_basis.current_salary(person)
    assert (basis["amount"], basis["unit"]) == ("182.73", "元/天")
    settings.HR_RENEWAL_SALARY_UNIT = ""
    with pytest.raises(HttpError):
        renewal_signing_basis.current_salary(person)


def test_renewal_detail_and_pdf_enforce_independent_sensitive_permissions(execution, settings):
    actor, person, record, provider = execution
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    materials = {
        "identity_type": "测试证件",
        "identity_number": "test-id",
        "phone": "test-phone",
        "address": "测试地址",
        "bank": "测试银行",
        "bank_account": "6200 0000 0000 7349",
        "bank_branch": "测试分行",
    }
    source = {
        "人员（证照）类别": "来源证件",
        "身份证号": "source-id",
        "联系电话": "source-phone",
        "联系地址": "来源地址",
    }
    attempt = record.signing_attempts.get()
    attempt.snapshot["context"].update(materials=materials, source=source)
    attempt.save(update_fields=["snapshot"])
    protected = {**materials, **{f"source.{key}": value for key, value in source.items()}}

    other, other_person = _actor(settings, suffix="renewal-reader")
    grant_operation(other_person, "hr.view_employmentcontract_original")
    detail = services.contract_renewal_detail(other, record.pk)
    assert detail["salary_amount"] is None
    fields = detail["signing_fields"]
    assert {field["key"] for field in fields} >= protected.keys()
    for field in fields:
        if field["key"] in protected:
            assert field["redacted"] is True
        if field["redacted"]:
            assert field["value"] is None
    with pytest.raises(PermissionDenied):
        services.renewal_pdf(other, record.pk)
    for code in (
        "hr.view_person_sensitive_profile",
        "hr.view_person_bank_details",
        "hr.view_person_salary",
    ):
        grant_operation(person, code)
    authorized = services.contract_renewal_detail(actor, record.pk)
    visible = {field["key"]: field for field in authorized["signing_fields"]}
    for key, value in protected.items():
        assert visible[key]["redacted"] is False
        assert visible[key]["value"] == value
    response = services.renewal_pdf(actor, record.pk)
    assert response.status_code == 200
    response.close()


def test_renewal_bank_levels_and_pdf_export_use_the_signed_snapshot(execution, settings):
    _, employee, record, provider = execution
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    attempt = record.signing_attempts.get()
    materials = {
        "bank": "测试银行",
        "bank_account": "6200 0000 0000 7349",
        "bank_branch": "测试分行",
    }
    attempt.snapshot["context"]["materials"] = materials.copy()
    attempt.save(update_fields=["snapshot"])
    viewer, operator = _actor(settings, suffix="renew-bank-levels")
    for code in (
        "hr.view_employmentcontract_original",
        "hr.view_person_sensitive_profile",
        "hr.view_person_salary",
        "annotation.view_bank_accounts",
    ):
        grant_operation(operator, code)

    def signing_fields():
        detail = services.contract_renewal_detail(viewer, record.pk)
        return {f["key"]: f["value"] for f in detail["signing_fields"] if f["key"] in materials}

    assert signing_fields() == dict.fromkeys(materials)
    summary = grant_operation(operator, "hr.view_person_bank_summary")
    assert signing_fields() == {"bank": None, "bank_account": "****7349", "bank_branch": None}
    attempt.snapshot["context"]["materials"]["bank_account"] = "1234"
    attempt.save(update_fields=["snapshot"])
    assert signing_fields()["bank_account"] is None
    attempt.snapshot["context"]["materials"] = materials.copy()
    attempt.save(update_fields=["snapshot"])
    with pytest.raises(PermissionDenied):
        services.renewal_contract_pdf(viewer, attempt.contract_id)
    with pytest.raises(PermissionDenied):
        services.view_historical_contract_pdf(viewer, attempt.contract_id, download=False)
    ledger = services.list_historical_contracts(viewer, search="", offset=0, person_id=employee.pk)
    assert not ledger["items"][0]["can_view_original"]

    summary.delete()
    grant_operation(operator, "hr.view_person_bank_details", "self")
    assert signing_fields() == dict.fromkeys(materials)
    grant_operation(operator, "hr.view_person_bank_details")
    assert signing_fields() == materials
    preview = services.renewal_contract_pdf(viewer, attempt.contract_id)
    # 直接调用服务，没有 HTTP 请求生命周期；只关闭文件，不触发 request_finished。
    with preview.file_to_stream:
        assert b"".join(preview.streaming_content).startswith(b"%PDF")
    with pytest.raises(PermissionDenied):
        services.renewal_pdf(viewer, record.pk, download=True)
    with pytest.raises(PermissionDenied):
        services.export_historical_contracts(viewer, [attempt.contract_id])
    grant_operation(operator, "hr.export_employmentcontracts")
    download = services.renewal_pdf(viewer, record.pk, download=True)
    with download.file_to_stream:
        assert download["Content-Disposition"].startswith("attachment")
        assert b"".join(download.streaming_content).startswith(b"%PDF")
    archive = services.export_historical_contracts(viewer, [attempt.contract_id])
    with archive.file_to_stream:
        assert archive.status_code == 200 and b"".join(archive.streaming_content).startswith(b"PK")
    grant_operation(operator, "hr.view_person_salary", effect="deny")
    with pytest.raises(PermissionDenied):
        services.renewal_pdf(viewer, record.pk)
    with pytest.raises(PermissionDenied):
        services.export_historical_contracts(viewer, [attempt.contract_id])


def test_notification_deduplication_failures_and_retries_do_not_undo_business(
    execution, settings, monkeypatch
):
    _, person, record, _ = execution
    record.details["stage"] = "待员工确认"
    record.save()
    renewal_notifications.schedule_renewal_event(record, "expiry", daily=True)
    renewal_notifications.schedule_renewal_event(record, "stage_d3", daily=True)
    assert RenewalNotification.objects.count() == 1
    notice = RenewalNotification.objects.get()
    assert set(notice.reasons) == {"expiry", "stage_d3"}
    settings.FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = True
    monkeypatch.setattr(
        renewal_notifications.integration, "send_renewal_notification", lambda **kwargs: "om_test"
    )
    assert services.deliver_renewal_notification(notice.pk)["state"] == "SENT"
    assert services.deliver_renewal_notification(notice.pk)["state"] == "SENT"
    notice.refresh_from_db()
    assert notice.attempts == 1 and notice.sent_at
    record.refresh_from_db()
    assert record.details["stage"] == "待员工确认"
    assert notice.recipient_id == person.pk


def test_stage_reminder_uses_beijing_natural_days(execution):
    _, _, record, _ = execution
    record.details.update(stage="待员工确认", stage_entered_at="2026-11-16T15:00:00+08:00")
    record.save()
    renewal_notifications.schedule_stage_reminders(record, timezone.datetime(2026, 11, 18).date())
    assert RenewalNotification.objects.count() == 0
    renewal_notifications.schedule_stage_reminders(record, timezone.datetime(2026, 11, 19).date())
    assert (
        RenewalNotification.objects.get().scheduled_for.astimezone(renewal_notifications.BJ).hour
        == 10
    )


def test_assigned_confirmer_can_act_without_overwriting_person_manager(execution, settings):
    actor, person, record, _ = execution
    target_actor, target = create_ready_actor(settings, suffix="designated-renewal-pm")
    record.details.update(stage="待PM确认", employee_decided_by=actor.pk, pm_decision=None)
    record.save()
    services.assign_renewal_confirmer(
        actor,
        record.pk,
        person_id=target.pk,
        expected_round=1,
        expected_version=1,
        reason="原PM缺失，指定跟进",
    )
    person.refresh_from_db()
    assert person.manager_id is None
    detail = services.contract_renewal_todo_detail(target_actor, record.pk)
    assert detail["can_record_pm_decision"]
    result = services.record_contract_renewal_pm_decision(
        target_actor,
        record.pk,
        decision="approve",
        expected_round=1,
        expected_version=detail["version"],
    )
    assert result["stage"] == "待发放合同"


def test_stale_sending_notice_is_unknown_and_does_not_send_twice(execution, settings, monkeypatch):
    _, person, record, _ = execution
    settings.FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = True
    notice = RenewalNotification.objects.create(
        renewal=record,
        round_no=1,
        recipient=person,
        recipient_role="EMPLOYEE",
        event_key="test",
        state="SENDING",
        reasons=["issued"],
        scheduled_for=timezone.now(),
        lease_until=timezone.now() - timedelta(minutes=1),
    )

    def forbidden(**kwargs):
        raise AssertionError("must not resend an uncertain notification")

    monkeypatch.setattr(renewal_notifications.integration, "send_renewal_notification", forbidden)
    assert services.deliver_renewal_notification(notice.pk)["state"] == "UNKNOWN"


def test_signing_management_does_not_allow_unprivileged_or_scope_escape(execution, settings):
    _, _, record, _ = execution
    reader, _ = _actor(settings, suffix="renewal-no-manage")
    with pytest.raises(PermissionDenied):
        services.manage_renewal_signing(
            reader, record.pk, action="retry", expected_round=1, expected_version=1, reason="测试"
        )
    outsider, outsider_person = _actor(settings, suffix="renewal-outside", view_scope="self")
    grant_operation(outsider_person, "hr.change_employmentcontract")
    with pytest.raises(HttpError) as error:
        services.manage_renewal_signing(
            outsider, record.pk, action="retry", expected_round=1, expected_version=1, reason="测试"
        )
    assert error.value.status_code == 404
    assert ContractRenewal.objects.get(pk=record.pk).details["stage"] == "待发放合同"


def test_completed_renewal_is_readable_from_person_contract_registry(execution):
    actor, person, record, provider = execution
    for code in (
        "hr.view_person_sensitive_profile",
        "hr.view_person_bank_details",
        "hr.view_person_salary",
    ):
        grant_operation(person, code)
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    attempt = RenewalSigningAttempt.objects.get()
    page = services.list_historical_contracts(actor, search="", offset=0, person_id=person.pk)
    row = next(row for row in page["items"] if row["id"] == attempt.contract_id)
    assert row["has_original"] and row["can_view_original"]
    assert row["provider_managed"] and row["can_edit"] and row["can_replace_original"]
    response = services.view_historical_contract_pdf(actor, attempt.contract_id, download=False)
    assert response.status_code == 200
    response.close()


def test_retry_notice_preserves_unknown_and_delivery_history(execution):
    actor, person, record, _ = execution
    blocked = RenewalNotification.objects.create(
        renewal=record,
        round_no=1,
        recipient=person,
        recipient_role="EMPLOYEE",
        event_key="blocked-test",
        state="BLOCKED",
        reasons=["issued"],
        scheduled_for=timezone.now(),
        attempts=3,
        delivery_history=[{"state": "BLOCKED", "attempt": 3}],
    )
    unknown = RenewalNotification.objects.create(
        renewal=record,
        round_no=1,
        recipient=person,
        recipient_role="EMPLOYEE",
        event_key="unknown-test",
        state="UNKNOWN",
        reasons=["issued"],
        scheduled_for=timezone.now(),
        attempts=1,
    )
    services.manage_renewal_signing(
        actor,
        record.pk,
        action="retry_notifications",
        expected_round=1,
        expected_version=1,
        reason="已补齐映射，重试已知失败",
    )
    blocked.refresh_from_db()
    unknown.refresh_from_db()
    assert blocked.state == "QUEUED" and blocked.attempts == 0
    assert blocked.delivery_history == [{"state": "BLOCKED", "attempt": 3}]
    assert unknown.state == "UNKNOWN" and unknown.attempts == 1


def test_card_replay_checks_salary_basis_and_employee_binding(execution, monkeypatch):
    from django.core import signing

    from modules.hr.use_cases.renewal_signing_basis import salary_basis_digest

    actor, person, record, _ = execution
    salary = {
        "amount": "182.73",
        "unit": "元/天",
        "source_record_id": "test",
        "mapping_digest": "test",
    }
    record.discovery_key = "test:card-salary"
    record.details.update(
        stage="待员工确认", employee_decision=None, discovery={"state": "eligible", "issues": []}
    )
    record.save()
    monkeypatch.setattr(
        "modules.hr.use_cases.renewal_discovery.verify_discovered_renewal",
        lambda record, person: None,
    )
    monkeypatch.setattr(renewal_signing_basis, "current_salary", lambda person: dict(salary))
    token = signing.dumps(
        {
            "renewal_id": record.pk,
            "person_id": person.pk,
            "round": 1,
            "version": 1,
            "salary_basis": salary_basis_digest(salary),
        },
        salt=renewal_notifications.SALT,
    )
    salary["amount"] = "200.00"
    with pytest.raises(HttpError) as changed:
        services.record_renewal_card_decision(actor, token, "renew")
    assert changed.value.status_code == 409
    assert "日薪标准" in str(changed.value)
    record.refresh_from_db()
    assert record.details["employee_decision"] is None


def test_employee_confirms_own_salary_without_a_field_grant_and_pm_receives_no_pay(
    settings, monkeypatch, client
):
    from tests.granular_helpers import activate_granular_permissions

    from modules.approval import services as approval_services
    from modules.approval.models import ApprovalTask

    activate_granular_permissions()
    employee_actor, employee = create_ready_actor(settings, suffix="employee-salary-consent")
    manager_actor, manager = create_ready_actor(settings, suffix="manager-salary-consent")
    employee.manager = manager
    employee.save(update_fields=["manager"])
    record = _renewal(employee)
    salary = {
        "amount": "231.42",
        "unit": "元/天",
        "source_record_id": "test-pay",
        "mapping_digest": "test-map",
    }
    monkeypatch.setattr(renewal_signing_basis, "current_salary", lambda person: salary.copy())
    mine = services.contract_renewal_todo_detail(employee_actor, record.pk)
    assert mine["salary_basis"] and mine["salary_amount"] == "231.42"
    result = services.record_contract_renewal_employee_decision(
        employee_actor,
        record.pk,
        decision="renew",
        expected_round=1,
        expected_version=1,
        expected_salary_basis=mine["salary_basis"],
    )
    assert result["stage"] == "待PM确认" and result["salary_amount"] == "231.42"
    task = ApprovalTask.objects.get(
        instance__approval_type="HR_CONTRACT_RENEWAL", instance__object_id=record.pk
    )
    grant_operation(manager, "payroll.view_current_position_costs")
    grant_operation(manager, "hr.record_renewal_salary")
    detail = approval_services.todo_detail(manager_actor, task.pk)
    assert detail["renewal"]["can_record_pm_decision"]
    assert detail["renewal"]["salary_amount"] is None and detail["renewal"]["salary_basis"] is None
    assert "231.42" not in json.dumps(detail, default=str)
    assert detail["submitted_snapshot"] == task.details["snapshot"]
    assert detail["submitted_snapshot"]["renewal_stage"] == "待PM确认"
    assert detail["submitted_snapshot"]["employee_decision"] == "同意续签"
    grant_operation(manager, "hr.view_person_salary")
    assert services.contract_renewal_todo_detail(manager_actor, record.pk)["salary_amount"] is None

    from modules.iam.models import FeishuIdentity

    client.force_login(manager_actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=manager_actor).pk
    session["iam_auth_version"] = manager_actor.auth_version
    session.save()
    original = task.details["snapshot"].copy()
    private = {"history": [{"salary": "231.42", "bank_account": "snapshot-private"}]}
    task.details["snapshot"].update(
        round=1,
        stage="待PM确认",
        salary_snapshot=private,
        manager_assignment_history=[private],
        person_name=private,
        initiator_department=[private],
        customer_name="snapshot-private",
        project_name="snapshot-private",
        project_id=private,
    )
    task.save(update_fields=["details"])
    base = "/api/v1/approvals/"
    detail_response = client.get(f"{base}todos/{task.pk}")
    todos_response = client.get(base + "todos")
    inbox_response = client.get(base + "pending-inbox")
    for response in (detail_response, todos_response, inbox_response):
        assert response.status_code == 200
        assert b"snapshot-private" not in response.content and b"231.42" not in response.content
    detail = detail_response.json()
    original.pop("person_name")
    original.pop("initiator_department")
    assert detail["submitted_snapshot"] == {**original, "round": 1, "stage": "待PM确认"}
    todo = next(item for item in todos_response.json()["items"] if item["id"] == task.pk)
    inbox = next(
        item for item in inbox_response.json()["items"] if item["key"] == f"APPROVAL:{task.pk}"
    )
    for item in (detail, todo, inbox["approval"]):
        assert item["title"] == "续签确认：待核对人员"
        assert item["round"] == 1 and item["project_id"] is None
        assert item["customer_name"] == item["initiator_department_name"] == ""
    task.refresh_from_db()
    assert task.details["snapshot"]["salary_snapshot"] == private


def test_legacy_renewal_todo_retains_submitted_snapshot(settings):
    from modules.approval import services as approval

    actor, person = create_ready_actor(settings, suffix="legacy-renewal-snapshot")
    record = _renewal(person, stage="待PM确认", employee_decision="同意续签")
    task = approval.open_business_task(
        approval_type="HR_CONTRACT_RENEWAL",
        object_type="contract_renewal",
        object_id=record.pk,
        initiator_id=actor.pk,
        round=1,
        snapshot={"person_name": person.name, "old_format": {"entries": ["legacy-value"]}},
    )
    assert approval.todo_detail(actor, task.pk)["submitted_snapshot"] == task.details["snapshot"]


def test_unchanged_signing_polls_do_not_duplicate_business_history(execution):
    from modules.audit.models import BusinessOperation

    _, _, record, provider = execution
    services.process_renewal_signing(record.pk, provider=provider)
    before = BusinessOperation.objects.filter(
        object_type="contract_renewal", object_id=str(record.pk)
    ).count()
    services.process_renewal_signing(record.pk, provider=provider)
    assert (
        BusinessOperation.objects.filter(
            object_type="contract_renewal", object_id=str(record.pk)
        ).count()
        == before
    )


def test_missing_pm_account_routes_to_hr_and_restoration_creates_one_task(execution, settings):
    from modules.approval.models import ApprovalTask
    from modules.hr.models import Person
    from modules.iam.models import User

    actor, person, record, _ = execution
    manager_actor, manager = _actor(settings, suffix="restored-renewal-manager")
    Person.objects.filter(pk=person.pk).update(manager=manager)
    User.objects.filter(pk=manager_actor.pk).update(is_active=False)
    record.details.update(stage="待PM确认", employee_decided_by=actor.pk, pm_decision=None)
    record.save()
    renewal_notifications.schedule_renewal_event(record, "employee_agreed")
    assert RenewalNotification.objects.filter(
        renewal=record, recipient=person, recipient_role="HR"
    ).exists()
    assert not RenewalNotification.objects.filter(recipient=manager).exists()
    User.objects.filter(pk=manager_actor.pk).update(is_active=True)
    assert services.sync_contract_renewal_pm_tasks()["created"] == 1
    assert services.sync_contract_renewal_pm_tasks()["created"] == 0
    assert (
        ApprovalTask.objects.filter(
            instance__object_id=record.pk,
            instance__approval_type="HR_CONTRACT_RENEWAL",
            status="PENDING",
        ).count()
        == 1
    )
    assert RenewalNotification.objects.filter(recipient=manager, recipient_role="PM").exists()


def test_signed_late_fact_alerts_hr_without_reopening_finished_round(execution):
    _, person, record, provider = execution
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    record.details["stage"] = "不续签"
    record.save()
    provider.completed = True
    attempt = RenewalSigningAttempt.objects.get(renewal=record)
    services.process_renewal_signing(
        record.pk, provider=provider, attempt_id=attempt.pk, followup_only=True
    )
    record.refresh_from_db()
    assert record.details["stage"] == "不续签"
    assert RenewalNotification.objects.filter(
        renewal=record, recipient=person, reasons__contains=["source_review"]
    ).exists()


def test_detail_and_signing_action_serialize_through_real_session_http(execution):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    actor, person, record, provider = execution
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = f"/api/v1/hr/contract-renewals/{record.pk}"
    response = client.get(path)
    assert response.status_code == 200
    details = response.json()
    assert details["salary_amount"] == "182.73" and details["salary_unit"] == "元/天"
    assert details["signing_attempt_state"] == "COMPLETED"
    assert details["notifications"][0]["recipient_id"] == person.pk
    action = client.post(
        path + "/signing",
        data={
            "action": "retry_notifications",
            "reason": "核对发送配置",
            "expected_round": details["round_no"],
            "expected_version": details["version"],
        },
        content_type="application/json",
    )
    assert action.status_code == 200 and action.json() == {"queued": True}


@pytest.fixture
def manual_contract(execution):
    _, person, record, provider = execution
    original = EmploymentContract.objects.create(
        details={"person_id": person.pk, "contract_type": "劳动合同"}
    )
    record.details["original_contract"]["id"] = original.pk
    record.details.update(stage="人事办理中", employee_type="全职", salary_snapshot=None)
    record.save()
    contract = EmploymentContract.objects.create(
        details={
            "person_id": person.pk,
            "source": "hr_historical_material",
            "contract_type": "劳动合同",
            "contract_number": "MANUAL-TEST",
            "signed_at": "2026-11-20T10:00:00+08:00",
            "starts_on": "2026-12-16",
            "ends_on": "2027-12-15",
        }
    )
    pdf = provider.read_signed_pdf("test")
    contract.details["pdf_path"] = default_storage.save(
        f"hr/direct-contracts/{contract.pk}/{sha256(pdf).hexdigest()}.pdf", ContentFile(pdf)
    )
    contract.save(update_fields=["details"])
    return contract


@pytest.mark.parametrize(
    "candidate",
    [
        {"contract_type": "保密协议"},
        {"contract_type": "劳动合同", "contract_category": "AUXILIARY"},
        {"contract_type": "竞业限制协议", "contract_category": "MAIN"},
        {"contract_type": "实习生协议"},
        {"contract_type": "其他文件"},
    ],
)
def test_manual_completion_rejects_non_matching_contract_without_replacing_original(
    execution, manual_contract, candidate
):
    actor, person, record, _ = execution
    original = EmploymentContract.objects.create(
        details={"person_id": person.pk, "contract_type": "劳动合同"}
    )
    record.details["original_contract"]["id"] = original.pk
    record.save(update_fields=["details"])
    manual_contract.details.update(
        candidate, salary_snapshot={"amount": "5000", "unit": "元/月"}, signing_company="测试公司"
    )
    manual_contract.save(update_fields=["details"])

    with pytest.raises(HttpError, match="主合同") as exc:
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=manual_contract.pk, reason="核对原件"
        )
    assert exc.value.status_code == 409
    record.refresh_from_db()
    original.refresh_from_db()
    manual_contract.refresh_from_db()
    assert record.details["stage"] == "人事办理中"
    assert "new_contract_id" not in record.details
    assert "replacement" not in original.details
    assert "replaces_contract_id" not in manual_contract.details


@pytest.mark.parametrize(
    "case", ["contract_id", "originalContract", "conflict", "deleted_old", "deleted_new"]
)
def test_manual_completion_requires_distinct_existing_contracts(execution, manual_contract, case):
    actor, _, record, _ = execution
    original = EmploymentContract.objects.get(pk=record.details["original_contract"]["id"])
    manual_contract.details.update(
        salary_snapshot={"amount": "5000", "unit": "元/月"}, signing_company="测试公司"
    )
    if case in {"contract_id", "originalContract"}:
        record.details.pop("original_contract")
        record.details[case] = (
            str(manual_contract.pk) if case == "contract_id" else {"id": manual_contract.pk}
        )
    elif case == "conflict":
        record.details["contract_id"] = manual_contract.pk
    elif case == "deleted_new":
        manual_contract.details["ledger_deleted"] = True
    else:
        original.details["ledger_deleted"] = True
        original.save(update_fields=["details"])
    manual_contract.save(update_fields=["details"])
    record.save(update_fields=["details"])
    with pytest.raises(HttpError) as exc:
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=manual_contract.pk, reason="核对原件"
        )
    assert exc.value.status_code == 409
    record.refresh_from_db()
    original.refresh_from_db()
    manual_contract.refresh_from_db()
    assert record.details["stage"] == "人事办理中"
    assert (
        "replacement" not in original.details
        and "replaces_contract_id" not in manual_contract.details
    )


@pytest.mark.parametrize(
    "conflict",
    ["older", "same_day", "inverted", "replaced", "used", "cycle", "corrected_start"],
)
def test_manual_renewal_rejects_invalid_dates_and_replacement_links(
    execution, manual_contract, conflict
):
    actor, _, record, _ = execution
    original = EmploymentContract.objects.get(pk=record.details["original_contract"]["id"])
    original.details.update(
        state="signed",
        signed_at="2026-01-01T00:00:00+08:00",
        terms={"term_type": "fixed", "starts_on": "2026-01-01", "ends_on": "2026-12-15"},
    )
    manual_contract.details.update(
        salary_snapshot={"amount": "5000", "unit": "元/月"}, signing_company="测试公司"
    )
    if conflict == "older":
        manual_contract.details.update(
            signed_at="2025-01-01T10:00:00+08:00",
            starts_on="2025-01-01",
            ends_on="2025-12-31",
            terms={"term_type": "fixed", "starts_on": "2025-01-01", "ends_on": "2025-12-31"},
        )
    elif conflict == "same_day":
        manual_contract.details["starts_on"] = "2026-01-01"
    elif conflict == "inverted":
        manual_contract.details["ends_on"] = "2026-12-15"
    elif conflict == "replaced":
        original.details["replacement"] = {"replacement_contract_id": manual_contract.pk + 1}
    elif conflict == "used":
        manual_contract.details["replaces_contract_id"] = original.pk + 2
    elif conflict == "cycle":
        original.details["replaces_contract_id"] = manual_contract.pk
    else:
        original.details["ledger_correction"] = {
            "terms": {"starts_on": "2027-01-01", "ends_on": "2027-12-31"}
        }
    original.save(update_fields=["details"])
    manual_contract.save(update_fields=["details"])
    with pytest.raises(HttpError) as exc:
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=manual_contract.pk, reason="按合同登记"
        )
    assert exc.value.status_code == 409
    for row in (original, manual_contract, record):
        assert type(row).objects.get(pk=row.pk).details == row.details


def test_retrospective_renewal_with_a_gap_keeps_the_natural_end(execution, manual_contract):
    actor, _, record, _ = execution
    original = EmploymentContract.objects.get(pk=record.details["original_contract"]["id"])
    original.details["terms"] = {
        "term_type": "fixed",
        "starts_on": "2025-01-01",
        "ends_on": "2025-12-31",
    }
    original.save(update_fields=["details"])
    manual_contract.details.update(
        signed_at="2026-02-10T10:00:00+08:00",
        starts_on="2026-02-01",
        ends_on="2026-10-31",
        salary_snapshot={"amount": "5000", "unit": "元/月"},
        signing_company="测试公司",
    )
    manual_contract.save(update_fields=["details"])
    result = services.complete_contract_renewal_from_contract(
        actor, record.pk, contract_id=manual_contract.pk, reason="补登记已签合同"
    )
    assert result["stage"] == "已完成"
    original.refresh_from_db()
    old = contract_execution("signed", original.details["terms"], today=date(2026, 2, 1))
    assert old["state"] == "expired" and old["ends_on"] == date(2025, 12, 31)


def test_manual_completion_keeps_confirmed_actual_salary_company_and_contract(
    execution, manual_contract
):
    actor, person, record, _ = execution
    contract = manual_contract
    contract.details["contract_type"] = "固定期限劳动合同"
    contract.save(update_fields=["details"])
    grant_operation(person, "hr.record_renewal_salary")
    grant_operation(person, "hr.view_person_salary")
    with pytest.raises(HttpError, match="薪资"):
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=contract.pk, reason="按合同登记"
        )
    result = services.complete_contract_renewal_from_contract(
        actor,
        record.pk,
        contract_id=contract.pk,
        reason="核实原件后的实际条件",
        salary_amount="5628.75",
        salary_unit="元/月",
        signing_company="实际签署公司",
    )
    assert result["salary_amount"] == "5628.75" and result["salary_unit"] == "元/月"
    assert result["signing_company"] == "实际签署公司" and result["stage"] == "已完成"
    assert result["renewal_type"] == "固定期限劳动合同"
    assert result["pdf_url"] == f"/api/v1/hr/historical-contracts/{contract.pk}/pdf?download=false"
    contract.refresh_from_db()
    assert contract.details["salary_snapshot"]["source_contract_id"] == contract.pk
    with pytest.raises(HttpError, match="其他完成合同"):
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=contract.pk + 1, reason="另一份合同"
        )


def test_manual_salary_write_is_scoped_and_does_not_echo_other_employees_pay(
    execution, manual_contract, settings, client
):
    from modules.audit.models import BusinessOperation
    from modules.iam.models import FeishuIdentity

    _, employee, record, _ = execution
    actor, operator = _actor(settings, suffix="manual-salary-operator")
    change = grant_operation(operator, "hr.change_employmentcontract")
    original = grant_operation(operator, "hr.view_employmentcontract_original")
    grant_operation(operator, "payroll.view_current_position_costs")
    grant_operation(operator, "hr.export_employmentcontracts")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = f"/api/v1/hr/contract-renewals/{record.pk}"
    payload = {
        "contract_id": manual_contract.pk,
        "salary_amount": "5792.35",
        "salary_unit": "元/月",
        "signing_company": "测试签署单位",
        "reason": "按已签合同登记",
    }

    def complete():
        return client.post(path + "/manual-complete", payload, content_type="application/json")

    record.details.update(
        salary_snapshot={"amount": "168.73", "unit": "元/天"},
        round_history=[{"round_no": 1, "salary_snapshot": {"amount": "old-round-salary"}}],
    )
    record.save(update_fields=["details"])
    RenewalNotification.objects.create(
        renewal=record,
        round_no=1,
        event_key="previous-notice",
        recipient=operator,
        recipient_role="HR",
        scheduled_for=timezone.now(),
        delivery_history=[{"state": "SENT", "payload": {"salary": "old-notice-salary"}}],
    )
    assert client.get(path).json()["salary_amount"] is None
    assert complete().status_code == 403
    read = grant_operation(operator, "hr.view_person_salary")
    detail = client.get(path).json()
    assert detail["salary_amount"] == "168.73" and not detail["can_record_manual_salary"]
    assert complete().status_code == 403
    read.delete()
    grant_operation(operator, "hr.record_renewal_salary", "self")
    assert complete().status_code == 403
    grant_operation(operator, "hr.record_renewal_salary")
    original.delete()
    assert not client.get(path).json()["can_record_manual_salary"]
    assert complete().status_code == 403
    grant_operation(operator, "hr.view_employmentcontract_original")
    change.delete()
    assert complete().status_code == 403
    grant_operation(operator, "hr.change_employmentcontract")
    record.refresh_from_db()
    manual_contract.refresh_from_db()
    assert (
        record.details["stage"] == "人事办理中" and "salary_snapshot" not in manual_contract.details
    )
    assert client.get(path).json()["can_record_manual_salary"]

    result = complete()
    assert result.status_code == 200 and result.json()["stage"] == "已完成"
    for response in (result, client.get(path), complete()):
        assert response.status_code == 200
        detail = response.json()
        assert all(
            detail[key] is None
            for key in (
                "salary_amount",
                "salary_unit",
                "salary_captured_at",
                "salary_basis",
                "salary_issue",
                "pdf_url",
            )
        )
        for private in ("5792.35", "168.73", "old-round-salary", "old-notice-salary"):
            assert private not in response.content.decode()
    record.refresh_from_db()
    manual_contract.refresh_from_db()
    assert record.details["salary_snapshot"] == manual_contract.details["salary_snapshot"]
    assert record.details["salary_snapshot"]["amount"] == "5792.35"
    assert record.details["salary_snapshot"]["recorded_by"] == actor.pk
    audit = BusinessOperation.objects.get(
        action="contract_renewal.manual_result_recorded", object_id=record.pk
    )
    assert "5792.35" not in json.dumps([audit.before, audit.after])
    historical = f"/api/v1/hr/historical-contracts/{manual_contract.pk}/pdf"
    assert client.get(historical, {"download": "false"}).status_code == 403
    with pytest.raises(PermissionDenied):
        services.export_historical_contracts(actor, [manual_contract.pk])
    ledger = services.list_historical_contracts(actor, search="", offset=0, person_id=employee.pk)
    assert (
        not ledger["items"][0]["can_view_original"]
        and not ledger["items"][0]["can_download_original"]
    )
    grant_operation(operator, "hr.view_person_salary")
    assert client.get(path).json()["salary_amount"] == "5792.35"
    with closing(client.get(historical, {"download": "false"})) as allowed:
        assert allowed.status_code == 200


def test_vendor_termination_seen_before_hr_request_can_be_reconciled(execution):
    actor, _, record, provider = execution
    provider.status = "task_terminated"
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "签署中"
    assert record.signing_attempts.get().issue == "provider_terminal_requires_review"
    services.manage_renewal_signing(
        actor,
        record.pk,
        action="request_non_renewal",
        expected_round=1,
        expected_version=record.details["record_version"],
        reason="已核实在法大大终止",
    )
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    assert record.details["stage"] == "不续签"
    assert record.signing_attempts.get().issue == ""


def test_completed_archived_renewal_stops_beat_requeue_and_avoids_storage_check_under_lock(
    execution, monkeypatch
):
    from modules.hr.use_cases import renewal_signing

    _, _, record, provider = execution
    provider.completed = True
    services.process_renewal_signing(record.pk, provider=provider)
    record.refresh_from_db()
    attempt = record.signing_attempts.get()
    assert record.details["stage"] == "已完成"
    assert record.details["file_state"] == "已归档"
    assert attempt.next_check_at is None

    scheduled = []
    monkeypatch.setattr(
        renewal_signing, "schedule_renewal_signing", lambda pk, **kw: scheduled.append(pk)
    )
    renewal_signing.maintain_renewal_signing()
    assert scheduled == []

    monkeypatch.setattr(
        renewal_signing.default_storage,
        "exists",
        lambda *args, **kwargs: pytest.fail("default_storage.exists called inside _claim lock"),
    )
    assert services.process_renewal_signing(record.pk, provider=provider) == {"state": "NO_WORK"}


def test_recover_task_calls_provider_outside_transaction_and_global_lock(execution, monkeypatch):
    from django.db import connection

    from modules.hr.use_cases import renewal_signing

    actor, person, record, provider = execution
    provider.timeout = True
    assert services.process_renewal_signing(record.pk, provider=provider)["state"] == "NEEDS_REVIEW"
    attempt = RenewalSigningAttempt.objects.get(renewal=record)
    assert attempt.state == "UNKNOWN"

    events = []
    real_lock = renewal_signing.lock_renewal_updates

    def tracked_lock():
        events.append("lock")
        return real_lock()

    baseline_atomic_depth = len(connection.atomic_blocks)

    class RecoverProvider:
        def __init__(self, *, fail=False, mutate_version=False):
            self.fail = fail
            self.mutate_version = mutate_version

        def read_result(self, task_id):
            events.append(("read_result", task_id, len(connection.atomic_blocks)))
            if self.fail:
                raise TimeoutError("fadada timeout")
            if self.mutate_version:
                ContractRenewal.objects.filter(pk=record.pk).update(
                    details={**record.details, "record_version": 99}
                )
            return DirectContractResult(
                task_id=task_id,
                person_id=person.pk,
                reference=attempt.reference,
                raw_status="signing",
                completed_at=None,
                contract_number=None,
                task_completed=None,
            )

    monkeypatch.setattr(renewal_signing, "lock_renewal_updates", tracked_lock)
    monkeypatch.setattr(renewal_signing, "schedule_renewal_signing", lambda *a, **kw: None)

    # 1. External failure converts cleanly to 503 without acquiring global renewal lock.
    monkeypatch.setattr(
        renewal_signing.integration,
        "get_renewal_contract_provider",
        lambda: RecoverProvider(fail=True),
    )
    with pytest.raises(HttpError) as err_503:
        services.manage_renewal_signing(
            actor,
            record.pk,
            action="recover_task",
            expected_round=1,
            expected_version=1,
            reason="核对超时任务",
            task_id="  task-recover-1  ",
        )
    assert err_503.value.status_code == 503
    assert events == [("read_result", "task-recover-1", baseline_atomic_depth)]

    # 2. Successful recovery executes provider.read_result BEFORE atomic block & global lock.
    events.clear()
    monkeypatch.setattr(
        renewal_signing.integration,
        "get_renewal_contract_provider",
        lambda: RecoverProvider(fail=False),
    )
    res = services.manage_renewal_signing(
        actor,
        record.pk,
        action="recover_task",
        expected_round=1,
        expected_version=1,
        reason="核对确认原任务已生成",
        task_id="  task-recover-1  ",
    )
    assert res == {"queued": True}
    assert events == [("read_result", "task-recover-1", baseline_atomic_depth), "lock"]
    attempt.refresh_from_db()
    record.refresh_from_db()
    assert attempt.state == "LAUNCHED"
    assert attempt.task_id == "task-recover-1"
    assert record.details["stage"] == "签署中"

    # 3. Concurrent version change during unlocked HTTP is caught inside short commit tx (409).
    attempt.state = "UNKNOWN"
    attempt.task_id = ""
    attempt.save(update_fields=["state", "task_id"])
    record.refresh_from_db()
    current_version = record.details["record_version"]
    monkeypatch.setattr(
        renewal_signing.integration,
        "get_renewal_contract_provider",
        lambda: RecoverProvider(mutate_version=True),
    )
    with pytest.raises(HttpError) as err_409:
        services.manage_renewal_signing(
            actor,
            record.pk,
            action="recover_task",
            expected_round=1,
            expected_version=current_version,
            reason="并发冲突核对",
            task_id="task-recover-2",
        )
    assert err_409.value.status_code == 409
