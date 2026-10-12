"""单次人工决策与只读准备检查；不确认、不投递导入、不改 HR 或 IAM。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.organization.services import lock_structure_mutation

from ..dto.directory_review import DirectoryEvidenceInput, DirectoryItemDecisionInput
from .directory_fingerprint import preview_digest
from .directory_guard import checked_preview
from .directory_queries import _item_result
from .directory_write_scope import write_allowed
from .sync_access import full_scope, object_scope
from .sync_state import _require_version, validate_item_transition

MUTATIONS = frozenset({"IMPORT", "CREATE", "UPDATE"})


def _audit_snapshot(item, batch):
    return dict(
        batch_id=batch.pk,
        entity_kind=item.entity_kind,
        decision=item.decision,
        action=item.action,
        status=item.status,
        version=item.version,
        decided_by_id=item.decided_by_id,
        batch_version=batch.version,
        preview_digest=batch.preview_digest,
    )


@transaction.atomic
def resolve_directory_sync_item(actor, batch_id, item_id, payload):
    data = validated(DirectoryItemDecisionInput, payload)
    lock_structure_mutation()
    batch, items, context = checked_preview(actor, batch_id, data)
    item = next((i for i in items if i.pk == item_id), None)
    if item is None:
        raise Http404
    _require_version(item, data["item_version"])
    if item.decision or item.status not in {"READY", "CONFLICT"}:
        raise HttpError(409, "本项已决策或不可修改；请重新预览")
    decision = data["decision"]
    if decision == "APPLY":
        if (
            item.classification not in {"NEW", "CHANGED"}
            or item.action not in MUTATIONS
            or item.error_code
        ):
            raise HttpError(409, "本项不能接受变更；映射或身份冲突需修复后重新预览")
        if not write_allowed(context, item):
            raise PermissionDenied
    elif decision == "KEEP" and item.classification == "CONFLICT":
        raise HttpError(409, "冲突项只能跳过，或明确维护映射后重新预览")
    before = _audit_snapshot(item, batch)
    if decision == "SKIP":
        validate_item_transition(item, "SKIPPED", expected_version=item.version)
        item.action, item.status = "SKIP", "SKIPPED"
    elif decision == "KEEP":
        item.action = "KEEP"
    item.decision, item.decided_by_id, item.decided_at = decision, actor.pk, timezone.now()
    item.version += 1
    item.save(
        update_fields=[
            "action",
            "status",
            "decision",
            "decided_by",
            "decided_at",
            "version",
            "updated_at",
        ]
    )
    batch.version += 1
    batch.preview_digest = preview_digest(batch, items, batch.config)
    batch.save(update_fields=["version", "preview_digest", "updated_at"])
    audit.record_business_operation(
        actor=actor,
        action="feishu_directory.item_decided",
        object_type="feishu_sync_item",
        object_id=item.pk,
        before=before,
        after=_audit_snapshot(item, batch),
    )
    return dict(
        batch_id=batch.pk,
        version=batch.version,
        preview_digest=batch.preview_digest,
        item=_item_result(item, expose_proposed=True),
    )


@transaction.atomic
def preflight_directory_import(actor, batch_id, payload):
    data = validated(DirectoryEvidenceInput, payload)
    lock_structure_mutation()
    batch, items, context = checked_preview(actor, batch_id, data)
    blockers = []
    if any(i.status == "CONFLICT" for i in items):
        blockers.append("conflicts_unresolved")
    candidates = [i for i in items if i.action in MUTATIONS and i.status == "READY"]
    if any(i.decision != "APPLY" for i in candidates):
        blockers.append("decisions_incomplete")
    if not candidates:
        blockers.append("no_changes")
    # 准备检查只解释当前交集，不发放可缓存授权；确认和 Worker 均须重新鉴权。
    if not full_scope(object_scope(context, "integration.confirm_import")):
        blockers.append("confirm_permission_missing")
    if any(not write_allowed(context, i) for i in candidates):
        blockers.append("domain_permission_missing")
    enabled = settings.FEISHU_DIRECTORY_IMPORT_ENABLED
    return dict(
        batch_id=batch.pk,
        version=batch.version,
        preview_digest=batch.preview_digest,
        preparation_passed=not blockers,
        execution_enabled=enabled,
        can_confirm=enabled and not blockers,
        blocked_reasons=blockers if enabled else [*blockers, "import_disabled"],
    )
