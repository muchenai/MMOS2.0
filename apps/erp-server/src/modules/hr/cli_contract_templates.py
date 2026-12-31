"""MMOS 2.18.0 闭环 A CLI 适配器：合同模板库、发送规则与签约主体电子签配置（17 条命令）。"""

from __future__ import annotations

from io import BytesIO
from typing import Literal

from django.http import FileResponse, HttpResponse
from ninja import Schema
from pydantic import Field

from erp_server.business import NonEmpty, PositiveId, StrictSchema
from erp_server.cli_helpers import (
    IDEMPOTENCY_KEY_SCHEMA,
    EmptyInput,
    read_spec,
    strict_input_from,
    to_json_safe,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .contract_template_schemas import (
    ContractDispatchRuleCreateIn,
    ContractDispatchRuleListOut,
    ContractDispatchRuleOut,
    ContractDispatchRuleSimulateIn,
    ContractDispatchRuleSimulateOut,
    ContractDispatchRuleToggleIn,
    ContractDispatchRuleUpdateIn,
    ContractSigningEntityCreateIn,
    ContractSigningEntityListOut,
    ContractSigningEntityOut,
    ContractSigningEntityUpdateIn,
    ContractSigningEntityVerifyOut,
    ContractTemplateDeleteIn,
    ContractTemplateDeleteOut,
    ContractTemplateDetailOut,
    ContractTemplatePageOut,
    ContractTemplatePreviewIn,
    ContractTemplateUpdateIn,
    ContractVariableCatalogOut,
)

_PREFIX = "/api/v1/hr/"


class BinaryDownloadOut(Schema):
    content_type: str = "application/octet-stream"
    filename: str = ""
    size: int = 0


class ContractTemplateListInput(StrictSchema):
    status: Literal["DRAFT", "PUBLISHED", "DISABLED"] | None = None
    contract_type: str | None = None
    keyword: str | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ContractTemplateIdInput(StrictSchema):
    template_id: PositiveId


class ContractTemplateCreateCliInput(StrictSchema):
    code: NonEmpty
    name: NonEmpty
    contract_type: NonEmpty
    signing_order: Literal["EMPLOYEE_FIRST", "COMPANY_FIRST"] = "EMPLOYEE_FIRST"
    enable_cross_page_seal: bool = False
    allow_manual_select: bool = True
    cross_page_seal_config_json: str = ""
    sign_anchors_json: str = ""
    default_term_config_json: str = ""
    field_mappings_json: str = ""
    change_note: str = ""


ContractTemplateUpdateCliInput = strict_input_from(
    "ContractTemplateUpdateCliInput",
    ContractTemplateUpdateIn,
    extra_fields={"template_id": (PositiveId, ...)},
)

ContractTemplateDeleteCliInput = strict_input_from(
    "ContractTemplateDeleteCliInput",
    ContractTemplateDeleteIn,
    extra_fields={"template_id": (PositiveId, ...)},
)


class ContractTemplateVersionUploadCliInput(StrictSchema):
    template_id: PositiveId
    change_note: str = ""
    publish_immediately: bool = False
    field_mappings_json: str = ""


class ContractTemplateVersionDownloadInput(StrictSchema):
    template_id: PositiveId
    version_id: PositiveId


ContractTemplateVersionPreviewCliInput = strict_input_from(
    "ContractTemplateVersionPreviewCliInput",
    ContractTemplatePreviewIn,
    extra_fields={
        "template_id": (PositiveId, ...),
        "version_id": (PositiveId, ...),
    },
)


class ContractDispatchRuleListInput(StrictSchema):
    scene: Literal["ONBOARDING", "RENEWAL", "CONVERSION"] | None = None
    is_enabled: bool | None = None
    template_id: PositiveId | None = None


ContractDispatchRuleUpdateCliInput = strict_input_from(
    "ContractDispatchRuleUpdateCliInput",
    ContractDispatchRuleUpdateIn,
    extra_fields={"rule_id": (PositiveId, ...)},
)

ContractDispatchRuleToggleCliInput = strict_input_from(
    "ContractDispatchRuleToggleCliInput",
    ContractDispatchRuleToggleIn,
    extra_fields={"rule_id": (PositiveId, ...)},
)

ContractSigningEntityUpdateCliInput = strict_input_from(
    "ContractSigningEntityUpdateCliInput",
    ContractSigningEntityUpdateIn,
    extra_fields={"config_id": (PositiveId, ...)},
)


class ContractSigningEntityIdInput(StrictSchema):
    config_id: PositiveId


SPECS: tuple[OperationSpec, ...] = (
    # 1. 合同模板库（8）
    read_spec(
        "hr.contract-templates.variables",
        "hr:contract-template:read",
        EmptyInput,
        ContractVariableCatalogOut,
        f"GET {_PREFIX}contract-templates/variables",
        domain="hr",
        group="hr",
        title_zh="查询合同模板白名单变量与默认签章锚点",
    ),
    read_spec(
        "hr.contract-templates.list",
        "hr:contract-template:read",
        ContractTemplateListInput,
        ContractTemplatePageOut,
        f"GET {_PREFIX}contract-templates",
        domain="hr",
        group="hr",
        title_zh="分页查询合同模板列表",
        pagination_mode="none",
    ),
    OperationSpec(
        "hr.contract-templates.create",
        ("hr", "contract-templates", "create"),
        "hr:contract-template:manage",
        ContractTemplateCreateCliInput,
        ContractTemplateDetailOut,
        f"POST {_PREFIX}contract-templates",
        domain="hr",
        group="hr",
        title_zh="新建合同模板并上传 v1 Word 底稿",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    read_spec(
        "hr.contract-templates.get",
        "hr:contract-template:read",
        ContractTemplateIdInput,
        ContractTemplateDetailOut,
        f"GET {_PREFIX}contract-templates/{{template_id}}",
        domain="hr",
        group="hr",
        title_zh="查看合同模板详情与不可变版本历史",
    ),
    write_spec(
        "hr.contract-templates.update",
        "hr:contract-template:manage",
        ContractTemplateUpdateCliInput,
        ContractTemplateDetailOut,
        f"PATCH {_PREFIX}contract-templates/{{template_id}}",
        domain="hr",
        group="hr",
        title_zh="更新、发布或停用合同模板配置",
    ),
    write_spec(
        "hr.contract-templates.delete",
        "hr:contract-template:manage",
        ContractTemplateDeleteCliInput,
        ContractTemplateDeleteOut,
        f"POST {_PREFIX}contract-templates/{{template_id}}/delete",
        domain="hr",
        group="hr",
        title_zh="删除从未发布且无引用的合同模板草稿",
    ),
    OperationSpec(
        "hr.contract-templates.versions.upload",
        ("hr", "contract-templates", "versions", "upload"),
        "hr:contract-template:manage",
        ContractTemplateVersionUploadCliInput,
        ContractTemplateDetailOut,
        f"POST {_PREFIX}contract-templates/{{template_id}}/versions",
        domain="hr",
        group="hr",
        title_zh="上传合同模板新版 Word 底稿（生成不可变新版本）",
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        transport="multipart",
        binary_spec={"file_field": "file", "max_bytes": 10 * 1024 * 1024, "file_optional": False},
    ),
    OperationSpec(
        "hr.contract-templates.versions.download",
        ("hr", "contract-templates", "versions", "download"),
        "hr:contract-template:read",
        ContractTemplateVersionDownloadInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}contract-templates/{{template_id}}/versions/{{version_id}}/download",
        domain="hr",
        group="hr",
        title_zh="下载指定版本合同 Word 模板底稿",
        transport="download",
        binary_spec={"max_bytes": 20 * 1024 * 1024},
    ),
    OperationSpec(
        "hr.contract-templates.versions.preview-pdf",
        ("hr", "contract-templates", "versions", "preview-pdf"),
        "hr:contract-template:read",
        ContractTemplateVersionPreviewCliInput,
        BinaryDownloadOut,
        f"POST {_PREFIX}contract-templates/{{template_id}}/versions/{{version_id}}/preview-pdf",
        domain="hr",
        group="hr",
        title_zh="模拟渲染合同模板版本预览 PDF",
        transport="download",
        binary_spec={"max_bytes": 30 * 1024 * 1024},
    ),
    # 2. 合同发送规则（5）
    read_spec(
        "hr.contract-dispatch-rules.list",
        "hr:contract-template:read",
        ContractDispatchRuleListInput,
        ContractDispatchRuleListOut,
        f"GET {_PREFIX}contract-dispatch-rules",
        domain="hr",
        group="hr",
        title_zh="查询合同多维发送规则列表",
    ),
    write_spec(
        "hr.contract-dispatch-rules.create",
        "hr:contract-template:manage",
        ContractDispatchRuleCreateIn,
        ContractDispatchRuleOut,
        f"POST {_PREFIX}contract-dispatch-rules",
        domain="hr",
        group="hr",
        title_zh="新建合同发送规则",
    ),
    write_spec(
        "hr.contract-dispatch-rules.update",
        "hr:contract-template:manage",
        ContractDispatchRuleUpdateCliInput,
        ContractDispatchRuleOut,
        f"PATCH {_PREFIX}contract-dispatch-rules/{{rule_id}}",
        domain="hr",
        group="hr",
        title_zh="更新合同发送规则",
    ),
    write_spec(
        "hr.contract-dispatch-rules.toggle",
        "hr:contract-template:manage",
        ContractDispatchRuleToggleCliInput,
        ContractDispatchRuleOut,
        f"POST {_PREFIX}contract-dispatch-rules/{{rule_id}}/toggle",
        domain="hr",
        group="hr",
        title_zh="启用或停用合同发送规则",
    ),
    read_spec(
        "hr.contract-dispatch-rules.simulate",
        "hr:contract-template:read",
        ContractDispatchRuleSimulateIn,
        ContractDispatchRuleSimulateOut,
        f"POST {_PREFIX}contract-dispatch-rules/simulate",
        domain="hr",
        group="hr",
        title_zh="模拟匹配合同发送规则",
    ),
    # 3. 签约主体电子签配置（4）
    read_spec(
        "hr.contract-signing-entities.list",
        "hr:contract-template:read",
        EmptyInput,
        ContractSigningEntityListOut,
        f"GET {_PREFIX}contract-signing-entities",
        domain="hr",
        group="hr",
        title_zh="查询签约主体电子签配置列表",
    ),
    write_spec(
        "hr.contract-signing-entities.create",
        "hr:contract-template:manage",
        ContractSigningEntityCreateIn,
        ContractSigningEntityOut,
        f"POST {_PREFIX}contract-signing-entities",
        domain="hr",
        group="hr",
        title_zh="新增签约主体电子签配置",
    ),
    write_spec(
        "hr.contract-signing-entities.update",
        "hr:contract-template:manage",
        ContractSigningEntityUpdateCliInput,
        ContractSigningEntityOut,
        f"PATCH {_PREFIX}contract-signing-entities/{{config_id}}",
        domain="hr",
        group="hr",
        title_zh="更新签约主体电子签配置",
    ),
    write_spec(
        "hr.contract-signing-entities.verify",
        "hr:contract-template:manage",
        ContractSigningEntityIdInput,
        ContractSigningEntityVerifyOut,
        f"POST {_PREFIX}contract-signing-entities/{{config_id}}/verify",
        domain="hr",
        group="hr",
        title_zh="执行签约主体法大大连通性校验",
    ),
)

COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)
UPLOAD_COMMAND_IDS = frozenset(
    {"hr.contract-templates.create", "hr.contract-templates.versions.upload"}
)


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-templates.variables":
        return services.get_contract_template_variables(actor)
    if command_id == "hr.contract-templates.list":
        return services.list_contract_templates(actor, **params)
    if command_id == "hr.contract-templates.get":
        return services.get_contract_template_detail(actor, params["template_id"])
    if command_id == "hr.contract-dispatch-rules.list":
        return services.list_contract_dispatch_rules(actor, **params)
    if command_id == "hr.contract-dispatch-rules.simulate":
        return services.simulate_contract_dispatch_rule(actor, params)
    if command_id == "hr.contract-signing-entities.list":
        return services.list_contract_signing_entities(actor)
    raise ValueError(f"Unknown hr contract-template read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-templates.versions.download":
        content, file_name = services.download_contract_template_version(
            actor, params["template_id"], params["version_id"]
        )
        response = FileResponse(
            BytesIO(content),
            as_attachment=True,
            filename=file_name,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Cache-Control"] = "private, no-store"
        return response
    if command_id == "hr.contract-templates.versions.preview-pdf":
        rendered = services.preview_contract_template_version_pdf(
            actor,
            params["template_id"],
            params["version_id"],
            person_id=params.get("person_id"),
            field_overrides=params.get("field_overrides"),
        )
        response = HttpResponse(rendered["pdf_bytes"], content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{rendered["file_name"]}"'
        response["X-MMOS-Pdf-Pages"] = str(rendered["page_count"])
        response["X-MMOS-Pdf-Cache-Hit"] = "1" if rendered["cache_hit"] else "0"
        response["Cache-Control"] = "private, no-store"
        return response
    raise ValueError(f"Unknown hr contract-template download: {command_id}")


def handle_upload_with_reference(actor, command_id: str, params: dict, *, upload):
    from . import services

    if command_id == "hr.contract-templates.create":
        out = services.create_contract_template(
            actor,
            code=params["code"],
            name=params["name"],
            contract_type=params["contract_type"],
            uploaded_file=upload,
            signing_order=params.get("signing_order", "EMPLOYEE_FIRST"),
            enable_cross_page_seal=bool(params.get("enable_cross_page_seal", False)),
            allow_manual_select=bool(params.get("allow_manual_select", True)),
            cross_page_seal_config_raw=params.get("cross_page_seal_config_json", ""),
            sign_anchors_raw=params.get("sign_anchors_json", ""),
            default_term_config_raw=params.get("default_term_config_json", ""),
            field_mappings_raw=params.get("field_mappings_json", ""),
            change_note=params.get("change_note", ""),
        )
        return {"template_id": out["id"]}, out
    if command_id == "hr.contract-templates.versions.upload":
        out = services.upload_contract_template_version(
            actor,
            params["template_id"],
            uploaded_file=upload,
            change_note=params.get("change_note", ""),
            publish_immediately=bool(params.get("publish_immediately", False)),
            field_mappings_raw=params.get("field_mappings_json", ""),
        )
        return {"template_id": out["id"]}, out
    raise ValueError(f"Unknown hr contract-template upload: {command_id}")


def handle_upload_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in UPLOAD_COMMAND_IDS:
        return services.get_contract_template_detail(actor, reference["template_id"])
    raise ValueError(f"Unknown hr contract-template upload result: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-templates.update":
        body = {k: v for k, v in params.items() if k != "template_id"}
        out = services.update_contract_template(actor, params["template_id"], body)
        return {"template_id": out["id"]}, out
    if command_id == "hr.contract-templates.delete":
        out = services.delete_contract_template_draft(
            actor, params["template_id"], reason=params["reason"]
        )
        return {
            "template_id": out["template_id"],
            "code": out["code"],
            "name": out["name"],
        }, out
    if command_id == "hr.contract-dispatch-rules.create":
        out = services.create_contract_dispatch_rule(actor, params)
        return {"rule_id": out["id"]}, out
    if command_id == "hr.contract-dispatch-rules.update":
        body = {k: v for k, v in params.items() if k != "rule_id"}
        out = services.update_contract_dispatch_rule(actor, params["rule_id"], body)
        return {"rule_id": out["id"]}, out
    if command_id == "hr.contract-dispatch-rules.toggle":
        out = services.toggle_contract_dispatch_rule(
            actor,
            params["rule_id"],
            is_enabled=params["is_enabled"],
            reason=params.get("reason", ""),
        )
        return {"rule_id": out["id"]}, out
    if command_id == "hr.contract-signing-entities.create":
        out = services.create_contract_signing_entity(actor, params)
        return {"config_id": out["id"]}, out
    if command_id == "hr.contract-signing-entities.update":
        body = {k: v for k, v in params.items() if k != "config_id"}
        out = services.update_contract_signing_entity(actor, params["config_id"], body)
        return {"config_id": out["id"]}, out
    if command_id == "hr.contract-signing-entities.verify":
        out = services.verify_contract_signing_entity(actor, params["config_id"])
        return {
            "config_id": params["config_id"],
            "ok": bool(out["ok"]),
            "code": str(out["code"]),
            "message": str(out["message"]),
            "steps": to_json_safe(out["steps"]),
        }, out
    raise ValueError(f"Unknown hr contract-template write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.contract-templates.update":
        return services.get_contract_template_detail(actor, reference["template_id"])
    if command_id == "hr.contract-templates.delete":
        return {
            "deleted": True,
            "template_id": reference["template_id"],
            "code": str(reference.get("code") or ""),
            "name": str(reference.get("name") or ""),
        }
    if command_id in {
        "hr.contract-dispatch-rules.create",
        "hr.contract-dispatch-rules.update",
        "hr.contract-dispatch-rules.toggle",
    }:
        listing = services.list_contract_dispatch_rules(actor)
        for item in listing["items"]:
            if item["id"] == reference["rule_id"]:
                return item
        raise ValueError(f"Rule not found during replay: {reference['rule_id']}")
    if command_id in {
        "hr.contract-signing-entities.create",
        "hr.contract-signing-entities.update",
    }:
        listing = services.list_contract_signing_entities(actor)
        for item in listing["items"]:
            if item["id"] == reference["config_id"]:
                return item
        raise ValueError(f"Entity config not found during replay: {reference['config_id']}")
    if command_id == "hr.contract-signing-entities.verify":
        listing = services.list_contract_signing_entities(actor)
        for item in listing["items"]:
            if item["id"] == reference["config_id"]:
                return {
                    "entity": item,
                    "ok": bool(reference.get("ok")),
                    "code": str(reference.get("code") or ""),
                    "message": str(reference.get("message") or ""),
                    "steps": list(reference.get("steps") or []),
                }
        raise ValueError(f"Entity config not found during replay: {reference['config_id']}")
    raise ValueError(f"Unknown hr contract-template write result: {command_id}")
