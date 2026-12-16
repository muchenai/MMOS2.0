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


def send_recruitment_comment(*args, **kwargs):
    from modules.integration.services import send_recruitment_comment as execute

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


HR_ONLY_OPERATIONS = {"ASSIGN", "REASSIGN", "UPDATE_HR"}


def _has_prior_pending_or_failed(job, request):
    return (
        RecruitmentDelivery.objects.filter(request=request)
        .filter(Q(event_seq__lt=job.event_seq) | Q(event_seq=job.event_seq, pk__lt=job.pk))
        .exclude(status__in=["SUCCEEDED", "STOPPED"])
        .exists()
    )


def _schedule_next_pending(request_id):
    next_job = (
        RecruitmentDelivery.objects.filter(request_id=request_id, status="PENDING")
        .order_by("event_seq", "pk")
        .values_list("pk", flat=True)
        .first()
    )
    if next_job is not None:
        schedule_recruitment_delivery(next_job)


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
    record_id = job.record_id or request.external_record_id
    is_hr_bound = job.operation in HR_ONLY_OPERATIONS or (
        job.operation == "CREATE" and job.assignment_version > 0
    )
    if is_hr_bound and job.assignment_version != request.assignment_version:
        _stop(job, "已由新的分配结果替代")
        return False
    if job.operation == "CREATE":
        if request.status == "ENDED" and not record_id:
            _stop(job, "招聘需求已结束，停止新增飞书记录")
            return False
        if job.assignment_version > 0 and (
            request.status not in {"ACTIVE", "ENDED"} or not request.hr_person_id
        ):
            _stop(job, "招聘需求尚未完成审批和HR分配")
            return False
        if (
            job.assignment_version > 0
            and request.status == "ENDED"
            and (
                not request.assigned_at
                or not request.ended_at
                or request.assigned_at > request.ended_at
            )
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
        if record_id:
            _stop(job, "已关联飞书记录，无需重复建档")
            return False
        return True
    if job.operation in HR_ONLY_OPERATIONS:
        if request.status not in {"ACTIVE", "ENDED"} or not request.hr_person_id:
            _stop(job, "招聘需求尚未完成审批和HR分配")
            return False
        if request.status == "ENDED" and (
            not request.assigned_at
            or not request.ended_at
            or request.assigned_at > request.ended_at
        ):
            _stop(job, "需求结束后不能新增HR分配")
            return False
    if not record_id:
        prior_create_stopped = RecruitmentDelivery.objects.filter(
            request=request, operation="CREATE", status="STOPPED"
        ).exists()
        has_active_create = RecruitmentDelivery.objects.filter(
            request=request,
            operation="CREATE",
            status__in=["PENDING", "RUNNING", "FAILED", "UNKNOWN"],
        ).exists()
        if prior_create_stopped or (request.status == "ENDED" and not has_active_create):
            _stop(job, "需求已结束且未创建飞书记录，停止后续回写")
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
        if (
            job.status != "PENDING"
            or _has_prior_pending_or_failed(job, request)
            or not _eligible(job, request)
        ):
            return
        revision = request.revisions.filter(version=job.version).first()
        snapshot = revision.snapshot if revision else request.snapshot
        record_id = job.record_id or request.external_record_id or ""
        job.status = "RUNNING"
        job.authorized_at = timezone.now()
        job.attempt_count += 1
        job.save(update_fields=["status", "authorized_at", "attempt_count", "updated_at"])
    outcome = {}
    try:

        def before_send():
            with transaction.atomic():
                current = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                job.refresh_from_db()
                if not _eligible(job, current):
                    return False
                job.started_at = timezone.now()
                job.save(update_fields=["started_at", "updated_at"])
                return True

        def on_written(returned_record_id):
            with transaction.atomic():
                current = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                if current.external_record_id and current.external_record_id != returned_record_id:
                    raise RecruitmentDeliveryError(
                        "record_conflict",
                        "飞书记录关联不一致",
                        unknown=True,
                        record_id=returned_record_id,
                    )
                current.external_record_id = returned_record_id
                current.save(update_fields=["external_record_id", "updated_at"])
                RecruitmentDelivery.objects.filter(pk=job.pk).update(record_id=returned_record_id)

        def on_comment_written(comment_id):
            RecruitmentDelivery.objects.filter(pk=job.pk).update(
                record_id=record_id, external_comment_id=comment_id
            )

        if job.operation == "REJECT_COMMENT":
            comment_text = (job.payload or {}).get("reason") or request.rejection_reason
            with transaction.atomic():
                request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                job.refresh_from_db()
                if not _eligible(job, request):
                    return
                retrying_unknown = not job.external_comment_id and (
                    job.started_at is not None or job.recovery_attempts > 0 or job.attempt_count > 1
                )
                known_comment_ids = _known_comment_ids(job.request_id, job.pk)
                job.payload = {"reason": comment_text, "round": job.round}
                job.record_id = record_id
                job.started_at = None
                job.save(update_fields=["payload", "record_id", "started_at", "updated_at"])
            outcome = send_recruitment_comment(
                record_id=record_id,
                comment_text=comment_text,
                existing_comment_id=job.external_comment_id,
                check_existing=retrying_unknown,
                known_comment_ids=known_comment_ids,
                before_send=before_send,
                on_written=on_comment_written,
            )
            with transaction.atomic():
                request = RecruitmentRequest.objects.select_for_update().get(pk=job.request_id)
                job.refresh_from_db()
                job.record_id = record_id
                job.external_comment_id = outcome.get("comment_id", job.external_comment_id)
                job.status = "SUCCEEDED"
                job.error_code = ""
                job.error_message = ""
                job.responded_at = timezone.now()
                job.save(
                    update_fields=[
                        "record_id",
                        "external_comment_id",
                        "status",
                        "error_code",
                        "error_message",
                        "responded_at",
                        "updated_at",
                    ]
                )
                _schedule_next_pending(request.pk)
            return

        def _sync_ownership_source(ownership_info, missing_names):
            from modules.annotation.services import sync_project_to_feishu_master
            from modules.integration.services import (
                ProjectMasterSyncError,
                ensure_project_master_name_option,
            )

            if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
                raise RecruitmentDeliveryError(
                    "option_sync_failed",
                    f"招聘表项目名称列引用 1.0 项目主库选项，缺少 {'、'.join(missing_names)}，"
                    "当前未开启 1.0 项目主库同步开关",
                )
            ownership_type = (ownership_info or {}).get("type") or request.ownership_type
            if ownership_type == "PROJECT":
                target_project_id = (
                    (ownership_info or {}).get("id") or request.project_id or request.ownership_id
                )
                if not target_project_id:
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        "招聘提报缺少关联项目标识，无法自动同步至 1.0 项目主库",
                    )
                sync_result = sync_project_to_feishu_master(
                    int(target_project_id), force=True, wait_for_lock_seconds=5.0
                )
                if sync_result.get("status") != "SUCCEEDED":
                    if sync_result.get("action") == "locked":
                        detail = (
                            sync_result.get("error_message")
                            or "该项目正在同步至 1.0 项目主库，请稍后重试"
                        )
                    else:
                        detail = sync_result.get("error_message") or "同步未完成，请稍后重试"
                    raise RecruitmentDeliveryError(
                        "option_sync_failed",
                        f"自动同步项目至 1.0 项目主库失败：{detail}",
                    )
                return
            if ownership_type == "DEPARTMENT":
                for option_name in missing_names:
                    try:
                        ensure_project_master_name_option(option_name)
                    except ProjectMasterSyncError as exc:
                        raise RecruitmentDeliveryError(
                            "option_sync_failed",
                            f"自动补齐 1.0 项目主库选项「{option_name}」失败：{exc.message}",
                        ) from None
                return
            raise RecruitmentDeliveryError(
                "option_sync_failed",
                f"不支持的招聘归属类型 {ownership_type}，无法同步 1.0 项目主库选项",
            )

        # Read and validate current metadata before each attempt; persist exact outgoing fields.
        prepare_kwargs = {
            "hr_snapshot": job.hr_snapshot or None,
            "recruitment_request_id": request.pk,
        }
        if job.operation == "UPDATE_HR":
            prepare_kwargs["update_only"] = bool(record_id)
        else:
            prepare_kwargs["operation"] = job.operation
            prepare_kwargs["sync_options"] = True
            prepare_kwargs["sync_ownership_source"] = _sync_ownership_source
        fields = prepare_recruitment_delivery(
            snapshot,
            job.hr_snapshot.get("id"),
            **prepare_kwargs,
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

        send_kwargs = {
            "client_token": str(job.client_token),
            "record_id": record_id,
            "before_send": before_send,
            "on_written": on_written,
        }
        if job.operation == "RESUBMIT":
            send_kwargs["allow_form_update"] = True
        outcome = send_recruitment_delivery(fields, **send_kwargs)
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
            _schedule_next_pending(request.pk)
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
        .order_by("event_seq", "pk")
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


def _known_comment_ids(request_id, exclude_job_id):
    return tuple(
        cid
        for cid in RecruitmentDelivery.objects.filter(
            request_id=request_id, operation="REJECT_COMMENT"
        )
        .exclude(pk=exclude_job_id)
        .exclude(external_comment_id="")
        .values_list("external_comment_id", flat=True)
        if cid
    )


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
        if (
            job.operation in HR_ONLY_OPERATIONS
            and request.assignment_version != job.assignment_version
        ):
            return
        job.recovery_attempts += 1
        job.next_attempt_at = timezone.now() + timedelta(minutes=5)
        job.save(update_fields=["recovery_attempts", "next_attempt_at", "updated_at"])
        if job.operation == "REJECT_COMMENT":
            comment_text = (job.payload or {}).get("reason") or request.rejection_reason
            known_comment_ids = _known_comment_ids(job.request_id, job.pk)
            try:
                outcome = send_recruitment_comment(
                    record_id=job.record_id,
                    comment_text=comment_text,
                    existing_comment_id=job.external_comment_id,
                    check_existing=True,
                    known_comment_ids=known_comment_ids,
                    on_written=lambda cid: RecruitmentDelivery.objects.filter(pk=job.pk).update(
                        external_comment_id=cid
                    ),
                )
            except RecruitmentDeliveryError as exc:
                if not exc.unknown:
                    job.status = "FAILED"
                    job.error_code = exc.code
                    job.error_message = exc.message[:1000]
                    job.save(update_fields=["status", "error_code", "error_message", "updated_at"])
                return
            except Exception:
                return
            job.external_comment_id = outcome.get("comment_id", job.external_comment_id)
            job.status = "SUCCEEDED"
            job.responded_at = timezone.now()
            job.error_code = ""
            job.error_message = ""
            job.save(
                update_fields=[
                    "external_comment_id",
                    "status",
                    "responded_at",
                    "error_code",
                    "error_message",
                    "updated_at",
                ]
            )
            _schedule_next_pending(request.pk)
            return
        try:
            read_kwargs = {"record_id": job.record_id}
            if job.operation == "RESUBMIT":
                read_kwargs["allow_form_update"] = True
            outcome = read_recruitment_delivery(job.payload, **read_kwargs)
        except RecruitmentDeliveryError as exc:
            # A successful GET proved this known-record update is not yet applied.
            # Make ONLY that same-record update retryable, never create a second record.
            if exc.code == "readback_mismatch" and job.operation in {
                "APPROVE",
                "REJECT_FIELD",
                "RESUBMIT",
                "ASSIGN",
                "REASSIGN",
                "UPDATE_HR",
            }:
                job.status = "FAILED"
                job.error_code = (
                    "hr_update_not_applied"
                    if job.operation in HR_ONLY_OPERATIONS
                    else "update_not_applied"
                )
                job.error_message = (
                    "已确认原飞书记录的HR尚未更新，可重试补写"
                    if job.operation in HR_ONLY_OPERATIONS
                    else "已确认原飞书记录尚未更新到目标值，可重试补写"
                )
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
            _schedule_next_pending(request.pk)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [LOCK_NAMESPACE, job.request_id])
