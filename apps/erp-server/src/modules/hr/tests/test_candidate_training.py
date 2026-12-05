from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Customer, Project
from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.candidate_sample_schemas import LocalOnboardingRegistrationInput
from modules.hr.models import (
    Candidate,
    EmploymentContract,
    OnboardingAccountRequest,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
    TrainingAccountExit,
)
from modules.hr.onboarding_policy import ContractSigningEvidence
from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
from modules.hr.use_cases.local_onboarding_account import apply_local_contract_evidence
from modules.iam.models import LoginGrant, UserPersonLink
from modules.organization.models import CompanyCalendarDay, Organization, Position, WorkLocation
from modules.payroll.models import TrainingSubsidyPayable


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
def test_formal_onboarding_keeps_business_actions_without_mock_writes(settings, django_user_model):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    actor = django_user_model.objects.create_superuser(username="formal-onboarding")
    candidate = Candidate.objects.create(
        source_key=COPY_SOURCE_PREFIX + "formal-source",
        details={"name": "待入职人员", "recruitment_number": "R-1"},
    )
    Candidate.objects.create(source_key="local-candidate-sample:sample-1")
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": candidate.pk})

    assert [item["id"] for item in services.local_training_candidates(actor)] == [candidate.pk]
    result = services.list_local_onboarding_accounts(actor)[0]
    assert result["person_name"] == "待入职人员"
    assert result["can_manage"]
    assert not result["can_simulate"]
    services.simulate_local_onboarding_account(actor, row.pk, stage="confirm_hiring")
    row.refresh_from_db()
    assert row.details["local_hiring_confirmed_at"]
    for operation in (
        lambda: services.confirm_candidate_samples(actor, ["sample-1"]),
        lambda: services.simulate_local_onboarding_account(actor, row.pk, stage="create"),
        lambda: services.simulate_local_contract_launch(actor, row.pk, action="prepare"),
        lambda: services.simulate_local_contract_receipt(actor, row.pk, signed=True),
    ):
        with pytest.raises(HttpError) as error:
            operation()
        assert error.value.status_code == 404
    row.refresh_from_db()
    assert "local_account" not in row.details
    assert "local_contract_status" not in row.details


@pytest.mark.django_db
def test_person_recruitment_source_exposes_confirmed_candidate_snapshot_fields(
    settings, django_user_model
):
    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_SIMULATION_ENABLED = False
    actor = django_user_model.objects.create_superuser(username="recruitment-source-fields")
    candidate = Candidate.objects.create(
        source_key=COPY_SOURCE_PREFIX + "source-fields",
        details={
            "name": "招聘来源人员",
            "recruitment_number": "R-SOURCE-1",
            "project": "数据标注项目",
            "recruiter": "招聘联络员",
            "role": "数据标注员",
            "work_location": "线上",
            "department": "交付部",
            "arrival_date": "2026-11-19",
            "local_training": {"schedule": {"day_one": "2026-11-19", "day_two": "2026-11-20"}},
        },
    )
    PendingOnboarding.objects.create(
        details={
            "local_training_candidate_id": candidate.pk,
            "recruitment_number": "R-SOURCE-1",
        }
    )

    row = services.list_local_onboarding_accounts(actor)[0]

    assert {
        key: row[key]
        for key in ("recruiter", "role", "work_location", "department", "arrival_date")
    } == {
        "recruiter": "招聘联络员",
        "role": "数据标注员",
        "work_location": "线上",
        "department": "交付部",
        "arrival_date": "2026-11-19",
    }
    assert row["training_schedule"]["day_one"] == "2026-11-19"
    assert row["training_schedule"]["day_two"] == "2026-11-20"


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
        (1, "eliminated", {"subsidy_days": "0"}, 0),
        (1, "eliminated", {"subsidy_days": "0.8"}, 64),
        (2, "eliminated", {"subsidy_days": "1.8"}, 144),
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
    if amount is not None:
        payable = TrainingSubsidyPayable.objects.get(candidate=candidate)
        assert payable.amount == row["training_subsidy"]["money"]["amount"] == amount
        assert len(payable.revisions) == 1
    else:
        assert not TrainingSubsidyPayable.objects.exists()
    if day == 1:
        # 逐日评定：第二天可独立登记，不再要求先评第一天。
        assert submit(actor, candidate.pk, day=2)["outcome"] == "passed"
    else:
        # 同日已有结果时，不同结果须走人事更正流程。
        with pytest.raises(HttpError, match="本日已有评定结果"):
            submit(actor, candidate.pk, day=2)
    assert not PendingOnboarding.objects.exists()


@pytest.mark.django_db
def test_new_legacy_training_reserve_result_is_rejected(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="reserve-disabled-test")
    candidate = Candidate.objects.create(source_key=f"{COPY_SOURCE_PREFIX}reserve-disabled")
    services.record_local_training_pass(actor, candidate.pk, day=1)
    with pytest.raises(HttpError, match="培训结果不适用于当前培训日"):
        services.record_local_training_pass(actor, candidate.pk, day=2, outcome="reserve")
    candidate.refresh_from_db()
    assert candidate.details["local_training"].get("day_2") is None


@pytest.mark.django_db
@pytest.mark.parametrize("issue", ["number_missing", "number_duplicate"])
def test_number_issue_preserves_second_day_result(settings, django_user_model, issue):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="training-number-issue")
    number = "TRAIN-NUMBER-ISSUE"
    matching_details = {"recruitment_number": number, "recruitment_link": "ready"}
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}number-issue",
        details=matching_details if issue == "number_duplicate" else {},
    )
    if issue == "number_duplicate":
        duplicate = Candidate.objects.create(source_key="another-source", details=matching_details)

    services.record_local_training_pass(actor, candidate.pk, day=1)
    saved = services.record_local_training_pass(actor, candidate.pk, day=2)
    assert saved["onboarding_link_issue"] == issue
    assert not PendingOnboarding.objects.exists()
    candidate.refresh_from_db()
    assert candidate.details["local_training"]["day_2"] == saved

    if issue == "number_duplicate":
        duplicate.status = "INACTIVE"
        duplicate.save(update_fields=["status"])
    services.verify_local_recruitment_number(actor, candidate.pk, recruitment_number=number)
    recovered = services.record_local_training_pass(actor, candidate.pk, day=2)
    assert recovered["passed_at"] == saved["passed_at"]
    assert recovered["onboarding_id"] is not None
    assert PendingOnboarding.objects.count() == 1


@pytest.mark.django_db
def test_training_pass_creates_one_onboarding_case(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="local-training-test")
    candidate = Candidate.objects.create(
        source_key="local-feishu-copy:tblsIL8VdEDP5xVA:rec-training",
        details={
            "recruitment_number": "DEMO-TRAINING",
            "recruitment_link": "incomplete",
            "name": "培训候选人",
            "project": "培训演示项目",
        },
    )

    # 逐日评定：第二天可先登记；编号未核验时不建入职清单。
    saved = services.record_local_training_pass(actor, candidate.pk, day=2)
    assert services.record_local_training_pass(actor, candidate.pk, day=1)["onboarding_id"] is None
    assert saved["onboarding_id"] is None
    assert saved["onboarding_link_issue"] == "number_unverified"
    assert not PendingOnboarding.objects.exists()

    services.verify_local_recruitment_number(actor, candidate.pk)
    row = services.local_training_candidates(actor)[0]
    assert row["number_verified"] is True
    assert row["onboarding_id"] is not None
    result = services.record_local_training_pass(actor, candidate.pk, day=2)
    assert result["onboarding_link_issue"] is None
    assert result["passed_at"] == saved["passed_at"]
    assert result["passed_date"] == saved["passed_date"]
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

    accounts = services.list_local_onboarding_accounts(actor)
    reminders = accounts[0].pop("anomalies")
    assert len(reminders) == 1
    assert reminders[0]["kind"] == "INTENT_UNCONFIRMED"
    assert reminders[0]["state"] == "OPEN"
    assert reminders[0]["recipient_role"] == "HR"
    assert reminders[0]["dispatches"][0]["state"] == "BLOCKED"
    assert accounts == [
        {
            "id": onboarding_id,
            "candidate_id": candidate.pk,
            "recruitment_number": "DEMO-TRAINING",
            "person_name": "培训候选人",
            "employee_no": None,
            "project": "培训演示项目",
            "recruiter": None,
            "role": None,
            "work_location": None,
            "department": None,
            "arrival_date": None,
            "training_schedule": {"issue": "arrival_date_missing"},
            "hiring_confirmed": False,
            "hiring_intent": None,
            "can_prepare": False,
            "material_check": {"state": "UNLINKED"},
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
                "missing": ["合同资料未准备"],
            },
            "training_terminated_at": None,
            "training_account_followup_required": False,
            "can_request_exit": True,
            "can_manage": True,
            "can_simulate": True,
        }
    ]

    with pytest.raises(HttpError, match="合同资料未准备"):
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

    def sync_sample(task_id, flow_status, recruitment_number="DEMO-TRAINING"):
        fields = {"沐晨法大大任务ID": task_id, "沐晨流程状态": flow_status}
        return apply_local_contract_evidence(
            actor,
            onboarding_id,
            evidence=ContractSigningEvidence(
                task_id=fields["沐晨法大大任务ID"],
                flow_status=fields["沐晨流程状态"],
                recruitment_number=recruitment_number,
            ),
        )

    task_id = launched["task_id"]
    for wrong_task, wrong_number in [
        ("", "DEMO-TRAINING"),
        (f"demo-contract-{timed_out.pk}", "DEMO-TRAINING"),
        (task_id, "OTHER-RECRUITMENT"),
    ]:
        assert sync_sample(wrong_task, "已完成", wrong_number) == {"contract_status": "unknown"}
    contract.refresh_from_db()
    assert contract.details["signing_status"] == "unknown"
    assert sync_sample(task_id, "签署中") == {"contract_status": "unsigned"}
    assert sync_sample(task_id, "已完成") == {"contract_status": "signed"}
    contract.refresh_from_db()
    assert contract.details["signing_status"] == "signed"
    signed_at = contract.updated_at
    assert sync_sample(task_id, "签署中") == {"contract_status": "signed"}
    assert sync_sample(task_id, "已完成") == {"contract_status": "signed"}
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
            "can_export_original": True,
            "execution": {
                "term_type": None,
                "starts_on": None,
                "ends_on": None,
                "termination_effective_on": None,
                "replacement_effective_on": None,
                "revision": 0,
                "state": "needs_review",
                "issue": "signature_unknown",
            },
        },
        {
            "id": contract.pk,
            "onboarding_id": onboarding_id,
            "person_name": None,
            "recruitment_number": "DEMO-TRAINING",
            "task_id": launched["task_id"],
            "launch_status": "launched",
            "contract_status": "signed",
            "can_export_original": True,
            "execution": {
                "term_type": None,
                "starts_on": None,
                "ends_on": None,
                "termination_effective_on": None,
                "replacement_effective_on": None,
                "revision": 0,
                "state": "needs_review",
                "issue": "term_type_missing",
            },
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
    options = services.local_registration_options
    assert [
        row["id"] for row in options(actor, onboarding_id, kind="departments", search="测试部门")
    ] == [department.pk]
    assert [
        row["id"]
        for row in options(actor, onboarding_id, kind="positions", department_id=department.pk)
    ] == [position.pk]
    assert [
        row["id"]
        for row in options(actor, onboarding_id, kind="managers", department_id=department.pk)
    ] == [manager.pk]
    assert [
        row["id"] for row in options(actor, onboarding_id, kind="work_locations", search="测试地点")
    ] == [location.pk]
    assert not options(actor, onboarding_id, kind="positions")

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
    candidate = Candidate.objects.get(pk=onboarding.details["local_training_candidate_id"])
    candidate.details = {
        **candidate.details,
        "local_training": {
            **candidate.details.get("local_training", {}),
            "schedule": {"day_one": "2026-11-20"},
        },
    }
    candidate.save(update_fields=["details"])
    result = register(actor, onboarding_id, payload)
    assert register(actor, onboarding_id, payload) == result
    person = Person.objects.get(pk=result["person_id"])
    onboarding.refresh_from_db()
    assert person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
    assert person.work_location_ref_id == location.pk
    assert (
        person.hire_date
        == person.probation_start_date
        == person.first_work_date
        == date(2026, 11, 20)
    )
    assert Person.objects.filter(employee_no=payload.employee_no).count() == 1
    assert onboarding.person_id == person.pk
    person_cases = services.list_local_onboarding_accounts(actor, person_id=person.pk)
    assert [row["id"] for row in person_cases] == [onboarding_id]
    assert not person_cases[0]["registration_blockers"]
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
    assert services.list_local_onboarding_accounts(restricted, person_id=person.pk) == []
    with pytest.raises(HttpError, match="未找到本地入职清单"):
        services.simulate_local_contract_receipt(restricted, onboarding_id, signed=True)


@pytest.mark.django_db
def test_third_day_assessment_uses_three_day_subsidy_and_can_onboard_early(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="third-day-assessment")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}third-day",
        details={"recruitment_number": "TRAIN-THIRD", "recruitment_link": "ready"},
    )

    # 第三天可独立登记淘汰，补贴上限按 3 个工作日。
    result = services.record_local_training_pass(
        actor, candidate.pk, day=3, outcome="eliminated", subsidy_days="2.5"
    )
    assert result["subsidy_amount"] == 200
    assert TrainingSubsidyPayable.objects.get(candidate=candidate).amount == 200
    with pytest.raises(HttpError):
        services.record_local_training_pass(
            actor, candidate.pk, day=3, outcome="eliminated", subsidy_days="3.5"
        )
    row = services.local_training_candidates(actor)[0]
    assert row["day_three_outcome"] == "eliminated"
    assert row["day_two_outcome"] == "eliminated"
    assert row["day_two_own_outcome"] is None
    for earlier_day in (1, 2):
        with pytest.raises(HttpError, match="第三天已评定结案"):
            services.record_local_training_pass(
                actor, candidate.pk, day=earlier_day, outcome="passed"
            )

    # 更正为通过即可提前进入职清单，不要求先评第一、第二天。
    corrected = services.record_local_training_pass(
        actor, candidate.pk, day=3, outcome="passed", correction_reason="复核通过"
    )
    assert corrected["onboarding_id"] is not None
    assert PendingOnboarding.objects.count() == 1
    row = services.local_training_candidates(actor)[0]
    assert row["day_three_outcome"] == "passed"
    assert row["day_two_outcome"] == "passed"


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


@pytest.mark.django_db
def test_hr_training_correction_terminates_unregistered_case_and_audits_subsidy(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="training-correction-hr")
    reviewer = django_user_model.objects.create_user(username="training-reviewer")
    reviewer.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="change_candidate")
    )
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}correction",
        details={"recruitment_number": "TRAIN-001", "recruitment_link": "ready"},
    )
    submit = services.record_local_training_pass
    submit(hr, candidate.pk, day=1)
    passed = submit(hr, candidate.pk, day=2)
    case = PendingOnboarding.objects.get(pk=passed["onboarding_id"])
    case.details = {**case.details, "local_account": {"status": "created"}}
    case.save(update_fields=["details"])
    correction = {
        "day": 2,
        "outcome": "eliminated",
        "subsidy_days": "0.8",
        "correction_reason": "复核原始评定",
    }
    with pytest.raises(PermissionDenied):
        submit(reviewer, candidate.pk, **correction)
    with pytest.raises(HttpError) as error:
        submit(hr, candidate.pk, **{**correction, "correction_reason": " "})
    assert error.value.status_code == 422

    member = Person.objects.create(name="Reviewed person")
    case.person = member
    case.save(update_fields=["person"])
    with pytest.raises(HttpError) as error:
        submit(hr, candidate.pk, **correction)
    assert error.value.status_code == 409
    case.person = None
    case.save(update_fields=["person"])

    corrected = submit(hr, candidate.pk, **correction)
    assert submit(hr, candidate.pk, **correction) == corrected
    assert corrected["subsidy_amount"] == 64
    assert corrected["onboarding_id"] == case.pk
    case.refresh_from_db()
    assert case.status == "TERMINATED"
    assert case.details["training_account_followup_required"] is True
    listed = services.list_local_onboarding_accounts(hr)[0]
    assert listed["training_terminated_at"]
    assert listed["can_simulate"] is False
    assert PendingOnboarding.objects.count() == 1

    audit = BusinessOperation.objects.get(
        action="candidate.training_corrected", object_id=candidate.pk
    )
    assert audit.reason == correction["correction_reason"]
    assert audit.before["training_outcome"] == "passed"
    assert audit.after["training_outcome"] == "eliminated"
    assert "subsidy_days" not in audit.after and "subsidy_amount" not in audit.after
    submit(hr, candidate.pk, **{**correction, "subsidy_days": "1.8"})
    entry = TrainingSubsidyPayable.objects.get(candidate=candidate)
    assert entry.amount == 144 and len(entry.revisions) == 2
    assert entry.revisions[-1]["before"]["amount"] == 64
    assert entry.revisions[-1]["after"]["amount"] == 144
    assert entry.revisions[-1]["reason"] == correction["correction_reason"]
    assert (
        services.local_training_candidates(hr)[0]["training_subsidy"]
        == (services.list_local_onboarding_accounts(hr)[0]["training_subsidy"])
    )
    entry.downstream_locked_at = timezone.now()
    entry.save(update_fields=["downstream_locked_at"])
    submit(hr, candidate.pk, **{**correction, "subsidy_days": "2"})
    entry.refresh_from_db()
    assert entry.amount == 144 and len(entry.revisions) == 2
    assert services.local_training_candidates(hr)[0]["training_subsidy"]["state"] == (
        "downstream_locked"
    )


@pytest.mark.django_db
@pytest.mark.parametrize("submission_first", [True, False])
def test_verified_onboarding_material_matches_regardless_of_arrival_order(
    settings, django_user_model, submission_first
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="materials-hr")
    receive = services.receive_verified_onboarding_material
    number = "TRAIN-MATERIAL-01"
    submission = {"source_submission_key": "offer-form:submission-1", "recruitment_number": number}
    if submission_first:
        receipt = receive(**submission)
        assert receipt.match_status == "PENDING"
        assert receipt.candidate_id is None
        assert not Candidate.objects.exists()
        assert not PendingOnboarding.objects.exists()

    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}materials",
        details={"recruitment_number": number},
    )
    services.verify_local_recruitment_number(actor, candidate.pk)
    if submission_first:
        receipt.refresh_from_db()
        assert receipt.candidate_id == candidate.pk
        assert receipt.onboarding_id is None

    services.record_local_training_pass(actor, candidate.pk, day=1)
    training = services.record_local_training_pass(actor, candidate.pk, day=2)
    receipt = receive(**submission)
    assert receipt.match_status == "MATCHED"
    assert receipt.candidate_id == candidate.pk
    assert receipt.onboarding_id == training["onboarding_id"]
    assert OnboardingMaterialReceipt.objects.count() == 1

    conflict = receive(**{**submission, "source_submission_key": "offer-form:submission-2"})
    receipt.refresh_from_db()
    for row in (receipt, conflict):
        assert row.match_status == "REVIEW"
        assert row.match_issue == "multiple_submissions"
        assert row.onboarding_id is None
    assert BusinessOperation.objects.filter(
        action="onboarding.material_match_changed", object_id=receipt.pk
    ).exists()


@pytest.mark.django_db
def test_onboarding_material_retains_missing_and_ambiguous_numbers_for_review():
    receive = services.receive_verified_onboarding_material
    missing = receive(source_submission_key="offer-form:missing", recruitment_number=None)
    assert missing.match_issue == "missing_number"
    for suffix in ("a", "b"):
        Candidate.objects.create(
            source_key=f"{COPY_SOURCE_PREFIX}{suffix}",
            details={"recruitment_number": "DUP-01", "recruitment_link": "ready"},
        )
    ambiguous = receive(source_submission_key="offer-form:duplicate", recruitment_number="DUP-01")
    assert ambiguous.match_status == "REVIEW"
    assert ambiguous.match_issue == "duplicate_recruitment_number"
    assert ambiguous.candidate_id is None
    with pytest.raises(ValueError, match="different recruitment number"):
        receive(source_submission_key="offer-form:duplicate", recruitment_number="OTHER")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("calendar_flags", "expected_day"),
    [
        ((False, False, True), "2026-11-09"),
        ((True,), "2026-11-07"),
        ((False, False, False, True), "2026-11-10"),
        ((None, False, True), None),
    ],
)
def test_training_uses_company_calendar_without_delaying_early_approval(
    settings, django_user_model, monkeypatch, calendar_flags, expected_day
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="training-calendar-hr")
    company = Organization.objects.create(
        organization_code="TRAIN-CALENDAR",
        organization_name="Training company",
        organization_type="COMPANY",
    )
    first_day = date(2026, 11, 6)
    for offset, flag in enumerate(calendar_flags, start=1):
        if flag is not None:
            CompanyCalendarDay.objects.create(
                company=company,
                day=first_day + timedelta(days=offset),
                is_working_day=flag,
                updated_by=actor,
            )
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}calendar",
        details={
            "arrival_date": first_day.isoformat(),
            "recruitment_number": "TRAIN-CALENDAR",
            "recruitment_link": "ready",
        },
    )
    assessed_at = datetime(2026, 11, 5, 17, tzinfo=UTC)
    monkeypatch.setattr("django.utils.timezone.now", lambda: assessed_at)
    services.record_local_training_pass(actor, candidate.pk, day=1)

    if expected_day:
        CompanyCalendarDay.objects.filter(company=company, day=expected_day).update(
            is_working_day=False
        )
    second = services.record_local_training_pass(actor, candidate.pk, day=2)
    row = services.local_training_candidates(actor)[0]
    assert row["training_schedule"]["day_one"] == "2026-11-06"
    if expected_day:
        assert row["training_schedule"]["day_two"] == expected_day
    else:
        assert row["training_schedule"]["issue"] == "calendar_incomplete"
    assert row["last_assessed_at"] == assessed_at.isoformat()
    assert row["training_passed_date"] == "2026-11-06"
    assert second["onboarding_id"] == row["onboarding_id"]
    assert (
        PendingOnboarding.objects.get(pk=second["onboarding_id"]).details["training_passed_date"]
        == "2026-11-06"
    )


@pytest.mark.django_db
def test_training_project_and_department_scope_is_enforced_on_read_and_write(
    settings, django_user_model
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["training-tenant"]
    hr = django_user_model.objects.create_superuser(username="training-scope-hr")
    company = Organization.objects.create(
        organization_code="TRAIN-SCOPE",
        organization_name="Company",
        organization_type="COMPANY",
    )
    permissions = list(
        Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "view_candidate",
                "change_candidate",
                "view_pendingonboarding",
                "change_pendingonboarding",
            ],
        )
    )

    def operator(code):
        user = django_user_model.objects.create_user(username=code)
        user.user_permissions.add(*permissions)
        person = Person.objects.create(
            name=code,
            employee_no=code,
            company=company,
            employment_status="EMPLOYED",
        )
        LoginGrant.objects.create(
            user=user,
            tenant_key="training-tenant",
            employee_no=code,
            display_name=code,
        )
        UserPersonLink.objects.create(user=user, person=person, created_by=hr)
        return user, person

    pm, pm_person = operator("TRAIN-PM")
    dept_manager, _ = operator("TRAIN-DEPT-MGR")
    customer = Customer.objects.create(customer_code="TRAIN-CUSTOMER", customer_name="Customer")
    project = Project.objects.create(
        project_code="TRAIN-PROJ",
        project_name="Same display name",
        customer=customer,
        status="OPERATING",
        pm=pm_person,
    )
    department = Organization.objects.create(
        organization_code="TRAIN-DEPT",
        organization_name="Same display name",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        manager_user=dept_manager,
    )
    candidates = [
        Candidate.objects.create(
            source_key=f"{COPY_SOURCE_PREFIX}scope-{index}",
            details={"project": "Same display name"},
        )
        for index in range(3)
    ]
    assert services.training_scope_options(hr, kind="project", search="TRAIN-PROJ") == [
        {"id": project.pk, "label": "Same display name · TRAIN-PROJ"}
    ]
    for candidate, kind, pk in (
        (candidates[0], "project", project.pk),
        (candidates[1], "department", department.pk),
    ):
        services.assign_training_scope(hr, candidate.pk, kind=kind, target_id=pk, reason="Verified")
    assert {row["id"] for row in services.local_training_candidates(hr)} == {
        c.pk for c in candidates
    }
    onboardings = {
        candidate.pk: PendingOnboarding.objects.create(
            details={"local_training_candidate_id": str(candidate.pk)}
        )
        for candidate in candidates
    }
    for actor, own, other in (
        (pm, candidates[0], candidates[1]),
        (dept_manager, candidates[1], candidates[0]),
    ):
        assert [row["id"] for row in services.list_local_onboarding_accounts(actor)] == [
            onboardings[own.pk].pk
        ]
        with pytest.raises((HttpError, PermissionDenied)):
            services.record_local_account_result(actor, onboardings[other.pk].pk, account_id="x")
        rows = services.local_training_candidates(actor)
        assert [row["id"] for row in rows] == [own.pk]
        assert rows[0]["can_edit"] is True
        assert rows[0]["can_verify_number"] is False
        with pytest.raises(PermissionDenied):
            services.assign_training_scope(
                actor, own.pk, kind="project", target_id=project.pk, reason="Denied"
            )
        with pytest.raises(PermissionDenied):
            services.record_local_training_pass(actor, other.pk, day=1)
        with pytest.raises(PermissionDenied):
            services.verify_local_recruitment_number(actor, own.pk)
        days = "0" if actor == pm else "0.8"
        services.record_local_training_pass(
            actor, own.pk, day=1, outcome="eliminated", subsidy_days=days
        )
        training = services.local_training_candidates(actor)[0]
        checklist = services.list_local_onboarding_accounts(actor)[0]
        assert training["training_subsidy"] == checklist["training_subsidy"]
        assert training["training_subsidy"]["state"] == "generated"
        assert training["training_subsidy"]["money"] is None
        assert training["subsidy_days"] is None and training["subsidy_amount"] is None
    third = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}scope-two-days",
        training_department=department,
    )
    services.record_local_training_pass(dept_manager, third.pk, day=1)
    services.record_local_training_pass(
        dept_manager, third.pk, day=2, outcome="eliminated", subsidy_days="1.8"
    )
    assert TrainingSubsidyPayable.objects.get(candidate=third).amount == 144
    dept_row = next(
        row for row in services.local_training_candidates(dept_manager) if row["id"] == third.pk
    )
    assert dept_row["training_subsidy"]["money"] is None

    Project.objects.filter(pk=project.pk).update(status="CLOSED")
    assert services.local_training_candidates(pm)[0]["can_edit"] is False
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(
            pm, candidates[0].pk, day=1, outcome="eliminated", subsidy_days="0"
        )

    Organization.objects.filter(pk=department.pk).update(manager_user=None)
    assert services.local_training_candidates(dept_manager) == []
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(dept_manager, candidates[1].pk, day=1)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("activated", "state", "cleanup", "subsidy", "onboarding_status"),
    [
        (False, "terminated", "pending", 160, "TERMINATED"),
        (True, "requires_approval", "awaiting_approval", None, "ACTIVE"),
    ],
)
def test_hr_exit_stops_onboarding_without_faking_approval(
    settings, django_user_model, activated, state, cleanup, subsidy, onboarding_status
):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    hr = django_user_model.objects.create_superuser(username="exit-hr")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}exit",
        details={"recruitment_number": "TRAIN-EXIT", "recruitment_link": "ready"},
    )
    services.record_local_training_pass(hr, candidate.pk, day=1)
    case_id = services.record_local_training_pass(hr, candidate.pk, day=2)["onboarding_id"]
    services.simulate_local_onboarding_account(hr, case_id, stage="create")
    if activated:
        services.simulate_local_onboarding_account(hr, case_id, stage="activate")
    result = services.request_local_onboarding_exit(hr, case_id, reason="Confirmed")
    assert (result["state"], result["account_cleanup"], result["subsidy_amount"]) == (
        state,
        cleanup,
        subsidy,
    )
    assert services.request_local_onboarding_exit(hr, case_id, reason="Confirmed") == result
    if subsidy is not None:
        payable = TrainingSubsidyPayable.objects.get(candidate=candidate)
        assert payable.amount == 160 and payable.basis == "confirmed_exit"
        assert len(payable.revisions) == 1
    else:
        assert not TrainingSubsidyPayable.objects.exists()
    assert PendingOnboarding.objects.get(pk=case_id).status == onboarding_status
    assert services.list_local_onboarding_accounts(hr)[0]["can_simulate"] is False
    with pytest.raises(HttpError):
        services.simulate_local_onboarding_account(hr, case_id, stage="confirm_hiring")
    assert BusinessOperation.objects.filter(action="onboarding.local_exit_requested").count() == 1


@pytest.mark.django_db
def test_training_subsidy_retry_preserves_training_fact_and_reads_are_passive(
    settings, django_user_model
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="subsidy-retry")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}subsidy-retry",
        details={
            "local_training": {
                "day_1": {
                    "outcome": "eliminated",
                    "subsidy_days": "1.8",
                    "subsidy_amount": 144,
                    "subsidy_generation": "failed",
                }
            }
        },
    )
    for _ in range(2):
        record = services.local_training_candidates(actor)[0]
        assert record["day_one_outcome"] == "eliminated"
        assert record["training_subsidy"]["state"] == "failed"
        assert not TrainingSubsidyPayable.objects.exists()
    assert services.retry_training_subsidy(actor, candidate.pk)
    assert services.retry_training_subsidy(actor, candidate.pk)
    row = services.local_training_candidates(actor)[0]["training_subsidy"]
    assert row["money"]["amount"] == 144 and len(row["money"]["history"]) == 1


@pytest.mark.django_db
@pytest.mark.parametrize(("days", "expected"), [("bad", "missing_days"), ("0", "not_generated")])
def test_historical_training_requires_explicit_subsidy_recovery(
    settings, django_user_model, days, expected
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="historical-subsidy")
    Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}historical-subsidy",
        details={"local_training": {"day_1": {"outcome": "eliminated", "subsidy_days": days}}},
    )
    entry = services.local_training_candidates(actor)[0]
    assert entry["training_subsidy"]["state"] == expected
    assert entry["training_subsidy"]["money"] is None
    assert not TrainingSubsidyPayable.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_training_subsidy_concurrent_recovery_has_one_effective_row(settings, django_user_model):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connection

    assert connection.vendor == "postgresql"
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="parallel-subsidy")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}concurrent-subsidy",
        details={"local_training": {"day_1": {"outcome": "eliminated", "subsidy_days": "0.8"}}},
    )
    ready = Barrier(2)

    def retry(_):
        close_old_connections()
        try:
            ready.wait(timeout=10)
            return services.retry_training_subsidy(actor, candidate.pk)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(pool.map(retry, range(2)))
    entry = TrainingSubsidyPayable.objects.get(candidate=candidate)
    assert entry.amount == 64 and len(entry.revisions) == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("account_state", "exit_state"),
    [
        ("queued", None),
        ("waiting", "pending_cleanup"),
        ("activated", "awaiting_approval"),
        ("sent", "verify_account"),
    ],
)
def test_correction_stops_onboarding_but_preserves_enterprise_account_exit_work(
    settings, django_user_model, monkeypatch, account_state, exit_state
):
    from modules.hr.use_cases import onboarding_company_account as accounts
    from modules.hr.use_cases.onboarding_feishu_activation import poll_onboarding_feishu_activation

    settings.HR_ONBOARDING_ENABLED = True
    settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="training-case-closer")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}training-exit",
        details={"recruitment_number": "TRAIN-FOLLOWUP", "recruitment_link": "ready"},
    )
    assess = services.record_local_training_pass
    assess(actor, candidate.pk, day=1)
    case_id = assess(actor, candidate.pk, day=2)["onboarding_id"]
    row = PendingOnboarding.objects.get(pk=case_id)
    row.registration_due_at = timezone.now()
    if account_state in {"waiting", "activated"}:
        row.details["feishu_account"] = {
            "tenant_key": "synthetic-tenant",
            "app_id": "synthetic-app",
            "employee_no": "MCE900000",
            "open_id": "ou__isolated_case",
            "activation_status": account_state,
            "checked_at": timezone.now().isoformat(),
        }
    row.save(update_fields=["details", "registration_due_at"])
    job = OnboardingAccountRequest.objects.create(
        onboarding=row,
        requested_by=actor,
        sent_at=timezone.now() if account_state == "sent" else None,
        state="checking"
        if account_state == "sent"
        else "bound"
        if account_state != "queued"
        else "queued",
        app_id="synthetic-app",
        tenant_key="synthetic-tenant",
        employee_no="MCE900000",
        open_id="ou__isolated_case" if account_state in {"waiting", "activated"} else "",
        lease=uuid4(),
    )

    def unexpected(*args, **kwargs):
        pytest.fail("Stopped onboarding must not provision an account")

    monkeypatch.setattr(accounts.integration, "create_onboarding_company_account", unexpected)
    correction = {
        "day": 2,
        "outcome": "eliminated",
        "subsidy_days": "1.8",
        "correction_reason": "核对培训原记录",
    }
    assert assess(actor, candidate.pk, **correction) == assess(actor, candidate.pk, **correction)
    row.refresh_from_db()
    job.refresh_from_db()
    assert row.status == "TERMINATED" and row.registration_due_at is None and row.person_id is None
    entry = TrainingSubsidyPayable.objects.get(candidate=candidate)
    assert entry.amount == 144 and len(entry.revisions) == 1
    assert poll_onboarding_feishu_activation() == 0
    assert accounts.recover_onboarding_account_requests() == 0
    assert accounts.process_onboarding_account(job.pk) == "skipped"
    assert (
        BusinessOperation.objects.filter(
            object_id=candidate.pk, action="candidate.training_corrected"
        ).count()
        == 1
    )
    assert (
        services.list_local_onboarding_accounts(actor)[0]["training_subsidy"]
        == (services.local_training_candidates(actor)[0]["training_subsidy"])
    )
    if exit_state:
        followup = TrainingAccountExit.objects.get(onboarding=row)
        assert followup.state == exit_state and followup.account_request_id == job.pk
        assert (
            services.list_local_onboarding_accounts(actor)[0]["training_account_exit"]["id"]
            == followup.pk
        )
        assert row.details["training_account_followup_required"]
    else:
        assert not TrainingAccountExit.objects.exists()
        assert job.issue == "case_stopped" and job.sent_at is None and job.next_check_at is None
    if account_state == "sent":
        accounts._save_create_receipt(
            job,
            {"app_id": job.app_id, "tenant_key": job.tenant_key, "employee_no": job.employee_no},
            "ou__late_isolated_case",
            timezone.now(),
        )
        row.refresh_from_db()
        job.refresh_from_db()
        followup.refresh_from_db()
        assert row.status == "TERMINATED" and "feishu_account" not in row.details
        assert job.receipt_open_id and job.state == "unknown"
        assert (
            followup.state == "verify_activation"
            and accounts.recover_onboarding_account_requests() == 0
        )


@pytest.mark.django_db
def test_publish_subsidy_uses_savepoint_so_database_error_preserves_outer_transaction(
    django_user_model, monkeypatch
):
    from django.db import DatabaseError, transaction

    from modules.hr.use_cases import training_subsidy
    from modules.payroll import services as payroll

    actor = django_user_model.objects.create_superuser(username="subsidy-savepoint-hr")
    candidate = Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}savepoint",
        details={"name": "保存点验证"},
    )

    def broken_record(*args, **kwargs):
        # Execute a failing SQL statement directly (bypassing payroll's inner atomic)
        # to prove publish_subsidy establishes its own savepoint.
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM nonexistent_table_for_savepoint_test")
        raise DatabaseError("unreachable")

    monkeypatch.setattr(payroll, "record_training_subsidy", broken_record)
    evidence = {"outcome": "eliminated", "subsidy_days": "1.5"}
    with transaction.atomic():
        training_subsidy.publish_subsidy(actor, candidate.pk, ("day_two", evidence))
        candidate.details = {**candidate.details, "confirmed_marker": True}
        candidate.save(update_fields=["details", "updated_at"])
    candidate.refresh_from_db()
    assert evidence["subsidy_generation"] == "failed"
    assert candidate.details["confirmed_marker"] is True
