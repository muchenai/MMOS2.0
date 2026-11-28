"""Local renewal reminder facts before real notification delivery is configured."""

from datetime import date
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import ContractRenewal, Person
from .renewal_policy import confirmation_source_ready, lock_renewal_updates, record_person_id

EXPIRY_REMINDER_DAYS = frozenset({30, 25, 20, 15, 10, 5, 4, 3, 2, 1, 0})
TERMINAL_STAGES = frozenset({"已完成", "不续签"})


def _date_value(value):
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _reminder_fact(record, today):
    details = record.details if isinstance(record.details, dict) else {}
    original = details.get("original_contract")
    original = original if isinstance(original, dict) else {}
    ends_on = _date_value(details.get("original_ends_on")) or _date_value(original.get("ends_on"))
    stage = details.get("stage") or details.get("renewal_status") or details.get("process_status")
    if not ends_on or stage in TERMINAL_STAGES:
        return None
    if not confirmation_source_ready(record):
        return None
    initial_on = _date_value(details.get("initial_reminder_at"))
    if initial_on and today < initial_on:
        return None
    first = bool(
        initial_on and initial_on <= today and not details.get("initial_reminder_recorded_on")
    )
    due_days = (ends_on - today).days
    checkpoint = due_days in EXPIRY_REMINDER_DAYS or due_days < 0
    if not checkpoint and not first:
        return None
    key_suffix = str(due_days) if due_days >= 0 else f"overdue-{today.isoformat()}"
    assignee = details.get("assignee")
    assignee = assignee if isinstance(assignee, dict) else {}
    assignee_kind = details.get("assignee_kind") or assignee.get("kind")
    assignee_name = details.get("assignee_name") or assignee.get("name")
    if record.discovery_key and stage == "待PM确认":
        person = (
            Person.objects.select_related("manager").filter(pk=record_person_id(details)).first()
        )
        assignee_kind = "PM" if person and person.manager else "HR"
        assignee_name = person.manager.name if person and person.manager else "待人事指定确认人"
    return {
        "key": f"renewal:{record.pk}:expiry:{key_suffix}:{stage}"
        if checkpoint
        else f"renewal:{record.pk}:initial",
        "kind": "contract_renewal_expiry" if checkpoint else "contract_renewal_initial",
        "due_days": due_days,
        "original_ends_on": ends_on.isoformat(),
        "stage": stage,
        "recipient_kind": assignee_kind or "HR",
        "recipient_name": assignee_name or "人事",
        "scheduled_for": f"{today.isoformat()}T10:00:00+08:00",
        "state": "SCHEDULED_LOCAL",
        **({"reasons": ["initial", "expiry"] if checkpoint else ["initial"]} if first else {}),
    }


def refresh_contract_renewal_reminders(*, today=None):
    """Persist one deduplicated local reminder fact per due checkpoint.

    This deliberately stops before sending Feishu messages. The stored fact is
    the retryable handoff for a later notification adapter.
    """

    today = today or timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    created = 0
    existing = 0
    skipped = 0
    items = []
    for record_id in ContractRenewal.objects.filter(status="ACTIVE").values_list("pk", flat=True):
        with transaction.atomic():
            lock_renewal_updates()
            record = ContractRenewal.objects.select_for_update().get(pk=record_id)
            fact = _reminder_fact(record, today)
            if fact is None:
                skipped += 1
                continue
            details = record.details if isinstance(record.details, dict) else {}
            reminders = details.get("reminders")
            reminders = list(reminders) if isinstance(reminders, list) else []
            if any(item.get("key") == fact["key"] for item in reminders if isinstance(item, dict)):
                existing += 1
                items.append({"renewal_id": record.pk, **fact, "created": False})
                continue
            record.details = {
                **details,
                "reminders": [*reminders, fact],
                **(
                    {"initial_reminder_recorded_on": today.isoformat()}
                    if "initial" in fact.get("reasons", [])
                    else {}
                ),
            }
            record.save(update_fields=["details", "updated_at"])
            record_business_operation(
                actor=None,
                action="contract_renewal.reminder_scheduled",
                object_type="contract_renewal",
                object_id=record.pk,
                after={
                    "reminder_key": fact["key"],
                    "due_days": fact["due_days"],
                    "stage": fact["stage"],
                    "recipient_kind": fact["recipient_kind"],
                },
                reason="续签本地到期提醒事实已生成，等待通知适配器",
            )
            created += 1
            items.append({"renewal_id": record.pk, **fact, "created": True})
    return {
        "state": "READY",
        "created": created,
        "existing": existing,
        "skipped": skipped,
        "items": items,
    }
