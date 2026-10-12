"""结构锁内校验预览证据；不接受客户端自报快照，不产生业务写入。"""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from .directory_fingerprint import digest, preview_digest
from .directory_snapshot import _current
from .sync_access import full_scope, object_scope, structured_batches, sync_context
from .sync_state import _require_version


def checked_preview(actor, batch_id, data):
    # 本批只支持完整审阅交集；局部范围可读/维护映射，但不得审阅未知目标。
    context = sync_context(actor, "integration.manage_mapping")
    for code in (
        "integration.manage_mapping",
        "integration.view_sync",
        "hr.view_people",
        "organization.view_departments",
    ):
        if not full_scope(object_scope(context, code)):
            raise PermissionDenied
    if context["scopes"]["organization.view_positions"] != "all":
        raise PermissionDenied
    batch = get_object_or_404(
        structured_batches().select_for_update(of=("self",)), pk=batch_id, direction="INBOUND"
    )
    _require_version(batch, data["expected_version"])
    if batch.status != "PREVIEW" or not batch.request_key:
        raise HttpError(409, "批次不是可决策的新协议预览")
    if batch.preview_digest != data["preview_digest"]:
        raise HttpError(409, "预览摘要已变化，请重新读取")
    config = _current(batch)
    items = list(
        batch.sync_items.select_for_update(of=("self",))
        .select_related("person", "organization", "position")
        .order_by("pk")
    )
    proof = batch.details.get("scope_proof", {})
    if (
        proof.get("complete") is not True
        or any(digest(i.after_snapshot) != i.payload_digest for i in items)
        or preview_digest(batch, items, config) != batch.preview_digest
    ):
        raise HttpError(409, "预览证据已变化，请重新生成预览")
    return batch, items, context
