"""Company CNY balance and signed, revision-bound opening confirmation.

All cash-effect writers lock structure, then cash book, before source records.
Journal rows use account-wide evidence; display filters never change balances.
"""

import hashlib
import json
from datetime import date, time
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Case, Count, F, Q, Sum, When
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.iam.services import finance_field_access, require_finance_workspace

from ...models.cash_balance import CashBook, CashOpeningRevision
from ...models.cash_journal import CashJournalAllocation, CashJournalEntry
from ..finance_projection import FinanceProjection
from .cash_queries import _filter_dates, money

ZERO = Decimal("0.00")
SALT = "annotation.company-cash-opening.v1"


def today():
    # Explicit instant prevents the attendance test clock from changing cash source dates.
    return timezone.localtime(timezone.now()).date()


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()


def lock_cash_book():
    """Caller holds structure mutation lock inside transaction.atomic."""
    CashBook.objects.get_or_create(pk=1)
    return CashBook.objects.select_for_update().get(pk=1)


def advance_cash_book(book):
    book.version += 1
    book.save(update_fields=["version"])


def balance_capabilities(actor, *, context=None):
    from modules.iam.models import User

    context = require_finance_workspace(actor, context=context)
    legacy_user = None if context.granular else User.objects.get(pk=actor.pk)

    def allowed(code):
        return (
            context.scopes.get("annotation." + code) == "all"
            if legacy_user is None
            else legacy_user.has_perm("annotation." + code)
        )

    access = finance_field_access(actor, "cash_balance", context=context)
    view = allowed("view_cash_balance")
    edit = view and all(
        access[k]["editable"]
        for k in ("opening_date", "opening_amount", "reason", "evidence_reference")
    )
    preview = edit and all(
        access[k]["read"] == "full"
        for k in ("source_count", "source_income", "source_expense", "pending_count")
    )
    return {
        "can_view_balance": view,
        "can_confirm_opening": preview and allowed("confirm_cash_opening"),
        "can_correct_opening": preview and allowed("correct_cash_opening"),
    }


def _authorize(actor, *, correction=None):
    context = require_finance_workspace(actor)
    caps = balance_capabilities(actor, context=context)
    key = (
        "can_view_balance"
        if correction is None
        else "can_correct_opening"
        if correction
        else "can_confirm_opening"
    )
    if not caps[key]:
        raise PermissionDenied("无公司资金操作权限")
    return context, caps


def _ledger():
    return list(
        CashJournalEntry.objects.order_by("business_date", "id").values(
            "id",
            "business_date",
            "income",
            "expense",
            "status",
            "is_opening",
            "inclusion_state",
            "version",
        )
    )


def _effective(row):
    return (
        row["status"] == "ACTIVE" and not row["is_opening"] and row["inclusion_state"] == "POSTED"
    )


def _pending(row):
    # Old opening-like and void records still require explicit review before formal totals.
    return row["inclusion_state"] == "PENDING_REVIEW"


def _calculate(book, rows, start, end):
    opening = book.opening_date if book else None
    start = start or opening or today()
    end = end or today()
    relevant = [r for r in rows if opening and r["business_date"] >= opening]
    pending = [r for r in relevant if _pending(r)]
    valid = [r for r in relevant if _effective(r)]

    def at(bound, inclusive=True):
        if (
            not opening
            or bound < opening
            or any(
                r["business_date"] <= bound if inclusive else r["business_date"] < bound
                for r in pending
            )
        ):
            return None
        return money(
            book.opening_amount
            + sum(
                (
                    r["income"] - r["expense"]
                    for r in valid
                    if (r["business_date"] <= bound if inclusive else r["business_date"] < bound)
                ),
                ZERO,
            )
        )

    within = [r for r in valid if start <= r["business_date"] <= end]
    uncertain_period = (
        not opening or start < opening or any(start <= r["business_date"] <= end for r in pending)
    )
    return {
        "version": book.version if book else 0,
        "opening_version": book.opening_version if book else 0,
        "opening_date": opening,
        "opening_amount": money(book.opening_amount) if opening else None,
        "currency": "CNY",
        "date_from": start,
        "date_to": end,
        "current_balance": at(today()),
        "period_opening": at(start, False),
        "period_income": None
        if uncertain_period
        else money(sum((r["income"] for r in within), ZERO)),
        "period_expense": None
        if uncertain_period
        else money(sum((r["expense"] for r in within), ZERO)),
        "period_closing": at(end),
        "pending_count": sum(r["business_date"] <= max(today(), end) for r in pending),
        "readiness": "OPENING_UNCONFIRMED"
        if not opening
        else "PENDING_REVIEW"
        if any(r["business_date"] <= max(today(), end) for r in pending)
        else "READY",
    }


@transaction.atomic
def cash_balance(actor, *, date_from=None, date_to=None):
    context, caps = _authorize(actor)
    start, end = _filter_dates(date_from, date_to)
    return _account_company_balance(actor, start, end, context)


@transaction.atomic
def legacy_cash_balance(actor, *, date_from=None, date_to=None):
    context, caps = _authorize(actor)
    start, end = _filter_dates(date_from, date_to)
    book = CashBook.objects.select_for_update().filter(pk=1).first()
    rows = [r for r in _ledger() if r["id"] <= (book.archived_through_entry_id if book else 0)]
    result = _calculate(book, rows, start, end)
    projection = FinanceProjection(actor, context=context)
    output = projection.row("cash_balance", result)
    from .cash_adjustments import balance_adjustment_capabilities

    output.update(balance_adjustment_capabilities(actor))
    output["can_reconcile_balance"] = False
    output.update(
        opening_version=result["opening_version"],
        can_confirm_opening=False,
        can_correct_opening=False,
    )
    access = projection.access("cash_balance")
    output["trend"], output["trend_truncated"] = (
        _trend(book, rows, result["date_from"], result["date_to"])
        if access["trend"]["read"] == "full"
        else ([], False)
    )
    return output


def _trend(book, rows, start, end):
    if not book or not book.opening_date:
        return [], False
    # Change points plus endpoints; linear prefix pass, at most 366 response points.
    dates = sorted(
        {start, end} | {r["business_date"] for r in rows if start <= r["business_date"] <= end}
    )
    truncated = len(dates) > 366
    dates = dates[-366:]
    amount, pending, index = book.opening_amount, False, 0
    result = []
    for day in dates:
        while index < len(rows) and rows[index]["business_date"] <= day:
            row = rows[index]
            index += 1
            if row["business_date"] < book.opening_date:
                continue
            pending |= _pending(row)
            if _effective(row):
                amount += row["income"] - row["expense"]
        result.append(
            {
                "date": day.isoformat(),
                "balance": None if pending or day < book.opening_date else money(amount),
            }
        )
    return result, truncated


def enrich_balances(actor, items):
    if not items:
        return items
    for item in items:
        item.update(balance=None, balance_before=None, balance_status=None)
    return _account_running_balances(actor, items)


def _validate(schema, data):
    try:
        return schema.model_validate(data).model_dump()
    except ValidationError:
        raise HttpError(422, "期初日期、金额或依据不合法") from None


def _sources(opening_date):
    rows = _ledger()
    links = list(
        CashJournalAllocation.objects.filter(is_active=True)
        .order_by("id")
        .values(
            "id",
            "entry_id",
            "amount",
            "receivable_id",
            "finance_approval_id",
            "category",
            "object_key",
        )
    )
    selected = [r for r in rows if r["business_date"] >= opening_date]
    valid = [r for r in selected if _effective(r)]
    summary = {
        "source_count": len(selected),
        "source_income": money(sum((r["income"] for r in valid), ZERO)),
        "source_expense": money(sum((r["expense"] for r in valid), ZERO)),
        "pending_count": sum(_pending(r) for r in selected),
    }
    return _hash({"rows": rows, "links": links}), summary


@transaction.atomic
def preview_cash_opening(actor, data):
    _authorize(actor)
    raise HttpError(409, "旧总账只读，请在银行账户确认账户期初")


@transaction.atomic
def confirm_cash_opening(actor, data):
    _authorize(actor)
    raise HttpError(409, "旧总账只读，请在银行账户确认账户期初")


def cash_opening_history(actor, *, offset=0, limit=50):
    context, _caps = _authorize(actor)
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    rows = CashOpeningRevision.objects.select_related("actor").order_by("-version")
    projection = FinanceProjection(actor, context=context)
    items = []
    for row in rows[offset : offset + limit]:
        result = projection.row(
            "cash_balance",
            {
                "id": row.pk,
                "version": row.version,
                "created_at": row.created_at,
                "opening_date": row.opening_date,
                "opening_amount": money(row.opening_amount),
                "reason": row.reason,
                "evidence_reference": row.evidence_reference,
            },
        )
        # Actor is separately controlled by the existing finance history-actor field.
        result["actor_id"] = (
            row.actor_id if projection.access("cash")["history_actor"]["read"] == "full" else None
        )
        result["actor_name"] = (
            (row.actor.get_full_name() or row.actor.username)
            if projection.access("cash")["history_actor"]["read"] == "full"
            else None
        )
        result["book_version"] = row.book_version
        items.append(result)
    return {
        "items": items,
        "total": rows.count(),
        "field_access": projection.access("cash_balance"),
    }


def _account_company_balance(actor, start, end, context):
    from ..banking.balances import bank_balances
    from .cash_adjustments import balance_adjustment_capabilities

    value = bank_balances(actor, date_from=start, date_to=end)
    items = value["items"]

    def total(key):
        return (
            money(sum((Decimal(row[key]) for row in items), ZERO))
            if items and all(row.get(key) is not None for row in items)
            else None
        )

    result = dict(
        version=0,
        opening_version=0,
        opening_date=min((r["opening_date"] for r in items if r.get("opening_date")), default=None),
        opening_amount=total("opening_amount"),
        currency="CNY",
        date_from=start
        or min((r["opening_date"] for r in items if r.get("opening_date")), default=today()),
        date_to=end or today(),
        current_balance=value["total_balance"],
        period_opening=total("period_opening"),
        period_income=value["period_income"],
        period_expense=value["period_expense"],
        period_closing=total("period_closing"),
        pending_count=sum(row.get("readiness") != "READY" for row in items),
        readiness="READY"
        if items and all(row.get("readiness") == "READY" for row in items)
        else "PENDING_REVIEW",
    )
    output = FinanceProjection(actor, context=context).row("cash_balance", result)
    output.update(
        opening_version=0,
        can_confirm_opening=False,
        can_correct_opening=False,
        trend=[],
        trend_truncated=False,
    )
    output.update(balance_adjustment_capabilities(actor))
    output["can_reconcile_balance"] = False
    output["can_reconcile_balance"] = False
    return output


def _account_running_balances(actor, items):
    from modules.iam.services import finance_field_access

    from ...models.banking import BankAccount

    bank_access = finance_field_access(actor, "bank")
    visible = all(
        bank_access[k]["read"] == "full"
        for k in ("opening_date", "opening_amount", "current_balance")
    )
    if not visible:
        return items
    from ...models.bank_imports import BankImportRow
    from ..banking.balances import unreconciled_import_accounts

    selected = {item["id"]: item for item in items}
    for item in items:
        item["balance_status"] = "BEFORE_OPENING"
    accounts = {
        account.pk: account
        for account in BankAccount.objects.filter(
            pk__in={item["bank_account_id"] for item in items if item["bank_account_id"]},
            opening_date__isnull=False,
        ).only("opening_amount", "opening_date", "version")
    }
    days = [
        date.fromisoformat(item["business_date"])
        for item in items
        if item["bank_account_id"] in accounts
    ]
    if not days:
        return items
    start, end = min(days), max(days)
    eligible = CashJournalEntry.objects.filter(
        bank_account_id__in=accounts,
        business_date__gte=F("bank_account__opening_date"),
    )
    totals = {pk: account.opening_amount or ZERO for pk, account in accounts.items()}
    pending = unreconciled_import_accounts(accounts.values())
    pending.update(pk for pk, account in accounts.items() if account.opening_amount is None)
    # One statement sees a single ledger revision, even when a correction moves an
    # expense from the prefix into the displayed interval. Keep one group per
    # window entry; all earlier amounts and later active warnings share a group.
    in_window = Q(business_date__range=(start, end))
    posted = Q(status="ACTIVE", inclusion_state="POSTED", is_opening=False)
    review = Q(inclusion_state="PENDING_REVIEW")
    active_review = Q(status="ACTIVE") & review
    activity = (
        eligible.filter(Q(business_date__lte=end) | active_review)
        .order_by()
        .values(
            "bank_account_id",
            entry_id=Case(When(in_window, then="pk")),
            entry_day=Case(When(in_window, then="business_date")),
        )
        .annotate(
            net=Sum(F("income") - F("expense"), filter=posted),
            reviews=Count("pk", filter=review),
            active_reviews=Count("pk", filter=active_review),
        )
    )
    rows = []
    for row in activity:
        account_id = row["bank_account_id"]
        if row["active_reviews"]:
            pending.add(account_id)
        if row["entry_id"] is None:
            totals[account_id] += row["net"] or ZERO
            if row["reviews"]:
                pending.add(account_id)
        else:
            rows.append(row)
    source_times = {
        row["entry_id"]: timezone.localtime(row["transaction_at"]).time().replace(tzinfo=None)
        for row in BankImportRow.objects.filter(
            status__in=["POSTED", "MATCHED"],
            batch__status="CONFIRMED",
            entry__in=eligible.filter(in_window),
            transaction_at__isnull=False,
        ).values("entry_id", "transaction_at")
    }
    rows.sort(
        key=lambda row: (
            row["entry_day"],
            source_times.get(row["entry_id"], time.min),
            row["entry_id"],
        )
    )
    date_only_days = {
        (row["bank_account_id"], row["entry_day"])
        for row in rows
        if row["entry_id"] not in source_times and row["net"] is not None
    }
    for row in rows:
        account_id = row["bank_account_id"]
        before = totals[account_id]
        if row["reviews"]:
            pending.add(account_id)
        if row["net"] is not None:
            totals[account_id] += row["net"]
        if row["entry_id"] in selected:
            item = selected[row["entry_id"]]
            uncertain_time = (
                row["entry_id"] in source_times and (account_id, row["entry_day"]) in date_only_days
            )
            known = account_id not in pending and not uncertain_time
            balance = money(totals[account_id]) if known else None
            item.update(
                balance_before=money(before) if known else None,
                balance=balance,
                account_balance=balance,
                balance_status="PENDING_REVIEW"
                if account_id in pending
                else "TIME_UNCERTAIN"
                if uncertain_time
                else "READY",
            )
    return items
