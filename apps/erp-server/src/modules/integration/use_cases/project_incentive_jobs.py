"""Durable per-instance reads, leases and creation-time polling with retained instances."""

import hashlib
import logging
from contextlib import suppress
from datetime import timedelta
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from ..feishu.project_incentive_client import (
    FeishuProjectIncentiveClient,
    ProjectIncentiveError,
    download_attachment,
)
from ..models import (
    ProjectIncentiveAttachment,
    ProjectIncentiveJob,
    ProjectIncentiveReceipt,
    ProjectIncentiveSource,
)
from ..storage import OwnedUploadConflict, save_owned_upload
from .file_locations import capture_file_storage, get_file_storage
from .project_incentive_configuration import (
    MANAGE,
    RETRY,
    require_actor,
    source_rows,
    tenant_names,
    valid_source,
)

logger = logging.getLogger(__name__)
LEASE = timedelta(minutes=5)
INTERVAL = timedelta(minutes=10)


def _enqueue(job_id):
    from ..tasks import process_project_incentive_job_task

    try:
        with process_project_incentive_job_task.app.connection_for_write(
            connect_timeout=0.5
        ) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            process_project_incentive_job_task.apply_async(
                args=[job_id], connection=broker, retry=False
            )
    except Exception:
        # Durable PENDING work is recovered by beat; external queue failure is not DB failure.
        logger.warning("project_incentive_enqueue_failed job=%s", job_id)


def _queue(source, instance_code):
    job, _ = ProjectIncentiveJob.objects.select_for_update().get_or_create(
        source=source, generation=source.generation, instance_code=instance_code
    )
    return job


def observe_event(body):
    from ..feishu.project_incentive_websocket import parse_trusted_event

    event = parse_trusted_event(body)
    with transaction.atomic():
        candidates = list(
            ProjectIncentiveSource.objects.select_for_update().filter(
                app_id=event.app_id,
                tenant_key=event.tenant_key,
                approval_code=event.approval_code,
                enabled=True,
            )[:2]
        )
        if len(candidates) != 1:
            raise ProjectIncentiveError("source_ambiguous")
        source = candidates[0]
        if not valid_source(source):
            raise ProjectIncentiveError("source_disabled")
        receipt, created = ProjectIncentiveReceipt.objects.get_or_create(
            source=source,
            generation=source.generation,
            request_id="event:" + hashlib.sha256(event.event_id.encode()).hexdigest(),
            defaults={"instance_code": event.instance_code, "payload_hash": event.payload_hash},
        )
        if not created:
            if receipt.payload_hash != event.payload_hash:
                raise ProjectIncentiveError("event_conflict")
            return receipt
        if event.operation_time < int(source.activated_at.timestamp() * 1000):
            return receipt
        job = _queue(source, event.instance_code)
        if event.operation_time <= job.event_time:
            return receipt
        job.event_time = event.operation_time
        job.state, job.attempt_count, job.error_code = "PENDING", 0, ""
        job.worker_token = job.lease_until = None
        job.next_attempt_at = timezone.now()
        job.save()
        transaction.on_commit(lambda: _enqueue(job.pk))
    return receipt


def job_out(job, *, actor=None, tenants=None, plan_labels=None):
    from modules.annotation.services import project_incentive_visible_plan_labels

    source = job.source
    resolved_tenants = tenants if tenants is not None else tenant_names([source.tenant_key])
    resolved_labels = (
        plan_labels
        if plan_labels is not None
        else (
            project_incentive_visible_plan_labels(actor, [(job.source_id, job.instance_code)])
            if actor is not None
            else {}
        )
    )
    label = resolved_labels.get((job.source_id, job.instance_code), {})
    return {
        key: getattr(job, key)
        for key in (
            "id",
            "source_id",
            "instance_code",
            "state",
            "source_status",
            "attempt_count",
            "error_code",
            "updated_at",
        )
    } | {
        "source_company_name": source.company.organization_name if source.company_id else "",
        "source_tenant_key": source.tenant_key,
        "source_tenant_name": resolved_tenants.get(source.tenant_key, ""),
        "serial_number": label.get("serial_number", ""),
        "source_project_name": label.get("source_project_name", ""),
    }


def jobs(actor, source_id=None, only_incomplete=False, offset=0, limit=20):
    from modules.annotation.services import project_incentive_visible_plan_labels

    actor = require_actor(actor, (MANAGE, RETRY))
    rows = (
        ProjectIncentiveJob.objects.select_related("source__company")
        .filter(source__in=source_rows(actor))
        .order_by("-updated_at", "-pk")
    )
    if source_id is not None:
        rows = rows.filter(source_id=source_id)
    if only_incomplete:
        rows = rows.filter(state__in=("PENDING", "PROCESSING", "FAILED"))
    page_rows = list(rows[offset : offset + limit])
    tenants = tenant_names(row.source.tenant_key for row in page_rows)
    plan_labels = project_incentive_visible_plan_labels(
        actor, [(row.source_id, row.instance_code) for row in page_rows]
    )
    return {
        "items": [
            job_out(row, actor=actor, tenants=tenants, plan_labels=plan_labels) for row in page_rows
        ],
        "total": rows.count(),
    }


def retry_job(actor, job_id, request_id):
    from modules.audit.services import record_business_operation

    actor = require_actor(actor, (RETRY,))
    source_id = (
        ProjectIncentiveJob.objects.filter(pk=job_id, source__in=source_rows(actor))
        .values_list("source_id", flat=True)
        .first()
    )
    if source_id is None:
        raise HttpError(404, "project_incentive_job_not_found")
    with transaction.atomic():
        source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
        job = ProjectIncentiveJob.objects.select_for_update().get(pk=job_id)
        if not valid_source(source) or source.generation != job.generation:
            raise HttpError(409, "project_incentive_source_changed")
        receipt, created = ProjectIncentiveReceipt.objects.get_or_create(
            source=source,
            generation=source.generation,
            request_id="retry:" + str(request_id),
            defaults={"instance_code": job.instance_code, "payload_hash": str(job.pk)},
        )
        if receipt.instance_code != job.instance_code:
            raise HttpError(409, "project_incentive_retry_conflict")
        if not created:
            return job_out(job, actor=actor)
        if job.state != "FAILED":
            raise HttpError(409, "project_incentive_retry_not_available")
        job.state, job.attempt_count, job.error_code = "PENDING", 0, ""
        job.next_attempt_at = timezone.now()
        job.save()
        record_business_operation(
            actor=actor,
            action="project_incentive_retry_requested",
            object_type="project_incentive_retry",
            object_id=job.pk,
            after={"source_id": source.pk, "job_id": job.pk, "generation": job.generation},
        )
        transaction.on_commit(lambda: _enqueue(job.pk))
    return job_out(job, actor=actor)


def _claim(job_id):
    source_id = (
        ProjectIncentiveJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    if source_id is None:
        return None
    with transaction.atomic():
        source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
        job = ProjectIncentiveJob.objects.select_for_update().get(pk=job_id)
        now = timezone.now()
        if not valid_source(source) or source.generation != job.generation:
            job.state = "STALE"
            job.save(update_fields=["state", "updated_at"])
            return None
        if (
            job.state != "PENDING"
            or job.attempt_count >= 4
            or (job.next_attempt_at and job.next_attempt_at > now)
        ):
            return None
        job.state, job.worker_token = "PROCESSING", uuid4()
        job.attempt_count += 1
        job.lease_until = now + LEASE
        job.save()
    return source, job


def _renew_lease(source, job):
    with transaction.atomic():
        current_source = ProjectIncentiveSource.objects.select_for_update().get(pk=source.pk)
        current = ProjectIncentiveJob.objects.select_for_update().get(pk=job.pk)
        now = timezone.now()
        if (
            not valid_source(current_source)
            or current_source.generation != job.generation
            or current.worker_token != job.worker_token
            or current.state != "PROCESSING"
            or current.lease_until is None
            or current.lease_until <= now
        ):
            raise ProjectIncentiveError("work_stale")
        current.lease_until = now + LEASE
        current.save(update_fields=["lease_until", "updated_at"])


def _reserve_attachment(source, job, entry, content, checksum):
    with transaction.atomic(durable=True):
        _renew_lease(source, job)
        row, _ = ProjectIncentiveAttachment.objects.select_for_update().get_or_create(
            source=source,
            generation=job.generation,
            instance_code=job.instance_code,
            group=entry["group"],
            identity=entry["identity"],
            defaults={
                "name": entry["name"],
                "status": "STAGED",
                "current": False,
                "size": len(content),
                "checksum": checksum,
            },
        )
        if row.checksum and row.checksum != checksum:
            raise ProjectIncentiveError("attachment_content_conflict")
        if not row.storage_key:
            backend, location = capture_file_storage()
            row.storage_key = (
                f"private/project-incentives/{source.pk}/{job.generation}/{uuid4().hex}"
            )
            row.storage_backend, row.storage_location, row.checksum = backend, location, checksum
            row.save(
                update_fields=[
                    "storage_key",
                    "storage_backend",
                    "storage_location",
                    "checksum",
                    "updated_at",
                ]
            )
        return row


def _store_attachment(row, content):
    storage = get_file_storage(row)
    with suppress(OwnedUploadConflict):
        save_owned_upload(storage, row.storage_key, ContentFile(content))
    # Complete readback also resolves a prior interrupted upload at this reserved key.
    checksum, size = hashlib.sha256(), 0
    with storage.open(row.storage_key, "rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checksum.update(chunk)
            size += len(chunk)
    if size != len(content) or checksum.hexdigest() != row.checksum:
        raise ProjectIncentiveError("attachment_content_conflict")


def _stage_files(source, job, result, staged):
    for item in result["attachments"]:
        entry = {key: item[key] for key in ("group", "identity", "name")}
        entry["_slot"] = item["identity"]
        try:
            # A signed authcode identifies no stable file. Always read current bytes,
            # and only reuse storage after independently recomputing their checksum.
            content = download_attachment(item["url"])
            checksum = hashlib.sha256(content).hexdigest()
            entry["identity"] = hashlib.sha256((item["identity"] + checksum).encode()).hexdigest()
            reserved = _reserve_attachment(source, job, entry, content, checksum)
            entry["_attachment_id"] = reserved.pk
            # The locator may outlive the stored object. Restore missing bytes at the
            # reserved key, and verify existing content without overwriting it.
            _store_attachment(reserved, content)
            staged.append(
                entry
                | {
                    "status": "READY",
                    "size": len(content),
                    "storage_key": reserved.storage_key,
                    "storage_backend": reserved.storage_backend,
                    "storage_location": reserved.storage_location,
                    "checksum": checksum,
                    "error_code": "",
                }
            )
        except ProjectIncentiveError as exc:
            staged.append(entry | {"status": "FAILED", "error_code": exc.code})
        except Exception:
            staged.append(
                entry | {"status": "FAILED", "error_code": "attachment_storage_unavailable"}
            )
        _renew_lease(source, job)
    for error in result["attachment_errors"]:
        staged.append(
            {
                "group": error["group"],
                "identity": hashlib.sha256(("error:" + error["group"]).encode()).hexdigest(),
                "name": "附件来源待核验",
                "status": "FAILED",
                "error_code": error["code"],
            }
        )
    return staged


def _verify_final_files(source, job, staged, final):
    by_slot = {
        (item["group"], item.get("_slot")): item for item in staged if item["status"] == "READY"
    }
    for item in final["attachments"]:
        staged_item = by_slot.get((item["group"], item["identity"]))
        if staged_item is None:
            continue
        try:
            checksum = hashlib.sha256(download_attachment(item["url"])).hexdigest()
        except ProjectIncentiveError:
            raise ProjectIncentiveError("attachment_final_read_failed", retryable=True) from None
        if checksum != staged_item["checksum"]:
            raise ProjectIncentiveError("attachment_changed_during_read", retryable=True)
        _renew_lease(source, job)


def _fail(job, code, retryable=False):
    with transaction.atomic():
        current = ProjectIncentiveJob.objects.select_for_update().get(pk=job.pk)
        if current.worker_token != job.worker_token or current.state != "PROCESSING":
            return
        current.state = "PENDING" if retryable and current.attempt_count < 4 else "FAILED"
        current.next_attempt_at = (
            timezone.now() + timedelta(seconds=30 * current.attempt_count)
            if current.state == "PENDING"
            else None
        )
        current.error_code = code
        current.worker_token = current.lease_until = None
        current.save()


def process_job(job_id):
    from modules.annotation.services import apply_project_incentive_source

    if connection.in_atomic_block:
        raise ValueError("incentive_upload_outer_transaction")
    claim = _claim(job_id)
    if claim is None:
        return
    source, job = claim
    staged = []
    try:
        client = FeishuProjectIncentiveClient(source)
        client.verify_definition()
        _renew_lease(source, job)
        result = client.fetch_instance(job.instance_code)
        _renew_lease(source, job)
        _stage_files(source, job, result, staged)
        # Re-read after downloads: a reverted or revised approval must never publish old files.
        final = client.fetch_instance(job.instance_code)
        _renew_lease(source, job)
        if final["values"]["status"] != "APPROVED" and staged:
            staged = []
            result = final
        if result["values"]["digest"] != final["values"]["digest"]:
            raise ProjectIncentiveError("source_changed_during_read", retryable=True)
        _verify_final_files(source, job, staged, final)
        after_files = client.fetch_instance(job.instance_code)
        _renew_lease(source, job)
        if after_files["values"]["status"] != "APPROVED" and staged:
            staged = []
        elif after_files["values"]["digest"] != final["values"]["digest"]:
            raise ProjectIncentiveError("source_changed_during_read", retryable=True)
        final = after_files
        # Include actual content identity so replaced bytes produce a new domain revision.
        content_digest = "|".join(
            f"{item['group']}:{item['identity']}:{item.get('checksum', '')}" for item in staged
        )
        final["values"]["digest"] = hashlib.sha256(
            (final["values"]["digest"] + content_digest).encode()
        ).hexdigest()
        with transaction.atomic():
            # Writer owns the cross-module lock order. Any subsequent stale-work error rolls
            # its changes back in this transaction before attachment facts become visible.
            apply_project_incentive_source(
                source.pk, job.generation, job.instance_code, final["values"]
            )
            current_source = ProjectIncentiveSource.objects.select_for_update().get(pk=source.pk)
            current = ProjectIncentiveJob.objects.select_for_update().get(pk=job.pk)
            if (
                not valid_source(current_source)
                or current_source.generation != job.generation
                or current.worker_token != job.worker_token
                or current.state != "PROCESSING"
                or not current.lease_until
                or current.lease_until <= timezone.now()
            ):
                raise ProjectIncentiveError("work_stale")
            rows = ProjectIncentiveAttachment.objects.filter(
                source=source, generation=job.generation, instance_code=job.instance_code
            )
            rows.update(current=False)
            for item in staged:
                identity = {key: item[key] for key in ("group", "identity")}
                if item.get("_attachment_id") and item["status"] == "READY":
                    saved = ProjectIncentiveAttachment.objects.select_for_update().get(
                        pk=item["_attachment_id"],
                        source=source,
                        generation=job.generation,
                        instance_code=job.instance_code,
                        **identity,
                    )
                    if (
                        saved.checksum != item["checksum"]
                        or saved.storage_key != item["storage_key"]
                    ):
                        raise ProjectIncentiveError("attachment_content_conflict")
                    # Migration may have published a new locator during source revalidation.
                    item["storage_backend"] = saved.storage_backend
                    item["storage_location"] = saved.storage_location
                ProjectIncentiveAttachment.objects.update_or_create(
                    source=source,
                    generation=job.generation,
                    instance_code=job.instance_code,
                    **identity,
                    defaults={
                        key: value
                        for key, value in item.items()
                        if key not in identity and not key.startswith("_")
                    }
                    | {"current": True},
                )
            failed = [item for item in staged if item["status"] != "READY"]
            current.source_status = final["values"]["status"]
            current.state = "FAILED" if failed else "SUCCEEDED"
            current.error_code = "attachment_partial" if failed else ""
            current.last_checked_at = timezone.now()
            current.next_attempt_at = None if failed else timezone.now() + INTERVAL
            transient = any(
                item["error_code"] in {"attachment_unavailable", "attachment_storage_unavailable"}
                for item in failed
            )
            if transient and current.attempt_count < 4:
                current.state = "PENDING"
                current.next_attempt_at = timezone.now() + timedelta(
                    seconds=30 * current.attempt_count
                )
            current.worker_token = current.lease_until = None
            current.save()
    except ProjectIncentiveError as exc:
        _fail(job, exc.code, exc.retryable)
    except Exception:
        # Never persist exception strings (source response / signed URL / secret).
        _fail(job, "source_processing_failed", True)


def poll_source(source_id):
    with transaction.atomic():
        source = ProjectIncentiveSource.objects.select_for_update().get(pk=source_id)
        now = timezone.now()
        if not valid_source(source) or (source.poll_lease_until and source.poll_lease_until > now):
            return
        start = source.poll_cursor or source.activated_at
        end = source.poll_end or min(start + timedelta(hours=10), now)
        if end <= start:
            return
        token = source.poll_token = uuid4()
        source.poll_lease_until = now + LEASE
        source.poll_end = end
        source.save()
    try:
        client = FeishuProjectIncentiveClient(source)
        client.verify_definition()
        codes, page_token, more = client.list_instances(start, end, source.poll_page_token)
        with transaction.atomic():
            current = ProjectIncentiveSource.objects.select_for_update().get(pk=source.pk)
            if (
                current.generation != source.generation
                or current.poll_token != token
                or not valid_source(current)
            ):
                return
            for code in codes:
                job = _queue(current, code)
                if job.state == "PENDING":
                    transaction.on_commit(lambda job_id=job.pk: _enqueue(job_id))
            current.poll_page_token = page_token if more else ""
            # Inclusive interval boundary is deliberately revisited, de-duplicated by instance.
            if not more:
                current.poll_cursor = end
                current.poll_end = None
            current.last_poll_at, current.last_error = timezone.now(), ""
            current.poll_token = current.poll_lease_until = None
            current.save()
    except Exception as exc:
        code = exc.code if isinstance(exc, ProjectIncentiveError) else "poll_failed"
        ProjectIncentiveSource.objects.filter(
            pk=source.pk, generation=source.generation, poll_token=token
        ).update(last_error=code, poll_token=None, poll_lease_until=None)


def recover_jobs():
    from django.conf import settings

    from .project_incentive_backfill import recover_previews

    recover_previews()

    if not settings.PROJECT_INCENTIVE_SYNC_ENABLED or not settings.PROJECT_INCENTIVE_LIVE_VERIFIED:
        return {"queued": 0, "polled": 0}
    now = timezone.now()
    sources_to_poll = list(
        ProjectIncentiveSource.objects.filter(enabled=True).values_list("pk", flat=True)[:100]
    )
    for source_id in sources_to_poll:
        poll_source(source_id)
    due = (
        ProjectIncentiveJob.objects.filter(source__enabled=True)
        .filter(
            Q(state="PENDING", next_attempt_at__lte=now)
            | Q(state="PENDING", next_attempt_at__isnull=True)
            | Q(state="PROCESSING", lease_until__lte=now)
            | Q(state="SUCCEEDED", next_attempt_at__lte=now)
        )
        .order_by("next_attempt_at", "pk")
    )
    queued = 0
    for job_id in list(due.values_list("pk", flat=True)[:100]):
        with transaction.atomic():
            job = ProjectIncentiveJob.objects.select_for_update().get(pk=job_id)
            if job.state == "PROCESSING" and job.lease_until and job.lease_until <= now:
                job.state = "PENDING" if job.attempt_count < 4 else "FAILED"
                job.error_code = "worker_lease_expired"
                job.worker_token = job.lease_until = None
                job.save()
            elif job.state == "PROCESSING":
                continue
            elif job.state == "SUCCEEDED" and job.next_attempt_at and job.next_attempt_at <= now:
                # Every observed pending/approved instance remains in this bounded round-robin,
                # independently of the creation-time list cursor, until a terminal source status.
                if job.source_status in {"REJECTED", "CANCELED", "DELETED", "REVERTED"}:
                    job.next_attempt_at = None
                else:
                    job.state, job.attempt_count = "PENDING", 0
                job.save()
            if job.state == "PENDING":
                transaction.on_commit(lambda job_id=job.pk: _enqueue(job_id))
                queued += 1
    return {"queued": queued, "polled": len(sources_to_poll)}
