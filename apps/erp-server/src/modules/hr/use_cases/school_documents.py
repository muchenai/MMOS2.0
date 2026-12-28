"""MMOS 2.18.0 闭环 D：学校三类原件上传绑定与用章管理（TC-20 / TC-21）。"""

from __future__ import annotations

import hashlib
import logging
import re
from contextlib import suppress
from datetime import date
from typing import Any
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration import services as integration_services
from modules.organization.models import Organization

from ..models import SchoolDocumentRecord
from .contract_batch_dispatch import _assert_person_visible, _visible_people_scope_and_qs
from .contract_company_resolution import EVENT_SCHOOL_DOC, resolve_contract_company_for_event
from .onboarding_access import permits_contract_action, permits_contract_template_action

logger = logging.getLogger("modules.hr.school_documents")

MAX_SCHOOL_DOC_BYTES = 10 * 1024 * 1024
_ALLOWED_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".docx")
_TRIPARTITE_TYPES = {
    SchoolDocumentRecord.DocType.INTERNSHIP_TRIPARTITE,
    SchoolDocumentRecord.DocType.EMPLOYMENT_TRIPARTITE,
}

DOC_TYPE_LABELS: dict[str, str] = {
    SchoolDocumentRecord.DocType.INTERNSHIP_APPRAISAL: "实习鉴定表/考核表",
    SchoolDocumentRecord.DocType.INTERNSHIP_TRIPARTITE: "实习三方协议",
    SchoolDocumentRecord.DocType.EMPLOYMENT_TRIPARTITE: "就业三方",
}


def _can_manage_school_docs(actor) -> bool:
    return permits_contract_template_action(actor, "hr.manage_school_documents")


def _can_view_school_docs(actor) -> bool:
    return (
        _can_manage_school_docs(actor)
        or permits_contract_template_action(actor, "hr.issue_certificates")
        or permits_contract_action(actor, "hr.view_employmentcontract")
    )


def _validate_school_upload(upload, *, label: str) -> tuple[bytes, str, str]:
    if upload is None:
        raise HttpError(422, f"请上传{label}")
    raw = upload.read(MAX_SCHOOL_DOC_BYTES + 1)
    if not raw:
        raise HttpError(422, f"上传的{label}为空")
    if len(raw) > MAX_SCHOOL_DOC_BYTES:
        raise HttpError(422, f"{label}大小不能超过 10MB")
    fname = (getattr(upload, "name", "") or "school-doc.pdf").strip()[:255]
    lower = fname.lower()
    if not lower.endswith(_ALLOWED_EXTS):
        raise HttpError(422, f"{label}仅支持 PDF / PNG / JPG / DOCX 格式")
    if lower.endswith(".pdf") and not raw.startswith(b"%PDF"):
        raise HttpError(422, f"上传的{label}不是有效的 PDF 文件")
    if lower.endswith(".png") and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HttpError(422, f"上传的{label}不是有效的 PNG 图片")
    if lower.endswith((".jpg", ".jpeg")) and not raw.startswith(b"\xff\xd8"):
        raise HttpError(422, f"上传的{label}不是有效的 JPG 图片")
    if lower.endswith(".docx") and not raw.startswith(b"PK\x03\x04"):
        raise HttpError(422, f"上传的{label}不是有效的 DOCX 文件")
    sha = hashlib.sha256(raw).hexdigest()
    return bytes(raw), fname, sha


def _serialize_school_doc(doc: SchoolDocumentRecord, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": doc.pk,
        "person_id": doc.person_id,
        "person_name": doc.person.name if doc.person_id else "",
        "employee_no": (doc.person.employee_no or "") if doc.person_id else "",
        "doc_type": doc.doc_type,
        "doc_type_label": DOC_TYPE_LABELS.get(doc.doc_type, doc.doc_type),
        "internship_period_start": doc.internship_period_start,
        "internship_period_end": doc.internship_period_end,
        "source_contract_id": doc.source_contract_id,
        "company_id": doc.company_id,
        "company_name": doc.company.organization_name if doc.company_id else "",
        "company_resolution_note": doc.company_resolution_note or "",
        "original_file_name": doc.original_file_name,
        "original_file_sha256": doc.original_file_sha256,
        "seal_requested": bool(doc.seal_requested),
        "seal_status": doc.seal_status,
        "seal_approval_ref": doc.seal_approval_ref or "",
        "has_final_file": bool(doc.final_file_path),
        "final_file_name": doc.final_file_name or "",
        "remark": doc.remark or "",
        "uploaded_by_name": names.get(doc.uploaded_by_id, "—") if doc.uploaded_by_id else "—",
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


def list_school_documents(
    actor,
    *,
    person_id: int | None = None,
    doc_type: str | None = None,
    seal_status: str | None = None,
    search: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    if not _can_view_school_docs(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    if person_id is not None:
        _assert_person_visible(visible_people_qs, person_id)

    qs = SchoolDocumentRecord.objects.select_related("person", "company").filter(
        person_id__in=visible_people_qs.values("pk")
    )
    if person_id is not None:
        qs = qs.filter(person_id=person_id)
    if doc_type:
        qs = qs.filter(doc_type=doc_type.strip().upper())
    if seal_status:
        qs = qs.filter(seal_status=seal_status.strip().upper())
    term = search.strip()
    if term:
        qs = qs.filter(
            Q(person__name__icontains=term)
            | Q(person__employee_no__icontains=term)
            | Q(original_file_name__icontains=term)
        )
    total = qs.count()
    rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
    names = iam.user_display_names({r.uploaded_by_id for r in rows if r.uploaded_by_id})
    companies = list(
        Organization.objects.filter(organization_type="COMPANY")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    )
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "can_manage": _can_manage_school_docs(actor),
        "items": [_serialize_school_doc(r, names) for r in rows],
        "company_options": [
            {
                "id": c["organization_id"],
                "name": c["organization_name"],
                "code": c["organization_code"] or "",
            }
            for c in companies
        ],
    }


def upload_school_document(
    actor,
    *,
    person_id: int,
    doc_type: str,
    upload,
    internship_period_start: date | None = None,
    internship_period_end: date | None = None,
    remark: str = "",
) -> dict[str, Any]:
    """分类上传并绑定学校原件（TC-20）：仅归档原件与追溯实习期主体，绝不触发签署、推送或改写主合同。"""

    if not _can_manage_school_docs(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    _assert_person_visible(visible_people_qs, person_id)
    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        raise HttpError(404, "目标人员不存在")

    clean_type = str(doc_type or "").strip().upper()
    if clean_type not in SchoolDocumentRecord.DocType.values:
        raise HttpError(422, "不支持的学校文件类型")
    if (
        internship_period_start is not None
        and internship_period_end is not None
        and internship_period_end < internship_period_start
    ):
        raise HttpError(422, "实习结束日期不能早于开始日期")

    raw_bytes, file_name, sha256 = _validate_school_upload(upload, label="学校原件")
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else "pdf"

    # §1.3 按 EVENT_SCHOOL_DOC 严格追溯实习期有效主合同确定用章公司；无法唯一确定时标待核对
    as_of = internship_period_end or internship_period_start or timezone.localdate()
    comp_res = resolve_contract_company_for_event(
        person.pk,
        event_type=EVENT_SCHOOL_DOC,
        as_of_date=as_of,
        period_start=internship_period_start,
        period_end=internship_period_end,
        require_signing_entity=False,
    )
    resolved_company_id = comp_res["company_id"] if comp_res["ok"] else None
    resolved_contract_id = comp_res["source_contract_id"] if comp_res["ok"] else None
    resolution_note = (
        ""
        if comp_res["ok"]
        else f"待核对：{comp_res['error_message'] or '无法唯一确定实习期间主合同主体'}"
    )

    # 铁律 1：事务外上传 TOS，异常时 suppress 删除
    target_path = f"hr/school-documents/{person.pk}/{uuid4().hex}_{sha256[:16]}.{ext}"
    saved_path = default_storage.save(target_path, ContentFile(raw_bytes))

    try:
        with transaction.atomic():
            doc = SchoolDocumentRecord.objects.create(
                person=person,
                doc_type=clean_type,
                internship_period_start=internship_period_start,
                internship_period_end=internship_period_end,
                source_contract_id=resolved_contract_id,
                company_id=resolved_company_id,
                company_resolution_note=resolution_note[:255],
                original_file_path=saved_path,
                original_file_name=file_name,
                original_file_sha256=sha256,
                seal_requested=False,
                seal_status=SchoolDocumentRecord.SealStatus.NOT_REQUESTED,
                remark=(remark or "").strip()[:500],
                uploaded_by=actor,
                updated_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="school_document.uploaded",
                object_type="school_document",
                object_id=str(doc.pk),
                after={
                    "person_id": person.pk,
                    "doc_type": doc.doc_type,
                    "company_id": doc.company_id,
                    "seal_requested": False,
                    "seal_status": doc.seal_status,
                },
            )
    except Exception:
        with suppress(Exception):
            default_storage.delete(saved_path)
        raise

    doc = SchoolDocumentRecord.objects.select_related("person", "company").get(pk=doc.pk)
    names = iam.user_display_names([getattr(actor, "pk", None)])
    return _serialize_school_doc(doc, names)


def update_school_document_seal(
    actor,
    doc_id: int,
    *,
    seal_requested: bool | None = None,
    seal_status: str | None = None,
    seal_approval_ref: str | None = None,
    company_id: int | None = None,
    remark: str | None = None,
    final_upload=None,
) -> dict[str, Any]:
    """维护学校文件用章申请与办理结果：复核实习期主体，三方协议强制保留审批/评估依据，绝不改主合同。"""

    if not _can_manage_school_docs(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    doc_pre = (
        SchoolDocumentRecord.objects.select_related("person", "company").filter(pk=doc_id).first()
    )
    if doc_pre is None:
        raise HttpError(404, "学校文件记录不存在")
    _assert_person_visible(visible_people_qs, doc_pre.person_id)

    final_saved_path = ""
    final_name = ""
    final_sha = ""
    if final_upload is not None:
        raw_bytes, final_name, final_sha = _validate_school_upload(
            final_upload, label="用章成品扫描件"
        )
        ext = final_name.rsplit(".", 1)[-1].lower() if "." in final_name else "pdf"
        target = (
            f"hr/school-documents/{doc_pre.person_id}/final_{uuid4().hex}_{final_sha[:16]}.{ext}"
        )
        final_saved_path = default_storage.save(target, ContentFile(raw_bytes))

    try:
        with transaction.atomic():
            doc = (
                SchoolDocumentRecord.objects.select_for_update(of=("self",))
                .select_related("person", "company")
                .filter(pk=doc_id)
                .first()
            )
            if doc is None:
                raise HttpError(404, "学校文件记录不存在")

            eff_company_id = company_id if company_id is not None else doc.company_id
            if (
                company_id is not None
                and not Organization.objects.filter(
                    pk=company_id, organization_type="COMPANY", status="ACTIVE"
                ).exists()
            ):
                raise HttpError(422, "指定的用章主体公司不存在")

            target_seal_status = (
                str(seal_status).strip().upper() if seal_status is not None else doc.seal_status
            )
            if target_seal_status not in SchoolDocumentRecord.SealStatus.values:
                raise HttpError(422, "不支持的用章状态")

            eff_ref = (
                str(seal_approval_ref).strip()[:128]
                if seal_approval_ref is not None
                else (doc.seal_approval_ref or "")
            )
            eff_requested = (
                True
                if target_seal_status != SchoolDocumentRecord.SealStatus.NOT_REQUESTED
                else (bool(seal_requested) if seal_requested is not None else doc.seal_requested)
            )

            # 申请/批准/用章归档前强核主体公司与三方审批前置条件
            if target_seal_status in {
                SchoolDocumentRecord.SealStatus.APPROVED,
                SchoolDocumentRecord.SealStatus.SEALED,
            }:
                if eff_company_id is None:
                    raise HttpError(
                        422,
                        "尚未唯一确定实习期间用章主体公司，请先核对主合同并指定用章公司（严禁回退默认公章）",
                    )
                if doc.doc_type in _TRIPARTITE_TYPES and not eff_ref:
                    label = DOC_TYPE_LABELS.get(doc.doc_type, doc.doc_type)
                    raise HttpError(
                        422,
                        f"{label}用章前必须填写项目经理评估及公司审批单号",
                    )

            doc.company_id = eff_company_id
            if eff_company_id is not None:
                doc.company_resolution_note = ""
            doc.seal_requested = eff_requested
            doc.seal_status = target_seal_status
            doc.seal_approval_ref = eff_ref
            if remark is not None:
                doc.remark = str(remark).strip()[:500]
            if final_saved_path:
                doc.final_file_path = final_saved_path
                doc.final_file_name = final_name
                doc.final_file_sha256 = final_sha
            doc.updated_by = actor
            doc.save()

            audit_services.record_business_operation(
                actor=actor,
                action="school_document.seal_updated",
                object_type="school_document",
                object_id=str(doc.pk),
                after={
                    "person_id": doc.person_id,
                    "doc_type": doc.doc_type,
                    "company_id": doc.company_id,
                    "seal_requested": doc.seal_requested,
                    "seal_status": doc.seal_status,
                    "has_final_file": bool(doc.final_file_path),
                },
            )
    except Exception:
        if final_saved_path:
            with suppress(Exception):
                default_storage.delete(final_saved_path)
        raise

    doc = SchoolDocumentRecord.objects.select_related("person", "company").get(pk=doc_id)
    names = iam.user_display_names([doc.uploaded_by_id] if doc.uploaded_by_id else [])
    return _serialize_school_doc(doc, names)


def download_school_document_file(actor, doc_id: int, *, kind: str = "original") -> FileResponse:
    if not _can_view_school_docs(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    doc = SchoolDocumentRecord.objects.filter(pk=doc_id).first()
    if doc is None:
        raise HttpError(404, "学校文件记录不存在")
    _assert_person_visible(visible_people_qs, doc.person_id)

    clean_kind = str(kind or "original").strip().lower()
    if clean_kind == "final":
        file_path = doc.final_file_path
        file_name = doc.final_file_name or f"school-doc-{doc.pk}-sealed.pdf"
    else:
        file_path = doc.original_file_path
        file_name = doc.original_file_name or f"school-doc-{doc.pk}.pdf"

    if not file_path:
        raise HttpError(404, "对应文件尚未上传")
    norm_path = str(file_path).replace("\\", "/")
    if not re.fullmatch(
        r"^hr/school-documents/\d+/(?:(?:orig|final)_)?[0-9a-f]+_[0-9a-f]+\.[a-z0-9]+$",
        norm_path,
    ):
        raise HttpError(404, "归档文件路径不合法")
    try:
        stream = default_storage.open(file_path, "rb")
    except integration_services.STORAGE_IO_ERRORS:
        raise HttpError(404, "归档文件暂不可用") from None

    content_type = (
        "application/pdf" if file_name.lower().endswith(".pdf") else "application/octet-stream"
    )
    response = FileResponse(
        stream,
        as_attachment=True,
        filename=file_name,
        content_type=content_type,
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
