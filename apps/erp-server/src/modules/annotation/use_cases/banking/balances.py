"""Account-only balances, explicit cutover and revision-bound reconciliations."""

from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, Max, OuterRef, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from ...bank_schemas import BankReconciliationInput
from ...models.bank_imports import BankImportBatch, BankImportIdentity, BankImportRow
from ...models.banking import Bank, BankAccount, BankReconciliation
from ...models.cash_journal import CashJournalEntry
from ..operations.cash_balance import today
from ..operations.cash_commands import _validate, command_hash
from ..operations.cash_queries import _filter_dates
from .access import access, bank_read_scope, project, require_bank_action, require_fields
from .accounts import account_out, audit, lock_banking, page, remember, replay

ZERO = Decimal("0.00")
MAX_RECONCILIATION_AMOUNT = Decimal("9999999999999999.99")
LEDGER_FIELDS = (
    "id",
    "business_date",
    "income",
    "expense",
    "status",
    "inclusion_state",
    "is_opening",
    "version",
)


def ledger(account):
    return list(account.cash_entries.order_by("business_date", "pk").values(*LEDGER_FIELDS))


def missing_duplicate_source():
    """A skipped repeat is covered only while its exact bank fact is booked."""
    booked = BankImportIdentity.objects.filter(
        account_id=OuterRef("batch__account_id"),
        reference=Concat(OuterRef("batch__format"), Value(":"), OuterRef("reliable_reference")),
        fingerprint=OuterRef("fingerprint"),
        row__entry__status="ACTIVE",
        row__entry__inclusion_state="POSTED",
    )
    return Exists(
        BankImportRow.objects.filter(
            ~Exists(booked), batch_id=OuterRef("pk"), status="SKIPPED"
        ).exclude(reliable_reference="")
    )


def _reconciliation_versions(account):
    # Closing is irreversible and never changes the opening or the ledger. A later
    # check for this closed account is also valid. Never span an opening correction.
    if account.status == "CLOSED":
        return (account.version, account.version - 1)
    return (account.version,)


def unreconciled_import_accounts(accounts, *, ledgers=None):
    """Find skipped/conflicted imports without a covering zero-difference reconciliation."""
    account_versions = {account.pk: _reconciliation_versions(account) for account in accounts}
    batches = list(
        BankImportBatch.objects.filter(
            Q(completeness_pending=True) | missing_duplicate_source(),
            account_id__in=account_versions,
            status="CONFIRMED",
        )
        .values("pk", "account_id", "confirmed_at")
        .annotate(latest=Max("rows__transaction_at"))
    )
    # 即使批次确认时因已有入账跳过重复行而未标记 completeness_pending，
    # 一旦原入账批次被撤销或对应日记账被作废/非 POSTED，该跳过行即形成未核对缺口。
    skipped_candidates = list(
        BankImportRow.objects.filter(
            batch__account_id__in=account_versions,
            batch__status="CONFIRMED",
            status="SKIPPED",
        )
        .exclude(reliable_reference="")
        .values(
            "batch_id",
            "batch__account_id",
            "batch__format",
            "batch__confirmed_at",
            "reliable_reference",
            "transaction_at",
        )
    )
    if skipped_candidates:
        ref_keys = {
            (row["batch__account_id"], f"{row['batch__format']}:{row['reliable_reference']}")
            for row in skipped_candidates
        }
        identity_map = {}
        for item in BankImportIdentity.objects.filter(
            account_id__in=account_versions,
            reference__in={ref for _, ref in ref_keys},
        ).values(
            "account_id",
            "reference",
            "row__status",
            "row__batch__status",
            "row__batch__cancelled_at",
            "row__entry__status",
            "row__entry__inclusion_state",
            "row__entry__updated_at",
        ):
            identity_map[(item["account_id"], item["reference"])] = item
        gap_by_batch = {b["pk"]: b for b in batches}
        for row in skipped_candidates:
            key = (row["batch__account_id"], f"{row['batch__format']}:{row['reliable_reference']}")
            ident = identity_map.get(key)
            covered = bool(
                ident
                and ident["row__status"] in {"POSTED", "MATCHED"}
                and ident["row__batch__status"] == "CONFIRMED"
                and ident["row__entry__status"] == "ACTIVE"
                and ident["row__entry__inclusion_state"] == "POSTED"
            )
            if covered:
                continue
            invalidated_at = None
            if ident:
                invalidated_at = (
                    ident["row__batch__cancelled_at"] or ident["row__entry__updated_at"]
                )
            eff_confirmed = row["batch__confirmed_at"]
            if invalidated_at and (eff_confirmed is None or invalidated_at > eff_confirmed):
                eff_confirmed = invalidated_at
            existing_gap = gap_by_batch.get(row["batch_id"])
            if existing_gap is None:
                entry = {
                    "pk": row["batch_id"],
                    "account_id": row["batch__account_id"],
                    "confirmed_at": eff_confirmed,
                    "latest": row["transaction_at"],
                }
                batches.append(entry)
                gap_by_batch[row["batch_id"]] = entry
            else:
                if eff_confirmed and (
                    existing_gap["confirmed_at"] is None
                    or eff_confirmed > existing_gap["confirmed_at"]
                ):
                    existing_gap["confirmed_at"] = eff_confirmed
                if row["transaction_at"] and (
                    existing_gap["latest"] is None or row["transaction_at"] > existing_gap["latest"]
                ):
                    existing_gap["latest"] = row["transaction_at"]
    if not batches:
        return set()

    accounts_with_gaps = {batch["account_id"] for batch in batches}
    # A correction can change the opening amount without changing the ledger digest.
    # Require the same account version that supplied the displayed opening amount.
    matching_versions = Q()
    for account_id in accounts_with_gaps:
        matching_versions |= Q(
            account_id=account_id, account_version__in=account_versions[account_id]
        )
    checks = defaultdict(list)
    # Select the latest check before filtering zero differences, or a superseded
    # zero can conceal a newly discovered discrepancy on the same cutoff date.
    daily_checks = (
        BankReconciliation.objects.filter(matching_versions)
        .order_by("account_id", "as_of_date", "-created_at", "-pk")
        .distinct("account_id", "as_of_date")
        .values_list("account_id", "ledger_digest", "created_at", "as_of_date", "difference")
    )
    for account_id, digest, created, as_of, difference in daily_checks:
        if difference == ZERO:
            checks[account_id].append((digest, created, as_of))
    if not checks:
        return accounts_with_gaps

    if ledgers is None:
        # The posted digest covers the whole account in ledger() order, including later rows.
        ledgers = defaultdict(list)
        for row in (
            CashJournalEntry.objects.filter(bank_account_id__in=checks)
            .order_by("business_date", "pk")
            .values("bank_account_id", *LEDGER_FIELDS)
        ):
            account_id = row.pop("bank_account_id")
            ledgers[account_id].append(row)
    digests = {account_id: command_hash(ledgers.get(account_id, [])) for account_id in checks}
    unresolved = set()
    for batch in batches:
        account_id, confirmed = batch["account_id"], batch["confirmed_at"]
        # A fully skipped file with no valid transaction date is covered from its confirmation day.
        last = batch["latest"] or confirmed
        last_date = timezone.localtime(last).date() if last else None
        if (
            not last_date
            or not confirmed
            or not any(
                digest == digests[account_id] and created >= confirmed and as_of >= last_date
                for digest, created, as_of in checks.get(account_id, ())
            )
        ):
            unresolved.add(account_id)
    return unresolved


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
    incomplete = not ignore_incomplete and bool(
        unreconciled_import_accounts([account], ledgers={account.pk: rows})
    )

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
    for row in BankAccount.objects.select_related("bank", "company").order_by("id"):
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
            .order_by("-as_of_date", "-created_at", "-pk")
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
                        is_stale=latest.account_version not in _reconciliation_versions(row)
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
            is_stale=row.account_version not in _reconciliation_versions(row.account)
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
    system_balance = Decimal(computed)
    if abs(system_balance) > MAX_RECONCILIATION_AMOUNT:
        raise HttpError(409, "该日账面余额超出核对记录的金额范围，请核实期初和流水")
    difference = data["actual_balance"] - system_balance
    if abs(difference) > MAX_RECONCILIATION_AMOUNT:
        raise HttpError(422, "实际余额与账面余额的核对差额超出可记录范围，请核实余额和核对日期")
    result = BankReconciliation.objects.create(
        account=row,
        account_version=row.version,
        ledger_digest=command_hash(ledger(row)),
        system_balance=system_balance,
        difference=difference,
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
