"""MMOS 2.0 Project -> Feishu 1.0 Project Master Bitable one-way sync orchestration.

Guarantees:
- Feature-flag gated (FEISHU_PROJECT_MASTER_WRITE_ENABLED defaults to False).
- Strict transaction boundary: ALL Feishu HTTP calls run outside @transaction.atomic.
- Serialized per project via PostgreSQL session advisory lock (always released in finally).
- 4-layer deduplication:
  1) Local ProjectFeishuMasterSync.external_record_id or HISTORICAL_IMPORT row_key claim;
  2) Remote bidirectional lookup (project_code first, normalized project_name second);
  3) Select-option append-only ensure + persistent client_token + payload-hash short-circuit;
  4) Remote-deleted self-healing (re-check remote dedup, then rotate client_token and recreate).
"""

from __future__ import annotations

import contextlib
import logging
import time
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from modules.integration.services import (
    ProjectMasterSyncError,
    is_valid_feishu_record_id,
    sync_project_master_record,
)

from ..models import Project, ProjectFeishuMasterSync, ProjectOrigin

logger = logging.getLogger(__name__)

PROJECT_MASTER_LOCK_NAMESPACE = 88421
LOCK_POLL_INTERVAL_SECONDS = 0.2
STALE_RUNNING_SECONDS = 600
MAX_RECOVERY_ATTEMPTS = 10

# Only mutations touching these synced fields need to trigger an outbound sync.
SYNCED_PROJECT_FIELDS = frozenset(
    {
        "project_name",
        "project_code",
        "status",
        "customer_id",
        "parent_id",
        "pm_id",
    }
)


def _mark_sync_pending(project_id: int) -> None:
    """在当前事务内落盘 PENDING 并重置 attempt_count，保证入队失败时可被 5 分钟补偿任务捞回。"""
    pid = int(project_id)
    now = timezone.now()
    updated = ProjectFeishuMasterSync.objects.filter(
        project_id=pid,
        status__in=[
            ProjectFeishuMasterSync.Status.PENDING,
            ProjectFeishuMasterSync.Status.SUCCEEDED,
            ProjectFeishuMasterSync.Status.FAILED,
            ProjectFeishuMasterSync.Status.SKIPPED,
        ],
    ).update(
        status=ProjectFeishuMasterSync.Status.PENDING,
        attempt_count=0,
        updated_at=now,
    )
    if not updated and not ProjectFeishuMasterSync.objects.filter(project_id=pid).exists():
        ProjectFeishuMasterSync.objects.get_or_create(
            project_id=pid,
            defaults={
                "status": ProjectFeishuMasterSync.Status.PENDING,
                "attempt_count": 0,
            },
        )


def schedule_project_feishu_master_sync(project_id: int | None) -> bool:
    """事务内标记 PENDING，提交后异步投递同步任务；开关关闭时 no-op，入队失败由定时任务补偿。"""
    if not project_id or not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
        return False

    _mark_sync_pending(int(project_id))

    def _enqueue() -> None:
        from ..tasks import sync_project_to_feishu_master_task

        try:
            sync_project_to_feishu_master_task.delay(int(project_id))
        except Exception:
            logger.warning(
                "Failed to enqueue Feishu project master sync task: project_id=%s",
                project_id,
            )

    transaction.on_commit(_enqueue, robust=True)
    return True


def _acquire_project_lock(project_id: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_try_advisory_lock(%s, %s)",
            [PROJECT_MASTER_LOCK_NAMESPACE, int(project_id)],
        )
        return bool(cursor.fetchone()[0])


def _acquire_project_lock_with_wait(project_id: int, wait_for_lock_seconds: float) -> bool:
    if _acquire_project_lock(project_id):
        return True
    if wait_for_lock_seconds <= 0:
        return False
    deadline = time.monotonic() + float(wait_for_lock_seconds)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(LOCK_POLL_INTERVAL_SECONDS, remaining))
        if _acquire_project_lock(project_id):
            return True


def _release_project_lock(project_id: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_unlock(%s, %s)",
            [PROJECT_MASTER_LOCK_NAMESPACE, int(project_id)],
        )


def _historical_row_key(project: Project) -> str:
    if project.project_origin != ProjectOrigin.HISTORICAL_IMPORT:
        return ""
    meta = project.historical_import_metadata
    if not isinstance(meta, dict):
        return ""
    raw = str(meta.get("row_key") or "").strip()
    if not raw or not is_valid_feishu_record_id(raw):
        return ""
    return raw


def _project_sync_payload_data(project: Project) -> dict:
    return {
        "project_id": project.project_id,
        "project_code": project.project_code or "",
        "project_name": project.project_name or "",
        "status": project.status or "",
        "pm_person_id": project.pm_id,
        "customer_name": project.customer.customer_name if project.customer_id else "",
        "parent_name": project.parent.project_name if project.parent_id else "",
    }


def sync_project_to_feishu_master(
    project_id: int,
    *,
    force: bool = False,
    wait_for_lock_seconds: float = 0.0,
    transport=None,
) -> dict:
    """同步单个 MMOS 2.0 项目到飞书 1.0 项目主库（严格事务外执行 HTTP）。"""
    if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
        return {
            "project_id": project_id,
            "status": ProjectFeishuMasterSync.Status.SKIPPED,
            "action": "skipped_disabled",
            "external_record_id": "",
            "matched_by": "",
            "error_code": "",
            "error_message": "",
        }

    if not _acquire_project_lock_with_wait(project_id, wait_for_lock_seconds):
        return {
            "project_id": project_id,
            "status": ProjectFeishuMasterSync.Status.SKIPPED,
            "action": "locked",
            "external_record_id": "",
            "matched_by": "",
            "error_code": "sync_in_progress",
            "error_message": "该项目正在同步至 1.0 项目主库，请稍后重试",
        }

    try:
        # 1. 短事务：读取项目与本地同步状态、认领历史 row_key、标记 RUNNING
        with transaction.atomic():
            project = (
                Project.objects.select_related("customer", "parent")
                .filter(project_id=project_id)
                .first()
            )
            if project is None:
                return {
                    "project_id": project_id,
                    "status": ProjectFeishuMasterSync.Status.SKIPPED,
                    "action": "project_not_found",
                    "external_record_id": "",
                    "matched_by": "",
                    "error_code": "",
                    "error_message": "",
                }
            sync_row, _ = ProjectFeishuMasterSync.objects.select_for_update().get_or_create(
                project=project
            )
            claimed_row_key = ""
            if not sync_row.external_record_id:
                claimed_row_key = _historical_row_key(project)
                if claimed_row_key:
                    sync_row.external_record_id = claimed_row_key
            sync_row.status = ProjectFeishuMasterSync.Status.RUNNING
            sync_row.attempt_count += 1
            sync_row.save(
                update_fields=["external_record_id", "status", "attempt_count", "updated_at"]
            )
            project_data = _project_sync_payload_data(project)
            current_record_id = sync_row.external_record_id
            current_token = str(sync_row.client_token)
            current_hash = sync_row.last_payload_hash

        # 2. 事务外：执行飞书 1.0 项目主库 HTTP 同步
        try:
            outcome = sync_project_master_record(
                project_data,
                external_record_id=current_record_id,
                client_token=current_token,
                last_payload_hash=current_hash,
                force=force,
                transport=transport,
            )
        except ProjectMasterSyncError as exc:
            with transaction.atomic():
                sync_row = ProjectFeishuMasterSync.objects.select_for_update().get(
                    project_id=project_id
                )
                sync_row.status = ProjectFeishuMasterSync.Status.FAILED
                sync_row.last_error_code = (exc.code or "sync_failed")[:64]
                sync_row.last_error_message = (exc.message or str(exc))[:1000]
                if exc.record_id and not sync_row.external_record_id:
                    sync_row.external_record_id = exc.record_id
                sync_row.save(
                    update_fields=[
                        "status",
                        "last_error_code",
                        "last_error_message",
                        "external_record_id",
                        "updated_at",
                    ]
                )
            return {
                "project_id": project_id,
                "status": ProjectFeishuMasterSync.Status.FAILED,
                "action": "failed",
                "external_record_id": current_record_id,
                "matched_by": "",
                "error_code": exc.code,
                "error_message": exc.message,
            }
        except Exception:
            logger.exception(
                "Unexpected error during Feishu project master sync: project_id=%s",
                project_id,
            )
            with transaction.atomic():
                sync_row = ProjectFeishuMasterSync.objects.select_for_update().get(
                    project_id=project_id
                )
                sync_row.status = ProjectFeishuMasterSync.Status.FAILED
                sync_row.last_error_code = "unexpected_error"
                sync_row.last_error_message = "项目主库同步异常中断，请检查日志并等待自动补偿"
                sync_row.save(
                    update_fields=[
                        "status",
                        "last_error_code",
                        "last_error_message",
                        "updated_at",
                    ]
                )
            return {
                "project_id": project_id,
                "status": ProjectFeishuMasterSync.Status.FAILED,
                "action": "failed",
                "external_record_id": current_record_id,
                "matched_by": "",
                "error_code": "unexpected_error",
                "error_message": "项目主库同步异常中断，请检查日志并等待自动补偿",
            }

        # 3. 短事务：回写成功状态、映射 record_id、轮换后 client_token 与载荷哈希
        with transaction.atomic():
            sync_row = ProjectFeishuMasterSync.objects.select_for_update().get(
                project_id=project_id
            )
            if outcome.get("record_id"):
                sync_row.external_record_id = outcome["record_id"]
            if outcome.get("client_token"):
                with contextlib.suppress(ValueError, TypeError):
                    sync_row.client_token = UUID(str(outcome["client_token"]))
            if outcome.get("payload_hash"):
                sync_row.last_payload_hash = outcome["payload_hash"]
            sync_row.status = ProjectFeishuMasterSync.Status.SUCCEEDED
            sync_row.last_error_code = ""
            sync_row.last_error_message = ""
            sync_row.last_synced_at = timezone.now()
            sync_row.save(
                update_fields=[
                    "external_record_id",
                    "client_token",
                    "last_payload_hash",
                    "status",
                    "last_error_code",
                    "last_error_message",
                    "last_synced_at",
                    "updated_at",
                ]
            )
        return {
            "project_id": project_id,
            "status": ProjectFeishuMasterSync.Status.SUCCEEDED,
            "action": outcome.get("action", "updated"),
            "external_record_id": outcome.get("record_id", current_record_id),
            "matched_by": (
                "historical_row_key"
                if claimed_row_key and outcome.get("matched_by") == "local_mapping"
                else outcome.get("matched_by", "")
            ),
            "error_code": "",
            "error_message": "",
        }
    finally:
        _release_project_lock(project_id)


def recover_project_feishu_master_syncs(
    *,
    limit: int = 50,
    max_attempts: int = MAX_RECOVERY_ATTEMPTS,
    transport=None,
) -> dict:
    """定时温和补偿：重跑最近失败/待同步或卡滞 RUNNING 的项目主库同步记录。"""
    if not getattr(settings, "FEISHU_PROJECT_MASTER_WRITE_ENABLED", False):
        return {"processed": 0, "succeeded": 0, "failed": 0, "skipped_disabled": True}

    stale_cutoff = timezone.now() - timedelta(seconds=STALE_RUNNING_SECONDS)
    candidates = list(
        ProjectFeishuMasterSync.objects.filter(attempt_count__lt=max_attempts)
        .filter(
            Q(
                status__in=[
                    ProjectFeishuMasterSync.Status.FAILED,
                    ProjectFeishuMasterSync.Status.PENDING,
                ]
            )
            | Q(status=ProjectFeishuMasterSync.Status.RUNNING, updated_at__lt=stale_cutoff)
        )
        .order_by("updated_at")
        .values_list("project_id", flat=True)[:limit]
    )

    processed = 0
    succeeded = 0
    failed = 0
    for pid in candidates:
        res = sync_project_to_feishu_master(pid, transport=transport)
        if res["status"] == ProjectFeishuMasterSync.Status.SKIPPED:
            continue
        processed += 1
        if res["status"] == ProjectFeishuMasterSync.Status.SUCCEEDED:
            succeeded += 1
        else:
            failed += 1
    return {
        "processed": processed,
        "succeeded": succeeded,
        "failed": failed,
        "skipped_disabled": False,
    }
