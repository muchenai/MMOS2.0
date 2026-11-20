from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest.mock import Mock

import pytest
from django.db import close_old_connections, connection
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import (
    CandidateSourceRecord,
    OnboardingAccountRequest,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from modules.hr.tests.test_formal_candidates import initialize, submit, user_with
from modules.iam.models import FeishuIdentity, LoginGrant
from modules.integration import services as integration
from modules.organization.models import Organization


@pytest.fixture
def account_case(settings, django_user_model, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED = True
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = True
    monkeypatch.setattr(integration, "active_candidate_number_scope_digest", lambda: "b" * 64)
    monkeypatch.setattr(
        integration, "onboarding_provisioning_directory", lambda _: ("cli_test", "test")
    )
    monkeypatch.setattr(integration, "onboarding_directory_app_id", lambda _: "cli_test")
    monkeypatch.setattr(integration, "onboarding_provisioning_department", lambda *args: "od-test")
    find = Mock(return_value=None)
    created = timezone.now() - timedelta(seconds=1)
    create = Mock(return_value=("ou_test", created))
    check = Mock(return_value="waiting")
    for name, op in (
        ("find_onboarding_company_account", find),
        ("create_onboarding_company_account", create),
        ("read_onboarding_account_activation", check),
    ):
        monkeypatch.setattr(integration, name, op)
    publish = Mock()
    monkeypatch.setattr("modules.hr.tasks.process_onboarding_account_task.delay", publish)
    monkeypatch.setattr("modules.hr.tasks.verify_onboarding_feishu_activation_task.delay", Mock())
    monkeypatch.setattr("modules.hr.tasks.process_direct_onboarding_contract_task.delay", Mock())
    hr = user_with(
        django_user_model, "account-operator", "manage_people", "provision_onboarding_accounts"
    )
    company = Organization.objects.create(
        organization_code="ONB2", organization_name="隔离测试公司", organization_type="COMPANY"
    )
    dept = Organization.objects.create(
        organization_code="ONB2-D", organization_name="验证部门", company=company, parent=company
    )
    initialize()
    submit(
        "accountTest",
        number="REC-QA",
        number_status="ready",
        department="验证部门",
        scope={"projects": {}, "departments": {"验证部门": dept.pk}},
    )
    candidate = CandidateSourceRecord.objects.get(record_id="accountTest").candidate
    services.record_local_training_pass(hr, candidate.pk, day=1)
    services.record_local_training_pass(hr, candidate.pk, day=2)
    row = PendingOnboarding.objects.get()
    row.details["hr_preparation"] = {"department_id": dept.pk}
    row.save()
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key="test-only",
        recruitment_number="REC-QA",
        candidate=candidate,
        onboarding=row,
        match_status="MATCHED",
    )
    OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        receipt=receipt,
        recruitment_number="REC-QA",
        token_digest="0" * 64,
        issued_by=hr,
        submitted_at=created,
        expires_at=created + timedelta(days=2),
        materials={"phone": "13000000001"},
        contact_overrides={"phone": "13000000002"},
    )
    return hr, row, row.account_request, find, create, check, publish


@pytest.mark.django_db
def test_first_success_and_second_click_keep_receipt_and_clock(account_case):
    hr, row, job, find, create, _, _ = account_case
    assert services.request_onboarding_company_account(hr, row.pk)["state"] == "queued"
    assert services.process_onboarding_account(job.pk) == "bound"
    assert create.call_args.kwargs["phone"] == "13000000002"
    assert create.call_args.kwargs["reference"] == job.reference
    row.refresh_from_db()
    saved = row.details["feishu_account"]
    assert saved["created_at"] == create.return_value[1].isoformat()
    assert saved["evidence_source"] == "create_receipt"
    assert services.request_onboarding_company_account(hr, row.pk)["state"] == "bound"
    assert services.process_onboarding_account(job.pk) == "skipped"
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    shown = services.list_local_onboarding_accounts(hr)[0]
    assert shown["account"]["activation_state"] == "waiting"
    assert shown["account"]["created_at"] == saved["created_at"]
    assert shown["account_request"]["state"] == "bound"
    assert Person.objects.count() == LoginGrant.objects.count() == 0
    assert OnboardingAccountRequest.objects.count() == find.call_count == create.call_count == 1
    assert BusinessOperation.objects.filter(action="onboarding.account_result").count() == 1


@pytest.mark.django_db
def test_unknown_create_queries_original_never_reissues_or_invents_time(account_case, settings):
    hr, row, job, find, create, check, _ = account_case
    create.side_effect = integration.FeishuError("create_unknown")
    assert services.process_onboarding_account(job.pk) == "unknown"
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = False
    assert services.list_local_onboarding_accounts(hr)[0]["can_request_account"]
    for found, state in ((None, "unknown"), ("ou_recovered", "bound")):
        find.return_value = found
        assert services.request_onboarding_company_account(hr, row.pk)["reference"] == str(
            job.reference
        )
        assert services.process_onboarding_account(job.pk) == state
        assert find.call_args.kwargs["expected_user_id"] == "mmos" + job.reference.hex
    create.assert_called_once()
    check.return_value = "waiting"
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    shown = services.list_local_onboarding_accounts(hr)[0]["account"]
    assert shown["status"] == "created" and shown["activation_check"] == "review"
    assert shown["evidence_source"] == "original_request"
    assert not shown.get("created_at") and not shown.get("abandoned_at")


@pytest.mark.django_db
def test_reuse_bound_account_without_create_and_show_persistent_timeout(
    account_case, settings, monkeypatch
):
    hr, row, job, _, create, check, _ = account_case
    before = timezone.now() - timedelta(days=4)
    services.bind_onboarding_feishu_account(
        row.pk,
        tenant_key="test",
        open_id="ou_prior",
        employee_no=row.details["employee_no"],
        created_at=before,
    )
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = False
    assert services.process_onboarding_account(job.pk) == "bound"
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    row.refresh_from_db()
    abandoned = row.details["feishu_account"]["abandonment_evidence"]
    check.return_value = "activated"
    assert services.verify_onboarding_feishu_activation(row.pk) == "activated"
    row.refresh_from_db()
    assert row.details["feishu_account"]["abandonment_evidence"] == abandoned
    actual = services.list_local_onboarding_accounts(hr)[0]
    assert actual["account"]["status"] == "activated"
    assert actual["account"]["abandoned_at"] and "abandoned" in actual["registration_blockers"]
    assert not actual["registration_completed"]
    create.assert_not_called()


@pytest.mark.django_db
def test_review_preserves_last_confirmed_state_and_reading_never_creates(account_case):
    actor, row, job, _, create, check, _ = account_case
    assert services.process_onboarding_account(job.pk) == "bound"

    def view():
        return services.list_local_onboarding_accounts(actor)[0]["account"]

    assert view()["activation_state"] == "review"
    assert not view().get("activation_verified_at")
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    confirmed_at = view()["activation_verified_at"]
    check.return_value = "review"
    for _ in range(2):
        assert services.verify_onboarding_feishu_activation(row.pk) == "review"
        result = view()
        assert result["activation_state"] == "review"
        assert result["last_confirmed_activation_state"] == "waiting"
        assert result["last_confirmed_activation_at"] == confirmed_at
        assert not result.get("abandoned_at")
    create.assert_called_once()


@pytest.mark.django_db
def test_seconds_only_creation_receipt_never_expires_part_way_through_boundary_second(
    account_case, monkeypatch
):
    _, row, job, _, create, _, _ = account_case
    receipt_time = timezone.now().replace(microsecond=0) - timedelta(seconds=2)
    create.return_value = ("ou_seconds", receipt_time)
    assert services.process_onboarding_account(job.pk) == "bound"
    boundary = receipt_time + timedelta(hours=72)
    monkeypatch.setattr(timezone, "now", lambda: boundary + timedelta(microseconds=900000))
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    row.refresh_from_db()
    assert not row.details["local_account"].get("abandoned_at")
    monkeypatch.setattr(timezone, "now", lambda: boundary + timedelta(seconds=1))
    assert services.verify_onboarding_feishu_activation(row.pk) == "waiting"
    row.refresh_from_db()
    assert row.details["local_account"]["abandoned_at"]


@pytest.mark.django_db
def test_preexisting_directory_match_does_not_require_mobile_or_create_time(account_case):
    _, row, job, find, create, _, _ = account_case
    OnboardingMaterialIntake.objects.filter(receipt__onboarding=row).update(
        materials={}, contact_overrides={}
    )
    find.return_value = "ou_existing"
    assert services.process_onboarding_account(job.pk) == "bound"
    row.refresh_from_db()
    assert row.details["feishu_account"]["evidence_source"] == "directory_match"
    assert "created_at" not in row.details["feishu_account"]
    create.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "problem",
    [
        "missing_mobile",
        "number_conflict",
        "stopped",
        "directory_failed",
        "unknown_activation",
        "rejected",
    ],
)
def test_guard_paths_keep_case_and_no_timer(account_case, problem):
    hr, row, job, find, create, check, _ = account_case
    if problem == "missing_mobile":
        OnboardingMaterialIntake.objects.all().update(materials={}, contact_overrides={})
    elif problem == "number_conflict":
        CandidateSourceRecord.objects.update(issues=["candidate_identity_conflict"])
    elif problem == "stopped":
        row.status = "TERMINATED"
        row.save()
    elif problem == "directory_failed":
        find.side_effect = integration.FeishuError("snapshot_incomplete")
    elif problem == "unknown_activation":
        find.return_value = "ou_previous"
        check.return_value = "review"
    else:
        create.side_effect = integration.FeishuError("create_rejected")
    assert services.process_onboarding_account(job.pk) == "review"
    row.refresh_from_db()
    assert "feishu_account" not in row.details
    assert not row.details.get("local_account", {}).get("abandoned_at")
    if problem == "rejected":
        job.refresh_from_db()
        assert job.sent_at is None
        create.side_effect = None
        services.request_onboarding_company_account(hr, row.pk)
        assert services.process_onboarding_account(job.pk) == "bound"
        assert create.call_args.kwargs["reference"] == job.reference
    else:
        create.assert_not_called()


@pytest.mark.django_db
def test_api_permissions_and_worker_recheck(account_case, settings, client):
    _, row, job, _, create, _, _ = account_case
    activate_granular_permissions()
    actor, operator = create_ready_actor(settings, suffix="onb2-grants")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    url = f"/api/v1/hr/onboarding-cases/{row.pk}/company-account"
    grant_operation(operator, "hr.view_onboarding_cases")
    grant_operation(operator, "hr.manage_onboarding_cases")
    assert client.post(url).status_code == 403
    grant_operation(operator, "hr.provision_onboarding_accounts")
    assert client.post(url).status_code == 404
    grant_operation(operator, "hr.manage_onboarding_candidate_scope")
    job.state = "review"
    job.save()
    result = client.post(url)
    assert result.status_code == 202, result.content
    assert result.json()["state"] == "queued"
    actor.is_active = False
    actor.save()
    assert services.process_onboarding_account(job.pk) == "review"
    job.refresh_from_db()
    assert job.issue == "permission_changed"
    create.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_two_workers_and_broker_recovery_share_one_send(account_case):
    _, _, job, find, create, _, publish = account_case
    assert connection.vendor == "postgresql"
    publish.reset_mock()
    assert services.recover_onboarding_account_requests() == 1
    publish.assert_called_once_with(job.pk)
    started, finish = Event(), Event()

    def holding_read(**kwargs):
        started.set()
        assert finish.wait(10)
        return None

    find.side_effect = holding_read

    def run():
        close_old_connections()
        try:
            return services.process_onboarding_account(job.pk)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(run)
        assert started.wait(10)
        try:
            assert pool.submit(run).result(timeout=10) == "skipped"
        finally:
            finish.set()
        assert first.result(timeout=10) == "bound"
    create.assert_called_once()


@pytest.mark.django_db
def test_explicit_duplicate_can_reuse_confirmed_directory_account_without_resending(account_case):
    actor, row, job, find, create, check, _ = account_case
    create.side_effect = integration.FeishuError("create_conflict")
    assert services.process_onboarding_account(job.pk) == "unknown"
    services.request_onboarding_company_account(actor, row.pk)
    assert services.process_onboarding_account(job.pk) == "unknown"
    find.return_value = "ou_existing"
    check.return_value = "review"
    services.request_onboarding_company_account(actor, row.pk)
    assert services.process_onboarding_account(job.pk) == "unknown"
    check.return_value = "waiting"
    services.request_onboarding_company_account(actor, row.pk)
    assert services.process_onboarding_account(job.pk) == "bound"
    create.assert_called_once()
    assert find.call_args.kwargs["expected_user_id"] is None


@pytest.mark.django_db
def test_receipt_survives_training_termination_during_create(account_case):
    _, row, job, _, create, _, _ = account_case
    receipt = create.return_value

    def terminate_during_send(**_):
        PendingOnboarding.objects.filter(pk=row.pk).update(status="TERMINATED")
        return receipt

    create.side_effect = terminate_during_send
    assert services.process_onboarding_account(job.pk) == "unknown"
    job.refresh_from_db()
    row.refresh_from_db()
    assert job.receipt_open_id == receipt[0] and job.receipt_created_at == receipt[1]
    assert job.issue == "case_stopped" and "feishu_account" not in row.details
    assert row.status == "TERMINATED" and row.person_id is None


@pytest.mark.django_db
def test_crashed_worker_with_sent_marker_only_reconciles(account_case):
    _, row, job, find, create, _, _ = account_case
    OnboardingAccountRequest.objects.filter(pk=job.pk).update(
        state="checking",
        sent_at=timezone.now() - timedelta(minutes=8),
        next_check_at=timezone.now() - timedelta(seconds=1),
        app_id="cli_test",
        tenant_key="test",
        employee_no=row.details["employee_no"],
    )
    find.return_value = "ou_recovered"
    assert services.process_onboarding_account(job.pk) == "bound"
    assert find.call_args.kwargs["expected_user_id"] == "mmos" + job.reference.hex
    create.assert_not_called()
