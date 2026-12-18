"""负责人变更及项目结束后的培训、入职待办交接。"""

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink

from ..models import (
    Candidate,
    OnboardingAnomaly,
    OnboardingAnomalyDispatch,
    OnboardingHandoff,
    PendingOnboarding,
    ProjectTrainingEnrollment,
)
from .local_onboarding_account import _visible_local_onboarding
from .onboarding_access import (
    authorize_onboarding_action,
    onboarding_enabled,
    permits_onboarding_action,
)
from .onboarding_anomalies import _hr_target, _sync_dispatch, _target_user


def _candidate_onboardings(candidate):
    """JSON legacy links are read as evidence and never rewritten here."""
    return list(
        PendingOnboarding.objects.filter(
            Q(details__local_training_candidate_id=candidate.pk)
            | Q(details__local_training_candidate_id=str(candidate.pk)),
            status="ACTIVE",
        ).order_by("pk")
    )


def _training_pending(candidate):
    if candidate.details.get("training_flow") == "project_v1":
        return ProjectTrainingEnrollment.objects.filter(
            candidate=candidate, state="training"
        ).exists()
    training = candidate.details.get("local_training") or {}
    if (training.get("day_1") or {}).get("outcome") == "eliminated":
        return False
    second = training.get("day_2") or {}
    return not second or second.get("outcome", "passed") not in {"passed", "eliminated", "reserve"}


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


def _recipient(trigger, new_pm_id, *, training=False):
    if trigger == OnboardingHandoff.Trigger.PROJECT_ENDED:
        key, user, reason = _hr_target()
        if (
            training
            and user
            and not all(
                permits_onboarding_action(user, permission)
                for permission in (
                    "hr.view_candidate",
                    "hr.manage_candidate_training_scope",
                    "hr.correct_candidate_training",
                )
            )
        ):
            user, reason = None, "人事接收人缺少培训查看或接续办理权限"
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
    identity = {"onboarding": onboarding, "item_kind": item_kind, "trigger_key": trigger_key}
    if onboarding is None:
        identity["candidate"] = candidate
    try:
        with transaction.atomic():
            handoff, created = OnboardingHandoff.objects.select_for_update().get_or_create(
                **identity,
                defaults={"trigger": trigger, **defaults},
            )
            if not created:
                defaults.pop("original_recipient_key")
                defaults.pop("original_recipient_user")
                if (
                    all(getattr(handoff, field) == value for field, value in defaults.items())
                    and handoff.trigger == trigger
                ):
                    return handoff
                for field, value in {"trigger": trigger, **defaults}.items():
                    setattr(handoff, field, value)
                handoff.save(update_fields=[*defaults, "trigger"])
    except IntegrityError:
        handoff = OnboardingHandoff.objects.get(**identity)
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


def resolve_training_handoffs(actor, candidate_id):
    for handoff in (
        OnboardingHandoff.objects.select_for_update()
        .filter(candidate_id=candidate_id, item_kind=OnboardingHandoff.ItemKind.TRAINING)
        .exclude(state=OnboardingHandoff.State.RESOLVED)
    ):
        handoff.state = OnboardingHandoff.State.RESOLVED
        handoff.resolved_at = timezone.now()
        handoff.save(update_fields=["state", "resolved_at"])
        record_business_operation(
            actor=actor,
            action="onboarding.handoff_recorded",
            object_type="onboarding_handoff",
            object_id=handoff.pk,
            after={"state": handoff.state, "item_kind": handoff.item_kind},
            reason="培训评定已完成，交接事项办结",
        )


def recover_training_handoffs():
    """Reconcile ended-project training after missing HR configuration is repaired."""
    if not onboarding_enabled():
        return 0
    existing = (
        OnboardingHandoff.objects.filter(
            trigger=OnboardingHandoff.Trigger.PROJECT_ENDED,
            item_kind=OnboardingHandoff.ItemKind.TRAINING,
        )
        .exclude(state=OnboardingHandoff.State.RESOLVED)
        .values("candidate_id")
    )
    pending = Candidate.objects.filter(
        Q(project_training__state="training") | Q(pk__in=existing),
        training_project__status__in=TERMINAL_PROJECT_STATUSES,
        status="ACTIVE",
    )
    count = 0
    for candidate_id in pending.values_list("pk", flat=True):
        with transaction.atomic():
            # Assessments lock the candidate before the enrollment. Recheck the
            # fact under the same candidate lock so recovery cannot reopen it.
            candidate = Candidate.objects.select_for_update().get(pk=candidate_id)
            if (
                not _training_pending(candidate)
                or not Project.objects.filter(
                    pk=candidate.training_project_id, status__in=TERMINAL_PROJECT_STATUSES
                ).exists()
            ):
                continue
            recipient = _recipient(OnboardingHandoff.Trigger.PROJECT_ENDED, None, training=True)
            for onboarding in _candidate_onboardings(candidate) or [None]:
                _create_handoff(
                    actor=None,
                    candidate=candidate,
                    onboarding=onboarding,
                    anomaly=None,
                    item_kind=OnboardingHandoff.ItemKind.TRAINING,
                    trigger=OnboardingHandoff.Trigger.PROJECT_ENDED,
                    trigger_key=f"project_ended:{candidate.training_project_id}:training",
                    original_key="",
                    original_user=None,
                    recipient=recipient,
                )
                count += 1
    return count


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
    if actor is None or not actor.is_active or not actor.is_authenticated:
        raise PermissionDenied
    if trigger not in OnboardingHandoff.Trigger.values:
        raise HttpError(422, "不支持的人员交接类型")
    if onboarding_enabled() and not permits_onboarding_action(actor, "hr.change_pendingonboarding"):
        from modules.annotation import services as annotation

        annotation.authorize_personnel_handoff(
            actor, project_id, trigger, previous_pm_id=previous_pm_id, new_pm_id=new_pm_id
        )
    project = Project.objects.select_for_update().get(pk=project_id)
    if trigger == "PROJECT_ENDED" and project.status not in TERMINAL_PROJECT_STATUSES:
        raise HttpError(409, "项目尚未结束，不能转交人事")
    if trigger == "RESPONSIBLE_CHANGED" and project.pm_id != new_pm_id:
        raise HttpError(409, "项目负责人已变化，请核对当前负责人")
    candidates = list(
        Candidate.objects.filter(training_project_id=project_id, status="ACTIVE").order_by("pk")
    )
    recipient = _recipient(trigger, project.pm_id)
    result = []
    for candidate in candidates:
        rows = _candidate_onboardings(candidate)
        original_key = ""
        original_user = None
        if trigger == OnboardingHandoff.Trigger.RESPONSIBLE_CHANGED and previous_pm_id:
            original_key, original_user, _ = _person_recipient(previous_pm_id)
        if _training_pending(candidate):
            for onboarding in rows or [None]:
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
                        recipient=_recipient(trigger, project.pm_id, training=True),
                    )
                )
        for onboarding in rows:
            anomalies = list(
                OnboardingAnomaly.objects.filter(onboarding=onboarding).exclude(
                    state=OnboardingAnomaly.State.RESOLVED
                )
            )
            for anomaly in anomalies:
                if (
                    trigger == OnboardingHandoff.Trigger.RESPONSIBLE_CHANGED
                    and anomaly.recipient_role == OnboardingAnomaly.RecipientRole.HR
                ):
                    continue
                handoff = _create_handoff(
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
                result.append(handoff)
                _retarget_anomaly(anomaly, recipient=recipient, actor=actor)
    return result


def _retarget_anomaly(anomaly, *, recipient, actor):
    """Move an open anomaly to the new owner while retaining its history."""
    role, key, user, recipient_reason = recipient
    before = {
        "recipient_role": anomaly.recipient_role,
        "recipient_key": anomaly.recipient_key,
        "recipient_user_id": anomaly.recipient_user_id,
    }
    existing = (
        OnboardingAnomaly.objects.filter(
            onboarding=anomaly.onboarding,
            kind=anomaly.kind,
            reminder_date=anomaly.reminder_date,
            recipient_key=key,
        )
        .exclude(pk=anomaly.pk)
        .first()
    )
    if existing:
        anomaly.state = OnboardingAnomaly.State.RESOLVED
        anomaly.resolved_at = timezone.now()
        anomaly.reason = "已交接至同一接收人的现有异常待办"
        anomaly.handoff_basis = "project_ended" if role == "HR" else "responsible_changed"
        anomaly.save(
            update_fields=["state", "resolved_at", "reason", "handoff_basis", "evaluated_at"]
        )
        _sync_dispatch(
            anomaly,
            recipient_key=anomaly.recipient_key,
            recipient_user=anomaly.recipient_user,
            state=OnboardingAnomaly.State.RESOLVED,
        )
        record_business_operation(
            actor=actor,
            action="onboarding.anomaly_recipient_changed",
            object_type="onboarding_anomaly",
            object_id=anomaly.pk,
            before=before,
            after={"state": anomaly.state, "merged_into_anomaly_id": existing.pk},
            reason="交接至同一接收人已有异常，保留原记录并关闭重复待办",
        )
        return
    anomaly.recipient_role = role
    anomaly.recipient_key = key
    anomaly.recipient_user = user
    anomaly.handoff_basis = (
        "project_ended" if role == OnboardingHandoff.RecipientRole.HR else "responsible_changed"
    )
    if recipient_reason:
        anomaly.reason = "; ".join(item for item in (anomaly.reason, recipient_reason) if item)
    OnboardingAnomalyDispatch.objects.filter(
        anomaly=anomaly,
        channel=OnboardingAnomalyDispatch.Channel.INTERNAL_TODO,
        state=OnboardingAnomalyDispatch.State.QUEUED,
    ).exclude(recipient_key=key).update(
        state=OnboardingAnomalyDispatch.State.NOT_REQUIRED,
        failure_reason="已交接给新的负责人，无需继续发送给原接收人",
    )
    anomaly.save(
        update_fields=[
            "recipient_role",
            "recipient_key",
            "recipient_user",
            "handoff_basis",
            "reason",
            "evaluated_at",
        ]
    )
    _sync_dispatch(
        anomaly,
        recipient_key=key,
        recipient_user=user,
        state=anomaly.state,
    )
    record_business_operation(
        actor=actor,
        action="onboarding.anomaly_recipient_changed",
        object_type="onboarding_anomaly",
        object_id=anomaly.pk,
        before=before,
        after={
            "recipient_role": role,
            "recipient_key": key,
            "recipient_user_id": user.pk if user else None,
            "handoff_basis": anomaly.handoff_basis,
        },
        reason="负责人变更或项目结束后交接入职异常",
    )


def list_onboarding_handoffs(actor, *, project_id=None, onboarding_id=None):
    if not permits_onboarding_action(actor, "hr.view_candidate"):
        authorize_onboarding_action(actor, "hr.view_pendingonboarding")
    try:
        visible, _ = _visible_local_onboarding(actor)
    except PermissionDenied:
        visible = PendingOnboarding.objects.none()
    standalone = Q(onboarding__isnull=True, recipient_user=actor)
    if permits_onboarding_action(actor, "hr.manage_candidate_training_scope"):
        standalone = Q(onboarding__isnull=True)
    query = OnboardingHandoff.objects.filter(Q(onboarding_id__in=visible.values("pk")) | standalone)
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
