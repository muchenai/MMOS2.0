"""Account-only balances, explicit cutover and revision-bound reconciliations."""

from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ...bank_schemas import BankReconciliationInput
from ...models.banking import Bank, BankAccount, BankReconciliation
from ..operations.cash_balance import today
from ..operations.cash_commands import _validate, command_hash
from ..operations.cash_queries import _filter_dates
from .access import access, bank_read_scope, project, require_bank_action, require_fields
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


def calculate_account(
    account, start=None, end=None, *, ignore_incomplete=False, rows=None, internal=None
):
    start = start or account.opening_date or today()
    end = end or today()
    rows = ledger(account) if rows is None else rows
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
        and r["status"] == "ACTIVE"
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
            or account.opening_amount is None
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
        or account.opening_amount is None
        or start < account.opening_date
        or incomplete
        or any(start <= r["business_date"] <= end for r in pending)
    )
    from ...models.banking import BankTransferIntent
    from .transfers import transfer_ids

    internal = (
        internal
        if internal is not None
        else transfer_ids()
        | set(BankTransferIntent.objects.filter(status="ACTIVE").values_list("entry_id", flat=True))
    )
    external = [r for r in selected if r["id"] not in internal]
    return dict(
        external_income=None
        if uncertain
        else format(sum((r["income"] for r in external), ZERO), ".2f"),
        external_expense=None
        if uncertain
        else format(sum((r["expense"] for r in external), ZERO), ".2f"),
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
        if not account.opening_date or account.opening_amount is None
        else "PENDING_REVIEW"
        if pending or incomplete
        else "READY",
    )


@transaction.atomic
def bank_balances(actor, *, date_from=None, date_to=None):
    require_bank_action(actor, "view")
    return _bank_balances_read(actor, date_from=date_from, date_to=date_to)


@bank_read_scope
def _bank_balances_read(actor, *, date_from=None, date_to=None):
    # Build a fresh permission snapshot after lock acquisition; discard on return.
    require_bank_action(actor, "view")
    start, end = _filter_dates(date_from, date_to)
    items = []
    for row in BankAccount.objects.select_related("bank").order_by("id"):
        item = account_out(actor, row)
        calculated = calculate_account(row, start, end)
        item.update(project(actor, calculated))
        for key in ("income", "expense"):
            item["external_" + key] = (
                calculated["external_" + key]
                if access(actor)["period_" + key]["read"] == "full"
                else None
            )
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

    def aggregate(members, key):
        return (
            format(sum((Decimal(i[key]) for i in members), ZERO), ".2f")
            if members and all(i.get(key) is not None for i in members)
            else None
        )

    groups = []
    fields = access(actor)
    for bank in Bank.objects.order_by("id"):
        members = [item for item in items if item.get("bank_id") == bank.pk]
        group = project(
            actor,
            dict(
                bank_id=bank.pk,
                bank_name=bank.name,
                **{
                    key: aggregate(members, key)
                    for key in (
                        "opening_amount",
                        "current_balance",
                        "period_opening",
                        "period_income",
                        "period_expense",
                        "period_closing",
                    )
                },
            ),
        )
        group["id"] = bank.pk
        group["account_count"] = len(members) if fields["bank_id"]["read"] == "full" else None
        group["readiness"] = (
            "READY"
            if members and all(i.get("readiness") == "READY" for i in members)
            else "PENDING_REVIEW"
        )
        if fields["readiness"]["read"] != "full":
            group["readiness"] = None
        groups.append(group)
    return dict(
        items=items,
        banks=groups,
        total_balance=total,
        period_income=aggregate(items, "external_income"),
        period_expense=aggregate(items, "external_expense"),
        field_access=fields,
    )


@transaction.atomic
def bank_balances_activate(actor, data):
    """Deprecated compatibility no-op. Existing clients cannot create a global gate."""
    require_bank_action(actor, "manage")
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
