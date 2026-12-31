"""MMOS 2.18.0 闭环 D CLI 适配器：证明模板库、预盖章底板、5 步批量发证明与学校原件（28 条命令）。"""

from __future__ import annotations

from datetime import date
from typing import Literal

from django.http import HttpResponse
from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import (
    IDEMPOTENCY_KEY_SCHEMA,
    EmptyInput,
    read_spec,
    strict_input_from,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .certificate_schemas import (
    CertificateApplicationCreateIn,
    CertificateApplicationListOut,
    CertificateApplicationOut,
    CertificateBaseplateListOut,
    CertificateBaseplateOut,
    CertificateBaseplateStatusUpdateIn,
    CertificateBatchDetailOut,
    CertificateBatchDispatchIn,
    CertificateBatchPreflightIn,
    CertificateBatchPreflightOut,
    CertificateBatchPreviewPdfIn,
    CertificateDeliveryQueryIn,
    CertificateDispatchTemplateOptionsOut,
    CertificateRecordListOut,
    CertificateRecordOut,
    CertificateTemplateDeleteIn,
    CertificateTemplateDeleteOut,
    CertificateTemplateDetailOut,
    CertificateTemplateListOut,
    CertificateTemplatePreviewIn,
    CertificateTemplateUpdateIn,
    CertificateVariableCatalogOut,
    ResignationCertificateTriggerIn,
    ResignationCertificateTriggerOut,
    SchoolDocumentListOut,
    SchoolDocumentOut,
)

_PREFIX = "/api/v1/hr/"


class BinaryDownloadOut(Schema):
    content_type: str = "application/octet-stream"
    filename: str = ""
    size: int = 0


class CertificateBaseplateListInput(StrictSchema):
    company_id: PositiveId | None = None
    status: Literal["DRAFT", "APPROVED", "DISABLED"] | None = None


class CertificateBaseplateCreateCliInput(StrictSchema):
    company_id: PositiveId
    code: NonEmpty
    name: NonEmpty
    auto_approve: bool = False


CertificateBaseplateUpdateCliInput = strict_input_from(
    "CertificateBaseplateUpdateCliInput",
    CertificateBaseplateStatusUpdateIn,
    extra_fields={"baseplate_id": (PositiveId, ...)},
)


class CertificateTemplateListInput(StrictSchema):
    company_id: PositiveId | None = None
    certificate_type: str = ""
    status: Literal["DRAFT", "PUBLISHED", "DISABLED"] | None = None
    keyword: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class CertificateTemplateIdInput(StrictSchema):
    template_id: PositiveId


class CertificateTemplateCreateCliInput(StrictSchema):
    company_id: PositiveId
    code: NonEmpty
    name: NonEmpty
    certificate_type: NonEmpty
    baseplate_id: PositiveId | None = None
    field_mappings_json: str = ""
    allow_manual_select: bool = True
    change_note: str = ""


CertificateTemplateUpdateCliInput = strict_input_from(
    "CertificateTemplateUpdateCliInput",
    CertificateTemplateUpdateIn,
    extra_fields={"template_id": (PositiveId, ...)},
)

CertificateTemplateDeleteCliInput = strict_input_from(
    "CertificateTemplateDeleteCliInput",
    CertificateTemplateDeleteIn,
    extra_fields={"template_id": (PositiveId, ...)},
)


class CertificateTemplateVersionUploadCliInput(StrictSchema):
    template_id: PositiveId
    baseplate_id: PositiveId | None = None
    field_mappings_json: str = ""
    change_note: str = ""
    publish_immediately: bool = False


class CertificateTemplateVersionDownloadInput(StrictSchema):
    template_id: PositiveId
    version_id: PositiveId


CertificateTemplateVersionPreviewCliInput = strict_input_from(
    "CertificateTemplateVersionPreviewCliInput",
    CertificateTemplatePreviewIn,
    extra_fields={
        "template_id": (PositiveId, ...),
        "version_id": (PositiveId, ...),
    },
)


class CertificateApplicationListInput(StrictSchema):
    person_id: PositiveId | None = None
    certificate_type: str = ""
    approval_status: Literal["PENDING", "APPROVED", "REJECTED"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class CertificateBatchIdInput(StrictSchema):
    batch_id: PositiveId


class CertificateRecordListInput(StrictSchema):
    person_id: PositiveId | None = None
    certificate_type: str = ""
    status: (
        Literal[
            "NEEDS_REVIEW",
            "SKIPPED",
            "QUEUED",
            "SENDING",
            "SENT",
            "FAILED",
            "RESULT_PENDING",
        ]
        | None
    ) = None
    search: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class CertificateRecordIdInput(StrictSchema):
    record_id: PositiveId


CertificateDeliveryQueryCliInput = strict_input_from(
    "CertificateDeliveryQueryCliInput",
    CertificateDeliveryQueryIn,
    extra_fields={"record_id": (PositiveId, ...)},
)


class SchoolDocumentListInput(StrictSchema):
    person_id: PositiveId | None = None
    doc_type: (
        Literal["INTERNSHIP_APPRAISAL", "INTERNSHIP_TRIPARTITE", "EMPLOYMENT_TRIPARTITE"] | None
    ) = None
    seal_status: (
        Literal["NOT_REQUESTED", "PENDING_APPROVAL", "APPROVED", "SEALED", "REJECTED"] | None
    ) = None
    search: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class SchoolDocumentCreateCliInput(StrictSchema):
    person_id: PositiveId
    doc_type: Literal["INTERNSHIP_APPRAISAL", "INTERNSHIP_TRIPARTITE", "EMPLOYMENT_TRIPARTITE"]
    internship_period_start: date | None = None
    internship_period_end: date | None = None
    remark: str = ""


class SchoolDocumentSealCliInput(StrictSchema):
    doc_id: PositiveId
    seal_requested: bool | None = None
    seal_status: (
        Literal["NOT_REQUESTED", "PENDING_APPROVAL", "APPROVED", "SEALED", "REJECTED"] | None
    ) = None
    seal_approval_ref: str | None = None
    company_id: PositiveId | None = None
    remark: str | None = None


class SchoolDocumentFileDownloadInput(StrictSchema):
    doc_id: PositiveId
    kind: Literal["original", "final"] = "original"


SPECS: tuple[OperationSpec, ...] = (
    # 1. 预盖章公司底板（3）
    read_spec(
        "hr.certificate-baseplates.list",
        "hr:certificate-template:read",
        CertificateBaseplateListInput,
        CertificateBaseplateListOut,
        f"GET {_PREFIX}certificate-baseplates",
        domain="hr",
        group="hr",
        title_zh="查询公司预盖章证明底板列表",
    ),
    OperationSpec(
        "hr.certificate-baseplates.create",
        ("hr", "certificate-baseplates", "create"),
        "hr:certificate-template:manage",
        CertificateBaseplateCreateCliInput,
        CertificateBaseplateOut,
        f"POST {_PREFIX}certificate-baseplates",
        domain="hr",
        group="hr",
        title_zh="上传公司预盖章证明底板（PDF/PNG）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    write_spec(
        "hr.certificate-baseplates.update",
        "hr:certificate-template:manage",
        CertificateBaseplateUpdateCliInput,
        CertificateBaseplateOut,
        f"PATCH {_PREFIX}certificate-baseplates/{{baseplate_id}}",
        domain="hr",
        group="hr",
        title_zh="核准或停用公司预盖章底板",
    ),
    # 2. 证明模板库（9）
    read_spec(
        "hr.certificate-templates.variables",
        "hr:certificate-template:read",
        EmptyInput,
        CertificateVariableCatalogOut,
        f"GET {_PREFIX}certificate-templates/variables",
        domain="hr",
        group="hr",
        title_zh="查询证明模板白名单变量与默认类型",
    ),
    read_spec(
        "hr.certificate-templates.dispatch-options",
        "hr:certificate-dispatch:read",
        EmptyInput,
        CertificateDispatchTemplateOptionsOut,
        f"GET {_PREFIX}certificate-templates/dispatch-options",
        domain="hr",
        group="hr",
        title_zh="查询已发布且绑定同公司核准底板的可发证明模板",
    ),
    read_spec(
        "hr.certificate-templates.list",
        "hr:certificate-template:read",
        CertificateTemplateListInput,
        CertificateTemplateListOut,
        f"GET {_PREFIX}certificate-templates",
        domain="hr",
        group="hr",
        title_zh="分页查询证明模板列表",
        pagination_mode="offset_limit",
    ),
    OperationSpec(
        "hr.certificate-templates.create",
        ("hr", "certificate-templates", "create"),
        "hr:certificate-template:manage",
        CertificateTemplateCreateCliInput,
        CertificateTemplateDetailOut,
        f"POST {_PREFIX}certificate-templates",
        domain="hr",
        group="hr",
        title_zh="新建证明模板并上传 v1 Word 底稿",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    read_spec(
        "hr.certificate-templates.get",
        "hr:certificate-template:read",
        CertificateTemplateIdInput,
        CertificateTemplateDetailOut,
        f"GET {_PREFIX}certificate-templates/{{template_id}}",
        domain="hr",
        group="hr",
        title_zh="查看证明模板详情与不可变版本历史",
    ),
    write_spec(
        "hr.certificate-templates.update",
        "hr:certificate-template:manage",
        CertificateTemplateUpdateCliInput,
        CertificateTemplateDetailOut,
        f"PATCH {_PREFIX}certificate-templates/{{template_id}}",
        domain="hr",
        group="hr",
        title_zh="更新证明模板字段映射、底板绑定或发布停用",
    ),
    write_spec(
        "hr.certificate-templates.delete",
        "hr:certificate-template:manage",
        CertificateTemplateDeleteCliInput,
        CertificateTemplateDeleteOut,
        f"POST {_PREFIX}certificate-templates/{{template_id}}/delete",
        domain="hr",
        group="hr",
        title_zh="删除从未发布且无引用的证明模板草稿",
    ),
    OperationSpec(
        "hr.certificate-templates.versions.upload",
        ("hr", "certificate-templates", "versions", "upload"),
        "hr:certificate-template:manage",
        CertificateTemplateVersionUploadCliInput,
        CertificateTemplateDetailOut,
        f"POST {_PREFIX}certificate-templates/{{template_id}}/versions",
        domain="hr",
        group="hr",
        title_zh="上传证明模板新版 Word 底稿（生成不可变版本）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    OperationSpec(
        "hr.certificate-templates.versions.download",
        ("hr", "certificate-templates", "versions", "download"),
        "hr:certificate-template:read",
        CertificateTemplateVersionDownloadInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}certificate-templates/{{template_id}}/versions/{{version_id}}/download",
        domain="hr",
        group="hr",
        title_zh="下载指定版本证明 Word 底稿",
        transport="download",
        binary_spec={"max_bytes": 20 * 1024 * 1024},
    ),
    OperationSpec(
        "hr.certificate-templates.versions.preview-pdf",
        ("hr", "certificate-templates", "versions", "preview-pdf"),
        "hr:certificate-template:read",
        CertificateTemplateVersionPreviewCliInput,
        BinaryDownloadOut,
        f"POST {_PREFIX}certificate-templates/{{template_id}}/versions/{{version_id}}/preview-pdf",
        domain="hr",
        group="hr",
        title_zh="试填渲染证明模板版本预览 PDF（叠加预盖章底板）",
        transport="download",
        binary_spec={"max_bytes": 30 * 1024 * 1024},
    ),
    # 3. 证明申请（2）
    read_spec(
        "hr.certificate-applications.list",
        "hr:certificate-dispatch:read",
        CertificateApplicationListInput,
        CertificateApplicationListOut,
        f"GET {_PREFIX}certificate-applications",
        domain="hr",
        group="hr",
        title_zh="查询证明申请单与审批凭据列表",
        pagination_mode="offset_limit",
    ),
    write_spec(
        "hr.certificate-applications.create",
        "hr:certificate-dispatch:write",
        CertificateApplicationCreateIn,
        CertificateApplicationOut,
        f"POST {_PREFIX}certificate-applications",
        domain="hr",
        group="hr",
        title_zh="登记证明申请或人事手工凭据",
    ),
    # 4. 5 步批量发证明（4）
    read_spec(
        "hr.certificate-batches.preflight",
        "hr:certificate-dispatch:read",
        CertificateBatchPreflightIn,
        CertificateBatchPreflightOut,
        f"POST {_PREFIX}certificate-batches/preflight",
        domain="hr",
        group="hr",
        title_zh="证明批量发送预检（主体、申请、企业飞书账号与缺项校验）",
    ),
    OperationSpec(
        "hr.certificate-batches.preview-pdf",
        ("hr", "certificate-batches", "preview-pdf"),
        "hr:certificate-dispatch:read",
        CertificateBatchPreviewPdfIn,
        BinaryDownloadOut,
        f"POST {_PREFIX}certificate-batches/preview-pdf",
        domain="hr",
        group="hr",
        title_zh="生成批量证明首位/指定人员成品样例预览 PDF",
        transport="download",
        binary_spec={"max_bytes": 30 * 1024 * 1024},
    ),
    write_spec(
        "hr.certificate-batches.dispatch",
        "hr:certificate-dispatch:write",
        CertificateBatchDispatchIn,
        CertificateBatchDetailOut,
        f"POST {_PREFIX}certificate-batches/dispatch",
        domain="hr",
        group="hr",
        title_zh="确认批量开具证明并通过飞书机器人单聊推送本人",
        domain_idempotency_parameter="idempotency_key",
    ),
    read_spec(
        "hr.certificate-batches.get",
        "hr:certificate-dispatch:read",
        CertificateBatchIdInput,
        CertificateBatchDetailOut,
        f"GET {_PREFIX}certificate-batches/{{batch_id}}",
        domain="hr",
        group="hr",
        title_zh="查看证明批量发送批次进度与逐人结果",
    ),
    # 5. 证明办理记录与飞书单聊投递（6）
    write_spec(
        "hr.certificate-records.resignation-trigger",
        "hr:certificate-dispatch:write",
        ResignationCertificateTriggerIn,
        ResignationCertificateTriggerOut,
        f"POST {_PREFIX}certificate-records/resignation-trigger",
        domain="hr",
        group="hr",
        title_zh="检查离职双前置条件并自动触发离职证明推送",
    ),
    read_spec(
        "hr.certificate-records.list",
        "hr:certificate-dispatch:read",
        CertificateRecordListInput,
        CertificateRecordListOut,
        f"GET {_PREFIX}certificate-records",
        domain="hr",
        group="hr",
        title_zh="查询证明办理记录与飞书单聊投递台账",
        pagination_mode="offset_limit",
    ),
    read_spec(
        "hr.certificate-records.get",
        "hr:certificate-dispatch:read",
        CertificateRecordIdInput,
        CertificateRecordOut,
        f"GET {_PREFIX}certificate-records/{{record_id}}",
        domain="hr",
        group="hr",
        title_zh="查看证明办理记录详情与飞书投递尝试历史",
    ),
    OperationSpec(
        "hr.certificate-records.pdf",
        ("hr", "certificate-records", "pdf"),
        "hr:certificate-dispatch:read",
        CertificateRecordIdInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}certificate-records/{{record_id}}/pdf",
        domain="hr",
        group="hr",
        title_zh="下载已开具的成品证明 PDF",
        transport="download",
        binary_spec={"max_bytes": 30 * 1024 * 1024},
    ),
    write_spec(
        "hr.certificate-records.query-delivery",
        "hr:certificate-dispatch:write",
        CertificateDeliveryQueryCliInput,
        CertificateRecordOut,
        f"POST {_PREFIX}certificate-records/{{record_id}}/query-delivery",
        domain="hr",
        group="hr",
        title_zh="核查结果待查证明的原飞书投递状态",
    ),
    write_spec(
        "hr.certificate-records.retry-delivery",
        "hr:certificate-dispatch:write",
        CertificateRecordIdInput,
        CertificateRecordOut,
        f"POST {_PREFIX}certificate-records/{{record_id}}/retry-delivery",
        domain="hr",
        group="hr",
        title_zh="对明确失败证明按原账号与原成品 PDF 执行受控单条重试",
    ),
    write_spec(
        "hr.certificate-records.reverify",
        "hr:certificate-dispatch:write",
        CertificateRecordIdInput,
        CertificateRecordOut,
        f"POST {_PREFIX}certificate-records/{{record_id}}/reverify",
        domain="hr",
        group="hr",
        title_zh="对人工复核或失败证明重新核验前置条件并重新入队推送",
    ),
    # 6. 学校三类原件（4）
    read_spec(
        "hr.school-documents.list",
        "hr:school-document:read",
        SchoolDocumentListInput,
        SchoolDocumentListOut,
        f"GET {_PREFIX}school-documents",
        domain="hr",
        group="hr",
        title_zh="查询学校三类原件归档与盖章记录",
        pagination_mode="offset_limit",
    ),
    OperationSpec(
        "hr.school-documents.create",
        ("hr", "school-documents", "create"),
        "hr:school-document:write",
        SchoolDocumentCreateCliInput,
        SchoolDocumentOut,
        f"POST {_PREFIX}school-documents",
        domain="hr",
        group="hr",
        title_zh="上传并分类绑定学校原件（实习鉴定/实习三方/就业三方）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    OperationSpec(
        "hr.school-documents.seal",
        ("hr", "school-documents", "seal"),
        "hr:school-document:write",
        SchoolDocumentSealCliInput,
        SchoolDocumentOut,
        f"POST {_PREFIX}school-documents/{{doc_id}}/seal",
        domain="hr",
        group="hr",
        title_zh="更新学校原件盖章审批状态并归档盖章成品扫描件",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": True},
    ),
    OperationSpec(
        "hr.school-documents.file",
        ("hr", "school-documents", "file"),
        "hr:school-document:read",
        SchoolDocumentFileDownloadInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}school-documents/{{doc_id}}/file",
        domain="hr",
        group="hr",
        title_zh="下载学校原件或盖章成品扫描件",
        transport="download",
        binary_spec={"max_bytes": 10 * 1024 * 1024},
    ),
)

COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)
UPLOAD_COMMAND_IDS = frozenset(spec.command_id for spec in SPECS if spec.transport == "multipart")


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.certificate-baseplates.list":
        return services.list_certificate_baseplates(
            actor, company_id=params.get("company_id"), status=params.get("status")
        )
    if command_id == "hr.certificate-templates.variables":
        return services.get_certificate_variables(actor)
    if command_id == "hr.certificate-templates.dispatch-options":
        return services.list_dispatchable_certificate_template_options(actor)
    if command_id == "hr.certificate-templates.list":
        return services.list_certificate_templates(
            actor,
            company_id=params.get("company_id"),
            certificate_type=params.get("certificate_type", ""),
            status=params.get("status"),
            keyword=params.get("keyword", ""),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.certificate-templates.get":
        return services.get_certificate_template_detail(actor, params["template_id"])
    if command_id == "hr.certificate-applications.list":
        return services.list_certificate_applications(
            actor,
            person_id=params.get("person_id"),
            certificate_type=params.get("certificate_type", ""),
            approval_status=params.get("approval_status"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.certificate-batches.preflight":
        return services.preflight_certificate_batch(actor, params)
    if command_id == "hr.certificate-batches.get":
        return services.get_certificate_batch_detail(actor, params["batch_id"])
    if command_id == "hr.certificate-records.list":
        return services.list_certificate_records(
            actor,
            person_id=params.get("person_id"),
            certificate_type=params.get("certificate_type", ""),
            status=params.get("status"),
            search=params.get("search", ""),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.certificate-records.get":
        return services.get_certificate_record_detail(actor, params["record_id"])
    if command_id == "hr.school-documents.list":
        return services.list_school_documents(
            actor,
            person_id=params.get("person_id"),
            doc_type=params.get("doc_type"),
            seal_status=params.get("seal_status"),
            search=params.get("search", ""),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    raise ValueError(f"Unknown hr certificate read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.certificate-templates.versions.download":
        return services.download_certificate_template_version(
            actor, params["template_id"], params["version_id"]
        )
    if command_id == "hr.certificate-templates.versions.preview-pdf":
        pdf_bytes, page_count, baseplate_source = services.preview_certificate_template_version_pdf(
            actor,
            params["template_id"],
            params["version_id"],
            field_overrides=params.get("field_overrides"),
        )
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = 'inline; filename="certificate-template-preview.pdf"'
        response["X-MMOS-Pdf-Pages"] = str(page_count)
        response["X-MMOS-Baseplate-Applied"] = "true" if baseplate_source != "NONE" else "false"
        response["X-MMOS-Baseplate-Source"] = baseplate_source
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response
    if command_id == "hr.certificate-batches.preview-pdf":
        (
            pdf_bytes,
            page_count,
            fingerprint,
            sample_person_id,
            sample_item_key,
            preview_token,
        ) = services.preview_certificate_batch_pdf(actor, params)
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = 'inline; filename="certificate-batch-sample-preview.pdf"'
        response["X-MMOS-Pdf-Pages"] = str(page_count)
        response["X-MMOS-Preview-Fingerprint"] = fingerprint
        response["X-MMOS-Preview-Token"] = preview_token
        response["X-MMOS-Sample-Person-Id"] = str(sample_person_id)
        if sample_item_key:
            response["X-MMOS-Sample-Item-Key"] = sample_item_key
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response
    if command_id == "hr.certificate-records.pdf":
        return services.download_certificate_record_pdf(actor, params["record_id"])
    if command_id == "hr.school-documents.file":
        return services.download_school_document_file(
            actor, params["doc_id"], kind=params.get("kind", "original")
        )
    raise ValueError(f"Unknown hr certificate download: {command_id}")


def handle_upload_with_reference(actor, command_id: str, params: dict, *, upload):
    from . import services

    if command_id == "hr.certificate-baseplates.create":
        out = services.create_certificate_baseplate(
            actor,
            company_id=params["company_id"],
            code=params["code"],
            name=params["name"],
            uploaded_file=upload,
            approve_immediately=bool(params.get("auto_approve", False)),
        )
        return {"baseplate_id": out["id"]}, out
    if command_id == "hr.certificate-templates.create":
        out = services.create_certificate_template(
            actor,
            company_id=params["company_id"],
            code=params["code"],
            name=params["name"],
            certificate_type=params["certificate_type"],
            uploaded_file=upload,
            baseplate_id=params.get("baseplate_id"),
            field_mappings_raw=params.get("field_mappings_json", ""),
            allow_manual_select=bool(params.get("allow_manual_select", True)),
            change_note=params.get("change_note", ""),
        )
        return {"template_id": out["template"]["id"]}, out
    if command_id == "hr.certificate-templates.versions.upload":
        out = services.upload_certificate_template_version(
            actor,
            params["template_id"],
            uploaded_file=upload,
            baseplate_id=params.get("baseplate_id"),
            field_mappings_raw=params.get("field_mappings_json", ""),
            change_note=params.get("change_note", ""),
            publish_immediately=bool(params.get("publish_immediately", False)),
        )
        return {"template_id": out["template"]["id"]}, out
    if command_id == "hr.school-documents.create":
        out = services.upload_school_document(
            actor,
            person_id=params["person_id"],
            doc_type=params["doc_type"],
            upload=upload,
            internship_period_start=params.get("internship_period_start"),
            internship_period_end=params.get("internship_period_end"),
            remark=params.get("remark", ""),
        )
        return {"doc_id": out["id"]}, out
    if command_id == "hr.school-documents.seal":
        out = services.update_school_document_seal(
            actor,
            params["doc_id"],
            seal_requested=params.get("seal_requested"),
            seal_status=params.get("seal_status"),
            seal_approval_ref=params.get("seal_approval_ref"),
            company_id=params.get("company_id"),
            final_upload=upload,
            remark=params.get("remark"),
        )
        return {"doc_id": out["id"]}, out
    raise ValueError(f"Unknown hr certificate upload: {command_id}")


def handle_upload_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.certificate-baseplates.create":
        listing = services.list_certificate_baseplates(actor)
        for item in listing["items"]:
            if item["id"] == reference["baseplate_id"]:
                return item
        raise ValueError(f"Baseplate not found during replay: {reference['baseplate_id']}")
    if command_id in {
        "hr.certificate-templates.create",
        "hr.certificate-templates.versions.upload",
    }:
        return services.get_certificate_template_detail(actor, reference["template_id"])
    if command_id in {"hr.school-documents.create", "hr.school-documents.seal"}:
        from django.core.exceptions import PermissionDenied

        from modules.iam import services as iam

        from .models import SchoolDocumentRecord
        from .use_cases.contract_batch_dispatch import (
            _assert_person_visible,
            _visible_people_scope_and_qs,
        )
        from .use_cases.school_documents import _can_view_school_docs, _serialize_school_doc

        if not _can_view_school_docs(actor):
            raise PermissionDenied
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        doc = SchoolDocumentRecord.objects.select_related("person", "company").get(
            pk=reference["doc_id"]
        )
        _assert_person_visible(visible_people_qs, doc.person_id)
        names = iam.user_display_names({doc.uploaded_by_id} if doc.uploaded_by_id else set())
        return _serialize_school_doc(doc, names)
    raise ValueError(f"Unknown hr certificate upload result: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.certificate-baseplates.update":
        out = services.update_certificate_baseplate_status(
            actor,
            params["baseplate_id"],
            status=params["status"],
            reason=params.get("reason", ""),
        )
        return {"baseplate_id": out["id"]}, out
    if command_id == "hr.certificate-templates.update":
        body = {k: v for k, v in params.items() if k != "template_id"}
        out = services.update_certificate_template(actor, params["template_id"], body)
        return {"template_id": out["template"]["id"]}, out
    if command_id == "hr.certificate-templates.delete":
        out = services.delete_certificate_template_draft(
            actor, params["template_id"], reason=params["reason"]
        )
        return {
            "template_id": out["template_id"],
            "code": out["code"],
            "name": out["name"],
        }, out
    if command_id == "hr.certificate-applications.create":
        out = services.create_certificate_application(actor, params)
        return {"application_id": out["id"]}, out
    if command_id == "hr.certificate-batches.dispatch":
        out = services.dispatch_certificate_batch(actor, params)
        return {"batch_id": out["id"]}, out
    if command_id == "hr.certificate-records.resignation-trigger":
        out = services.trigger_resignation_certificate_evaluation_api(actor, params)
        return {
            "person_id": int(params["person_id"]),
            "triggered": bool(out["triggered"]),
            "deduplicated": bool(out["deduplicated"]),
            "reason": str(out["reason"]),
            "record_id": out["record_id"],
            "status": str(out["status"]),
        }, out
    if command_id == "hr.certificate-records.query-delivery":
        out = services.query_certificate_delivery_status(
            actor,
            params["record_id"],
            resolved_status=params.get("resolved_status"),
            confirmed_message_id=params.get("confirmed_message_id", ""),
            note=params.get("note", ""),
        )
        return {"record_id": out["id"]}, out
    if command_id == "hr.certificate-records.retry-delivery":
        out = services.retry_certificate_delivery(actor, params["record_id"])
        return {"record_id": out["id"]}, out
    if command_id == "hr.certificate-records.reverify":
        out = services.reverify_certificate_record(actor, params["record_id"])
        return {"record_id": out["id"]}, out
    raise ValueError(f"Unknown hr certificate write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.certificate-baseplates.update":
        listing = services.list_certificate_baseplates(actor)
        for item in listing["items"]:
            if item["id"] == reference["baseplate_id"]:
                return item
        raise ValueError(f"Baseplate not found during replay: {reference['baseplate_id']}")
    if command_id == "hr.certificate-templates.update":
        return services.get_certificate_template_detail(actor, reference["template_id"])
    if command_id == "hr.certificate-templates.delete":
        return {
            "deleted": True,
            "template_id": reference["template_id"],
            "code": str(reference.get("code") or ""),
            "name": str(reference.get("name") or ""),
        }
    if command_id == "hr.certificate-applications.create":
        from django.core.exceptions import PermissionDenied

        from modules.iam import services as iam

        from .models import CertificateApplication
        from .use_cases.certificate_dispatch import (
            _can_access_salary_cert_for_person,
            _can_hr_view_certificates,
            _is_application_salary_certificate,
            _serialize_application,
        )
        from .use_cases.contract_batch_dispatch import (
            _assert_person_visible,
            _visible_people_scope_and_qs,
        )

        if not _can_hr_view_certificates(actor):
            raise PermissionDenied
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        app = CertificateApplication.objects.select_related("person").get(
            pk=reference["application_id"]
        )
        _assert_person_visible(visible_people_qs, app.person_id)
        if _is_application_salary_certificate(app) and not _can_access_salary_cert_for_person(
            actor, app.person_id
        ):
            raise PermissionDenied("缺少查看人员薪资权限（hr.view_person_salary）")
        names = iam.user_display_names({app.created_by_id} if app.created_by_id else set())
        return _serialize_application(app, names)
    if command_id == "hr.certificate-batches.dispatch":
        return services.get_certificate_batch_detail(actor, reference["batch_id"])
    if command_id == "hr.certificate-records.resignation-trigger":
        from .use_cases.certificate_dispatch import _require_issue_certificates
        from .use_cases.contract_batch_dispatch import (
            _assert_person_visible,
            _visible_people_scope_and_qs,
        )

        _require_issue_certificates(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        if reference.get("person_id") is not None:
            _assert_person_visible(visible_people_qs, int(reference["person_id"]))
        rec_id = reference.get("record_id")
        if rec_id is not None:
            rec = services.get_certificate_record_detail(actor, int(rec_id))
            return {
                "triggered": bool(reference.get("triggered")),
                "deduplicated": bool(reference.get("deduplicated")),
                "reason": str(reference.get("reason") or ""),
                "record_id": rec["id"],
                "status": rec["status"],
            }
        return {
            "triggered": bool(reference.get("triggered")),
            "deduplicated": bool(reference.get("deduplicated")),
            "reason": str(reference.get("reason") or ""),
            "record_id": None,
            "status": str(reference.get("status") or ""),
        }
    if command_id in {
        "hr.certificate-records.query-delivery",
        "hr.certificate-records.retry-delivery",
        "hr.certificate-records.reverify",
    }:
        return services.get_certificate_record_detail(actor, reference["record_id"])
    raise ValueError(f"Unknown hr certificate write result: {command_id}")
