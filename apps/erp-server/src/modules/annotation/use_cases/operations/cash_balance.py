"""Company CNY balance and signed, revision-bound opening confirmation.

All cash-effect writers lock structure, then cash book, before source records.
Read projections batch the full ledger once; row filters never change balances.
"""

import hashlib
import json
from decimal import Decimal

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from modules.audit.services import record_business_operation
from modules.iam.services import finance_field_access, require_finance_workspace
from modules.organization.services import lock_structure_mutation

from ...cash_balance_schemas import CashOpeningConfirmInput, CashOpeningPreviewInput
from ...models.cash_balance import CashBook, CashOpeningRevision
from ...models.cash_journal import CashJournalAllocation, CashJournalEntry
from ..finance_projection import FinanceProjection, require_payload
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
    context = context or require_finance_workspace(actor)
    from modules.iam.models import User

    current = User.objects.get(pk=actor.pk)

    def allowed(code):
        return (
            context.scopes.get("annotation." + code) == "all"
            if context.granular
            else current.has_perm("annotation." + code)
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
    from ..banking.accounts import bank_mode_active

    if bank_mode_active():
        return _account_company_balance(actor, start, end, context)
    book = CashBook.objects.select_for_update().filter(pk=1).first()
    rows = _ledger()
    result = _calculate(book, rows, start, end)
    projection = FinanceProjection(actor, context=context)
    output = projection.row("cash_balance", result)
    from .cash_adjustments import balance_adjustment_capabilities

    output.update(balance_adjustment_capabilities(actor))
    output.update(
        opening_version=result["opening_version"],
        can_confirm_opening=not bool(book and book.opening_date) and caps["can_confirm_opening"],
        can_correct_opening=bool(book and book.opening_date) and caps["can_correct_opening"],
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
    context = require_finance_workspace(actor)
    caps = balance_capabilities(actor, context=context)
    access = finance_field_access(actor, "cash_balance", context=context)
    allowed = caps["can_view_balance"] and all(
        access[k]["read"] == "full" for k in ("opening_date", "opening_amount", "current_balance")
    )
    for item in items:
        item.update(balance=None, balance_before=None, balance_status=None)
    from ..banking.accounts import bank_mode_active

    if bank_mode_active():
        return _account_running_balances(actor, items)
    if not allowed:
        return items
    with transaction.atomic():
        book = CashBook.objects.select_for_update().filter(pk=1).first()
        if not book or not book.opening_date:
            for item in items:
                item["balance_status"] = "OPENING_UNCONFIRMED"
            return items
        selected = {item["id"]: item for item in items}
        amount, pending = book.opening_amount, False
        for row in _ledger():
            if row["business_date"] < book.opening_date:
                if row["id"] in selected:
                    selected[row["id"]]["balance_status"] = "BEFORE_OPENING"
                continue
            before = None if pending else money(amount)
            pending |= _pending(row)
            if _effective(row):
                amount += row["income"] - row["expense"]
            if row["id"] in selected:
                selected[row["id"]].update(
                    balance_before=before,
                    balance=None if pending else money(amount),
                    balance_status="PENDING_REVIEW" if pending else "READY",
                )
    return items


def _validate(schema, data):
    try:
        return schema.model_validate(data).model_dump()
    except ValidationError:
        raise HttpError(422, "期初日期、金额或依据不合法") from None


def _sources(opening_date):
    rows = _ledger()
    links = list(
        CashJournalAllocation.objects.order_by("id").values(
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
    lock_structure_mutation()
    book = lock_cash_book()
    from ..banking.accounts import bank_mode_active

    if bank_mode_active():
        raise HttpError(409, "账户模式已启用，请维护账户期初")
    context, _caps = _authorize(actor, correction=bool(book.opening_date))
    data = _validate(CashOpeningPreviewInput, data)
    require_payload(actor, "cash_balance", data, context=context)
    if data["opening_date"] > today() or data["version"] != book.version:
        raise HttpError(409, "期初日期或资金版本已变更，请重新预览")
    if book.opening_date and not data["reason"].strip():
        raise HttpError(422, "更正期初必须填写原因")
    digest, summary = _sources(data["opening_date"])
    proposal = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    proposal["opening_amount"] = money(data["opening_amount"])
    token = signing.dumps(
        {
            "actor_id": actor.pk,
            "proposal": proposal,
            "source_digest": digest,
            "opening_version": book.opening_version,
        },
        salt=SALT,
        compress=True,
    )
    return {
        **proposal,
        **summary,
        "preview_token": token,
        "field_access": finance_field_access(actor, "cash_balance", context=context),
    }


@transaction.atomic
def confirm_cash_opening(actor, data):
    lock_structure_mutation()
    book = lock_cash_book()
    from ..banking.accounts import bank_mode_active

    if bank_mode_active():
        raise HttpError(409, "账户模式已启用，请维护账户期初")
    data = _validate(CashOpeningConfirmInput, data)
    try:
        signed = signing.loads(data["preview_token"], salt=SALT)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if signed["actor_id"] != actor.pk:
        raise HttpError(409, "预览已失效，请重新预览")
    proposal = _validate(CashOpeningPreviewInput, signed["proposal"])
    context, _caps = _authorize(actor, correction=signed["opening_version"] > 0)
    require_payload(actor, "cash_balance", proposal, context=context)
    digest = _hash(signed)
    previous = CashOpeningRevision.objects.filter(
        actor=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.request_hash != digest:
            raise HttpError(409, "请求标识已用于另一项操作")
        return cash_balance(actor)
    # Expiry limits new execution, not recovery of an authenticated durable receipt.
    try:
        signing.loads(data["preview_token"], salt=SALT, max_age=1800)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    source_digest, summary = _sources(proposal["opening_date"])
    if (
        proposal["version"] != book.version
        or signed["opening_version"] != book.opening_version
        or signed["source_digest"] != source_digest
    ):
        raise HttpError(409, "资金来源已变更，请重新预览")
    if proposal["opening_date"] > today() or (book.opening_date and not proposal["reason"].strip()):
        raise HttpError(422, "期初日期或更正原因无效")
    book.opening_date = proposal["opening_date"]
    book.opening_amount = proposal["opening_amount"]
    book.opening_version += 1
    book.version += 1
    book.save()
    CashOpeningRevision.objects.create(
        book=book,
        version=book.opening_version,
        book_version=book.version,
        opening_date=book.opening_date,
        opening_amount=book.opening_amount,
        reason=proposal["reason"],
        evidence_reference=proposal["evidence_reference"],
        source_digest=source_digest,
        source_summary=summary,
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
    )
    record_business_operation(
        actor=actor,
        action="cash_balance.opening_confirmed",
        object_type="cash_book",
        object_id=1,
        before={"version": proposal["version"]},
        after={"version": book.version, "opening_version": book.opening_version},
    )
    return cash_balance(actor)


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
        version=value["version"],
        opening_version=value["version"],
        opening_date=value["opening_date"],
        opening_amount=total("opening_amount"),
        currency="CNY",
        date_from=start or value["opening_date"],
        date_to=end or today(),
        current_balance=value["total_balance"],
        period_opening=total("period_opening"),
        period_income=total("period_income"),
        period_expense=total("period_expense"),
        period_closing=total("period_closing"),
        pending_count=sum(row.get("readiness") != "READY" for row in items),
        readiness="READY"
        if items and all(row.get("readiness") == "READY" for row in items)
        else "PENDING_REVIEW",
    )
    output = FinanceProjection(actor, context=context).row("cash_balance", result)
    output.update(
        opening_version=value["version"],
        can_confirm_opening=False,
        can_correct_opening=False,
        trend=[],
        trend_truncated=False,
    )
    output.update(balance_adjustment_capabilities(actor))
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
    from datetime import time

    from django.utils import timezone

    from ...models.bank_imports import BankImportRow
    from ..banking.balances import calculate_account

    accounts = {row.pk: row for row in BankAccount.objects.all()}
    incomplete = {
        key for key, row in accounts.items() if calculate_account(row)["readiness"] != "READY"
    }
    source_times = {
        row["entry_id"]: timezone.localtime(row["transaction_at"]).time().replace(tzinfo=None)
        for row in BankImportRow.objects.filter(
            status__in=["POSTED", "MATCHED"],
            batch__status="CONFIRMED",
            entry__isnull=False,
            transaction_at__isnull=False,
        ).values("entry_id", "transaction_at")
    }
    selected = {item["id"]: item for item in items}
    totals = {key: row.opening_amount for key, row in accounts.items()}
    pending = set()
    rows = list(
        CashJournalEntry.objects.order_by("business_date", "pk").values(
            "id",
            "bank_account_id",
            "business_date",
            "income",
            "expense",
            "status",
            "is_opening",
            "inclusion_state",
        )
    )
    rows.sort(
        key=lambda row: (row["business_date"], source_times.get(row["id"], time.min), row["id"])
    )
    date_only_days = {
        (row["bank_account_id"], row["business_date"])
        for row in rows
        if row["id"] not in source_times and _effective(row)
    }
    for row in rows:
        account = accounts.get(row["bank_account_id"])
        if not account or not account.opening_date or row["business_date"] < account.opening_date:
            if row["id"] in selected:
                selected[row["id"]]["balance_status"] = "BEFORE_OPENING"
            continue
        before = totals[account.pk]
        if _pending(row) or account.pk in incomplete:
            pending.add(account.pk)
        if _effective(row):
            totals[account.pk] += row["income"] - row["expense"]
        if row["id"] in selected:
            item = selected[row["id"]]
            uncertain_time = (
                row["id"] in source_times and (account.pk, row["business_date"]) in date_only_days
            )
            item.update(
                balance_before=None if account.pk in pending or uncertain_time else money(before),
                balance=None
                if account.pk in pending or uncertain_time
                else money(totals[account.pk]),
                account_balance=None
                if account.pk in pending or uncertain_time
                else money(totals[account.pk]),
                balance_status="PENDING_REVIEW"
                if account.pk in pending
                else "TIME_UNCERTAIN"
                if uncertain_time
                else "READY",
            )
    return items
