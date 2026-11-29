from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import User

from ..models import ApprovalAction, ApprovalInstance, ApprovalTask


def _type(approval_type, object_type=None):
    allowed = {
        "RECRUITMENT_REQUEST": "recruitment_request",
        "PROJECT_INITIATION": "project_initiation_request",
        "PROJECT_QUOTATION": "project_quote",
        "PROJECT_QUOTATION_AMENDMENT": "quotation_amendment",
        "PROJECT_ACCEPTANCE": "acceptance_batch",
        "PROJECT_OUTPUT_BACKFILL": "project_output_sync_job",
        "PROJECT_MONTHLY_ATTENDANCE": "monthly_attendance_submission",
        "PM_MONTH_ATTENDANCE": "attendance_month_change",
        "HR_CONTRACT_RENEWAL": "contract_renewal",
        "HR_PROJECT_TRAINING": "project_training_reminder",
        "HR_ONBOARDING_FOLLOWUP": "onboarding_anomaly_dispatch",
    }
    if approval_type not in allowed or (object_type and object_type != allowed[approval_type]):
        raise ValueError("Unsupported fixed approval type")
    return allowed[approval_type]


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
    return ApprovalTask.objects.create(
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
            instance__approval_type=approval_type, instance__object_id__in=object_ids
        )
        .order_by("round")
        .values_list("instance__object_id", "pk")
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
        task.status = status
        task.handled_by_id = actor_id
        task.handled_at = at
        task.save(update_fields=["status", "handled_by", "handled_at", "updated_at"])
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
