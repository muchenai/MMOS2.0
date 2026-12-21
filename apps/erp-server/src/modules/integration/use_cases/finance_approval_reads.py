"""Trusted finance observations -> durable reads; no HR, payment or cost writes."""

import hashlib
import json
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..dto.finance_approval_records import FinanceApprovalRetryInput
from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.event_verifier import VerificationError
from ..feishu.finance_approval_channel import parse_trusted_finance_approval_event
from ..models import FeishuSyncConfig, FinanceApprovalReadJob, FinanceApprovalRecord
from .finance_approval_access import (
    actor_for_finance,
    finance_configs,
    finance_record_rows,
    valid_record_source,
)
from .finance_approval_records import finance_job_out

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 4
LEASE_SECONDS = 120
REVOCATIONS = {"REVERTED", "CANCELED"}


def _digest(value):
    return hashlib.sha256(json.dumps(value, default=str, sort_keys=True).encode()).hexdigest()


def _audit(record, job, action):
    record_business_operation(
        actor=job.requested_by,
        action=action,
        object_type="finance_approval_record",
        object_id=record.pk,
        after={
            "read_status": record.read_status,
            "job_id": job.pk,
            "generation": job.generation,
            "version": record.version,
            "source_digest": record.source_digest,
            "error_code": job.error_code,
        },
    )


def _reason(code):
    return {
        "part_time_source_discrepancy": "飞书审批单与审批通过时不一致，已保留原金额、项目和附件",
        "part_time_attachment_changed": "发佣附件已变更，请财务核对",
        "finance_approval_amount_missing": "飞书审批单金额尚未完整读取，已保留可用内容",
        "finance_approval_fields_unconfirmed": "飞书审批单字段对应关系待确认，保留此前读取的内容",
        "finance_approval_queue_unavailable": "读取队列暂不可用，任务已保存等待恢复",
        "finance_approval_source_changed": "飞书审批读取配置已变更，请核对后重试",
        "finance_approval_status_conflict": "撤销通知与审批详情不一致，已暂停待付，请核对",
        "finance_approval_stale_detail": "本次读取未能确认最新审批，已保留此前核实的通过记录",
        "finance_approval_read_exhausted": "自动读取次数已用尽，请核对原因后重试",
    }.get(code, "飞书审批读取未完成，保留此前成功读取的内容及失败原因")


def _safe_code(code):
    return (
        code
        if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,64}", code)
        else "finance_approval_source_invalid"
    )


def _failed(record, job, code, *, retryable=False):
    now = timezone.now()
    job.state, job.error_code = "FAILED", _safe_code(code)
    job.next_attempt_at = (
        now + timedelta(seconds=30 * max(job.attempt_count, job.enqueue_attempts, 1))
        if retryable and job.attempt_count < MAX_ATTEMPTS and job.enqueue_attempts < MAX_ATTEMPTS
        else None
    )
    job.completed_at = None if job.next_attempt_at else now
    job.worker_token = job.lease_until = None
    job.save()
    if record.read_generation == job.generation:
        record.read_status, record.failure_reason = "FAILED", _reason(job.error_code)
        record.last_attempt_at = now
        record.version += 1
        record.save(
            update_fields=[
                "read_status",
                "failure_reason",
                "last_attempt_at",
                "version",
                "updated_at",
            ]
        )
        _audit(record, job, "finance_approval.read_failed")


def _stale(job):
    job.state, job.completed_at = "STALE", timezone.now()
    job.worker_token = job.lease_until = job.next_attempt_at = None
    job.save()


def _ready_to_read(job, now):
    if job.completed_at or job.state in {"SUCCEEDED", "STALE"}:
        return False
    if job.next_attempt_at and job.next_attempt_at > now:
        return False
    if job.state == "FAILED" and job.next_attempt_at is None:
        return False
    if job.state == "PROCESSING" or job.worker_token:
        return job.lease_until is not None and job.lease_until <= now
    return True


def _enqueue(job_id):
    from ..tasks import process_finance_approval_read_task

    # Recovery's candidate list is only a hint. Reserve the delivery while
    # holding the same locks as a worker, before consuming any retry budget.
    with transaction.atomic():
        locked = _locked_job(job_id)
        if locked is None:
            return
        _, record, job = locked
        now = timezone.now()
        if not _ready_to_read(job, now) or (job.lease_until and job.lease_until > now):
            return
        if record.read_generation != job.generation:
            _stale(job)
            return
        if job.attempt_count >= MAX_ATTEMPTS or job.enqueue_attempts >= MAX_ATTEMPTS:
            # Older deliveries had no explicit claim deadline. Their publish
            # updated the job timestamp, including on the last permitted send.
            if (
                job.lease_until is None
                and job.enqueue_attempts >= MAX_ATTEMPTS
                and job.updated_at > now - timedelta(seconds=LEASE_SECONDS)
            ):
                return
            _failed(record, job, "finance_approval_read_exhausted")
            return
        job.enqueue_attempts += 1
        job.state, job.worker_token, job.next_attempt_at = "PENDING", None, None
        # A tokenless lease reserves delivery for the queue. A worker can claim
        # it immediately and replace it with its own token and lease.
        job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        job.save(
            update_fields=[
                "enqueue_attempts",
                "state",
                "worker_token",
                "next_attempt_at",
                "lease_until",
                "updated_at",
            ]
        )
    try:
        with process_finance_approval_read_task.app.connection_for_write(
            connect_timeout=0.5
        ) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            process_finance_approval_read_task.apply_async(
                args=[job_id], connection=broker, retry=False
            )
    except Exception:
        logger.warning("finance_approval_queue_unavailable")
        with transaction.atomic():
            locked = _locked_job(job_id)
            if locked is None:
                return
            _, record, current = locked
            if current.state == "PENDING" and current.enqueue_attempts == job.enqueue_attempts:
                _failed(record, current, "finance_approval_queue_unavailable", retryable=True)


def _create_job(record, config, *, key, request_hash, actor=None, event=None, stale=False):
    if (
        record.approval_type == "PROJECT_PAYMENT"
        and record.conclusion == "APPROVED"
        and not record.approved_snapshot
        and record.last_success_at
        and record.approved_amount is not None
        and valid_record_source(record, config)
    ):
        from .finance_part_time_snapshot import freeze_approved_source

        fields = (
            "conclusion",
            "approved_amount",
            "currency",
            "application",
            "attachments",
            "project_code",
            "project_name",
            "source_applicant_open_id",
        )
        values = {field: getattr(record, field) for field in fields}
        frozen = json.loads(json.dumps(values, default=str))
        freeze_approved_source(record, values, frozen, config=config)
        record.save()
    record.version += 1
    generation = record.version
    if not stale:
        # Pause payment on receipt, even if the queue or detail endpoint is down.
        # The last successful amount, attachments, digest and job remain evidence.
        if event and event.status in REVOCATIONS and record.conclusion == "APPROVED":
            record.conclusion = "UNKNOWN"
        record.read_generation, record.read_status, record.failure_reason = (
            generation,
            "PENDING",
            "",
        )
    record.save(
        update_fields=[
            "version",
            "read_generation",
            "read_status",
            "failure_reason",
            "conclusion",
            "updated_at",
        ]
    )
    from .finance_part_time_snapshot import source_config_hash

    job = FinanceApprovalReadJob.objects.create(
        record=record,
        generation=generation,
        request_key=key,
        request_hash=request_hash,
        trigger="EVENT" if event else "MANUAL",
        requested_by=actor,
        config_version=config.version,
        result_snapshot={"source_config_hash": source_config_hash()}
        if record.approval_type == "PROJECT_PAYMENT"
        else {},
        event_key=_digest([event.app_id, event.tenant_key, event.event_id]) if event else None,
        external_event_id=event.event_id if event else "",
        event_version=event.operation_time if event else None,
        event_status=event.status if event else "",
        payload_hash=event.payload_hash if event else "",
        state="STALE" if stale else "PENDING",
        completed_at=timezone.now() if stale else None,
    )
    _audit(record, job, "finance_approval.queued")
    if not stale:
        transaction.on_commit(lambda: _enqueue(job.pk), robust=True)
    return job


def _last_success_approved_after(record, revoked):
    # Project-payment archives retain their original dates. The last successful
    # read, including its legacy nested timestamp, describes the current detail.
    last = (
        record.read_jobs.filter(state="SUCCEEDED")
        .order_by("-generation")
        .values_list(
            "result_snapshot__conclusion",
            "result_snapshot__source_end_time",
            "result_snapshot__application__source_end_time",
        )
        .first()
    )
    if not last:
        return False
    conclusion, end_time, legacy_end_time = last
    if end_time is None:
        end_time = legacy_end_time
    return conclusion == "APPROVED" and type(end_time) is int and end_time > revoked


def observe_finance_approval_event(body: bytes):
    event = parse_trusted_finance_approval_event(body)
    with transaction.atomic():
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '1500ms'")
            cursor.execute("SET LOCAL lock_timeout = '1000ms'")
        config = (
            finance_configs()
            .select_for_update(of=("self",))
            .select_related("tenant", "company")
            .filter(app_id=event.app_id, tenant__tenant_key=event.tenant_key)
            .first()
        )
        if config is None:
            raise VerificationError("finance_approval_observation_not_configured")
        from ..feishu.payroll_approval import payroll_notification_codes

        if event.approval_code in payroll_notification_codes(
            "finance", event.app_id, event.tenant_key
        ):
            from .approval_observation import (
                record_approval_observation,
                schedule_salary_verification,
            )

            row, created = record_approval_observation(event, config)
            if created:
                schedule_salary_verification(row)
            return row
        event_key = _digest([event.app_id, event.tenant_key, event.event_id])
        existing = FinanceApprovalReadJob.objects.filter(event_key=event_key).first()
        if existing:
            if existing.payload_hash != event.payload_hash:
                raise VerificationError("finance_approval_event_conflict")
            return existing
        definitions = settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
        kind = next(
            (kind for kind, code in definitions.items() if code == event.approval_code), None
        )
        if kind not in FinanceApprovalRecord.ApprovalType.values:
            raise VerificationError("finance_approval_source_unconfigured")
        record, _ = FinanceApprovalRecord.objects.get_or_create(
            app_id=event.app_id,
            tenant_key=event.tenant_key,
            source_instance_code=event.instance_code,
            defaults={
                "config": config,
                "approval_type": kind,
                "source_approval_code": event.approval_code,
            },
        )
        record = FinanceApprovalRecord.objects.select_for_update().get(pk=record.pk)
        if (
            record.config_id != config.pk
            or record.approval_type != kind
            or record.source_approval_code != event.approval_code
        ):
            raise VerificationError("finance_approval_event_conflict")
        latest = record.read_jobs.aggregate(latest=Max("event_version"))["latest"]
        stale = latest is not None and event.operation_time < latest
        if stale and event.status in REVOCATIONS and record.conclusion == "APPROVED":
            # A later notification alone does not prove the detail was reapproved.
            stale = _last_success_approved_after(record, event.operation_time)
        return _create_job(
            record,
            config,
            key=f"event:{event_key}",
            request_hash=event.payload_hash,
            event=event,
            stale=stale,
        )


def retry_finance_approval_read(actor, record_id, data):
    actor = actor_for_finance(actor, write=True)
    payload = FinanceApprovalRetryInput.model_validate(data).model_dump()
    key = payload["idempotency_key"].strip()
    if not key:
        raise HttpError(422, "请求标识不能为空")
    pointer = get_object_or_404(finance_record_rows(actor), pk=record_id)
    with transaction.atomic():
        config = (
            FeishuSyncConfig.objects.select_for_update(of=("self",))
            .select_related("tenant", "company")
            .get(pk=pointer.config_id)
        )
        record = FinanceApprovalRecord.objects.select_for_update().get(pk=record_id)
        actor = actor_for_finance(actor, write=True)
        if not finance_record_rows(actor).filter(pk=record.pk).exists() or not valid_record_source(
            record, config
        ):
            raise HttpError(409, "飞书审批实例或读取配置待核实，暂不能重新读取")
        fingerprint = _digest({"actor_id": actor.pk, **payload})
        existing = record.read_jobs.filter(request_key=key).first()
        if existing:
            if existing.request_hash != fingerprint:
                raise HttpError(409, "请求标识已用于不同读取内容")
            return finance_job_out(existing, actor=actor)
        if record.version != payload["version"]:
            raise HttpError(409, "记录已更新，请重新读取后重试")
        return finance_job_out(
            _create_job(record, config, key=key, request_hash=fingerprint, actor=actor), actor=actor
        )


def _locked_job(job_id):
    pointer = (
        FinanceApprovalReadJob.objects.filter(pk=job_id)
        .values("record_id", "record__config_id")
        .first()
    )
    if pointer is None or pointer["record__config_id"] is None:
        return None
    config = (
        FeishuSyncConfig.objects.select_for_update(of=("self",))
        .select_related("tenant", "company")
        .get(pk=pointer["record__config_id"])
    )
    record = FinanceApprovalRecord.objects.select_for_update().get(pk=pointer["record_id"])
    job = FinanceApprovalReadJob.objects.select_for_update().get(pk=job_id)
    return config, record, job


def _source_settings_match(record, job):
    if record.approval_type != "PROJECT_PAYMENT":
        return True
    from .finance_part_time_snapshot import source_config_hash

    return job.result_snapshot.get("source_config_hash") == source_config_hash()


def _claim(job_id):
    with transaction.atomic():
        locked = _locked_job(job_id)
        if locked is None:
            return None
        config, record, job = locked
        now = timezone.now()
        if not _ready_to_read(job, now):
            return None
        if record.read_generation != job.generation:
            _stale(job)
            return None
        if (
            not valid_record_source(record, config)
            or config.version != job.config_version
            or not _source_settings_match(record, job)
        ):
            _failed(record, job, "finance_approval_source_changed")
            return None
        if job.attempt_count >= MAX_ATTEMPTS:
            _failed(record, job, "finance_approval_read_exhausted")
            return None
        job.attempt_count += 1
        job.state, job.worker_token, job.lease_until = (
            "PROCESSING",
            uuid4(),
            now + timedelta(seconds=LEASE_SECONDS),
        )
        job.last_attempt_at, job.next_attempt_at = now, None
        job.save()
        record.last_attempt_at = now
        record.save(update_fields=["last_attempt_at", "updated_at"])
        return record, job


def _validated_snapshot(snapshot, *, allow_partial=False):
    fields = {
        "conclusion",
        "approved_amount",
        "currency",
        "application",
        "attachments",
        "project_code",
        "project_name",
    }
    if not isinstance(snapshot, dict) or not fields <= snapshot.keys():
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    if (
        snapshot["conclusion"]
        not in {"PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED", "REVERTED", "UNKNOWN"}
        or snapshot["currency"] not in {"CNY", "USD", "SGD", "HKD", "MYR"}
        or not isinstance(snapshot["application"], dict)
        or not isinstance(snapshot["attachments"], list)
    ):
        raise FinanceApprovalSourceError()
    amount = snapshot["approved_amount"]
    if amount is not None:
        try:
            if isinstance(amount, (bool, float)) or not isinstance(amount, (str, Decimal, int)):
                raise ValueError
            amount = Decimal(amount)
            if (
                not amount.is_finite()
                or amount < 0
                or amount >= Decimal("10000000000000000")
                or amount.as_tuple().exponent < -2
            ):
                raise ValueError
        except (ValueError, InvalidOperation):
            raise FinanceApprovalSourceError() from None
        amount = amount.quantize(Decimal("0.01"))
    if snapshot["conclusion"] == "APPROVED" and amount is None and not allow_partial:
        raise FinanceApprovalSourceError("finance_approval_amount_missing")
    if not all(
        isinstance(snapshot[key], str) and len(snapshot[key]) <= limit
        for key, limit in (("project_code", 64), ("project_name", 200))
    ):
        raise FinanceApprovalSourceError()
    values = {key: snapshot[key] for key in fields}
    applicant = snapshot.get("source_applicant_open_id", "")
    if not isinstance(applicant, str) or len(applicant) > 128:
        raise FinanceApprovalSourceError()
    values["source_applicant_open_id"] = applicant
    values["approved_amount"] = amount
    if "source_completeness" in snapshot:
        values["source_completeness"] = snapshot["source_completeness"]
    if allow_partial and snapshot["conclusion"] == "APPROVED" and amount is None:
        values["source_completeness"] = {
            **values.get("source_completeness", {}),
            "amount": False,
            "application": False,
        }
    encoded = json.dumps(values, default=str, sort_keys=True)
    if len(encoded.encode()) > 1048576:
        raise FinanceApprovalSourceError()
    return values, json.loads(encoded)


def _match_project(record, values):
    from modules.annotation.models import Project

    if record.approval_type not in {"PROJECT_PAYMENT", "EXPENSE_CLAIM"}:
        return None, "NOT_APPLICABLE", ""
    if (
        record.approval_type == "PROJECT_PAYMENT"
        and not values["project_code"]
        and values["application"].get("payment_details")
    ):
        return None, "UNMATCHED", "飞书审批单包含多个项目的付款明细，各行保留待核对，不自动归集成本"
    project = (
        Project.objects.filter(project_code=values["project_code"]).first()
        if values["project_code"]
        else None
    )
    if project is None or values["project_name"] and values["project_name"] != project.project_name:
        return None, "UNMATCHED", "项目编号缺失或与项目名称不对应，保留飞书审批单内容等待核对"
    return project, "MATCHED", ""


def _conflicting_revocation(record, snapshot):
    # Manual and history reads have no event of their own. A revocation wins
    # ties and a newer approval must not revive a pre-revocation detail.
    if snapshot["conclusion"] != "APPROVED":
        return None
    versions = record.read_jobs.aggregate(
        revoked=Max("event_version", filter=Q(event_status__in=REVOCATIONS)),
        approved=Max("event_version", filter=Q(event_status="APPROVED")),
    )
    revoked = versions["revoked"]
    if revoked is not None and (
        (versions["approved"] or 0) <= revoked or (snapshot["source_end_time"] or 0) <= revoked
    ):
        return revoked
    # A manual scan can observe a withdrawal for which no event was delivered.
    # Keep the successful detail as the lower bound, even across failed retries.
    withdrawals = (
        record.read_jobs.filter(state="SUCCEEDED", result_snapshot__conclusion__in=REVOCATIONS)
        .order_by("-generation")
        .values_list(
            "result_snapshot__source_end_time", "result_snapshot__application__source_end_time"
        )
    )
    latest = None
    for current, legacy in withdrawals:
        previous = current if current is not None else legacy
        if type(previous) is int and previous > 0:
            latest = max(latest or 0, previous)
        elif latest is None:
            return 0  # The latest confirmed withdrawal lacks a comparable timestamp.
    if latest is not None and (
        type(snapshot["source_end_time"]) is not int or snapshot["source_end_time"] <= latest
    ):
        return latest
    return None


def _older_payment_detail(record, values, snapshot):
    if snapshot["conclusion"] != "APPROVED" or record.last_success_at is None:
        return False
    # Refreshing the same payment may legitimately change attachment metadata
    # and source timestamps. Neither may lower the time bound for a future edit.
    fields = (
        "approved_amount",
        "currency",
        "project_code",
        "project_name",
        "source_applicant_open_id",
    )
    if record.conclusion == "APPROVED" and all(
        getattr(record, key) == values[key] for key in fields
    ):
        return False
    incoming = snapshot["source_end_time"] or 0
    times = record.read_jobs.filter(
        state="SUCCEEDED", result_snapshot__conclusion="APPROVED"
    ).values_list(
        "result_snapshot__source_end_time", "result_snapshot__application__source_end_time"
    )
    for current, legacy in times:
        stamp = current if current is not None else legacy
        if type(stamp) is int and stamp > incoming:
            return True
    return False


def process_finance_approval_read_job(job_id):
    claim = _claim(job_id)
    if claim is None:
        return
    record, claimed = claim
    claimed_version = record.version
    error, retryable = None, False
    values = snapshot = revoked = None
    try:
        from .finance_approval_source import read_finance_approval_snapshot

        detail = read_finance_approval_snapshot(
            approval_type=record.approval_type, instance_code=record.source_instance_code
        )
        values, snapshot = _validated_snapshot(
            detail, allow_partial=record.approval_type == "PROJECT_PAYMENT"
        )
        # Keep the official timestamp in the private job evidence only.
        snapshot["source_end_time"] = detail.get(
            "source_end_time", values["application"].get("source_end_time")
        )
        revoked = _conflicting_revocation(record, snapshot)
        if revoked is None and record.approval_type == "PROJECT_PAYMENT":
            from .finance_approval_archive import verify_part_time_attachment_content

            verify_part_time_attachment_content(record, snapshot)
    except FinanceApprovalSourceError as exc:
        error, retryable = exc.code, exc.retryable
    except Exception:
        error, retryable = "finance_approval_read_unavailable", True
    with transaction.atomic():
        from modules.annotation.services import lock_finance_settlement

        lock_finance_settlement()
        config, record, job = _locked_job(job_id)
        if job.worker_token != claimed.worker_token:
            return
        if record.read_generation != job.generation:
            _stale(job)
            return
        if job.lease_until <= timezone.now():
            _failed(record, job, "finance_approval_lease_expired", retryable=True)
            return
        if (
            not valid_record_source(record, config)
            or config.version != job.config_version
            or not _source_settings_match(record, job)
        ):
            _failed(record, job, "finance_approval_source_changed")
            return
        # Even a STALE notification advances version without replacing the active
        # generation. Recheck under the record lock if one arrived during the read.
        if record.version != claimed_version and snapshot is not None and revoked is None:
            revoked = _conflicting_revocation(record, snapshot)
        if revoked is not None:
            job.before_digest = record.source_digest
            job.result_snapshot = {**job.result_snapshot, **snapshot}
            if record.conclusion == "APPROVED":
                if _last_success_approved_after(record, revoked):
                    _failed(record, job, "finance_approval_stale_detail", retryable=True)
                    return
                record.conclusion = "UNKNOWN"
                record.save(update_fields=["conclusion"])
            _failed(record, job, "finance_approval_status_conflict", retryable=True)
            return
        if error:
            if error == "part_time_attachment_changed" and values is not None:
                from .finance_part_time_snapshot import approved_facts_differ

                # Attachment verification runs first; a changed amount or project still
                # decides the reason, as it does when the snapshot comparison runs.
                if approved_facts_differ(record, values, snapshot):
                    error = "part_time_source_discrepancy"
            _failed(record, job, error, retryable=retryable)
            return
        if _older_payment_detail(record, values, snapshot):
            job.before_digest = record.source_digest
            job.result_snapshot = {**job.result_snapshot, **snapshot}
            _failed(record, job, "finance_approval_stale_detail", retryable=True)
            return
        if record.approval_type == "PROJECT_PAYMENT":
            from .finance_part_time_snapshot import archive_config_matches

            if not archive_config_matches(record, config):
                _failed(record, job, "part_time_source_stale")
                return
        project, match, reason = _match_project(record, values)
        job.before_digest = record.source_digest
        for key, value in values.items():
            setattr(record, key, value)
        record.project, record.project_match, record.match_reason = project, match, reason
        if record.approval_type == "PROJECT_PAYMENT":
            from .finance_part_time_snapshot import freeze_approved_source

            diagnostic = freeze_approved_source(record, values, snapshot, config=config)
            job.result_snapshot = {
                **snapshot,
                "source_config_hash": job.result_snapshot.get("source_config_hash"),
            }
            if (
                diagnostic
                or values["approved_amount"] is None
                and values["conclusion"] == "APPROVED"
            ):
                record.save()
                _failed(record, job, diagnostic or "finance_approval_amount_missing")
                return
        record.read_status, record.failure_reason = "READ", ""
        record.read_at = record.last_success_at = timezone.now()
        record.source_digest = _digest(snapshot)
        record.version += 1
        record.save()
        job.state, job.completed_at, job.error_code = "SUCCEEDED", timezone.now(), ""
        if record.approval_type == "PROJECT_PAYMENT":
            from .finance_part_time_snapshot import source_config_hash

            snapshot["source_config_hash"] = source_config_hash()
        job.result_snapshot, job.after_digest = snapshot, record.source_digest
        job.worker_token = job.lease_until = job.next_attempt_at = None
        job.save()
        _audit(record, job, "finance_approval.read_succeeded")


def recover_finance_approval_reads(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid finance recovery bounds")
    now = timezone.now()
    ids = list(
        FinanceApprovalReadJob.objects.filter(
            Q(state="PENDING")
            | Q(state="FAILED", next_attempt_at__lte=now)
            | Q(state="PROCESSING", lease_until__lte=now),
            Q(lease_until__isnull=True) | Q(lease_until__lte=now),
            completed_at__isnull=True,
        )
        .exclude(next_attempt_at__gt=now)
        .order_by("created_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for job_id in ids:
        _enqueue(job_id)
    return len(ids)
