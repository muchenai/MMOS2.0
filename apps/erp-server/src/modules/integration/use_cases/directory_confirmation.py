"""不可变确认凭证、独立进度检查点；确认本身不写业务或开通账号。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.organization.services import lock_structure_mutation

from ..dto.directory_review import DirectoryCancelInput, DirectoryConfirmInput
from ..models import DirectoryImportConfirmation, DirectoryImportEntry, IntegrationSyncBatch
from .directory_fingerprint import digest
from .directory_guard import checked_preview
from .directory_resolution import MUTATIONS
from .directory_write_scope import write_allowed
from .sync_access import full_scope, object_scope, structured_batches, sync_context
from .sync_state import validate_batch_transition, validate_item_transition


def import_context(actor, *, require_enabled=True):
    context = sync_context(actor, "integration.confirm_import")
    for code in (
        "integration.confirm_import",
        "integration.manage_mapping",
        "integration.view_sync",
        "hr.view_people",
        "organization.view_departments",
    ):
        if not full_scope(object_scope(context, code)):
            raise PermissionDenied
    if context["scopes"]["organization.view_positions"] != "all":
        raise PermissionDenied
    if require_enabled and not getattr(settings, "FEISHU_DIRECTORY_IMPORT_ENABLED", False):
        raise HttpError(503, "目录业务导入尚未开放")
    return context


def approved_digest(item, approved_version):
    return digest(
        dict(
            item_id=item.pk,
            version=approved_version,
            entity_kind=item.entity_kind,
            external_id=item.external_id,
            classification=item.classification,
            action=item.action,
            decision=item.decision,
            decided_by_id=item.decided_by_id,
            decided_at=item.decided_at,
            person_id=item.person_id,
            organization_id=item.organization_id,
            position_id=item.position_id,
            expected_version=item.expected_version,
            before=item.before_snapshot,
            after=item.after_snapshot,
            payload_digest=item.payload_digest,
        )
    )


def record_import(batch, action):
    audit.record_business_operation(
        actor=batch.confirmed_by,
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
def confirm_directory_import(actor, batch_id, payload):
    if type(batch_id) is not int or batch_id < 1:
        raise HttpError(422, "批次 ID 无效")
    data = validated(DirectoryConfirmInput, payload)
    lock_structure_mutation()
    context = import_context(actor)
    request_hash = digest(dict(actor_id=actor.pk, batch_id=batch_id, **data))
    prior = DirectoryImportConfirmation.objects.filter(
        actor=actor, request_key=data["idempotency_key"]
    ).first()
    if prior:
        if prior.request_digest != request_hash:
            raise HttpError(409, "确认幂等键已用于其他请求")
        return get_object_or_404(structured_batches(), pk=prior.batch_id)
    batch, items, _ = checked_preview(actor, batch_id, data)
    if DirectoryImportConfirmation.objects.filter(config=batch.config, active=True).exists():
        raise HttpError(409, "本配置已有未结束的导入，请先处理或取消")
    candidates = [i for i in items if i.action in MUTATIONS and i.status == "READY"]
    if not candidates or any(i.status == "CONFLICT" for i in items):
        raise HttpError(409, "无实际变更或存在未解决冲突")
    if any(i.decision != "APPLY" for i in candidates):
        raise HttpError(409, "尚有变更项未明确接受")
    if any(not write_allowed(context, i) for i in candidates):
        raise PermissionDenied
    receipt = DirectoryImportConfirmation.objects.create(
        batch=batch,
        config=batch.config,
        actor=actor,
        request_key=data["idempotency_key"],
        request_digest=request_hash,
        initial_preview_digest=batch.preview_digest,
        initial_config_version=batch.config_version,
        initial_authorization_revision=batch.authorization_version,
        initial_master_digest=batch.master_data_digest,
        checkpoint_config_version=batch.config_version,
        checkpoint_authorization_revision=batch.authorization_version,
        checkpoint_master_digest=batch.master_data_digest,
    )
    DirectoryImportEntry.objects.bulk_create(
        [
            DirectoryImportEntry(
                confirmation=receipt,
                item=i,
                approved_version=i.version,
                approved_digest=approved_digest(i, i.version),
            )
            for i in candidates
        ]
    )
    for item in items:
        if item not in candidates and item.status == "READY":
            # 处理事实跳过无变更项，不伪造人工 SKIP 决策或操作者。
            validate_item_transition(item, "SKIPPED", expected_version=item.version)
            item.status = "SKIPPED"
            item.version += 1
            item.save(update_fields=["status", "version", "updated_at"])
    validate_batch_transition(batch, "CONFIRMED", expected_version=batch.version)
    batch.status, batch.confirmed_by, batch.confirmed_at = "CONFIRMED", actor, timezone.now()
    batch.version += 1
    batch.save(update_fields=["status", "confirmed_by", "confirmed_at", "version", "updated_at"])
    record_import(batch, "feishu_directory.import_confirmed")
    transaction.on_commit(lambda: enqueue_directory_import(receipt.pk))
    return batch


@transaction.atomic
def cancel_directory_import(actor, batch_id, payload):
    data = validated(DirectoryCancelInput, payload)
    lock_structure_mutation()
    import_context(actor, require_enabled=False)
    batch = get_object_or_404(structured_batches().select_for_update(of=("self",)), pk=batch_id)
    receipt = get_object_or_404(
        DirectoryImportConfirmation.objects.select_for_update(), batch=batch, active=True
    )
    validate_batch_transition(batch, "CANCELLED", expected_version=data["expected_version"])
    batch.status, batch.completed_at = "CANCELLED", timezone.now()
    batch.version += 1
    batch.save(update_fields=["status", "completed_at", "version", "updated_at"])
    receipt.active, receipt.worker_token, receipt.lease_until = False, None, None
    receipt.save(update_fields=["active", "worker_token", "lease_until", "updated_at"])
    # 取消不撤销成功业务数据；真实取消人不能被确认人替代。
    audit.record_business_operation(
        actor=actor,
        action="feishu_directory.import_cancelled",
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
    return batch


def enqueue_directory_import(confirmation_id):
    from ..tasks import execute_directory_import_task

    # 领取重投次数后立即提交；Broker 网络请求不能持有结构锁/数据库事务。
    with transaction.atomic():
        lock_structure_mutation()
        receipt = DirectoryImportConfirmation.objects.select_for_update().get(pk=confirmation_id)
        if not receipt.active or receipt.enqueue_attempts >= 4:
            return
        receipt.enqueue_attempts += 1
        receipt.save(update_fields=["enqueue_attempts", "updated_at"])
        batch_id = receipt.batch_id
    try:
        execute_directory_import_task.delay(batch_id)
    except Exception:
        # 已确认不等于已处理；队列异常只留固定码，不能伪造成功或回滚确认。
        IntegrationSyncBatch.objects.filter(pk=batch_id, status="CONFIRMED").update(
            error_code="queue_unavailable", updated_at=timezone.now()
        )
