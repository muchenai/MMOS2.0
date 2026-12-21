"""租约领取 → 事务外读取 → 锁内重新核验 → HR 公开服务；错误只保存安全码。"""

from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.organization.services import lock_structure_mutation

from ..feishu.approval_client import ApprovalReadError
from ..feishu.approval_subject import ApprovalSubjectError
from ..feishu.oauth_client import FeishuError
from ..models import ApprovalEvidence, IntegrationInboxEvent, IntegrationSyncFailure
from .approval_evidence import (
    authority_for,
    read_approval,
    record_evidence,
    record_revocation_evidence,
)
from .approval_inbox import PROVIDER
from .personal_information import KIND, approved_payload, current_mapping


def _event(pk):
    return (
        IntegrationInboxEvent.objects.select_for_update(of=("self",))
        .select_related("config__tenant", "config__company")
        .get(pk=pk, provider=PROVIDER, verified_at__isnull=False)
    )


def _latest(event):
    return (
        IntegrationInboxEvent.objects.filter(
            provider=PROVIDER, correlation_key=event.correlation_key
        )
        .exclude(status="OBSERVED")
        .order_by("-event_version", "-pk")
        .values_list("pk", flat=True)
        .first()
        == event.pk
    )


@transaction.atomic
def _claim(event_id, due):
    lock_structure_mutation()
    event = _event(event_id)
    if event.status == "OBSERVED" or event.transport == "SDK_WEBSOCKET":
        return None
    now = timezone.now()
    if event.worker_token and event.lease_until and event.lease_until > now:
        return None
    if event.status == "PROCESSED" and not due:
        return None
    if event.status in {"CONFLICT", "IGNORED_STALE"} or event.round_attempt_count >= 4:
        return None
    if event.status == "FAILED" and (not event.next_attempt_at or event.next_attempt_at > now):
        return None
    if not _latest(event):
        event.status = "IGNORED_STALE"
        event.save(update_fields=["status", "updated_at"])
        return None
    event.worker_token, event.lease_until = uuid4(), now + timedelta(seconds=120)
    event.attempt_count += 1
    event.round_attempt_count += 1
    event.status, event.error_code, event.next_attempt_at = "PROCESSING", "", None
    event.save(
        update_fields=[
            "worker_token",
            "lease_until",
            "attempt_count",
            "round_attempt_count",
            "status",
            "error_code",
            "next_attempt_at",
            "updated_at",
        ]
    )
    return event


def _failed(event, code, retryable):
    with transaction.atomic():
        current = _event(event.pk)
        if current.worker_token != event.worker_token:
            return
        current.status = "FAILED" if retryable else "CONFLICT"
        current.error_code, current.last_error_at = code, timezone.now()
        current.next_attempt_at = (
            timezone.now() + timedelta(seconds=30 * current.round_attempt_count)
            if retryable and current.round_attempt_count < 4
            else None
        )
        current.worker_token = current.lease_until = None
        current.save(
            update_fields=[
                "status",
                "error_code",
                "last_error_at",
                "next_attempt_at",
                "worker_token",
                "lease_until",
                "updated_at",
            ]
        )
        IntegrationSyncFailure.objects.create(
            event=current,
            attempt_no=current.attempt_count,
            error_code=code,
            retryable=bool(current.next_attempt_at),
            occurred_at=timezone.now(),
            status="FAILED",
        )


@sensitive_variables()
def process_approval_inbox_event(event_id, *, due=False):
    from modules.hr import services as hr

    if not settings.FEISHU_APPROVAL_PROCESSING_ENABLED:
        return
    event = _claim(event_id, due)
    if event is None:
        return
    change = None
    try:
        grant = authority_for(event)
        detail, subject, contact = read_approval(event)
        personal = detail.approval_code == current_mapping().approval_code
        if personal and detail.actionable:
            values, bank, files = approved_payload(detail)
            attachment_keys = {field: sorted(items) for field, items in files.items()}
        with transaction.atomic():
            lock_structure_mutation()
            current = _event(event.pk)
            if current.worker_token != event.worker_token or current.lease_until <= timezone.now():
                return
            if not _latest(current):
                current.status = "IGNORED_STALE"
            else:
                latest_grant = authority_for(current)
                if (latest_grant.pk, latest_grant.version) != (grant.pk, grant.version):
                    raise PermissionDenied
                if personal and detail.actionable:
                    from .personnel_attachment_archive import reserve_approval_attachments

                    evidence = record_evidence(
                        current,
                        grant,
                        detail,
                        subject,
                        contact,
                        personal_digest=hr.personal_information_digest(
                            values, bank, attachment_keys
                        ),
                    )
                    change = hr.apply_personal_information_change(
                        evidence.pk, values, bank, attachment_keys
                    )
                    if change.status == "APPLIED":
                        reserve_approval_attachments(evidence, files, bank)
                elif detail.actionable:
                    evidence = record_evidence(current, grant, detail, subject, contact)
                    if current.transport == "API_CONFIRMED":
                        retry_command_id = current.details.get("execution_retry_command_id")
                        if retry_command_id is not None:
                            hr.resume_approval_change(evidence.pk, retry_command_id)
                    change = hr.stage_approval_change(evidence.pk)
                    change = hr.apply_approval_change(change.pk, evidence.pk)
                else:
                    definitive_revocation = bool(
                        detail.reverted
                        or detail.status in {"REVERTED", "CANCELED", "DELETED", "REJECTED"}
                    )
                    if not definitive_revocation:
                        if ApprovalEvidence.objects.filter(
                            event__config_id=current.config_id,
                            event__instance_code=current.instance_code,
                            event__approval_code=current.approval_code,
                            approval_status="APPROVED",
                        ).exists():
                            raise ApprovalReadError("approval_detail_not_current", retryable=True)
                    else:
                        evidence = record_revocation_evidence(current, grant, detail)
                        if evidence is not None:
                            change = (
                                hr.reconcile_personal_information_change(evidence.pk)
                                if evidence.change_type == KIND
                                else hr.reconcile_revoked_approval(evidence.pk)
                            )
                current.status = "PROCESSED"
                # 接收与到期复核是独立轮次；总尝试和失败回执仍保留。
                current.round_attempt_count = current.enqueue_attempts = 0
            current.processed_at = timezone.now()
            current.worker_token = current.lease_until = None
            current.save(
                update_fields=[
                    "status",
                    "processed_at",
                    "worker_token",
                    "lease_until",
                    "round_attempt_count",
                    "enqueue_attempts",
                    "updated_at",
                ]
            )
            return change
    except ApprovalReadError as exc:
        _failed(event, exc.code, exc.retryable)
    except ApprovalSubjectError as exc:
        _failed(event, exc.code, False)
    except FeishuError:
        _failed(event, "approval_contact_unavailable", False)
    except PermissionDenied:
        _failed(event, "approval_authority_denied", False)
    except (HttpError, ValidationError):
        _failed(event, "approval_business_conflict", False)


def process_due_approval_changes():
    from modules.hr import services as hr

    if not settings.FEISHU_APPROVAL_PROCESSING_ENABLED:
        return 0
    ids = hr.due_approval_event_ids()
    for pk in ids:
        source = IntegrationInboxEvent.objects.get(pk=pk)
        latest = (
            IntegrationInboxEvent.objects.filter(
                provider=PROVIDER, correlation_key=source.correlation_key
            )
            .exclude(status="OBSERVED")
            .order_by("-event_version", "-pk")
            .values_list("pk", "transport")
            .first()
        )
        # A newer receipt for the same instance may belong to the dedicated execution job.
        if latest is not None and latest[1] != "API_CONFIRMED":
            process_approval_inbox_event(latest[0], due=True)
            hr.hold_unprocessable_approval_change(latest[0])
    return len(ids)
