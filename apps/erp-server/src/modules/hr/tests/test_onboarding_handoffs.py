from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.hr.models import (
    Candidate,
    OnboardingAnomaly,
    OnboardingAnomalyDispatch,
    OnboardingHandoff,
    PendingOnboarding,
    Person,
)
from modules.hr.services import handoff_project_onboarding_items
from modules.hr.use_cases.onboarding_handoffs import list_onboarding_handoffs
from modules.iam.models import User, UserPersonLink


def _reassignment_setup(settings, scope):
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="handoff-project-manager")
    new_actor, new_pm = create_ready_actor(settings, suffix="handoff-project-new")
    for code in ("annotation.view_project", "annotation.reassign_project"):
        grant_operation(person, code, scope)
    for code in ("hr.view_onboarding_cases", "hr.manage_onboarding_cases"):
        grant_operation(new_pm, code)
    customer = Customer.objects.create(customer_name="改派客户")
    requirement = ProjectRequirement.objects.create(name="改派需求", customer=customer)
    project = Project.objects.create(
        project_code="HANDOFF-NORMAL-REASSIGN",
        project_name="正常改派项目",
        customer=customer,
        requirement=requirement,
        pm=person,
        status="OPERATING",
        is_legacy=False,
    )
    return actor, person, new_actor, new_pm, project


@pytest.mark.django_db
@pytest.mark.parametrize("scope,with_candidate", [("all", True), ("self", True), ("self", False)])
def test_normal_project_reassignment_hands_off_without_hr_processing_permission(
    settings, scope, with_candidate
):
    from modules.annotation import services as annotation

    actor, person, new_actor, new_pm, project = _reassignment_setup(settings, scope)
    if with_candidate:
        candidate = Candidate.objects.create(source_key="normal-reassign", training_project=project)
    annotation.reassign_project(
        actor, project.pk, {"version": project.version, "pm_id": new_pm.pk, "reason": "负责人轮岗"}
    )
    project.refresh_from_db()
    assert project.pm_id == new_pm.pk
    if with_candidate:
        row = OnboardingHandoff.objects.get(candidate=candidate)
        assert row.original_recipient_key == f"user:{actor.pk}"
        assert row.recipient_user_id == new_actor.pk
        assert row.state == "OPEN"
        assert row.onboarding_id is None
    else:
        assert not OnboardingHandoff.objects.filter(project=project).exists()
    if scope == "self":
        with pytest.raises(Http404):
            annotation.project_detail(actor, project.pk)
        # Replaying the same PM identifiers cannot recreate the one-time authorization.
        with pytest.raises(Http404):
            handoff_project_onboarding_items(
                actor,
                project_id=project.pk,
                trigger="RESPONSIBLE_CHANGED",
                previous_pm_id=person.pk,
                new_pm_id=new_pm.pk,
            )


@pytest.mark.django_db
def test_reassignment_rejects_substituted_previous_pm_and_revokes_scope_on_failure(
    settings, monkeypatch
):
    from modules.annotation import services as annotation
    from modules.hr import services as hr

    actor, person, _, new_pm, project = _reassignment_setup(settings, "self")
    candidate = Candidate.objects.create(source_key="invalid-reassign", training_project=project)

    def substitute_previous_pm(actor, **params):
        params["previous_pm_id"] = new_pm.pk
        return handoff_project_onboarding_items(actor, **params)

    monkeypatch.setattr(hr, "handoff_project_onboarding_items", substitute_previous_pm)
    with pytest.raises(PermissionDenied):
        annotation.reassign_project(
            actor, project.pk, {"version": project.version, "pm_id": new_pm.pk, "reason": "轮岗"}
        )
    project.refresh_from_db()
    assert project.pm_id == person.pk
    assert not OnboardingHandoff.objects.filter(candidate=candidate).exists()

    # 即使随后项目变更为同一接收人，失败事务的交接授权也不可再用。
    Project.objects.filter(pk=project.pk).update(pm=new_pm)
    with pytest.raises(Http404):
        handoff_project_onboarding_items(
            actor,
            project_id=project.pk,
            trigger="RESPONSIBLE_CHANGED",
            previous_pm_id=person.pk,
            new_pm_id=new_pm.pk,
        )


@pytest.mark.django_db
def test_normal_project_closure_hands_off_without_hr_processing_permission(settings):
    from django.utils import timezone
    from tests.granular_settlement_helpers import create_settlement_context

    from modules.annotation import services as annotation
    from modules.approval.services import open_business_task

    settings.HR_ONBOARDING_ENABLED = True
    ctx = create_settlement_context(settings)
    ctx.batch.workflow_version = 2
    ctx.batch.is_final = True
    ctx.batch.status = "SUBMITTED"
    ctx.batch.acceptance_no = f"YS{ctx.batch.pk:06d}"
    ctx.batch.tax_basis = "EXCLUSIVE"
    ctx.batch.submitted_by = ctx.other
    ctx.batch.period_start = timezone.localdate()
    ctx.batch.period_end = timezone.localdate()
    ctx.batch.save(
        update_fields=[
            "workflow_version",
            "is_final",
            "status",
            "acceptance_no",
            "tax_basis",
            "submitted_by",
            "period_start",
            "period_end",
        ]
    )
    open_business_task(
        approval_type="PROJECT_ACCEPTANCE",
        object_type="acceptance_batch",
        object_id=ctx.batch.pk,
        initiator_id=ctx.other.pk,
        round=1,
        snapshot={},
    )
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    grant_operation(ctx.person, "annotation.approve_acceptance", "self")
    candidate = Candidate.objects.create(source_key="normal-close", training_project=ctx.project)
    annotation.acceptance_review(
        ctx.actor,
        ctx.batch.pk,
        {"version": ctx.batch.version, "approve": True, "tax_basis": "EXCLUSIVE"},
    )
    row = OnboardingHandoff.objects.get(candidate=candidate)
    assert row.trigger == "PROJECT_ENDED"
    assert row.state == "NEEDS_REVIEW"
    assert row.onboarding_id is None


@pytest.mark.django_db
def test_legacy_training_handoff_recovers_and_closes_on_final_assessment(settings):
    from modules.hr import services
    from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
    from modules.hr.use_cases.onboarding_handoffs import recover_training_handoffs

    settings.HR_ONBOARDING_ENABLED = True
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = None
    actor = User.objects.create_superuser(username="legacy-training-handoff-hr")
    project = Project.objects.create(
        project_code="LEGACY-HANDOFF",
        project_name="历史培训交接",
        customer=Customer.objects.create(customer_name="历史培训客户"),
        status="CLOSED",
    )
    schedule = {"day_one": "2026-11-20", "day_two": "2026-11-23"}
    candidate = Candidate.objects.create(
        source_key=COPY_SOURCE_PREFIX + "handoff",
        training_project=project,
        details={"local_training": {"day_1": {"outcome": "passed"}, "schedule": schedule}},
    )
    services.handoff_project_onboarding_items(actor, project_id=project.pk, trigger="PROJECT_ENDED")
    handoff = OnboardingHandoff.objects.get(candidate=candidate)
    assert handoff.state == "NEEDS_REVIEW"
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = actor.pk
    assert recover_training_handoffs() == 1
    handoff.refresh_from_db()
    assert handoff.state == "OPEN"
    candidate.refresh_from_db()
    candidate.details["local_training"] = {
        **candidate.details["local_training"],
        "day_2": {"outcome": "reserve", "reserve_requirement": "等待下一培训安排"},
    }
    candidate.save(update_fields=["details", "updated_at"])
    services.record_local_training_pass(
        actor,
        candidate.pk,
        day=2,
        outcome="passed",
        correction_reason="复核历史记录后更正为通过",
    )
    handoff.refresh_from_db()
    assert handoff.state == "RESOLVED"
    assert recover_training_handoffs() == 0
    candidate.refresh_from_db()
    assert candidate.details["local_training"]["schedule"] == schedule


@pytest.mark.django_db
def test_project_end_handoff_is_idempotent_and_keeps_training_facts(settings):
    actor = User.objects.create_superuser(username="handoff-actor", email="handoff@example.test")
    hr_owner = User.objects.create_superuser(username="handoff-hr", email="hr@example.test")
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = hr_owner.pk
    pm = Person.objects.create(employee_no="MCE-HANDOFF-PM", name="项目负责人")
    project = Project.objects.create(
        project_code="HANDOFF-PROJECT",
        project_name="交接测试项目",
        customer=Customer.objects.create(customer_name="交接客户"),
        pm=pm,
        status="CLOSED",
    )
    candidate = Candidate.objects.create(
        source_key="handoff-candidate",
        training_project=project,
        details={"local_training": {"day_1": {"passed_date": "2026-11-20"}}},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )

    first = handoff_project_onboarding_items(
        actor,
        project_id=project.pk,
        trigger="PROJECT_ENDED",
        previous_pm_id=pm.pk,
    )
    second = handoff_project_onboarding_items(
        actor,
        project_id=project.pk,
        trigger="PROJECT_ENDED",
        previous_pm_id=pm.pk,
    )

    assert len(first) == 1
    assert len(second) == 1
    row = OnboardingHandoff.objects.get(onboarding=onboarding)
    assert row.recipient_user_id == hr_owner.pk
    assert row.state == OnboardingHandoff.State.OPEN
    assert row.item_kind == OnboardingHandoff.ItemKind.TRAINING
    assert row.handoff_basis == "project_ended"
    assert OnboardingHandoff.objects.count() == 1


@pytest.mark.django_db
def test_responsible_change_without_authorized_recipient_keeps_reason(settings):
    actor = User.objects.create_superuser(username="handoff-actor-2")
    old_pm = Person.objects.create(employee_no="MCE-HANDOFF-OLD", name="旧负责人")
    new_pm = Person.objects.create(employee_no="MCE-HANDOFF-NEW", name="新负责人")
    project = Project.objects.create(
        project_code="HANDOFF-PROJECT-2",
        project_name="交接权限测试项目",
        customer=Customer.objects.create(customer_name="交接客户二"),
        pm=old_pm,
        status="OPERATING",
    )
    candidate = Candidate.objects.create(
        source_key="handoff-candidate-2", training_project=project, details={}
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    UserPersonLink.objects.create(user=actor, person=old_pm, created_by=actor)
    project.pm = new_pm
    project.save(update_fields=["pm"])

    rows = handoff_project_onboarding_items(
        actor,
        project_id=project.pk,
        trigger="RESPONSIBLE_CHANGED",
        previous_pm_id=old_pm.pk,
        new_pm_id=new_pm.pk,
    )

    assert len(rows) == 1
    row = OnboardingHandoff.objects.get(onboarding=onboarding)
    assert row.state == OnboardingHandoff.State.NEEDS_REVIEW
    assert "账号" in row.reason
    assert row.original_recipient_key == f"user:{actor.pk}"


@pytest.mark.django_db
@pytest.mark.parametrize("existing_hr_anomaly", [False, True])
def test_project_end_retargets_open_anomaly_and_queues_new_recipient(settings, existing_hr_anomaly):
    settings.HR_ONBOARDING_ENABLED = True
    actor = User.objects.create_superuser(username="handoff-anomaly-actor")
    hr_owner = User.objects.create_superuser(username="handoff-anomaly-hr")
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = hr_owner.pk
    project = Project.objects.create(
        project_code="HANDOFF-ANOMALY-PROJECT",
        project_name="异常交接测试项目",
        customer=Customer.objects.create(customer_name="异常交接客户"),
        status="CLOSED",
    )
    candidate = Candidate.objects.create(
        source_key="local-feishu-copy:tblsIL8VdEDP5xVA:handoff-anomaly",
        training_project=project,
        details={},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        state=OnboardingAnomaly.State.OPEN,
        recipient_role=OnboardingAnomaly.RecipientRole.PROJECT_MANAGER,
        recipient_key="project-manager:old",
        reminder_date=date(2026, 11, 20),
        reason="合同尚未取得有效签署结果",
    )
    old_dispatch = OnboardingAnomalyDispatch.objects.create(
        anomaly=anomaly,
        channel=OnboardingAnomalyDispatch.Channel.INTERNAL_TODO,
        recipient_key="project-manager:old",
        state=OnboardingAnomalyDispatch.State.QUEUED,
    )
    if existing_hr_anomaly:
        OnboardingAnomaly.objects.create(
            onboarding=onboarding,
            kind=anomaly.kind,
            reminder_date=anomaly.reminder_date,
            state="OPEN",
            recipient_role="HR",
            recipient_key=f"hr:{hr_owner.pk}",
            recipient_user=hr_owner,
        )

    rows = handoff_project_onboarding_items(
        actor,
        project_id=project.pk,
        trigger="PROJECT_ENDED",
    )

    assert len(rows) == (3 if existing_hr_anomaly else 2)
    anomaly.refresh_from_db()
    if existing_hr_anomaly:
        assert anomaly.state == "RESOLVED"
        assert OnboardingAnomaly.objects.filter(recipient_user=hr_owner, state="OPEN").count() == 1
    else:
        assert anomaly.recipient_role == OnboardingAnomaly.RecipientRole.HR
        assert anomaly.recipient_user_id == hr_owner.pk
    dispatch = OnboardingAnomalyDispatch.objects.get(
        anomaly__onboarding=onboarding, recipient_key=f"hr:{hr_owner.pk}"
    )
    assert dispatch.state == OnboardingAnomalyDispatch.State.SENT
    assert dispatch.provider_reference
    old_dispatch.refresh_from_db()
    assert old_dispatch.state == OnboardingAnomalyDispatch.State.NOT_REQUIRED


@pytest.mark.django_db
def test_project_visibility_cannot_bypass_onboarding_handoff_permission(settings):
    """项目负责人可见项目菜单，也必须单独拥有入职办理查看权限。"""
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="handoff-scope")
    grant_operation(person, "annotation.view_project", "self")
    project = Project.objects.create(
        project_code="HANDOFF-SCOPE-PROJECT",
        project_name="交接范围权限测试项目",
        customer=Customer.objects.create(customer_name="交接范围客户"),
        pm=person,
        status="OPERATING",
    )

    with pytest.raises(PermissionDenied):
        list_onboarding_handoffs(actor, project_id=project.pk)
