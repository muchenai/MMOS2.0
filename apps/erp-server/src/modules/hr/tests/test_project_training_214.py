from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections
from ninja.errors import HttpError

from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.hr import services
from modules.hr.candidate_schemas import CandidateDetail
from modules.hr.models import (
    Candidate,
    CandidateSourceRecord,
    EmploymentAssignment,
    OnboardingHandoff,
    PendingOnboarding,
    Person,
    ProjectTrainingEnrollment,
    ProjectTrainingReminder,
    TrainingCheckout,
    TrainingNotificationDelivery,
)
from modules.hr.use_cases import training_checkouts, training_effects, training_reminders
from modules.hr.use_cases.formal_candidate_intake import training_scope_confirmation
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.integration import services as integration
from modules.organization.models import CompanyCalendarDay, Organization, Position
from modules.payroll.models import TrainingSubsidyPayable

DAY = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 14, tzinfo=training_checkouts.BUSINESS_TZ)
SOURCE = "a" * 64


@pytest.mark.django_db
@pytest.mark.parametrize("outcome", ["passed", "eliminated"])
def test_ended_project_hands_off_training_without_a_case_and_hr_can_finish(
    training_setup, settings, outcome
):
    f = training_setup
    f.hr.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "correct_candidate_training",
                "change_pendingonboarding",
                "view_pendingonboarding",
            ],
        )
    )
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = f.hr.pk
    candidate = f.candidate()
    f.submit()
    enrollment = ProjectTrainingEnrollment.objects.get(candidate=candidate)
    original = (
        enrollment.started_on,
        enrollment.deadline_on,
        enrollment.locked_days,
        enrollment.version,
    )
    assert not PendingOnboarding.objects.exists()
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    for _ in range(2):
        services.handoff_project_onboarding_items(
            f.hr, project_id=f.project.pk, trigger="PROJECT_ENDED"
        )
    handoff = OnboardingHandoff.objects.get(candidate=candidate)
    assert handoff.onboarding_id is None
    assert handoff.state == "OPEN", handoff.reason
    with pytest.raises(PermissionDenied):
        services.assess_project_training(f.pm, candidate.pk, outcome="passed", expected_version=1)
    assert services.project_training_detail(f.hr, candidate.pk)["project_training"]["can_assess"]
    arguments = {
        "outcome": outcome,
        "expected_version": 1,
        "subsidy_days": 1 if outcome == "eliminated" else None,
    }
    result = services.assess_project_training(f.hr, candidate.pk, **arguments)
    assert result["state"] == outcome
    assert services.assess_project_training(f.hr, candidate.pk, **arguments)["state"] == outcome
    if outcome == "passed":
        case = PendingOnboarding.objects.get()
        assert services.project_training_detail(f.hr, candidate.pk)["onboarding_id"] == case.pk
    handoff.refresh_from_db()
    assert handoff.state == "RESOLVED"
    enrollment.refresh_from_db()
    assert (enrollment.started_on, enrollment.deadline_on, enrollment.locked_days) == original[:3]
    from modules.hr.use_cases.onboarding_handoffs import recover_training_handoffs

    assert recover_training_handoffs() == 0
    handoff.refresh_from_db()
    assert handoff.state == "RESOLVED"


@pytest.mark.django_db
def test_training_handoff_missing_hr_recovers_and_does_not_grant_other_candidates(
    training_setup, settings
):
    from modules.hr.use_cases.onboarding_handoffs import recover_training_handoffs

    f = training_setup
    f.hr.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "correct_candidate_training",
                "change_pendingonboarding",
                "view_pendingonboarding",
            ],
        )
    )
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = None
    candidate = f.candidate()
    f.submit()
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    services.handoff_project_onboarding_items(
        f.hr, project_id=f.project.pk, trigger="PROJECT_ENDED"
    )
    handoff = OnboardingHandoff.objects.get(candidate=candidate)
    assert handoff.state == "NEEDS_REVIEW" and handoff.reason
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = f.hr.pk
    assert recover_training_handoffs() == 1
    handoff.refresh_from_db()
    assert handoff.state == "OPEN" and handoff.recipient_user_id == f.hr.pk
    assert OnboardingHandoff.objects.count() == 1
    other = f.candidate("outside")
    ProjectTrainingEnrollment.objects.create(
        candidate=other,
        project=f.project,
        locked_days=3,
        started_on=DAY,
        deadline_on=DAY,
        checkout=TrainingCheckout.objects.create(
            identity_key="outside",
            identity_app_id="training-app",
            identity_tenant="training-tenant",
            identity_open_id="ou_outside",
            name="范围外新人",
            phone="13800000001",
            training_location="线上培训",
            intention="participate",
            business_date=DAY,
            submitted_at=NOW,
        ),
    )
    roster = services.project_training_personnel(f.hr, f.project.pk)
    assert roster[candidate.pk]["can_assess"]
    assert not roster[other.pk]["can_assess"]
    with pytest.raises(PermissionDenied):
        services.project_training_detail(f.hr, other.pk)
    with pytest.raises(PermissionDenied):
        services.assess_project_training(f.hr, other.pk, outcome="passed", expected_version=1)


@pytest.mark.django_db
def test_granular_hr_continues_ended_training_from_original_todo(training_setup, settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    f = training_setup
    candidate = f.candidate()
    f.submit()
    activate_granular_permissions()
    hr, person = create_ready_actor(settings, suffix="training-handoff-hr")
    for code in (
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.correct_onboarding_training",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
    ):
        grant_operation(person, code)
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = hr.pk
    enrollment = ProjectTrainingEnrollment.objects.get(candidate=candidate)
    deadline = enrollment.deadline_on
    training_reminders.schedule_training_operations(
        now=datetime.combine(
            deadline, datetime.min.time(), tzinfo=training_checkouts.BUSINESS_TZ
        ).replace(hour=17)
    )
    reminder = ProjectTrainingReminder.objects.get(project=f.project)
    original_task = reminder.task_id
    f.project.status = "CLOSED"
    f.project.save(update_fields=["status"])
    services.handoff_project_onboarding_items(hr, project_id=f.project.pk, trigger="PROJECT_ENDED")
    todos = approval.todos(hr)["items"]
    assert any(row["id"] == original_task for row in todos)
    detail = approval.todo_detail(hr, original_task)
    assert detail["training"]["items"][0]["candidate_id"] == candidate.pk
    services.assess_project_training(hr, candidate.pk, outcome="passed", expected_version=1)
    reminder.task.refresh_from_db()
    assert reminder.task.status == "APPROVED"
    assert not any(row["id"] == original_task for row in approval.todos(hr)["items"])


@pytest.fixture
def training_setup(settings, django_user_model, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["training-tenant"]
    settings.FEISHU_CLIENT_ID = "training-app"
    settings.FEISHU_SSO_ENABLED = True
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: NOW)
    monkeypatch.setattr(training_effects, "_enqueue", lambda pk: None)
    monkeypatch.setattr(training_reminders, "_enqueue_notice", lambda pk: None)
    monkeypatch.setattr(integration, "active_candidate_number_scope_digest", lambda: "b" * 64)
    company = Organization.objects.create(
        organization_code="training-company", organization_name="公司", organization_type="COMPANY"
    )

    def user(name, *codes):
        actor = django_user_model.objects.create_user(username=name)
        actor.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="hr", codename__in=codes)
        )
        return actor

    hr = user(
        "training-hr",
        "view_candidate",
        "manage_candidate_training_scope",
        "review_training_checkout",
        "configure_project_training",
        "view_training_subsidy_amount",
    )
    pm = user(
        "training-pm",
        "view_candidate",
        "change_candidate",
        "add_pendingonboarding",
        "view_pendingonboarding",
        "view_training_subsidy_amount",
    )
    person = Person.objects.create(
        name="项目经理", employee_no="PM-training", company=company, employment_status="EMPLOYED"
    )
    department = Organization.objects.create(
        organization_code="training-department",
        organization_name="交付部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
    )
    position = Position.objects.create(
        position_code="training-pm-position",
        position_name="项目经理",
        company=company,
        department=department,
    )
    person.organization = department
    person.position = position
    person.save(update_fields=["organization", "position"])
    EmploymentAssignment.objects.create(
        person=person,
        company=company,
        organization=department,
        position=position,
        effective_from=DAY,
    )
    pm.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_project")
    )
    UserPersonLink.objects.create(user=pm, person=person, created_by=hr)
    LoginGrant.objects.create(
        user=pm,
        tenant_key="training-tenant",
        employee_no=person.employee_no,
        display_name=person.name,
    )
    identity = FeishuIdentity.objects.create(
        user=pm,
        app_id="training-app",
        tenant_key="training-tenant",
        employee_no=person.employee_no,
        open_id="ou_pm",
    )
    customer = Customer.objects.create(customer_code="training-client", customer_name="客户")
    requirement = ProjectRequirement.objects.create(name="培训项目需求", customer=customer)
    project = Project.objects.create(
        project_code="training-project",
        project_name="项目 A",
        pm=person,
        status="OPERATING",
        customer=customer,
        requirement=requirement,
        is_legacy=False,
    )
    for i in range(35):
        day = DAY + timedelta(days=i)
        CompanyCalendarDay.objects.create(
            company=company, day=day, is_working_day=day.weekday() < 5, updated_by=hr
        )

    def candidate(key="one", name="新人", phone="13800000000"):
        snapshot = {
            "name": name,
            "phone": phone,
            "project": "项目 A",
            "arrival_date": DAY.isoformat(),
            "first_day_status": "待确定",
        }
        row = Candidate.objects.create(
            source_key=f"feishu-candidate:{SOURCE}:{key}",
            training_project=project,
            details={
                **snapshot,
                "employee_no": f"MCE0000{key}",
                "recruitment_number": f"R-{key}",
                "recruitment_link": "ready",
                "training_flow": "project_v1",
                "training_scope_confirmation": training_scope_confirmation(
                    snapshot, (project.pk, None)
                ),
            },
        )
        CandidateSourceRecord.objects.create(
            source=SOURCE,
            record_id=key,
            candidate=row,
            snapshot=snapshot,
            disposition="internal",
            number_verified_at=NOW,
            number_scope_digest="b" * 64,
        )
        return row

    def principal(key="one"):
        return {"app_id": "training-app", "tenant_key": "training-tenant", "open_id": f"ou_{key}"}

    def submit(key="one", **values):
        return services.submit_training_checkout(
            principal(key),
            name="新人",
            phone="13800000000",
            training_location="线上培训",
            intention=values.pop("intention", "participate"),
            **values,
        )

    return SimpleNamespace(
        hr=hr,
        pm=pm,
        person=person,
        identity=identity,
        project=project,
        company=company,
        candidate=candidate,
        principal=principal,
        submit=submit,
        user=user,
    )


@pytest.mark.django_db
def test_checkout_is_global_once_and_preserves_first_payload(training_setup):
    f = training_setup
    candidate = f.candidate()
    result = f.submit()
    assert result["match_state"] == "matched"
    enrollment = ProjectTrainingEnrollment.objects.get(candidate=candidate)
    assert (enrollment.locked_days, enrollment.deadline_on) == (3, date(2026, 12, 1))
    again = services.submit_training_checkout(
        f.principal(),
        name="改名",
        phone="19900000000",
        training_location="金山大厦4108",
        intention="decline",
        decline_reason="改批次",
    )
    assert again == result
    assert TrainingCheckout.objects.count() == 1
    assert candidate.training_writebacks.get().values == {
        "first_day_status": "培训中",
        "source_checkout_status": "已签退",
    }
    assert not LoginGrant.objects.filter(employee_no=candidate.details["employee_no"]).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_checkout_only_creates_one_effective_submission(training_setup):
    f = training_setup
    f.candidate()

    def submit(_):
        close_old_connections()
        try:
            return str(f.submit()["id"])
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert len(set(pool.map(submit, range(3)))) == 1
    assert TrainingCheckout.objects.count() == ProjectTrainingEnrollment.objects.count() == 1


@pytest.mark.django_db
def test_decline_requires_reason_excludes_followup_without_enrolling(training_setup):
    f = training_setup
    candidate = f.candidate()
    with pytest.raises(HttpError):
        f.submit(intention="decline")
    assert not TrainingCheckout.objects.exists()
    f.submit(intention="decline", decline_reason="个人安排")
    assert not ProjectTrainingEnrollment.objects.exists()
    candidate.refresh_from_db()
    assert candidate.details["first_day_status"] == "岗前培训中放弃"
    assert candidate.training_writebacks.get().values == {
        "first_day_status": "岗前培训中放弃",
        "source_checkout_status": "已签退",
    }
    assert services.arrival_candidate_page(f.hr, day=DAY, unsigned=True)["total"] == 0
    assert services.training_checkout_page(f.hr)["total"] == 1


@pytest.mark.django_db
def test_ambiguous_checkout_preserves_original_period_when_resolved_later(
    training_setup, monkeypatch
):
    f = training_setup
    one = f.candidate("one")
    f.candidate("two")
    result = f.submit()
    assert result["match_state"] == "pending"
    assert services.arrival_candidate_page(f.hr, day=DAY, unsigned=True)["total"] == 2
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: NOW + timedelta(days=1))
    services.save_training_policy(f.hr, f.project.pk, days=5, expected_version=0)
    checkout = TrainingCheckout.objects.get()
    services.resolve_training_checkout(
        f.hr,
        checkout.public_id,
        candidate_id=one.pk,
        expected_version=checkout.version,
        reason="核对本人电话、原到岗日期及项目 A",
    )
    enrollment = ProjectTrainingEnrollment.objects.get()
    assert enrollment.locked_days == 3
    assert enrollment.started_on == DAY
    assert services.arrival_candidate_page(f.hr, day=DAY, unsigned=True)["total"] == 1


@pytest.mark.django_db
def test_period_configuration_is_separate_from_assessment_permission(training_setup):
    f = training_setup
    with pytest.raises(PermissionDenied):
        services.save_training_policy(f.pm, f.project.pk, days=5, expected_version=0)
    services.save_training_policy(f.hr, f.project.pk, days=1, expected_version=0)
    candidate = f.candidate()
    f.submit()
    enrollment = ProjectTrainingEnrollment.objects.get()
    assert enrollment.deadline_on == DAY
    with pytest.raises(PermissionDenied):
        services.assess_project_training(f.hr, candidate.pk, outcome="passed", expected_version=1)
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(
            f.hr, candidate.pk, day=1, outcome="eliminated", subsidy_days="1"
        )


@pytest.mark.django_db
def test_makeup_workday_counts_and_locked_period_survives_configuration(
    training_setup, monkeypatch
):
    f = training_setup
    CompanyCalendarDay.objects.filter(company=f.company, day=DAY + timedelta(days=1)).update(
        is_working_day=True
    )
    candidate = f.candidate()
    f.submit()
    enrollment = ProjectTrainingEnrollment.objects.get()
    assert enrollment.deadline_on == date(2026, 11, 30)
    services.save_training_policy(f.hr, f.project.pk, days=5, expected_version=0)
    enrollment.refresh_from_db()
    assert enrollment.locked_days == 3
    assert services.training_policy(f.pm, f.project.pk)["days"] == 5
    candidate.refresh_from_db()
    detail = services.candidate_detail(f.pm, candidate.pk)
    CandidateDetail.model_validate(detail)
    assert detail["project_training"]["locked_days"] == 3
    assert detail["can_edit"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("days", "period", "amount"),
    [("0", 3, "0"), ("1.2", 3, "96"), ("5", 5, "400"), ("0.125", 2, "10")],
)
def test_project_elimination_saves_decimal_days_and_exact_money(
    training_setup, days, period, amount
):
    f = training_setup
    services.save_training_policy(f.hr, f.project.pk, days=period, expected_version=0)
    candidate = f.candidate()
    f.submit()
    result = services.assess_project_training(
        f.pm, candidate.pk, outcome="eliminated", subsidy_days=days, expected_version=1
    )
    assert result["state"] == "eliminated"
    payable = TrainingSubsidyPayable.objects.get()
    assert payable.days == Decimal(days) and payable.amount == Decimal(amount)
    values = candidate.training_writebacks.order_by("-revision").first().values
    assert values == {
        "source_checkout_status": "已签退",
        "first_day_status": "淘汰",
        "training_result": "淘汰",
        "source_subsidy_days": days,
    }
    assert candidate.training_writebacks.order_by("revision").first().state == "superseded"


@pytest.mark.django_db
@pytest.mark.parametrize("days", [None, "", "3.5", "-1", "NaN", "Infinity"])
def test_invalid_subsidy_preserves_training(training_setup, days):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    with pytest.raises(HttpError):
        services.assess_project_training(
            f.pm, candidate.pk, outcome="eliminated", subsidy_days=days, expected_version=1
        )
    assert ProjectTrainingEnrollment.objects.get().state == "training"
    assert not TrainingSubsidyPayable.objects.exists()


@pytest.mark.django_db
def test_early_pass_is_single_assessment_and_keeps_onboarding_recoverable(training_setup):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    result = services.assess_project_training(
        f.pm, candidate.pk, outcome="passed", expected_version=1
    )
    assert result["state"] == "passed"
    candidate.refresh_from_db()
    assert "day_1" not in candidate.details["local_training"]
    assert candidate.details["local_training"]["day_2"]["onboarding_id"]
    assert not TrainingSubsidyPayable.objects.exists()
    assert (
        services.assess_project_training(f.pm, candidate.pk, outcome="passed", expected_version=1)[
            "version"
        ]
        == 2
    )
    with pytest.raises(HttpError):
        services.record_local_training_pass(f.pm, candidate.pk, day=1)
    assert candidate.training_writebacks.order_by("-revision").first().values == {
        "source_checkout_status": "已签退",
        "first_day_status": "通过",
        "training_result": "通过",
    }


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("outcome", "status", "days"), [("passed", "通过", None), ("eliminated", "淘汰", "0")]
)
def test_writeback_failure_retry_and_stale_task_never_restore_training(
    training_setup, monkeypatch, outcome, status, days
):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    initial = candidate.training_writebacks.get()
    calls = []

    def unavailable(*args):
        raise ValueError("training_source_unavailable")

    monkeypatch.setattr(integration, "write_candidate_training_source", unavailable)
    services.write_candidate_training(initial.pk)
    initial.refresh_from_db()
    assert initial.state == "pending" and initial.attempt_count == 1
    services.assess_project_training(
        f.pm, candidate.pk, outcome=outcome, subsidy_days=days, expected_version=1
    )
    monkeypatch.setattr(
        integration, "write_candidate_training_source", lambda *args: calls.append(args)
    )
    final = candidate.training_writebacks.order_by("-revision").first()
    services.write_candidate_training(final.pk)
    monkeypatch.setattr(training_effects.timezone, "now", lambda: NOW + timedelta(minutes=2))
    services.write_candidate_training(initial.pk)
    expected = {
        "source_checkout_status": "已签退",
        "first_day_status": status,
        "training_result": status,
    }
    if days is not None:
        expected["source_subsidy_days"] = days
    assert calls == [(SOURCE, "one", expected)]
    initial.refresh_from_db()
    assert initial.state == "superseded"
    final.refresh_from_db()
    assert final.state == "succeeded"


@pytest.mark.django_db
def test_reminder_groups_remaining_people_deduplicates_and_closes_task(training_setup, monkeypatch):
    f = training_setup
    one = f.candidate("one")
    f.submit("one")
    two = f.candidate("two")
    # Make the second source unique for the automatic daily matching.
    one.details["name"] = "已签退新人"
    one.save(update_fields=["details"])
    f.submit("two")
    services.assess_project_training(f.pm, one.pk, outcome="passed", expected_version=1)
    due = datetime(2026, 12, 1, 17, tzinfo=training_checkouts.BUSINESS_TZ)
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: due)
    training_reminders.schedule_training_operations(now=due)
    training_reminders.schedule_training_operations(now=due)
    reminder = ProjectTrainingReminder.objects.get()
    assert ApprovalTask.objects.filter(instance__approval_type="HR_PROJECT_TRAINING").count() == 1
    detail = services.training_reminder_detail(f.pm, reminder.pk)
    assert detail["remaining_count"] == 1 and detail["items"][0]["candidate_id"] == two.pk
    todo = approval.todo_detail(f.pm, reminder.task_id)
    assert todo["training"]["remaining_count"] == 1 and todo["initiator_id"] is None
    assert list(services.training_task_ids(f.pm, tab="PENDING")) == [reminder.task_id]
    assert approval.todos(f.pm)["count"] == 1
    with pytest.raises(HttpError) as rejected:
        approval.review_todo(
            f.pm, reminder.task_id, {"version": 1, "decision": "APPROVE", "reason": ""}
        )
    assert rejected.value.status_code == 422
    assert ApprovalTask.objects.get(pk=reminder.task_id).status == "PENDING"
    from modules.annotation import services as annotation

    station = annotation.notification_center_list(f.pm)
    assert any(row["kind"] == "project_training" for row in station["items"])
    assert TrainingNotificationDelivery.objects.filter(kind="assessment").count() == 1
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: due + timedelta(hours=2))
    assert services.training_reminder_detail(f.pm, reminder.pk)["overdue"]
    services.assess_project_training(
        f.pm, two.pk, outcome="eliminated", subsidy_days="1.2", expected_version=1
    )
    reminder.refresh_from_db()
    assert reminder.closed_at
    assert ApprovalTask.objects.get(pk=reminder.task_id).status == "APPROVED"


@pytest.mark.django_db
def test_late_checkout_reopens_one_round_and_preserves_handled_tasks(training_setup, monkeypatch):
    f = training_setup
    first = f.candidate("one")
    f.submit("one")
    late = f.candidate("two")
    f.candidate("three")
    assert f.submit("two")["match_state"] == "pending"
    checkout = TrainingCheckout.objects.get(match_state="pending")

    due = datetime(2026, 12, 1, 17, tzinfo=training_checkouts.BUSINESS_TZ)
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: due)
    training_reminders.schedule_training_operations(now=due)
    reminder = ProjectTrainingReminder.objects.get()
    original = reminder.task
    services.assess_project_training(f.pm, first.pk, outcome="passed", expected_version=1)
    reminder.refresh_from_db()
    assert reminder.closed_at

    services.resolve_training_checkout(
        f.hr,
        checkout.public_id,
        candidate_id=late.pk,
        expected_version=checkout.version,
        reason="核对原到岗日期和招聘编号",
    )
    training_reminders.schedule_training_operations(now=due)
    training_reminders.schedule_training_operations(now=due)
    reminder.refresh_from_db()
    original.refresh_from_db()
    assert reminder.closed_at is None
    assert original.status == "APPROVED" and original.round == 1
    assert reminder.task.instance_id == original.instance_id
    assert reminder.task.round == 2 and reminder.task.status == "PENDING"
    assert original.instance.tasks.count() == 2
    assert list(services.training_task_ids(f.pm, tab="HANDLED")) == [original.pk]
    historical = approval.todo_detail(f.pm, original.pk)
    assert historical["training"]["items"] == []
    assert historical["remaining_count"] == historical["training"]["remaining_count"] == 0
    assert not historical["training"]["overdue"]
    assert list(services.training_task_ids(f.pm, tab="PENDING")) == [reminder.task_id]
    detail = approval.todo_detail(f.pm, reminder.task_id)
    assert detail["remaining_count"] == 1
    assert [item["candidate_id"] for item in detail["training"]["items"]] == [late.pk]
    assert TrainingNotificationDelivery.objects.filter(kind="assessment").count() == 1

    services.assess_project_training(f.pm, late.pk, outcome="passed", expected_version=1)
    assert not list(services.training_task_ids(f.pm, tab="PENDING"))
    assert set(services.training_task_ids(f.pm, tab="HANDLED")) == {original.pk, reminder.task_id}


@pytest.mark.django_db
def test_elimination_subsidy_is_capped_by_assessed_day(training_setup):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    with pytest.raises(HttpError) as too_much:
        services.assess_project_training(
            f.pm, candidate.pk, outcome="eliminated", subsidy_days="3", expected_version=1, day=1
        )
    assert too_much.value.status_code == 422
    assert ProjectTrainingEnrollment.objects.get().state == "training"

    result = services.assess_project_training(
        f.pm, candidate.pk, outcome="eliminated", subsidy_days="1", expected_version=1, day=1
    )
    assert result["state"] == "eliminated"
    assert result["assessed_day"] == 1
    assert result["subsidy_days"] == "1"
    assert result["subsidy_amount"] == "80"


@pytest.mark.django_db
def test_checkout_public_session_requires_csrf_and_never_uses_erp_login(training_setup, client):
    from django.test import Client

    f = training_setup
    candidate = f.candidate(name="新人", phone="13800000000")
    secure = Client(enforce_csrf_checks=True)
    response = secure.get("/api/v1/hr/training-checkout/session")
    assert response.status_code == 200
    assert response.json()["authenticated"] is True
    assert response.json()["configured"] is True
    assert response.json()["submission"] is None
    payload = {
        "name": "新人",
        "phone": "138-0000-0000",
        "training_location": "线上培训",
        "intention": "participate",
    }
    assert (
        secure.post(
            "/api/v1/hr/training-checkout", payload, content_type="application/json"
        ).status_code
        == 403
    )
    cookie = secure.cookies["erp_csrftoken"].value
    result = secure.post(
        "/api/v1/hr/training-checkout",
        payload,
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert result.status_code == 200 and result.json()["match_state"] == "matched"
    assert not secure.session.get("_auth_user_id")
    candidate.refresh_from_db()
    assert candidate.details["source_checkout_status"] == "已签退"
    assert candidate.training_writebacks.get().values == {
        "first_day_status": "培训中",
        "source_checkout_status": "已签退",
    }
    session_submission = secure.get("/api/v1/hr/training-checkout/session").json()["submission"]
    assert session_submission["id"] == result.json()["id"]

    duplicate = secure.post(
        "/api/v1/hr/training-checkout",
        {**payload, "intention": "decline", "decline_reason": "重复提交"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == result.json()["id"]
    assert duplicate.json()["intention"] == "participate"
    assert duplicate.json()["match_state"] == "matched"
    assert TrainingCheckout.objects.count() == 1


@pytest.mark.django_db
def test_shared_registered_callback_authenticates_checkout_without_an_erp_account(
    training_setup, client, settings, monkeypatch
):
    from urllib.parse import parse_qs, urlsplit

    f = training_setup
    settings.DEBUG = True
    settings.FEISHU_CLIENT_SECRET = "synthetic"
    settings.FEISHU_TRAINING_CHECKOUT_REDIRECT_URI = ""
    settings.FEISHU_REDIRECT_URI = "http://127.0.0.1:4185/api/v1/iam/feishu/callback"
    monkeypatch.setattr(
        integration, "fetch_training_checkout_identity", lambda *args: f.principal()
    )
    response = client.get("/api/v1/hr/training-checkout/oauth/start")
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.url).query)
    assert query["redirect_uri"] == [settings.FEISHU_REDIRECT_URI]
    callback = client.get(
        "/api/v1/iam/feishu/callback", {"state": query["state"][0], "code": "personal-code"}
    )
    assert callback.status_code == 302 and callback.url == "/training-checkout"
    assert client.session["hr_training_checkout_identity"]["open_id"] == "ou_one"
    assert not client.session.get("_auth_user_id")
    assert client.get("/api/v1/hr/training-checkout/session").json()["authenticated"] is True
    assert client.get("/api/v1/hr/candidates").status_code == 401


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["PA", "QA"])
def test_project_member_assessment_follows_role_and_current_delegation(
    training_setup, settings, role
):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.annotation.models import ProjectRoleAssignment

    f = training_setup
    candidate = f.candidate()
    f.submit()
    activate_granular_permissions()
    pm, pm_person = create_ready_actor(settings, suffix="training-delegating-pm")
    pa, pa_person = create_ready_actor(settings, suffix="training-delegated-pa")
    outsider, _ = create_ready_actor(settings, suffix="training-outsider")
    f.project.pm = pm_person
    f.project.save(update_fields=["pm"])
    grant_operation(pm_person, "annotation.view_project", "self")
    grant_operation(pm_person, "hr.assess_onboarding_candidates")
    grant_operation(pm_person, "annotation.delegate_project_member_training_assess", "self")
    assignment = ProjectRoleAssignment.objects.create(
        project=f.project, person=pa_person, role=role
    )
    if role == "PA":
        assert services.project_training_detail(pa, candidate.pk)["project_training"]["can_assess"]
        assignment.permission_overrides = {"training_assess": False}
        assignment.save(update_fields=["permission_overrides"])
    with pytest.raises(PermissionDenied):
        services.assess_project_training(
            pa, candidate.pk, outcome="eliminated", subsidy_days="0", expected_version=1
        )
    assignment.permission_overrides = {"training_assess": True}
    assignment.save(update_fields=["permission_overrides"])
    with pytest.raises(PermissionDenied):
        services.candidate_detail(pa, candidate.pk)
    assert services.project_training_detail(pa, candidate.pk)["project_training"]["can_assess"]
    with pytest.raises(PermissionDenied):
        services.assess_project_training(
            outsider, candidate.pk, outcome="eliminated", subsidy_days="0", expected_version=1
        )
    assert (
        services.assess_project_training(
            pa, candidate.pk, outcome="eliminated", subsidy_days="0", expected_version=1
        )["state"]
        == "eliminated"
    )


@pytest.mark.django_db
def test_missing_calendar_preserves_checkout_and_period_can_be_repaired(training_setup):
    f = training_setup
    CompanyCalendarDay.objects.filter(company=f.company, day=DAY + timedelta(days=2)).delete()
    candidate = f.candidate()
    f.submit()
    enrollment = ProjectTrainingEnrollment.objects.get()
    assert enrollment.calendar_issue == "calendar_incomplete" and enrollment.deadline_on is None
    assert TrainingCheckout.objects.get().match_state == "matched"
    CompanyCalendarDay.objects.create(
        company=f.company, day=DAY + timedelta(days=2), is_working_day=False, updated_by=f.hr
    )
    result = services.repair_training_schedule(f.hr, candidate.pk)
    assert result["deadline_on"] == date(2026, 12, 1)


@pytest.mark.django_db
def test_project_pass_and_later_exit_never_invent_two_days_of_subsidy(training_setup):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    services.assess_project_training(f.pm, candidate.pk, outcome="passed", expected_version=1)
    candidate.refresh_from_db()
    case_id = candidate.details["local_training"]["day_2"]["onboarding_id"]
    f.hr.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=["view_pendingonboarding", "change_pendingonboarding"],
        )
    )
    result = services.request_local_onboarding_exit(f.hr, case_id, reason="本人确认不入职")
    assert result["subsidy_amount"] is None
    assert not TrainingSubsidyPayable.objects.exists()
    from modules.annotation import services as annotation

    roster = annotation.project_personnel(f.pm, f.project.pk)
    row = next(item for item in roster if item["key"] == f"candidate:{candidate.pk}")
    assert not row["current_member"]
    assert not row["can_assess_training"]


@pytest.mark.django_db
def test_base_elimination_is_frozen_even_for_legacy_entry_with_assessment_grant(training_setup):
    f = training_setup
    from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX

    candidate = Candidate.objects.create(source_key=COPY_SOURCE_PREFIX + "old-record")
    actor = f.user(
        "base-reviewer", "view_candidate", "change_candidate", "manage_candidate_training_scope"
    )
    with pytest.raises(PermissionDenied):
        services.record_local_training_pass(
            actor, candidate.pk, day=1, outcome="eliminated", subsidy_days="0"
        )
    candidate.refresh_from_db()
    assert not candidate.details.get("local_training")
    assert not TrainingSubsidyPayable.objects.exists()


@pytest.mark.django_db
def test_recruitment_reminder_excludes_declines_and_keeps_unmatched_candidates(
    training_setup, monkeypatch
):
    f = training_setup
    one = f.candidate()
    one.details.update(project_owner="负责人", recruiter="联络人", role="工程师")
    one.save(update_fields=["details"])
    f.submit(intention="decline", decline_reason="个人安排")
    f.candidate("two", name="未签退新人", phone="13900000000")
    sent = []
    monkeypatch.setattr(
        integration,
        "send_training_notification",
        lambda **payload: sent.append(payload) or "om_synthetic",
    )
    after_three = NOW + timedelta(hours=1)
    training_reminders.schedule_training_operations(now=after_three)
    training_reminders.schedule_training_operations(now=after_three)
    notice = TrainingNotificationDelivery.objects.get(kind="recruitment")
    services.deliver_training_notification(notice.pk)
    services.deliver_training_notification(notice.pk)
    assert len(sent) == 1 and "未签退新人" in sent[0]["text"]
    assert "姓名 新人 |" not in sent[0]["text"]
    assert all(
        label in sent[0]["text"]
        for label in ("姓名", "需求项目", "项目负责人", "招聘联络人", "应聘岗位")
    )


@pytest.mark.django_db
def test_project_training_returns_workday_schedule_and_records_assessed_day(training_setup):
    f = training_setup
    candidate = f.candidate()
    f.submit()
    detail = services.project_training_detail(f.pm, candidate.pk)["project_training"]
    assert detail["locked_days"] == 3
    assert detail["assessed_day"] is None
    # Friday 2026-11-27, Saturday/Sunday rest, Monday 11-30, Tuesday 12-01.
    assert detail["schedule_dates"] == [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]

    with pytest.raises(HttpError) as out_of_range:
        services.assess_project_training(
            f.pm, candidate.pk, outcome="passed", expected_version=1, day=4
        )
    assert out_of_range.value.status_code == 422

    passed = services.assess_project_training(
        f.pm, candidate.pk, outcome="passed", expected_version=1, day=2
    )
    assert passed["state"] == "passed"
    assert passed["assessed_day"] == 2

    # Same day and outcome remain idempotent; different day conflicts.
    replay = services.assess_project_training(
        f.pm, candidate.pk, outcome="passed", expected_version=1, day=2
    )
    assert replay["assessed_day"] == 2
    with pytest.raises(HttpError) as conflict:
        services.assess_project_training(
            f.pm, candidate.pk, outcome="passed", expected_version=1, day=1
        )
    assert conflict.value.status_code == 409


@pytest.mark.django_db
def test_training_policies_list_and_candidate_configured_days(
    training_setup, settings, django_user_model
):
    f = training_setup
    settings.ONBOARDING_MATERIALS_ENABLED = True
    candidate = f.candidate()

    with pytest.raises(PermissionDenied):
        services.training_policies(f.pm)

    initial = services.training_policies(f.hr)
    entry = next(item for item in initial["items"] if item["project_id"] == f.project.pk)
    assert entry["days"] == 3 and entry["version"] == 0
    assert services.candidate_detail(f.hr, candidate.pk)["configured_training_days"] == 3

    services.save_training_policy(f.hr, f.project.pk, days=6, expected_version=0)

    updated = services.training_policies(f.hr, search=f.project.project_code)
    assert len(updated["items"]) == 1
    assert updated["items"][0]["days"] == 6
    assert updated["items"][0]["version"] == 1
    assert services.candidate_detail(f.hr, candidate.pk)["configured_training_days"] == 6

    f.hr.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=["change_candidate", "issue_onboarding_material_links"],
        )
    )
    hr_fresh = django_user_model.objects.get(pk=f.hr.pk)
    f.submit()
    services.assess_project_training(
        f.pm, candidate.pk, outcome="passed", expected_version=1, day=1
    )
    assert services.candidate_detail(hr_fresh, candidate.pk)["can_issue_material_link"] is True


@pytest.mark.django_db
@pytest.mark.parametrize("invalid_days", [0, -1, 1.5, 366, 999, True, "5"])
def test_save_training_policy_rejects_out_of_range_or_non_integer_days(
    training_setup, invalid_days
):
    from pydantic import ValidationError

    from modules.hr.project_training_schemas import TrainingPolicyInput

    f = training_setup
    with pytest.raises(ValidationError):
        TrainingPolicyInput(days=invalid_days, expected_version=0)
    with pytest.raises(HttpError) as exc:
        services.save_training_policy(f.hr, f.project.pk, days=invalid_days, expected_version=0)
    assert exc.value.status_code == 422
    assert "1～365" in str(exc.value)
    assert services.training_policy(f.hr, f.project.pk)["days"] == 3


@pytest.mark.django_db
def test_save_training_policy_accepts_boundary_days_1_and_365(training_setup):
    from modules.hr.project_training_schemas import TrainingPolicyInput

    f = training_setup
    assert TrainingPolicyInput(days=1, expected_version=0).days == 1
    assert TrainingPolicyInput(days=365, expected_version=1).days == 365
    saved_min = services.save_training_policy(f.hr, f.project.pk, days=1, expected_version=0)
    assert saved_min["days"] == 1 and saved_min["version"] == 1
    saved_max = services.save_training_policy(f.hr, f.project.pk, days=365, expected_version=1)
    assert saved_max["days"] == 365 and saved_max["version"] == 2


@pytest.mark.django_db
def test_pending_checkout_can_be_corrected_until_matched_and_session_can_reset(
    training_setup, client
):
    from django.test import Client

    f = training_setup
    candidate = f.candidate(name="【测试】王初五", phone="13800009005")
    secure = Client(enforce_csrf_checks=True)
    secure.get("/api/v1/hr/training-checkout/session")
    cookie = secure.cookies["erp_csrftoken"].value

    mistyped = {
        "name": "王初五",
        "phone": "13800009005",
        "training_location": "金山大厦4108",
        "intention": "participate",
    }
    first = secure.post(
        "/api/v1/hr/training-checkout",
        mistyped,
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert first.status_code == 200 and first.json()["match_state"] == "pending"

    fixed = secure.put(
        "/api/v1/hr/training-checkout",
        {**mistyped, "name": "【测试】王初五"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert fixed.status_code == 200
    assert fixed.json()["id"] == first.json()["id"]
    assert fixed.json()["match_state"] == "matched"
    assert TrainingCheckout.objects.count() == 1
    assert ProjectTrainingEnrollment.objects.filter(candidate=candidate).exists()

    locked = secure.put(
        "/api/v1/hr/training-checkout",
        {**mistyped, "name": "再次改名"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert locked.status_code == 409

    reset = secure.post(
        "/api/v1/hr/training-checkout/reset",
        {},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cookie,
    )
    assert reset.status_code == 200 and reset.json()["submission"] is None


@pytest.mark.django_db
def test_candidate_page_first_day_filter_respects_project_training_state(training_setup, settings):
    from modules.hr.candidate_schemas import CandidatePageQuery

    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = training_setup.hr.pk
    training_setup.hr.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=["view_candidate", "change_candidate"],
        )
    )
    f = training_setup
    c_train = f.candidate("t1", name="在培丁", phone="13800009011")
    services.submit_training_checkout(
        f.principal("t1"),
        name="在培丁",
        phone="13800009011",
        training_location="线上培训",
        intention="participate",
    )
    c_pass = f.candidate("t2", name="通过戊", phone="13800009012")
    services.submit_training_checkout(
        f.principal("t2"),
        name="通过戊",
        phone="13800009012",
        training_location="线上培训",
        intention="participate",
    )
    e_pass = ProjectTrainingEnrollment.objects.get(candidate=c_pass)
    services.assess_project_training(
        f.pm, c_pass.pk, outcome="passed", expected_version=e_pass.version
    )
    c_elim = f.candidate("t3", name="淘汰己", phone="13800009013")
    services.submit_training_checkout(
        f.principal("t3"),
        name="淘汰己",
        phone="13800009013",
        training_location="线上培训",
        intention="participate",
    )
    e_elim = ProjectTrainingEnrollment.objects.get(candidate=c_elim)
    services.assess_project_training(
        f.pm, c_elim.pk, outcome="eliminated", expected_version=e_elim.version, subsidy_days=1
    )

    def ids(key):
        return {
            row["id"]
            for row in services.candidate_page(f.hr, query=CandidatePageQuery(first_day=key))[
                "items"
            ]
        }

    assert c_train.pk in ids("training")
    assert c_pass.pk not in ids("training")
    assert c_pass.pk in ids("passed")
    assert c_elim.pk in ids("eliminated")
    assert {c_train.pk, c_pass.pk, c_elim.pk}.isdisjoint(ids("pending"))


@pytest.mark.django_db
def test_arrivals_and_checkouts_support_filters_and_scope_isolation(
    training_setup, client, monkeypatch, settings
):
    f = training_setup
    monkeypatch.setattr(training_checkouts.timezone, "now", lambda: NOW)
    settings.FEISHU_CLIENT_ID = "training-app"
    other_pm = Person.objects.create(
        name="隔离经理",
        employee_no="PM-OTHER",
        company=f.project.pm.company,
        employment_status="EMPLOYED",
    )
    other_project = Project.objects.create(
        project_code="isolated-project",
        project_name="隔离项目 B",
        pm=other_pm,
        status="OPERATING",
        customer=f.project.customer,
        requirement=f.project.requirement,
        is_legacy=False,
    )
    c1 = f.candidate("f1", name="张筛选", phone="13800009101")
    c1.details = {
        **c1.details,
        "recruitment_number": "REC-FILTER-01",
        "role": "语音标注专员",
        "recruiter": "联络甲",
    }
    c1.save(update_fields=["details"])

    c2 = f.candidate("f2", name="李拒绝", phone="13800009102")
    c2.details = {
        **c2.details,
        "recruitment_number": "REC-FILTER-02",
        "role": "客服专员",
        "recruiter": "联络乙",
        "first_day_status": "岗前培训中放弃",
    }
    c2.save(update_fields=["details"])

    c3 = f.candidate("f3", name="王隔离", phone="13800009103")
    c3.training_project = other_project
    c3.details = {
        **c3.details,
        "recruitment_number": "REC-FILTER-03",
        "project": "隔离项目 B",
        "role": "质量专员",
        "recruiter": "联络丙",
    }
    c3.save(update_fields=["training_project", "details"])

    by_role = services.arrival_candidate_page(f.hr, day=DAY, unsigned=False, q="语音标注")
    assert [row["id"] for row in by_role["items"]] == [c1.pk]

    by_num = services.arrival_candidate_page(f.hr, day=DAY, unsigned=False, q="REC-FILTER-02")
    assert [row["id"] for row in by_num["items"]] == [c2.pk]
    assert by_num["items"][0]["recruitment_number"] == "REC-FILTER-02"

    by_status = services.arrival_candidate_page(
        f.hr, day=DAY, unsigned=False, first_day_status="待确定", recruiter="联络甲"
    )
    assert [row["id"] for row in by_status["items"]] == [c1.pk]

    pm_view = services.arrival_candidate_page(f.pm, day=DAY, unsigned=True)
    pm_ids = {row["id"] for row in pm_view["items"]}
    assert c1.pk in pm_ids
    assert c3.pk not in pm_ids
    assert "隔离项目 B" not in pm_view["filter_options"]["projects"]
    assert "联络丙" not in pm_view["filter_options"]["recruiters"]

    services.submit_training_checkout(
        f.principal("f1"),
        name="张筛选",
        phone="13800009101",
        training_location="金山大厦4108",
        intention="participate",
    )
    services.submit_training_checkout(
        f.principal("f9"),
        name="未知人员",
        phone="13800009999",
        training_location="线上培训",
        intention="decline",
        decline_reason="时间冲突",
    )

    participate_page = services.training_checkout_page(
        f.hr,
        q="13800009101",
        intention="participate",
        match_state="matched",
        training_location="金山大厦4108",
    )
    assert participate_page["total"] == 1
    assert participate_page["items"][0]["name"] == "张筛选"

    pending_page = services.training_checkout_page(
        f.hr, submitted_from=DAY, submitted_to=DAY, intention="decline", match_state="pending"
    )
    assert pending_page["total"] == 1
    assert pending_page["items"][0]["name"] == "未知人员"
    assert set(pending_page["filter_options"]["training_locations"]) >= {"金山大厦4108", "线上培训"}

    with pytest.raises(HttpError):
        services.training_checkout_page(
            f.hr, submitted_from=DAY + timedelta(days=1), submitted_to=DAY
        )

    LoginGrant.objects.create(
        user=f.hr,
        tenant_key="training-tenant",
        employee_no="HR-FILTER",
        display_name=f.hr.username,
    )
    hr_identity = FeishuIdentity.objects.create(
        user=f.hr,
        app_id="training-app",
        tenant_key="training-tenant",
        employee_no="HR-FILTER",
        open_id="ou_hr_filter",
    )
    client.force_login(f.hr)
    session = client.session
    session["iam_identity_id"] = hr_identity.pk
    session["iam_auth_version"] = f.hr.auth_version
    session.save()
    resp = client.get(
        "/api/v1/hr/candidate-arrivals",
        {
            "day": DAY.isoformat(),
            "unsigned": "false",
            "q": "张筛选",
            "project": f.project.project_name,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    checkout_resp = client.get(
        "/api/v1/hr/training-checkouts",
        {"q": "未知人员", "match_state": "pending", "intention": "decline"},
    )
    assert checkout_resp.status_code == 200
    assert checkout_resp.json()["total"] == 1


@pytest.mark.django_db
def test_training_writeback_runs_http_outside_atomic_and_caps_source_failures(
    training_setup, monkeypatch
):
    from django.db import connection

    f = training_setup
    candidate = f.candidate()
    f.submit()
    row = candidate.training_writebacks.get()

    baseline_depth = len(connection.atomic_blocks)
    observed_depths = []

    def fail_upstream(*_args):
        observed_depths.append(len(connection.atomic_blocks))
        raise ValueError("training_source_unavailable")

    monkeypatch.setattr(integration, "write_candidate_training_source", fail_upstream)
    now = NOW
    for attempt_no in range(1, training_effects.ATTEMPTS + 1):
        monkeypatch.setattr(training_effects.timezone, "now", lambda t=now: t)
        services.write_candidate_training(row.pk)
        row.refresh_from_db()
        assert row.attempt_count == attempt_no
        assert row.error_code == "training_source_unavailable"
        if attempt_no < training_effects.ATTEMPTS:
            assert row.state == "pending"
        else:
            assert row.state == "failed"
        now = now + timedelta(minutes=2)

    assert observed_depths == [baseline_depth] * training_effects.ATTEMPTS

    # Once failed at ATTEMPTS, further invocations must not re-run HTTP infinitely.
    monkeypatch.setattr(training_effects.timezone, "now", lambda: now + timedelta(hours=1))
    services.write_candidate_training(row.pk)
    assert len(observed_depths) == training_effects.ATTEMPTS


@pytest.mark.django_db
def test_training_writeback_fences_concurrent_revision_created_during_unlocked_http(
    training_setup, monkeypatch
):
    from django.db import connection

    f = training_setup
    candidate = f.candidate()
    f.submit()
    initial = candidate.training_writebacks.get()
    baseline_depth = len(connection.atomic_blocks)

    def concurrent_write(*_args):
        assert len(connection.atomic_blocks) == baseline_depth
        # Simulate PM submitting final assessment while revision 1 HTTP is in flight.
        services.assess_project_training(f.pm, candidate.pk, outcome="passed", expected_version=1)

    monkeypatch.setattr(integration, "write_candidate_training_source", concurrent_write)
    services.write_candidate_training(initial.pk)
    initial.refresh_from_db()
    assert initial.state == "superseded"
    latest = candidate.training_writebacks.order_by("-revision").first()
    assert latest.revision == initial.revision + 1
    assert latest.state == "pending"
