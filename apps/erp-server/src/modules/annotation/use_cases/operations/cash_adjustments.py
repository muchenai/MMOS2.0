"""Audited cash commands; originals and source amounts are never overwritten."""

import json
from collections import defaultdict
from decimal import Decimal

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.services import require_finance_fields, require_finance_workspace
from modules.organization.services import lock_structure_mutation

from ...cash_adjustment_schemas import (
    CashCorrectionInput,
    CashRefundInput,
    CashReviewPreviewInput,
)
from ...cash_balance_schemas import CashOpeningConfirmInput
from ...models.banking import BankAccount
from ...models.cash_balance import CashBook, CashReconciliation
from ...models.cash_journal import CashJournalEntry, CashJournalOperation, CashJournalRevision
from ...models.settlement import ReceiptAllocation, SettlementInvoice
from ..finance_projection import FinanceProjection, finance_read, require_payload
from .cash_balance import _authorize as authorize_balance
from .cash_balance import _sources, advance_cash_book, lock_cash_book, today
from .cash_business_links import resolve_links, unprojected_income
from .cash_commands import _revision, _validate, cash_create_entry, command_hash, command_replay
from .cash_queries import _authorize, entry_snapshot, money, serialize_entry

ZERO = Decimal("0.00")
REVIEW_SALT = "cash-history-review.v1"


def require_action(actor, code):
    context = require_finance_workspace(actor)
    from modules.iam.models import User

    actor = User.objects.get(pk=actor.pk)
    if (
        context.scopes.get("annotation." + code) != "all"
        if context.granular
        else not actor.has_perm("annotation." + code)
    ):
        raise PermissionDenied("无公司资金操作权限")
    return context


def _evidence(actor, data):
    require_payload(actor, "cash", {k: data[k] for k in ("reason", "evidence_reference")})


def _original(actor, entry_id):
    _authorize(actor)
    return get_object_or_404(CashJournalEntry.objects.select_for_update(), pk=entry_id)


def _source_permissions(actor, entry, *, correcting=False, lock=True, return_ids=None):
    if entry.original_entry_id:
        _source_permissions(
            actor,
            entry.original_entry,
            lock=lock,
            return_ids=set(
                entry.allocations.filter(is_active=True).values_list("return_of_id", flat=True)
            ),
        )
    # Separate appends may share a target. Reauthorize each typed source once,
    # without changing the individual allocations or accepting legacy free text.
    sources = defaultdict(Decimal)
    returned = defaultdict(Decimal)
    selected_approvals = set()
    for line in entry.allocations.filter(is_active=True):
        if line.receivable_id:
            sources["receivable_id", line.receivable_id] += line.amount
        elif line.finance_approval_id:
            sources["finance_approval_id", line.finance_approval_id] += line.amount
            if return_ids is None or line.pk in return_ids:
                selected_approvals.add(line.finance_approval_id)
            if line.return_of_id and entry.income > ZERO:
                returned[line.finance_approval_id] += line.amount
    refunds = []
    if sources:
        typed = [{field: pk, "amount": amount} for (field, pk), amount in sources.items()]
        _authorize(actor, write=True, operation="allocate")
        require_payload(actor, "cash", dict(allocations=typed))
        if return_ids is not None:
            from modules.integration.services import require_cash_approval_release

            # Keep the original read scope for every related approval. Only
            # the selected splits must still be eligible for a new operation.
            for item in typed:
                approval_id = item.get("finance_approval_id")
                if approval_id and approval_id not in selected_approvals:
                    require_cash_approval_release(actor, approval_id, lock=lock)
            typed = [
                item
                for item in typed
                if item.get("receivable_id")
                or item.get("finance_approval_id") in selected_approvals
            ]
        targets = resolve_links(
            actor,
            typed,
            income=bool(entry.original_entry.income if entry.original_entry_id else entry.income),
            lock=lock,
            allow_revoked=not returned,
        )
        refunds = [
            (target, returned[line["finance_approval_id"]])
            for line, target in targets
            if line.get("finance_approval_id") in returned
        ]
    receipts_query = entry.receipt_projections.select_related("project")
    if lock:
        receipts_query = receipts_query.select_for_update()
    receipts = list(receipts_query)
    from ..settlement_access import require_operation

    for receipt in receipts:
        from ..billing_closure import financial_status_allowed

        if correcting and not financial_status_allowed(receipt.project):
            raise HttpError(409, "已关闭项目不允许直接资金更正，请先按业务流程重新打开结算")
        require_operation(
            actor,
            receipt.project,
            "annotation.reverse_settlement_receipt"
            if correcting
            else "annotation.allocate_settlement_receipt",
        )
        if correcting:
            require_operation(actor, receipt.project, "annotation.reverse_settlement_allocation")
            require_payload(
                actor,
                "receipt",
                dict(reason="correction", reversal_evidence_url="evidence"),
                owners=(receipt.project.pm_id,),
            )
    return receipts, refunds


def _check_refund_correction(refunds):
    for target, amount in refunds:
        # Repayment never frees disbursement quota. Other targets already deduct
        # net cash and any active expense offsets from their approved amount.
        if target["approval_type"] == "LOAN_REQUEST":
            continue
        remaining = target["unpaid_amount"]
        if remaining is None or amount > Decimal(remaining):
            message = "冲销退款将超过批准金额，请先更正占用额度的后续付款"
            if target["approval_type"] == "EXPENSE_CLAIM":
                message += "或撤销相关抵扣"
            raise HttpError(409, message)


def _returned(entry):
    return entry.returns.filter(status="ACTIVE", inclusion_state="POSTED").aggregate(
        i=Sum("income"), e=Sum("expense")
    )


def _entry_offset_total(entry):
    from ...services import loan_allocation_offset_totals

    return sum(
        loan_allocation_offset_totals(
            list(entry.allocations.filter(is_active=True).values_list("pk", flat=True))
        ).values(),
        ZERO,
    )


def remaining_return(entry):
    totals = _returned(entry)
    return (
        (entry.income or entry.expense)
        - (totals["i"] or ZERO)
        - (totals["e"] or ZERO)
        - _entry_offset_total(entry)
    )


def _loan(entry):
    return (
        entry.purpose in {"EMPLOYEE_LOAN", "COMPANY_LOAN_RECEIVED"}
        or entry.allocations.filter(
            is_active=True, finance_approval__approval_type="LOAN_REQUEST"
        ).exists()
    )


def _live(entry, version):
    if (
        entry.version != version
        or entry.status != "ACTIVE"
        or entry.inclusion_state != "POSTED"
        or entry.is_opening
    ):
        raise HttpError(409, "原流水已变更或未核实记账，请刷新后重试")


def _receipt_dependencies(receipts):
    from ...models import QuotationAdjustmentResolution

    if QuotationAdjustmentResolution.objects.filter(
        receipt_id__in=[r.pk for r in receipts]
    ).exists():
        raise HttpError(
            409, "该回款已有退款或跨项目转预收；请先核对差额处理及转入项目，不能单独冲销原流水"
        )


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_refund_entry(actor, entry_id, data):
    lock_structure_mutation()
    book = lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="create")
    data = _validate(CashRefundInput, data)
    _evidence(actor, data)
    original = _original(actor, entry_id)
    receipts, _ = _source_permissions(
        actor,
        original,
        return_ids={line["original_allocation_id"] for line in data["return_allocations"]},
    )
    digest = command_hash(dict(operation="refund", entry_id=entry_id, **data))
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(previous.entry, history=True, actor=actor)
    _live(original, data["version"])
    if original.original_entry_id:
        raise HttpError(409, "退款或归还记录不得再次退款；录错请使用资金更正")
    if not original.allocations.filter(
        is_active=True, finance_approval__isnull=False
    ).exists() and (data["kind"] == "LOAN_REPAYMENT") != _loan(original):
        raise HttpError(422, "借款必须使用实际归还，其他资金使用真实退款")
    return_targets = _return_targets(original, data)
    # Project income retains the quotation service's shared-capacity guards.
    if receipts and data["amount"] > unprojected_income(original):
        raise HttpError(409, "退款超过未关联资金；已关联应收的退款须通过报价差额处理")
    if data["amount"] <= ZERO or data["amount"] > remaining_return(original):
        raise HttpError(409, "实际归还或退款超过原流水剩余可退金额")
    if data["business_date"] < original.business_date or data["business_date"] > today():
        raise HttpError(422, "退款日期必须在原流水日期至今天之间")
    from ..banking.accounts import bank_account_for_cash

    account = bank_account_for_cash(
        actor,
        data.get("bank_account_id"),
        data["business_date"],
        inherited_account_id=original.bank_account_id,
    )
    from ..banking.transfers import entry_transfer, entry_transfer_intent

    if entry_transfer(original) or entry_transfer_intent(original):
        raise HttpError(409, "内部转账不能登记业务退款")
    incoming = bool(original.expense)
    require_payload(
        actor,
        "cash",
        dict(
            business_date=data["business_date"],
            summary=data["summary"],
            **{"income" if incoming else "expense": data["amount"]},
        ),
    )
    entry = CashJournalEntry.objects.create(
        bank_account=account,
        business_date=data["business_date"],
        payer=original.payer,
        summary=data["summary"],
        income=data["amount"] if incoming else ZERO,
        expense=ZERO if incoming else data["amount"],
        purpose=data["kind"],
        evidence_reference=data["evidence_reference"],
        remarks=data["reason"],
        original_entry=original,
        created_by=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
        source_kind="ACTUAL_RETURN",
        inclusion_state="POSTED",
    )
    from ...models.cash_journal import CashJournalAllocation

    for source, amount in return_targets:
        CashJournalAllocation.objects.create(
            entry=entry,
            return_of=source,
            finance_approval_id=source.finance_approval_id,
            amount=amount,
            category=source.category,
            object_key=source.object_key,
        )
    _revision(entry, actor, "returned")
    CashJournalOperation.objects.create(
        actor=actor, idempotency_key=data["idempotency_key"], request_hash=digest, entry=entry
    )
    advance_cash_book(book)
    return serialize_entry(entry, history=True, actor=actor)


@finance_read("cash", refresh=True)
@transaction.atomic
def cash_correct_entry(actor, entry_id, data):
    lock_structure_mutation()
    book = lock_cash_book()
    require_action(actor, "correct_cash_entry")
    replacement_input = data.get("replacement")
    data = _validate(CashCorrectionInput, data)
    _evidence(actor, data)
    entry = _original(actor, entry_id)
    receipts, refunds = _source_permissions(actor, entry, correcting=True)
    digest = command_hash(dict(operation="correct", entry_id=entry_id, **data))
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(entry, history=True, actor=actor)
    _live(entry, data["version"])
    if (
        entry.bank_account_id
        and BankAccount.objects.select_for_update()
        .filter(pk=entry.bank_account_id, status="CLOSED")
        .exists()
    ):
        raise HttpError(409, "已关闭账户不能更正资金流水")
    from ..banking.transfers import entry_transfer, entry_transfer_intent

    bank_rows = getattr(entry, "bank_import_rows", None)
    if (
        entry_transfer(entry)
        or entry_transfer_intent(entry)
        or (bank_rows is not None and bank_rows.filter(status__in=["POSTED", "MATCHED"]).exists())
    ):
        raise HttpError(409, "已关联银行来源或内部转账，不能直接更正")
    if replacement_input and (entry.original_entry_id or entry.source_kind == "ACTUAL_RETURN"):
        raise HttpError(
            409, "退款或归还不能替换为普通流水；请先冲销录错记录，再从原流水登记实际退款或归还"
        )
    _check_refund_correction(refunds)
    if _entry_offset_total(entry):
        raise HttpError(409, "原流水已有有效抵扣，请先撤销抵扣")
    if entry.returns.filter(status="ACTIVE").exists():
        raise HttpError(409, "原流水已有实际退款或归还，请先核对并更正关联流水")
    if entry.source_kind == "QUOTATION_REFUND":
        raise HttpError(409, "差额退款已影响报价处理，须先提供差额处理撤销方案，不能只改资金余额")
    _receipt_dependencies(receipts)
    if replacement_input:
        replacement_key = replacement_input["idempotency_key"]
        if (
            replacement_key == data["idempotency_key"]
            or CashJournalOperation.objects.filter(
                actor=actor, idempotency_key=replacement_key
            ).exists()
        ):
            raise HttpError(409, "替代流水必须使用新的独立请求标识，不能复用已登记资金")
    before = entry_snapshot(entry)
    invoice_ids = set()
    batches = set()
    projects = set()
    for receipt in receipts:
        for line in receipt.allocations.select_for_update().select_related(
            "receivable__invoice_allocation"
        ):
            if line.status != "POSTED":
                continue
            invoice_ids.add(line.receivable.invoice_allocation.invoice_id)
            batches.add(line.receivable.batch_id)
            line.status = "REVERSED"
            line.version += 1
            line.reversed_by = actor
            line.reversed_at = timezone.now()
            line.reason = data["reason"]
            line.save()
        receipt.status = "REVERSED"
        receipt.version += 1
        receipt.reversed_by = actor
        receipt.reversed_at = timezone.now()
        receipt.reason = data["reason"]
        receipt.save()
        projects.add(receipt.project_id)
    for invoice in SettlementInvoice.objects.select_for_update().filter(pk__in=invoice_ids):
        invoice.version += 1
        invoice.save(update_fields=["version"])
    entry.status = "VOIDED"
    entry.version += 1
    entry.save(update_fields=["status", "version", "updated_at"])
    _revision(entry, actor, "corrected", before=before)
    CashJournalRevision.objects.filter(entry=entry, version=entry.version).update(
        reason=data["reason"],
        snapshot={
            **entry_snapshot(entry),
            "correction_evidence": data["evidence_reference"],
            "original_snapshot": before,
        },
    )
    if data["replacement"]:
        inherited = None
        if not {"reference_scope", "transaction_reference"} & replacement_input.keys():
            inherited = dict(
                reference_scope=entry.reference_scope,
                transaction_reference=entry.transaction_reference,
            )
        replacement = cash_create_entry(actor, replacement_input, _inherited_reference=inherited)
        revision = CashJournalRevision.objects.get(entry=entry, version=entry.version)
        revision.snapshot["replacement_entry_id"] = replacement["id"]
        revision.save(update_fields=["snapshot"])
        # Nested creation advanced the locked singleton; avoid stale local overwrite.
        book.refresh_from_db()
    advance_cash_book(book)
    CashJournalOperation.objects.create(
        actor=actor, idempotency_key=data["idempotency_key"], request_hash=digest, entry=entry
    )
    from ...models import AcceptanceBatch
    from ..acceptance_billing import sync_billing_completion
    from ..billing_closure import sync_project_billing_closure

    for batch in AcceptanceBatch.objects.filter(pk__in=batches):
        sync_billing_completion(batch)
    for project_id in projects:
        sync_project_billing_closure(actor, project_id)
    return serialize_entry(entry, history=True, actor=actor)


@transaction.atomic
def preview_cash_history(actor, entry_id, data):
    lock_structure_mutation()
    lock_cash_book()
    require_action(actor, "review_cash_history")
    data = _validate(CashReviewPreviewInput, data)
    _evidence(actor, data)
    entry = _original(actor, entry_id)
    _source_permissions(actor, entry)
    require_finance_fields(
        actor,
        "cash",
        ("income", "expense", "inclusion_state", "reason", "evidence_reference"),
        action="view",
    )
    if entry.version != data["version"] or entry.inclusion_state != "PENDING_REVIEW":
        raise HttpError(409, "历史流水已核对或变更")
    effects = []
    if (
        entry.receipt_projections.exists()
        or entry.allocations.filter(is_active=True, finance_approval__isnull=False).exists()
    ):
        effects.append("已有业务投影")
        if data["decision"] == "EXCLUDED":
            raise HttpError(409, "已有业务投影不能直接排除；请先核实计入后通过原子资金更正处理")
    if data["decision"] == "POSTED" and (
        entry.status != "ACTIVE" or entry.is_opening or bool(entry.income) == bool(entry.expense)
    ):
        raise HttpError(409, "该历史记录不是有效单向实际收付，不能计入")
    if data["decision"] == "POSTED":
        from ..banking.accounts import bank_account_for_cash

        bank_account_for_cash(actor, entry.bank_account_id, entry.business_date)
    digest = _review_digest(entry)
    proposal = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    token = signing.dumps(
        dict(actor_id=actor.pk, entry_id=entry_id, proposal=proposal, digest=digest),
        salt=REVIEW_SALT,
        compress=True,
    )
    return dict(
        **data,
        field_access=FinanceProjection(actor).access("cash"),
        preview_token=token,
        impact=money(entry.income - entry.expense if data["decision"] == "POSTED" else ZERO),
        detected_source_effects=effects,
    )


@finance_read("cash", refresh=True)
@transaction.atomic
def confirm_cash_history(actor, entry_id, data):
    lock_structure_mutation()
    book = lock_cash_book()
    require_action(actor, "review_cash_history")
    data = _validate(CashOpeningConfirmInput, data)
    try:
        signed = signing.loads(data["preview_token"], salt=REVIEW_SALT)
    except signing.BadSignature:
        raise HttpError(409, "历史预览失效，请重新预览") from None
    if signed["actor_id"] != actor.pk or signed["entry_id"] != entry_id:
        raise HttpError(409, "历史预览不匹配")
    proposal = _validate(CashReviewPreviewInput, signed["proposal"])
    _evidence(actor, proposal)
    entry = _original(actor, entry_id)
    _source_permissions(actor, entry)
    digest = command_hash(signed)
    previous = command_replay(actor, data["idempotency_key"], digest)
    if previous:
        return serialize_entry(entry, history=True, actor=actor)
    try:
        signing.loads(data["preview_token"], salt=REVIEW_SALT, max_age=1800)
    except signing.BadSignature:
        raise HttpError(409, "历史预览失效，请重新预览") from None
    current = _review_digest(entry)
    if current != signed["digest"]:
        raise HttpError(409, "资金来源已变更，请重新预览")
    preview_cash_history(actor, entry_id, proposal)
    before = entry_snapshot(entry)
    entry.inclusion_state = proposal["decision"]
    entry.version += 1
    entry.save(update_fields=["inclusion_state", "version", "updated_at"])
    _revision(entry, actor, "history_review", before=before)
    CashJournalRevision.objects.filter(entry=entry, version=entry.version).update(
        reason=proposal["reason"],
        snapshot={
            **entry_snapshot(entry),
            "review_evidence": proposal["evidence_reference"],
            "original_snapshot": before,
        },
    )
    CashJournalOperation.objects.create(
        actor=actor, idempotency_key=data["idempotency_key"], request_hash=digest, entry=entry
    )
    advance_cash_book(book)
    return serialize_entry(entry, history=True, actor=actor)


def _reconciliation_out(actor, row, book):
    projection = FinanceProjection(actor)
    result = projection.row(
        "cash_balance",
        dict(
            id=row.pk,
            as_of_date=row.as_of_date,
            actual_balance=money(row.actual_balance),
            system_balance=money(row.system_balance),
            difference=money(row.difference),
            reason=row.reason,
            evidence_reference=row.evidence_reference,
            created_at=row.created_at,
        ),
    )
    result.update(
        book_version=row.book_version,
        current_book_version=book.version if book else 0,
        is_stale=not book or row.book_version != book.version,
        actor_name=row.actor.get_full_name() or row.actor.username
        if projection.access("cash")["history_actor"]["read"] == "full"
        else None,
    )
    return result


@transaction.atomic
def cash_reconcile_balance(actor, data):
    authorize_balance(actor)
    require_action(actor, "reconcile_cash_balance")
    raise HttpError(409, "旧总账只读，请在银行账户按账户核对")


@transaction.atomic
def cash_reconciliations(actor, *, offset=0, limit=50):
    authorize_balance(actor)
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    book = CashBook.objects.select_for_update().filter(pk=1).first()
    rows = CashReconciliation.objects.select_related("actor").order_by("-pk")
    return dict(
        items=[_reconciliation_out(actor, row, book) for row in rows[offset : offset + limit]],
        total=rows.count(),
        field_access=FinanceProjection(actor).access("cash_balance"),
    )


def balance_adjustment_capabilities(actor):
    context = require_finance_workspace(actor)
    projection = FinanceProjection(actor, context=context)

    def allowed(code):
        return (
            context.scopes.get("annotation." + code) == "all"
            if context.granular
            else actor.has_perm("annotation." + code)
        )

    access = projection.access("cash_balance")
    return dict(
        can_review_history=allowed("review_cash_history"),
        can_view_reconciliations=allowed("view_cash_balance"),
        can_reconcile_balance=allowed("reconcile_cash_balance")
        and allowed("view_cash_balance")
        and all(
            access[k]["editable"]
            for k in ("as_of_date", "actual_balance", "reason", "evidence_reference")
        )
        and all(
            access[k]["read"] == "full" for k in ("current_balance", "system_balance", "difference")
        ),
    )


def entry_capabilities(actor, entry):
    result = dict(
        can_manage_transfer=False,
        can_correct=False,
        can_refund=False,
        can_repay=False,
        can_review_history=False,
        refundable_amount=None,
        repayable_amount=None,
    )
    access = FinanceProjection(actor).access("cash")
    money_visible = all(access[k]["read"] == "full" for k in ("income", "expense"))
    try:
        _source_permissions(
            actor,
            entry,
            lock=False,
            return_ids=set()
            if entry.expense and not entry.original_entry_id and entry.inclusion_state == "POSTED"
            else None,
        )
    except (PermissionDenied, Http404, HttpError):
        return result
    try:
        require_action(actor, "review_cash_history")
        result["can_review_history"] = (
            entry.inclusion_state == "PENDING_REVIEW"
            and money_visible
            and all(access[k]["editable"] for k in ("reason", "evidence_reference"))
        )
    except PermissionDenied:
        pass
    if entry.status != "ACTIVE" or entry.inclusion_state != "POSTED":
        return result
    from ..banking.transfers import entry_transfer, entry_transfer_intent

    internal_transfer = bool(entry_transfer(entry) or entry_transfer_intent(entry))
    from ..banking.transfers import eligible, transfer_access

    try:
        transfer_access(actor)
        result["can_manage_transfer"] = (internal_transfer or bool(eligible(entry))) and all(
            access[key]["read"] == "full"
            for key in ("bank_account_id", "transfer_status", "transfer_id")
        )
    except PermissionDenied:
        pass
    bank_linked = entry.bank_import_rows.filter(status__in=["POSTED", "MATCHED"]).exists()
    # Capability checks do not acquire write locks; command rechecks sources under locks.
    try:
        require_action(actor, "correct_cash_entry")
        receipts, refunds = _source_permissions(actor, entry, correcting=True, lock=False)
        _check_refund_correction(refunds)
        _receipt_dependencies(receipts)
        result["can_correct"] = (
            all(access[k]["editable"] for k in ("reason", "evidence_reference"))
            and entry.source_kind != "QUOTATION_REFUND"
            and not entry.returns.filter(status="ACTIVE").exists()
            and not internal_transfer
            and not bank_linked
            and (not entry.bank_account_id or entry.bank_account.status != "CLOSED")
            and not _entry_offset_total(entry)
        )
    except (PermissionDenied, Http404, HttpError):
        pass
    try:
        _authorize(actor, write=True, operation="create")
        safe = not entry.original_entry_id and not internal_transfer
        limits = defaultdict(Decimal)
        approvals = _approval_return_limits(entry)
        if approvals:
            from modules.integration.services import finance_payment_target_for_cash_write

            for line, available in approvals.values():
                is_loan = line.finance_approval.approval_type == "LOAN_REQUEST"
                if available <= ZERO:
                    limits.setdefault(is_loan, ZERO)
                    continue
                try:
                    finance_payment_target_for_cash_write(actor, line.finance_approval_id)
                except (PermissionDenied, Http404, HttpError):
                    continue
                limits[is_loan] += available
        else:
            amount = (
                max(unprojected_income(entry), ZERO)
                if entry.receipt_projections.exists()
                else remaining_return(entry)
            )
            limits[_loan(entry)] = amount
        required = (
            "business_date",
            "summary",
            "reason",
            "evidence_reference",
            "income" if entry.expense else "expense",
        )
        permitted = safe and all(access[k]["editable"] for k in required)
        for loan, amount in limits.items():
            result["can_repay" if loan else "can_refund"] = permitted and amount > ZERO
            if money_visible:
                result["repayable_amount" if loan else "refundable_amount"] = money(amount)
    except PermissionDenied:
        pass
    return result


def quotation_refund_cash(actor, receipt, payload, digest):
    """Called only after the quotation service's excess/shared-capacity guards."""
    _authorize(actor, write=True, operation="create")
    require_payload(
        actor,
        "cash",
        dict(
            business_date=today(),
            payer=receipt.project.customer.customer_name,
            summary=payload["reason"],
            expense=payload["amount"],
            evidence_reference=payload["evidence_url"],
        ),
    )
    business_date = payload.get("business_date") or today()
    if business_date > today() or business_date < receipt.received_on:
        raise HttpError(422, "退款日期必须在原到账日期至今天之间")
    if receipt.source_kind == "INTERNAL_TRANSFER":
        raise HttpError(
            409, "转预收来源退款须先核对原到账及跨项目转入链路，当前不能仅对转入投影登记退款"
        )
    original = receipt.cash_entry
    if original:
        _source_permissions(actor, original)
        if original.status != "ACTIVE" or original.inclusion_state != "POSTED":
            raise HttpError(409, "原资金流水尚未核实，不能登记差额退款")
        if payload["amount"] > remaining_return(original):
            raise HttpError(409, "退款超过原资金流水剩余额度")
    from ..banking.accounts import bank_account_for_cash

    account = bank_account_for_cash(
        actor,
        payload.get("bank_account_id"),
        business_date,
        inherited_account_id=original.bank_account_id if original else None,
    )
    entry = CashJournalEntry.objects.create(
        bank_account=account,
        business_date=business_date,
        payer=receipt.project.customer.customer_name,
        summary=payload["reason"],
        expense=payload["amount"],
        purpose="REFUND",
        evidence_reference=payload["evidence_url"],
        original_entry=original,
        reference_scope=f"quotation-receipt:{receipt.pk}",
        transaction_reference=payload["reference"],
        created_by=actor,
        idempotency_key="quotation-refund:" + digest,
        request_hash=digest,
        source_kind="QUOTATION_REFUND",
        inclusion_state="POSTED",
    )
    _revision(entry, actor, "returned")
    advance_cash_book(lock_cash_book())
    return entry.pk


def _review_digest(entry):
    ledger, _summary = _sources(entry.business_date)
    receipts = list(
        entry.receipt_projections.order_by("pk").values("id", "version", "status", "amount")
    )
    lines = list(
        ReceiptAllocation.objects.filter(receipt__cash_entry=entry)
        .order_by("pk")
        .values("id", "version", "status", "amount", "receivable_id")
    )
    return command_hash(dict(ledger=ledger, receipts=receipts, lines=lines))


def _approval_return_limits(entry):
    from ...services import loan_allocation_offset_totals

    lines = list(
        entry.allocations.filter(is_active=True, finance_approval__isnull=False)
        .select_related("finance_approval")
        .annotate(
            returned=Sum(
                "cash_returns__amount",
                filter=Q(
                    cash_returns__is_active=True,
                    cash_returns__entry__status="ACTIVE",
                    cash_returns__entry__inclusion_state="POSTED",
                ),
                default=ZERO,
            )
        )
    )
    offsets = loan_allocation_offset_totals([line.pk for line in lines])
    return {
        str(line.pk): (line, max(line.amount - line.returned - offsets.get(line.pk, ZERO), ZERO))
        for line in lines
    }


def _return_targets(original, data):
    lines = data["return_allocations"]
    originals = _approval_return_limits(original)
    if originals and not lines:
        raise HttpError(422, "审批退款必须明确原付款分项及本次退回金额")
    if not lines:
        return []
    if len({str(line["original_allocation_id"]) for line in lines}) != len(lines):
        raise HttpError(422, "不能重复原付款分项")
    if sum((line["amount"] for line in lines), ZERO) != data["amount"]:
        raise HttpError(422, "退回分项合计必须等于实际退款金额")
    result = []
    for line in lines:
        source, available = originals.get(str(line["original_allocation_id"]), (None, ZERO))
        if source is None:
            raise HttpError(422, "退回分项必须来自原付款流水")
        is_loan = source.finance_approval.approval_type == "LOAN_REQUEST"
        if is_loan != (data["kind"] == "LOAN_REPAYMENT"):
            raise HttpError(422, "归还分项必须为借款审批，普通退款分项不能是借款")
        if line["amount"] <= ZERO or line["amount"] > available:
            raise HttpError(409, "退回金额超过原付款分项剩余额度")
        result.append((source, line["amount"]))
    return result
