from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import Customer, Project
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
def test_project_end_retargets_open_anomaly_and_queues_new_recipient(settings):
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
        source_key="handoff-anomaly-candidate", training_project=project, details={}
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

    rows = handoff_project_onboarding_items(
        actor,
        project_id=project.pk,
        trigger="PROJECT_ENDED",
    )

    assert len(rows) == 2
    anomaly.refresh_from_db()
    assert anomaly.recipient_role == OnboardingAnomaly.RecipientRole.HR
    assert anomaly.recipient_user_id == hr_owner.pk
    dispatch = OnboardingAnomalyDispatch.objects.get(
        anomaly=anomaly, recipient_key=f"hr:{hr_owner.pk}"
    )
    assert dispatch.state == OnboardingAnomalyDispatch.State.QUEUED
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
