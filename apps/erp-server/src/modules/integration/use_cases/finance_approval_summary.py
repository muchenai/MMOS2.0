"""Payment totals for the finance approval ledger, on the same basis as its columns."""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .finance_approval_access import actor_for_finance, finance_record_rows
from .finance_payment_targets import (
    PAYMENT_TYPES,
    REFUNDABLE_PAYMENT_TYPES,
    ZERO,
    finance_payment_totals,
)

# Cash totals are read per batch so the query count does not grow with the ledger.
_BATCH = 1000
# Field access is decided per actor, so a withheld field hides the whole figure.
_PENDING_FIELDS = ("approved_amount", "paid_amount", "unpaid_amount", "currency", "conclusion")


def finance_approval_payment_summary(actor, *, approval_type=None):
    """待付 counts approved records with an unpaid balance; 已付 is the cumulative cash paid."""
    from modules.annotation.services import (
        expense_loan_offset_totals,
        finance_approval_net_cash_totals,
    )
    from modules.iam.services import finance_field_access, require_finance_workspace

    actor = actor_for_finance(actor)
    rows = finance_record_rows(actor)
    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "finance_approval", context=context)
    if approval_type and access["approval_type"]["read"] != "full":
        raise PermissionDenied
    # Foreign-currency and never-read records have no payment columns in the ledger.
    rows = rows.filter(
        approval_type__in=PAYMENT_TYPES, currency="CNY", last_success_at__isnull=False
    )
    if approval_type:
        rows = rows.filter(approval_type=approval_type)
    facts = list(
        rows.order_by("pk").values_list("pk", "approval_type", "approved_amount", "conclusion")
    )
    paid_total = unpaid_total = ZERO
    unpaid_count = 0
    for start in range(0, len(facts), _BATCH):
        batch = facts[start : start + _BATCH]
        paid = finance_payment_totals([pk for pk, *_ in batch])
        refundable = [pk for pk, kind, *_ in batch if kind in REFUNDABLE_PAYMENT_TYPES]
        claims = [pk for pk, kind, *_ in batch if kind == "EXPENSE_CLAIM"]
        net = finance_approval_net_cash_totals(refundable) if refundable else {}
        offsets = expense_loan_offset_totals(claims) if claims else {}
        for pk, kind, amount, conclusion in batch:
            gross = paid.get(pk, ZERO)
            paid_total += gross
            if conclusion != "APPROVED" or amount is None:
                continue
            # Refundable payments settle by net cash (plus loan offsets for expense claims);
            # loan repayments do not reopen a loan approval for re-disbursement.
            settled = (
                net.get(pk, ZERO) + (offsets.get(pk, ZERO) if kind == "EXPENSE_CLAIM" else ZERO)
                if kind in REFUNDABLE_PAYMENT_TYPES
                else gross
            )
            unpaid = max(amount - settled, ZERO)
            if unpaid > ZERO:
                unpaid_total += unpaid
                unpaid_count += 1
    pending = all(access[key]["read"] == "full" for key in _PENDING_FIELDS)
    return {
        "unpaid_amount": format(unpaid_total, ".2f") if pending else None,
        "unpaid_count": unpaid_count if pending else None,
        "paid_amount": format(paid_total, ".2f")
        if access["paid_amount"]["read"] == "full"
        else None,
        "as_of": timezone.localdate(),
    }
