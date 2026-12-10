from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.hr.models import OnboardingAnomaly, OnboardingAnomalyDispatch, PendingOnboarding
from modules.hr.tasks import refresh_onboarding_anomalies_task
from modules.hr.use_cases.onboarding_anomalies import (
    _fact,
    _priority,
    _write_anomaly,
    recheck_onboarding_anomaly,
    reminder_dates,
)
from modules.iam.models import User


def test_reminder_dates_and_priority_follow_beijing_calendar():
    assert {day.day for day in reminder_dates(2026, 2)} == {5, 10, 11, 12, 13, 14, 15, 20, 28}
    assert date(2028, 2, 29) in reminder_dates(2028, 2)


def test_env_optional_positive_int_parses_business_owner_user_id(monkeypatch):
    from django.core.exceptions import ImproperlyConfigured

    from erp_server.settings.base import env_optional_positive_int

    monkeypatch.delenv("HR_ONBOARDING_BUSINESS_OWNER_USER_ID", raising=False)
    assert env_optional_positive_int("HR_ONBOARDING_BUSINESS_OWNER_USER_ID") is None

    monkeypatch.setenv("HR_ONBOARDING_BUSINESS_OWNER_USER_ID", "  ")
    assert env_optional_positive_int("HR_ONBOARDING_BUSINESS_OWNER_USER_ID") is None

    monkeypatch.setenv("HR_ONBOARDING_BUSINESS_OWNER_USER_ID", "42")
    assert env_optional_positive_int("HR_ONBOARDING_BUSINESS_OWNER_USER_ID") == 42

    for bad in ("0", "-1", "abc"):
        monkeypatch.setenv("HR_ONBOARDING_BUSINESS_OWNER_USER_ID", bad)
        with pytest.raises(
            ImproperlyConfigured, match="HR_ONBOARDING_BUSINESS_OWNER_USER_ID_invalid"
        ):
            env_optional_positive_int("HR_ONBOARDING_BUSINESS_OWNER_USER_ID")


def test_anomaly_schedule_task_skips_without_configured_owner(settings):
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = None

    assert refresh_onboarding_anomalies_task.run() == {
        "state": "SKIPPED",
        "reason": "未配置有效的人事业务负责人",
    }
    assert _priority(date(2026, 11, 10), OnboardingAnomaly.Kind.CONTRACT_UNSIGNED)
    assert _priority(date(2026, 11, 15), OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE)
    assert not _priority(date(2026, 11, 20), OnboardingAnomaly.Kind.CONTRACT_UNSIGNED)
    assert not _priority(date(2026, 11, 10), OnboardingAnomaly.Kind.ACCOUNT_UNACTIVATED)


@pytest.mark.django_db
def test_anomaly_schedule_task_runs_with_configured_owner(settings, django_user_model):
    owner = django_user_model.objects.create_user(username="hr-owner", password="synthetic")
    owner.user_permissions.add(
        Permission.objects.get(codename="view_pendingonboarding"),
        Permission.objects.get(codename="change_pendingonboarding"),
    )
    settings.HR_ONBOARDING_BUSINESS_OWNER_USER_ID = owner.pk
    settings.HR_ONBOARDING_ENABLED = True

    # The Beijing calendar date must be resolved before the reminder-date check,
    # which used to raise TypeError once an owner was configured.
    assert refresh_onboarding_anomalies_task.run()["state"] == "COMPLETED"


def test_anomaly_fact_distinguishes_resolved_open_and_unknown():
    assert _fact(
        OnboardingAnomaly.Kind.ACCOUNT_UNACTIVATED,
        {"account": {"status": "activated"}},
    ) == (OnboardingAnomaly.State.RESOLVED, "")
    assert _fact(
        OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        {"contract_status": "unknown"},
    ) == (OnboardingAnomaly.State.NEEDS_REVIEW, "合同签署结果待核对")
    assert _fact(
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        {"material_check": {"state": "INCOMPLETE"}},
    ) == (OnboardingAnomaly.State.OPEN, "入职资料存在缺失项")


@pytest.mark.django_db
def test_anomaly_write_is_idempotent_for_same_case_kind_recipient_and_day():
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": "21"})
    recipient = (
        OnboardingAnomaly.RecipientRole.HR,
        "hr:unconfigured",
        None,
        "未配置人事业务负责人",
    )
    first = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        recipient,
        OnboardingAnomaly.State.NEEDS_REVIEW,
        "合同签署结果待核对",
        date(2026, 11, 10),
        True,
        "",
    )
    second = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        recipient,
        OnboardingAnomaly.State.RESOLVED,
        "",
        date(2026, 11, 10),
        True,
        "",
    )
    assert first.pk == second.pk
    assert OnboardingAnomaly.objects.count() == 1
    assert OnboardingAnomaly.objects.get(pk=first.pk).state == OnboardingAnomaly.State.RESOLVED
    dispatch = OnboardingAnomalyDispatch.objects.get(anomaly=first)
    assert dispatch.state == OnboardingAnomalyDispatch.State.NOT_REQUIRED
    assert dispatch.recipient_key == "hr:unconfigured"


@pytest.mark.django_db
def test_anomaly_write_queues_one_local_dispatch_and_blocks_missing_recipient():
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": "22"})
    recipient = (
        OnboardingAnomaly.RecipientRole.PROJECT_MANAGER,
        "project-manager:22",
        None,
        "项目经理账号缺失或存在多值冲突",
    )
    anomaly = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.ACCOUNT_UNACTIVATED,
        recipient,
        OnboardingAnomaly.State.OPEN,
        "企业账号尚未激活",
        date(2026, 11, 20),
        False,
        "",
    )
    dispatch = OnboardingAnomalyDispatch.objects.get(anomaly=anomaly)
    assert dispatch.channel == OnboardingAnomalyDispatch.Channel.INTERNAL_TODO
    assert dispatch.state == OnboardingAnomalyDispatch.State.BLOCKED
    assert dispatch.failure_reason


@pytest.mark.django_db
def test_anomaly_write_reuses_dispatch_for_same_recipient_and_day(settings):
    recipient = User.objects.create_user(username="anomaly-recipient")
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": "23"})
    target = (
        OnboardingAnomaly.RecipientRole.HR,
        f"user:{recipient.pk}",
        recipient,
        "",
    )
    first = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        target,
        OnboardingAnomaly.State.OPEN,
        "入职资料存在缺失项",
        date(2026, 11, 20),
        False,
        "",
    )
    second = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        target,
        OnboardingAnomaly.State.OPEN,
        "入职资料存在缺失项",
        date(2026, 11, 20),
        False,
        "",
    )
    assert first.pk == second.pk
    assert OnboardingAnomalyDispatch.objects.filter(anomaly=first).count() == 1
    assert (
        OnboardingAnomalyDispatch.objects.get(anomaly=first).state
        == OnboardingAnomalyDispatch.State.BLOCKED
    )


@pytest.mark.django_db
def test_anomaly_rescan_preserves_sent_dispatch_and_timestamp():
    recipient = User.objects.create_user(username="anomaly-sent-recipient")
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": "24"})
    target = (
        OnboardingAnomaly.RecipientRole.HR,
        f"user:{recipient.pk}",
        recipient,
        "",
    )
    anomaly = _write_anomaly(
        row,
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        target,
        OnboardingAnomaly.State.OPEN,
        "入职资料存在缺失项",
        date(2026, 11, 20),
        False,
        "",
    )
    sent_at = datetime(2026, 11, 20, 2, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    dispatch = OnboardingAnomalyDispatch.objects.get(anomaly=anomaly)
    dispatch.state = OnboardingAnomalyDispatch.State.SENT
    dispatch.sent_at = sent_at
    dispatch.attempt_count = 1
    dispatch.save(update_fields=["state", "sent_at", "attempt_count", "updated_at"])

    _write_anomaly(
        row,
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        target,
        OnboardingAnomaly.State.OPEN,
        "入职资料存在缺失项",
        date(2026, 11, 20),
        False,
        "",
    )

    dispatch.refresh_from_db()
    assert dispatch.state == OnboardingAnomalyDispatch.State.SENT
    assert dispatch.sent_at == sent_at
    assert dispatch.attempt_count == 1


@pytest.mark.django_db
def test_recheck_requires_current_fact_before_resolve(settings, monkeypatch):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = User.objects.create_superuser(username="anomaly-processor")
    from modules.hr.models import Candidate

    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:anomaly-processor",
        details={"name": "异常处理测试"},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        state=OnboardingAnomaly.State.OPEN,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key=f"user:{actor.pk}",
        recipient_user=actor,
        reminder_date=date(2026, 11, 20),
    )
    row = {
        "id": onboarding.pk,
        "account": {"status": "activated"},
        "contract_status": "unsigned",
        "material_check": {"state": "COMPLETE"},
    }
    monkeypatch.setattr(
        "modules.hr.use_cases.local_onboarding_account.list_local_onboarding_accounts",
        lambda _actor: [row],
    )

    with pytest.raises(HttpError) as error:
        recheck_onboarding_anomaly(actor, anomaly.pk, require_resolved=True)
    assert error.value.status_code == 409
    anomaly.refresh_from_db()
    assert anomaly.state == OnboardingAnomaly.State.OPEN

    row["contract_status"] = "signed"
    result = recheck_onboarding_anomaly(actor, anomaly.pk, require_resolved=True)
    assert result["state"] == OnboardingAnomaly.State.RESOLVED
    anomaly.refresh_from_db()
    assert anomaly.resolved_at is not None


@pytest.mark.django_db
def test_recheck_scope_denies_anomaly_outside_visible_onboarding(settings):
    settings.HR_ONBOARDING_ENABLED = True
    actor = User.objects.create_user(username="anomaly-viewer")
    row = PendingOnboarding.objects.create(details={"local_training_candidate_id": "999999"})
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=row,
        kind=OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key="hr:unconfigured",
        reminder_date=date(2026, 11, 20),
    )

    with pytest.raises(PermissionDenied):
        recheck_onboarding_anomaly(actor, anomaly.pk)


@pytest.mark.django_db
def test_recheck_requires_assigned_recipient_for_scoped_processor(settings):
    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.hr.models import Candidate

    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="anomaly-scoped-processor")
    owner = User.objects.create_user(username="anomaly-assigned-owner")
    grant_operation(actor_person, "hr.view_onboarding_cases", "all")
    grant_operation(actor_person, "hr.manage_onboarding_cases", "department")
    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:scoped-anomaly",
        details={"name": "范围异常测试"},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
        state=OnboardingAnomaly.State.OPEN,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key=f"user:{owner.pk}",
        recipient_user=owner,
        reminder_date=date(2026, 11, 20),
    )

    with pytest.raises(PermissionDenied):
        recheck_onboarding_anomaly(actor, anomaly.pk)


@pytest.mark.django_db
def test_onboarding_followup_todos_hydrate_candidate_name_and_support_search(settings):
    from modules.approval import services as approval_services
    from modules.hr.models import Candidate

    settings.HR_ONBOARDING_ENABLED = True
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = User.objects.create_superuser(username="followup-hydrator")
    candidate = Candidate.objects.create(
        source_key="local-candidate-sample:followup-hydrator",
        details={"name": "林小满"},
    )
    onboarding = PendingOnboarding.objects.create(
        details={"local_training_candidate_id": str(candidate.pk)}
    )
    anomaly = OnboardingAnomaly.objects.create(
        onboarding=onboarding,
        kind=OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        state=OnboardingAnomaly.State.OPEN,
        recipient_role=OnboardingAnomaly.RecipientRole.HR,
        recipient_key=f"user:{actor.pk}",
        recipient_user=actor,
        reminder_date=date(2026, 11, 20),
    )
    dispatch = OnboardingAnomalyDispatch.objects.create(
        anomaly=anomaly,
        channel=OnboardingAnomalyDispatch.Channel.INTERNAL_TODO,
        state=OnboardingAnomalyDispatch.State.SENT,
        recipient_key=f"user:{actor.pk}",
        recipient_user=actor,
    )
    # Legacy snapshot without candidate name must still hydrate live from dispatch/onboarding.
    approval_services.open_business_task(
        approval_type="HR_ONBOARDING_FOLLOWUP",
        object_type="onboarding_anomaly_dispatch",
        object_id=dispatch.pk,
        initiator_id=None,
        round=1,
        snapshot={"anomaly_kind": "CONTRACT_UNSIGNED", "recipient_user_id": actor.pk},
    )

    inbox = approval_services.pending_inbox(
        actor, search="林小满", task_type="HR_ONBOARDING_FOLLOWUP"
    )
    assert inbox["count"] == 1
    row = inbox["items"][0]["approval"]
    assert "林小满" in row["title"]
    assert "林小满" in row["initiator_name"]
    missed = approval_services.pending_inbox(
        actor, search="不存在的候选人", task_type="HR_ONBOARDING_FOLLOWUP"
    )
    assert missed["count"] == 0
