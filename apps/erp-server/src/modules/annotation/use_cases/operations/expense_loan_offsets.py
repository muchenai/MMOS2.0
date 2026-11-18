"""Noncash settlement facts, serialized with every cash mutation."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ...expense_loan_offset_schemas import ExpenseLoanOffsetCreate, ExpenseLoanOffsetReverse
from ...models import CashJournalAllocation, ExpenseLoanOffset
from .cash_balance import lock_cash_book
from .cash_commands import _validate, command_hash
from .cash_queries import _authorize, money

ZERO = Decimal("0.00")


def expense_loan_offset_totals(record_ids):
    return {
        r["expense_approval_id"]: r["total"]
        for r in ExpenseLoanOffset.objects.filter(
            expense_approval_id__in=record_ids,
            loan_allocation__is_active=True,
            reversed_at__isnull=True,
        )
        .values("expense_approval_id")
        .annotate(total=Sum("amount"))
    }


def loan_allocation_offset_totals(allocation_ids):
    return {
        r["loan_allocation_id"]: r["total"]
        for r in ExpenseLoanOffset.objects.filter(
            loan_allocation_id__in=allocation_ids,
            loan_allocation__is_active=True,
            reversed_at__isnull=True,
        )
        .values("loan_allocation_id")
        .annotate(total=Sum("amount"))
    }


def _source(actor, pk, *, write=False, lock=False):
    from modules.integration.services import finance_offset_source

    return finance_offset_source(actor, pk, write=write, lock=lock)


def _expense(actor, pk, **kwargs):
    source = _source(actor, pk, **kwargs)
    if source["approval_type"] != "EXPENSE_CLAIM":
        raise HttpError(422, "只能使用费用报销抵扣借款")
    return source


def _identity(source):
    return (source.get("employee_key"), source.get("company_key"), source["currency"])


def _consistent(source, rows):
    for row in rows:
        if _identity(source) != (row.employee_key, row.company_key, row.currency):
            raise HttpError(409, "审批身份或公司已变更，请先撤销原抵扣")


def _loan_amounts(allocation):
    repaid = (
        allocation.cash_returns.filter(
            is_active=True,
            entry__status="ACTIVE",
            entry__inclusion_state="POSTED",
            entry__is_opening=False,
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    offset = loan_allocation_offset_totals([allocation.pk]).get(allocation.pk, ZERO)
    return repaid, offset, allocation.amount - repaid - offset


def _live_loans():
    return CashJournalAllocation.objects.filter(
        is_active=True,
        return_of__isnull=True,
        finance_approval__approval_type="LOAN_REQUEST",
        entry__original_entry__isnull=True,
        entry__status="ACTIVE",
        entry__inclusion_state="POSTED",
        entry__is_opening=False,
        entry__expense__gt=0,
        amount__gt=0,
    ).select_related("entry", "finance_approval")


def _can_write(actor):
    try:
        _authorize(actor, write=True, operation="allocate")
        return True
    except PermissionDenied:
        return False


def expense_loan_offset_detail(actor, expense_id):
    actor = _authorize(actor)
    source = _expense(actor, expense_id)
    rows = list(
        ExpenseLoanOffset.objects.filter(expense_approval_id=expense_id)
        .select_related("loan_allocation")
        .order_by("-pk")
    )
    # History amounts belong to both approvals; authorize both sources.
    for pk in {r.loan_allocation.finance_approval_id for r in rows}:
        _source(actor, pk)
    amount = sum((r.amount for r in rows if r.reversed_at is None), ZERO)
    paid = Decimal(source["paid_amount"])
    approved = Decimal(source["approved_amount"] or 0)
    reason = source.get("blocked_reason", "")
    try:
        _consistent(source, [r for r in rows if r.reversed_at is None])
    except HttpError as exc:
        reason = str(exc.message)
    if approved - paid - amount < ZERO:
        reason = "审批金额低于已结算金额，请先核对"
    reason = reason or expense_loan_offset_conflict(actor, expense_id)
    can_write = _can_write(actor)
    return dict(
        expense_id=expense_id,
        approved_amount=money(approved) if source["approved_amount"] is not None else None,
        paid_amount=money(paid),
        offset_amount=money(amount),
        unsettled_amount=(
            money(approved - paid - amount) if source["approved_amount"] is not None else None
        ),
        currency=source["currency"],
        can_create=can_write and not reason and approved - paid - amount > ZERO,
        can_reverse=can_write,
        blocked_reason=reason,
        items=[
            dict(
                id=r.pk,
                loan_allocation_id=str(r.loan_allocation_id),
                loan_approval_id=r.loan_allocation.finance_approval_id,
                amount=money(r.amount),
                created_at=r.created_at,
                reversed_at=r.reversed_at,
                reversal_reason=r.reversal_reason,
            )
            for r in rows
        ],
    )


def expense_loan_offset_candidates(actor, expense_id, *, offset=0, limit=50):
    actor = _authorize(actor, write=True, operation="allocate")
    expense = _expense(actor, expense_id, write=True)
    from modules.integration.services import finance_offset_source_ids

    items = []
    sources = {}
    loans = _live_loans().filter(finance_approval_id__in=finance_offset_source_ids(actor))
    for allocation in loans.order_by("entry__business_date", "pk"):
        try:
            if allocation.finance_approval_id not in sources:
                sources[allocation.finance_approval_id] = _source(
                    actor, allocation.finance_approval_id, write=True
                )
            source = sources[allocation.finance_approval_id]
        except (PermissionDenied, HttpError, Http404):
            continue
        if _identity(source) != _identity(expense):
            continue
        repaid, used, remaining = _loan_amounts(allocation)
        if remaining <= ZERO:
            continue
        items.append(
            dict(
                loan_allocation_id=str(allocation.pk),
                loan_approval_id=allocation.finance_approval_id,
                label=str(allocation.finance_approval.source_instance_code),
                disbursed_amount=money(allocation.amount),
                repaid_amount=money(repaid),
                offset_amount=money(used),
                outstanding_amount=money(remaining),
                currency=source["currency"],
            )
        )
    return dict(total=len(items), items=items[offset : offset + limit])


@transaction.atomic
def expense_loan_offset_create(actor, expense_id, data):
    lock_structure_mutation()
    lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="allocate")
    data = _validate(ExpenseLoanOffsetCreate, data)
    digest = command_hash(dict(expense_id=expense_id, **data))
    ids = [line["loan_allocation_id"] for line in data["lines"]]
    if len(ids) != len(set(ids)):
        raise HttpError(422, "不能重复选择借款")
    allocations = {a.pk: a for a in _live_loans().filter(pk__in=ids)}
    if len(allocations) != len(ids):
        raise HttpError(409, "借款未实际放款或流水已变更")
    sources = {
        pk: _source(actor, pk, lock=True)
        for pk in sorted({expense_id} | {a.finance_approval_id for a in allocations.values()})
    }
    expense = sources[expense_id]
    previous = list(
        ExpenseLoanOffset.objects.filter(actor=actor, idempotency_key=data["idempotency_key"])
    )
    if previous:
        if any(r.request_hash != digest for r in previous):
            raise HttpError(409, "请求标识已用于其他抵扣")
        return expense_loan_offset_detail(actor, expense_id)
    expense = _expense(actor, expense_id, write=True)
    conflict = expense_loan_offset_conflict(actor, expense_id)
    if conflict:
        raise HttpError(409, conflict)
    active = ExpenseLoanOffset.objects.filter(
        expense_approval_id=expense_id, reversed_at__isnull=True
    )
    _consistent(expense, active)
    used = expense_loan_offset_totals([expense_id]).get(expense_id, ZERO)
    total = sum((line["amount"] for line in data["lines"]), ZERO)
    if total > Decimal(expense["approved_amount"]) - Decimal(expense["paid_amount"]) - used:
        raise HttpError(409, "抵扣金额超过报销待结算金额")
    for line in data["lines"]:
        allocation = allocations[line["loan_allocation_id"]]
        loan = _source(actor, allocation.finance_approval_id, write=True)
        if _identity(loan) != _identity(expense):
            raise HttpError(409, "仅可抵扣同员工同公司同币种借款")
        _consistent(
            loan,
            ExpenseLoanOffset.objects.filter(
                loan_allocation_id=allocation.pk, reversed_at__isnull=True
            ),
        )
        if line["amount"] > _loan_amounts(allocation)[2]:
            raise HttpError(409, "抵扣金额超过借款未结清金额")
        ExpenseLoanOffset.objects.create(
            expense_approval_id=expense_id,
            loan_allocation=allocation,
            amount=line["amount"],
            employee_key=expense["employee_key"],
            company_key=expense["company_key"],
            currency=expense["currency"],
            expense_version=expense["version"],
            loan_version=loan["version"],
            actor=actor,
            idempotency_key=data["idempotency_key"],
            request_hash=digest,
        )
    record_business_operation(
        actor=actor,
        action="expense_loan_offset.create",
        object_type="expense_loan_offset",
        object_id=expense_id,
        before={},
        after={"line_count": len(data["lines"])},
    )
    return expense_loan_offset_detail(actor, expense_id)


@transaction.atomic
def expense_loan_offset_reverse(actor, expense_id, offset_id, data):
    lock_structure_mutation()
    lock_cash_book()
    actor = _authorize(actor, write=True, lock=True, operation="allocate")
    data = _validate(ExpenseLoanOffsetReverse, data)
    if not data["reason"].strip():
        raise HttpError(422, "请填写撤销原因")
    row = get_object_or_404(
        ExpenseLoanOffset.objects.select_for_update().select_related("loan_allocation"),
        pk=offset_id,
        expense_approval_id=expense_id,
    )
    for pk in sorted({expense_id, row.loan_allocation.finance_approval_id}):
        _source(actor, pk, lock=True)
    digest = command_hash(dict(expense_id=expense_id, offset_id=offset_id, **data))
    previous = ExpenseLoanOffset.objects.filter(
        reversed_by=actor, reversal_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.reversal_hash != digest:
            raise HttpError(409, "请求标识已用于其他撤销")
        return expense_loan_offset_detail(actor, expense_id)
    if row.reversed_at:
        raise HttpError(409, "该抵扣已撤销")
    row.reversed_at = timezone.now()
    row.reversed_by = actor
    row.reversal_reason = data["reason"].strip()
    row.reversal_key = data["idempotency_key"]
    row.reversal_hash = digest
    row.save(
        update_fields=[
            "reversed_at",
            "reversed_by",
            "reversal_reason",
            "reversal_key",
            "reversal_hash",
        ]
    )
    record_business_operation(
        actor=actor,
        action="expense_loan_offset.reverse",
        object_type="expense_loan_offset",
        object_id=row.pk,
        before={"reversed": False},
        after={"reversed": True},
    )
    return expense_loan_offset_detail(actor, expense_id)


def expense_loan_offset_conflict(actor, record_id):
    """Revalidate both sides of active settlement before another financial write."""
    from django.db.models import Q

    rows = list(
        ExpenseLoanOffset.objects.filter(
            Q(expense_approval_id=record_id) | Q(loan_allocation__finance_approval_id=record_id),
            reversed_at__isnull=True,
        ).select_related("loan_allocation")
    )
    ids = {r.expense_approval_id for r in rows} | {
        r.loan_allocation.finance_approval_id for r in rows
    }
    sources = {pk: _source(actor, pk) for pk in ids}
    for row in rows:
        expense = sources[row.expense_approval_id]
        used = expense_loan_offset_totals([row.expense_approval_id]).get(
            row.expense_approval_id, ZERO
        )
        if expense["approved_amount"] is not None and Decimal(
            expense["paid_amount"]
        ) + used > Decimal(expense["approved_amount"]):
            return "审批金额低于已结算金额，请先核对"
        if _loan_amounts(row.loan_allocation)[2] < ZERO:
            return "借款未结清金额冲突，请先核对"
        for pk in (row.expense_approval_id, row.loan_allocation.finance_approval_id):
            source = sources[pk]
            if source.get("blocked_reason"):
                return source["blocked_reason"]
            try:
                _consistent(source, [row])
            except HttpError as exc:
                return str(exc.message)
    return ""
