from datetime import timedelta
from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.utils import timezone
from ninja.errors import HttpError
from pypdf import PdfWriter
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.hr import services
from modules.hr.models import ContractRenewal, RenewalNotification, RenewalSigningAttempt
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
        "annotation.view_bank_accounts",
        "payroll.view_current_position_costs",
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
    other, other_person = _actor(settings, suffix="renewal-reader")
    grant_operation(other_person, "hr.view_employmentcontract_original")
    detail = services.contract_renewal_detail(other, record.pk)
    assert detail["salary_amount"] is None
    assert all(field["value"] is None for field in detail["signing_fields"] if field["redacted"])
    with pytest.raises(PermissionDenied):
        services.renewal_pdf(other, record.pk)
    for code in (
        "hr.view_person_sensitive_profile",
        "annotation.view_bank_accounts",
        "payroll.view_current_position_costs",
    ):
        grant_operation(person, code)
    response = services.renewal_pdf(actor, record.pk)
    assert response.status_code == 200
    response.close()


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
        "annotation.view_bank_accounts",
        "payroll.view_current_position_costs",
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


def test_manual_completion_keeps_confirmed_actual_salary_company_and_contract(execution):
    from hashlib import sha256

    from django.core.files.base import ContentFile

    from modules.hr.models import EmploymentContract

    actor, person, record, provider = execution
    grant_operation(person, "payroll.view_current_position_costs")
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
    assert result["pdf_url"] == f"/api/v1/hr/historical-contracts/{contract.pk}/pdf?download=false"
    contract.refresh_from_db()
    assert contract.details["salary_snapshot"]["source_contract_id"] == contract.pk
    with pytest.raises(HttpError, match="其他完成合同"):
        services.complete_contract_renewal_from_contract(
            actor, record.pk, contract_id=contract.pk + 1, reason="另一份合同"
        )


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
