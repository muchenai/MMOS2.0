"""MMOS 2.18.0 闭环 B CLI 适配器（9 条命令）：模板选项、批量发合同、预览、台账与认领。"""

from __future__ import annotations

from typing import Literal

from django.http import HttpResponse
from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    read_spec,
    strict_input_from,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .contract_dispatch_schemas import (
    ContractBatchDispatchIn,
    ContractBatchPreflightIn,
    ContractBatchPreflightOut,
    ContractBatchPreviewPdfIn,
    ContractBatchTemplateOptionsOut,
    ContractDispatchBatchDetailOut,
    ContractDispatchBatchListOut,
    ContractSigningCancelIn,
    ContractSigningCancelOut,
    ContractSigningUrlOut,
    ExternalFadadaClaimIn,
    ExternalFadadaClaimOut,
    ResolveBatchPeopleIn,
    ResolveBatchPeopleOut,
)

_PREFIX = "/api/v1/hr/"


class BinaryPreviewOut(Schema):
    content_type: str = "application/pdf"
    filename: str = ""
    size: int = 0


class ContractBatchTemplateOptionsInput(StrictSchema):
    pass


class ContractBatchListInput(StrictSchema):
    entry_source: Literal["ONBOARDING_LIST", "RENEWAL_LIST", "CONTRACT_MANAGEMENT"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class ContractBatchDetailInput(StrictSchema):
    batch_id: PositiveId
    item_status: (
        Literal[
            "QUEUED",
            "RENDERING",
            "SENT_TO_FADADA",
            "SIGNED",
            "FAILED",
            "NEEDS_REVIEW",
            "SKIPPED",
        ]
        | None
    ) = None


class ContractSigningUrlInput(StrictSchema):
    contract_id: PositiveId


ContractSigningCancelCliInput = strict_input_from(
    "ContractSigningCancelCliInput",
    ContractSigningCancelIn,
    extra_fields={"contract_id": (PositiveId, ...)},
)


class ContractBatchItemActionInput(StrictSchema):
    batch_id: PositiveId
    item_id: PositiveId


ContractBatchPreflightCliInput = strict_input_from(
    "ContractBatchPreflightCliInput",
    ContractBatchPreflightIn,
)
ContractBatchPreviewPdfCliInput = strict_input_from(
    "ContractBatchPreviewPdfCliInput",
    ContractBatchPreviewPdfIn,
)
ContractBatchDispatchCliInput = strict_input_from(
    "ContractBatchDispatchCliInput",
    ContractBatchDispatchIn,
)
ExternalFadadaClaimCliInput = strict_input_from(
    "ExternalFadadaClaimCliInput",
    ExternalFadadaClaimIn,
)
ResolveBatchPeopleCliInput = strict_input_from(
    "ResolveBatchPeopleCliInput",
    ResolveBatchPeopleIn,
)


SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "hr.contract-batches.template-options",
        "hr:contract-batch:read",
        ContractBatchTemplateOptionsInput,
        ContractBatchTemplateOptionsOut,
        f"GET {_PREFIX}contract-batches/template-options",
        domain="hr",
        group="hr",
        title_zh="查询可用于批量发合同的已发布模板选项",
        pagination_mode="none",
    ),
    read_spec(
        "hr.contract-batches.preflight",
        "hr:contract-batch:read",
        ContractBatchPreflightCliInput,
        ContractBatchPreflightOut,
        f"POST {_PREFIX}contract-batches/preflight",
        domain="hr",
        group="hr",
        title_zh="批量发合同预检与规则字段解析",
    ),
    OperationSpec(
        "hr.contract-batches.preview-pdf",
        ("hr", "contract-batches", "preview-pdf"),
        "hr:contract-batch:read",
        ContractBatchPreviewPdfCliInput,
        BinaryPreviewOut,
        f"POST {_PREFIX}contract-batches/preview-pdf",
        domain="hr",
        group="hr",
        title_zh="渲染批量发合同首人样例预览 PDF",
        transport="download",
        binary_spec={"max_bytes": 30 * 1024 * 1024},
    ),
    write_spec(
        "hr.contract-batches.dispatch",
        "hr:contract-batch:dispatch",
        ContractBatchDispatchCliInput,
        ContractDispatchBatchDetailOut,
        f"POST {_PREFIX}contract-batches/dispatch",
        domain="hr",
        group="hr",
        title_zh="确认并异步批量发送法大大电子合同",
    ),
    read_spec(
        "hr.contract-batches.list",
        "hr:contract-batch:read",
        ContractBatchListInput,
        ContractDispatchBatchListOut,
        f"GET {_PREFIX}contract-batches",
        domain="hr",
        group="hr",
        title_zh="分页查询合同批量发送批次列表",
        pagination_mode="none",
    ),
    read_spec(
        "hr.contract-batches.get",
        "hr:contract-batch:read",
        ContractBatchDetailInput,
        ContractDispatchBatchDetailOut,
        f"GET {_PREFIX}contract-batches/{{batch_id}}",
        domain="hr",
        group="hr",
        title_zh="查询单个合同批量发送批次及逐人明细",
    ),
    write_spec(
        "hr.contract-batches.items.retry",
        "hr:contract-batch:dispatch",
        ContractBatchItemActionInput,
        ContractDispatchBatchDetailOut,
        f"POST {_PREFIX}contract-batches/{{batch_id}}/items/{{item_id}}/retry",
        domain="hr",
        group="hr",
        title_zh="对批量发单中明确失败且未建任务的明细执行受控单条重试",
    ),
    write_spec(
        "hr.contract-batches.items.rollback-source",
        "hr:contract-batch:dispatch",
        ContractBatchItemActionInput,
        ContractDispatchBatchDetailOut,
        f"POST {_PREFIX}contract-batches/{{batch_id}}/items/{{item_id}}/rollback-source",
        domain="hr",
        group="hr",
        title_zh="将失败发单明细关联的实习留任或兼职申请安全退回可重发状态",
    ),
    write_spec(
        "hr.contracts.claim-external-fadada",
        "hr:contract-batch:dispatch",
        ExternalFadadaClaimCliInput,
        ExternalFadadaClaimOut,
        f"POST {_PREFIX}contracts/claim-external-fadada",
        domain="hr",
        group="hr",
        title_zh="三要素核验认领外部法大大签署任务",
    ),
    write_spec(
        "hr.contracts.signing-url",
        "hr:contract-batch:dispatch",
        ContractSigningUrlInput,
        ContractSigningUrlOut,
        f"POST {_PREFIX}contracts/{{contract_id}}/signing-url",
        domain="hr",
        group="hr",
        title_zh="获取在途法大大合同员工 H5 催签链接",
    ),
    write_spec(
        "hr.contracts.cancel",
        "hr:contract-batch:dispatch",
        ContractSigningCancelCliInput,
        ContractSigningCancelOut,
        f"POST {_PREFIX}contracts/{{contract_id}}/cancel",
        domain="hr",
        group="hr",
        title_zh="一键撤销在途法大大合同签署任务",
    ),
    read_spec(
        "hr.contract-batches.resolve-people",
        "hr:contract-batch:read",
        ResolveBatchPeopleCliInput,
        ResolveBatchPeopleOut,
        f"POST {_PREFIX}contract-batches/resolve-people",
        domain="hr",
        group="hr",
        title_zh="搜索或批量粘贴解析待发合同人员名单",
    ),
)

COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-batches.template-options":
        return services.list_dispatchable_contract_template_options(actor)
    if command_id == "hr.contract-batches.preflight":
        return services.preflight_contract_batch(actor, params)
    if command_id == "hr.contract-batches.list":
        return services.list_contract_batches(actor, **params)
    if command_id == "hr.contract-batches.get":
        return services.get_contract_batch_detail(
            actor,
            params["batch_id"],
            item_status=params.get("item_status"),
        )
    if command_id == "hr.contract-batches.resolve-people":
        return services.resolve_contract_batch_people(actor, params)
    raise ValueError(f"Unknown hr contract-batch read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-batches.preview-pdf":
        pdf_bytes, page_count, fingerprint, sample_person_id, sample_item_key = (
            services.preview_contract_batch_pdf(actor, params)
        )
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = 'inline; filename="contract-batch-sample-preview.pdf"'
        response["X-MMOS-Pdf-Pages"] = str(page_count)
        response["X-MMOS-Preview-Fingerprint"] = fingerprint
        if sample_person_id is not None:
            response["X-MMOS-Sample-Person-Id"] = str(sample_person_id)
        if sample_item_key:
            response["X-MMOS-Sample-Item-Key"] = sample_item_key
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    raise ValueError(f"Unknown hr contract-batch download: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-batches.dispatch":
        out = services.dispatch_contract_batch(actor, params)
        return {"batch_id": out["id"]}, out
    if command_id == "hr.contract-batches.items.retry":
        out = services.retry_contract_batch_item(actor, params["batch_id"], params["item_id"])
        return {"batch_id": out["id"]}, out
    if command_id == "hr.contract-batches.items.rollback-source":
        out = services.rollback_contract_batch_item_source(
            actor, params["batch_id"], params["item_id"]
        )
        return {"batch_id": out["id"]}, out
    if command_id == "hr.contracts.claim-external-fadada":
        out = services.claim_external_fadada_contract(actor, params)
        return {
            "contract_id": out["contract_id"],
            "person_id": out["person_id"],
            "sign_task_id": out["sign_task_id"],
            "company_id": out["company_id"],
            "archived": bool(out["archived"]),
            "render_mode": out["render_mode"],
        }, out
    if command_id == "hr.contracts.signing-url":
        out = services.get_contract_signing_url(actor, params["contract_id"])
        # Never persist ephemeral signing URLs in command execution receipts
        return {"contract_id": out["contract_id"]}, out
    if command_id == "hr.contracts.cancel":
        out = services.cancel_fadada_contract(actor, params["contract_id"], reason=params["reason"])
        return {
            "contract_id": out["contract_id"],
            "task_id": out["task_id"],
            "state": out["state"],
            "provider_status": out["provider_status"],
            "already_revoked_remotely": bool(out["already_revoked_remotely"]),
        }, out
    raise ValueError(f"Unknown hr contract-batch write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import EmploymentContract

    if command_id in {
        "hr.contract-batches.dispatch",
        "hr.contract-batches.items.retry",
        "hr.contract-batches.items.rollback-source",
    }:
        return services.get_contract_batch_detail(actor, reference["batch_id"])
    if command_id == "hr.contracts.claim-external-fadada":
        contract = EmploymentContract.objects.filter(pk=reference["contract_id"]).first()
        state = (
            str((contract.details or {}).get("state") or "launched")
            if contract is not None
            else "launched"
        )
        return {
            "contract_id": reference["contract_id"],
            "person_id": reference["person_id"],
            "sign_task_id": reference["sign_task_id"],
            "company_id": reference["company_id"],
            "state": state,
            "archived": state == "archived" or bool(reference.get("archived")),
            "render_mode": str(reference.get("render_mode") or "external_claimed"),
        }
    if command_id == "hr.contracts.signing-url":
        return services.get_contract_signing_url(actor, reference["contract_id"])
    if command_id == "hr.contracts.cancel":
        return {
            "contract_id": reference["contract_id"],
            "task_id": str(reference.get("task_id") or ""),
            "state": str(reference.get("state") or "revoked"),
            "provider_status": str(reference.get("provider_status") or "revoked"),
            "already_revoked_remotely": bool(reference.get("already_revoked_remotely")),
        }
    raise ValueError(f"Unknown hr contract-batch write result: {command_id}")
