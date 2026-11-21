"""负责人变更及项目结束后的培训、入职待办交接。"""

from django.db import IntegrityError, transaction

from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink

from ..models import Candidate, OnboardingAnomaly, OnboardingHandoff, PendingOnboarding
from .local_onboarding_account import _visible_local_onboarding
from .onboarding_access import authorize_onboarding_action
from .onboarding_anomalies import _hr_target, _target_user


def _candidate_onboardings(candidate):
    """JSON legacy links are read as evidence and never rewritten here."""
    rows = PendingOnboarding.objects.filter(status="ACTIVE").order_by("pk")
    return [
        row
        for row in rows
        if str(row.details.get("local_training_candidate_id", "")) == str(candidate.pk)
    ]


def _training_pending(candidate):
    training = candidate.details.get("local_training") or {}
    second = training.get("day_2") or {}
    return second.get("outcome") not in {"passed", "eliminated", "reserve"}


def _person_recipient(person_id):
    links = list(
        UserPersonLink.objects.filter(person_id=person_id, user__is_active=True).select_related(
            "user"
        )
    )
    if len(links) != 1:
        return f"project-manager:{person_id}", None, "接收人账号缺失或存在多值冲突"
    user, reason = _target_user(links[0].user)
    return f"user:{links[0].user.pk}", user, reason


def _recipient(trigger, new_pm_id):
    if trigger == OnboardingHandoff.Trigger.PROJECT_ENDED:
        key, user, reason = _hr_target()
        return OnboardingHandoff.RecipientRole.HR, key, user, reason
    key, user, reason = _person_recipient(new_pm_id)
    return OnboardingHandoff.RecipientRole.PROJECT_MANAGER, key, user, reason


def _create_handoff(
    *,
    actor,
    candidate,
    onboarding,
    anomaly,
    item_kind,
    trigger,
    trigger_key,
    original_key,
    original_user,
    recipient,
):
    role, key, user, recipient_reason = recipient
    state = OnboardingHandoff.State.OPEN if user else OnboardingHandoff.State.NEEDS_REVIEW
    reason = recipient_reason or ""
    defaults = {
        "project_id": candidate.training_project_id,
        "candidate_id": candidate.pk,
        "anomaly_id": anomaly.pk if anomaly else None,
        "original_recipient_key": original_key,
        "original_recipient_user": original_user,
        "recipient_role": role,
        "recipient_key": key,
        "recipient_user": user,
        "state": state,
        "reason": reason,
        "handoff_basis": trigger.lower(),
        "resolved_at": None,
    }
    try:
        with transaction.atomic():
            handoff, created = OnboardingHandoff.objects.select_for_update().get_or_create(
                onboarding=onboarding,
                item_kind=item_kind,
                trigger_key=trigger_key,
                defaults={"trigger": trigger, **defaults},
            )
            if not created:
                for field, value in {"trigger": trigger, **defaults}.items():
                    setattr(handoff, field, value)
                handoff.save(update_fields=[*defaults, "trigger"])
    except IntegrityError:
        handoff = OnboardingHandoff.objects.get(
            onboarding=onboarding, item_kind=item_kind, trigger_key=trigger_key
        )
        created = False
    record_business_operation(
        actor=actor,
        action="onboarding.handoff_recorded",
        object_type="onboarding_handoff",
        object_id=handoff.pk,
        after={
            "item_kind": item_kind,
            "trigger": trigger,
            "recipient_key": key,
            "state": state,
            "created": created,
        },
    )
    return handoff


@transaction.atomic
def handoff_project_onboarding_items(
    actor,
    *,
    project_id,
    trigger,
    previous_pm_id=None,
    new_pm_id=None,
):
    """Create or refresh idempotent handoff records for one project."""
    candidates = list(
        Candidate.objects.select_for_update()
        .filter(training_project_id=project_id, status="ACTIVE")
        .order_by("pk")
    )
    recipient = _recipient(trigger, new_pm_id)
    result = []
    for candidate in candidates:
        rows = _candidate_onboardings(candidate)
        for onboarding in rows:
            original_key = ""
            original_user = None
            if trigger == OnboardingHandoff.Trigger.RESPONSIBLE_CHANGED and previous_pm_id:
                original_key, original_user, _ = _person_recipient(previous_pm_id)
            anomalies = list(
                OnboardingAnomaly.objects.filter(onboarding=onboarding).exclude(
                    state=OnboardingAnomaly.State.RESOLVED
                )
            )
            if _training_pending(candidate):
                result.append(
                    _create_handoff(
                        actor=actor,
                        candidate=candidate,
                        onboarding=onboarding,
                        anomaly=None,
                        item_kind=OnboardingHandoff.ItemKind.TRAINING,
                        trigger=trigger,
                        trigger_key=f"{trigger.lower()}:{project_id}:training",
                        original_key=original_key,
                        original_user=original_user,
                        recipient=recipient,
                    )
                )
            for anomaly in anomalies:
                result.append(
                    _create_handoff(
                        actor=actor,
                        candidate=candidate,
                        onboarding=onboarding,
                        anomaly=anomaly,
                        item_kind=OnboardingHandoff.ItemKind.ANOMALY,
                        trigger=trigger,
                        trigger_key=f"{trigger.lower()}:{project_id}:anomaly:{anomaly.pk}",
                        original_key=anomaly.recipient_key,
                        original_user=anomaly.recipient_user,
                        recipient=recipient,
                    )
                )
    return result


def list_onboarding_handoffs(actor, *, project_id=None, onboarding_id=None):
    authorize_onboarding_action(actor, "hr.view_pendingonboarding")
    visible, _ = _visible_local_onboarding(actor)
    query = OnboardingHandoff.objects.filter(onboarding_id__in=visible.values("pk"))
    if project_id is not None:
        query = query.filter(project_id=project_id)
    if onboarding_id is not None:
        query = query.filter(onboarding_id=onboarding_id)
    rows = query.select_related("recipient_user", "original_recipient_user").order_by("-pk")
    return [
        {
            "id": row.pk,
            "project_id": row.project_id,
            "candidate_id": row.candidate_id,
            "onboarding_id": row.onboarding_id,
            "item_kind": row.item_kind,
            "trigger": row.trigger,
            "original_recipient_key": row.original_recipient_key or None,
            "original_recipient_user_id": row.original_recipient_user_id,
            "recipient_role": row.recipient_role,
            "recipient_key": row.recipient_key,
            "recipient_user_id": row.recipient_user_id,
            "state": row.state,
            "reason": row.reason or None,
            "handoff_basis": row.handoff_basis,
            "handed_off_at": row.handed_off_at,
            "resolved_at": row.resolved_at,
        }
        for row in rows
    ]
