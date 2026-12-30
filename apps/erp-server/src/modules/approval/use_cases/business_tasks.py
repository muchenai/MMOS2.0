from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import User

from ..models import ApprovalAction, ApprovalInstance, ApprovalTask

FIXED_BUSINESS_OBJECTS = {
    "RECRUITMENT_REQUEST": "recruitment_request",
    "PROJECT_INITIATION": "project_initiation_request",
    "PROJECT_QUOTATION": "project_quote",
    "PROJECT_QUOTATION_AMENDMENT": "quotation_amendment",
    "PROJECT_ACCEPTANCE": "acceptance_batch",
    "PROJECT_OUTPUT_BACKFILL": "project_output_sync_job",
    "PM_MONTH_ATTENDANCE": "attendance_month_change",
    "HR_CONTRACT_RENEWAL": "contract_renewal",
    "HR_PROJECT_TRAINING": "project_training_reminder",
    "HR_ONBOARDING_FOLLOWUP": "onboarding_anomaly_dispatch",
}


class TrialConfirmationConflict(ValueError):
    """The retired trial task does not match its approval instance."""


def pending_trial_failure_ids():
    return (
        ApprovalInstance.objects.filter(approval_type="TRIAL_FAILURE_CONFIRM")
        .filter(Q(status="PENDING") | Q(tasks__status="PENDING"))
        .values_list("object_id", flat=True)
        .distinct()
    )


@transaction.atomic
def retire_trial_failure_confirmation(
    *, trial_id, project_id, round_number, version, returned, actor_id, at, apply
):
    """Validate the original receipt, cancelling only live tasks when applying."""
    from .progress import finish

    instances = ApprovalInstance.objects.filter(
        approval_type="TRIAL_FAILURE_CONFIRM", object_id=trial_id
    )
    if apply:
        instances = instances.select_for_update()
    instances = list(instances)
    if len(instances) != 1 or instances[0].object_type != "project_trial":
        raise TrialConfirmationConflict("外因确认审批对象不一致")
    instance = instances[0]
    tasks = instance.tasks.filter(Q(status="PENDING") | Q(round=round_number))
    if apply:
        tasks = tasks.select_for_update()
    tasks = list(tasks)
    expected = "RETURNED" if returned else "PENDING"
    if (
        instance.status != expected
        or instance.current_round != round_number
        or len(tasks) != 1
        or tasks[0].round != round_number
        or tasks[0].status != expected
    ):
        raise TrialConfirmationConflict("外因确认审批状态或轮次不一致")
    task = tasks[0]
    snapshot = task.details.get("snapshot") if isinstance(task.details, dict) else None
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("project_id") != project_id
        or snapshot.get("trial_id") != trial_id
        or snapshot.get("version") != version
    ):
        raise TrialConfirmationConflict("外因确认审批快照与项目、试标或版本不一致")
    if not apply or returned:
        return
    finish(task, actor_id, "CANCELLED", at)
    instance.status = "CANCELLED"
    instance.decided_at = at
    instance.save(update_fields=["status", "decided_at", "updated_at"])


def _type(approval_type, object_type=None):
    expected = FIXED_BUSINESS_OBJECTS.get(approval_type)
    if expected is None or (object_type is not None and object_type != expected):
        raise ValueError("Unsupported fixed approval type")
    return expected


@transaction.atomic
def open_business_task(*, approval_type, object_type, object_id, initiator_id, round, snapshot):
    from modules.iam.services import active_person_id

    _type(approval_type, object_type)
    instance, _ = ApprovalInstance.objects.update_or_create(
        approval_type=approval_type,
        object_type=object_type,
        object_id=object_id,
        defaults={"status": "PENDING", "current_round": round, "decided_at": None},
    )
    if initiator_id is None and approval_type not in {
        "HR_PROJECT_TRAINING",
        "HR_ONBOARDING_FOLLOWUP",
    }:
        raise ValueError("Only business reminders may be system initiated")
    user = User.objects.get(pk=initiator_id) if initiator_id is not None else None
    person = Person.objects.filter(pk=active_person_id(user)).first() if user else None
    today = timezone.localdate()
    assignment = (
        EmploymentAssignment.objects.filter(
            person=person,
            status="ACTIVE",
            is_primary=True,
            effective_from__lte=today,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
        .select_related("organization")
        .first()
        if person
        else None
    )
    from .progress import freeze

    task = ApprovalTask.objects.create(
        instance=instance,
        initiator_id=initiator_id,
        round=round,
        status="PENDING",
        details={
            "snapshot": {
                **snapshot,
                "initiator_name": person.name
                if person
                else user.get_username()
                if user
                else "系统",
                "initiator_department": assignment.organization.organization_name
                if assignment
                else "",
            }
        },
    )
    return freeze(task)


def current_business_task(*, approval_type, object_id, lock=False):
    _type(approval_type)
    rows = ApprovalTask.objects.filter(
        instance__approval_type=approval_type, instance__object_id=object_id
    ).order_by("-round")
    if lock:
        rows = rows.select_for_update()
    return rows.first()


@transaction.atomic
def reassign_business_task(*, approval_type, object_id, snapshot):
    """Update the current task snapshot while preserving its business round."""
    _type(approval_type)
    task = (
        ApprovalTask.objects.select_for_update()
        .filter(
            instance__approval_type=approval_type,
            instance__object_id=object_id,
            status="PENDING",
        )
        .order_by("-round")
        .first()
    )
    if task is None:
        return None
    details = task.details if isinstance(task.details, dict) else {}
    task.details = {**details, "snapshot": {**details.get("snapshot", {}), **snapshot}}
    task.save(update_fields=["details", "updated_at"])
    return task


def business_task_ids(*, approval_type, object_ids):
    _type(approval_type)
    return dict(
        ApprovalTask.objects.filter(
            instance__approval_type=approval_type,
            instance__object_id__in=object_ids,
            status="PENDING",
            round=F("instance__current_round"),
        ).values_list("instance__object_id", "pk")
    )


@transaction.atomic
def finish_business_task(*, approval_type, object_id, actor_id, status, at, round=None):
    _type(approval_type)
    rows = ApprovalTask.objects.select_for_update().filter(
        instance__approval_type=approval_type, instance__object_id=object_id, status="PENDING"
    )
    if round is not None:
        rows = rows.filter(round=round)
    task = rows.first()
    if task:
        from modules.approval.use_cases.progress import finish

        finish(task, actor_id, status, at)
        ApprovalInstance.objects.filter(pk=task.instance_id, current_round=task.round).update(
            status=status, decided_at=at
        )
    return task


@transaction.atomic
def record_business_review(
    *, approval_type, object_type, object_id, actor_id, decision, reason, version, round, decided_at
):
    _type(approval_type, object_type)
    instance = ApprovalInstance.objects.select_for_update().get(
        approval_type=approval_type, object_type=object_type, object_id=object_id
    )
    details = dict(
        approval_type=approval_type,
        object_id=object_id,
        reviewer_id=actor_id,
        decision=decision,
        reason=reason,
        version=version,
        round=round,
    )
    instance.status = decision
    instance.details = details
    instance.current_round = round
    instance.decided_at = decided_at
    instance.save(update_fields=["status", "details", "current_round", "decided_at", "updated_at"])
    ApprovalAction.objects.create(
        instance=instance,
        status=decision,
        details=details,
        actor_id=actor_id,
        decision=decision,
        reason=reason,
        round=round,
        application_version=version,
        decided_at=decided_at,
    )
    return instance
