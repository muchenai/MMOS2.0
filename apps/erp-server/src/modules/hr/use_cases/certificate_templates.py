"""MMOS 2.18.0 闭环 D：预盖章公司底板与证明模板不可变版本库核心用例。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from contextlib import suppress
from typing import Any
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.http import FileResponse
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration.services import STORAGE_IO_ERRORS
from modules.organization.models import Organization

from ..models import (
    CertificateBaseplate,
    CertificateDispatchBatch,
    CertificateRecord,
    CertificateTemplate,
    CertificateTemplateVersion,
)
from .contract_docx_render import (
    MAX_BASEPLATE_PIXELS,
    MAX_DOCX_UPLOAD_BYTES,
    ContractRenderError,
    build_certificate_mock_context,
    compose_certificate_pdf_with_baseplate,
    convert_docx_to_pdf,
    inspect_certificate_docx,
    list_certificate_variables_payload,
    render_docx_bytes,
    render_preview_pdf_cached,
)
from .onboarding_access import permits_contract_template_action

logger = logging.getLogger("modules.hr.certificate_templates")

_CODE_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
_CERT_TPL_PATH_RE = re.compile(
    r"^hr/certificate-templates/[A-Za-z0-9_-]+/v\d*_[0-9a-f]+_[0-9a-f]+\.docx$"
)
_CERT_BASEPLATE_PATH_RE = re.compile(r"^hr/certificate-baseplates/\d+/[A-Za-z0-9_-]+\.(?:png|pdf)$")
MAX_BASEPLATE_BYTES = 10 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PDF_MAGIC = b"%PDF"


def _all_active_company_names() -> list[str]:
    return list(
        Organization.objects.filter(organization_type="COMPANY", status="ACTIVE").values_list(
            "organization_name", flat=True
        )
    )


DEFAULT_CERTIFICATE_TYPES: tuple[str, ...] = (
    "全职离职证明",
    "在职证明",
    "薪资证明",
    "实习证明",
    "线上单位接收函",
    "线下单位接收函",
)


def _require_view_cert_templates(actor) -> None:
    if not permits_contract_template_action(actor, "hr.view_certificate_templates"):
        raise PermissionDenied


def _require_manage_cert_templates(actor) -> None:
    if not permits_contract_template_action(actor, "hr.manage_certificate_templates"):
        raise PermissionDenied


def _require_cert_template_options_access(actor) -> None:
    if permits_contract_template_action(actor, "hr.issue_certificates"):
        return
    if permits_contract_template_action(actor, "hr.view_certificate_templates"):
        return
    raise PermissionDenied


def _parse_mappings_json(raw: str | list | None) -> list[dict[str, Any]]:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, dict)]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise HttpError(422, "字段映射配置 JSON 格式无效") from exc
        if not isinstance(parsed, list):
            raise HttpError(422, "字段映射配置必须为数组")
        return [dict(item) for item in parsed if isinstance(item, dict)]
    raise HttpError(422, "字段映射配置格式无效")


def _read_bounded_bytes(uploaded_file, *, max_bytes: int, label: str) -> bytes:
    if uploaded_file is None:
        raise HttpError(422, f"请上传{label}")
    raw = uploaded_file.read(max_bytes + 1)
    if not raw:
        raise HttpError(422, f"上传的{label}为空")
    if len(raw) > max_bytes:
        raise HttpError(422, f"{label}大小不能超过 10MB")
    return bytes(raw)


def _serialize_baseplate(bp: CertificateBaseplate, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": bp.pk,
        "code": bp.code,
        "name": bp.name,
        "company_id": bp.company_id,
        "company_name": bp.company.organization_name if bp.company_id else "",
        "file_name": bp.file_name,
        "file_sha256": bp.file_sha256,
        "file_type": bp.file_type,
        "status": bp.status,
        "approved_by_name": names.get(bp.approved_by_id, "—") if bp.approved_by_id else "—",
        "approved_at": bp.approved_at,
        "created_by_name": names.get(bp.created_by_id, "—") if bp.created_by_id else "—",
        "created_at": bp.created_at,
        "updated_at": bp.updated_at,
    }


def _serialize_version(
    version: CertificateTemplateVersion,
    names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": version.pk,
        "template_id": version.template_id,
        "version_no": version.version_no,
        "baseplate_id": version.baseplate_id,
        "baseplate_name": version.baseplate.name if version.baseplate_id else "",
        "file_name": version.file_name,
        "file_sha256": version.file_sha256,
        "declared_variables": list(version.declared_variables or []),
        "field_mappings": list(version.field_mappings or []),
        "inspection_ok": bool(version.inspection_ok),
        "inspection_errors": list(version.inspection_errors or []),
        "inspection_warnings": list(version.inspection_warnings or []),
        "change_note": version.change_note or "",
        "created_by_name": names.get(version.created_by_id, "—") if version.created_by_id else "—",
        "created_at": version.created_at,
    }


def _serialize_template(
    tpl: CertificateTemplate,
    *,
    names: dict[int, str],
    version_count: int = 0,
    can_delete: bool = False,
) -> dict[str, Any]:
    return {
        "id": tpl.pk,
        "code": tpl.code,
        "name": tpl.name,
        "company_id": tpl.company_id,
        "company_name": tpl.company.organization_name if tpl.company_id else "",
        "certificate_type": tpl.certificate_type,
        "baseplate_id": tpl.baseplate_id,
        "baseplate_name": tpl.baseplate.name if tpl.baseplate_id else "",
        "baseplate_status": tpl.baseplate.status if tpl.baseplate_id else "",
        "status": tpl.status,
        "current_version_id": tpl.current_version_id,
        "current_version_no": (tpl.current_version.version_no if tpl.current_version_id else None),
        "allow_manual_select": bool(tpl.allow_manual_select),
        "version_count": version_count,
        "can_delete": bool(can_delete),
        "updated_by_name": (
            names.get(tpl.updated_by_id or tpl.created_by_id, "—")
            if (tpl.updated_by_id or tpl.created_by_id)
            else "—"
        ),
        "created_at": tpl.created_at,
        "updated_at": tpl.updated_at,
    }


def _certificate_template_blocked_delete_ids(templates: list[CertificateTemplate]) -> set[int]:
    """Return template IDs blocked from delete (non-DRAFT, historical, or referenced)."""
    blocked: set[int] = set()
    draft_ids: list[int] = []
    for tpl in templates:
        if tpl.status != CertificateTemplate.Status.DRAFT:
            blocked.add(tpl.pk)
        else:
            draft_ids.append(tpl.pk)
    if not draft_ids:
        return blocked

    blocked.update(
        CertificateDispatchBatch.objects.filter(template_id__in=draft_ids).values_list(
            "template_id", flat=True
        )
    )
    version_rows = list(
        CertificateTemplateVersion.objects.filter(template_id__in=draft_ids).values_list(
            "pk", "template_id"
        )
    )
    if version_rows:
        ver_to_tpl = {vid: tid for vid, tid in version_rows}
        ver_ids = list(ver_to_tpl.keys())
        for vid in CertificateDispatchBatch.objects.filter(
            template_version_id__in=ver_ids
        ).values_list("template_version_id", flat=True):
            if vid in ver_to_tpl:
                blocked.add(ver_to_tpl[vid])
        for vid in CertificateRecord.objects.filter(template_version_id__in=ver_ids).values_list(
            "template_version_id", flat=True
        ):
            if vid in ver_to_tpl:
                blocked.add(ver_to_tpl[vid])

    historical_ids = audit_services.objects_with_business_actions(
        object_type="certificate_template",
        object_ids=[str(tid) for tid in draft_ids],
        actions=("certificate_template.published", "certificate_template.disabled"),
    )
    for raw_id in historical_ids:
        with suppress(ValueError, TypeError):
            blocked.add(int(raw_id))
    return blocked


# ---------------------------------------------------------------------------
# 1. 预盖章公司底板管理（严禁向普通员工提供空白底板下载）
# ---------------------------------------------------------------------------


def list_certificate_baseplates(
    actor,
    *,
    company_id: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    _require_view_cert_templates(actor)
    qs = CertificateBaseplate.objects.select_related("company").order_by("company_id", "-id")
    if company_id is not None:
        qs = qs.filter(company_id=company_id)
    if status:
        qs = qs.filter(status=status.strip().upper())
    rows = list(qs)
    uids = {r.approved_by_id for r in rows if r.approved_by_id} | {
        r.created_by_id for r in rows if r.created_by_id
    }
    names = iam.user_display_names(uids)
    companies = list(
        Organization.objects.filter(organization_type="COMPANY", status="ACTIVE")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    )
    return {
        "total": len(rows),
        "items": [_serialize_baseplate(r, names) for r in rows],
        "company_options": [
            {
                "id": c["organization_id"],
                "name": c["organization_name"],
                "code": c["organization_code"] or "",
            }
            for c in companies
        ],
    }


def _generate_unique_cert_code(prefix: str, model_cls, **scope_filters) -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    for _ in range(10):
        candidate = f"{prefix}_{today}_{secrets.token_hex(4)}"
        if not model_cls.objects.filter(code=candidate, **scope_filters).exists():
            return candidate
    return f"{prefix}_{today}_{secrets.token_hex(8)}"


def create_certificate_baseplate(
    actor,
    *,
    company_id: int,
    code: str = "",
    name: str,
    uploaded_file,
    approve_immediately: bool = False,
) -> dict[str, Any]:
    """上传预盖章公司底板（PDF / PNG）；严格遵守铁律 1 在事务外写入 TOS。"""

    _require_manage_cert_templates(actor)
    clean_code = (code or "").strip()
    clean_name = (name or "").strip()
    if not clean_code:
        clean_code = _generate_unique_cert_code("bp", CertificateBaseplate, company_id=company_id)
    elif not _CODE_RE.match(clean_code):
        raise HttpError(422, "底板编码仅支持 2-64 位字母、数字、下划线或连字符")
    if not clean_name:
        raise HttpError(422, "请填写预盖章底板名称")
    company = Organization.objects.filter(
        pk=company_id, organization_type="COMPANY", status="ACTIVE"
    ).first()
    if company is None:
        raise HttpError(422, "所属签约主体公司不存在或未启用")

    raw_bytes = _read_bounded_bytes(
        uploaded_file, max_bytes=MAX_BASEPLATE_BYTES, label="预盖章底板"
    )
    file_name = (getattr(uploaded_file, "name", "") or "baseplate.pdf").strip()[:255]
    lower_name = file_name.lower()
    if lower_name.endswith(".pdf") and raw_bytes.startswith(PDF_MAGIC):
        import io as _io

        from pypdf import PdfReader

        try:
            reader = PdfReader(_io.BytesIO(raw_bytes))
            if reader.is_encrypted:
                raise HttpError(422, "PDF 预盖章底板已加密，请上传未加密的 PDF 文件")
            if len(reader.pages) < 1:
                raise HttpError(422, "PDF 预盖章底板页数为 0，请上传有效底板")
        except HttpError:
            raise
        except Exception:
            raise HttpError(422, "PDF 预盖章底板文件已损坏或无法解析") from None
        file_type = CertificateBaseplate.FileType.PDF
    elif lower_name.endswith(".png") and raw_bytes.startswith(PNG_MAGIC):
        import io as _io

        from PIL import Image

        try:
            with Image.open(_io.BytesIO(raw_bytes)) as img:
                img.verify()
            with Image.open(_io.BytesIO(raw_bytes)) as img2:
                if img2.width <= 0 or img2.height <= 0:
                    raise HttpError(422, "PNG 预盖章底板尺寸非法")
                if img2.width * img2.height > MAX_BASEPLATE_PIXELS:
                    raise HttpError(
                        422, "PNG 预盖章底板像素过大（上限 4000 万像素），请压缩后再上传"
                    )
        except HttpError:
            raise
        except Exception:
            raise HttpError(422, "PNG 预盖章底板文件已损坏或无法解析") from None
        file_type = CertificateBaseplate.FileType.PNG
    else:
        raise HttpError(422, "预盖章底板仅支持有效的 PDF 或 PNG 文件")

    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    target_path = (
        f"hr/certificate-baseplates/{company.pk}/{uuid4().hex}_{file_sha256[:16]}.{file_type}"
    )
    saved_path = default_storage.save(target_path, ContentFile(raw_bytes))

    now = timezone.now()
    try:
        with transaction.atomic():
            bp = CertificateBaseplate.objects.create(
                company=company,
                code=clean_code,
                name=clean_name[:128],
                file_path=saved_path,
                file_name=file_name,
                file_sha256=file_sha256,
                file_type=file_type,
                status=(
                    CertificateBaseplate.Status.APPROVED
                    if approve_immediately
                    else CertificateBaseplate.Status.DRAFT
                ),
                approved_by=actor if approve_immediately else None,
                approved_at=now if approve_immediately else None,
                created_by=actor,
                updated_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="certificate_baseplate.created",
                object_type="certificate_baseplate",
                object_id=str(bp.pk),
                after={
                    "code": bp.code,
                    "company_id": bp.company_id,
                    "file_type": bp.file_type,
                    "status": bp.status,
                },
            )
    except IntegrityError:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise HttpError(409, f"底板编码「{clean_code}」已存在") from None
    except Exception:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise

    bp = CertificateBaseplate.objects.select_related("company").get(pk=bp.pk)
    names = iam.user_display_names([getattr(actor, "pk", None)])
    return _serialize_baseplate(bp, names)


def update_certificate_baseplate_status(
    actor,
    baseplate_id: int,
    *,
    status: str,
    name: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    _require_manage_cert_templates(actor)
    target_status = str(status or "").strip().upper()
    if target_status not in CertificateBaseplate.Status.values:
        raise HttpError(422, "不支持的底板状态")

    with transaction.atomic():
        bp = (
            CertificateBaseplate.objects.select_for_update()
            .select_related("company")
            .filter(pk=baseplate_id)
            .first()
        )
        if bp is None:
            raise HttpError(404, "预盖章底板不存在")
        if target_status == CertificateBaseplate.Status.DRAFT and bp.status != target_status:
            raise HttpError(422, "已核准或已停用的底板不可退回草稿状态")
        if target_status == CertificateBaseplate.Status.DISABLED:
            in_use = CertificateTemplate.objects.filter(
                Q(baseplate_id=bp.pk) | Q(current_version__baseplate_id=bp.pk),
                status=CertificateTemplate.Status.PUBLISHED,
            ).exists()
            if in_use:
                raise HttpError(
                    409,
                    "该预盖章底板仍被已发布的证明模板绑定，请先切换模板底板或停用模板后再停用底板",
                )
        before_st = bp.status
        bp.status = target_status
        if name is not None and name.strip():
            bp.name = name.strip()[:128]
        if target_status == CertificateBaseplate.Status.APPROVED and bp.approved_at is None:
            bp.approved_by = actor
            bp.approved_at = timezone.now()
        bp.updated_by = actor
        bp.save()
        audit_services.record_business_operation(
            actor=actor,
            action="certificate_baseplate.status_updated",
            object_type="certificate_baseplate",
            object_id=str(bp.pk),
            before={"status": before_st},
            after={"status": bp.status, "company_id": bp.company_id},
            reason=(reason or "").strip()[:200],
        )

    names = iam.user_display_names([uid for uid in (bp.approved_by_id, bp.created_by_id) if uid])
    return _serialize_baseplate(bp, names)


# ---------------------------------------------------------------------------
# 2. 证明模板不可变版本库（三步建库：上传体检 -> 字段映射与底板 -> 试填发布）
# ---------------------------------------------------------------------------


def get_certificate_variables(actor) -> dict[str, Any]:
    _require_cert_template_options_access(actor)
    return {
        **list_certificate_variables_payload(),
        "default_certificate_types": list(DEFAULT_CERTIFICATE_TYPES),
    }


def list_certificate_templates(
    actor,
    *,
    company_id: int | None = None,
    certificate_type: str = "",
    status: str | None = None,
    keyword: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    _require_view_cert_templates(actor)
    qs = CertificateTemplate.objects.select_related(
        "company", "baseplate", "current_version"
    ).order_by("company_id", "certificate_type", "-id")
    if company_id is not None:
        qs = qs.filter(company_id=company_id)
    if certificate_type.strip():
        qs = qs.filter(certificate_type=certificate_type.strip())
    if status:
        qs = qs.filter(status=status.strip().upper())
    kw = keyword.strip()
    if kw:
        qs = qs.filter(
            Q(name__icontains=kw) | Q(code__icontains=kw) | Q(certificate_type__icontains=kw)
        )
    total = qs.count()
    rows = list(qs[offset : offset + limit])
    tpl_ids = [r.pk for r in rows]
    ver_counts = {}
    if tpl_ids:
        for tid in CertificateTemplateVersion.objects.filter(template_id__in=tpl_ids).values_list(
            "template_id", flat=True
        ):
            ver_counts[tid] = ver_counts.get(tid, 0) + 1
    uids = {
        r.updated_by_id or r.created_by_id for r in rows if (r.updated_by_id or r.created_by_id)
    }
    names = iam.user_display_names(uids)
    can_manage_cert_templates = permits_contract_template_action(
        actor, "hr.manage_certificate_templates"
    )
    blocked_delete_ids = (
        _certificate_template_blocked_delete_ids(rows) if can_manage_cert_templates else set()
    )
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [
            _serialize_template(
                r,
                names=names,
                version_count=ver_counts.get(r.pk, 0),
                can_delete=can_manage_cert_templates and r.pk not in blocked_delete_ids,
            )
            for r in rows
        ],
    }


def list_dispatchable_certificate_template_options(actor) -> dict[str, Any]:
    """仅供批量发证明选择：只返回已发布且绑定同公司已核准底板的证明模板。"""
    _require_cert_template_options_access(actor)
    rows = list(
        CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
        .filter(
            status=CertificateTemplate.Status.PUBLISHED,
            allow_manual_select=True,
            current_version__isnull=False,
            baseplate__isnull=False,
            baseplate__status=CertificateBaseplate.Status.APPROVED,
        )
        .order_by("company_id", "certificate_type", "name")
    )
    items = [
        {
            "id": r.pk,
            "code": r.code,
            "name": r.name,
            "company_id": r.company_id,
            "company_name": r.company.organization_name,
            "certificate_type": r.certificate_type,
            "baseplate_id": r.baseplate_id,
            "baseplate_name": r.baseplate.name if r.baseplate_id else "",
            "current_version_id": r.current_version_id,
            "current_version_no": r.current_version.version_no if r.current_version_id else None,
            "declared_variables": list(r.current_version.declared_variables or [])
            if r.current_version_id
            else [],
            "field_mappings": list(r.current_version.field_mappings or [])
            if r.current_version_id
            else [],
        }
        for r in rows
        if r.baseplate is not None and r.baseplate.company_id == r.company_id
    ]
    return {"total": len(items), "items": items}


def get_certificate_template_detail(actor, template_id: int) -> dict[str, Any]:
    _require_view_cert_templates(actor)
    tpl = (
        CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
        .filter(pk=template_id)
        .first()
    )
    if tpl is None:
        raise HttpError(404, "证明模板不存在")
    versions = list(
        CertificateTemplateVersion.objects.select_related("baseplate")
        .filter(template_id=tpl.pk)
        .order_by("-version_no")
    )
    uids = {tpl.created_by_id, tpl.updated_by_id} | {v.created_by_id for v in versions}
    names = iam.user_display_names({uid for uid in uids if uid})
    can_manage_cert_templates = permits_contract_template_action(
        actor, "hr.manage_certificate_templates"
    )
    blocked_delete_ids = (
        _certificate_template_blocked_delete_ids([tpl]) if can_manage_cert_templates else set()
    )
    return {
        "template": _serialize_template(
            tpl,
            names=names,
            version_count=len(versions),
            can_delete=can_manage_cert_templates and tpl.pk not in blocked_delete_ids,
        ),
        "versions": [_serialize_version(v, names) for v in versions],
    }


def _validate_baseplate_for_company(
    baseplate_id: int | None,
    company_id: int,
    *,
    require_approved: bool,
) -> CertificateBaseplate | None:
    if baseplate_id is None:
        if require_approved:
            raise HttpError(422, "发布证明模板前必须绑定同公司已核准的预盖章底板")
        return None
    bp = CertificateBaseplate.objects.filter(pk=baseplate_id).first()
    if bp is None:
        raise HttpError(422, "所选预盖章底板不存在")
    if bp.company_id != company_id:
        raise HttpError(422, "所选预盖章底板所属公司与证明模板签发公司不一致，禁止跨公司混用底板")
    if require_approved and bp.status != CertificateBaseplate.Status.APPROVED:
        raise HttpError(422, "所选预盖章底板尚未核准启用，无法发布证明模板")
    return bp


def _trial_render_certificate_version(
    source_bytes: bytes,
    *,
    company_name: str,
    baseplate: CertificateBaseplate,
    declared_variables: list[str],
    field_mappings: list[dict[str, Any]],
    converter=None,
) -> None:
    """发布前模拟试填 + 合成预盖章底板（在事务外执行，确认 0 异常）。"""
    context = build_certificate_mock_context(
        company_name=company_name,
        declared_variables=declared_variables,
        field_mappings=field_mappings,
    )
    if not _CERT_BASEPLATE_PATH_RE.fullmatch((baseplate.file_path or "").replace("\\", "/")):
        raise HttpError(422, "预盖章底板文件路径无效，请重新上传底板")
    try:
        with default_storage.open(baseplate.file_path, "rb") as fh:
            bp_bytes = fh.read()
        filled_docx = render_docx_bytes(source_bytes, context)
        content_pdf, _, _ = convert_docx_to_pdf(filled_docx, converter=converter)
        compose_certificate_pdf_with_baseplate(content_pdf, bp_bytes, baseplate.file_type)
    except ContractRenderError as exc:
        raise HttpError(422, f"发布前试渲染或底板合成失败：{exc.message}") from None
    except STORAGE_IO_ERRORS:
        raise HttpError(422, "无法读取预盖章底板文件，请重新上传底板") from None


def create_certificate_template(
    actor,
    *,
    code: str = "",
    name: str,
    company_id: int,
    certificate_type: str,
    uploaded_file,
    baseplate_id: int | None = None,
    field_mappings_raw: str | list | None = None,
    allow_manual_select: bool = True,
    change_note: str = "",
) -> dict[str, Any]:
    """新建证明模板并上传 v1 .docx（保存为 DRAFT，事务外写 TOS）。"""

    _require_manage_cert_templates(actor)
    clean_code = (code or "").strip()
    clean_name = (name or "").strip()
    clean_type = (certificate_type or "").strip()
    if not clean_code:
        clean_code = _generate_unique_cert_code("cert", CertificateTemplate)
    elif not _CODE_RE.match(clean_code):
        raise HttpError(422, "模板编码仅支持 2-64 位字母、数字、下划线或连字符")
    if not clean_name:
        raise HttpError(422, "请填写证明模板名称")
    if not clean_type:
        raise HttpError(422, "请填写证明类型")
    company = Organization.objects.filter(
        pk=company_id, organization_type="COMPANY", status="ACTIVE"
    ).first()
    if company is None:
        raise HttpError(422, "签发公司主体不存在或未启用")

    bp = _validate_baseplate_for_company(baseplate_id, company.pk, require_approved=False)
    raw_bytes = _read_bounded_bytes(
        uploaded_file, max_bytes=MAX_DOCX_UPLOAD_BYTES, label="证明 Word 模板"
    )
    file_name = (getattr(uploaded_file, "name", "") or "certificate.docx").strip()[:255]
    input_mappings = _parse_mappings_json(field_mappings_raw)

    try:
        inspection = inspect_certificate_docx(
            raw_bytes,
            file_name,
            expected_company_name=company.organization_name,
            other_company_names=_all_active_company_names(),
            field_mappings=input_mappings,
            strict_unmapped=False,
        )
    except ContractRenderError as exc:
        raise HttpError(422, f"{exc.message}（{exc.code}）") from None

    if not inspection.ok:
        raise HttpError(422, "；".join(inspection.errors))

    target_path = (
        f"hr/certificate-templates/{clean_code}/v1_{uuid4().hex}_{inspection.file_sha256[:16]}.docx"
    )
    saved_path = default_storage.save(target_path, ContentFile(raw_bytes))

    try:
        with transaction.atomic():
            tpl = CertificateTemplate.objects.create(
                code=clean_code,
                name=clean_name[:128],
                company=company,
                certificate_type=clean_type[:64],
                baseplate=bp,
                allow_manual_select=bool(allow_manual_select),
                status=CertificateTemplate.Status.DRAFT,
                created_by=actor,
                updated_by=actor,
            )
            ver = CertificateTemplateVersion.objects.create(
                template=tpl,
                version_no=1,
                baseplate=bp,
                source_file_path=saved_path,
                file_name=file_name,
                file_sha256=inspection.file_sha256,
                declared_variables=inspection.declared_variables,
                field_mappings=inspection.suggested_field_mappings,
                inspection_ok=True,
                inspection_errors=[],
                inspection_warnings=inspection.warnings,
                change_note=(change_note or "初始版本上传").strip()[:500],
                created_by=actor,
            )
            tpl.current_version = ver
            tpl.save(update_fields=["current_version", "updated_at"])
            audit_services.record_business_operation(
                actor=actor,
                action="certificate_template.created",
                object_type="certificate_template",
                object_id=str(tpl.pk),
                after={
                    "code": tpl.code,
                    "company_id": tpl.company_id,
                    "certificate_type": tpl.certificate_type,
                    "status": tpl.status,
                    "version_no": 1,
                },
            )
    except IntegrityError:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise HttpError(409, f"证明模板编码「{clean_code}」已存在") from None
    except Exception:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise

    return get_certificate_template_detail(actor, tpl.pk)


def upload_certificate_template_version(
    actor,
    template_id: int,
    *,
    uploaded_file,
    baseplate_id: int | None = None,
    field_mappings_raw: str | list | None = None,
    change_note: str = "",
    publish_immediately: bool = False,
    converter=None,
) -> dict[str, Any]:
    """上传新版不可变证明模板底稿；草稿不影响现用版，立即发布则切换当前版本。"""

    _require_manage_cert_templates(actor)
    tpl = (
        CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
        .filter(pk=template_id)
        .first()
    )
    if tpl is None:
        raise HttpError(404, "证明模板不存在")

    eff_bp_id = baseplate_id if baseplate_id is not None else tpl.baseplate_id
    bp = _validate_baseplate_for_company(
        eff_bp_id, tpl.company_id, require_approved=bool(publish_immediately)
    )
    raw_bytes = _read_bounded_bytes(
        uploaded_file, max_bytes=MAX_DOCX_UPLOAD_BYTES, label="证明 Word 模板"
    )
    file_name = (getattr(uploaded_file, "name", "") or "certificate.docx").strip()[:255]
    input_mappings = (
        _parse_mappings_json(field_mappings_raw)
        if field_mappings_raw not in (None, "")
        else (list(tpl.current_version.field_mappings or []) if tpl.current_version_id else [])
    )

    try:
        inspection = inspect_certificate_docx(
            raw_bytes,
            file_name,
            expected_company_name=tpl.company.organization_name,
            other_company_names=_all_active_company_names(),
            field_mappings=input_mappings,
            strict_unmapped=bool(publish_immediately),
        )
    except ContractRenderError as exc:
        raise HttpError(422, f"{exc.message}（{exc.code}）") from None
    if not inspection.ok:
        raise HttpError(422, "；".join(inspection.errors))

    if publish_immediately:
        assert bp is not None
        _trial_render_certificate_version(
            raw_bytes,
            company_name=tpl.company.organization_name,
            baseplate=bp,
            declared_variables=inspection.declared_variables,
            field_mappings=inspection.suggested_field_mappings,
            converter=converter,
        )

    target_path = (
        f"hr/certificate-templates/{tpl.code}/v_{uuid4().hex}_{inspection.file_sha256[:16]}.docx"
    )
    saved_path = default_storage.save(target_path, ContentFile(raw_bytes))

    try:
        with transaction.atomic():
            if publish_immediately:
                Organization.objects.select_for_update().filter(pk=tpl.company_id).first()
                if bp is not None:
                    bp_locked = (
                        CertificateBaseplate.objects.select_for_update()
                        .filter(
                            pk=bp.pk,
                            company_id=tpl.company_id,
                            status=CertificateBaseplate.Status.APPROVED,
                        )
                        .first()
                    )
                    if bp_locked is None:
                        raise HttpError(
                            409, "所选预盖章底板已被停用或状态变更，请重新选择同公司已核准底板"
                        )
            locked = (
                CertificateTemplate.objects.select_for_update()
                .select_related("company")
                .get(pk=template_id)
            )
            max_ver = (
                CertificateTemplateVersion.objects.filter(template_id=locked.pk).aggregate(
                    m=Max("version_no")
                )["m"]
                or 0
            )
            next_no = max_ver + 1
            new_ver = CertificateTemplateVersion.objects.create(
                template=locked,
                version_no=next_no,
                baseplate=bp,
                source_file_path=saved_path,
                file_name=file_name,
                file_sha256=inspection.file_sha256,
                declared_variables=inspection.declared_variables,
                field_mappings=inspection.suggested_field_mappings,
                inspection_ok=True,
                inspection_errors=[],
                inspection_warnings=inspection.warnings,
                change_note=(change_note or f"上传 v{next_no} 证明底稿").strip()[:500],
                created_by=actor,
            )
            if publish_immediately:
                # 同一 (company, certificate_type) 唯一启用版本：先停用同公司同类型其他已发布模板
                CertificateTemplate.objects.select_for_update().filter(
                    company_id=locked.company_id,
                    certificate_type=locked.certificate_type,
                    status=CertificateTemplate.Status.PUBLISHED,
                ).exclude(pk=locked.pk).update(
                    status=CertificateTemplate.Status.DISABLED,
                    updated_by=actor,
                    updated_at=timezone.now(),
                )
                locked.baseplate = bp
                locked.current_version = new_ver
                locked.status = CertificateTemplate.Status.PUBLISHED
                locked.updated_by = actor
                locked.save(
                    update_fields=[
                        "baseplate",
                        "current_version",
                        "status",
                        "updated_by",
                        "updated_at",
                    ]
                )
            elif (
                locked.status == CertificateTemplate.Status.DRAFT
                or locked.current_version_id is None
            ):
                locked.baseplate = bp
                locked.current_version = new_ver
                locked.updated_by = actor
                locked.save(
                    update_fields=["baseplate", "current_version", "updated_by", "updated_at"]
                )
            audit_services.record_business_operation(
                actor=actor,
                action=(
                    "certificate_template.published"
                    if publish_immediately
                    else "certificate_template.version_uploaded"
                ),
                object_type="certificate_template",
                object_id=str(locked.pk),
                after={
                    "code": locked.code,
                    "company_id": locked.company_id,
                    "certificate_type": locked.certificate_type,
                    "status": locked.status,
                    "version_no": next_no,
                    "baseplate_id": bp.pk if bp else None,
                },
            )
    except Exception:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise

    return get_certificate_template_detail(actor, template_id)


def update_certificate_template(
    actor,
    template_id: int,
    payload: dict[str, Any],
    *,
    converter=None,
) -> dict[str, Any]:
    """更新证明模板字段映射、底板、启用状态或切换发布版本（事务外读取底稿并试渲染）。"""

    _require_manage_cert_templates(actor)
    tpl = (
        CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
        .filter(pk=template_id)
        .first()
    )
    if tpl is None:
        raise HttpError(404, "证明模板不存在")

    target_status = payload.get("status") or tpl.status
    if target_status not in CertificateTemplate.Status.values:
        raise HttpError(422, "不支持的模板状态")
    if (
        tpl.status in {CertificateTemplate.Status.PUBLISHED, CertificateTemplate.Status.DISABLED}
        and target_status == CertificateTemplate.Status.DRAFT
    ):
        raise HttpError(422, "已发布或已停用的证明模板不可退回草稿状态")

    target_ver_id = (
        payload.get("current_version_id")
        or payload.get("activate_version_id")
        or tpl.current_version_id
    )
    target_ver = (
        CertificateTemplateVersion.objects.filter(pk=target_ver_id, template_id=tpl.pk).first()
        if target_ver_id
        else None
    )
    if target_ver is None:
        raise HttpError(422, "缺少可操作的证明模板版本，请先上传 Word 底稿")

    eff_bp_id = payload.get("baseplate_id", tpl.baseplate_id)
    will_publish = target_status == CertificateTemplate.Status.PUBLISHED
    bp = _validate_baseplate_for_company(eff_bp_id, tpl.company_id, require_approved=will_publish)

    explicit_mappings = "field_mappings" in payload and payload["field_mappings"] is not None
    if explicit_mappings:
        eff_mappings = [
            {**m, "confirmed": True} for m in _parse_mappings_json(payload["field_mappings"])
        ]
    else:
        eff_mappings = list(target_ver.field_mappings or [])

    # 事务外读取 Word 并重做校验与发布前试渲染
    try:
        with default_storage.open(target_ver.source_file_path, "rb") as fh:
            source_bytes = fh.read()
    except STORAGE_IO_ERRORS:
        raise HttpError(422, "无法读取证明模板 Word 底稿，请重新上传") from None

    try:
        inspection = inspect_certificate_docx(
            source_bytes,
            target_ver.file_name,
            expected_company_name=tpl.company.organization_name,
            other_company_names=_all_active_company_names(),
            field_mappings=eff_mappings,
            strict_unmapped=will_publish,
        )
    except ContractRenderError as exc:
        raise HttpError(422, f"{exc.message}（{exc.code}）") from None
    if not inspection.ok:
        raise HttpError(422, "；".join(inspection.errors))

    if will_publish:
        assert bp is not None
        _trial_render_certificate_version(
            source_bytes,
            company_name=tpl.company.organization_name,
            baseplate=bp,
            declared_variables=inspection.declared_variables,
            field_mappings=inspection.suggested_field_mappings,
            converter=converter,
        )

    with transaction.atomic():
        if will_publish:
            Organization.objects.select_for_update().filter(pk=tpl.company_id).first()
            if bp is not None:
                bp_locked = (
                    CertificateBaseplate.objects.select_for_update()
                    .filter(
                        pk=bp.pk,
                        company_id=tpl.company_id,
                        status=CertificateBaseplate.Status.APPROVED,
                    )
                    .first()
                )
                if bp_locked is None:
                    raise HttpError(
                        409, "所选预盖章底板已被停用或状态变更，请重新选择同公司已核准底板"
                    )
        locked = CertificateTemplate.objects.select_for_update().get(pk=template_id)
        if (
            locked.status
            in {CertificateTemplate.Status.PUBLISHED, CertificateTemplate.Status.DISABLED}
            and target_status == CertificateTemplate.Status.DRAFT
        ):
            raise HttpError(422, "已发布或已停用的证明模板不可退回草稿状态")

        if payload.get("name"):
            locked.name = str(payload["name"]).strip()[:128]
        if payload.get("certificate_type"):
            locked.certificate_type = str(payload["certificate_type"]).strip()[:64]
        if "allow_manual_select" in payload and payload["allow_manual_select"] is not None:
            locked.allow_manual_select = bool(payload["allow_manual_select"])

        mutating_version_config = explicit_mappings or (
            "baseplate_id" in payload and payload.get("baseplate_id") != target_ver.baseplate_id
        )
        is_disabling = target_status == CertificateTemplate.Status.DISABLED

        final_ver = target_ver
        if mutating_version_config and not is_disabling:
            ver_referenced = (
                locked.status == CertificateTemplate.Status.PUBLISHED
                or CertificateRecord.objects.filter(template_version_id=target_ver.pk).exists()
                or CertificateDispatchBatch.objects.filter(
                    template_version_id=target_ver.pk
                ).exists()
            )
            if ver_referenced:
                max_ver = (
                    CertificateTemplateVersion.objects.filter(template_id=locked.pk).aggregate(
                        m=Max("version_no")
                    )["m"]
                    or 0
                )
                final_ver = CertificateTemplateVersion.objects.create(
                    template=locked,
                    version_no=max_ver + 1,
                    baseplate=bp if bp is not None else target_ver.baseplate,
                    source_file_path=target_ver.source_file_path,
                    file_name=target_ver.file_name,
                    file_sha256=target_ver.file_sha256,
                    declared_variables=inspection.declared_variables,
                    field_mappings=inspection.suggested_field_mappings,
                    inspection_ok=True,
                    inspection_errors=[],
                    inspection_warnings=inspection.warnings,
                    change_note=(payload.get("change_note") or "调整字段映射或预盖章底板").strip()[
                        :500
                    ],
                    created_by=actor,
                )
            else:
                target_ver.field_mappings = inspection.suggested_field_mappings
                if bp is not None or "baseplate_id" in payload:
                    target_ver.baseplate = bp
                target_ver.inspection_ok = True
                target_ver.inspection_errors = []
                target_ver.inspection_warnings = inspection.warnings
                target_ver.save(
                    update_fields=[
                        "field_mappings",
                        "baseplate",
                        "inspection_ok",
                        "inspection_errors",
                        "inspection_warnings",
                    ]
                )

        if not is_disabling:
            locked.baseplate = bp
            locked.current_version = final_ver

        if will_publish:
            CertificateTemplate.objects.select_for_update().filter(
                company_id=locked.company_id,
                certificate_type=locked.certificate_type,
                status=CertificateTemplate.Status.PUBLISHED,
            ).exclude(pk=locked.pk).update(
                status=CertificateTemplate.Status.DISABLED,
                updated_by=actor,
                updated_at=timezone.now(),
            )
        locked.status = target_status
        locked.updated_by = actor
        locked.save()

        action_name = (
            "certificate_template.published"
            if target_status == CertificateTemplate.Status.PUBLISHED
            else (
                "certificate_template.disabled"
                if target_status == CertificateTemplate.Status.DISABLED
                else "certificate_template.updated"
            )
        )
        audit_services.record_business_operation(
            actor=actor,
            action=action_name,
            object_type="certificate_template",
            object_id=str(locked.pk),
            after={
                "code": locked.code,
                "company_id": locked.company_id,
                "certificate_type": locked.certificate_type,
                "status": locked.status,
                "version_no": final_ver.version_no,
                "baseplate_id": (locked.baseplate_id if is_disabling else (bp.pk if bp else None)),
            },
            reason=(payload.get("change_note") or "").strip()[:200],
        )

    return get_certificate_template_detail(actor, template_id)


def delete_certificate_template_draft(
    actor,
    template_id: int,
    *,
    reason: str,
) -> dict[str, Any]:
    """Delete a never-published, unreferenced DRAFT certificate template with audit."""
    _require_manage_cert_templates(actor)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "请填写删除原因")
    if len(clean_reason) > 500:
        raise HttpError(422, "删除原因不能超过 500 字")

    paths_to_cleanup: list[str] = []
    with transaction.atomic():
        locked = (
            CertificateTemplate.objects.select_for_update(of=("self",))
            .filter(pk=template_id)
            .first()
        )
        if locked is None:
            raise HttpError(404, "证明模板不存在")
        if locked.pk in _certificate_template_blocked_delete_ids([locked]):
            raise HttpError(409, "已发布或已被引用的模板禁止删除，请改用停用")

        version_paths = list(
            CertificateTemplateVersion.objects.filter(template_id=locked.pk).values_list(
                "source_file_path", flat=True
            )
        )
        tpl_id = locked.pk
        tpl_code = locked.code
        tpl_name = locked.name
        company_id = locked.company_id
        cert_type = locked.certificate_type

        if locked.current_version_id is not None:
            locked.current_version = None
            locked.save(update_fields=["current_version"])
        CertificateTemplateVersion.objects.filter(template_id=tpl_id).delete()
        locked.delete()

        candidate_paths = [p for p in version_paths if isinstance(p, str) and p.strip()]
        if candidate_paths:
            still_referenced = set(
                CertificateTemplateVersion.objects.filter(
                    source_file_path__in=candidate_paths
                ).values_list("source_file_path", flat=True)
            )
            paths_to_cleanup = [
                p for p in dict.fromkeys(candidate_paths) if p not in still_referenced
            ]

        audit_services.record_business_operation(
            actor=actor,
            action="certificate_template.deleted",
            object_type="certificate_template",
            object_id=str(tpl_id),
            before={
                "code": tpl_code,
                "name": tpl_name,
                "company_id": company_id,
                "certificate_type": cert_type,
                "status": CertificateTemplate.Status.DRAFT,
            },
            after={"deleted": True},
            reason=clean_reason,
        )

        if paths_to_cleanup:
            unique_paths = list(paths_to_cleanup)

            def _cleanup_storage_paths() -> None:
                for path in unique_paths:
                    with suppress(*STORAGE_IO_ERRORS):
                        default_storage.delete(path)

            transaction.on_commit(_cleanup_storage_paths)

    return {
        "deleted": True,
        "template_id": tpl_id,
        "code": tpl_code,
        "name": tpl_name,
    }


def preview_certificate_template_version_pdf(
    actor,
    template_id: int,
    version_id: int,
    *,
    field_overrides: dict[str, Any] | None = None,
    converter=None,
) -> tuple[bytes, int, str]:
    """证明模板试填预览 PDF（2 路并发限流；若已绑定底板则自动叠加预盖章底板；绝不触发飞书推送）。"""

    _require_view_cert_templates(actor)
    ver = (
        CertificateTemplateVersion.objects.select_related(
            "template", "template__company", "baseplate", "template__baseplate"
        )
        .filter(pk=version_id, template_id=template_id)
        .first()
    )
    if ver is None:
        raise HttpError(404, "证明模板版本不存在")
    if not _CERT_TPL_PATH_RE.fullmatch((ver.source_file_path or "").replace("\\", "/")):
        raise HttpError(404, "证明模板底稿路径无效")

    bp = ver.baseplate or ver.template.baseplate
    if bp is not None and (
        bp.status != CertificateBaseplate.Status.APPROVED
        or bp.company_id != ver.template.company_id
    ):
        raise HttpError(422, "预盖章底板未核准或与模板公司不一致，无法生成成品预览")
    try:
        with default_storage.open(ver.source_file_path, "rb") as fh:
            source_bytes = fh.read()
    except STORAGE_IO_ERRORS:
        raise HttpError(404, "证明模板 Word 底稿暂不可用") from None

    context = build_certificate_mock_context(
        company_name=ver.template.company.organization_name,
        declared_variables=list(ver.declared_variables or []),
        field_mappings=list(ver.field_mappings or []),
        overrides=field_overrides,
    )
    try:
        content_pdf, page_count, _, _ = render_preview_pdf_cached(
            source_bytes=source_bytes,
            context=context,
            converter=converter,
        )
        if bp is not None:
            if not _CERT_BASEPLATE_PATH_RE.fullmatch((bp.file_path or "").replace("\\", "/")):
                raise HttpError(422, "预盖章底板文件路径无效")
            with default_storage.open(bp.file_path, "rb") as fh:
                bp_bytes = fh.read()
            merged_pdf, merged_pages = compose_certificate_pdf_with_baseplate(
                content_pdf, bp_bytes, bp.file_type
            )
            return merged_pdf, merged_pages, ("VERSION" if ver.baseplate_id else "TEMPLATE")
        return content_pdf, page_count, "NONE"
    except ContractRenderError as exc:
        status_code = 503 if exc.code == "PREVIEW_BUSY" else 422
        raise HttpError(status_code, exc.message) from None
    except STORAGE_IO_ERRORS:
        raise HttpError(422, "无法读取预盖章底板文件") from None


def download_certificate_template_version(actor, template_id: int, version_id: int) -> FileResponse:
    _require_view_cert_templates(actor)
    ver = (
        CertificateTemplateVersion.objects.select_related("template")
        .filter(pk=version_id, template_id=template_id)
        .first()
    )
    if ver is None:
        raise HttpError(404, "证明模板版本不存在")
    if not _CERT_TPL_PATH_RE.fullmatch((ver.source_file_path or "").replace("\\", "/")):
        raise HttpError(404, "证明模板底稿路径无效")
    try:
        stream = default_storage.open(ver.source_file_path, "rb")
    except STORAGE_IO_ERRORS:
        raise HttpError(404, "证明模板底稿暂不可用") from None
    response = FileResponse(
        stream,
        as_attachment=True,
        filename=ver.file_name or f"{ver.template.code}_v{ver.version_no}.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
