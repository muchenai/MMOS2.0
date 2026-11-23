"""Local renewal task reconciliation before external PM notifications are enabled."""

from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import ContractRenewal, Person


def sync_contract_renewal_pm_tasks():
    """Move pending PM task snapshots to the employee's current manager."""
    from modules.approval import services as approval_services

    reassigned = 0
    unchanged = 0
    skipped = 0
    items = []
    records = ContractRenewal.objects.filter(status="ACTIVE", details__stage="待PM确认")
    for record_id in records.values_list("pk", flat=True):
        with transaction.atomic():
            record = ContractRenewal.objects.select_for_update().get(pk=record_id)
            details = record.details if isinstance(record.details, dict) else {}
            person_id = details.get("person_id") or details.get("personId")
            try:
                person_id = int(person_id)
            except (TypeError, ValueError):
                skipped += 1
                continue
            person = Person.objects.filter(pk=person_id).first()
            if person is None or person.manager_id is None:
                skipped += 1
                continue
            task = approval_services.current_business_task(
                approval_type="HR_CONTRACT_RENEWAL", object_id=record.pk, lock=True
            )
            if task is None or task.status != "PENDING":
                skipped += 1
                continue
            snapshot = task.details.get("snapshot", {}) if isinstance(task.details, dict) else {}
            previous_manager_id = snapshot.get("manager_person_id")
            if previous_manager_id == person.manager_id:
                unchanged += 1
                continue
            manager = Person.objects.filter(pk=person.manager_id).only("person_id", "name").first()
            if manager is None:
                skipped += 1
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
        "items": items,
    }
