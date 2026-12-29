"""Explicit income and invoice contracts owned by annotation."""

import hashlib
import json
from copy import deepcopy
from datetime import date

from django.db import transaction
from ninja import Schema
from pydantic import Field, create_model, field_validator
from pydantic.fields import FieldInfo

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec

from . import cash_schemas as cash
from . import settlement_schemas as settlement
from .acceptance_schemas import AcceptanceZeroComplete
from .cli_schemas import CliSettlementInvoiceOut
from .cli_writes import _strict_money
from .use_cases.settlement_scope import project_scoped_settlements


def _contract(name, source, fields, *, extra=None, nested=None):
    definitions = {}
    validators = {}
    for field in fields:
        info = deepcopy(source.model_fields[field])
        annotation = info.annotation
        if field == "income":
            info = FieldInfo.merge_field_infos(info, Field(gt=0))
            info.default = ...
        if nested and field == "allocations":
            annotation = list[nested]
            if source is cash.CashEntryCreate:
                info = FieldInfo.merge_field_infos(info, Field(min_length=1))
                info.default_factory = None
                info.default = ...
        definitions[field] = (annotation, info)
        if field in {"amount", "income", "cumulative_amount", "quantity", "unit_price", "tax_rate"}:
            validators[field + "_string"] = field_validator(
                field,
                mode="before",
                json_schema_input_type=str | None if info.default is None else str,
            )(_strict_money)
    definitions.update(extra or {})
    return create_model(name, __base__=StrictSchema, __validators__=validators, **definitions)


InvoiceLine = _contract(
    "CliInvoiceLine", settlement.SettlementInvoiceLine, ("batch_id", "amount", "due_date")
)
GroupInvoiceLine = _contract(
    "CliGroupInvoiceLine",
    settlement.SettlementGroupInvoiceLine,
    (
        "batch_id",
        "amount",
        "due_date",
        "customer_full_name",
        "taxpayer_id",
        "invoice_project_name",
        "tax_classification_code",
    ),
)
IncomeLine = _contract(
    "CliIncomeLine", settlement.SettlementReceiptLine, ("receivable_id", "amount")
)
_INVOICE_FIELDS = (
    "invoice_no",
    "issued_on",
    "amount",
    "evidence_url",
    "allocations",
    "invoice_file_id",
    "invoice_type",
    "invoice_serial_number",
    "quantity",
    "unit_price",
    "is_tax_inclusive",
    "tax_rate",
)
INPUTS = {
    "settlement.invoice.create": _contract(
        "CliInvoiceCreate",
        settlement.SettlementInvoiceCreate,
        ("project_id", *_INVOICE_FIELDS),
        nested=InvoiceLine,
    ),
    "settlement.group-invoice.create": _contract(
        "CliGroupInvoiceCreate",
        settlement.SettlementGroupInvoiceCreate,
        ("group_id", *_INVOICE_FIELDS),
        nested=GroupInvoiceLine,
    ),
    "settlement.invoice.reverse": _contract(
        "CliInvoiceReverse",
        settlement.SettlementReverse,
        ("version", "reason", "evidence_url"),
        extra={"invoice_id": (PositiveId, ...)},
    ),
    "settlement.invoice.register-receipt": _contract(
        "CliInvoiceReceiptRegister",
        settlement.InvoiceReceiptRegister,
        (
            "version",
            "cumulative_amount",
            "cash_entry_id",
            "cash_entry_version",
            "confirm_new_income",
            "received_on",
            "payer",
            "summary",
            "bank_account_id",
            "allocations",
        ),
        extra={"invoice_id": (PositiveId, ...)},
        nested=IncomeLine,
    ),
    "settlement.income.create": _contract(
        "CliIncomeCreate",
        cash.CashEntryCreate,
        (
            "business_date",
            "payer",
            "summary",
            "income",
            "remarks",
            "bank_account_id",
            "transaction_reference",
            "reference_scope",
            "allocations",
        ),
        nested=IncomeLine,
    ),
    "settlement.income.allocate": _contract(
        "CliIncomeAllocate",
        cash.CashAllocationAppend,
        ("version", "allocations"),
        extra={"cash_entry_id": (PositiveId, ...)},
        nested=IncomeLine,
    ),
    "settlement.group.complete-zero": _contract(
        "CliGroupCompleteZero",
        AcceptanceZeroComplete,
        ("reason",),
        extra={"group_id": (PositiveId, ...)},
    ),
}


class CliIncomeAllocationOut(Schema):
    field_access: dict = Field(default_factory=dict)
    receivable_id: int | None = None
    invoice_id: int | None = None
    project_id: int | None = None
    amount: str | None = None


class CliIncomeOut(Schema):
    field_access: dict = Field(default_factory=dict)
    cash_entry_id: int
    version: int
    status: str | None = None
    business_date: date | None = None
    income: str | None = None
    allocated: str | None = None
    unallocated: str | None = None
    allocations: list[CliIncomeAllocationOut]


class CliZeroGroupOut(Schema):
    group_id: int
    status: str | None = None


class DisabledInput(StrictSchema):
    pass


class DisabledOut(Schema):
    pass


def domain_key(command_id, actor_id, outer_key):
    canonical = json.dumps(
        [command_id, actor_id, outer_key],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


_PATHS = {
    "settlement.invoice.create": "settlement/invoices",
    "settlement.group-invoice.create": "settlement/invoices/from-group",
    "settlement.invoice.reverse": "settlement/invoices/{invoice_id}/reverse",
    "settlement.invoice.register-receipt": "settlement/invoices/{invoice_id}/receipts",
    "settlement.income.create": "cash-journal",
    "settlement.income.allocate": "cash-journal/{entry_id}/allocations",
    "settlement.group.complete-zero": "finance-groups/{group_id}/complete-zero",
}


_INVOICE_MIGRATION = {
    "reason": ("已有 PMO 申请时沿用，缺少时由 PMO 提交。财务按正金额申请确认客户公司、登记发票。"),
    "replacement_commands": (
        "billing-application.create",
        "finance.billing-application.confirm-company",
        "billing-application.invoice.create",
    ),
}
RETIRED = {
    "settlement.invoice.create": _INVOICE_MIGRATION,
    "settlement.group-invoice.create": _INVOICE_MIGRATION,
    "settlement.group.complete-zero": {
        "reason": "有 PMO 申请时沿用；缺少时由 PMO 提交。财务按全零申请办结，请核对申请 ID。",
        "replacement_commands": (
            "billing-application.create",
            "finance.billing-application.complete-zero",
        ),
    },
}


def operations():
    return tuple(
        OperationSpec(
            command_id=command,
            cli_path=tuple(command.split(".")),
            scope=command.replace(".", ":"),
            input_schema=schema,
            output_schema=CliIncomeOut
            if command.startswith("settlement.income.")
            else (
                CliZeroGroupOut
                if command == "settlement.group.complete-zero"
                else CliSettlementInvoiceOut
            ),
            http_reference="POST /api/v1/annotation-projects/" + _PATHS[command],
            availability="not_enabled" if command in RETIRED else "available",
            reason_code="BILLING_APPLICATION_REQUIRED" if command in RETIRED else None,
            **RETIRED.get(command, {}),
            risk="write",
            idempotency_mode="required",
            confirmation_mode="session",
            idempotency_key_schema={
                "type": "string",
                "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
                "minLength": 1,
                "maxLength": 128,
            },
            domain_idempotency_parameter=None
            if command in {"settlement.invoice.reverse", "settlement.group.complete-zero"}
            else "idempotency_key",
            domain_idempotency_mapping="sha256-command-actor-key-v1",
        )
        for command, schema in INPUTS.items()
    )


def legacy_operations():
    replacements = {
        "settlement.receipt.create": (
            "LEGACY_RECEIPT_REPLACED",
            "新增一笔实际收入用 settlement.income.create，填写 income 和应收分配明细；"
            "按发票登记已收总额用 settlement.invoice.register-receipt，cumulative_amount 为累计值。"
            "两种办理方式都需要有效的 bank_account_id，同一笔到账只选一种。",
            ("settlement.income.create", "settlement.invoice.register-receipt"),
        ),
        "settlement.receipt.allocate": (
            "LEGACY_RECEIPT_REPLACED",
            "旧回款分配已停用，请使用 settlement.income.allocate 并提供 cash_entry_id 和当前版本。",
            ("settlement.income.allocate",),
        ),
        "settlement.receipt.reverse": (
            "BUSINESS_OPERATION_UNAVAILABLE",
            "当前尚无回款冲销业务能力",
            (),
        ),
        "settlement.allocation.reverse": (
            "BUSINESS_OPERATION_UNAVAILABLE",
            "当前尚无分配冲销业务能力",
            (),
        ),
    }
    return tuple(
        OperationSpec(
            command_id=command,
            cli_path=tuple(command.split(".")),
            scope=command.replace(".", ":"),
            input_schema=DisabledInput,
            output_schema=DisabledOut,
            http_reference="",
            risk="write",
            availability="not_enabled",
            confirmation_mode="session",
            reason_code=code,
            reason=reason,
            replacement_commands=targets,
        )
        for command, (code, reason, targets) in replacements.items()
    )


def prepare(actor, command_id, params):
    from modules.integration.services import prepare_file_reference

    from .use_cases.cli_finance_preview import _group, _project

    if command_id not in {"settlement.invoice.create", "settlement.group-invoice.create"}:
        return None
    normalized = INPUTS[command_id].model_validate(params).model_dump(mode="json")
    project_id = normalized.get("project_id")
    if project_id is None:
        _, _, batches = _group(
            actor, normalized["group_id"], "annotation.create_settlement_invoice", lock=False
        )
        owner = batches.get(normalized["allocations"][0]["batch_id"])
        if owner is None:
            from ninja.errors import HttpError

            raise HttpError(409, "发票分项不属于本验收组")
        project_id = owner.project_id
    else:
        _project(actor, project_id, "annotation.create_settlement_invoice", lock=False)
    return prepare_file_reference(
        actor, normalized["invoice_file_id"], project_id=project_id, purpose="INVOICE"
    )


@transaction.atomic
@project_scoped_settlements()
def execute_prepared(actor, command_id, params, *, key, prepared):
    from . import services

    data = INPUTS[command_id].model_validate(params).model_dump(mode="json", exclude_unset=True)
    if command_id not in {"settlement.invoice.reverse", "settlement.group.complete-zero"}:
        data["idempotency_key"] = domain_key(command_id, actor.pk, key)
    if command_id == "settlement.invoice.create":
        row = services.settlement_create_invoice_prepared(actor, data, prepared=prepared)
        reference = {"invoice_id": row["id"]}
    elif command_id == "settlement.group-invoice.create":
        row = services.create_group_invoice_prepared(actor, data, prepared=prepared)
        reference = {"invoice_id": row["id"]}
    elif command_id == "settlement.invoice.reverse":
        invoice_id = data.pop("invoice_id")
        services.settlement_reverse_invoice(actor, invoice_id, data)
        reference = {"invoice_id": invoice_id}
    elif command_id == "settlement.invoice.register-receipt":
        invoice_id = data.pop("invoice_id")
        services.register_invoice_receipt(actor, invoice_id, data)
        reference = {"invoice_id": invoice_id}
    elif command_id == "settlement.income.create":
        row = services.cash_create_entry(actor, data)
        reference = {"cash_entry_id": row["id"]}
    elif command_id == "settlement.income.allocate":
        from .use_cases.cli_finance_preview import income_entry

        entry_id = data.pop("cash_entry_id")
        income_entry(actor, entry_id, write=True)
        services.cash_append_allocations(actor, entry_id, data)
        reference = {"cash_entry_id": entry_id}
    elif command_id == "settlement.group.complete-zero":
        group_id = data.pop("group_id")
        services.complete_zero_acceptance_group(actor, group_id, data)
        reference = {"group_id": group_id}
    else:
        raise ValueError("Unknown finance operation")
    return reference, result(actor, command_id, reference)


@project_scoped_settlements()
def result(actor, command_id, reference):
    from decimal import Decimal

    from . import services
    from .use_cases.cli_finance_preview import income_entry
    from .use_cases.operations.cash_queries import _authorize, money, returned_unallocated_cash

    if command_id.startswith("settlement.income."):
        _authorize(actor)
        entry, lines = income_entry(actor, reference["cash_entry_id"])
        allocated = sum((line.amount for line in lines), Decimal("0.00"))
        raw = {
            "id": entry.pk,
            "version": entry.version,
            "status": entry.status,
            "business_date": entry.business_date.isoformat(),
            "income": money(entry.income),
            "allocated": money(allocated),
            "unallocated": money(
                max(entry.income - allocated - returned_unallocated_cash(entry), Decimal("0.00"))
            ),
            "allocations": [
                {
                    "receivable_id": line.receivable_id,
                    "invoice_id": line.receivable.invoice_allocation.invoice_id,
                    "project_id": line.receivable.project_id,
                    "amount": money(line.amount),
                }
                for line in lines
            ],
        }
        from .use_cases.finance_projection import FinanceProjection

        projection = FinanceProjection(actor, value=raw)
        output = projection.row(
            "cash",
            raw,
            aliases={"allocated": "allocated_amount", "unallocated": "unallocated_amount"},
        )
        output["cash_entry_id"] = output.pop("id")
        return output
    if command_id == "settlement.group.complete-zero":
        from django.shortcuts import get_object_or_404

        from .models import AcceptanceApprovalGroup, AcceptanceBillingRequest
        from .use_cases.acceptance_groups import group_members, require_group_access

        group = get_object_or_404(AcceptanceApprovalGroup, pk=reference["group_id"])
        require_group_access(actor, group_members(group), finance=True)
        complete = (
            not AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group)
            .exclude(status="COMPLETED")
            .exists()
        )
        return {"group_id": group.pk, "status": "COMPLETED" if complete else "PENDING"}
    return services.settlement_invoice_detail(actor, reference["invoice_id"])
