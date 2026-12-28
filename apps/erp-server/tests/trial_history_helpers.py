"""Seed pre-retirement approval receipts without reopening the business workflow."""

from django.utils import timezone

from modules.approval.models import ApprovalInstance, ApprovalTask


def legacy_trial_task(
    trial, *, initiator_id, status="PENDING", handled_by_id=None, round_number=1, progress=None
):
    project = trial.project
    at = None if status == "PENDING" else timezone.now()
    instance, _ = ApprovalInstance.objects.update_or_create(
        approval_type="TRIAL_FAILURE_CONFIRM",
        object_type="project_trial",
        object_id=trial.pk,
        defaults={"current_round": round_number, "status": status, "decided_at": at},
    )
    return ApprovalTask.objects.create(
        instance=instance,
        round=round_number,
        status=status,
        initiator_id=initiator_id,
        handled_by_id=handled_by_id,
        handled_at=at,
        details={
            "snapshot": {
                "project_id": project.pk,
                "project_name": project.project_name,
                "trial_id": trial.pk,
                "version": trial.version,
                "pm_id": project.pm_id,
            }
        },
        progress={
            "owner_pm_id": project.pm_id,
            "current_node_name": "外因确认",
            "assignee_scope_mode": "ROLE_POOL",
            "pending_candidates": [],
            **(progress or {}),
        },
    )
