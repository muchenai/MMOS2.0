"""One project/date task and notification, with a live remaining-person list."""

from datetime import datetime, time, timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.approval import services as approval
from modules.approval.models import ApprovalTask
from modules.audit.services import record_business_operation
from modules.iam import services as iam

from ..models import (
    ProjectTrainingEnrollment,
    ProjectTrainingReminder,
    ProjectTrainingReminderRead,
    TrainingNotificationDelivery,
)
from .candidate_sample_supplement import lock_local_candidate_updates
from .project_training_periods import (
    assessment_project_ids,
    can_assess_candidate,
    require_training_actor,
)
from .training_checkouts import BUSINESS_TZ, arrival_candidates

TYPE = "HR_PROJECT_TRAINING"


def _pending(project_id, deadline):
    return ProjectTrainingEnrollment.objects.filter(
        project_id=project_id, deadline_on=deadline, state="training"
    )


def _enqueue_notice(pk):
    from ..tasks import deliver_training_notification_task

    transaction.on_commit(
        lambda: deliver_training_notification_task.apply_async(args=[pk], retry=False), robust=True
    )


def reconcile_training_reminder(project_id, deadline, *, actor=None):
    if project_id is None or deadline is None:
        return
    reminder = (
        ProjectTrainingReminder.objects.select_for_update()
        .filter(project_id=project_id, deadline_on=deadline)
        .first()
    )
    if reminder is None:
        return
    count = _pending(project_id, deadline).count()
    if not count and reminder.closed_at is None:
        reminder.closed_at = timezone.now()
        reminder.save(update_fields=["closed_at"])
        approval.finish_business_task(
            approval_type=TYPE,
            object_id=reminder.pk,
            actor_id=actor.pk if actor else None,
            status="APPROVED",
            at=reminder.closed_at,
        )
    elif count:
        approval.reassign_business_task(
            approval_type=TYPE, object_id=reminder.pk, snapshot={"remaining_count": count}
        )


@transaction.atomic
def _ensure_reminder(project_id, deadline):
    lock_local_candidate_updates()
    count = _pending(project_id, deadline).count()
    if not count:
        return None
    reminder, _ = ProjectTrainingReminder.objects.select_for_update().get_or_create(
        project_id=project_id, deadline_on=deadline
    )
    if reminder.task_id is None or reminder.closed_at is not None:
        task_round = reminder.task.round + 1 if reminder.task_id else 1
        reminder.task = approval.open_business_task(
            approval_type=TYPE,
            object_type="project_training_reminder",
            object_id=reminder.pk,
            initiator_id=None,
            round=task_round,
            snapshot={
                "project_id": project_id,
                "project_name": reminder.project.project_name,
                "deadline_on": deadline.isoformat(),
                "remaining_count": count,
            },
        )
        reminder.closed_at = None
        reminder.save(update_fields=["task", "closed_at"])
        record_business_operation(
            actor=None,
            action="project_training.reminder_created",
            object_type="project_training_reminder",
            object_id=reminder.pk,
            before={"state": "closed"} if task_round > 1 else None,
            after={
                "project_id": project_id,
                "remaining_count": count,
                "state": "pending",
            },
        )
    delivery, _ = TrainingNotificationDelivery.objects.get_or_create(
        key=f"assessment:{project_id}:{deadline}",
        defaults={"kind": "assessment", "business_date": deadline, "reminder": reminder},
    )
    if delivery.state in {"pending", "blocked"}:
        _enqueue_notice(delivery.pk)
    return reminder.pk


def schedule_training_operations(*, now=None):
    if not settings.HR_ONBOARDING_ENABLED:
        return {"reminders": 0}
    now = (now or timezone.now()).astimezone(BUSINESS_TZ)
    day = now.date()
    if now.hour >= 15:
        notice, created = TrainingNotificationDelivery.objects.get_or_create(
            key=f"recruitment:{day}", defaults={"kind": "recruitment", "business_date": day}
        )
        if created:
            _enqueue_notice(notice.pk)
    groups = ProjectTrainingEnrollment.objects.filter(
        state="training", project_id__isnull=False, deadline_on__lte=day
    )
    if now.hour < 17:
        groups = groups.filter(deadline_on__lt=day)
    count = 0
    for project_id, deadline in (
        groups.order_by().values_list("project_id", "deadline_on").distinct()
    ):
        count += bool(_ensure_reminder(project_id, deadline))
    return {"reminders": count}


def training_task_ids(actor, *, tab):
    if not settings.HR_ONBOARDING_ENABLED:
        return []
    projects = assessment_project_ids(actor)
    rows = ProjectTrainingReminder.objects.filter(project_id__in=projects, task__isnull=False)
    if tab == "PENDING":
        rows = rows.filter(closed_at__isnull=True, task__status="PENDING")
        return rows.values_list("task_id", flat=True)
    if tab == "TEAM_HANDLED":
        return (
            ApprovalTask.objects.filter(instance_id__in=rows.values("task__instance_id"))
            .exclude(status="PENDING")
            .values_list("pk", flat=True)
        )
    if tab == "HANDLED":
        # The reminder points at the latest round only. Keep earlier decisions in history.
        return (
            ApprovalTask.objects.filter(
                instance_id__in=rows.values("task__instance_id"), handled_by=actor
            )
            .exclude(status="PENDING")
            .values_list("pk", flat=True)
        )
    return []


def training_reminder_detail(actor, reminder_id, *, task_id=None):
    reminder = (
        ProjectTrainingReminder.objects.select_related("project")
        .filter(pk=reminder_id, project_id__in=assessment_project_ids(actor))
        .first()
    )
    if reminder is None:
        raise HttpError(403, "无权查看该项目培训待办")
    active = reminder.closed_at is None and (task_id is None or task_id == reminder.task_id)
    pending = (
        [
            row
            for row in _pending(reminder.project_id, reminder.deadline_on)
            .select_related("candidate")
            .order_by("pk")
            if can_assess_candidate(actor, row.candidate_id, reminder.project_id)
        ]
        if active
        else []
    )
    deadline = datetime.combine(reminder.deadline_on, time(18), tzinfo=BUSINESS_TZ)
    return {
        "id": reminder.pk,
        "project_id": reminder.project_id,
        "project_name": reminder.project.project_name,
        "deadline_on": reminder.deadline_on,
        "overdue": active and timezone.now() > deadline,
        "remaining_count": len(pending),
        "items": [
            {
                "candidate_id": row.candidate_id,
                "name": row.candidate.details.get("name"),
                "locked_days": row.locked_days,
                "version": row.version,
            }
            for row in pending
        ],
    }


def training_reminder_notifications(actor):
    require_training_actor(actor)
    person_id = iam.active_person_id(actor)
    return (
        ProjectTrainingReminder.objects.filter(
            Q(project__pm_id=person_id, project__pm__isnull=False)
            | Q(project__status__in=TERMINAL_PROJECT_STATUSES),
            project_id__in=assessment_project_ids(actor),
            task__isnull=False,
        )
        .select_related("project")
        .annotate(
            is_read=Exists(
                ProjectTrainingReminderRead.objects.filter(reminder_id=OuterRef("pk"), user=actor)
            )
        )
    )


def read_training_notifications(actor, ids=None):
    rows = training_reminder_notifications(actor)
    if ids is not None:
        rows = rows.filter(pk__in=ids)
    ProjectTrainingReminderRead.objects.bulk_create(
        [
            ProjectTrainingReminderRead(reminder_id=pk, user=actor)
            for pk in rows.values_list("pk", flat=True)
        ],
        ignore_conflicts=True,
    )


def _followup_text(day):
    candidates = (
        arrival_candidates(day)
        .exclude(training_checkouts__match_state="matched")
        .select_related("formal_source")
        .order_by("pk")
    )
    if not candidates.exists():
        return ""
    lines = [f"{day} 应到未签退人员"]
    for candidate in candidates:
        details = candidate.details
        owner = candidate.formal_source.snapshot.get("project_owner")
        if isinstance(owner, list):
            owner = "、".join(
                str(v.get("name", "")) if isinstance(v, dict) else str(v) for v in owner
            )
        lines.append(
            " | ".join(
                f"{label} {value or '待核对'}"
                for label, value in (
                    ("姓名", details.get("name")),
                    ("需求项目", details.get("project")),
                    ("项目负责人", owner),
                    ("招聘联络人", details.get("recruiter")),
                    ("应聘岗位", details.get("role")),
                )
            )
        )
    return "\n".join(lines)


def _notice_runnable(now):
    return (
        Q(state__in=["pending", "blocked"], next_attempt_at__isnull=True)
        | Q(state__in=["pending", "blocked"], next_attempt_at__lte=now)
        | Q(state="running", lease_until__lte=now)
    )


@transaction.atomic
def _claim_notice(pk):
    row = (
        TrainingNotificationDelivery.objects.select_for_update()
        .filter(pk=pk)
        .filter(_notice_runnable(timezone.now()))
        .first()
    )
    if row is None:
        return None
    if row.attempt_count >= 4:
        row.state = "failed"
        row.error_code = "training_notification_attempts_exhausted"
    else:
        row.state = "running"
        row.attempt_count += 1
        row.lease_token = uuid4()
        row.lease_until = timezone.now() + timedelta(minutes=3)
    row.save()
    return row if row.state == "running" else None


def deliver_training_notification(pk):
    from modules.integration.services import send_training_notification

    claimed = _claim_notice(pk)
    if claimed is None:
        return
    error = ""
    message_id = ""
    if claimed.kind == "recruitment":
        text = _followup_text(claimed.business_date)
        person_id = None
    else:
        reminder = claimed.reminder
        count = _pending(reminder.project_id, reminder.deadline_on).count()
        if reminder.project.status in TERMINAL_PROJECT_STATUSES:
            count = 0
        text = (
            f"{reminder.project.project_name} 项目培训待评 {count} 人，"
            f"截止日 {reminder.deadline_on} 18:00，请在 MMOS 待办中心办理。"
            if count
            else ""
        )
        person_id = reminder.project.pm_id
    try:
        if text:
            message_id = send_training_notification(
                kind=claimed.kind, person_id=person_id, text=text, message_key=claimed.key
            )
    except ValueError as exc:
        error = str(exc)
        if not error.startswith("training_") or not error.replace("_", "").isalnum():
            error = "training_notification_unavailable"
    with transaction.atomic():
        row = TrainingNotificationDelivery.objects.select_for_update().get(pk=pk)
        if row.lease_token != claimed.lease_token or row.lease_until <= timezone.now():
            return
        blocked = error in {
            "training_notifications_disabled",
            "training_recipient_unverified",
            "training_chat_unconfigured",
        }
        row.state = (
            "succeeded"
            if not error
            else "blocked"
            if blocked
            else "pending"
            if row.attempt_count < 4
            else "failed"
        )
        row.error_code = error
        if blocked:
            row.attempt_count -= 1
        row.next_attempt_at = (
            timezone.now() + timedelta(minutes=5 if blocked else 1) if error else None
        )
        row.message_id = message_id
        row.completed_at = timezone.now() if not error else None
        row.lease_token = row.lease_until = None
        row.save()
        record_business_operation(
            actor=None,
            action="project_training.notification",
            object_type="training_notification",
            object_id=pk,
            after={"state": row.state, "error_code": error},
        )


def recover_training_notifications():
    ids = (
        TrainingNotificationDelivery.objects.filter(_notice_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    for pk in ids:
        _enqueue_notice(pk)
