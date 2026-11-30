from datetime import date

from django.db import transaction

from ..models import MonthlyCostLabelRate

DECEMBER = date(2026, 12, 1)
LABELS = (
    "L0",
    "L1",
    "L2",
    "L3",
    "L4",
    "L5",
    "L6",
    "L7",
    "L8",
    "线上实习生",
    "线下实习生",
    "小语种实习生线上",
    "小语种实习生线下",
    "QA",
    "PA",
    "PM",
)


def december_cost_labels():
    return LABELS


def december_cost_rates():
    return dict(
        MonthlyCostLabelRate.objects.filter(month=DECEMBER).values_list("label", "daily_rate")
    )


@transaction.atomic
def publish_december_cost_rates(rates):
    """Publish one validated, complete schedule and invalidate within the same transaction."""
    from modules.annotation import services as annotation

    if set(rates) != set(LABELS):
        raise ValueError("incomplete_rate_batch")
    stored = list(
        MonthlyCostLabelRate.objects.select_for_update().filter(month=DECEMBER).order_by("pk")
    )
    changed = False
    if {item.label for item in stored} != set(LABELS):
        raise ValueError("missing_rate_seed")
    for item in stored:
        rate, source_record_id = rates[item.label]
        if item.daily_rate == rate and item.source_record_id == source_record_id:
            continue
        changed |= item.daily_rate != rate
        item.daily_rate, item.source_record_id = rate, source_record_id
        item.save(update_fields=["daily_rate", "source_record_id", "updated_at"])
    if changed:
        annotation.invalidate_person_cost_labels(None, DECEMBER)
