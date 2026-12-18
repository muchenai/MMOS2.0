"""Preserve source time precision in statement checks and journal balances."""

from collections import Counter
from datetime import time

from django.utils import timezone

from ...models.bank_imports import BankImportRow


def statement_time(instant, has_time):
    clock = timezone.localtime(instant).time()
    # Historical imports stored midnight for both blank and explicit times.
    return clock if has_time or (has_time is None and clock != time.min) else None


def booked_times(entries):
    return {
        entry_id: statement_time(instant, has_time)
        for entry_id, instant, has_time in BankImportRow.objects.filter(
            status__in=["POSTED", "MATCHED"],
            batch__status="CONFIRMED",
            entry__in=entries,
            transaction_at__isnull=False,
        ).values_list("entry_id", "transaction_at", "has_time")
    }


def ambiguous_times(events):
    """Return ambiguous account/day/clock keys, including ties and mixed date precision."""
    instants = Counter(events)
    days = Counter()
    for (account, day, _clock), count in instants.items():
        days[account, day] += count
    return {
        (account, day, clock)
        for (account, day, clock), count in instants.items()
        if count > 1 or (days[account, day] > 1 and (account, day, None) in instants)
    }
