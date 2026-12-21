"""Bounded, read-only polling for approval display records.

The Feishu SDK notification channel is optional.  This reader provides an
explicit refresh path for the official HR outing template when that channel is
not enabled.  It stores only a verified, status-bearing observation and leaves
all HR execution decisions to the existing approval pipeline.
"""

from contextlib import suppress
from datetime import datetime, timedelta
from uuid import uuid4

from django.db import connection, transaction
from django.utils import timezone

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.outing import OUTING_CODE
from ..models import IntegrationInboxEvent
from .approval_display_access import outing_configs
from .approval_display_metadata import enrich_approval_display
from .approval_inbox import PROVIDER, scoped_digest

MAX_WINDOW = timedelta(hours=10)
MAX_LOOKBACK = timedelta(days=7)


def _window(start, end):
    cursor = start
    while cursor < end:
        current_end = min(cursor + MAX_WINDOW, end)
        yield cursor, current_end
        cursor = current_end


def _record(config, detail):
    terminal = detail.reverted or detail.status != "PENDING"
    occurred_at = (
        (detail.end_time or detail.start_time or timezone.now())
        if terminal
        else (detail.start_time or timezone.now())
    )
    observed_version = int(occurred_at.timestamp() * 1000)
    status = "REVERTED" if detail.reverted else detail.status
    payload_hash = scoped_digest(
        "api-poll",
        detail.instance_code,
        detail.approval_code,
        detail.status,
        detail.reverted,
        detail.start_time.isoformat() if detail.start_time else None,
        detail.end_time.isoformat() if detail.end_time else None,
    )
    event_key = scoped_digest(
        "api-poll",
        config.app_id,
        config.tenant.tenant_key,
        config.version,
        detail.instance_code,
        payload_hash,
    )
    with transaction.atomic():
        # 按 (config, instance_code) 加事务级咨询锁，避免争用全局 FeishuSyncConfig 行锁。
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                [f"approval-record:{config.pk}:{detail.instance_code}"],
            )
        latest = (
            IntegrationInboxEvent.objects.filter(
                provider=PROVIDER,
                config=config,
                correlation_key=scoped_digest(
                    config.app_id, config.tenant.tenant_key, detail.instance_code
                ),
            )
            .order_by("-event_version", "-pk")
            .first()
        )
        existing = IntegrationInboxEvent.objects.filter(event_key=event_key).first()
        if existing and latest and existing.pk == latest.pk:
            return existing, False
        if (
            latest
            and latest.config_version == config.version
            and latest.approval_status == status
            and latest.transport in {"API_POLL", "API_CONFIRMED"}
            and (not latest.payload_hash or latest.payload_hash == payload_hash)
        ):
            return latest, False
        if (
            latest
            and (latest.approval_status or "").upper() in {"REVERTED", "CANCELED", "DELETED"}
            and status == "APPROVED"
            and observed_version < (latest.event_version or 0)
        ):
            return latest, False
        if existing and latest:
            # A later webhook is a prompt to verify the current provider state.
            # A historical receipt with the same status cannot replace that read.
            event_key = scoped_digest(event_key, "current-read", latest.pk)
            recheck = IntegrationInboxEvent.objects.filter(event_key=event_key).first()
            if recheck:
                return recheck, False
        event_version = (
            max(observed_version, (latest.event_version or 0) + 1) if latest else observed_version
        )
        event = IntegrationInboxEvent.objects.create(
            config=config,
            config_version=config.version,
            app_id=config.app_id,
            tenant=config.tenant,
            external_event_id=f"feishu-api-poll:{event_key}",
            instance_code=detail.instance_code,
            approval_code=detail.approval_code,
            approval_status="REVERTED" if detail.reverted else detail.status,
            event_id=f"feishu-api-poll:{event_key}",
            event_key=event_key,
            provider=PROVIDER,
            transport="API_POLL",
            status="OBSERVED",
            event_type="approval_instance",
            correlation_key=scoped_digest(
                config.app_id, config.tenant.tenant_key, detail.instance_code
            ),
            event_version=event_version,
            payload_hash=payload_hash,
            verified_at=timezone.now(),
            occurred_at=occurred_at,
        )
        return event, True


def _sync_approval_instances(*, approval_codes, start_time=None, end_time=None, limit=100):
    """Read and project approved HR definitions without submitting anything.

    The caller must provide or accept the bounded lookback.  The function
    refuses an unbounded scan and never enables approval processing or writes
    back to Feishu.
    """
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid approval sync limit")
    end_time = end_time or timezone.now()
    start_time = start_time or end_time - timedelta(hours=24)
    if (
        not isinstance(start_time, datetime)
        or not isinstance(end_time, datetime)
        or start_time.tzinfo is None
        or end_time.tzinfo is None
        or not timedelta(0) < end_time - start_time <= MAX_LOOKBACK
    ):
        raise ValueError("Approval sync window must be between one minute and seven days")
    configs = list(outing_configs().select_related("tenant"))
    if not configs:
        raise ApprovalReadError("approval_read_not_configured")
    discovered = created = enriched = failed = 0
    for config in configs:
        client = FeishuApprovalClient(app_id=config.app_id)
        for approval_code in approval_codes:
            for window_start, window_end in _window(start_time, end_time):
                page_token = None
                while True:
                    if discovered >= limit:
                        break
                    page = client.list_instances(
                        approval_code,
                        start_time=window_start,
                        end_time=window_end,
                        page_token=page_token,
                        page_size=min(100, limit - discovered),
                    )
                    for instance_code in page.instance_codes:
                        if discovered >= limit:
                            break
                        discovered += 1
                        try:
                            payload = client.fetch_display_metadata(instance_code, approval_code)
                        except ApprovalReadError:
                            failed += 1
                            continue
                        event, is_new = _record(config, payload.instance)
                        created += int(is_new)
                        if is_new:
                            try:
                                if enrich_approval_display(event.pk, client=client) is not None:
                                    enriched += 1
                            except ApprovalReadError:
                                failed += 1
                    if discovered >= limit or not page.has_more:
                        break
                    page_token = page.page_token
                if discovered >= limit:
                    break
            if discovered >= limit:
                break
        if discovered >= limit:
            break
    return {
        "discovered": discovered,
        "created": created,
        "enriched": enriched,
        "failed": failed,
        "read_only": True,
    }


def sync_outing_approval_instances(*, start_time=None, end_time=None, limit=100):
    """Read and project the official Feishu outing definition."""
    return _sync_approval_instances(
        approval_codes=(OUTING_CODE,), start_time=start_time, end_time=end_time, limit=limit
    )


def sync_hr_approval_instances(*, start_time=None, end_time=None, limit=100):
    """Read all verified HR approval definitions in a bounded, read-only pass."""
    codes = tuple(mapping.approval_code for mapping in DISPLAY_MAPPINGS.values()) + (OUTING_CODE,)
    return _sync_approval_instances(
        approval_codes=codes, start_time=start_time, end_time=end_time, limit=limit
    )


def sync_hr_approvals(actor, *, approval_type=None):
    """Queue a bounded 24h read-only HR approval refresh via Celery without blocking HTTP."""
    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation

    from .approval_display_access import approval_read_scopes
    from .approval_display_metadata import queue_approval_display_reads
    from .attendance_approval_reads import (
        backfill_code_map,
        request_attendance_approval_history,
    )

    approval_read_scopes(actor)
    code_map = backfill_code_map()
    if approval_type is not None:
        if approval_type not in code_map:
            raise HttpError(422, "不支持的审批同步类型")
        target_codes = (code_map[approval_type],)
    else:
        target_codes = tuple(dict.fromkeys(code_map.values()))
    now = timezone.now()
    start_at = now - timedelta(hours=24)
    request_key = f"sync:{approval_type or 'ALL'}:{now:%Y%m%d%H%M}:{uuid4().hex[:6]}"
    try:
        ids = request_attendance_approval_history(
            start_at=start_at,
            through_at=now,
            request_key=request_key,
            approval_codes=target_codes,
        )
    except ValueError as exc:
        code = str(exc)
        if code == "approval_read_not_configured":
            raise HttpError(503, "飞书人事审批读取暂不可用，请检查应用、租户和同步配置。") from None
        raise HttpError(422, f"飞书审批同步参数无效：{code}") from None
    with suppress(Exception):
        queue_approval_display_reads(limit=50)
    with suppress(Exception):
        record_business_operation(
            actor=actor,
            action="hr_approval.sync_requested",
            object_type="attendance_approval_history",
            object_id=ids[0] if ids else 0,
            after={
                "approval_type": approval_type,
                "approval_codes": list(target_codes),
                "job_ids": ids,
                "request_key": request_key,
                "async": True,
            },
        )
    return {
        "discovered": 0,
        "created": 0,
        "enriched": 0,
        "failed": 0,
        "read_only": True,
        "queued": True,
        "queued_count": len(ids),
        "job_ids": ids,
        "approval_type": approval_type,
    }
