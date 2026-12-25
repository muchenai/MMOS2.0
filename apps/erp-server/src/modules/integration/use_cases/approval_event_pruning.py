"""安全分批清理飞书审批轮询产生的冗余 API_CONFIRMED 历史事件。"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, ProtectedError, Q
from django.utils import timezone

from modules.hr.models import PersonnelChange

from ..models import (
    ApprovalDisplayMetadata,
    ApprovalEvidence,
    ApprovalExecutionJob,
    IntegrationInboxEvent,
    IntegrationSyncFailure,
    PersonnelAttachmentArchive,
)
from .approval_inbox import PROVIDER

COOLDOWN_MINUTES = 10


def _protected_event_ids() -> set[int]:
    """收集所有被业务表或审计/展示投影引用的 IntegrationInboxEvent 主键。"""
    protected: set[int] = set()
    for queryset in (
        ApprovalExecutionJob.objects.filter(confirmed_event_id__isnull=False).values_list(
            "confirmed_event_id", flat=True
        ),
        ApprovalExecutionJob.objects.filter(observation_id__isnull=False).values_list(
            "observation_id", flat=True
        ),
        ApprovalEvidence.objects.values_list("event_id", flat=True),
        PersonnelChange.objects.filter(source_event_id__isnull=False).values_list(
            "source_event_id", flat=True
        ),
        ApprovalDisplayMetadata.objects.filter(source_event_id__isnull=False).values_list(
            "source_event_id", flat=True
        ),
        PersonnelAttachmentArchive.objects.filter(approval_event_id__isnull=False).values_list(
            "approval_event_id", flat=True
        ),
        IntegrationSyncFailure.objects.filter(event_id__isnull=False).values_list(
            "event_id", flat=True
        ),
    ):
        protected.update(queryset.iterator(chunk_size=5000))
    return protected


def _unreferenced_filter():
    """在删除事务内二次兜底，防止并发写入产生新的外键引用。"""
    return (
        ~Exists(ApprovalExecutionJob.objects.filter(confirmed_event_id=OuterRef("pk")))
        & ~Exists(ApprovalExecutionJob.objects.filter(observation_id=OuterRef("pk")))
        & ~Exists(ApprovalEvidence.objects.filter(event_id=OuterRef("pk")))
        & ~Exists(PersonnelChange.objects.filter(source_event_id=OuterRef("pk")))
        & ~Exists(ApprovalDisplayMetadata.objects.filter(source_event_id=OuterRef("pk")))
        & ~Exists(PersonnelAttachmentArchive.objects.filter(approval_event_id=OuterRef("pk")))
        & ~Exists(IntegrationSyncFailure.objects.filter(event_id=OuterRef("pk")))
    )


def _redundant_ids_for_instance(
    rows: list[tuple[int, str, str, datetime | None, dict]],
    protected: set[int],
    *,
    cutoff: datetime,
) -> list[int]:
    """保留首条、末条、状态切换节点、冷却期内、非 PROCESSED、人工重试及受保护行。"""
    if len(rows) <= 2:
        return []
    keep_indices = {0, len(rows) - 1}
    prev_state = (rows[0][1], rows[0][2])
    for idx in range(1, len(rows) - 1):
        pk, approval_status, erp_status, updated_at, details = rows[idx]
        state = (approval_status, erp_status)
        has_retry_cmd = isinstance(details, dict) and "execution_retry_command_id" in details
        eligible = (
            erp_status == "PROCESSED"
            and updated_at is not None
            and updated_at < cutoff
            and not has_retry_cmd
        )
        if pk in protected or state != prev_state or not eligible:
            keep_indices.add(idx)
            prev_state = state
    return [rows[idx][0] for idx in range(len(rows)) if idx not in keep_indices]


def prune_redundant_approval_events(*, apply: bool = False, batch_size: int = 5000) -> dict:
    """扫描并可选按批删除纯轮询产生的冗余 API_CONFIRMED 事件（默认 dry-run）。"""
    if type(batch_size) is not int or not 1 <= batch_size <= 50000:
        raise ValueError("batch_size must be an integer between 1 and 50000")

    cutoff = timezone.now() - timedelta(minutes=COOLDOWN_MINUTES)
    protected = _protected_event_ids()
    candidate_groups = list(
        IntegrationInboxEvent.objects.filter(
            provider=PROVIDER,
            transport="API_CONFIRMED",
        )
        .values("config_id", "instance_code")
        .annotate(total=Count("pk"))
        .filter(total__gt=2)
        .order_by("config_id", "instance_code")
    )

    redundant_count = 0
    deleted_count = 0
    batches = 0
    buffer: list[int] = []

    def _delete_chunk(ids: list[int]) -> int:
        if not ids:
            return 0
        try:
            with transaction.atomic():
                removed, _ = (
                    IntegrationInboxEvent.objects.filter(
                        pk__in=ids,
                        provider=PROVIDER,
                        transport="API_CONFIRMED",
                        status="PROCESSED",
                        updated_at__lt=cutoff,
                    )
                    .exclude(Q(details__has_key="execution_retry_command_id"))
                    .filter(_unreferenced_filter())
                    .delete()
                )
                return removed
        except (ProtectedError, IntegrityError):
            if len(ids) == 1:
                return 0
            mid = len(ids) // 2
            return _delete_chunk(ids[:mid]) + _delete_chunk(ids[mid:])

    def _flush(ids: list[int]) -> None:
        nonlocal deleted_count, batches
        if not ids or not apply:
            return
        deleted_count += _delete_chunk(ids)
        batches += 1

    for group in candidate_groups:
        rows = list(
            IntegrationInboxEvent.objects.filter(
                provider=PROVIDER,
                transport="API_CONFIRMED",
                config_id=group["config_id"],
                instance_code=group["instance_code"],
            )
            .order_by("event_version", "pk")
            .values_list("pk", "approval_status", "status", "updated_at", "details")
        )
        redundant = _redundant_ids_for_instance(rows, protected, cutoff=cutoff)
        if not redundant:
            continue
        redundant_count += len(redundant)
        if apply:
            buffer.extend(redundant)
            while len(buffer) >= batch_size:
                chunk = buffer[:batch_size]
                buffer = buffer[batch_size:]
                _flush(chunk)

    if apply and buffer:
        _flush(buffer)

    return {
        "mode": "apply" if apply else "dry_run",
        "scanned_instances": len(candidate_groups),
        "redundant_count": redundant_count,
        "deleted_count": deleted_count,
        "batches": batches,
    }
