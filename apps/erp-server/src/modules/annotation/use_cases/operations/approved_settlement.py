"""Permission-scoped financial actuals from one immutable fact per project payment."""

from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import F

from modules.iam.services import finance_field_access, part_time_settlement_all_allowed
from modules.integration.services import part_time_settlement_records

from ...models import PartTimeApprovalCost


def visible_settlements(actor):
    try:
        records = part_time_settlement_records(actor)
        if not part_time_settlement_all_allowed(actor):
            access = finance_field_access(actor, "finance_approval")
            if any(access[key]["read"] != "full" for key in ("approved_amount", "currency")):
                return None
        return records
    except PermissionDenied:
        return None


def approved_settlement_projection(actor, project, *, date_from=None, date_to=None):
    empty = {
        "value": None,
        "subtotal": None,
        "currency": None,
        "complete": False,
        "confirmed": False,
        "issues": [],
        "permitted": False,
        "record_count": 0,
        "undated_count": 0,
        "undated_amount": None,
        "period_complete": False,
        "pending_count": 0,
    }
    records = visible_settlements(actor)
    if records is None:
        return empty
    rows = PartTimeApprovalCost.objects.filter(
        project=project, record__project=project, record__conclusion="APPROVED", record__in=records
    )
    pending_rows = records.filter(project=project, conclusion="APPROVED").exclude(
        parttimeapprovalcost__project=project,
        parttimeapprovalcostprocessing__state="SUCCEEDED",
        parttimeapprovalcostprocessing__generation=F("approved_generation"),
    )
    pending = 0
    for stamp, generation, fact_day in pending_rows.values_list(
        "approved_snapshot__application__source_end_time",
        "approved_generation",
        "parttimeapprovalcost__cost_date",
    ):
        day = _approval_day(stamp) if generation else None
        # A pending generation may still be adopting a previously recorded date.
        if (
            date_from is None
            or day is None
            or date_from <= day <= date_to
            or (fact_day is not None and date_from <= fact_day <= date_to)
        ):
            pending += 1
    undated = list(rows.filter(cost_date__isnull=True))
    selected = list(
        rows if date_from is None else rows.filter(cost_date__range=(date_from, date_to))
    )
    relevant = selected + (undated if date_from is not None else [])
    currencies = {row.currency for row in relevant}
    consistent = len(currencies) <= 1
    gap = bool(undated) and date_from is not None
    total = sum((row.amount for row in selected), Decimal("0.00"))
    unknown = sum((row.amount for row in undated), Decimal("0.00"))
    return {
        **empty,
        "permitted": True,
        "confirmed": True,
        "value": str(total) if consistent and not gap and not pending else None,
        "subtotal": str(total) if consistent else None,
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
        "complete": consistent and not gap and not pending,
        "period_complete": not undated and not pending,
        "pending_count": pending,
        "record_count": len(relevant),
        "undated_count": len(undated),
        "undated_amount": str(unknown) if consistent else None,
        "issues": (["incomplete:approval_cost_date"] if gap else [])
        + (["incomplete:approval_cost_processing"] if pending else [])
        + ([] if consistent else ["incompatible:approval_cost_currency"]),
    }


def _approval_day(stamp):
    if type(stamp) is int and stamp > 0:
        with suppress(OverflowError, OSError, ValueError):
            return (
                datetime.fromtimestamp(stamp / 1000, tz=UTC)
                .astimezone(ZoneInfo("Asia/Shanghai"))
                .date()
            )
    return None
