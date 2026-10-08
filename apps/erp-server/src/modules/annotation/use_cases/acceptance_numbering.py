"""Allocate YYMM plus six digits under the month row lock."""

from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from ..models.acceptance import AcceptanceNumberSequence


def next_acceptance_number():
    key = timezone.localdate().strftime("%Y%m")
    row, _ = AcceptanceNumberSequence.objects.get_or_create(month_key=key)
    row = AcceptanceNumberSequence.objects.select_for_update().get(pk=row.pk)
    if row.value >= 999999:
        raise HttpError(409, "本月验收编号已用尽")
    AcceptanceNumberSequence.objects.filter(pk=row.pk).update(value=F("value") + 1)
    return f"{key[2:]}{row.value + 1:06d}"
