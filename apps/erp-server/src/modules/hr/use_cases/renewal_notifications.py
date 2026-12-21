"""Per-recipient notification outbox. Committed decisions survive delivery failures."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam import services as iam
from modules.iam.models import UserPersonLink
from modules.integration import services as integration

from ..models import ContractRenewal, Person, RenewalNotification
from .onboarding_access import permits_contract_action
from .renewal_policy import lock_renewal_updates, record_person_id, record_version, renewal_round

BJ = ZoneInfo("Asia/Shanghai")
SALT = "hr.renewal.employee-decision.v1"


def current_manager_id(record, person):
    assigned = record.details.get("assigned_confirmer") or {}
    candidate = (
        assigned.get("person_id")
        if assigned.get("round_no") == renewal_round(record.details)
        and assigned.get("manager_id_at_assignment") == person.manager_id
        else person.manager_id
    )
    return None if candidate == person.pk else candidate


def usable_manager(record, person):
    manager = (
        Person.objects.filter(
            pk=current_manager_id(record, person), status="ACTIVE", person_type="INTERNAL"
        )
        .exclude(pk=person.pk)
        .exclude(employment_status="LEFT")
        .first()
    )
    if manager is None:
        return None
    links = list(
        UserPersonLink.objects.filter(
            person=manager, user__is_active=True, user__is_integration_principal=False
        ).select_related("user")[:2]
    )
    return (
        manager if len(links) == 1 and iam.active_person_id(links[0].user) == manager.pk else None
    )


def _hr_people(person_id):
    from .contract_renewals import _visible_people

    result = []
    for link in UserPersonLink.objects.filter(
        user__is_active=True, user__is_integration_principal=False
    ).select_related("user", "person"):
        if iam.active_person_id(link.user) != link.person_id or not permits_contract_action(
            link.user, "hr.change_employmentcontract"
        ):
            continue
        try:
            if _visible_people(link.user).filter(pk=person_id).exists():
                result.append(link.person_id)
        except Exception:
            continue
    return sorted(set(result))


def _targets(record, reason):
    person = Person.objects.filter(pk=record_person_id(record.details)).first()
    if person is None:
        return []
    if person.employment_status == "LEFT" and reason not in {
        "source_review",
        "archive_failed",
        "issuance_failed",
    }:
        return []
    employee = [(person.pk, "EMPLOYEE")]

    def _hr():
        return [(pk, "HR") for pk in _hr_people(person.pk)]

    def _manager():
        manager_person = usable_manager(record, person)
        return [(manager_person.pk, "PM")] if manager_person else _hr()

    if reason in {"issuance_failed", "archive_failed", "stage_d7", "source_review", "expiry_hr"}:
        return _hr()
    if reason == "employee_agreed":
        return _manager()
    if reason in {"employee_declined", "not_renewed"}:
        return employee + _manager()
    if reason == "pm_declined":
        return employee
    if reason in {"issued", "completed"}:
        return employee
    stage = record.details.get("stage")
    if stage == "待员工确认":
        return employee
    if stage == "待PM确认":
        return _manager()
    if stage == "签署中":
        # Company/employee waiting steps are not inferred from one-party signature.
        return employee + _hr()
    return _hr()


def _queue_delivery(pk):
    if not getattr(settings, "FEISHU_RENEWAL_NOTIFICATIONS_ENABLED", False):
        return
    from ..tasks import deliver_renewal_notification_task

    def publish():
        try:
            with deliver_renewal_notification_task.app.connection_for_write(
                connect_timeout=0.5
            ) as broker:
                broker.transport_options = {
                    **broker.transport_options,
                    "socket_connect_timeout": 0.5,
                    "socket_timeout": 0.5,
                    "retry_on_timeout": False,
                }
                deliver_renewal_notification_task.apply_async(
                    args=[pk], connection=broker, retry=False
                )
        except Exception:
            import logging

            logging.getLogger(__name__).warning("renewal_notice_queue_unavailable notice_id=%s", pk)

    transaction.on_commit(publish, robust=True)


def schedule_renewal_event(record, reason, *, scheduled_for=None, daily=False, event_key=None):
    if reason in {"signing_progress", "archived"}:
        return
    scheduled_for = scheduled_for or timezone.now()
    key = event_key or (
        f"daily:{scheduled_for.astimezone(BJ).date()}"
        if daily
        else f"{reason}:{record.details.get('stage')}"
    )
    targets = _targets(record, reason)
    for person_id, role in dict(targets).items():
        notice, created = RenewalNotification.objects.get_or_create(
            renewal=record,
            round_no=renewal_round(record.details),
            event_key=key,
            recipient_id=person_id,
            defaults={"recipient_role": role, "reasons": [reason], "scheduled_for": scheduled_for},
        )
        if not created and reason not in notice.reasons:
            notice.reasons = [*notice.reasons, reason]
            notice.save(update_fields=["reasons", "updated_at"])
        if notice.state in {"QUEUED", "FAILED", "BLOCKED"}:
            _queue_delivery(notice.pk)
    if not targets:
        # Missing recipients remain observable without inventing an outbox owner.
        record.details = {**record.details, "notification_issue": "recipient_unconfigured"}
        record.save(update_fields=["details", "updated_at"])


def _card(record, notice):
    details = record.details
    employee = (
        notice.recipient_id == record_person_id(details) and notice.recipient_role == "EMPLOYEE"
    )
    subject = Person.objects.get(pk=record_person_id(details))
    expires = details.get("original_ends_on") or (details.get("original_contract") or {}).get(
        "ends_on"
    )
    text = "\n".join(
        [
            f"员工 {subject.name}（{subject.employee_no}）",
            f"原合同到期 {expires or '待核对'}",
            f"续签类型 {details.get('renewal_type') or '待核对'}",
            f"续签期间 {details.get('renewal_starts_on') or '待核对'}"
            f" 至 {details.get('renewal_ends_on') or '待核对'}",
            f"当前进度 {details.get('stage')}",
        ]
    )
    if notice.recipient_role == "PM" and details.get("stage") == "待PM确认":
        text += "\n请确认是否同意该员工续签，并在 MMOS 当前待办提交决定。"
    if employee:
        salary = details.get("salary_snapshot")
        if not salary and details.get("stage") == "待员工确认":
            from .renewal_signing_basis import current_salary

            salary = current_salary(notice.recipient)
        if salary:
            text += f"\n本轮薪资 {salary['amount']} {salary['unit']}"
    if any(
        reason in notice.reasons for reason in ["employee_declined", "pm_declined", "not_renewed"]
    ):
        text += "\n本次已确定不续签，请按公司现有离职流程办理离职。"
    elements = [{"tag": "div", "text": {"tag": "plain_text", "content": text}}]
    if employee and details.get("stage") == "待员工确认":
        from .renewal_signing_basis import salary_basis_digest

        token = signing.dumps(
            {
                "renewal_id": record.pk,
                "person_id": notice.recipient_id,
                "round": renewal_round(details),
                "version": record_version(details),
                "salary_basis": salary_basis_digest(salary),
            },
            salt=SALT,
            compress=True,
        )
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": label},
                        "type": kind,
                        "value": {"renewal_token": token, "decision": decision},
                    }
                    for label, kind, decision in [
                        ("同意续签", "primary", "renew"),
                        ("不续签", "danger", "not_renewed"),
                    ]
                ],
            }
        )
    else:
        root = getattr(settings, "MMOS_PUBLIC_BASE_URL", "").rstrip("/")
        if root:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "查看续签待办"},
                            "url": f"{root}/todos",
                        }
                    ],
                }
            )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"合同续签 · {notice.recipient.employee_no}"}
        },
        "elements": elements,
    }


def deliver_renewal_notification(pk):
    if not getattr(settings, "FEISHU_RENEWAL_NOTIFICATIONS_ENABLED", False):
        return {"state": "DISABLED"}
    with transaction.atomic():
        lock_renewal_updates()
        notice = (
            RenewalNotification.objects.select_for_update()
            .select_related("renewal", "recipient")
            .get(pk=pk)
        )
        record = ContractRenewal.objects.select_for_update().get(pk=notice.renewal_id)
        if notice.state == "SENDING":
            if notice.lease_until and notice.lease_until < timezone.now():
                notice.state, notice.issue = "UNKNOWN", "delivery_outcome_unknown"
                notice.delivery_history = [
                    *notice.delivery_history,
                    {"state": "UNKNOWN", "at": timezone.now().isoformat(), "issue": notice.issue},
                ]
                notice.save(update_fields=["state", "issue", "delivery_history", "updated_at"])
            return {"state": notice.state}
        if (
            notice.state in {"SENT", "UNKNOWN", "CANCELED"}
            or notice.attempts >= 3
            or notice.scheduled_for > timezone.now()
        ):
            return {"state": notice.state}
        terminal = record.details.get("stage") in {"已完成", "不续签"}
        immediate_terminal = any(
            reason in notice.reasons
            for reason in [
                "completed",
                "employee_declined",
                "pm_declined",
                "not_renewed",
                "archive_failed",
                "source_review",
                "issuance_failed",
            ]
        )
        targets = {
            person_id for reason in notice.reasons for person_id, _ in _targets(record, reason)
        }
        if (
            record.status != "ACTIVE"
            or notice.round_no != renewal_round(record.details)
            or (terminal and not immediate_terminal)
            or notice.recipient_id not in targets
        ):
            notice.state = "CANCELED"
            notice.save(update_fields=["state", "updated_at"])
            return {"state": "CANCELED"}
        try:
            card = _card(record, notice)
        except HttpError:
            notice.state, notice.issue = "BLOCKED", "salary_source_unverified"
            notice.save(update_fields=["state", "issue", "updated_at"])
            schedule_renewal_event(record, "source_review")
            return {"state": "BLOCKED"}
        notice.state, notice.lease_until = "SENDING", timezone.now() + timedelta(minutes=2)
        notice.attempts += 1
        notice.delivery_history = [
            *notice.delivery_history,
            {"state": "SENDING", "at": timezone.now().isoformat(), "attempt": notice.attempts},
        ]
        notice.save(
            update_fields=["state", "lease_until", "attempts", "delivery_history", "updated_at"]
        )
    try:
        message_id = integration.send_renewal_notification(
            person_id=notice.recipient_id, card=card, message_key=f"renewal-notice:{pk}"
        )
    except ValueError:
        result_state, issue, message_id = "BLOCKED", "recipient_or_configuration_unverified", ""
    except Exception as exc:
        result_state = "FAILED" if str(exc) == "bot_send_rejected" else "UNKNOWN"
        issue, message_id = "notification_delivery_failed", ""
    else:
        result_state, issue = "SENT", ""
    with transaction.atomic():
        notice = RenewalNotification.objects.select_for_update().get(pk=pk)
        notice.state, notice.issue, notice.message_id = result_state, issue, message_id
        notice.sent_at = timezone.now() if result_state == "SENT" else None
        notice.delivery_history = [
            *notice.delivery_history,
            {
                "state": result_state,
                "at": timezone.now().isoformat(),
                "issue": issue,
                "attempt": notice.attempts,
            },
        ]
        notice.lease_until = None
        notice.save()
    return {"state": result_state}


def maintain_renewal_notifications():
    for pk in RenewalNotification.objects.filter(
        Q(state__in=["QUEUED", "FAILED", "BLOCKED"], attempts__lt=3) | Q(state="SENDING"),
        scheduled_for__lte=timezone.now(),
    ).values_list("pk", flat=True)[:500]:
        _queue_delivery(pk)


def schedule_stage_reminders(record, today):
    details = record.details
    if details.get("stage") not in {"待员工确认", "待PM确认", "签署中"}:
        return
    from django.utils.dateparse import parse_datetime

    started = parse_datetime(details.get("stage_entered_at") or "")
    if started is None or timezone.is_naive(started):
        return
    days = (today - started.astimezone(BJ).date()).days
    if days in {3, 7}:
        due = datetime.combine(today, time(10), tzinfo=BJ)
        schedule_renewal_event(record, f"stage_d{days}", scheduled_for=due, daily=True)


def record_renewal_card_decision(actor, token, decision):
    try:
        data = signing.loads(token, salt=SALT, max_age=45 * 86400)
    except signing.BadSignature:
        raise HttpError(409, "确认卡片已失效，请重新打开当前续签待办") from None
    if iam.active_person_id(actor) != data.get("person_id"):
        raise HttpError(403, "仅本人可提交续签决定")
    from ..services import record_contract_renewal_employee_decision

    return record_contract_renewal_employee_decision(
        actor,
        data["renewal_id"],
        decision=decision,
        expected_round=data["round"],
        expected_version=data["version"],
        expected_salary_basis=data.get("salary_basis"),
    )
