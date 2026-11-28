"""Reconcile the current PM task and recover missing tasks after account restoration."""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.approval.models import ApprovalTask
from modules.audit.services import record_business_operation

from ..models import ContractRenewal, Person
from .renewal_policy import confirmation_source_ready, lock_renewal_updates, record_person_id


def sync_contract_renewal_pm_tasks():
    """Move pending PM task snapshots to the employee's current manager."""
    from modules.approval import services as approval_services

    reassigned = 0
    unchanged = 0
    skipped = 0
    cancelled = 0
    created = 0
    items = []
    records = ContractRenewal.objects.filter(
        Q(status="ACTIVE", details__stage="待PM确认")
        | Q(
            pk__in=ApprovalTask.objects.filter(
                instance__approval_type="HR_CONTRACT_RENEWAL", status="PENDING"
            ).values("instance__object_id")
        )
    )
    for record_id in records.values_list("pk", flat=True):
        with transaction.atomic():
            lock_renewal_updates()
            record = ContractRenewal.objects.select_for_update().get(pk=record_id)
            details = record.details if isinstance(record.details, dict) else {}
            current_round = (
                details.get("round_no") or details.get("round") or details.get("current_round") or 1
            )
            employee_decision = details.get("employee_decision") or details.get("employee_opinion")
            pending_rounds = ApprovalTask.objects.filter(
                instance__approval_type="HR_CONTRACT_RENEWAL",
                instance__object_id=record.pk,
                status="PENDING",
            ).values_list("round", flat=True)
            valid = (
                record.status == "ACTIVE"
                and confirmation_source_ready(record)
                and details.get("stage") == "待PM确认"
                and employee_decision == "同意续签"
                and details.get("employee_decision_round", current_round) == current_round
            )
            for task_round in list(pending_rounds):
                if valid and task_round == current_round:
                    continue
                approval_services.finish_business_task(
                    approval_type="HR_CONTRACT_RENEWAL",
                    object_id=record.pk,
                    actor_id=None,
                    status="CANCELLED",
                    at=timezone.now(),
                    round=task_round,
                )
                cancelled += 1
                record_business_operation(
                    actor=None,
                    action="contract_renewal.pm_task_cancelled",
                    object_type="contract_renewal",
                    object_id=record.pk,
                    after={"task_round": task_round, "current_round": current_round},
                    reason="当前员工决定或轮次不再支持PM确认，关闭遗留待办",
                )
            if not valid:
                continue
            person_id = record_person_id(details)
            if person_id is None:
                skipped += 1
                continue
            person = Person.objects.filter(pk=person_id).first()
            from .renewal_notifications import schedule_renewal_event, usable_manager

            manager = usable_manager(record, person) if person else None
            if person is None or manager is None:
                schedule_renewal_event(record, "source_review")
                skipped += 1
                continue
            manager_id = manager.pk
            task = approval_services.current_business_task(
                approval_type="HR_CONTRACT_RENEWAL", object_id=record.pk, lock=True
            )
            if task is None or task.round != current_round:
                from modules.iam.models import User

                initiator_id = details.get("employee_decided_by")
                if not User.objects.filter(pk=initiator_id).exists():
                    skipped += 1
                    schedule_renewal_event(record, "source_review")
                    continue
                task = approval_services.open_business_task(
                    approval_type="HR_CONTRACT_RENEWAL",
                    object_type="contract_renewal",
                    object_id=record.pk,
                    initiator_id=initiator_id,
                    round=current_round,
                    snapshot={
                        "person_id": person.pk,
                        "person_name": person.name,
                        "employee_no": person.employee_no,
                        "renewal_version": details.get("record_version", 1),
                        "manager_person_id": manager.pk,
                        "manager_name": manager.name,
                    },
                )
                created += 1
                record_business_operation(
                    actor=None,
                    action="contract_renewal.pm_task_restored",
                    object_type="contract_renewal",
                    object_id=record.pk,
                    after={"task_round": current_round, "pm_person_id": manager.pk},
                    reason="确认人账号恢复后补齐本轮有效待办",
                )
                schedule_renewal_event(record, "employee_agreed")
                continue
            if task.status != "PENDING":
                skipped += 1
                continue
            snapshot = task.details.get("snapshot", {}) if isinstance(task.details, dict) else {}
            previous_manager_id = snapshot.get("manager_person_id")
            if previous_manager_id == manager_id:
                unchanged += 1
                continue
            changed_at = timezone.now().isoformat()
            assignment_history = snapshot.get("manager_assignment_history")
            assignment_history = (
                list(assignment_history) if isinstance(assignment_history, list) else []
            )
            assignment_history.append(
                {
                    "from_person_id": previous_manager_id,
                    "to_person_id": manager.pk,
                    "changed_at": changed_at,
                }
            )
            approval_services.reassign_business_task(
                approval_type="HR_CONTRACT_RENEWAL",
                object_id=record.pk,
                snapshot={
                    "manager_person_id": manager.pk,
                    "manager_name": manager.name,
                    "manager_assignment_history": assignment_history,
                    "reassigned_at": changed_at,
                },
            )
            record_business_operation(
                actor=None,
                action="contract_renewal.pm_task_reassigned",
                object_type="contract_renewal",
                object_id=record.pk,
                after={
                    "previous_manager_person_id": previous_manager_id,
                    "current_manager_person_id": manager.pk,
                },
                reason="人员当前归属PM已变更，续签待办已更新为当前PM",
            )
            reassigned += 1
            schedule_renewal_event(
                record,
                "pm_reassigned",
                event_key=f"pm-transfer:{task.pk}:{len(assignment_history)}",
            )
            items.append(
                {
                    "renewal_id": record.pk,
                    "previous_manager_person_id": previous_manager_id,
                    "current_manager_person_id": manager.pk,
                }
            )
    return {
        "state": "READY",
        "reassigned": reassigned,
        "unchanged": unchanged,
        "skipped": skipped,
        "cancelled": cancelled,
        "created": created,
        "items": items,
    }
