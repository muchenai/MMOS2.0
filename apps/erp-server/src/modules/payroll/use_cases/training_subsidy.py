"""Persist training payables independently of pay runs and payments."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from ..models import TrainingSubsidyPayable

RATE = 80


class PayableAlreadyUsed(Exception):
    """The payable has downstream evidence and is frozen."""


def training_days(value):
    try:
        decimal = Decimal(str(value))
    except InvalidOperation:
        return None
    if decimal.is_finite() and 0 <= decimal <= 2 and decimal.as_tuple().exponent >= -1:
        return abs(decimal) if decimal == 0 else decimal
    return None


def _facts(days, basis):
    return {"days": format(days, ".1f"), "amount": int(days * RATE), "basis": basis}


@transaction.atomic
def record_training_subsidy(candidate_id, *, basis, days, actor_id, reason=""):
    if basis not in {"day_one", "day_two", "corrected", "confirmed_exit"}:
        raise ValueError("Unsupported training subsidy basis")
    days = training_days(days)
    if days is None or (basis == "confirmed_exit" and days != Decimal(2)):
        raise ValueError("Invalid training days")
    payable, created = TrainingSubsidyPayable.objects.select_for_update().get_or_create(
        candidate_id=candidate_id,
        defaults={"days": days, "amount": int(days * RATE), "basis": basis},
    )
    if not created and payable.days == days and payable.basis == basis:
        return
    if payable.downstream_locked_at:
        raise PayableAlreadyUsed
    before = None if created else _facts(payable.days, payable.basis)
    payable.revisions = [
        *payable.revisions,
        {
            "before": before,
            "after": _facts(days, basis),
            "actor_id": actor_id,
            "reason": reason,
            "recorded_at": timezone.now().isoformat(),
        },
    ]
    payable.days = days
    payable.amount = int(days * RATE)
    payable.basis = basis
    payable.save(update_fields=("days", "amount", "basis", "revisions", "updated_at"))


def read_training_subsidies(candidate_ids, *, include_amount):
    fields = ("basis", "updated_at")
    query = TrainingSubsidyPayable.objects.filter(candidate_id__in=candidate_ids)
    if include_amount:
        fields += ("days", "amount", "revisions")
    return {row["candidate_id"]: row for row in query.values("candidate_id", *fields)}
