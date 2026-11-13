from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr import services
from modules.hr.candidate_sample_schemas import LocalOnboardingRegistrationInput
from modules.hr.models import Candidate, EmploymentContract, PendingOnboarding, Person
from modules.organization.models import Organization, Position, WorkLocation


@pytest.mark.django_db
def test_local_workflows_are_disabled_without_sample_configuration(settings):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = False
    with pytest.raises(HttpError) as error:
        services.simulate_local_contract_launch(None, 1, action="launch")
    assert error.value.status_code == 404
    with pytest.raises(HttpError) as error:
        services.simulate_local_contract_receipt(None, 1, signed=True)
    assert error.value.status_code == 404


@pytest.mark.django_db
def test_part_time_sample_can_receive_missing_number_without_entering_training(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="part-time-number-test")
    services.confirm_candidate_samples(actor, ["sample-23"], recruitment_number="DEMO-PT")
    row = services.local_training_candidates(actor)[0]
    assert row["recruitment_number"] == "DEMO-PT"
    assert row["number_verified"]
    assert not row["can_edit"]
    with pytest.raises(HttpError, match="岗位核对或分流"):
        services.record_local_training_pass(actor, row["id"], day=1)


@pytest.mark.django_db
def test_local_candidate_can_fill_missing_recruitment_number(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="candidate-number-test")
    candidate = Candidate.objects.create(source_key="local-candidate-sample:missing-number")
    Candidate.objects.create(
        source_key="local-candidate-sample:existing-number",
        details={"recruitment_number": "DEMO-USED"},
    )
    verify = services.verify_local_recruitment_number
    with pytest.raises(HttpError, match="招聘编号重复"):
        verify(actor, candidate.pk, recruitment_number="DEMO-USED")
    verify(actor, candidate.pk, recruitment_number=" DEMO-NEW ")
    candidate.refresh_from_db()
    assert candidate.details["recruitment_number"] == "DEMO-NEW"
    assert candidate.details["recruitment_link"] == "ready"
    with pytest.raises(HttpError, match="已有招聘编号"):
        verify(actor, candidate.pk, recruitment_number="DEMO-OTHER")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("day", "outcome", "data", "amount"),
    [
        (1, "eliminated", {"subsidy_days": "0.8"}, 64),
        (2, "eliminated", {"subsidy_days": "1.8"}, 144),
        (2, "reserve", {"reserve_requirement": "等待项目安排"}, None),
    ],
)
def test_local_training_assessment_does_not_create_onboarding(
    settings, django_user_model, day, outcome, data, amount
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="local-assessment-test")
    candidate = Candidate.objects.create(
        source_key="local-feishu-copy:tblsIL8VdEDP5xVA:rec-assessment"
    )
    if day == 2:
        services.record_local_training_pass(actor, candidate.pk, day=1)
    submit = services.record_local_training_pass
    result = submit(actor, candidate.pk, day=day, outcome=outcome, **data)
    assert submit(actor, candidate.pk, day=day, outcome=outcome, **data) == result
    assert result.get("subsidy_amount") == amount
    row = services.local_training_candidates(actor)[0]
    assert row["day_one_outcome" if day == 1 else "day_two_outcome"] == outcome
    assert row["reserve_requirement"] == data.get("reserve_requirement")
    with pytest.raises(HttpError):
        submit(actor, candidate.pk, day=2)
    assert not PendingOnboarding.objects.exists()


@pytest.mark.django_db
def test_training_pass_creates_one_onboarding_case(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="local-training-test")
    candidate = Candidate.objects.create(
        source_key="local-feishu-copy:tblsIL8VdEDP5xVA:rec-training",
        details={
            "recruitment_number": "DEMO-TRAINING",
            "recruitment_link": "incomplete",
            "project": "培训演示项目",
        },
    )

    with pytest.raises(HttpError):
        services.record_local_training_pass(actor, candidate.pk, day=2)
    assert services.record_local_training_pass(actor, candidate.pk, day=1)["onboarding_id"] is None
    with pytest.raises(HttpError):
        services.record_local_training_pass(actor, candidate.pk, day=2)
    assert not PendingOnboarding.objects.exists()

    services.verify_local_recruitment_number(actor, candidate.pk)
    assert services.local_training_candidates(actor)[0]["number_verified"] is True
    result = services.record_local_training_pass(actor, candidate.pk, day=2)
    assert services.record_local_training_pass(actor, candidate.pk, day=2) == result
    assert PendingOnboarding.objects.count() == 1
    assert PendingOnboarding.objects.get(pk=result["onboarding_id"]).details == {
        "local_training_candidate_id": candidate.pk,
        "recruitment_number": "DEMO-TRAINING",
        "training_passed_date": result["passed_date"],
        "local_account": {"status": "pending"},
    }

    onboarding_id = result["onboarding_id"]
    with pytest.raises(HttpError):
        services.record_local_account_result(
            actor, onboarding_id, account_id="demo", activated=True
        )
    with pytest.raises(HttpError, match="企业飞书账号未激活"):
        services.simulate_local_contract_launch(actor, onboarding_id, action="launch")
    created = services.record_local_account_result(actor, onboarding_id, account_id="demo")
    assert created["status"] == "created"
    assert services.record_local_account_result(actor, onboarding_id, account_id="demo") == created
    with pytest.raises(HttpError):
        services.record_local_account_result(actor, onboarding_id, account_id="different")
    activated = services.record_local_account_result(
        actor, onboarding_id, account_id="demo", activated=True
    )
    assert activated["status"] == "activated"
    assert activated["created_at"] == created["created_at"]
    assert (
        services.record_local_account_result(actor, onboarding_id, account_id="demo") == activated
    )

    assert services.list_local_onboarding_accounts(actor) == [
        {
            "id": onboarding_id,
            "recruitment_number": "DEMO-TRAINING",
            "person_name": None,
            "employee_no": None,
            "project": "培训演示项目",
            "hiring_confirmed": False,
            "registration_completed": False,
            "training_passed_date": result["passed_date"],
            "account": activated,
            "contract_status": "unknown",
            "recruitment_link_verified": False,
            "registration_blockers": (
                "hiring_intent",
                "personal_data",
                "identity",
                "department",
                "position",
                "work_location",
                "manager",
            ),
            "contract_launch": {
                "status": "pending",
                "task_id": None,
                "missing": ["合同测试资料未准备"],
            },
            "can_simulate": True,
        }
    ]

    with pytest.raises(HttpError, match="合同测试资料未准备"):
        services.simulate_local_contract_launch(actor, onboarding_id, action="launch")
    services.simulate_local_contract_launch(actor, onboarding_id, action="prepare")
    launched = services.simulate_local_contract_launch(actor, onboarding_id, action="launch")
    assert launched == {
        "status": "launched",
        "task_id": f"demo-contract-{onboarding_id}",
        "missing": [],
    }
    assert (
        services.simulate_local_contract_launch(actor, onboarding_id, action="launch") == launched
    )
    contract = EmploymentContract.objects.get()
    assert contract.details["task_id"] == launched["task_id"]
    assert contract.details["onboarding_id"] == onboarding_id
    assert contract.details["signing_status"] == "unknown"

    timed_out = PendingOnboarding.objects.get(pk=onboarding_id)
    timed_out.pk = None
    # 即使招聘编号相同，另一份办理也不能写入这份合同。
    timed_out.save(force_insert=True)
    with pytest.raises(HttpError, match="合同任务与本次入职办理的关联待核对"):
        services.simulate_local_contract_receipt(actor, timed_out.pk, signed=True)
    contract.refresh_from_db()
    assert contract.details["signing_status"] == "unknown"

    timed_out.details = {**timed_out.details, "local_contract_launch": {"sample_data_ready": True}}
    timed_out.save(update_fields=["details"])
    timeout = services.simulate_local_contract_launch(actor, timed_out.pk, action="timeout")
    assert timeout == {"status": "needs_review", "task_id": None, "missing": []}
    assert services.simulate_local_contract_launch(actor, timed_out.pk, action="launch") == timeout
    with pytest.raises(HttpError, match="合同发起结果待核对"):
        services.simulate_local_contract_receipt(actor, timed_out.pk, signed=True)

    assert services.simulate_local_contract_receipt(actor, onboarding_id, signed=False) == {
        "contract_status": "unsigned",
    }
    assert services.simulate_local_contract_receipt(actor, onboarding_id, signed=True) == {
        "contract_status": "signed",
    }
    contract.refresh_from_db()
    assert contract.details["signing_status"] == "signed"
    signed_at = contract.updated_at
    assert services.simulate_local_contract_receipt(actor, onboarding_id, signed=False) == {
        "contract_status": "signed",
    }
    assert services.simulate_local_contract_receipt(actor, onboarding_id, signed=True) == {
        "contract_status": "signed",
    }
    contract.refresh_from_db()
    assert contract.updated_at == signed_at
    assert EmploymentContract.objects.count() == 1
    rows = {row["id"]: row for row in services.list_local_onboarding_accounts(actor)}
    assert rows[onboarding_id]["contract_status"] == "signed"
    assert rows[timed_out.pk]["contract_status"] == "unknown"
    assert services.list_local_onboarding_contracts(actor) == [
        {
            "id": None,
            "onboarding_id": timed_out.pk,
            "person_name": None,
            "recruitment_number": "DEMO-TRAINING",
            "task_id": None,
            "launch_status": "needs_review",
            "contract_status": "unknown",
        },
        {
            "id": contract.pk,
            "onboarding_id": onboarding_id,
            "person_name": None,
            "recruitment_number": "DEMO-TRAINING",
            "task_id": launched["task_id"],
            "launch_status": "launched",
            "contract_status": "signed",
        },
    ]
    for _ in range(2):
        services.simulate_local_onboarding_account(actor, onboarding_id, stage="confirm_hiring")
    rows = {row["id"]: row for row in services.list_local_onboarding_accounts(actor)}
    assert "hiring_intent" not in rows[onboarding_id]["registration_blockers"]
    assert "personal_data" in rows[onboarding_id]["registration_blockers"]
    for _ in range(2):
        services.simulate_local_onboarding_account(actor, onboarding_id, stage="verify_materials")
    rows = {row["id"]: row for row in services.list_local_onboarding_accounts(actor)}
    assert rows[onboarding_id]["recruitment_link_verified"] is True
    assert rows[onboarding_id]["registration_blockers"] == (
        "personal_data",
        "identity",
        "department",
        "position",
        "work_location",
        "manager",
    )
    assert rows[onboarding_id]["registration_completed"] is False
    assert PendingOnboarding.objects.get(pk=onboarding_id).person_id is None

    settings.DEBUG = True
    company = Organization.objects.create(
        organization_code="ONBOARDING-TEST",
        organization_name="测试公司",
        organization_type="COMPANY",
    )
    department = Organization.objects.create(
        organization_code="ONBOARDING-DEP", organization_name="测试部门", company=company
    )
    position = Position.objects.create(
        position_code="ONBOARDING-POS",
        position_name="测试岗位",
        company=company,
        department=department,
    )
    manager = Person.objects.create(name="测试经理", company=company, employment_status="EMPLOYED")
    location = WorkLocation.objects.create(
        code="ONBOARDING-LOC",
        name="测试地点",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=actor,
    )
    payload = LocalOnboardingRegistrationInput(
        employee_no="MCE99999001",
        name="本地入职测试",
        department_id=department.pk,
        position_id=position.pk,
        work_location_id=location.pk,
        manager_id=manager.pk,
        materials_confirmed=True,
        identity_confirmed=True,
    )
    register = services.register_local_onboarding_person
    with pytest.raises(HttpError):
        register(actor, timed_out.pk, payload)
    assert not Person.objects.filter(employee_no=payload.employee_no).exists()
    onboarding = PendingOnboarding.objects.get(pk=onboarding_id)
    onboarding.details = {**onboarding.details, "local_contract_status": "unsigned"}
    onboarding.save(update_fields=["details"])
    result = register(actor, onboarding_id, payload)
    assert register(actor, onboarding_id, payload) == result
    person = Person.objects.get(pk=result["person_id"])
    assert person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
    assert person.work_location_ref_id == location.pk
    assert Person.objects.filter(employee_no=payload.employee_no).count() == 1
    onboarding.refresh_from_db()
    assert onboarding.person_id == person.pk
    assert not next(
        row for row in services.list_local_onboarding_accounts(actor) if row["id"] == onboarding_id
    )["registration_blockers"]
    services.simulate_local_contract_receipt(actor, onboarding_id, signed=True)
    person.refresh_from_db()
    assert person.employment_status == Person.EmploymentStatus.EMPLOYED
    person.employment_status = Person.EmploymentStatus.LEFT
    person.save(update_fields=["employment_status"])
    services.simulate_local_contract_receipt(actor, onboarding_id, signed=True)
    person.refresh_from_db()
    assert person.employment_status == Person.EmploymentStatus.LEFT

    from django.contrib.auth.models import Permission

    restricted = django_user_model.objects.create_user(username="onboarding-outside-scope")
    restricted.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=["view_pendingonboarding", "change_pendingonboarding"],
        )
    )
    assert all(
        row["id"] != onboarding_id for row in services.list_local_onboarding_accounts(restricted)
    )
    with pytest.raises(HttpError, match="未找到本地入职清单"):
        services.simulate_local_contract_receipt(restricted, onboarding_id, signed=True)


@pytest.mark.django_db
def test_local_activation_timeout_is_retained_after_late_activation(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="local-timeout-test")
    candidate = Candidate.objects.create(
        source_key="local-feishu-copy:tblsIL8VdEDP5xVA:rec-timeout"
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": candidate.pk}
    )
    check = services.simulate_local_onboarding_account
    assert check(actor, onboarding.pk, stage="check_timeout")["activation_check"] == "review"
    check(actor, onboarding.pk, stage="create")
    assert check(actor, onboarding.pk, stage="check_timeout")["activation_check"] == "continue"

    onboarding.refresh_from_db()
    onboarding.details["local_account"]["created_at"] = (
        timezone.now() - timedelta(hours=73)
    ).isoformat()
    onboarding.save(update_fields=["details"])
    abandoned = check(actor, onboarding.pk, stage="check_timeout")
    assert abandoned["activation_check"] == "abandoned"
    assert check(actor, onboarding.pk, stage="check_timeout") == abandoned

    activated = check(actor, onboarding.pk, stage="activate")
    assert activated["status"] == "activated"
    assert activated["abandoned_at"] == abandoned["abandoned_at"]
    blockers = services.list_local_onboarding_accounts(actor)[0]["registration_blockers"]
    assert "abandoned" in blockers
    with pytest.raises(HttpError, match="已判定放弃入职"):
        check(actor, onboarding.pk, stage="confirm_hiring")
    assert "account_activation" not in blockers
    assert check(actor, onboarding.pk, stage="check_timeout") == activated
