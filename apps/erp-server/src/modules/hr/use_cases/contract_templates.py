"""MMOS 2.18.0 合同模板不可变版本库核心用例。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from contextlib import suppress
from typing import Any

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration import services as integration_services

from ..models import (
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractDispatchRule,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentContract,
    Person,
)
from .contract_docx_render import (
    DEFAULT_CROSS_PAGE_SEAL_CONFIG,
    DEFAULT_TERM_CONFIG,
    MAX_DOCX_UPLOAD_BYTES,
    ContractRenderError,
    build_mock_render_context,
    convert_docx_to_pdf,
    format_cn_date,
    inspect_contract_docx,
    list_contract_variables_payload,
    normalize_sign_anchors,
    render_docx_bytes,
    render_preview_pdf_cached,
)
from .employment_types import scheduling_employment_category
from .onboarding_access import permits_contract_template_action

logger = logging.getLogger("modules.hr.contract_templates")

_CODE_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
_DEFAULT_CONTRACT_TYPES = (
    "劳动合同",
    "实习生协议",
    "兼职劳务合同",
    "劳务协议",
    "补充协议",
    "协商解除协议",
    "社保专项确认书",
)


def _require_view_templates(actor) -> None:
    if not permits_contract_template_action(actor, "hr.view_contract_templates"):
        raise PermissionDenied


def _require_manage_templates(actor) -> None:
    if not permits_contract_template_action(actor, "hr.manage_contract_templates"):
        raise PermissionDenied


def _parse_json_field(raw: str | dict | list | None, *, expected: type, label: str):
    if raw is None or raw == "":
        return {} if expected is dict else []
    if isinstance(raw, expected):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise HttpError(422, f"{label} JSON 格式无效") from exc
        if not isinstance(parsed, expected):
            raise HttpError(422, f"{label} 结构类型无效")
        return parsed
    raise HttpError(422, f"{label} 结构类型无效")


def _normalize_cross_page_seal_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = dict(DEFAULT_CROSS_PAGE_SEAL_CONFIG)
    if isinstance(raw, dict):
        if "position_y_ratio" in raw:
            try:
                ratio = float(raw["position_y_ratio"])
            except (TypeError, ValueError) as exc:
                raise HttpError(422, "骑缝章纵坐标比例必须为 0.1 至 0.9 之间的数值") from exc
            if not (0.05 <= ratio <= 0.95):
                raise HttpError(422, "骑缝章纵坐标比例必须在 0.05 至 0.95 之间")
            cfg["position_y_ratio"] = round(ratio, 4)
        if "page_range" in raw and isinstance(raw["page_range"], str) and raw["page_range"].strip():
            cfg["page_range"] = raw["page_range"].strip()
    return cfg


def _normalize_term_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = dict(DEFAULT_TERM_CONFIG)
    if isinstance(raw, dict):
        term_type = str(raw.get("term_type") or cfg["term_type"]).strip()
        if term_type not in {"fixed", "open_ended"}:
            raise HttpError(422, "默认期限类型仅支持 fixed（固定期限）或 open_ended（无固定期限）")
        cfg["term_type"] = term_type
        if term_type == "open_ended":
            cfg["contract_years"] = None
        elif "contract_years" in raw:
            val = raw["contract_years"]
            if val is None or val == "":
                cfg["contract_years"] = None
            else:
                try:
                    years = float(val)
                except (TypeError, ValueError) as exc:
                    raise HttpError(422, "默认合同年限必须为有效正数") from exc
                if years <= 0 or years > 50:
                    raise HttpError(422, "默认合同年限必须在 0 到 50 年之间")
                cfg["contract_years"] = int(years) if years.is_integer() else round(years, 1)
        if "probation_months" in raw:
            p_val = raw["probation_months"]
            if p_val is None or p_val == "" or p_val == "/":
                cfg["probation_months"] = 0
            else:
                try:
                    months = int(p_val)
                except (TypeError, ValueError) as exc:
                    raise HttpError(422, "默认试用期月数必须为 0 到 6 之间的整数") from exc
                if months < 0 or months > 6:
                    raise HttpError(422, "默认试用期月数必须在 0 到 6 个月之间")
                cfg["probation_months"] = months
    return cfg


def _serialize_version(
    version: ContractTemplateVersion,
    names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": version.pk,
        "template_id": version.template_id,
        "version_no": version.version_no,
        "source_file_path": version.source_file_path,
        "file_name": version.file_name,
        "file_sha256": version.file_sha256,
        "declared_variables": list(version.declared_variables or []),
        "field_mappings": list(version.field_mappings or []),
        "detected_anchors": dict(version.detected_anchors or {}),
        "sign_anchors_snapshot": dict(version.sign_anchors_snapshot or {}),
        "enable_cross_page_seal_snapshot": bool(version.enable_cross_page_seal_snapshot),
        "cross_page_seal_config_snapshot": dict(version.cross_page_seal_config_snapshot or {}),
        "default_term_config_snapshot": dict(version.default_term_config_snapshot or {}),
        "inspection_ok": bool(version.inspection_ok),
        "inspection_errors": list(version.inspection_errors or []),
        "change_note": version.change_note or "",
        "created_by_id": version.created_by_id,
        "created_by_name": names.get(version.created_by_id, "—") if version.created_by_id else "—",
        "created_at": version.created_at,
    }


def _serialize_template(
    template: ContractTemplate,
    *,
    names: dict[int, str],
    active_rule_count: int = 0,
    total_rule_count: int = 0,
    version_count: int = 0,
    can_delete: bool = False,
) -> dict[str, Any]:
    return {
        "id": template.pk,
        "code": template.code,
        "name": template.name,
        "contract_type": template.contract_type,
        "status": template.status,
        "current_version_id": template.current_version_id,
        "current_version_no": (
            template.current_version.version_no if template.current_version_id else None
        ),
        "signing_order": template.signing_order,
        "enable_cross_page_seal": bool(template.enable_cross_page_seal),
        "cross_page_seal_config": dict(
            template.cross_page_seal_config or DEFAULT_CROSS_PAGE_SEAL_CONFIG
        ),
        "sign_anchors": normalize_sign_anchors(template.sign_anchors),
        "default_term_config": dict(template.default_term_config or DEFAULT_TERM_CONFIG),
        "allow_manual_select": bool(template.allow_manual_select),
        "active_rule_count": active_rule_count,
        "total_rule_count": total_rule_count,
        "version_count": version_count,
        "can_delete": bool(can_delete),
        "updated_by_name": (
            names.get(template.updated_by_id or template.created_by_id, "—")
            if (template.updated_by_id or template.created_by_id)
            else "—"
        ),
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def _contract_template_blocked_delete_ids(templates: list[ContractTemplate]) -> set[int]:
    """Return template IDs blocked from delete (non-DRAFT, historical, or referenced)."""
    blocked: set[int] = set()
    draft_ids: list[int] = []
    for tpl in templates:
        if tpl.status != ContractTemplate.Status.DRAFT:
            blocked.add(tpl.pk)
        else:
            draft_ids.append(tpl.pk)
    if not draft_ids:
        return blocked

    blocked.update(
        ContractDispatchRule.objects.filter(template_id__in=draft_ids).values_list(
            "template_id", flat=True
        )
    )
    blocked.update(
        ContractDispatchBatch.objects.filter(default_template_id__in=draft_ids).values_list(
            "default_template_id", flat=True
        )
    )
    version_rows = list(
        ContractTemplateVersion.objects.filter(template_id__in=draft_ids).values_list(
            "pk", "template_id"
        )
    )
    if version_rows:
        ver_to_tpl = {vid: tid for vid, tid in version_rows}
        ver_ids = list(ver_to_tpl.keys())
        for vid in EmploymentContract.objects.filter(template_version_id__in=ver_ids).values_list(
            "template_version_id", flat=True
        ):
            if vid in ver_to_tpl:
                blocked.add(ver_to_tpl[vid])
        for vid in ContractDispatchBatchItem.objects.filter(
            template_version_id__in=ver_ids
        ).values_list("template_version_id", flat=True):
            if vid in ver_to_tpl:
                blocked.add(ver_to_tpl[vid])

    historical_ids = audit_services.objects_with_business_actions(
        object_type="contract_template",
        object_ids=[str(tid) for tid in draft_ids],
        actions=("contract_template.published", "contract_template.disabled"),
    )
    for raw_id in historical_ids:
        with suppress(ValueError, TypeError):
            blocked.add(int(raw_id))
    return blocked


def _storage_path_for_version(template_id: int, version_no: int, file_sha256: str) -> str:
    return f"hr/contract-templates/{template_id}/v{version_no}/{file_sha256[:16]}.docx"


def _save_version_file(storage_path: str, raw_bytes: bytes) -> str:
    if default_storage.exists(storage_path):
        # 不可变存储红线：同一路径禁止覆盖；如果内容已存在且完全一致则直接复用，否则加随机后缀防覆盖
        with default_storage.open(storage_path, "rb") as fp:
            existing_sha = hashlib.sha256(fp.read()).hexdigest()
        if existing_sha == hashlib.sha256(raw_bytes).hexdigest():
            return storage_path
        raise HttpError(409, "模板版本文件已存在且内容不一致，禁止覆盖不可变版本文件")
    return default_storage.save(storage_path, ContentFile(raw_bytes))


def _read_version_bytes(version: ContractTemplateVersion) -> bytes:
    if not version.source_file_path or not default_storage.exists(version.source_file_path):
        raise HttpError(404, "模板版本源文件不存在或已被移除")
    with default_storage.open(version.source_file_path, "rb") as fp:
        raw_bytes = fp.read()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if version.file_sha256 and actual_sha != version.file_sha256:
        logger.error(
            "contract_template_sha_mismatch template_id=%s version_id=%s",
            version.template_id,
            version.pk,
        )
        raise HttpError(422, "模板版本文件完整性校验失败（SHA-256 不一致）")
    return raw_bytes


def _run_publish_trial_render(
    raw_bytes: bytes,
    *,
    declared_variables: list[str],
    field_mappings: list[dict[str, Any]],
    converter=None,
) -> int:
    context = build_mock_render_context(
        declared_variables=declared_variables,
        field_mappings=field_mappings,
    )
    try:
        filled_docx = render_docx_bytes(raw_bytes, context)
        _, page_count, _ = convert_docx_to_pdf(filled_docx, converter=converter)
    except ContractRenderError as exc:
        raise HttpError(422, f"发布前试渲染校验未通过（{exc.code}）：{exc.message}") from None
    return page_count


def _format_inspection_error(errors: list[str]) -> str:
    return "模板体检未通过：" + "；".join(errors)


def _read_bounded_docx_bytes(uploaded_file) -> bytes:
    """Read at most MAX_DOCX_UPLOAD_BYTES + 1 bytes to prevent unbounded memory consumption."""

    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    raw = uploaded_file.read(MAX_DOCX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_DOCX_UPLOAD_BYTES:
        raise HttpError(422, "Word 模板文件不能超过 10MB（FILE_TOO_LARGE）")
    return raw


def get_contract_template_variables(actor) -> dict[str, Any]:
    _require_view_templates(actor)
    return list_contract_variables_payload()


def list_contract_templates(
    actor,
    *,
    status: str | None = None,
    contract_type: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    _require_view_templates(actor)
    qs = (
        ContractTemplate.objects.select_related("current_version")
        .annotate(
            active_rule_count=Count(
                "dispatch_rules", filter=Q(dispatch_rules__is_enabled=True), distinct=True
            ),
            total_rule_count=Count("dispatch_rules", distinct=True),
            version_count=Count("versions", distinct=True),
        )
        .order_by("-updated_at", "-id")
    )
    if status:
        qs = qs.filter(status=status.strip().upper())
    if contract_type:
        qs = qs.filter(contract_type=contract_type.strip())
    if keyword and keyword.strip():
        kw = keyword.strip()
        qs = qs.filter(Q(code__icontains=kw) | Q(name__icontains=kw))

    total = qs.count()
    offset = max(0, (page - 1) * page_size)
    rows = list(qs[offset : offset + page_size])
    user_ids = {
        uid for row in rows for uid in (row.updated_by_id, row.created_by_id) if uid is not None
    }
    names = iam.user_display_names(user_ids)
    can_manage_templates = permits_contract_template_action(actor, "hr.manage_contract_templates")
    blocked_delete_ids = (
        _contract_template_blocked_delete_ids(rows) if can_manage_templates else set()
    )
    items = [
        _serialize_template(
            row,
            names=names,
            active_rule_count=row.active_rule_count,
            total_rule_count=row.total_rule_count,
            version_count=row.version_count,
            can_delete=can_manage_templates and row.pk not in blocked_delete_ids,
        )
        for row in rows
    ]
    existing_types = list(
        ContractTemplate.objects.values_list("contract_type", flat=True).distinct()
    )
    all_types = list(dict.fromkeys([*_DEFAULT_CONTRACT_TYPES, *existing_types]))
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
        "contract_types": all_types,
    }


def get_contract_template_detail(actor, template_id: int) -> dict[str, Any]:
    _require_view_templates(actor)
    template = (
        ContractTemplate.objects.select_related("current_version").filter(pk=template_id).first()
    )
    if template is None:
        raise HttpError(404, "合同模板不存在")
    versions = list(
        ContractTemplateVersion.objects.filter(template_id=template.pk).order_by("-version_no")
    )
    active_rule_count = ContractDispatchRule.objects.filter(
        template_id=template.pk, is_enabled=True
    ).count()
    total_rule_count = ContractDispatchRule.objects.filter(template_id=template.pk).count()
    user_ids = {
        uid
        for uid in (
            template.created_by_id,
            template.updated_by_id,
            *(v.created_by_id for v in versions),
        )
        if uid is not None
    }
    names = iam.user_display_names(user_ids)
    can_manage_templates = permits_contract_template_action(actor, "hr.manage_contract_templates")
    blocked_delete_ids = (
        _contract_template_blocked_delete_ids([template]) if can_manage_templates else set()
    )
    base = _serialize_template(
        template,
        names=names,
        active_rule_count=active_rule_count,
        total_rule_count=total_rule_count,
        version_count=len(versions),
        can_delete=can_manage_templates and template.pk not in blocked_delete_ids,
    )
    serialized_versions = [_serialize_version(v, names) for v in versions]
    current_v = next(
        (v for v in serialized_versions if v["id"] == template.current_version_id),
        None,
    )
    return {
        **base,
        "current_version": current_v,
        "versions": serialized_versions,
    }


def _generate_unique_contract_template_code() -> str:
    today = timezone.localdate().strftime("%Y%m%d")
    for _ in range(10):
        candidate = f"tpl_{today}_{secrets.token_hex(4)}"
        if not ContractTemplate.objects.filter(code=candidate).exists():
            return candidate
    return f"tpl_{today}_{secrets.token_hex(8)}"


def create_contract_template(
    actor,
    *,
    code: str = "",
    name: str,
    contract_type: str,
    uploaded_file,
    signing_order: str = "EMPLOYEE_FIRST",
    enable_cross_page_seal: bool = False,
    allow_manual_select: bool = True,
    cross_page_seal_config_raw: str | dict | None = None,
    sign_anchors_raw: str | dict | None = None,
    default_term_config_raw: str | dict | None = None,
    field_mappings_raw: str | list | None = None,
    change_note: str = "",
) -> dict[str, Any]:
    _require_manage_templates(actor)
    clean_code = (code or "").strip()
    clean_name = (name or "").strip()
    clean_type = (contract_type or "").strip()
    if not clean_code:
        clean_code = _generate_unique_contract_template_code()
    elif not _CODE_RE.match(clean_code):
        raise HttpError(422, "模板编码仅支持 2-64 位字母、数字、下划线或连字符")
    if not clean_name:
        raise HttpError(422, "请填写模板名称")
    if not clean_type:
        raise HttpError(422, "请填写合同类型")
    if signing_order not in {
        ContractTemplate.SigningOrder.EMPLOYEE_FIRST,
        ContractTemplate.SigningOrder.COMPANY_FIRST,
    }:
        raise HttpError(422, "签署顺序枚举无效")
    if ContractTemplate.objects.filter(code=clean_code).exists():
        raise HttpError(409, f"模板编码「{clean_code}」已存在")

    cross_cfg = _normalize_cross_page_seal_config(
        _parse_json_field(cross_page_seal_config_raw, expected=dict, label="骑缝章配置")
    )
    sign_anchors = normalize_sign_anchors(
        _parse_json_field(sign_anchors_raw, expected=dict, label="签章锚点配置")
    )
    term_cfg = _normalize_term_config(
        _parse_json_field(default_term_config_raw, expected=dict, label="默认期限配置")
    )
    field_mappings_in = _parse_json_field(field_mappings_raw, expected=list, label="字段映射配置")

    raw_bytes = _read_bounded_docx_bytes(uploaded_file)
    file_name = getattr(uploaded_file, "name", "template.docx") or "template.docx"
    try:
        inspection = inspect_contract_docx(
            raw_bytes,
            file_name,
            sign_anchors=sign_anchors,
            field_mappings=field_mappings_in,
        )
    except ContractRenderError as exc:
        raise HttpError(422, f"{exc.message}（{exc.code}）") from None

    if not inspection.ok:
        raise HttpError(422, _format_inspection_error(inspection.errors))

    try:
        with transaction.atomic():
            template = ContractTemplate.objects.create(
                code=clean_code,
                name=clean_name,
                contract_type=clean_type,
                status=ContractTemplate.Status.DRAFT,
                signing_order=signing_order,
                enable_cross_page_seal=bool(enable_cross_page_seal),
                cross_page_seal_config=cross_cfg,
                sign_anchors=sign_anchors,
                default_term_config=term_cfg,
                allow_manual_select=bool(allow_manual_select),
                created_by=actor,
                updated_by=actor,
            )
            storage_path = _save_version_file(
                _storage_path_for_version(template.pk, 1, inspection.file_sha256),
                raw_bytes,
            )
            version = ContractTemplateVersion.objects.create(
                template=template,
                version_no=1,
                source_file_path=storage_path,
                file_name=file_name[:255],
                file_sha256=inspection.file_sha256,
                declared_variables=inspection.declared_variables,
                field_mappings=inspection.suggested_field_mappings,
                detected_anchors=inspection.detected_anchors,
                sign_anchors_snapshot=sign_anchors,
                enable_cross_page_seal_snapshot=bool(enable_cross_page_seal),
                cross_page_seal_config_snapshot=cross_cfg,
                default_term_config_snapshot=term_cfg,
                inspection_ok=True,
                inspection_errors=[],
                change_note=(change_note or "初始版本上传").strip()[:500],
                created_by=actor,
            )
            template.current_version = version
            template.save(update_fields=["current_version", "updated_at"])
            audit_services.record_business_operation(
                actor=actor,
                action="contract_template.created",
                object_type="contract_template",
                object_id=str(template.pk),
                after={
                    "code": template.code,
                    "name": template.name,
                    "contract_type": template.contract_type,
                    "version_no": 1,
                    "file_sha256": version.file_sha256,
                },
                reason=version.change_note,
            )
    except IntegrityError:
        raise HttpError(409, f"模板编码「{clean_code}」已存在") from None

    logger.info(
        "contract_template_created template_id=%s version_no=1 variables=%s",
        template.pk,
        len(inspection.declared_variables),
    )
    return get_contract_template_detail(actor, template.pk)


def upload_contract_template_version(
    actor,
    template_id: int,
    *,
    uploaded_file,
    change_note: str = "",
    publish_immediately: bool = False,
    field_mappings_raw: str | list | None = None,
    converter=None,
) -> dict[str, Any]:
    _require_manage_templates(actor)
    raw_bytes = _read_bounded_docx_bytes(uploaded_file)
    file_name = getattr(uploaded_file, "name", "template.docx") or "template.docx"

    template = (
        ContractTemplate.objects.select_related("current_version").filter(pk=template_id).first()
    )
    if template is None:
        raise HttpError(404, "合同模板不存在")

    existing_mappings = (
        _parse_json_field(field_mappings_raw, expected=list, label="字段映射配置")
        if field_mappings_raw not in (None, "")
        else (template.current_version.field_mappings if template.current_version_id else [])
    )
    sign_anchors = normalize_sign_anchors(template.sign_anchors)
    try:
        inspection = inspect_contract_docx(
            raw_bytes,
            file_name,
            sign_anchors=sign_anchors,
            field_mappings=existing_mappings,
        )
    except ContractRenderError as exc:
        raise HttpError(422, f"{exc.message}（{exc.code}）") from None

    if not inspection.ok:
        raise HttpError(422, _format_inspection_error(inspection.errors))

    if publish_immediately:
        _run_publish_trial_render(
            raw_bytes,
            declared_variables=inspection.declared_variables,
            field_mappings=inspection.suggested_field_mappings,
            converter=converter,
        )

    with transaction.atomic():
        locked = ContractTemplate.objects.select_for_update().get(pk=template_id)
        max_ver = (
            ContractTemplateVersion.objects.filter(template_id=locked.pk).aggregate(
                m=Max("version_no")
            )["m"]
            or 0
        )
        next_version_no = max_ver + 1
        storage_path = _save_version_file(
            _storage_path_for_version(locked.pk, next_version_no, inspection.file_sha256),
            raw_bytes,
        )
        cross_cfg = _normalize_cross_page_seal_config(locked.cross_page_seal_config)
        term_cfg = _normalize_term_config(locked.default_term_config)
        new_version = ContractTemplateVersion.objects.create(
            template=locked,
            version_no=next_version_no,
            source_file_path=storage_path,
            file_name=file_name[:255],
            file_sha256=inspection.file_sha256,
            declared_variables=inspection.declared_variables,
            field_mappings=inspection.suggested_field_mappings,
            detected_anchors=inspection.detected_anchors,
            sign_anchors_snapshot=sign_anchors,
            enable_cross_page_seal_snapshot=bool(locked.enable_cross_page_seal),
            cross_page_seal_config_snapshot=cross_cfg,
            default_term_config_snapshot=term_cfg,
            inspection_ok=True,
            inspection_errors=[],
            change_note=(change_note or f"上传 v{next_version_no} 底稿").strip()[:500],
            created_by=actor,
        )
        before_snapshot = {
            "status": locked.status,
            "current_version_id": locked.current_version_id,
        }
        update_fields = ["updated_by", "updated_at"]
        locked.updated_by = actor
        if publish_immediately:
            locked.current_version = new_version
            locked.status = ContractTemplate.Status.PUBLISHED
            update_fields.extend(["current_version", "status"])
        elif locked.status == ContractTemplate.Status.DRAFT or locked.current_version_id is None:
            locked.current_version = new_version
            update_fields.append("current_version")
        locked.save(update_fields=update_fields)
        audit_services.record_business_operation(
            actor=actor,
            action="contract_template.version_uploaded",
            object_type="contract_template",
            object_id=str(locked.pk),
            before=before_snapshot,
            after={
                "status": locked.status,
                "current_version_id": locked.current_version_id,
                "uploaded_version_no": next_version_no,
                "publish_immediately": bool(publish_immediately),
                "file_sha256": new_version.file_sha256,
            },
            reason=new_version.change_note,
        )

    logger.info(
        "contract_template_version_uploaded template_id=%s version_no=%s published=%s",
        template_id,
        next_version_no,
        publish_immediately,
    )
    return get_contract_template_detail(actor, template_id)


def update_contract_template(
    actor,
    template_id: int,
    payload: dict[str, Any],
    *,
    converter=None,
) -> dict[str, Any]:
    _require_manage_templates(actor)
    template = (
        ContractTemplate.objects.select_related("current_version").filter(pk=template_id).first()
    )
    if template is None:
        raise HttpError(404, "合同模板不存在")

    target_status = payload.get("status") or template.status
    if (
        template.status in {ContractTemplate.Status.PUBLISHED, ContractTemplate.Status.DISABLED}
        and target_status == ContractTemplate.Status.DRAFT
    ):
        raise HttpError(422, "已发布或已停用的模板不可退回草稿状态")

    new_cross_cfg = (
        _normalize_cross_page_seal_config(payload["cross_page_seal_config"])
        if payload.get("cross_page_seal_config") is not None
        else _normalize_cross_page_seal_config(template.cross_page_seal_config)
    )
    new_anchors = (
        normalize_sign_anchors(payload["sign_anchors"])
        if payload.get("sign_anchors") is not None
        else normalize_sign_anchors(template.sign_anchors)
    )
    new_term_cfg = (
        _normalize_term_config(payload["default_term_config"])
        if payload.get("default_term_config") is not None
        else _normalize_term_config(template.default_term_config)
    )
    new_enable_cross = (
        bool(payload["enable_cross_page_seal"])
        if payload.get("enable_cross_page_seal") is not None
        else bool(template.enable_cross_page_seal)
    )

    target_version = template.current_version
    if payload.get("current_version_id") is not None:
        target_version = ContractTemplateVersion.objects.filter(
            pk=payload["current_version_id"], template_id=template.pk
        ).first()
        if target_version is None:
            raise HttpError(404, "指定的模板版本不存在")

    config_snapshot_changed = False
    if target_version is not None:
        effective_mappings = (
            payload["field_mappings"]
            if payload.get("field_mappings") is not None
            else list(target_version.field_mappings or [])
        )
        config_snapshot_changed = (
            effective_mappings != list(target_version.field_mappings or [])
            or new_anchors != dict(target_version.sign_anchors_snapshot or {})
            or new_enable_cross != bool(target_version.enable_cross_page_seal_snapshot)
            or new_cross_cfg != dict(target_version.cross_page_seal_config_snapshot or {})
            or new_term_cfg != dict(target_version.default_term_config_snapshot or {})
        )
    else:
        effective_mappings = payload.get("field_mappings") or []

    # 体检 & 发布试渲染（在锁外完成文件读取与 LibreOffice 渲染，避免长事务锁表）
    raw_bytes: bytes | None = None
    inspection = None
    if target_status == ContractTemplate.Status.PUBLISHED or config_snapshot_changed:
        if target_version is None:
            raise HttpError(422, "模板尚无可用 Word 版本，无法发布")
        raw_bytes = _read_version_bytes(target_version)
        try:
            inspection = inspect_contract_docx(
                raw_bytes,
                target_version.file_name,
                sign_anchors=new_anchors,
                field_mappings=effective_mappings,
            )
        except ContractRenderError as exc:
            raise HttpError(422, f"{exc.message}（{exc.code}）") from None
        if not inspection.ok:
            raise HttpError(422, _format_inspection_error(inspection.errors))
        if target_status == ContractTemplate.Status.PUBLISHED:
            _run_publish_trial_render(
                raw_bytes,
                declared_variables=inspection.declared_variables,
                field_mappings=inspection.suggested_field_mappings,
                converter=converter,
            )

    with transaction.atomic():
        locked = ContractTemplate.objects.select_for_update().get(pk=template.pk)
        if (
            locked.status in {ContractTemplate.Status.PUBLISHED, ContractTemplate.Status.DISABLED}
            and target_status == ContractTemplate.Status.DRAFT
        ):
            raise HttpError(422, "已发布或已停用的模板不可退回草稿状态")
        if target_status == ContractTemplate.Status.DISABLED and locked.status != target_status:
            active_rules = list(
                ContractDispatchRule.objects.filter(
                    template_id=locked.pk, is_enabled=True
                ).values_list("name", flat=True)[:5]
            )
            if active_rules:
                joined = "、".join(active_rules)
                raise HttpError(
                    409,
                    f"模板仍被启用中的发送规则引用（{joined}），请先停用相关规则后再停用模板",
                )
        before_snapshot = {
            "name": locked.name,
            "contract_type": locked.contract_type,
            "status": locked.status,
            "current_version_id": locked.current_version_id,
            "enable_cross_page_seal": locked.enable_cross_page_seal,
        }
        if payload.get("name") is not None:
            locked.name = payload["name"].strip()
        if payload.get("contract_type") is not None:
            locked.contract_type = payload["contract_type"].strip()
        if payload.get("signing_order") is not None:
            locked.signing_order = payload["signing_order"]
        if payload.get("allow_manual_select") is not None:
            locked.allow_manual_select = bool(payload["allow_manual_select"])
        locked.enable_cross_page_seal = new_enable_cross
        locked.cross_page_seal_config = new_cross_cfg
        locked.sign_anchors = new_anchors
        locked.default_term_config = new_term_cfg

        final_version = target_version
        if config_snapshot_changed and target_version is not None and inspection is not None:
            is_referenced = EmploymentContract.objects.filter(
                template_version_id=target_version.pk
            ).exists()
            must_freeze_new_version = (
                is_referenced
                or locked.status != ContractTemplate.Status.DRAFT
                or target_status == ContractTemplate.Status.PUBLISHED
            )
            if must_freeze_new_version:
                # 严格遵守 3.2 节不可变红线：生成新版本 vN+1，旧版本永久只读！
                assert raw_bytes is not None
                max_ver = (
                    ContractTemplateVersion.objects.filter(template_id=locked.pk).aggregate(
                        m=Max("version_no")
                    )["m"]
                    or 0
                )
                next_no = max_ver + 1
                new_path = _save_version_file(
                    _storage_path_for_version(locked.pk, next_no, inspection.file_sha256),
                    raw_bytes,
                )
                final_version = ContractTemplateVersion.objects.create(
                    template=locked,
                    version_no=next_no,
                    source_file_path=new_path,
                    file_name=target_version.file_name,
                    file_sha256=inspection.file_sha256,
                    declared_variables=inspection.declared_variables,
                    field_mappings=inspection.suggested_field_mappings,
                    detected_anchors=inspection.detected_anchors,
                    sign_anchors_snapshot=new_anchors,
                    enable_cross_page_seal_snapshot=new_enable_cross,
                    cross_page_seal_config_snapshot=new_cross_cfg,
                    default_term_config_snapshot=new_term_cfg,
                    inspection_ok=True,
                    inspection_errors=[],
                    change_note=(
                        (payload.get("change_note") or "").strip()
                        or f"更新配置并冻结生成 v{next_no}"
                    )[:500],
                    created_by=actor,
                )
            else:
                # 纯草稿且从未被任何合同引用，直接更新草稿版本快照
                target_version.declared_variables = inspection.declared_variables
                target_version.field_mappings = inspection.suggested_field_mappings
                target_version.detected_anchors = inspection.detected_anchors
                target_version.sign_anchors_snapshot = new_anchors
                target_version.enable_cross_page_seal_snapshot = new_enable_cross
                target_version.cross_page_seal_config_snapshot = new_cross_cfg
                target_version.default_term_config_snapshot = new_term_cfg
                target_version.inspection_ok = True
                target_version.inspection_errors = []
                target_version.save(
                    update_fields=[
                        "declared_variables",
                        "field_mappings",
                        "detected_anchors",
                        "sign_anchors_snapshot",
                        "enable_cross_page_seal_snapshot",
                        "cross_page_seal_config_snapshot",
                        "default_term_config_snapshot",
                        "inspection_ok",
                        "inspection_errors",
                    ]
                )

        if final_version is not None:
            locked.current_version = final_version
        locked.status = target_status
        locked.updated_by = actor
        locked.save()

        action = "contract_template.updated"
        if before_snapshot["status"] != locked.status:
            if locked.status == ContractTemplate.Status.PUBLISHED:
                action = "contract_template.published"
            elif locked.status == ContractTemplate.Status.DISABLED:
                action = "contract_template.disabled"

        audit_services.record_business_operation(
            actor=actor,
            action=action,
            object_type="contract_template",
            object_id=str(locked.pk),
            before=before_snapshot,
            after={
                "name": locked.name,
                "contract_type": locked.contract_type,
                "status": locked.status,
                "current_version_id": locked.current_version_id,
                "enable_cross_page_seal": locked.enable_cross_page_seal,
            },
            reason=(payload.get("change_note") or "").strip()[:500],
        )

    return get_contract_template_detail(actor, template_id)


def delete_contract_template_draft(
    actor,
    template_id: int,
    *,
    reason: str,
) -> dict[str, Any]:
    """Delete a never-published, unreferenced DRAFT contract template with audit."""
    _require_manage_templates(actor)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "请填写删除原因")
    if len(clean_reason) > 500:
        raise HttpError(422, "删除原因不能超过 500 字")

    paths_to_cleanup: list[str] = []
    with transaction.atomic():
        locked = (
            ContractTemplate.objects.select_for_update(of=("self",)).filter(pk=template_id).first()
        )
        if locked is None:
            raise HttpError(404, "合同模板不存在")
        if locked.pk in _contract_template_blocked_delete_ids([locked]):
            raise HttpError(409, "已发布或已被引用的模板禁止删除，请改用停用")

        version_paths = list(
            ContractTemplateVersion.objects.filter(template_id=locked.pk).values_list(
                "source_file_path", flat=True
            )
        )
        tpl_id = locked.pk
        tpl_code = locked.code
        tpl_name = locked.name
        tpl_type = locked.contract_type

        if locked.current_version_id is not None:
            locked.current_version = None
            locked.save(update_fields=["current_version"])
        ContractTemplateVersion.objects.filter(template_id=tpl_id).delete()
        locked.delete()

        # Only delete storage files that are not shared with any remaining template version.
        candidate_paths = [p for p in version_paths if isinstance(p, str) and p.strip()]
        if candidate_paths:
            still_referenced = set(
                ContractTemplateVersion.objects.filter(
                    source_file_path__in=candidate_paths
                ).values_list("source_file_path", flat=True)
            )
            paths_to_cleanup = [
                p for p in dict.fromkeys(candidate_paths) if p not in still_referenced
            ]

        audit_services.record_business_operation(
            actor=actor,
            action="contract_template.deleted",
            object_type="contract_template",
            object_id=str(tpl_id),
            before={
                "code": tpl_code,
                "name": tpl_name,
                "contract_type": tpl_type,
                "status": ContractTemplate.Status.DRAFT,
            },
            after={"deleted": True},
            reason=clean_reason,
        )

        if paths_to_cleanup:
            unique_paths = list(paths_to_cleanup)

            def _cleanup_storage_paths() -> None:
                for path in unique_paths:
                    with suppress(*integration_services.STORAGE_IO_ERRORS):
                        default_storage.delete(path)

            transaction.on_commit(_cleanup_storage_paths)

    return {
        "deleted": True,
        "template_id": tpl_id,
        "code": tpl_code,
        "name": tpl_name,
    }


def download_contract_template_version(
    actor,
    template_id: int,
    version_id: int,
) -> tuple[bytes, str]:
    _require_view_templates(actor)
    version = ContractTemplateVersion.objects.filter(pk=version_id, template_id=template_id).first()
    if version is None:
        raise HttpError(404, "模板版本不存在")
    raw_bytes = _read_version_bytes(version)
    return raw_bytes, version.file_name or f"template-{template_id}-v{version.version_no}.docx"


def _require_person_visible_for_preview(actor, person_id: int) -> Person:
    """Strict isolation guard: template admins cannot probe person records."""

    if iam.business_permissions_enabled():
        if iam.business_permission_scope(actor, "hr.view_people") == "none":
            raise PermissionDenied
        scope = iam.business_object_scope(actor, "hr.view_people")
        person = (
            Person.objects.select_related(
                "company", "organization", "position", "work_location_ref"
            )
            .filter(scope.people_filter(), pk=person_id)
            .first()
        )
    else:
        if not (actor.has_perm("hr.manage_people") or actor.has_perm("hr.view_people")):
            raise PermissionDenied
        person = (
            Person.objects.select_related(
                "company", "organization", "position", "work_location_ref"
            )
            .filter(pk=person_id)
            .first()
        )
    if person is None:
        raise HttpError(404, "人员不存在或无权查看该人员")
    return person


def _build_person_preview_overrides(person: Person) -> dict[str, str]:
    """Build non-sensitive preview fields from Person master (no unpermitted PII)."""

    overrides: dict[str, str] = {}
    if person.name:
        overrides["员工姓名"] = person.name
    if person.employee_no:
        overrides["员工编号"] = person.employee_no
    if person.company_id:
        overrides["公司名称"] = person.company.organization_name
        entity_cfg = ContractSigningEntityConfig.objects.filter(
            company_id=person.company_id
        ).first()
        if entity_cfg:
            if entity_cfg.legal_representative:
                overrides["法定代表人"] = entity_cfg.legal_representative
            if entity_cfg.registered_address:
                overrides["公司注册地址"] = entity_cfg.registered_address
            if entity_cfg.contact_phone:
                overrides["公司联系电话"] = entity_cfg.contact_phone
    if person.organization_id:
        overrides["所属部门"] = person.organization.organization_name
    if person.position_id:
        overrides["岗位名称"] = person.position.position_name
    work_loc = (
        person.work_location_ref.name
        if person.work_location_ref_id
        else (person.work_location or "")
    )
    if work_loc:
        overrides["工作地点"] = work_loc
    if person.hire_date:
        overrides["入职日期"] = format_cn_date(person.hire_date)

    cat = scheduling_employment_category(person.employment_type)
    raw_type = (person.employment_type or "").strip().upper()
    overrides["全职勾选"] = "☑" if cat == "FULL_TIME" else "☐"
    overrides["实习勾选"] = "☑" if cat == "INTERN" else "☐"
    overrides["兼职勾选"] = "☑" if "PART_TIME" in raw_type or "兼职" in raw_type else "☐"
    overrides["劳务勾选"] = "☑" if "CONTRACTOR" in raw_type or "劳务" in raw_type else "☐"
    return overrides


def preview_contract_template_version_pdf(
    actor,
    template_id: int,
    version_id: int,
    *,
    person_id: int | None = None,
    field_overrides: dict[str, Any] | None = None,
    converter=None,
) -> dict[str, Any]:
    _require_view_templates(actor)
    version = ContractTemplateVersion.objects.filter(pk=version_id, template_id=template_id).first()
    if version is None:
        raise HttpError(404, "模板版本不存在")

    person_fields: dict[str, str] = {}
    if person_id is not None:
        person = _require_person_visible_for_preview(actor, person_id)
        person_fields = _build_person_preview_overrides(person)

    merged_overrides = {**person_fields, **(field_overrides or {})}
    context = build_mock_render_context(
        declared_variables=list(version.declared_variables or []),
        field_mappings=list(version.field_mappings or []),
        overrides=merged_overrides,
    )
    raw_bytes = _read_version_bytes(version)

    # 9.4 节：预览缓存按授权人员、模板版本、人员对象和字段隔离
    cache_payload = json.dumps(
        {
            "actor_id": getattr(actor, "pk", None),
            "version_id": version.pk,
            "file_sha256": version.file_sha256,
            "person_id": person_id,
            "context": context,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    cache_fingerprint = hashlib.sha256(cache_payload.encode("utf-8")).hexdigest()

    try:
        pdf_bytes, page_count, page_size, cache_hit = render_preview_pdf_cached(
            source_bytes=raw_bytes,
            context=context,
            cache_fingerprint=cache_fingerprint,
            converter=converter,
        )
    except ContractRenderError as exc:
        status_code = 503 if exc.code in {"PREVIEW_BUSY", "LIBREOFFICE_UNAVAILABLE"} else 422
        raise HttpError(status_code, f"{exc.message}（{exc.code}）") from None

    logger.info(
        "contract_template_preview_pdf template_id=%s version_id=%s pages=%s cache_hit=%s",
        template_id,
        version_id,
        page_count,
        cache_hit,
    )
    return {
        "pdf_bytes": pdf_bytes,
        "page_count": page_count,
        "page_width": page_size[0],
        "page_height": page_size[1],
        "cache_hit": cache_hit,
        "file_name": f"preview-{template_id}-v{version.version_no}.pdf",
    }
