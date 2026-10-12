"""异步只读预览：短事务领取、外部读取、重新鉴权及版本检查、原子保存证据。"""

from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import User
from modules.organization.services import lock_structure_mutation

from ..dto.directory_review import DirectoryPreviewInput
from ..feishu.contact_client import FeishuContactClient
from ..feishu.oauth_client import FeishuError
from ..models import IntegrationSyncBatch, IntegrationSyncFailure, IntegrationSyncItem
from ..types import PREVIEW_ERROR_CODES
from .directory_fingerprint import digest, master_digest, preview_digest, revision
from .directory_preview import classify_snapshot
from .directory_validation import validate_snapshot
from .sync_access import full_scope, locked_config, object_scope, sync_context
from .sync_state import validate_batch_transition


def _authorize(actor):
    context = sync_context(actor, "integration.preview_sync")
    # 无法把未知目标可靠归入局部部门；生成全快照需要明确全量交集，而非借应用读取权限提权。
    for code in (
        "integration.preview_sync",
        "integration.view_sync",
        "hr.view_people",
        "organization.view_departments",
    ):
        if not full_scope(object_scope(context, code)):
            raise PermissionDenied
    if context["scopes"]["organization.view_positions"] != "all":
        raise PermissionDenied
    return context


def _audit(batch, action):
    record_business_operation(
        actor=batch.requested_by,
        action=action,
        object_type="feishu_directory_batch",
        object_id=batch.pk,
        after=dict(
            config_id=batch.config_id,
            status=batch.status,
            version=batch.version,
            preview_digest=batch.preview_digest,
            error_code=batch.error_code,
        ),
    )


@transaction.atomic
def request_directory_preview(actor, payload):
    data = validated(DirectoryPreviewInput, payload)
    lock_structure_mutation()
    _authorize(actor)
    config = locked_config(data["config_id"], data["config_version"])
    if not config.read_enabled:
        raise HttpError(503, "飞书通讯录读取尚未开放")
    previous = IntegrationSyncBatch.objects.filter(
        config=config, requested_by=actor, request_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.config_version != data["config_version"]:
            raise HttpError(409, "幂等键已用于其他配置版本")
        return previous
    batch = IntegrationSyncBatch.objects.create(
        schema_version=2,
        config=config,
        config_version=config.version,
        tenant=config.tenant,
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        direction="INBOUND",
        mode="INITIAL" if config.authority_mode == "INITIALIZING" else "DIFF",
        status="PENDING",
        requested_by=actor,
        request_key=data["idempotency_key"],
        authorization_version=revision(),
        master_data_digest=master_digest(config),
    )
    _audit(batch, "feishu_directory.requested")
    transaction.on_commit(lambda: _enqueue(batch.pk))
    return batch


def _enqueue(batch_id):
    from ..tasks import read_directory_preview_task

    try:
        read_directory_preview_task.delay(batch_id)
    except Exception:
        # 队列异常不能把正确的 ERP 事务反向判失败，亦不把新批次永远悬挂 PENDING。
        _fail(batch_id, "queue_unavailable", pending=True)


@transaction.atomic
def _fail(batch_id, code, *, pending=False, expected_version=None):
    lock_structure_mutation()
    batch = (
        IntegrationSyncBatch.objects.select_for_update()
        .filter(
            pk=batch_id,
            schema_version=2,
            status__in=["PENDING", "READING"] if pending else ["READING"],
        )
        .first()
    )
    if not batch or (expected_version is not None and batch.version != expected_version):
        return
    validate_batch_transition(batch, "FAILED", expected_version=batch.version)
    batch.status, batch.error_code = (
        "FAILED",
        code if code in PREVIEW_ERROR_CODES else "preview_failed",
    )
    batch.version += 1
    batch.completed_at = timezone.now()
    batch.save(update_fields=["status", "error_code", "version", "completed_at", "updated_at"])
    IntegrationSyncFailure.objects.create(
        batch=batch,
        attempt_no=1,
        error_code=batch.error_code,
        occurred_at=timezone.now(),
        status="FAILED",
        retryable=False,
    )
    _audit(batch, "feishu_directory.failed")


def _current(batch):
    actor = get_object_or_404(User, pk=batch.requested_by_id, is_active=True)
    _authorize(actor)
    config = locked_config(batch.config_id, batch.config_version)
    if (
        not config.read_enabled
        or (batch.app_id, batch.tenant_id, batch.tenant_key)
        != (config.app_id, config.tenant_id, config.tenant.tenant_key)
        or batch.mode != ("INITIAL" if config.authority_mode == "INITIALIZING" else "DIFF")
        or revision() != batch.authorization_version
        or master_digest(config) != batch.master_data_digest
    ):
        raise HttpError(409, "预览基础已变化")
    return config


@transaction.atomic
def _claim(batch_id):
    lock_structure_mutation()
    batch = (
        IntegrationSyncBatch.objects.filter(schema_version=2, direction="INBOUND")
        .select_for_update(of=("self",))
        .filter(pk=batch_id, status="PENDING", request_key__isnull=False)
        .first()
    )
    if not batch:
        return None
    # 先领取状态；失败由外层单独事务留痕，不把失败记载随异常回滚。
    validate_batch_transition(batch, "READING", expected_version=batch.version)
    batch.status = "READING"
    batch.version += 1
    batch.save(update_fields=["status", "version", "updated_at"])
    return batch.version


@transaction.atomic
def _check_before_read(batch_id, claimed_version):
    lock_structure_mutation()
    batch = get_object_or_404(
        IntegrationSyncBatch.objects.select_for_update(),
        pk=batch_id,
        status="READING",
        version=claimed_version,
    )
    _current(batch)


@transaction.atomic
def _save_preview(batch_id, claimed_version, snapshot):
    lock_structure_mutation()
    batch = (
        IntegrationSyncBatch.objects.select_for_update()
        .filter(pk=batch_id, status="READING", version=claimed_version)
        .first()
    )
    if not batch:
        return
    config = _current(batch)
    items = classify_snapshot(batch, config, snapshot)
    for item in items:
        # 配置及目标关系已在同一结构锁内批量检查；标量逐项校验，FK/CHECK/唯一交给数据库。
        # 不反复 full_clean(batch/config/targets)，避免 N 项引出 N 轮数据库扫描。
        item.clean_fields(exclude=["batch", "person", "organization", "position"])
    if len({item.item_key for item in items}) != len(items):
        raise FeishuError("identity_conflict")
    IntegrationSyncItem.objects.bulk_create(items)
    # 只存完整性计数与摘要供审计复核，不存原始授权 ID；不是 JSON 身份或权限依据。
    batch.details = {
        "scope_proof": {
            "complete": True,
            "department_scope_count": len(snapshot["scope"]["department_ids"]),
            "explicit_user_count": len(snapshot["scope"]["user_ids"]),
            "department_count": len(snapshot["departments"]),
            "user_count": len(snapshot["users"]),
            "scope_digest": digest(snapshot["scope"]),
        }
    }
    batch.preview_digest = preview_digest(batch, items, config)
    validate_batch_transition(batch, "PREVIEW", expected_version=batch.version)
    batch.status = "PREVIEW"
    batch.version += 1
    batch.save(update_fields=["details", "preview_digest", "status", "version", "updated_at"])
    _audit(batch, "feishu_directory.previewed")


def read_directory_preview(batch_id):
    """Worker 入口只接受数据库内新协议批次，不能接受调用者自报快照/身份。"""
    claimed_version = _claim(batch_id)
    if claimed_version is None:
        return
    try:
        _check_before_read(batch_id, claimed_version)
        snapshot = validate_snapshot(FeishuContactClient().organization_snapshot())
        _save_preview(batch_id, claimed_version, snapshot)
    except (PermissionDenied, Http404):
        _fail(batch_id, "authorization_changed", expected_version=claimed_version)
    except HttpError:
        _fail(batch_id, "preview_expired", expected_version=claimed_version)
    except FeishuError as error:
        _fail(batch_id, str(error), expected_version=claimed_version)
    except Exception:
        # 未知失败只记固定码，不把敏感正文和 traceback 写入批次或 API。
        _fail(batch_id, "preview_failed", expected_version=claimed_version)


def recover_directory_previews(*, stale_seconds=900, limit=100):
    """关闭过期只读任务，不重发、不导入；旧 Worker 版本不能覆盖已关闭状态。"""
    if (
        type(stale_seconds) is not int
        or stale_seconds < 300
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid preview recovery bounds")
    rows = list(
        IntegrationSyncBatch.objects.filter(
            schema_version=2,
            direction="INBOUND",
            request_key__isnull=False,
            status__in=["PENDING", "READING"],
            updated_at__lt=timezone.now() - timedelta(seconds=stale_seconds),
        )
        .order_by("updated_at")
        .values_list("pk", "version")[:limit]
    )
    for batch_id, version in rows:
        _fail(batch_id, "preview_timeout", pending=True, expected_version=version)
    return len(rows)
