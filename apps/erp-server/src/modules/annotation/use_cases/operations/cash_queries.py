"""Read the independent cash journal; never derive cash from project receipts."""

from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..finance_projection import finance_read, require_search

ZERO = Decimal("0.00")
SOURCE_NOTE = "本概览仅统计独立日记账，不自动导入旧回款记录；无记录不代表已核实零业务。"


def money(value):
    return format(value, ".2f")


def _amount(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or number.as_tuple().exponent < -2:
        return None
    return number


def _date(value):
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _filter_dates(date_from, date_to):
    start, end = _date(date_from) if date_from else None, _date(date_to) if date_to else None
    if (date_from and not start) or (date_to and not end) or (start and end and start > end):
        raise HttpError(422, "财务日期区间不合法")
    return start, end


def classify_expense(record, expense):
    """Keep valid cash even when its business allocation needs reconciliation."""
    if not expense:
        return {}, "not_applicable"
    buckets = defaultdict(lambda: ZERO)
    total = ZERO
    for allocation in record.get("allocations", []):
        amount = _amount(allocation.get("amount"))
        if amount is None or amount < ZERO:
            return {"关联待核对": expense}, "pending_check"
        total += amount
        category = allocation.get("category", "").strip() or "其他已关联"
        buckets[category] += amount
    if total > expense:
        return {"关联待核对": expense}, "pending_check"
    if total < expense:
        buckets["未关联支出"] += expense - total
    return dict(
        buckets
    ), "unlinked" if total == ZERO else "partial" if total < expense else "linked"


def _select(records, *, date_from=None, date_to=None, payer=None):
    start, end = _filter_dates(date_from, date_to)
    selected, exclusions = [], []
    for record in records:
        if payer is not None and record.get("payer", "") != payer:
            continue
        business_date = _date(record.get("business_date"))
        if business_date and ((start and business_date < start) or (end and business_date > end)):
            continue
        income, expense = _amount(record.get("income")), _amount(record.get("expense"))
        reason = None
        if record.get("status", "ACTIVE") != "ACTIVE":
            reason = "voided"
        elif record.get("inclusion_state", "POSTED") != "POSTED":
            reason = record["inclusion_state"].lower()
        elif record.get("transfer_id") or record.get("transfer_status") == "IN_TRANSIT":
            reason = "internal_transfer"
        elif record.get("is_opening"):
            reason = "opening"
        elif business_date is None:
            reason = "invalid_date"
        elif income is None or expense is None:
            reason = "invalid_amount"
        elif income < ZERO or expense < ZERO:
            reason = "negative_amount"
        elif income > ZERO and expense > ZERO:
            reason = "both_directions"
        elif income == ZERO and expense == ZERO:
            reason = "zero"
        if reason:
            exclusions.append({"id": record["id"], "reason": reason})
            continue
        categories, allocation_status = classify_expense(record, expense)
        selected.append((record, business_date, income, expense, categories, allocation_status))
    return selected, exclusions


def allocation_totals(record, amount):
    values = [_amount(line.get("amount")) for line in record.get("allocations", [])]
    allocated = sum((value for value in values if value is not None), ZERO)
    if not amount:
        status = "not_applicable"
    elif any(value is None or value < ZERO for value in values) or allocated > amount:
        status = "pending_check"
    else:
        status = "unlinked" if allocated == ZERO else "partial" if allocated < amount else "linked"
    return allocated, status


def calculate_cash_overview(records, *, date_from=None, date_to=None, payer=None, grain="day"):
    if grain not in {"day", "month"}:
        raise HttpError(422, "财务趋势仅支持日或自然月")
    selected, exclusions = _select(records, date_from=date_from, date_to=date_to, payer=payer)
    income, expense = ZERO, ZERO
    trends, categories, payers = {}, defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for record, business_date, incoming, outgoing, allocation, _status in selected:
        income += incoming
        expense += outgoing
        period = business_date.isoformat() if grain == "day" else business_date.strftime("%Y-%m")
        totals = trends.setdefault(period, [ZERO, ZERO])
        totals[0] += incoming
        totals[1] += outgoing
        for category, amount in allocation.items():
            categories[category] += amount
        if incoming:
            payers[record.get("payer", "")] += incoming
    return {
        "income": money(income),
        "expense": money(expense),
        "net": money(income - expense),
        "count": len(selected),
        "coverage": "recorded" if selected else "no_records",
        "trend": [
            {
                "period": period,
                "income": money(values[0]),
                "expense": money(values[1]),
                "net": money(values[0] - values[1]),
            }
            for period, values in sorted(trends.items())
        ],
        "composition": [
            {"category": key, "amount": money(value)}
            for key, value in sorted(categories.items(), key=lambda item: (-item[1], item[0]))
            if value
        ],
        "payers": [
            {"payer": key, "label": key or "未填写付款人", "amount": money(value)}
            for key, value in sorted(payers.items(), key=lambda item: (-item[1], item[0]))
        ],
        "exclusions": exclusions,
        "computed_at": timezone.now(),
        "source_note": SOURCE_NOTE,
    }


def cash_drilldown(records, *, direction="all", category=None, **filters):
    if direction not in {"all", "income", "expense", "net"}:
        raise HttpError(422, "收支方向不合法")
    selected, _exclusions = _select(records, **filters)
    result = []
    for record, _business_date, income, expense, categories, _status in selected:
        if (direction == "income" and not income) or (direction == "expense" and not expense):
            continue
        if category is not None and not categories.get(category):
            continue
        result.append(
            {
                **record,
                "allocation_status": allocation_totals(record, income or expense)[1],
                "selected_category_amount": money(categories[category]) if category else None,
            }
        )
    return result


def _authorize(actor, *, write=False, lock=False, operation=None):
    from django.contrib.auth import get_user_model
    from django.core.exceptions import PermissionDenied

    from .access import require_cash_permission

    rows = get_user_model().objects.filter(pk=getattr(actor, "pk", None), is_active=True)
    if lock:
        rows = rows.select_for_update()
    current = rows.first()
    if current is None:
        raise PermissionDenied
    require_cash_permission(current, write=write, operation=operation)
    return current


def entry_snapshot(entry, *, include_source=None):
    from ..banking.transfers import entry_transfer, entry_transfer_intent

    if include_source is None:
        include_source = not hasattr(entry, "cash_transfer_id")
    annotated_transfer = getattr(entry, "cash_transfer_id", None)
    transfer = entry_transfer(entry) if not hasattr(entry, "cash_transfer_id") else None
    transfer_id = (
        annotated_transfer
        if hasattr(entry, "cash_transfer_id")
        else transfer.pk
        if transfer
        else None
    )
    transfer_status = "PAIRED" if transfer_id else None
    if hasattr(entry, "cash_transfer_intent"):
        transfer_status = transfer_status or ("IN_TRANSIT" if entry.cash_transfer_intent else None)
    elif not transfer:
        intent = entry_transfer_intent(entry)
        transfer_status = "IN_TRANSIT" if intent else None
    bank_rows = getattr(entry, "bank_import_rows", None) if include_source else None
    bank_row = (
        next((row for row in bank_rows.all() if row.status in {"POSTED", "MATCHED"}), None)
        if bank_rows is not None
        else None
    )
    return {
        "bank_import_batch_id": bank_row.batch_id if bank_row else None,
        "bank_import_row_id": bank_row.pk if bank_row else None,
        "bank_account_id": entry.bank_account_id,
        "legacy_funds_kind": entry.legacy_funds_kind,
        "account_label": entry.bank_account.name if entry.bank_account_id else None,
        "account_balance": None,
        "transfer_id": transfer_id,
        "transfer_status": transfer_status,
        "purpose": entry.purpose,
        "evidence_reference": entry.evidence_reference,
        "transaction_reference": entry.transaction_reference,
        "reference_scope": entry.reference_scope,
        "original_entry_id": entry.original_entry_id,
        "id": entry.pk,
        "version": entry.version,
        "business_date": entry.business_date.isoformat(),
        "payer": entry.payer,
        "summary": entry.summary,
        "income": money(entry.income),
        "expense": money(entry.expense),
        "is_opening": entry.is_opening,
        "inclusion_state": entry.inclusion_state,
        "recorded_actor": entry.created_by_id,
        "recorded_actor_name": entry.created_by.get_full_name() or entry.created_by.username,
        "remarks": entry.remarks,
        "status": entry.status,
        "allocations": [
            {
                "id": str(item.pk),
                "category": item.category,
                "object_key": item.object_key,
                "amount": money(item.amount),
                "receivable_id": item.receivable_id,
                "finance_approval_id": item.finance_approval_id,
            }
            for item in sorted(entry.allocations.all(), key=lambda item: str(item.pk))
            if item.is_active
        ],
    }


def serialize_entry(entry, *, history=False, actor=None):
    snapshot = entry_snapshot(entry, include_source=True)
    amount = entry.income or entry.expense
    allocated, status = allocation_totals(snapshot, amount)
    result = {
        **snapshot,
        "source_kind": entry.source_kind,
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
        "allocation_status": "not_applicable" if snapshot["transfer_status"] else status,
        "selected_category_amount": None,
        "history": [],
        "allocated_amount": money(allocated),
        "unallocated_amount": money(
            ZERO
            if snapshot["transfer_status"]
            else max(amount - allocated - returned_unallocated_cash(entry), ZERO)
        ),
        "balance": None,
        "balance_status": "OPENING_UNCONFIRMED",
    }
    if history:
        result["history"] = [
            {
                "version": revision.version,
                "actor_id": revision.actor_id,
                "action": revision.action,
                "reason": revision.reason,
                "evidence_reference": revision.snapshot.get("correction_evidence")
                or revision.snapshot.get("review_evidence")
                or revision.snapshot.get("evidence_reference"),
                "created_at": revision.created_at,
                "snapshot": deepcopy(revision.snapshot),
            }
            for revision in entry.revisions.order_by("version")
        ]
    if history:
        result["replacement_entry_id"] = next(
            (
                r["snapshot"]["replacement_entry_id"]
                for r in reversed(result["history"])
                if r["snapshot"].get("replacement_entry_id")
            ),
            None,
        )
    if actor is not None and history:
        from .cash_adjustments import entry_capabilities

        result.update(entry_capabilities(actor, entry))
    if actor is not None:
        from .cash_link_facts import enrich_cash_links

        enrich_cash_links(actor, [result])
        from .cash_balance import enrich_balances

        enrich_balances(actor, [result])
    return result


def _resolved_quotation_refunds():
    # Only a recorded resolution consumes the released bank balance. A refund
    # journal row alone does not prove the original receipt was released.
    from ...models.quotation_amendments import QuotationAdjustmentResolution

    return QuotationAdjustmentResolution.objects.filter(method="REFUND").values("request_hash")


def _rows(*, include_source=True):
    from django.db.models import Exists, OuterRef, Prefetch, Q, Subquery, Sum
    from django.db.models.functions import Coalesce

    from ...models.banking import BankTransfer, BankTransferIntent
    from ...models.cash_journal import CashJournalAllocation, CashJournalEntry

    returned_splits = (
        CashJournalAllocation.objects.filter(
            is_active=True,
            entry__original_entry_id=OuterRef("pk"),
            entry__status="ACTIVE",
            entry__inclusion_state="POSTED",
            return_of__isnull=False,
        )
        .values("entry__original_entry_id")
        .annotate(total=Sum("amount"))
        .values("total")
    )
    posted_return = Q(returns__status="ACTIVE", returns__inclusion_state="POSTED") & (
        ~Q(returns__source_kind="QUOTATION_REFUND")
        | Q(returns__request_hash__in=_resolved_quotation_refunds())
    )
    transfers = BankTransfer.objects.filter(status="ACTIVE")
    rows = (
        CashJournalEntry.objects.select_related("created_by", "bank_account")
        .annotate(
            cash_transfer_id=Coalesce(
                Subquery(transfers.filter(outgoing_entry_id=OuterRef("pk")).values("pk")[:1]),
                Subquery(transfers.filter(incoming_entry_id=OuterRef("pk")).values("pk")[:1]),
            ),
            cash_transfer_intent=Exists(
                BankTransferIntent.objects.filter(entry_id=OuterRef("pk"), status="ACTIVE")
            ),
            cash_returned_allocated=Subquery(returned_splits),
            cash_returned_income=Sum(
                "returns__income",
                filter=posted_return,
            ),
            cash_returned_expense=Sum(
                "returns__expense",
                filter=posted_return,
            ),
        )
        .order_by("-business_date", "-id")
    )
    prefetch = [
        Prefetch(
            "allocations",
            queryset=CashJournalAllocation.objects.filter(is_active=True).order_by("id"),
        )
    ]
    if include_source:
        prefetch.append("bank_import_rows")
    return rows.prefetch_related(*prefetch)


def returned_unallocated_cash(entry):
    """List reads annotate once; commands aggregate while holding the cash book."""
    if hasattr(entry, "cash_returned_income"):
        return max(
            (entry.cash_returned_income or ZERO)
            + (entry.cash_returned_expense or ZERO)
            - (entry.cash_returned_allocated or ZERO),
            ZERO,
        )
    from django.db.models import Q, Sum

    totals = (
        entry.returns.filter(status="ACTIVE", inclusion_state="POSTED")
        .filter(
            ~Q(source_kind="QUOTATION_REFUND") | Q(request_hash__in=_resolved_quotation_refunds())
        )
        .aggregate(income=Sum("income"), expense=Sum("expense"))
    )
    from ...models.cash_journal import CashJournalAllocation

    attributed = (
        CashJournalAllocation.objects.filter(
            is_active=True,
            entry__original_entry=entry,
            entry__status="ACTIVE",
            entry__inclusion_state="POSTED",
            return_of__isnull=False,
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    return max((totals["income"] or ZERO) + (totals["expense"] or ZERO) - attributed, ZERO)


@finance_read("cash")
@transaction.atomic
def cash_entry(actor, entry_id):
    from django.shortcuts import get_object_or_404

    actor = _authorize(actor)
    return serialize_entry(get_object_or_404(_rows(), pk=entry_id), history=True, actor=actor)


@finance_read("cash")
@transaction.atomic
def cash_entries(
    actor,
    *,
    date_from=None,
    date_to=None,
    payer=None,
    direction="all",
    category=None,
    inclusion_state=None,
    bank_account_id=None,
    bank_id=None,
    unassigned=False,
    legacy_funds_kind=None,
    effective_only=False,
    unallocated_only=False,
    offset=0,
    limit=50,
):
    from .cash_balance import enrich_balances
    from .cash_link_facts import enrich_cash_links

    actor = _authorize(actor)
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    fields = []
    if inclusion_state is not None:
        if inclusion_state not in {"PENDING_REVIEW", "POSTED", "EXCLUDED"}:
            raise HttpError(422, "资金计入状态无效")
        fields.append("inclusion_state")
        if inclusion_state == "POSTED":
            fields.append("status")
    if date_from or date_to:
        fields.append("business_date")
    if payer is not None:
        fields.append("payer")
    if direction != "all" or effective_only or category is not None:
        fields += ["income", "expense", "status", "is_opening"]
    if unallocated_only:
        fields += list(UNALLOCATED_FIELDS)
    if category is not None:
        fields += ["category", "allocation_amount", "expense"]
    if fields:
        require_search(actor, "cash", fields)
    start, end = _filter_dates(date_from, date_to)
    rows = _rows()
    if legacy_funds_kind is not None:
        require_search(actor, "cash", ("bank_account_id",))
        if legacy_funds_kind not in {"UNASSIGNED", "CASH", "PLATFORM"}:
            raise HttpError(422, "历史渠道无效")
        rows = rows.filter(
            bank_account__isnull=True, legacy_funds_kind=legacy_funds_kind, is_opening=False
        )
    if unassigned:
        require_search(actor, "cash", ("bank_account_id",))
        rows = rows.filter(bank_account__isnull=True, is_opening=False)
    if bank_id is not None:
        require_search(actor, "cash", ("bank_account_id",))
        rows = rows.filter(bank_account__bank_id=bank_id)
    if bank_account_id is not None:
        require_search(actor, "cash", ("bank_account_id",))
        rows = rows.filter(bank_account_id=bank_account_id)
    if inclusion_state is not None:
        rows = rows.filter(inclusion_state=inclusion_state)
        # Corrections preserve the original posting for history, even after it is voided.
        if inclusion_state == "POSTED":
            rows = rows.filter(status="ACTIVE")
    from modules.iam.services import finance_field_access

    if finance_field_access(actor, "cash")["business_date"]["read"] != "full":
        rows = rows.order_by("-id")
    if start:
        rows = rows.filter(business_date__gte=start)
    if end:
        rows = rows.filter(business_date__lte=end)
    if payer is not None:
        rows = rows.filter(payer=payer)
    if direction == "income":
        rows = rows.filter(income__gt=ZERO, expense=ZERO)
    elif direction == "expense":
        rows = rows.filter(expense__gt=ZERO, income=ZERO)
    if effective_only or unallocated_only:
        rows = rows.filter(status="ACTIVE", inclusion_state="POSTED", is_opening=False)
    if category is not None and category != "未关联支出":
        from ...models.cash_journal import CashJournalAllocation

        rows = rows.filter(
            pk__in=CashJournalAllocation.objects.filter(is_active=True, category=category).values(
                "entry_id"
            )
        )
    if direction == "all" and category is None and not effective_only and not unallocated_only:
        return {
            "items": enrich_cash_links(
                actor,
                enrich_balances(
                    actor, [serialize_entry(entry) for entry in rows[offset : offset + limit]]
                ),
            ),
            "total": rows.count(),
        }
    items = cash_drilldown(
        [serialize_entry(entry) for entry in rows], direction=direction, category=category
    )
    if unallocated_only:
        items = [item for item in items if Decimal(item["unallocated_amount"]) > ZERO]
    return {
        "items": enrich_cash_links(actor, enrich_balances(actor, items[offset : offset + limit])),
        "total": len(items),
    }


def cash_overview(actor, *, date_from=None, date_to=None, payer=None, grain="day"):
    actor = _authorize(actor)
    from ..cash_finance_projection import overview_projection

    fields = (["business_date"] if date_from or date_to else []) + (
        ["payer"] if payer is not None else []
    )
    if fields:
        require_search(actor, "cash", fields)
    overview_fields = (["period"] if date_from or date_to else []) + (
        ["payer"] if payer is not None else []
    )
    if overview_fields:
        require_search(actor, "cash_overview", overview_fields)
    start, end = _filter_dates(date_from, date_to)
    rows = _rows(include_source=False)
    if start:
        rows = rows.filter(business_date__gte=start)
    if end:
        rows = rows.filter(business_date__lte=end)
    if payer is not None:
        rows = rows.filter(payer=payer)
    value = calculate_cash_overview(
        [entry_snapshot(entry) for entry in rows],
        date_from=date_from,
        date_to=date_to,
        payer=payer,
        grain=grain,
    )
    return overview_projection(actor, value)


PENDING_REVIEW_FIELDS = ("inclusion_state",)
# Which entries count depends on status, inclusion and opening; the amount on the rest.
UNALLOCATED_FIELDS = (
    "income",
    "expense",
    "allocation_amount",
    "unallocated_amount",
    "status",
    "inclusion_state",
    "is_opening",
)


def cash_summary(actor):
    """待核对 entries and effective cash still not linked to business, as the journal shows them."""
    from modules.iam.services import finance_field_access

    from ...models.cash_journal import CashJournalEntry

    actor = _authorize(actor)
    access = finance_field_access(actor, "cash")

    def readable(fields):
        return all(access.get(field, {}).get("read") == "full" for field in fields)

    pending = None
    if readable(PENDING_REVIEW_FIELDS):
        pending = CashJournalEntry.objects.filter(inclusion_state="PENDING_REVIEW").count()
    income = expense = None
    if readable(UNALLOCATED_FIELDS):
        entries = {entry.pk: entry for entry in _rows(include_source=False)}
        selected, _exclusions = _select([entry_snapshot(entry) for entry in entries.values()])
        totals = {"income": ZERO, "expense": ZERO}
        for record, _business_date, incoming, outgoing, _categories, _status in selected:
            amount = incoming or outgoing
            allocated, _allocation_status = allocation_totals(record, amount)
            # The same figure as the row's unallocated_amount.
            left = amount - allocated - returned_unallocated_cash(entries[record["id"]])
            totals["income" if incoming else "expense"] += max(left, ZERO)
        income, expense = money(totals["income"]), money(totals["expense"])
    return {
        "pending_review_count": pending,
        "unallocated_income_amount": income,
        "unallocated_expense_amount": expense,
        "as_of": timezone.localdate(),
    }
