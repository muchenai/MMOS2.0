"""Durable, source-serialized contract synchronization coordination."""

import hashlib
import json
import re
import uuid
from contextlib import suppress
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..feishu.contract_client import ContractClient, ContractClientError
from ..feishu.contract_values import metadata_digest
from ..models import ContractSource, ContractSyncJob, ContractSyncRetryRequest
from .contract_access import _contract_decisions, authorize_contract
from .contract_fields import validate_contract_mapping

_KEY = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)
_MAX_ATTEMPTS = 4
_SOURCE_SCAN_LIMIT = 10000
_HISTORY_LIMIT = 100
_LEASE = timedelta(minutes=5)


def _key(value):
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ValueError("contract_request_invalid")
    return value


def _configuration(source):
    return {
        "company_id": source.company_id,
        "tenant_key": source.tenant_key,
        "app_id": source.app_id,
        "app_profile": source.app_profile,
        "base_id": source.base_id,
        "table_id": source.table_id,
        "view_id": source.view_id,
        "field_mapping": validate_contract_mapping(source.field_mapping),
        "schema_digest": source.schema_digest,
        "mapping_version": source.mapping_version,
    }


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _dispatch(job_id):
    from ..tasks import execute_contract_sync_task

    # Durable PENDING state is recovered by beat; never expose broker exception.
    with suppress(Exception):
        execute_contract_sync_task.delay(str(job_id))


def _authorized_source(actor, source_id, permission, *, lock=True):
    actor, company_id = authorize_contract(actor, permission)
    rows = ContractSource.objects.select_for_update() if lock else ContractSource.objects.all()
    source = rows.filter(
        pk=source_id,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        deleted_at__isnull=True,
    ).first()
    if source is None or (company_id is not None and source.company_id != company_id):
        raise PermissionDenied
    return actor, source


def contract_sync_plan_binding(actor, source_id, *, lock=False):
    # 执行阶段在创建任务的同一事务中锁定来源，绑定使用与任务相同的配置投影。
    _, source = _authorized_source(actor, source_id, "integration.sync_contracts", lock=lock)
    return {
        "mapping_version": source.mapping_version,
        "configuration_digest": _digest(_configuration(source)),
    }


@transaction.atomic
def request_contract_sync(actor, source_id, idempotency_key):
    key = _key(idempotency_key)
    if key.startswith("weekly_"):
        raise ValueError("contract_request_invalid")
    actor, source = _authorized_source(actor, source_id, "integration.sync_contracts")
    config = _configuration(source)
    digest = _digest(config)
    existing = ContractSyncJob.objects.filter(source=source, request_key=key).first()
    if existing:
        if existing.request_digest != digest:
            raise ValueError("contract_request_conflict")
        return existing
    if (
        not config["field_mapping"]
        or source.app_profile != "finance"
        or not re.fullmatch(r"[0-9a-f]{64}", source.schema_digest)
    ):
        raise ValueError("contract_source_invalid")
    if ContractSyncJob.objects.filter(source=source, state__in=["PENDING", "RUNNING"]).exists():
        raise ValueError("contract_sync_active")
    source.generation += 1
    source.save(update_fields=["generation", "updated_at"])
    job = ContractSyncJob.objects.create(
        source=source,
        generation=source.generation,
        mapping_version=source.mapping_version,
        request_key=key,
        request_digest=digest,
        configuration=config,
    )
    record_business_operation(
        actor=actor,
        action="contract_sync.requested",
        object_type="contract_source",
        object_id=source.pk,
        before={},
        after={"job_id": str(job.pk), "generation": source.generation},
    )
    transaction.on_commit(lambda: _dispatch(job.pk))
    return job


@transaction.atomic
def claim_contract_sync(job_id):
    source_id = (
        ContractSyncJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
    job = ContractSyncJob.objects.select_for_update().filter(pk=job_id, source=source).first()
    if source is None or job is None or source.deleted_at is not None:
        return None
    now = timezone.now()
    eligible = job.state == "PENDING" and (
        job.next_attempt_at is None or job.next_attempt_at <= now
    )
    eligible |= job.state == "RUNNING" and job.lease_until is not None and job.lease_until <= now
    if not eligible:
        return None
    if job.generation != source.generation or job.configuration != _configuration(source):
        job.state = "FAILED"
        job.error_code = "contract_configuration_changed"
        job.completed_at = now
        job.save(update_fields=["state", "error_code", "completed_at", "updated_at"])
        return None
    if job.attempt_count >= _MAX_ATTEMPTS:
        good, bad = _counts(job)
        job.state = "PARTIAL" if good or bad else "FAILED"
        job.error_code = "contract_retries_exhausted"
        job.completed_at = now
        job.lease_token = None
        job.lease_until = None
        job.save(
            update_fields=[
                "state",
                "error_code",
                "completed_at",
                "lease_token",
                "lease_until",
                "created_count",
                "updated_count",
                "unchanged_count",
                "failed_count",
                "updated_at",
            ]
        )
        return None
    source.generation += 1
    source.save(update_fields=["generation", "updated_at"])
    job.generation = source.generation
    job.attempt_count += 1
    job.attempt_serial += 1
    job.state = "RUNNING"
    job.lease_token = uuid.uuid4()
    job.lease_until = now + _LEASE
    job.started_at = now
    job.next_attempt_at = None
    job.error_code = ""
    job.save(
        update_fields=[
            "generation",
            "attempt_count",
            "attempt_serial",
            "state",
            "lease_token",
            "lease_until",
            "started_at",
            "next_attempt_at",
            "error_code",
            "updated_at",
        ]
    )
    return job


@transaction.atomic
def retry_contract_sync(actor, job_id, idempotency_key):
    key = _key(idempotency_key)
    source_id = (
        ContractSyncJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    actor, source = _authorized_source(actor, source_id, "integration.retry_contract_sync")
    job = ContractSyncJob.objects.select_for_update().filter(pk=job_id, source=source).first()
    if job is None:
        raise PermissionDenied
    if ContractSyncRetryRequest.objects.filter(job=job, request_key=key).exists():
        return job
    if (
        job.state not in ("FAILED", "PARTIAL")
        or job.generation != source.generation
        or job.configuration != _configuration(source)
        or ContractSyncJob.objects.filter(source=source, state__in=["PENDING", "RUNNING"])
        .exclude(pk=job.pk)
        .exists()
    ):
        raise ValueError("contract_retry_invalid")
    job.retry_cycle += 1
    job.attempt_count = 0
    job.state = "PENDING"
    job.lease_token = None
    job.lease_until = None
    job.next_attempt_at = None
    job.completed_at = None
    job.error_code = ""
    job.save(
        update_fields=[
            "retry_cycle",
            "attempt_count",
            "state",
            "lease_token",
            "lease_until",
            "next_attempt_at",
            "completed_at",
            "error_code",
            "updated_at",
        ]
    )
    retry = ContractSyncRetryRequest.objects.create(
        job=job, request_key=key, retry_cycle=job.retry_cycle
    )
    record_business_operation(
        actor=actor,
        action="contract_sync.retried",
        object_type="contract_sync",
        object_id=retry.pk,
        before={},
        after={"retry_cycle": job.retry_cycle},
    )
    transaction.on_commit(lambda: _dispatch(job.pk))
    return job


def _lease_locked(job_id, lease_token):
    source_id = (
        ContractSyncJob.objects.filter(pk=job_id).values_list("source_id", flat=True).first()
    )
    source = ContractSource.objects.select_for_update().filter(pk=source_id).first()
    job = ContractSyncJob.objects.select_for_update().filter(pk=job_id, source=source).first()
    if (
        source is None
        or source.deleted_at is not None
        or job is None
        or job.state != "RUNNING"
        or job.lease_token is None
        or job.lease_token != lease_token
        or job.lease_until is None
        or job.lease_until <= timezone.now()
        or job.generation != source.generation
        or job.mapping_version != source.mapping_version
        or job.configuration != _configuration(source)
    ):
        raise ValueError("contract_lease_invalid")
    return source, job


def _row_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value):
        raise ValueError("contract_row_invalid")
    return value


def _receipt(job, source, record_id):
    from modules.annotation.models import ContractReadRecord

    from ..models import ContractSyncReceipt

    receipt = (
        ContractSyncReceipt.objects.select_for_update()
        .filter(job=job, source_record_id=record_id)
        .first()
    )
    if receipt is None:
        previous = ContractReadRecord.objects.filter(
            source=source, source_record_id=record_id
        ).first()
        baseline = (
            _digest({"snapshot": previous.snapshot, "field_status": previous.field_status})
            if previous
            else ""
        )
        receipt = ContractSyncReceipt.objects.create(
            job=job,
            source_record_id=record_id,
            existed_before=previous is not None,
            baseline_digest=baseline,
        )
    return receipt


@transaction.atomic
def publish_contract_sync_row(job_id, lease_token, source_record_id, values):
    from modules.annotation.services import apply_contract_sync_row

    from .contract_fields import CONTRACT_FIELDS, field_status, filter_contract_fields

    source, job = _lease_locked(job_id, lease_token)
    record_id = _row_id(source_record_id)
    mapping = validate_contract_mapping(source.field_mapping)
    if type(values) is not dict or set(values) - set(mapping):
        raise ValueError("contract_row_invalid")
    normalized = filter_contract_fields({mapping[k]: v for k, v in values.items()}, mapping)
    if normalized != values:
        raise ValueError("contract_row_invalid")
    status = field_status(mapping)
    digest = _digest(
        {"snapshot": {k: normalized.get(k) for k in CONTRACT_FIELDS}, "field_status": status}
    )
    receipt = _receipt(job, source, record_id)
    if receipt.seen_attempt == job.attempt_serial:
        if receipt.outcome == "ok" and receipt.current_digest == digest:
            return receipt
        _remember_error(job, receipt, "contract_duplicate_conflict", "")
        receipt.outcome = "error"
        receipt.error_code = "contract_duplicate_conflict"
        receipt.error_field = ""
        receipt.save(update_fields=["outcome", "error_code", "error_field"])
        return receipt
    apply_contract_sync_row(job.pk, lease_token, record_id, normalized, status)
    receipt.seen_attempt = job.attempt_serial
    receipt.current_digest = digest
    receipt.outcome = "ok"
    receipt.error_code = receipt.error_field = ""
    receipt.save(
        update_fields=["seen_attempt", "current_digest", "outcome", "error_code", "error_field"]
    )
    return receipt


@transaction.atomic
def record_contract_sync_error(job_id, lease_token, source_record_id, code, field=None):
    from .contract_fields import CONTRACT_FIELDS

    source, job = _lease_locked(job_id, lease_token)
    record_id = _row_id(source_record_id)
    if code not in ("contract_value_invalid", "contract_row_invalid") or (
        field is not None and field not in CONTRACT_FIELDS
    ):
        raise ValueError("contract_row_invalid")
    receipt = _receipt(job, source, record_id)
    _remember_error(job, receipt, code, field or "")
    receipt.seen_attempt = job.attempt_serial
    receipt.outcome = "error"
    receipt.error_code = code
    receipt.error_field = field or ""
    receipt.save(update_fields=["seen_attempt", "outcome", "error_code", "error_field"])
    return receipt


def _remember_error(job, receipt, code, field):
    from ..models import ContractSyncDiagnostic

    if receipt.seen_attempt == job.attempt_serial and receipt.outcome == "error":
        return
    if job.history_error_count < _HISTORY_LIMIT:
        ContractSyncDiagnostic.objects.create(
            job=job,
            attempt_serial=job.attempt_serial,
            source_record_id=receipt.source_record_id,
            error_code=code,
            error_field=field,
        )
    job.history_error_count += 1
    job.save(update_fields=["history_error_count", "updated_at"])


def _counts(job):
    receipts = list(job.receipts.all())
    good = [r for r in receipts if r.current_digest]
    bad = [r for r in receipts if r.seen_attempt == job.attempt_serial and r.outcome == "error"]
    job.created_count = sum(not r.existed_before for r in good)
    job.updated_count = sum(
        r.existed_before and r.current_digest != r.baseline_digest for r in good
    )
    job.unchanged_count = sum(
        r.existed_before and r.current_digest == r.baseline_digest for r in good
    )
    job.failed_count = len(bad)
    return good, bad


@transaction.atomic
def finish_contract_sync(job_id, lease_token, *, complete, error_code="", retryable=False):
    from modules.annotation.services import mark_contract_sync_missing

    if (
        type(complete) is not bool
        or type(retryable) is not bool
        or error_code
        not in (
            "",
            "contract_source_unavailable",
            "contract_source_invalid",
            "contract_source_limit",
            "contract_source_rejected",
            "contract_pagination_invalid",
            "contract_metadata_changed",
        )
        or (complete and error_code)
    ):
        raise ValueError("contract_finish_invalid")
    source, job = _lease_locked(job_id, lease_token)
    good, bad = _counts(job)
    now = timezone.now()
    if complete and not bad:
        mark_contract_sync_missing(job.pk, lease_token)
        job.state = "SUCCEEDED"
        source.last_success_at = now
        source.last_success_job = job
        source.save(update_fields=["last_success_at", "last_success_job", "updated_at"])
    elif retryable and job.attempt_count < _MAX_ATTEMPTS:
        job.state = "PENDING"
        job.next_attempt_at = now + timedelta(seconds=min(30 * 2 ** (job.attempt_count - 1), 300))
    else:
        job.state = "PARTIAL" if good or bad else "FAILED"
    job.error_code = error_code
    job.completed_at = None if job.state == "PENDING" else now
    job.lease_token = None
    job.lease_until = None
    job.save(
        update_fields=[
            "created_count",
            "updated_count",
            "unchanged_count",
            "failed_count",
            "state",
            "error_code",
            "completed_at",
            "lease_token",
            "lease_until",
            "next_attempt_at",
            "updated_at",
        ]
    )
    return job


@transaction.atomic
def _renew_lease(job_id, lease_token):
    _, job = _lease_locked(job_id, lease_token)
    job.lease_until = timezone.now() + _LEASE
    job.save(update_fields=["lease_until", "updated_at"])


def execute_contract_sync(job_id):
    from .contract_fields import ContractFieldError

    job = claim_contract_sync(job_id)
    if job is None:
        return None
    token = job.lease_token
    mapping = job.configuration["field_mapping"]
    try:
        client = ContractClient(job.source)
        schema = client.metadata(mapping)
        if metadata_digest(schema) != job.configuration["schema_digest"]:
            raise ContractClientError("contract_metadata_changed")
        for page in client.records(mapping, schema):
            _renew_lease(job.pk, token)
            current = client.metadata(mapping)
            if metadata_digest(current) != job.configuration["schema_digest"]:
                raise ContractClientError("contract_metadata_changed")
            for record_id, values in page:
                _renew_lease(job.pk, token)
                if isinstance(values, ContractFieldError):
                    record_contract_sync_error(job.pk, token, record_id, values.code, values.field)
                else:
                    publish_contract_sync_row(job.pk, token, record_id, values)
        _renew_lease(job.pk, token)
        if metadata_digest(client.metadata(mapping)) != job.configuration["schema_digest"]:
            raise ContractClientError("contract_metadata_changed")
        return finish_contract_sync(job.pk, token, complete=True)
    except Exception as exc:
        safe = str(exc) if isinstance(exc, ContractClientError) else "contract_source_invalid"
        allowed = {
            "contract_source_unavailable",
            "contract_source_invalid",
            "contract_source_limit",
            "contract_source_rejected",
            "contract_pagination_invalid",
            "contract_metadata_changed",
        }
        if safe not in allowed:
            safe = (
                "contract_metadata_changed"
                if str(exc) == "contract_metadata_invalid"
                else "contract_source_invalid"
            )
        try:
            return finish_contract_sync(
                job.pk,
                token,
                complete=False,
                error_code=safe,
                retryable=safe == "contract_source_unavailable",
            )
        except ValueError:
            return None


def schedule_contract_syncs(*, now=None):
    from .contract_schedule import due_key

    now = now or timezone.now()
    from ..models import ContractSyncScheduleCursor

    created = 0
    with transaction.atomic():
        ContractSyncScheduleCursor.objects.get_or_create(pk=1)
        cursor = ContractSyncScheduleCursor.objects.select_for_update().get(pk=1)
        source_ids = list(
            ContractSource.objects.filter(
                sync_enabled=True, deleted_at__isnull=True, pk__gt=cursor.last_source_id
            )
            .order_by("pk")
            .values_list("pk", flat=True)[:_SOURCE_SCAN_LIMIT]
        )
        if not source_ids:
            source_ids = list(
                ContractSource.objects.filter(sync_enabled=True, deleted_at__isnull=True)
                .order_by("pk")
                .values_list("pk", flat=True)[:_SOURCE_SCAN_LIMIT]
            )
        last_seen = cursor.last_source_id
        for source_id in source_ids:
            if created >= 100:
                break
            last_seen = source_id
            source = (
                ContractSource.objects.select_for_update()
                .filter(
                    pk=source_id,
                    sync_enabled=True,
                    deleted_at__isnull=True,
                    company__organization_type="COMPANY",
                    company__status="ACTIVE",
                )
                .first()
            )
            if source is None:
                continue
            key = due_key(source, now)
            if (
                not key
                or ContractSyncJob.objects.filter(source=source, request_key=key).exists()
                or ContractSyncJob.objects.filter(
                    source=source, state__in=["PENDING", "RUNNING"]
                ).exists()
            ):
                continue
            config = _configuration(source)
            if (
                not config["field_mapping"]
                or source.app_profile != "finance"
                or not re.fullmatch(r"[0-9a-f]{64}", source.schema_digest)
            ):
                continue
            source.generation += 1
            source.save(update_fields=["generation", "updated_at"])
            job = ContractSyncJob.objects.create(
                source=source,
                generation=source.generation,
                mapping_version=source.mapping_version,
                request_key=key,
                request_digest=_digest(config),
                configuration=config,
            )
            transaction.on_commit(lambda job_id=job.pk: _dispatch(job_id))
            created += 1
        if source_ids:
            cursor.last_source_id = last_seen
            cursor.save(update_fields=["last_source_id"])
    return created


def recover_contract_syncs(*, now=None):
    from django.db.models import Q

    now = now or timezone.now()
    ids = list(
        ContractSyncJob.objects.filter(
            Q(state="PENDING", next_attempt_at__isnull=True)
            | Q(state="PENDING", next_attempt_at__lte=now)
            | Q(state="RUNNING", lease_until__lte=now)
        )
        .filter(source__deleted_at__isnull=True)
        .order_by("created_at")
        .values_list("pk", flat=True)[:100]
    )
    for job_id in ids:
        transaction.on_commit(lambda value=job_id: _dispatch(value))
    return len(ids)


def get_contract_sync_status(actor, job_id):
    _, company_id = authorize_contract(actor, "integration.view_contract_sync")
    job = (
        ContractSyncJob.objects.select_related("source")
        .filter(
            pk=job_id,
            source__company__organization_type="COMPANY",
            source__company__status="ACTIVE",
        )
        .first()
    )
    if job is None or (company_id is not None and job.source.company_id != company_id):
        raise PermissionDenied
    decisions = _contract_decisions(actor, ["integration.retry_contract_sync"])
    retry = decisions["integration.retry_contract_sync"]
    return _contract_job_rows([job], retry)[0]


def _contract_job_rows(jobs, retry):
    """Bound child hydration per page with partitioned diagnostic limits."""
    from collections import defaultdict

    from django.db.models import Count, F, Q, Window
    from django.db.models.functions import RowNumber

    from ..models import ContractSyncDiagnostic, ContractSyncReceipt

    if not jobs:
        return []
    ids = [job.pk for job in jobs]
    attempts = Q(pk__in=[])
    for job in jobs:
        attempts |= Q(job_id=job.pk, seen_attempt=job.attempt_serial)
    # Match the attempt already used for this DTO, even if a retry starts mid-read.
    errors = ContractSyncReceipt.objects.filter(attempts, outcome="error")
    totals = dict(
        errors.values("job_id").annotate(total=Count("pk")).values_list("job_id", "total")
    )
    current = defaultdict(list)
    for row in (
        errors.annotate(
            page_row=Window(RowNumber(), partition_by=[F("job_id")], order_by=F("pk").asc())
        )
        .filter(page_row__lte=100)
        .order_by("job_id", "pk")
    ):
        current[row.job_id].append(row)
    history = defaultdict(list)
    for row in (
        ContractSyncDiagnostic.objects.filter(job_id__in=ids)
        .annotate(page_row=Window(RowNumber(), partition_by=[F("job_id")], order_by=F("pk").asc()))
        .filter(page_row__lte=_HISTORY_LIMIT)
        .order_by("job_id", "pk")
    ):
        history[row.job_id].append(row)
    active_sources = (
        set(
            ContractSyncJob.objects.filter(
                source_id__in={job.source_id for job in jobs}, state__in=["PENDING", "RUNNING"]
            ).values_list("source_id", flat=True)
        )
        if retry is not None
        else set()
    )
    return [
        _contract_job_out(
            job, current[job.pk], totals.get(job.pk, 0), history[job.pk], retry, active_sources
        )
        for job in jobs
    ]


def _contract_job_out(job, errors, total, historical, retry, active_sources):
    diagnostics = [
        {
            "source_record_id": item.source_record_id,
            "code": item.error_code,
            "field": item.error_field or None,
        }
        for item in errors
    ]
    permitted = retry is not None and (retry[1] is None or retry[1] == job.source.company_id)
    can_retry = (
        permitted
        and job.source.deleted_at is None
        and job.state in ("FAILED", "PARTIAL")
        and job.generation == job.source.generation
        and job.configuration == _configuration(job.source)
        and job.source_id not in active_sources
    )
    return {
        "id": str(job.pk),
        "source_id": job.source_id,
        "state": job.state,
        "attempt_count": job.attempt_count,
        "retry_cycle": job.retry_cycle,
        "created_count": job.created_count,
        "updated_count": job.updated_count,
        "unchanged_count": job.unchanged_count,
        "failed_count": job.failed_count,
        "error_code": job.error_code,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "last_success_at": job.source.last_success_at,
        "diagnostics": diagnostics,
        "diagnostics_total": total,
        "diagnostics_truncated": total > len(diagnostics),
        "history_diagnostics": [
            {
                "attempt_serial": item.attempt_serial,
                "source_record_id": item.source_record_id,
                "code": item.error_code,
                "field": item.error_field or None,
            }
            for item in historical
        ],
        "history_diagnostics_total": job.history_error_count,
        "history_diagnostics_truncated": job.history_error_count > len(historical),
        "can_retry": can_retry,
    }


def list_contract_sync_sources(actor, *, offset=0, limit=100):
    _, company_id = authorize_contract(actor, "integration.view_contract_sync")
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValueError("contract_query_invalid")
    rows = ContractSource.objects.filter(
        company__organization_type="COMPANY", company__status="ACTIVE", deleted_at__isnull=True
    ).order_by("pk")
    if company_id is not None:
        rows = rows.filter(company_id=company_id)
    return [
        {
            "id": row.pk,
            "company_id": row.company_id,
            "sync_enabled": row.sync_enabled,
            "last_success_at": row.last_success_at,
            "last_success_job_id": str(row.last_success_job_id)
            if row.last_success_job_id
            else None,
        }
        for row in rows[offset : offset + limit]
    ]


def list_contract_sync_jobs(actor, source_id, *, offset=0, limit=50):
    decisions = _contract_decisions(
        actor, ["integration.view_contract_sync", "integration.retry_contract_sync"]
    )
    allowed = decisions["integration.view_contract_sync"]
    if allowed is None:
        raise PermissionDenied
    _, company_id = allowed
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValueError("contract_query_invalid")
    source = ContractSource.objects.filter(
        pk=source_id, company__organization_type="COMPANY", company__status="ACTIVE"
    ).first()
    if source is None or (company_id is not None and source.company_id != company_id):
        raise PermissionDenied
    jobs = list(
        ContractSyncJob.objects.filter(source=source).order_by("-created_at", "-pk")[
            offset : offset + limit
        ]
    )
    for job in jobs:
        job.source = source
    return _contract_job_rows(jobs, decisions["integration.retry_contract_sync"])


def contract_sync_jobs_page(actor, source_id, *, offset=0, limit=50):
    items = list_contract_sync_jobs(actor, source_id, offset=offset, limit=limit)
    count = ContractSyncJob.objects.filter(source_id=source_id).count()
    return {"items": items, "count": count, "offset": offset, "limit": limit}


def contract_retry_options_page(actor, *, offset=0, limit=50):
    from django.db.models import Exists, F, OuterRef

    _, company_id = authorize_contract(actor, "integration.retry_contract_sync")
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValueError("contract_query_invalid")
    active = ContractSyncJob.objects.filter(
        source_id=OuterRef("source_id"), state__in=["PENDING", "RUNNING"]
    )
    rows = (
        ContractSyncJob.objects.filter(
            state__in=["FAILED", "PARTIAL"],
            source__deleted_at__isnull=True,
            generation=F("source__generation"),
            source__company__organization_type="COMPANY",
            source__company__status="ACTIVE",
        )
        .annotate(has_active=Exists(active))
        .filter(has_active=False)
        .order_by("-created_at", "-pk")
    )
    if company_id is not None:
        rows = rows.filter(source__company_id=company_id)
    items = [
        {"id": str(job.pk), "source_id": job.source_id, "state": job.state}
        for job in rows[offset : offset + limit]
    ]
    return {"items": items, "count": rows.count(), "offset": offset, "limit": limit}
