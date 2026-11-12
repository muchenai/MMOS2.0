"""Account-only balances, explicit cutover and revision-bound reconciliations."""

from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ...bank_schemas import BankActivateInput, BankReconciliationInput
from ...models.banking import BankAccount, BankAccountMode, BankReconciliation
from ...models.cash_journal import CashJournalEntry
from ..operations.cash_balance import advance_cash_book, today
from ..operations.cash_commands import _validate, command_hash
from ..operations.cash_queries import _filter_dates
from .access import access, allowed, project, require_bank_action, require_fields
from .accounts import account_out, audit, lock_banking, page, remember, replay

ZERO = Decimal("0.00")


def ledger(account):
    return list(
        account.cash_entries.order_by("business_date", "pk").values(
            "id",
            "business_date",
            "income",
            "expense",
            "status",
            "inclusion_state",
            "is_opening",
            "version",
        )
    )


def calculate_account(account, start=None, end=None, *, ignore_incomplete=False):
    start = start or account.opening_date or today()
    end = end or today()
    rows = ledger(account)
    valid = [
        r
        for r in rows
        if account.opening_date
        and r["business_date"] >= account.opening_date
        and r["status"] == "ACTIVE"
        and r["inclusion_state"] == "POSTED"
        and not r["is_opening"]
    ]
    pending = [
        r
        for r in rows
        if account.opening_date
        and r["business_date"] >= account.opening_date
        and r["inclusion_state"] == "PENDING_REVIEW"
    ]
    # A skipped/conflicted source is an incompleteness warning, never a fabricated zero.
    imports = getattr(account, "bank_import_batches", None)
    reconciliations = account.reconciliations.filter(
        difference=0, account_version=account.version, ledger_digest=command_hash(rows)
    ).order_by("-created_at")
    incomplete = False
    if not ignore_incomplete and imports is not None:
        for batch in imports.filter(status="CONFIRMED", completeness_pending=True):
            last_date = batch.rows.aggregate(latest=Max("transaction_at"))["latest"]
            if last_date and hasattr(last_date, "date"):
                from django.utils import timezone

                last_date = timezone.localtime(last_date).date()
            elif batch.confirmed_at:
                from django.utils import timezone

                # Fully excluded invalid-date files can be closed by an explicit
                # account reconciliation covering the day of that decision.
                last_date = timezone.localtime(batch.confirmed_at).date()
            if (
                not last_date
                or not reconciliations.filter(
                    created_at__gte=batch.confirmed_at, as_of_date__gte=last_date
                ).exists()
            ):
                incomplete = True

    def at(day, inclusive=True):
        if (
            not account.opening_date
            or day < account.opening_date
            or incomplete
            or any(
                r["business_date"] <= day if inclusive else r["business_date"] < day
                for r in pending
            )
        ):
            return None
        return (
            format(
                account.opening_amount
                + sum(
                    (
                        r["income"] - r["expense"]
                        for r in valid
                        if r["business_date"] <= day
                        if inclusive
                    ),
                    ZERO,
                ),
                ".2f",
            )
            if inclusive
            else format(
                account.opening_amount
                + sum(
                    (r["income"] - r["expense"] for r in valid if r["business_date"] < day), ZERO
                ),
                ".2f",
            )
        )

    selected = [r for r in valid if start <= r["business_date"] <= end]
    uncertain = (
        not account.opening_date
        or start < account.opening_date
        or incomplete
        or any(start <= r["business_date"] <= end for r in pending)
    )
    return dict(
        current_balance=at(today()),
        period_opening=at(start, False),
        period_income=None
        if uncertain
        else format(sum((r["income"] for r in selected), ZERO), ".2f"),
        period_expense=None
        if uncertain
        else format(sum((r["expense"] for r in selected), ZERO), ".2f"),
        period_closing=at(end),
        readiness="OPENING_UNCONFIRMED"
        if not account.opening_date
        else "PENDING_REVIEW"
        if pending or incomplete
        else "READY",
    )


@transaction.atomic
def bank_balances(actor, *, date_from=None, date_to=None):
    require_bank_action(actor, "view")
    lock_banking()
    start, end = _filter_dates(date_from, date_to)
    mode = BankAccountMode.objects.filter(pk=1).first()
    items = []
    for row in BankAccount.objects.select_related("bank").order_by("id"):
        item = account_out(actor, row)
        item.update(project(actor, calculate_account(row, start, end)))
        latest = (
            row.reconciliations.filter(as_of_date__lte=end or today())
            .order_by("-as_of_date", "-created_at")
            .first()
        )
        if latest:
            item.update(
                project(
                    actor,
                    dict(
                        actual_balance=format(latest.actual_balance, ".2f"),
                        as_of_date=latest.as_of_date,
                        difference=format(latest.difference, ".2f"),
                        is_stale=latest.account_version != row.version
                        or latest.ledger_digest != command_hash(ledger(row)),
                    ),
                )
            )
            item["latest_reconciled_at"] = (
                latest.created_at if access(actor)["as_of_date"]["read"] == "full" else None
            )
        items.append(item)
    full = all(
        access(actor)[k]["read"] == "full"
        for k in ("total_balance", "current_balance", "opening_amount", "opening_date")
    )
    total = (
        format(sum((Decimal(i["current_balance"]) for i in items), ZERO), ".2f")
        if items and full and all(i.get("current_balance") is not None for i in items)
        else None
    )
    return dict(
        items=items,
        total_balance=total,
        account_mode_active=bool(mode and mode.opening_date),
        opening_date=mode.opening_date if mode else None,
        version=mode.version if mode else 0,
        field_access=access(actor),
        can_activate=allowed(actor, "manage")
        and not bool(mode and mode.opening_date)
        and all(
            access(actor)[k]["editable"]
            for k in ("opening_date", "opening_amount", "reason", "evidence_reference")
        ),
    )


@transaction.atomic
def bank_balances_activate(actor, data):
    require_bank_action(actor, "manage")
    book = lock_banking()
    data = _validate(BankActivateInput, data)
    require_fields(actor, ("opening_date", "opening_amount", "reason", "evidence_reference"))
    digest, previous = replay(actor, data, "activate")
    if previous:
        return bank_balances(actor)
    BankAccountMode.objects.get_or_create(pk=1)
    mode = BankAccountMode.objects.select_for_update().get(pk=1)
    if mode.opening_date or mode.version != data["version"]:
        raise HttpError(409, "账户模式已变更")
    if (
        data["opening_date"] > today()
        or not data["reason"].strip()
        or not data["evidence_reference"].strip()
    ):
        raise HttpError(422, "启用日期或依据无效")
    accounts = list(BankAccount.objects.select_for_update().exclude(status="CLOSED").order_by("id"))
    if not accounts or any(
        r.opening_date != data["opening_date"] or r.opening_amount is None for r in accounts
    ):
        raise HttpError(409, "请先确认所有账户的统一期初")
    if (
        CashJournalEntry.objects.filter(business_date__gte=data["opening_date"], status="ACTIVE")
        .exclude(inclusion_state="EXCLUDED")
        .filter(bank_account__isnull=True)
        .exists()
    ):
        raise HttpError(409, "启用日后仍有未归属流水")
    if CashJournalEntry.objects.filter(
        business_date__gte=data["opening_date"], inclusion_state="PENDING_REVIEW"
    ).exists():
        raise HttpError(409, "启用日后仍有待核对流水")
    mode.opening_date = data["opening_date"]
    mode.version += 1
    mode.actor = actor
    mode.reason = data["reason"]
    mode.evidence_reference = data["evidence_reference"]
    mode.save()
    advance_cash_book(book)
    audit(actor, "activated", mode)
    remember(actor, data, digest, {"version": mode.version})
    return bank_balances(actor)


def reconciliation_out(actor, row):
    return project(
        actor,
        dict(
            id=row.pk,
            account_id=row.account_id,
            as_of_date=row.as_of_date,
            actual_balance=format(row.actual_balance, ".2f"),
            system_balance=format(row.system_balance, ".2f"),
            difference=format(row.difference, ".2f"),
            reason=row.reason,
            evidence_reference=row.evidence_reference,
            created_at=row.created_at,
            is_stale=row.account.version != row.account_version
            or command_hash(ledger(row.account)) != row.ledger_digest,
        ),
    )


@transaction.atomic
def bank_reconcile(actor, account_id, data):
    require_bank_action(actor, "reconcile")
    lock_banking()
    data = _validate(BankReconciliationInput, data)
    require_fields(actor, ("as_of_date", "actual_balance", "reason", "evidence_reference"))
    require_fields(actor, ("current_balance", "opening_date", "opening_amount"), action="view")
    digest, previous = replay(actor, data, f"reconcile:{account_id}")
    row = get_object_or_404(BankAccount.objects.select_for_update(), pk=account_id)
    if previous:
        return reconciliation_out(
            actor, BankReconciliation.objects.select_related("account").get(pk=previous["id"])
        )
    if row.version != data["version"]:
        raise HttpError(409, "账户已变更，请刷新")
    if data["as_of_date"] > today():
        raise HttpError(422, "核对日期不能晚于今天")
    computed = calculate_account(row, end=data["as_of_date"], ignore_incomplete=True)[
        "period_closing"
    ]
    if computed is None:
        raise HttpError(409, "期初或来源未核对")
    result = BankReconciliation.objects.create(
        account=row,
        account_version=row.version,
        ledger_digest=command_hash(ledger(row)),
        system_balance=Decimal(computed),
        difference=data["actual_balance"] - Decimal(computed),
        actor=actor,
        **{k: v for k, v in data.items() if k not in {"version", "idempotency_key"}},
    )
    remember(actor, data, digest, {"id": result.pk})
    audit(actor, "reconciled", row)
    return reconciliation_out(actor, result)


def bank_reconciliations(actor, account_id, *, offset=0, limit=50):
    require_bank_action(actor, "view")
    get_object_or_404(BankAccount, pk=account_id)
    page(offset, limit)
    rows = (
        BankReconciliation.objects.filter(account_id=account_id)
        .select_related("account")
        .order_by("-id")
    )
    return dict(
        items=[reconciliation_out(actor, r) for r in rows[offset : offset + limit]],
        count=rows.count(),
    )
