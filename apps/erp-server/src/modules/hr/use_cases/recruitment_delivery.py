"""Durable recruitment delivery. Serialize every external write per request."""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from ..models.recruitment_requests import RecruitmentDelivery, RecruitmentRequest

logger = logging.getLogger(__name__)
LOCK_NAMESPACE = 78291


def prepare_recruitment_delivery(*args, **kwargs):
    from modules.integration.services import prepare_recruitment_delivery as execute

    return execute(*args, **kwargs)


def send_recruitment_delivery(*args, **kwargs):
    from modules.integration.services import send_recruitment_delivery as execute

    return execute(*args, **kwargs)


def schedule_recruitment_delivery(job_id):
    def enqueue():
        from ..tasks import dispatch_recruitment_delivery_task

        try:
            dispatch_recruitment_delivery_task.delay(job_id)
        except Exception:
            logger.warning("Recruitment job enqueue failed: job=%s", job_id)

    transaction.on_commit(enqueue)


def _locked_request(row):
    # Same advisory lock ordering as approval, assignment, expiry and reassign.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", [LOCK_NAMESPACE, row.request_id])
        return cursor.fetchone()[0]


def _stop(job, message):
    job.status = "STOPPED"
    job.error_message = message
    job.responded_at = timezone.now()
    job.save(update_fields=["status", "error_message", "responded_at", "updated_at"])


def _eligible(job, request):
    from .recruitment_requests import end_recruitment_request, recruitment_end_reason

    if recruitment_end_reason(request) and request.status != "ENDED":
        end_recruitment_request(request)
        request.refresh_from_db()
    if job.assignment_version != request.assignment_version or job.version != request.version:
        _stop(job, "已由新的分配结果替代")
        return False
    record_id = job.record_id or request.external_record_id
    if request.status == "ENDED" and not record_id:
        _stop(job, "招聘需求已结束，停止新增飞书记录")
        return False
    if request.status not in {"ACTIVE", "ENDED"} or not request.hr_person_id:
        _stop(job, "招聘需求尚未完成审批和HR分配")
        return False
    if request.status == "ENDED" and (
        not request.assigned_at or not request.ended_at or request.assigned_at > request.ended_at
    ):
        _stop(job, "需求结束后不能新增HR分配")
        return False
    # Never create a second record after an older create may have reached Feishu.
    if (
        not record_id
        and RecruitmentDelivery.objects.filter(
            request=request, operation="CREATE", status__in=["UNKNOWN", "RUNNING"]
        )
        .exclude(pk=job.pk)
        .exists()
    ):
        job.status = "UNKNOWN"
        job.error_code = "previous_create_unknown"
        job.error_message = "此前同步结果未确认，已暂停重试以避免重复提报"
        job.save(update_fields=["status", "error_code", "error_message", "updated_at"])
        return False
    return True


def dispatch_recruitment_delivery(job_id):
    if not settings.FEISHU_RECRUITMENT_WRITE_ENABLED:
        return
    job = RecruitmentDelivery.objects.filter(pk=job_id).first()
    if not job or not _locked_request(job):
        return
    try:
        _dispatch_locked(job.pk)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [LOCK_NAMESPACE, job.request_id])
    notify_recruitment_delivery_failure(job_id)


def _dispatch_locked(job_id):
    from modules.integration.services import RecruitmentDeliveryError

    with transaction.atomic():
        job = RecruitmentDelivery.objects.select_for_update().get(pk=job_id)
        request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
        if job.status != "PENDING" or not _eligible(job, request):
            return
        # The current immutable request revision, with the assignment frozen in the job.
        snapshot = request.snapshot
        record_id = job.record_id or request.external_record_id or ""
        job.status = "RUNNING"
        job.authorized_at = timezone.now()
        job.attempt_count += 1
        job.save(update_fields=["status", "authorized_at", "attempt_count", "updated_at"])
    outcome = {}
    try:
        # Read and validate current metadata before each attempt; persist exact outgoing fields.
        fields = prepare_recruitment_delivery(
            snapshot,
            job.hr_snapshot["id"],
            update_only=bool(record_id),
            hr_snapshot=job.hr_snapshot,
            recruitment_request_id=request.pk,
        )
        with transaction.atomic():
            request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
            job.refresh_from_db()
            if not _eligible(job, request):
                return
            # Changed fields after a DEFINITE failure receive a fresh technical attempt token.
            if job.payload and job.payload != fields:
                import uuid

                job.client_token = uuid.uuid4()
            job.payload = fields
            job.record_id = record_id
            job.started_at = None
            job.save(
                update_fields=["payload", "record_id", "started_at", "client_token", "updated_at"]
            )

        def before_send():
            with transaction.atomic():
                current = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                job.refresh_from_db()
                if not _eligible(job, current):
                    return False
                job.started_at = timezone.now()
                job.save(update_fields=["started_at", "updated_at"])
                return True

        def on_written(record_id):
            with transaction.atomic():
                current = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                if current.external_record_id and current.external_record_id != record_id:
                    raise RecruitmentDeliveryError(
                        "record_conflict", "飞书记录关联不一致", unknown=True, record_id=record_id
                    )
                current.external_record_id = record_id
                current.save(update_fields=["external_record_id", "updated_at"])
                RecruitmentDelivery.objects.filter(pk=job.pk).update(record_id=record_id)

        outcome = send_recruitment_delivery(
            fields,
            client_token=str(job.client_token),
            record_id=record_id,
            before_send=before_send,
            on_written=on_written,
        )
        with transaction.atomic():
            request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
            job.refresh_from_db()
            returned_id = outcome["record_id"]
            if request.external_record_id and request.external_record_id != returned_id:
                raise RecruitmentDeliveryError(
                    "record_conflict", "飞书记录关联不一致", unknown=True
                )
            request.external_record_id = returned_id
            if outcome.get("external_number"):
                request.external_number = outcome["external_number"]
            request.save(update_fields=["external_record_id", "external_number", "updated_at"])
            job.record_id = returned_id
            job.status = "SUCCEEDED"
            job.error_code = ""
            job.error_message = ""
            job.responded_at = timezone.now()
            job.save(
                update_fields=[
                    "record_id",
                    "status",
                    "error_code",
                    "error_message",
                    "responded_at",
                    "updated_at",
                ]
            )
    except RecruitmentDeliveryError as exc:
        if exc.code == "delivery_stopped":
            return
        _failure(job, exc.code, str(exc), unknown=exc.unknown, record_id=exc.record_id)
    except Exception:
        # Never leak credentials or raw upstream body; a begun call may have succeeded remotely.
        job.refresh_from_db()
        _failure(
            job,
            "delivery_interrupted",
            "同步中断；请查看提报详情",
            unknown=job.started_at is not None,
            record_id=outcome.get("record_id", ""),
        )


def _failure(job, code, message, *, unknown=False, record_id=""):
    with transaction.atomic():
        job = RecruitmentDelivery.objects.select_for_update().get(pk=job.pk)
        job.status = "UNKNOWN" if unknown else "FAILED"
        job.recovery_attempts = 0
        job.next_attempt_at = None
        job.error_code = code
        job.error_message = message[:1000]
        job.responded_at = timezone.now()
        if record_id:
            request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
            if not request.external_record_id or request.external_record_id == record_id:
                request.external_record_id = record_id
                request.save(update_fields=["external_record_id", "updated_at"])
                job.record_id = record_id
        job.save(
            update_fields=[
                "status",
                "error_code",
                "error_message",
                "responded_at",
                "record_id",
                "recovery_attempts",
                "next_attempt_at",
                "updated_at",
            ]
        )


def notify_recruitment_delivery_failure(job_id):
    if not settings.FEISHU_RECRUITMENT_WRITE_ENABLED:
        return
    job = RecruitmentDelivery.objects.filter(pk=job_id).first()
    if not job or not _locked_request(job):
        return
    try:
        _notify_failure_locked(job_id)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [LOCK_NAMESPACE, job.request_id])


def _notify_failure_locked(job_id):
    from modules.integration.services import send_recruitment_failure_notification

    with transaction.atomic():
        job = (
            RecruitmentDelivery.objects.select_for_update(of=("self",))
            .select_related("request__project")
            .get(pk=job_id)
        )
        if (
            job.status not in {"FAILED", "UNKNOWN"}
            or job.notification_status == "SENT"
            or job.notification_attempts >= 4
        ):
            return
        job.notification_attempts += 1
        job.notification_status = "SENDING"
        job.save(update_fields=["notification_status", "notification_attempts"])
        request = job.request
        person_id = request.project.pm_id if request.project_id else request.applicant_person_id
        message = (
            f"招聘需求 #{request.pk} 同步未完成：{job.error_message}。请在MMOS招聘提报详情查看。"
        )
    try:
        send_recruitment_failure_notification(
            person_id, message, message_key=f"recruitment:{job_id}:failure"
        )
    except Exception:
        RecruitmentDelivery.objects.filter(pk=job_id).update(notification_status="FAILED")
    else:
        RecruitmentDelivery.objects.filter(pk=job_id).update(notification_status="SENT")


def recover_recruitment_deliveries(*, limit=100):
    """Durable outbox recovery; unknown creates are deliberately never replayed."""
    if not settings.FEISHU_RECRUITMENT_WRITE_ENABLED:
        return 0
    stale = timezone.now() - timedelta(minutes=5)
    stale_ids = list(
        RecruitmentDelivery.objects.filter(status="RUNNING", updated_at__lt=stale).values_list(
            "pk", flat=True
        )[:limit]
    )
    for job_id in stale_ids:
        job = RecruitmentDelivery.objects.get(pk=job_id)
        if not _locked_request(job):
            continue
        try:
            job.refresh_from_db()
            if job.status == "RUNNING":
                if job.started_at:
                    _failure(job, "worker_interrupted", "同步结果未确认，已暂停重试", unknown=True)
                else:
                    job.status = "PENDING"
                    job.save(update_fields=["status", "updated_at"])
        finally:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_unlock(%s, %s)", [LOCK_NAMESPACE, job.request_id]
                )
    known_ids = (
        RecruitmentDelivery.objects.filter(
            status="UNKNOWN",
            recovery_attempts__lt=4,
        )
        .exclude(record_id="")
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=timezone.now()))
        .values_list("pk", flat=True)[:limit]
    )
    for job_id in known_ids:
        _recover_known_delivery(job_id)
    ids = list(
        RecruitmentDelivery.objects.filter(status="PENDING")
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    for job_id in ids:
        schedule_recruitment_delivery(job_id)
    failed_ids = (
        RecruitmentDelivery.objects.filter(
            status__in=["FAILED", "UNKNOWN"], notification_attempts__lt=4
        )
        .exclude(notification_status="SENT")
        .values_list("pk", flat=True)[:limit]
    )
    for job_id in failed_ids:
        notify_recruitment_delivery_failure(job_id)
    return len(ids)


def _recover_known_delivery(job_id):
    from modules.integration.services import RecruitmentDeliveryError, read_recruitment_delivery

    job = RecruitmentDelivery.objects.get(pk=job_id)
    if not _locked_request(job):
        return
    try:
        job.refresh_from_db()
        if job.status != "UNKNOWN" or not job.record_id:
            return
        request = RecruitmentRequest.objects.get(pk=job.request_id)
        if request.assignment_version != job.assignment_version:
            return
        job.recovery_attempts += 1
        job.next_attempt_at = timezone.now() + timedelta(minutes=5)
        job.save(update_fields=["recovery_attempts", "next_attempt_at", "updated_at"])
        try:
            outcome = read_recruitment_delivery(job.payload, record_id=job.record_id)
        except RecruitmentDeliveryError as exc:
            # A successful GET proved this known-record HR update is not yet applied.
            # Make ONLY that same-record update retryable, never create a second record.
            if exc.code == "readback_mismatch" and job.operation == "UPDATE_HR":
                job.status = "FAILED"
                job.error_code = "hr_update_not_applied"
                job.error_message = "已确认原飞书记录的HR尚未更新，可重试补写"
                job.save(update_fields=["status", "error_code", "error_message", "updated_at"])
            return
        except Exception:
            return
        with transaction.atomic():
            request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
            if request.external_record_id != outcome["record_id"]:
                return
            if outcome.get("external_number"):
                request.external_number = outcome["external_number"]
                request.save(update_fields=["external_number", "updated_at"])
            job.status = "SUCCEEDED"
            job.responded_at = timezone.now()
            job.error_code = ""
            job.error_message = ""
            job.save(
                update_fields=[
                    "status",
                    "responded_at",
                    "error_code",
                    "error_message",
                    "updated_at",
                ]
            )
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [LOCK_NAMESPACE, job.request_id])
