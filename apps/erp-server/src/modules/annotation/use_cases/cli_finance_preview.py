"""Finance-only previews reuse domain validation and existing lock order."""

import hashlib
import json
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from erp_server.command_contracts import SensitivePreview
from modules.integration.services import inspect_file_reference
from modules.organization.services import lock_structure_mutation

from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    BillingApplication,
    BillingApplicationMember,
    Customer,
    Project,
)
from ..models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
)
from ..models.cash_journal import CashJournalAllocation, CashJournalEntry
from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceipt,
    SettlementReceivable,
)
from . import group_invoices, settlements
from .access import check_url, project_for_actor
from .billing_closure import financial_status_allowed
from .operations import cash_business_links, cash_commands, cash_queries, invoice_receipts
from .settlement_access import require_operation

ZERO = Decimal("0.00")


def authorize_plan(actor, command_id, params, impact):
    """Authorize saved and current associations without first-write eligibility checks."""
    from django.core.exceptions import PermissionDenied

    from .acceptance_groups import group_members, require_group_access
    from .project_read_authorization import ProjectReadAuthorization
    from .settlement_access import operation_rows

    project_ids = set(impact["project_ids"])
    invoice_ids = set()
    debt_ids = {
        line["receivable_id"] for line in params.get("allocations", []) if "receivable_id" in line
    }
    if "project_id" in params:
        project_ids.add(params["project_id"])
    if "group_id" in params:
        group = get_object_or_404(AcceptanceApprovalGroup, pk=params["group_id"])
        require_group_access(actor, group_members(group), finance=True)
    for line in params.get("allocations", []):
        if "batch_id" in line:
            project_ids.add(get_object_or_404(AcceptanceBatch, pk=line["batch_id"]).project_id)
    if "invoice_id" in params:
        invoice_ids.add(params["invoice_id"])
    if command_id == "settlement.invoice.register-receipt":
        debt_ids.update(
            SettlementReceivable.objects.filter(
                invoice_allocation__invoice_id=params["invoice_id"]
            ).values_list("pk", flat=True)
        )
    if command_id.startswith("settlement.income.") or command_id.endswith("register-receipt"):
        cash_queries._authorize(actor)
    if "cash_entry_id" in params:
        entry = get_object_or_404(CashJournalEntry, pk=params["cash_entry_id"])
        for line in entry.allocations.filter(is_active=True):
            if not line.receivable_id or line.finance_approval_id:
                raise PermissionDenied
            debt_ids.add(line.receivable_id)
    authorization = ProjectReadAuthorization(actor)
    for debt_id in debt_ids:
        debt = get_object_or_404(
            operation_rows(
                actor,
                SettlementReceivable.objects.all(),
                "annotation.view_settlement_receivable",
                "project__pm_id",
                authorization=authorization,
            ),
            pk=debt_id,
        )
        project_ids.add(debt.project_id)
        invoice_ids.add(debt.invoice_allocation.invoice_id)
    for invoice_id in invoice_ids:
        get_object_or_404(
            group_invoices.group_invoice_rows(actor, authorization=authorization), pk=invoice_id
        )
    for project_id in project_ids:
        project = project_for_actor(actor, project_id)
        require_operation(actor, project, "annotation.view_settlement_invoice")
    if "invoice_file_id" in params:
        owner_id = params.get("project_id")
        if owner_id is None:
            owner_id = get_object_or_404(
                AcceptanceBatch, pk=params["allocations"][0]["batch_id"]
            ).project_id
        inspect_file_reference(actor, params["invoice_file_id"], project_id=owner_id, write=False)


def _rows(query, lock):
    return query.select_for_update() if lock else query


def _project(actor, pk, operation, *, lock):
    project = project_for_actor(actor, pk, lock=lock)
    require_operation(actor, project, "annotation.view_settlement_invoice")
    require_operation(actor, project, operation)
    if not financial_status_allowed(project):
        raise HttpError(409, "项目当前不允许财务处理")
    return project


def _group(actor, pk, operation, *, lock):
    if lock:
        return group_invoices._lock_group(actor, pk, operation)
    group = get_object_or_404(AcceptanceApprovalGroup, pk=pk)
    ids = sorted(set(group.members.values_list("batch__project_id", flat=True)))
    if not ids:
        raise HttpError(409, "验收组没有有效分项")
    for project_id in ids:
        _project(actor, project_id, operation, lock=False)
    batches = {b.pk: b for b in AcceptanceBatch.objects.filter(approval_group_member__group=group)}
    return group, get_object_or_404(AcceptanceGroupHandoff, group=group), batches


def income_entry(actor, pk, *, lock=False, write=False):
    from django.core.exceptions import PermissionDenied

    from .project_read_authorization import ProjectReadAuthorization
    from .settlement_access import operation_rows

    entry = get_object_or_404(_rows(CashJournalEntry.objects, lock), pk=pk)
    if (
        entry.source_kind == "LEGACY"
        or entry.status != "ACTIVE"
        or entry.is_opening
        or entry.original_entry_id
        or entry.expense != ZERO
        or entry.inclusion_state != "POSTED"
        or entry.income <= ZERO
    ):
        raise HttpError(409, "仅支持已核对的有效实际收入")
    lines = list(
        entry.allocations.filter(is_active=True)
        .select_related("receivable__project", "receivable__invoice_allocation__invoice")
        .order_by("pk")
    )
    authorization = ProjectReadAuthorization(actor)
    readable = group_invoices.group_invoice_rows(actor, authorization=authorization).values("pk")
    for line in lines:
        if not line.receivable_id or line.finance_approval_id:
            raise HttpError(409, "收入包含未核对的业务关联")
        debt = line.receivable
        project_for_actor(actor, debt.project_id)
        for permission in (
            "annotation.view_settlement_invoice",
            "annotation.view_settlement_receivable",
        ):
            require_operation(actor, debt.project, permission)
        if not SettlementInvoice.objects.filter(
            pk=debt.invoice_allocation.invoice_id, pk__in=readable
        ).exists():
            raise PermissionDenied
        if not operation_rows(
            actor,
            SettlementReceivable.objects.filter(pk=debt.pk),
            "annotation.view_settlement_receivable",
            "project__pm_id",
            authorization=authorization,
        ).exists():
            raise PermissionDenied
        if write:
            for permission in (
                "annotation.create_settlement_receipt",
                "annotation.allocate_settlement_receipt",
            ):
                require_operation(actor, debt.project, permission)
    return entry, lines


def _facts(project_ids, *, group_id=None, entry_id=None, invoice_ids=()):
    """Hash full local ledger facts so confidential snapshots never leave the domain."""
    application_ids = SettlementInvoice.objects.filter(pk__in=invoice_ids).values(
        "billing_application_id"
    )
    group_ids = set(
        SettlementInvoice.objects.filter(pk__in=invoice_ids, group__isnull=False).values_list(
            "group_id", flat=True
        )
    )
    if group_id:
        group_ids.add(group_id)
    project_ids = sorted(
        set(project_ids)
        | set(
            AcceptanceApprovalMember.objects.filter(group_id__in=group_ids).values_list(
                "batch__project_id", flat=True
            )
        )
    )
    invoices = SettlementInvoice.objects.filter(
        Q(allocations__batch__project_id__in=project_ids) | Q(pk__in=invoice_ids)
    ).distinct()
    queries = {
        "applications": BillingApplication.objects.filter(pk__in=application_ids),
        "application_members": BillingApplicationMember.objects.filter(
            application_id__in=application_ids
        ),
        "projects": Project.objects.filter(pk__in=project_ids),
        "customers": Customer.objects.filter(
            pk__in=Project.objects.filter(pk__in=project_ids).values("customer_id")
        ),
        "batches": AcceptanceBatch.objects.filter(project_id__in=project_ids),
        "requests": AcceptanceBillingRequest.objects.filter(project_id__in=project_ids),
        "invoices": invoices,
        "invoice_allocations": InvoiceAllocation.objects.filter(invoice__in=invoices),
        "receivables": SettlementReceivable.objects.filter(project_id__in=project_ids),
        "receipts": SettlementReceipt.objects.filter(project_id__in=project_ids),
        "receipt_allocations": ReceiptAllocation.objects.filter(
            receivable__project_id__in=project_ids
        ),
        "cash_allocations": CashJournalAllocation.objects.filter(
            Q(receivable__project_id__in=project_ids) | Q(entry_id=entry_id), is_active=True
        ),
        "cash_entries": CashJournalEntry.objects.filter(
            Q(allocations__is_active=True, allocations__receivable__project_id__in=project_ids)
            | Q(pk=entry_id)
        ).distinct(),
    }
    if group_ids:
        queries.update(
            group=AcceptanceApprovalGroup.objects.filter(pk__in=group_ids),
            members=AcceptanceApprovalMember.objects.filter(group_id__in=group_ids),
            handoff=AcceptanceGroupHandoff.objects.filter(group_id__in=group_ids),
        )
    facts = {key: list(query.order_by("pk").values()) for key, query in queries.items()}
    return hashlib.sha256(
        json.dumps(facts, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()


def preview(actor, command_id, params, *, lock=False):
    from ..cash_schemas import CashAllocationAppend, CashEntryCreate
    from ..cli_finance import INPUTS, RETIRED
    from ..settlement_schemas import (
        InvoiceReceiptRegister,
        SettlementGroupInvoiceCreate,
        SettlementInvoiceCreate,
    )

    if command_id in RETIRED:
        raise HttpError(409, "请通过 PMO 开票申请办理")
    canonical = (
        INPUTS[command_id].model_validate(params).model_dump(mode="json", exclude_unset=True)
    )
    from .banking.accounts import bank_account_for_cash
    from .finance_projection import require_payload

    data = dict(canonical)
    data["idempotency_key"] = "cli-preview"
    if lock:
        lock_structure_mutation()
    group_id = entry_id = None
    invoice_ids = []
    file = None
    if command_id in {"settlement.invoice.create", "settlement.group-invoice.create"}:
        schema = (
            SettlementInvoiceCreate
            if command_id == "settlement.invoice.create"
            else SettlementGroupInvoiceCreate
        )
        data = validated(schema, data)
        data["invoice_no"] = data["invoice_no"].strip()
        canonical["invoice_no"] = data["invoice_no"]
        if not data["invoice_no"] or data["issued_on"] > timezone.localdate():
            raise HttpError(422, "发票号码或开票日期无效")
        if data["evidence_url"]:
            check_url(data["evidence_url"])
        if command_id == "settlement.invoice.create":
            project = _project(
                actor, data["project_id"], "annotation.create_settlement_invoice", lock=lock
            )
            project_ids = [project.pk]
            file = inspect_file_reference(
                actor, data["invoice_file_id"], project_id=project.pk, purpose="INVOICE", lock=lock
            )
            settlements.validate_invoice_create(project, data, lock=lock)
        else:
            group_id = data["group_id"]
            group, handoff, batches = _group(
                actor, group_id, "annotation.create_settlement_invoice", lock=lock
            )
            requests = {
                r.batch_id: r
                for r in _rows(AcceptanceBillingRequest.objects, lock)
                .filter(batch_id__in=batches)
                .order_by("pk")
            }
            group_invoices.validate_group_invoice(group, handoff, batches, requests, data)
            owner = batches[data["allocations"][0]["batch_id"]]
            project_ids = sorted({b.project_id for b in batches.values()})
            file = inspect_file_reference(
                actor,
                data["invoice_file_id"],
                project_id=owner.project_id,
                purpose="INVOICE",
                lock=lock,
            )
            if SettlementInvoice.objects.filter(
                invoice_file_id=data["invoice_file_id"], status="ISSUED"
            ).exists():
                raise HttpError(409, "该发票文件已关联有效发票，请核对")
    elif command_id == "settlement.invoice.reverse":
        pointer = get_object_or_404(SettlementInvoice, pk=data["invoice_id"])
        group_id = pointer.group_id
        if pointer.billing_application_id:
            from .billing_applications import (
                application_members,
                lock_application,
                require_application_access,
            )

            if lock:
                _, members = lock_application(
                    actor,
                    pointer.billing_application_id,
                    operation="annotation.reverse_settlement_invoice",
                )
            else:
                members = application_members(pointer.billing_application)
                require_application_access(
                    actor, members, operation="annotation.reverse_settlement_invoice"
                )
            projects = {member.batch.project_id: member.batch.project for member in members}
        elif group_id:
            _, _, batches = _group(
                actor, group_id, "annotation.reverse_settlement_invoice", lock=lock
            )
            projects = {batch.project_id: batch.project for batch in batches.values()}
        else:
            project = _project(
                actor, pointer.project_id, "annotation.reverse_settlement_invoice", lock=lock
            )
            projects = {project.pk: project}
        project_ids = sorted(projects)
        require_payload(
            actor,
            "invoice",
            {key: value for key, value in canonical.items() if key != "invoice_id"},
            owners=tuple(project.pm_id for project in projects.values()),
            aliases={"evidence_url": "reversal_evidence_url"},
        )
        invoice = get_object_or_404(_rows(SettlementInvoice.objects, lock), pk=pointer.pk)
        settlements.validate_invoice_reverse(invoice, data)
        invoice_ids = [invoice.pk]
    elif command_id == "settlement.invoice.register-receipt":
        actor = cash_queries._authorize(actor, write=True, lock=lock, operation="create")
        invoice_id = data.pop("invoice_id")
        data = validated(InvoiceReceiptRegister, data)
        if (
            not data["payer"].strip()
            or not data["summary"].strip()
            or data["received_on"] > timezone.localdate()
        ):
            raise HttpError(422, "付款人、摘要或实际到账日期无效")
        debts = list(
            cash_business_links._income_rows(actor).filter(
                invoice_allocation__invoice_id=invoice_id
            )
        )
        invoice = get_object_or_404(
            _rows(SettlementInvoice.objects, lock), pk=invoice_id, status="ISSUED"
        )
        if not debts or len(debts) != invoice.allocations.count():
            raise HttpError(404, "未找到可登记回款的发票")
        owners = tuple(row.project.pm_id for row in debts)
        receipt_data = {
            key: value
            for key, value in canonical.items()
            if key in {"cumulative_amount", "received_on", "allocations", "version"}
        }
        require_payload(
            actor,
            "receipt",
            receipt_data,
            owners=owners,
            aliases={"cumulative_amount": "amount"},
            protocol=("receivable_id",),
        )
        require_payload(
            actor,
            "cash",
            {
                "payer": data["payer"],
                "summary": data["summary"],
                "bank_account_id": data["bank_account_id"],
                "business_date": data["received_on"],
                "income": data["cumulative_amount"],
                "allocations": data["allocations"],
            },
        )
        bank_account_for_cash(actor, data["bank_account_id"], data["received_on"])
        _, delta = invoice_receipts.validate_cumulative_receipt(invoice, debts, data)
        targets = cash_business_links.resolve_links(actor, delta, income=True, lock=lock)
        cash_business_links.validate_links(actor, targets)
        project_ids = sorted({d.project_id for d in debts})
        invoice_ids = [invoice.pk]
        group_id = invoice.group_id
    elif command_id.startswith("settlement.income."):
        append = command_id == "settlement.income.allocate"
        actor = cash_queries._authorize(
            actor, write=True, lock=lock, operation="allocate" if append else "create"
        )
        require_payload(
            actor,
            "cash",
            {key: value for key, value in canonical.items() if key != "cash_entry_id"},
        )
        existing = []
        if append:
            entry_id = data.pop("cash_entry_id")
            entry, existing = income_entry(actor, entry_id, lock=lock, write=True)
            data = cash_commands._validate(CashAllocationAppend, data)
        else:
            data.update(expense=ZERO, is_opening=False)
            data = cash_commands._validate(CashEntryCreate, data)
        targets = cash_business_links.resolve_links(
            actor, data["allocations"], income=True, lock=lock
        )
        if append:
            cash_commands.validate_append(entry, data)
        else:
            bank_account_for_cash(actor, data["bank_account_id"], data["business_date"])
            cash_commands._date_and_total(data, amount=data["income"])
        cash_business_links.validate_links(actor, targets)
        project_ids = sorted(
            {d.project_id for _, d in targets} | {line.receivable.project_id for line in existing}
        )
        invoice_ids = sorted(
            {d.invoice_allocation.invoice_id for _, d in targets}
            | {line.receivable.invoice_allocation.invoice_id for line in existing}
        )
    elif command_id == "settlement.group.complete-zero":
        group_id = data["group_id"]
        group, handoff, batches = _group(
            actor, group_id, "annotation.create_settlement_invoice", lock=lock
        )
        requests = {
            r.batch_id: r
            for r in _rows(AcceptanceBillingRequest.objects, lock)
            .filter(batch_id__in=batches)
            .order_by("pk")
        }
        raise HttpError(409, "请通过 PMO 开票申请办理")
        project_ids = sorted({b.project_id for b in batches.values()})
    else:
        raise ValueError("Unknown finance operation")
    bindings = {
        "facts_digest": _facts(
            project_ids, group_id=group_id, entry_id=entry_id, invoice_ids=invoice_ids
        )
    }
    if file:
        bindings["file"] = file
    return SensitivePreview(
        canonical, bindings, {"action": command_id, "project_ids": project_ids, **canonical}
    )
