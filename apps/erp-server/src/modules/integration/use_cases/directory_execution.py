"""有限租约、逐项短事务及唯一权威切换；不持锁请求外部系统。"""

from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.models import AuthorizationRevision, User
from modules.organization.services import lock_structure_mutation

from ..models import DirectoryImportConfirmation, IntegrationSyncFailure
from .directory_commands import apply_directory_command
from .directory_confirmation import approved_digest, import_context, record_import
from .directory_fingerprint import master_digest, revision
from .directory_write_scope import write_allowed
from .sync_access import locked_config
from .sync_state import validate_batch_transition, validate_item_transition

LEASE_SECONDS = 120


def _receipt(batch_id):
    lock_structure_mutation()
    return (
        DirectoryImportConfirmation.objects.select_for_update(of=("self",))
        .select_related("batch", "config")
        .filter(batch_id=batch_id, active=True)
        .first()
    )


def _basis(receipt):
    # 与生产授权维护共用修订行锁，校验与写入之间不能被撤权插入。
    AuthorizationRevision.objects.select_for_update().filter(pk=1).first()
    actor = User.objects.get(pk=receipt.actor_id)
    context = import_context(actor)
    config = locked_config(receipt.config_id, receipt.checkpoint_config_version)
    batch = receipt.batch
    if (
        batch.schema_version != 2
        or batch.direction != "INBOUND"
        or batch.config_id != receipt.config_id
        or batch.confirmed_by_id != receipt.actor_id
        or batch.preview_digest != receipt.initial_preview_digest
        or (batch.app_id, batch.tenant_id, batch.tenant_key)
        != (config.app_id, config.tenant_id, config.tenant.tenant_key)
        or not config.read_enabled
        or batch.mode != ("INITIAL" if config.authority_mode == "INITIALIZING" else "DIFF")
        or revision() != receipt.checkpoint_authorization_revision
        or master_digest(config) != receipt.checkpoint_master_digest
    ):
        raise HttpError(409, "确认基础已变化，必须重新预览")
    return actor, config, context


def _checkpoint(receipt, config):
    config.refresh_from_db()
    receipt.checkpoint_config_version = config.version
    receipt.checkpoint_authorization_revision = revision()
    receipt.checkpoint_master_digest = master_digest(config)
    receipt.lease_until = timezone.now() + timedelta(seconds=LEASE_SECONDS)
    receipt.save(
        update_fields=[
            "checkpoint_config_version",
            "checkpoint_authorization_revision",
            "checkpoint_master_digest",
            "lease_until",
            "updated_at",
        ]
    )


def _owned(receipt, token):
    return bool(receipt and receipt.worker_token == token and receipt.lease_until > timezone.now())


@transaction.atomic
def _claim(batch_id):
    receipt = _receipt(batch_id)
    if not receipt or receipt.batch.status not in {"CONFIRMED", "RUNNING"}:
        return None
    if receipt.lease_until and receipt.lease_until > timezone.now():
        return None
    batch = receipt.batch
    if batch.status == "CONFIRMED":
        validate_batch_transition(batch, "RUNNING", expected_version=batch.version)
        batch.status, batch.error_code = "RUNNING", ""
        batch.version += 1
        batch.save(update_fields=["status", "error_code", "version", "updated_at"])
    token = uuid4()
    receipt.worker_token, receipt.lease_until = (
        token,
        timezone.now() + timedelta(seconds=LEASE_SECONDS),
    )
    receipt.save(update_fields=["worker_token", "lease_until", "updated_at"])
    return token


@transaction.atomic
def _step(batch_id, token):
    receipt = _receipt(batch_id)
    if not _owned(receipt, token) or receipt.batch.status != "RUNNING":
        return False
    actor, config, context = _basis(receipt)
    # 依赖已显式映射；排序不把缺失父部门/职位自动猜成正确关联。
    entries = list(
        receipt.entries.select_related("item__person", "item__batch__config").filter(
            completed_at__isnull=True, item__status="READY"
        )
    )
    entries.sort(
        key=lambda e: ({"DEPARTMENT": 0, "POSITION": 1, "PERSON": 2}[e.item.entity_kind], e.pk)
    )
    if not entries:
        return False
    entry, item = entries[0], entries[0].item
    if (
        item.batch_id != batch_id
        or item.version != entry.approved_version
        or approved_digest(item, entry.approved_version) != entry.approved_digest
        or item.decision != "APPLY"
    ):
        raise HttpError(409, "确认明细已变化")
    if not write_allowed(context, item):
        raise PermissionDenied
    validate_item_transition(item, "PROCESSING", expected_version=item.version)
    item.status, item.last_attempt_at = "PROCESSING", timezone.now()
    item.attempt_count += 1
    item.version += 1
    item.save(update_fields=["status", "attempt_count", "last_attempt_at", "version", "updated_at"])
    # savepoint 捕获失败时，领域写、映射、审计和回执全部回滚，再由单独事务留固定失败码。
    kind, target_id, changed = apply_directory_command(actor, config, item)
    entry.changed, entry.completed_at = changed, timezone.now()
    setattr(entry, f"result_{kind}_id", target_id)
    entry.save(update_fields=["changed", "completed_at", f"result_{kind}"])
    validate_item_transition(item, "SUCCEEDED", expected_version=item.version)
    setattr(item, f"{kind}_id", target_id)
    item.status, item.processed_at, item.error_code = "SUCCEEDED", entry.completed_at, ""
    item.version += 1
    item.save(update_fields=[kind, "status", "processed_at", "error_code", "version", "updated_at"])
    _checkpoint(receipt, config)
    if not receipt.entries.filter(completed_at__isnull=True).exists():
        # 最后一项和权威切换共用事务，不能留下“全项成功但未完成”的竞态窗口。
        _finish(batch_id, token)
    return True


@transaction.atomic
def _finish(batch_id, token, code=""):
    receipt = _receipt(batch_id)
    if not _owned(receipt, token) or receipt.batch.status != "RUNNING":
        return
    batch = receipt.batch
    if code:
        # 停止整个未完成尾部，不能把未经重新校验的项目继续写入。
        for entry in receipt.entries.select_related("item__batch").filter(
            completed_at__isnull=True
        ):
            item = entry.item
            if item.status != "READY":
                continue
            validate_item_transition(item, "PROCESSING", expected_version=item.version)
            item.status, item.version = "PROCESSING", item.version + 1
            validate_item_transition(item, "FAILED", expected_version=item.version)
            item.status, item.error_code = "FAILED", code
            item.version += 1
            item.attempt_count += 1
            item.last_attempt_at = timezone.now()
            item.save(
                update_fields=[
                    "status",
                    "error_code",
                    "version",
                    "attempt_count",
                    "last_attempt_at",
                    "updated_at",
                ]
            )
            IntegrationSyncFailure.objects.create(
                batch=batch,
                item=item,
                attempt_no=item.attempt_count,
                error_code=code,
                status="FAILED",
                occurred_at=timezone.now(),
                retryable=False,
            )
    failed = receipt.entries.filter(completed_at__isnull=True).exists()
    target = (
        (
            "PARTIAL_FAILED"
            if receipt.entries.filter(completed_at__isnull=False).exists()
            else "FAILED"
        )
        if failed
        else "SUCCEEDED"
    )
    if not failed:
        _, config, _ = _basis(receipt)
        if batch.mode == "INITIAL" and receipt.entries.filter(changed=True).exists():
            config.authority_mode = "ERP"
            config.version += 1
            config.save(update_fields=["authority_mode", "version", "updated_at"])
            _checkpoint(receipt, config)
            record_import(batch, "feishu_directory.authority_switched")
    validate_batch_transition(batch, target, expected_version=batch.version)
    batch.status, batch.error_code, batch.completed_at = target, code, timezone.now()
    batch.version += 1
    batch.save(update_fields=["status", "error_code", "completed_at", "version", "updated_at"])
    receipt.active = failed  # 部分失败必须显式停止/重新规划，不悄悄切源或借下一批覆盖。
    receipt.worker_token, receipt.lease_until = None, None
    receipt.save(update_fields=["active", "worker_token", "lease_until", "updated_at"])
    record_import(batch, "feishu_directory.import_finished")
    if target in {"SUCCEEDED", "PARTIAL_FAILED"}:
        imported_person_ids = list(
            receipt.entries.filter(
                completed_at__isnull=False,
                item__entity_kind="PERSON",
                item__person_id__isnull=False,
            )
            .values_list("item__person_id", flat=True)
            .distinct()
        )
        if imported_person_ids:
            from .person_link_auto import request_auto_person_link

            transaction.on_commit(
                lambda ids=imported_person_ids: request_auto_person_link(ids), robust=True
            )


def execute_directory_import(batch_id):
    if type(batch_id) is not int or batch_id < 1:
        raise ValueError("Invalid directory batch ID")
    token = _claim(batch_id)
    if token is None:
        return
    try:
        while _step(batch_id, token):
            pass
        _finish(batch_id, token)
    except (PermissionDenied, Http404, User.DoesNotExist):
        _finish(batch_id, token, "authorization_changed")
    except HttpError:
        _finish(batch_id, token, "confirmation_expired")
    except Exception:
        _finish(batch_id, token, "import_failed")
