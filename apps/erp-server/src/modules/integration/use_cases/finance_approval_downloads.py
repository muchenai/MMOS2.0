"""Reauthorize every download and re-fetch the source; signed URLs stay server-side."""

import io
import json
import re
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.finance_approval_attachments import attachment_reference, download_attachment_bytes
from ..feishu.finance_approval_client import FeishuFinanceApprovalClient
from .finance_approval_access import actor_for_finance, finance_record_rows, valid_record_source
from .finance_approval_content import fetched_content_known
from .finance_approval_projection import require_original
from .finance_approval_source import _attachment_controls, _unique

_SAFE_DOWNLOAD_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".xlsx",
    ".xls",
    ".csv",
    ".doc",
    ".docx",
    ".txt",
    ".zip",
}


def _safe_download_filename(saved, record_id: int, attachment_index: int) -> str:
    fallback = f"approval-{record_id}-attachment-{attachment_index + 1}.bin"
    raw = str(saved.get("name") or "") if isinstance(saved, dict) else ""
    base = re.split(r"[/\\]", raw)[-1]
    cleaned = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "", base).strip(" .")
    if not cleaned:
        return fallback
    path = Path(cleaned)
    suffix = path.suffix.lower()
    if suffix not in _SAFE_DOWNLOAD_EXTENSIONS or not path.stem.strip(" ."):
        return fallback
    stem = path.stem.strip(" .")[: 180 - len(suffix)]
    return f"{stem}{suffix}" if stem else fallback


@sensitive_variables()
def finance_approval_attachment(actor, record_id, attachment_index, *, module=False):
    from modules.iam.services import (
        part_time_settlement_actor,
        part_time_settlement_all_allowed,
    )

    from .finance_approval_access import (
        part_time_settlement_records,
    )

    module_read = module and part_time_settlement_all_allowed(actor)

    def authorize(actor):
        if module:
            if module_read:
                actor = part_time_settlement_actor(
                    actor, capability="view_part_time_settlements_all"
                )
                return actor, get_object_or_404(part_time_settlement_records(actor), pk=record_id)
            actor = part_time_settlement_actor(actor)
            row = get_object_or_404(part_time_settlement_records(actor), pk=record_id)
            require_original(actor, row)
            return actor, row
        actor = actor_for_finance(actor)
        row = get_object_or_404(finance_record_rows(actor), pk=record_id)
        require_original(actor, row)
        return actor, row

    actor, row = authorize(actor)
    if attachment_index < 0 or attachment_index >= len(row.attachments):
        raise HttpError(404, "附件不存在")
    saved = row.attachments[attachment_index]
    if not isinstance(saved, dict) or saved.get("status") != "CONTROLLED":
        raise HttpError(409, "该飞书附件暂不支持在系统内下载")
    if not valid_record_source(row, row.config):
        raise HttpError(409, "飞书审批读取配置已停用或变更，暂不可下载")
    if row.approval_type == "PROJECT_PAYMENT" and row.approved_generation:
        from ..services import part_time_source_snapshot, read_part_time_attachment

        frozen = part_time_source_snapshot(row.pk, generation=row.approved_generation)
        manifest = frozen["attachments"]
        if attachment_index < len(manifest):
            try:
                data = read_part_time_attachment(
                    row.pk,
                    manifest[attachment_index]["occurrence_key"],
                    generation=row.approved_generation,
                )
            except Exception:
                raise HttpError(409, "原文件尚未归档") from None
            actor, current = authorize(actor)
            if current.approved_generation != row.approved_generation or not valid_record_source(
                current, current.config
            ):
                raise HttpError(409, "权限或审批内容已变化，请刷新后重试")
            response = FileResponse(
                io.BytesIO(data),
                as_attachment=True,
                filename=_safe_download_filename(saved, row.pk, attachment_index),
                content_type="application/octet-stream",
            )
            response["Cache-Control"] = "no-store, private"
            response["X-Content-Type-Options"] = "nosniff"
            return response
    if module_read:
        raise HttpError(409, "原文件尚未归档")
    version = row.version
    try:
        source = FeishuFinanceApprovalClient(
            definitions=settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
        ).fetch_instance(row.approval_type, row.source_instance_code)
        if not fetched_content_known(row, source):
            raise PermissionDenied
        controls = json.loads(source.form_json, object_pairs_hook=_unique)
        matches = []
        for control in _attachment_controls(controls):
            if control.get("id") == saved.get("source_field_id") and isinstance(
                control.get("value"), list
            ):
                for value in control["value"]:
                    if attachment_reference(value) == saved.get("source_reference"):
                        matches.append(value)
        if len(matches) != 1:
            raise HttpError(409, "飞书审批单中的附件已变化，请重新读取审批后再下载")
        data = download_attachment_bytes(matches[0])
    except FinanceApprovalSourceError as error:
        messages = {
            "finance_approval_attachment_expired": "飞书附件已过期或无权访问，请重新读取后重试",
            "finance_approval_attachment_too_large": "附件超过20MB，请在飞书中查看",
        }
        raise HttpError(409, messages.get(error.code, "飞书附件暂不可下载，请稍后重试")) from None
    # Revocation or record changes during a slow source request must not disclose bytes.
    actor = actor_for_finance(actor)
    current = get_object_or_404(finance_record_rows(actor), pk=record_id)
    require_original(actor, current)
    if current.version != version or not valid_record_source(current, current.config):
        raise HttpError(409, "权限或审批内容已变化，请刷新后重试")
    response = FileResponse(
        io.BytesIO(data),
        as_attachment=True,
        filename=_safe_download_filename(saved, row.pk, attachment_index),
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response
