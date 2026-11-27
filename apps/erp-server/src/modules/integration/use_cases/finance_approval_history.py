"""Resumable all-accessible-history discovery; instance reads use durable jobs."""

from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.finance_approval_client import FeishuFinanceApprovalClient
from ..models import (
    FeishuSyncConfig,
    FinanceApprovalHistoryItem,
    FinanceApprovalHistoryRun,
    FinanceApprovalRecord,
)
from .finance_approval_access import actor_for_finance, finance_configs, valid_record_source
from .finance_approval_reads import LEASE_SECONDS, MAX_ATTEMPTS, _create_job, _digest, _safe_code
from .finance_part_time_snapshot import source_config_hash


def _now_ms():
    return int(timezone.now().timestamp() * 1000)


def _scope():
    scope = getattr(settings, "FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE", {})
    if not isinstance(scope, dict) or set(scope) - {"enabled", "interval_seconds"}:
        raise HttpError(409, "历史同步配置无效")
    if scope.get("enabled") is True and (
        type(scope.get("interval_seconds")) is not int or scope["interval_seconds"] <= 0
    ):
        raise HttpError(409, "自动同步间隔待确认")
    return dict(scope)


def _config_hash():
    return _digest({"source": source_config_hash(), "scope": _scope()})


def _out(run):
    return {
        "id": run.pk,
        "state": run.state,
        "scan_complete": run.scan_complete,
        "scope": run.scope,
        "error_code": run.error_code,
        "discovered_count": run.items.count(),
    }


def _start(config, *, actor, key):
    scope = {
        "mode": "query",
        "scan_started_at": _now_ms(),
        "app_id": config.app_id,
        "tenant_key": config.tenant.tenant_key,
        "approval_code": settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.get("PROJECT_PAYMENT"),
        "time_filter": None,
        "status_filter": None,
        "with_revoked_instance": True,
    }
    run, created = FinanceApprovalHistoryRun.objects.get_or_create(
        config=config,
        request_key=key,
        defaults={
            "requested_by": actor,
            "config_version": config.version,
            "config_hash": _config_hash(),
            "scope": scope,
        },
    )
    if not created and run.config_hash != _config_hash():
        raise HttpError(409, "请求标识已用于其他同步范围")
    if created:
        transaction.on_commit(lambda: _enqueue(run.pk), robust=True)
    return run


def start_part_time_history_sync(actor, *, idempotency_key):
    actor = actor_for_finance(actor, write=True)
    if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key.strip()) <= 128:
        raise HttpError(422, "请求标识无效")
    with transaction.atomic():
        config = finance_configs(actor).select_for_update(of=("self",)).first()
        if config is None or not settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.get(
            "PROJECT_PAYMENT"
        ):
            raise HttpError(409, "项目付款的飞书审批读取尚未配置")
        return _out(_start(config, actor=actor, key=idempotency_key.strip()))


def _enqueue(run_id):
    from ..tasks import process_part_time_history_sync_task

    # Durable runs are recovered by the existing finance recovery schedule.
    try:
        with process_part_time_history_sync_task.app.connection_for_write(
            connect_timeout=0.5
        ) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            process_part_time_history_sync_task.apply_async(
                args=[run_id], connection=broker, retry=False
            )
    except Exception:
        FinanceApprovalHistoryRun.objects.filter(pk=run_id, state="PENDING").update(
            error_code="finance_approval_queue_unavailable"
        )


def _locked(run_id):
    pointer = FinanceApprovalHistoryRun.objects.get(pk=run_id)
    config = (
        FeishuSyncConfig.objects.select_for_update(of=("self",))
        .select_related("tenant", "company")
        .get(pk=pointer.config_id)
    )
    return config, FinanceApprovalHistoryRun.objects.select_for_update().get(pk=run_id)


def _valid(run, config):
    try:
        fingerprint = _config_hash()
    except HttpError:
        return False
    return (
        config.version == run.config_version
        and finance_configs().filter(pk=config.pk).exists()
        and run.config_hash == fingerprint
    )


def _list_page(run):
    return FeishuFinanceApprovalClient(
        definitions=settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
    ).query_instances("PROJECT_PAYMENT", page_token=run.page_token)


def _refresh_completion(run):
    if not run.scan_complete:
        return
    states = []
    for item in run.items.select_related("record", "job"):
        latest = (
            item.record.read_jobs.filter(generation=item.record.read_generation)
            .values_list("state", flat=True)
            .first()
        )
        states.append(latest)
    run.state = (
        "SUCCEEDED"
        if all(state == "SUCCEEDED" for state in states)
        else "PARTIAL"
        if any(state == "FAILED" for state in states)
        else "READING"
    )
    run.save(update_fields=["state", "updated_at"])


def process_part_time_history_sync(run_id):
    with transaction.atomic():
        config, run = _locked(run_id)
        now = timezone.now()
        if not _valid(run, config):
            run.state, run.error_code = "STALE", "finance_approval_source_changed"
            run.worker_token = run.lease_until = None
            run.save()
            return
        if run.scan_complete:
            _refresh_completion(run)
            return
        if run.state == "STALE" or run.worker_token and run.lease_until and run.lease_until > now:
            return
        if run.state == "FAILED" and (not run.next_attempt_at or run.next_attempt_at > now):
            return
        if not _valid(run, config):
            run.state = "STALE"
            run.error_code = "finance_approval_source_changed"
            run.save()
            return
        if run.attempt_count >= MAX_ATTEMPTS:
            run.state = "FAILED"
            run.next_attempt_at = None
            run.error_code = "finance_approval_read_exhausted"
            run.save()
            return
        run.worker_token = uuid4()
        run.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        run.state = "PROCESSING"
        run.attempt_count += 1
        run.save()
        token = run.worker_token
    error = None
    try:
        page = _list_page(run)
    except FinanceApprovalSourceError as exc:
        error = exc
    except Exception:
        error = FinanceApprovalSourceError("finance_approval_unavailable", retryable=True)
    with transaction.atomic():
        config, run = _locked(run_id)
        if run.worker_token != token:
            return
        if not _valid(run, config):
            run.state, run.error_code = "STALE", "finance_approval_source_changed"
        elif run.lease_until <= timezone.now():
            error = FinanceApprovalSourceError("finance_approval_lease_expired", retryable=True)
        if run.state == "STALE":
            run.worker_token = run.lease_until = None
            run.save()
            return
        if error:
            run.state, run.error_code = "FAILED", _safe_code(error.code)
            run.next_attempt_at = (
                timezone.now() + timedelta(seconds=30 * run.attempt_count)
                if error.retryable and run.attempt_count < MAX_ATTEMPTS
                else None
            )
            run.worker_token = run.lease_until = None
            run.save()
            return
        cursor_digest = _digest(page.page_token) if page.has_more else ""
        seen = run.scope.get("cursor_digests", [])
        if page.has_more and (not page.page_token or cursor_digest in seen):
            run.state, run.error_code = "FAILED", "finance_approval_cursor_invalid"
            run.worker_token = run.lease_until = run.next_attempt_at = None
            run.save()
            return
        if page.has_more:
            run.scope["cursor_digests"] = [*seen, cursor_digest]
        statuses = dict(zip(page.instance_codes, page.instance_statuses, strict=False))
        for code in dict.fromkeys(page.instance_codes):
            record, _ = FinanceApprovalRecord.objects.get_or_create(
                app_id=config.app_id,
                tenant_key=config.tenant.tenant_key,
                source_instance_code=code,
                defaults={
                    "config": config,
                    "approval_type": "PROJECT_PAYMENT",
                    "source_approval_code": settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS[
                        "PROJECT_PAYMENT"
                    ],
                },
            )
            record = FinanceApprovalRecord.objects.select_for_update().get(pk=record.pk)
            if (
                not valid_record_source(record, config)
                or record.approval_type != "PROJECT_PAYMENT"
                or record.config_id != config.pk
            ):
                run.state, run.error_code = "STALE", "finance_approval_source_changed"
                run.worker_token = run.lease_until = None
                run.save()
                return
            if not run.items.filter(record=record).exists():
                job = record.read_jobs.filter(
                    generation=record.read_generation,
                    state="SUCCEEDED",
                    config_version=config.version,
                ).first()
                observed_status = record.application.get("source_status", record.conclusion)
                complete = record.approved_snapshot.get("completeness", {}).get("attachments", True)
                if not (
                    job
                    and record.read_status == "READ"
                    and record.approved_snapshot
                    and (not record.project_code or record.project_match == "MATCHED")
                    and statuses.get(code)
                    and statuses[code] == observed_status
                    and statuses[code] == record.conclusion
                    and job.result_snapshot.get("source_config_hash") == source_config_hash()
                    and complete
                ):
                    job = _create_job(
                        record,
                        config,
                        key=f"history:{run.pk}:{record.pk}",
                        request_hash=_digest([run.pk, code]),
                        actor=run.requested_by,
                    )
                FinanceApprovalHistoryItem.objects.create(run=run, record=record, job=job)
        run.page_token = page.page_token if page.has_more else ""
        if not page.has_more:
            run.scan_complete = True
            run.scope["scan_finished_at"] = _now_ms()
        run.attempt_count = 0
        run.next_attempt_at = None
        run.worker_token = run.lease_until = None
        run.error_code = ""
        run.state = "READING" if run.scan_complete else "PENDING"
        run.save()
        if run.scan_complete:
            _refresh_completion(run)
        else:
            transaction.on_commit(lambda: _enqueue(run.pk), robust=True)


def recover_part_time_history_sync(*, limit=100):
    now = timezone.now()
    scope = getattr(settings, "FEISHU_PROJECT_PAYMENT_HISTORY_SCOPE", {})
    if isinstance(scope, dict) and scope.get("enabled") is True:
        with transaction.atomic():
            config = finance_configs().select_for_update(of=("self",)).first()
            if config:
                fingerprint = _config_hash()
                prior = (
                    FinanceApprovalHistoryRun.objects.filter(
                        config=config,
                        config_hash=fingerprint,
                        config_version=config.version,
                        request_key__startswith="configured:",
                    )
                    .order_by("-pk")
                    .first()
                )
                if prior is None:
                    _start(
                        config,
                        actor=None,
                        key=f"configured:{fingerprint}:v{config.version}:initial",
                    )
                else:
                    terminal = (
                        prior.scan_complete
                        or prior.state == "STALE"
                        or (prior.state == "FAILED" and prior.next_attempt_at is None)
                    )
                    interval_elapsed = (
                        _now_ms() - prior.scope["scan_started_at"]
                        >= scope["interval_seconds"] * 1000
                    )
                    if terminal and interval_elapsed:
                        _start(
                            config,
                            actor=None,
                            key=f"configured:{fingerprint}:v{config.version}:{prior.pk}",
                        )
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid history recovery bounds")
    # Independent bounded queues: permanent completion failures cannot consume
    # page recovery capacity. updated_at rotates stranded deliveries in each queue.
    pages = FinanceApprovalHistoryRun.objects.filter(
        Q(state="PENDING")
        | Q(state="FAILED", next_attempt_at__lte=now)
        | Q(state="PROCESSING", lease_until__lte=now)
    )
    completions = FinanceApprovalHistoryRun.objects.filter(state__in=["READING", "PARTIAL"])
    ids = []
    for queue in (pages, completions):
        selected = list(queue.order_by("updated_at", "pk").values_list("pk", flat=True)[:limit])
        FinanceApprovalHistoryRun.objects.filter(pk__in=selected).update(updated_at=now)
        ids.extend(selected)
    for run_id in ids:
        _enqueue(run_id)
    return len(ids)
