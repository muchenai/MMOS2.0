from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, close_old_connections, connection
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import OnboardingPreparationInput
from modules.hr.models import (
    CandidateNumberReservation,
    CandidateSourceRecord,
    EmploymentAssignment,
    EmploymentContract,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    OnboardingSigningReceipt,
    PendingOnboarding,
    Person,
)
from modules.hr.tests.test_formal_candidates import initialize, submit, user_with
from modules.hr.use_cases import formal_onboarding_registration as registration
from modules.iam.models import FeishuIdentity
from modules.integration import services as integration
from modules.organization.models import Organization, Position, WorkLocation


@pytest.fixture
def formal_case(settings, django_user_model, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    settings.ONBOARDING_MATERIALS_ENABLED = True
    settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED = True
    settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED = False
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    monkeypatch.setattr(integration, "active_candidate_number_scope_digest", lambda: "b" * 64)
    monkeypatch.setattr(
        integration, "onboarding_provisioning_directory", lambda _: ("cli_isolated", "isolated")
    )
    monkeypatch.setattr(integration, "onboarding_directory_app_id", lambda _: "cli_isolated")
    monkeypatch.setattr(integration, "read_onboarding_account_activation", lambda **_: "activated")
    monkeypatch.setattr("modules.hr.tasks.verify_onboarding_feishu_activation_task.delay", Mock())
    monkeypatch.setattr("modules.hr.tasks.process_direct_onboarding_contract_task.delay", Mock())
    hr = user_with(
        django_user_model,
        "registration-hr",
        "manage_people",
        "create_person",
        "issue_onboarding_material_links",
        "view_onboardingmaterialintake",
        "review_onboarding_materials",
    )
    company = Organization.objects.create(
        organization_code="QA-CO", organization_name="验证公司", organization_type="COMPANY"
    )
    dept = Organization.objects.create(
        organization_code="QA-DEPT", organization_name="验证部门", parent=company, company=company
    )
    pos = Position.objects.create(
        position_code="QA-POS",
        position_name="验证岗位",
        department=dept,
        company=company,
        validity_mode="ALWAYS_ENABLED",
    )
    loc = WorkLocation.objects.create(
        code="QA-SITE",
        name="验证地点",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=hr,
    )
    manager = Person.objects.create(
        employee_no="QA-LEAD", name="验证经理", company=company, employment_status="EMPLOYED"
    )
    initialize()
    submit(
        "onbRegistration",
        number="ONB-TEST",
        number_status="ready",
        name="入职验证人员",
        department=dept.organization_name,
        scope={"projects": {}, "departments": {dept.organization_name: dept.pk}},
    )
    candidate = CandidateSourceRecord.objects.get(record_id="onbRegistration").candidate
    services.record_local_training_pass(hr, candidate.pk, day=1)
    services.record_local_training_pass(hr, candidate.pk, day=2)
    row = PendingOnboarding.objects.get()
    preparation = dict(
        hiring_intent="CONFIRMED",
        department_id=dept.pk,
        position_id=pos.pk,
        work_location_id=loc.pk,
        manager_id=manager.pk,
    )
    return hr, row, candidate, preparation


def prepare(case):
    hr, row, _, facts = case
    row.refresh_from_db()
    return services.save_onboarding_preparation(
        hr,
        row.pk,
        OnboardingPreparationInput(
            expected_version=row.updated_at, reason="核对隔离样本任职资料", **facts
        ),
    )


def activate(case):
    _, row, candidate, _ = case
    services.bind_onboarding_feishu_account(
        row.pk,
        tenant_key="isolated",
        open_id="ou_isolated",
        employee_no=candidate.details["employee_no"],
        created_at=timezone.now() - timedelta(hours=1),
    )
    assert services.verify_onboarding_feishu_activation(row.pk) == "activated"


def materials(case):
    hr, _, candidate, _ = case
    link = services.issue_material_link(hr, candidate.pk)
    intake = OnboardingMaterialIntake.objects.get(expires_at=link["expires_at"])
    fields = dict(
        name="入职验证人员",
        phone="13000000000",
        identity_type="中国大陆居民",
        gender="女",
        has_previous_name=False,
        identity_number="QA-IDENTITY",
        address="隔离地址",
        emergency_name="验证联系人",
        emergency_relationship="家人",
        emergency_phone="102",
        education="本科",
        school="测试学校",
        major="测试专业",
        graduation="2026年6月",
        english="无",
        bank="其他银行",
        bank_account="0000",
        bank_branch="验证网点",
    )
    files = {
        key: SimpleUploadedFile(f"{key}.pdf", b"%PDF-1.4 synthetic", content_type="application/pdf")
        for key in ("identity_file", "education_file", "bank_file")
    }
    services.submit_material_intake(intake.pk, fields, files)
    intake.refresh_from_db()
    return intake


def retry(actor, row):
    row.refresh_from_db()
    return services.process_formal_onboarding_registration(
        row.pk, actor=actor, expected_version=row.updated_at
    )


@pytest.mark.django_db
@pytest.mark.parametrize("last", ["preparation", "materials", "activation"])
def test_last_normal_fact_registers_once_and_uses_current_reserved_identity(
    formal_case, last, django_capture_on_commit_callbacks
):
    hr, row, candidate, prep = formal_case
    view = services.list_local_onboarding_accounts(hr)[0]
    assert {
        "personal_data",
        "hiring_intent",
        "account_activation",
        "department",
        "position",
        "work_location",
        "manager",
    } <= set(view["registration_blockers"])
    assert not view["formal_registration"]["can_retry"]
    actions = {"preparation": prepare, "materials": materials, "activation": activate}
    with django_capture_on_commit_callbacks(execute=True):
        for name, act in actions.items():
            if name != last:
                act(formal_case)
    row.refresh_from_db()
    assert row.person_id is None
    with django_capture_on_commit_callbacks(execute=True):
        actions[last](formal_case)
    row.refresh_from_db()
    number = candidate.details["employee_no"]
    assert row.person_id is not None
    person = Person.objects.get(employee_no=number)
    assert row.person == person and person.employment_status == "PENDING_ONBOARDING"
    assert (
        person.hire_date
        == person.probation_start_date
        == person.first_work_date
        == date(2026, 11, 17)
    )
    assert not person.employment_type
    assert person.work_location_ref_id == prep["work_location_id"]
    assert EmploymentAssignment.objects.get(person=person).manager_id == prep["manager_id"]
    assert CandidateNumberReservation.objects.get(employee_no=number).person == person
    assert OnboardingMaterialReceipt.objects.get(onboarding=row).bound_person == person
    assert retry(hr, row)["person_id"] == person.pk
    assert not services.list_local_onboarding_accounts(hr)[0]["can_simulate"]
    assert (
        BusinessOperation.objects.filter(
            action="onboarding.formal_registration_registered", object_id=str(row.pk)
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_save_failure_rolls_back_every_profile_write_and_retry_recovers(
    formal_case, django_capture_on_commit_callbacks, monkeypatch
):
    hr, row, candidate, _ = formal_case
    with monkeypatch.context() as patch:
        patch.setattr(
            registration, "replace_assignment", Mock(side_effect=DatabaseError("synthetic failure"))
        )
        with django_capture_on_commit_callbacks(execute=True):
            prepare(formal_case)
            activate(formal_case)
            intake = materials(formal_case)
    row.refresh_from_db()
    intake.receipt.refresh_from_db()
    assert row.person_id is None and intake.receipt.bound_person_id is None
    assert not Person.objects.filter(employee_no=candidate.details["employee_no"]).exists()
    assert CandidateNumberReservation.objects.get(source_key=candidate.source_key).person_id is None
    assert not EmploymentAssignment.objects.filter(
        organization_id=formal_case[3]["department_id"]
    ).exists()
    assert services.list_local_onboarding_accounts(hr)[0]["formal_registration"]["can_retry"]
    assert row.details["formal_registration"]["blockers"] == ["save_failed"]
    candidate.refresh_from_db()
    assert candidate.details["local_training"]["day_2"]["onboarding_id"] == row.pk
    done = retry(hr, row)
    assert done["person_id"] == retry(hr, row)["person_id"]
    assert EmploymentAssignment.objects.filter(person_id=done["person_id"]).count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("problem", "blocker"),
    [
        ("abandoned", "abandoned"),
        ("exited", "exited"),
        ("eliminated", "training_terminated"),
        ("declined", "hiring_declined"),
        ("number", "number_owner"),
        ("account-in-use", "account_identity"),
        ("account-format", "account_identity"),
        ("observation-missing", "activation_unverified"),
        ("name", "historical_name"),
        ("account", "account_identity"),
        ("receipt", "material_binding"),
        ("signature-name", "material_identity"),
        ("expired-position", "position"),
        ("missing-file", "personal_data"),
        ("source", "identity"),
    ],
)
def test_conflicts_and_terminal_facts_stop_automatic_and_manual_registration(
    formal_case, problem, blocker
):
    hr, row, candidate, prep = formal_case
    prepare(formal_case)
    activate(formal_case)
    intake = materials(formal_case)
    row.refresh_from_db()
    if problem == "abandoned":
        row.details["local_account"]["abandoned_at"] = timezone.now().isoformat()
    elif problem == "eliminated":
        row.details["training_terminated_at"] = timezone.now().isoformat()
    elif problem == "exited":
        row.details["local_exit"] = {"state": "terminated"}
    elif problem == "declined":
        row.details["hr_preparation"]["hiring_intent"] = "DECLINED"
    elif problem == "account":
        row.details["feishu_account"]["employee_no"] = "MCE00009999"
    elif problem == "account-format":
        row.details["feishu_account"]["open_id"] = "unknown"
    elif problem == "observation-missing":
        row.details["feishu_account"].pop("read_started_at")
    elif problem == "account-in-use":
        FeishuIdentity.objects.create(
            app_id="cli_isolated",
            tenant_key="isolated",
            open_id="ou_isolated",
            user=hr,
            employee_no="OTHER",
        )
    elif problem == "number":
        CandidateNumberReservation.objects.filter(source_key=candidate.source_key).update(
            source_key=None
        )
    elif problem == "name":
        Person.objects.create(
            name=candidate.details["name"], employee_no="QA-HISTORY", employment_status="LEFT"
        )
    elif problem == "receipt":
        intake.receipt.bound_person_id = prep["manager_id"]
        intake.receipt.save(update_fields=["bound_person"])
    elif problem == "signature-name":
        intake.materials["name"] = "另一份资料"
        intake.save(update_fields=["materials"])
    elif problem == "expired-position":
        Position.objects.filter(pk=prep["position_id"]).update(validity_mode="ALWAYS_DISABLED")
    elif problem == "missing-file":
        intake.attachment_paths.pop("identity_file")
        intake.save(update_fields=["attachment_paths"])
    else:
        CandidateSourceRecord.objects.filter(candidate=candidate).update(
            issues=["candidate_identity_conflict"]
        )
    row.save(update_fields=["details", "updated_at"])
    assert services.recover_formal_onboarding_registrations() == 1
    row.refresh_from_db()
    assert blocker in row.details["formal_registration"]["blockers"]
    if problem in {"abandoned", "eliminated", "exited", "declined"}:
        with pytest.raises(HttpError) as denied:
            retry(hr, row)
        assert denied.value.status_code == 409
    else:
        assert blocker in retry(hr, row)["blockers"]
    assert not Person.objects.filter(employee_no=candidate.details["employee_no"]).exists()


@pytest.mark.django_db
def test_existing_unrelated_person_is_reviewed_without_claiming_or_showing_their_profile(
    formal_case,
):
    hr, row, candidate, facts = formal_case
    row.person_id = facts["manager_id"]
    row.save(update_fields=["person", "updated_at"])
    shown = services.list_local_onboarding_accounts(hr)[0]
    assert (
        not shown["registration_completed"] and "existing_binding" in shown["registration_blockers"]
    )
    assert (
        not shown["formal_registration"]["person_id"]
        and shown["person_name"] == candidate.details["name"]
    )
    with pytest.raises(HttpError) as error:
        retry(hr, row)
    assert error.value.status_code == 409
    assert CandidateNumberReservation.objects.get(source_key=candidate.source_key).person_id is None


@pytest.mark.django_db
def test_granular_hr_can_open_original_person_and_unprivileged_requests_are_rejected(
    formal_case,
    client,
    settings,
):
    _, row, candidate, _ = formal_case
    prepare(formal_case)
    activate(formal_case)
    materials(formal_case)
    activate_granular_permissions()
    hr, operator = create_ready_actor(settings, suffix="registration")
    outsider, outsider_person = create_ready_actor(settings, suffix="other-registration")
    for code in (
        "hr.view_people",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_candidate_scope",
    ):
        grant_operation(operator, code)
    for code in ("hr.view_people", "hr.view_onboarding_cases", "hr.create_person"):
        grant_operation(outsider_person, code)

    def use_actor(user):
        # This HTTP test client and both identities exist only inside the isolated test database.
        client.force_login(user)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
        session["iam_auth_version"] = user.auth_version
        session.save()

    url = f"/api/v1/hr/onboarding-cases/{row.pk}/registration/retry"
    row.refresh_from_db()
    body = {"expected_version": row.updated_at.isoformat()}
    assert client.post(url, body, content_type="application/json").status_code == 401
    use_actor(outsider)
    assert client.post(url, body, content_type="application/json").status_code == 404
    use_actor(hr)
    assert client.post(url, body, content_type="application/json").status_code == 403
    grant_operation(operator, "hr.create_person")
    assert (
        client.post(
            url, {**body, "employee_no": "MCE00009999"}, content_type="application/json"
        ).status_code
        == 422
    )
    stale = {"expected_version": (row.updated_at - timedelta(seconds=1)).isoformat()}
    assert client.post(url, stale, content_type="application/json").status_code == 409
    result = client.post(url, body, content_type="application/json")
    assert result.status_code == 200, result.content
    person_id = result.json()["person_id"]
    checklist = client.get("/api/v1/hr/onboarding-samples", {"person_id": person_id})
    assert checklist.status_code == 200
    [row_view] = checklist.json()
    assert row_view["id"] == row.pk and row_view["formal_registration"]["person_id"] == person_id
    assert row_view["registration_completed"] and row_view["contract_status"] == "unknown"
    response = client.get(f"/api/v1/hr/people/{person_id}")
    assert response.status_code == 200
    detail = response.json()
    assert row_view["employee_no"] == detail["employee_no"] == candidate.details["employee_no"]
    assert row_view["person_name"] == detail["name"]
    assert detail["name"] == "入职验证人员" and detail["employment_status"] == "PENDING_ONBOARDING"


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_manual_and_recovery_create_one_person(formal_case, monkeypatch):
    hr, row, candidate, _ = formal_case
    assert connection.vendor == "postgresql"
    # Simulate a process stopping after the facts and durable due marker were committed.
    with monkeypatch.context() as patch:
        patch.setattr(services, "process_formal_onboarding_registration", Mock())
        prepare(formal_case)
        activate(formal_case)
        materials(formal_case)
    row.refresh_from_db()
    assert row.registration_due_at and row.person_id is None
    version = row.updated_at
    gate = Barrier(3)

    def run(manual):
        close_old_connections()
        try:
            gate.wait(timeout=15)
            return services.process_formal_onboarding_registration(
                row.pk,
                actor=hr if manual else None,
                expected_version=version if manual else None,
            )
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, [True, False, True]))
    person = Person.objects.get(employee_no=candidate.details["employee_no"])
    assert results[0]["person_id"] == results[2]["person_id"] == person.pk
    assert EmploymentAssignment.objects.filter(person=person).count() == 1
    assert not services.recover_formal_onboarding_registrations()


def signing_observation(case, **overrides):
    _, row, candidate, _ = case
    values = dict(
        source_record_key="feishu-signing:isolated:rec1",
        candidate_source=candidate.formal_source.source,
        task_id="muchen-task-current",
        flow_status="已完成",
        recruitment_number=row.details["recruitment_number"],
        employee_no=candidate.details["employee_no"],
        observed_at=timezone.now(),
    )
    return services.apply_formal_onboarding_signing_result(**{**values, **overrides})


def register_facts(case):
    prepare(case)
    activate(case)
    materials(case)
    hr, row, _, _ = case
    assert retry(hr, row)["state"] == "registered"
    row.refresh_from_db()


@pytest.mark.django_db
@pytest.mark.parametrize("sign_first", [True, False])
def test_signing_table_and_registration_complete_in_either_order(formal_case, sign_first):
    hr, row, _, _ = formal_case
    if sign_first:
        assert signing_observation(formal_case) == "signed"
        view = services.list_local_onboarding_accounts(hr)[0]
        assert view["contract_status"] == "signed" and not view["registration_completed"]
        assert not PendingOnboarding.objects.filter(pk=row.pk, person__isnull=False).exists()
    register_facts(formal_case)
    if not sign_first:
        assert row.person.employment_status == "PENDING_ONBOARDING"
        assert signing_observation(formal_case) == "signed"
    assert signing_observation(formal_case) == "unchanged"
    row.refresh_from_db()
    receipt = OnboardingSigningReceipt.objects.get(onboarding=row)
    assert row.person.employment_status == "EMPLOYED" and receipt.applied_at
    view = services.list_local_onboarding_accounts(hr)[0]
    assert view["registration_completed"] and view["contract_status"] == "signed"
    assert (
        view["contract_launch"]["task_id"] == receipt.task_id
        and view["signing_table_lookup_missing"] is False
    )
    assert (
        BusinessOperation.objects.filter(
            action="onboarding.signing_table_applied", object_id=str(row.pk)
        ).count()
        == 1
    )
    assert not EmploymentContract.objects.exists()


@pytest.mark.django_db
def test_missing_lookup_requires_original_task_and_mce_and_conflicts_preserve_trusted_result(
    formal_case,
):
    hr, row, candidate, _ = formal_case
    assert signing_observation(formal_case, recruitment_number="") == "review"
    assert signing_observation(formal_case, candidate_source="other-company") == "review"
    assert signing_observation(formal_case, employee_no="MCE00009999") == "review"
    assert signing_observation(formal_case, flow_status="个人已签署") == "unknown"
    assert not OnboardingSigningReceipt.objects.exists()
    first = timezone.now()
    assert signing_observation(formal_case, flow_status="签署中", observed_at=first) == "unsigned"
    assert signing_observation(formal_case, recruitment_number="", task_id="other-task") == "review"
    assert (
        signing_observation(
            formal_case, recruitment_number="", source_record_key="feishu-signing:other:row"
        )
        == "review"
    )
    assert (
        signing_observation(formal_case, recruitment_number="", employee_no="MCE00009999")
        == "review"
    )
    assert signing_observation(formal_case, observed_at=first - timedelta(minutes=1)) == "stale"
    assert signing_observation(formal_case, recruitment_number="") == "signed"
    assert signing_observation(formal_case, flow_status="签署中") == "unchanged"
    assert signing_observation(formal_case, flow_status="未知状态") == "unknown"
    view = services.list_local_onboarding_accounts(hr)[0]
    assert view["signing_table_lookup_missing"] is True and view["contract_status"] == "signed"
    assert view["employee_no"] == candidate.details["employee_no"]
    assert not row.person_id


@pytest.mark.django_db
@pytest.mark.parametrize(
    "stop", ["abandoned", "terminated", "declined", "leaving", "left", "superseded"]
)
def test_late_receipt_does_not_reinstate_a_stopped_case(formal_case, stop):
    _, row, _, _ = formal_case
    register_facts(formal_case)
    assert signing_observation(formal_case, flow_status="签署中") == "unsigned"
    if stop in {"leaving", "left"}:
        Person.objects.filter(pk=row.person_id).update(employment_status=stop.upper())
    elif stop == "superseded":
        PendingOnboarding.objects.create(person_id=row.person_id)
    else:
        if stop == "abandoned":
            row.details["feishu_account"]["activation_timeout"] = "abandoned"
        elif stop == "terminated":
            row.details["training_terminated_at"] = timezone.now().isoformat()
        else:
            row.details["hr_preparation"]["hiring_intent"] = "DECLINED"
        row.save(update_fields=["details"])
    assert signing_observation(formal_case) == "review"
    row.refresh_from_db()
    assert row.signing_receipt.state == "unsigned" and row.signing_receipt.applied_at is None
    assert row.person.employment_status == (
        stop.upper() if stop in {"leaving", "left"} else "PENDING_ONBOARDING"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("employment_status", "status"),
    [("EMPLOYED", "ACTIVE"), ("LEAVING", "ACTIVE"), ("LEFT", "ACTIVE"), ("LEFT", "INACTIVE")],
)
def test_direct_formal_result_requires_company_task_completion_and_resumes_archive(
    formal_case, monkeypatch, employment_status, status
):
    from io import BytesIO

    from pypdf import PdfWriter

    from modules.integration.direct_contract_types import DirectContractResult

    hr, row, _, _ = formal_case
    register_facts(formal_case)
    task = "formal-direct-task"
    ref = "formal-direct-reference"
    contract = EmploymentContract.objects.create(
        details={
            "source": "fadada_direct",
            "state": "launched",
            "task_id": task,
            "reference": ref,
            "onboarding_id": row.pk,
            "person_id": row.person_id,
        }
    )
    row.details = {**row.details, "direct_contract_id": contract.pk}
    row.save(update_fields=["details"])
    provider = Mock()
    monkeypatch.setattr(integration, "get_direct_contract_provider", lambda: provider)

    def run(status, *, task_id=task, owner=None, complete=None):
        provider.read_result.return_value = DirectContractResult(
            task_id,
            row.person_id if owner is None else owner,
            ref,
            status,
            timezone.now(),
            task_completed=complete,
        )
        return services.process_direct_onboarding_contract(row.pk, followup_only=True)

    assert run("部分签署") == "needs_review"
    assert run("已完成", task_id="wrong") == "needs_review"
    assert run("已完成", owner=row.person_id + 1) == "needs_review"
    assert run("已完成", complete=False) == "needs_review"
    row.refresh_from_db()
    assert row.person.employment_status == "PENDING_ONBOARDING"
    provider.read_signed_pdf.return_value = None
    assert run("已完成") == "signed"
    row.refresh_from_db()
    contract.refresh_from_db()
    assert (
        row.person.employment_status == "EMPLOYED"
        and contract.details["archive_issue"] == "file_missing"
    )
    assert services.list_local_onboarding_accounts(hr)[0]["contract_status"] == "signed"
    signed_at = contract.details["signed_at"]
    Person.objects.filter(pk=row.person_id).update(
        employment_status=employment_status, status=status
    )
    provider.read_signed_pdf.reset_mock()
    assert run("已完成", task_id="wrong") == "needs_review"
    assert run("已完成", owner=row.person_id + 1) == "needs_review"
    provider.read_signed_pdf.assert_not_called()
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=80, height=100)
    writer.write(stream)
    provider.read_signed_pdf.return_value = stream.getvalue()
    assert run("部分签署" if employment_status == "EMPLOYED" else "已完成") == "archived"
    contract.refresh_from_db()
    assert contract.details["pdf_path"] and contract.details["signed_at"] == signed_at
    assert not contract.details["archive_issue"]
    row.refresh_from_db()
    assert (row.person.employment_status, row.person.status) == (employment_status, status)
    assert row.details["direct_contract_id"] == contract.pk
    provider.read_signed_pdf.assert_called_once_with(task)
    provider.launch.assert_not_called()


@pytest.mark.django_db
def test_formal_relaunch_keeps_unsigned_history_and_accepts_only_new_task(
    formal_case, monkeypatch, django_user_model
):
    from modules.integration.direct_contract_types import (
        DirectContractPreparation,
        DirectContractResult,
    )

    _, row, _, _ = formal_case
    register_facts(formal_case)
    actor = django_user_model.objects.create_superuser(username="formal-retry")
    provider = Mock()
    provider.prepare.return_value = DirectContractPreparation(
        person_id=row.person_id,
        account_activated=True,
        materials_ready=True,
        configuration_verified=True,
        existing_task=False,
        template_payload={"signTemplateId": "formal"},
    )
    provider.launch.side_effect = ["task-A", "task-B"]
    provider.read_signed_pdf.return_value = None
    monkeypatch.setattr(integration, "get_direct_contract_provider", lambda: provider)

    def poll(task, status, completed=False):
        contract = EmploymentContract.objects.get(details__onboarding_id=row.pk)
        provider.read_result.return_value = DirectContractResult(
            task,
            row.person_id,
            contract.details["reference"],
            status,
            timezone.now() if completed else None,
            task_completed=completed,
        )
        return services.process_direct_onboarding_contract(row.pk, followup_only=True)

    assert services.process_direct_onboarding_contract(row.pk) == "launched"
    assert signing_observation(formal_case, task_id="task-A", flow_status="签署中") == "unsigned"
    assert poll("task-A", "abolishing") == "launched"
    with pytest.raises(HttpError, match="明确终止"):
        services.retry_terminal_direct_contract(actor, row.pk, reason="作废中")
    assert poll("task-A", "revoked") == "needs_review"
    assert signing_observation(formal_case, task_id="task-A") == "review"
    services.retry_terminal_direct_contract(actor, row.pk, reason="已撤销")
    assert services.process_direct_onboarding_contract(row.pk) == "launched"
    assert signing_observation(formal_case, task_id="task-A") == "review"
    row.refresh_from_db()
    assert row.person.employment_status == "PENDING_ONBOARDING"
    assert poll("task-B", "已完成", True) == "signed"
    assert (
        signing_observation(
            formal_case, task_id="task-B", source_record_key="feishu-signing:isolated:rec2"
        )
        == "signed"
    )
    row.refresh_from_db()
    assert row.person.employment_status == "EMPLOYED"
    assert row.signing_receipt.task_id == "task-B"
    old = OnboardingSigningReceipt.objects.get(task_id="task-A")
    assert old.state == "unsigned" and old.superseded_at and not old.applied_at
    assert provider.launch.call_count == 2


@pytest.mark.django_db
def test_application_failure_rolls_back_signature_and_person_and_can_retry(
    formal_case, monkeypatch
):
    from modules.hr.use_cases import formal_onboarding_signing

    register_facts(formal_case)
    _, row, _, _ = formal_case
    actual = formal_onboarding_signing.record_business_operation

    def fail_applied(**kwargs):
        if kwargs["action"] == "onboarding.signing_table_applied":
            raise DatabaseError("isolated transaction failure")
        return actual(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(formal_onboarding_signing, "record_business_operation", fail_applied)
        with pytest.raises(DatabaseError):
            signing_observation(formal_case)
    row.refresh_from_db()
    assert (
        row.person.employment_status == "PENDING_ONBOARDING"
        and not OnboardingSigningReceipt.objects.exists()
    )
    assert signing_observation(formal_case) == "signed"
    row.refresh_from_db()
    assert row.person.employment_status == "EMPLOYED" and row.signing_receipt.applied_at


@pytest.mark.django_db(transaction=True)
def test_concurrent_signature_and_registration_apply_once(formal_case, monkeypatch):
    hr, row, candidate, _ = formal_case
    with monkeypatch.context() as patch:
        patch.setattr(services, "process_formal_onboarding_registration", Mock())
        prepare(formal_case)
        activate(formal_case)
        materials(formal_case)
    row.refresh_from_db()
    gate = Barrier(2)

    def run(sign):
        close_old_connections()
        try:
            gate.wait(timeout=15)
            if sign:
                return signing_observation(formal_case)
            return services.process_formal_onboarding_registration(
                row.pk, actor=hr, expected_version=row.updated_at
            )
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(run, [True, False]))
    assert outputs[0] == "signed" and outputs[1]["state"] == "registered"
    row.refresh_from_db()
    assert row.person.employment_status == "EMPLOYED" and row.signing_receipt.applied_at
    assert Person.objects.filter(employee_no=candidate.details["employee_no"]).count() == 1
    assert (
        BusinessOperation.objects.filter(
            action="onboarding.signing_table_applied", object_id=str(row.pk)
        ).count()
        == 1
    )


@pytest.mark.django_db
def test_preparation_persists_confirmed_employment_type_to_registered_person(formal_case):
    hr, row, candidate, facts = formal_case
    prep_result = services.save_onboarding_preparation(
        hr,
        row.pk,
        OnboardingPreparationInput(
            expected_version=row.updated_at,
            reason="确认在校实习生身份",
            employment_type="在校实习生",
            **facts,
        ),
    )
    assert prep_result["employment_type"] == "STUDENT_INTERN"
    assert prep_result["contract_type"] == "实习生协议"
    activate(formal_case)
    materials(formal_case)
    row.refresh_from_db()
    outcome = services.process_formal_onboarding_registration(
        row.pk, actor=hr, expected_version=row.updated_at
    )
    assert outcome["state"] == "registered"
    person = Person.objects.get(pk=outcome["person_id"])
    assert person.employment_type == "STUDENT_INTERN"
    assert person.employee_no == candidate.details["employee_no"]
