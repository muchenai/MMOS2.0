"""Approval amounts are a separate cost view, never an operating profit operand."""

from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied

from modules.iam.services import finance_field_access, part_time_settlement_all_allowed
from modules.integration.services import part_time_settlement_records

from ...models import PartTimeApprovalCost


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
    try:
        records = part_time_settlement_records(actor)
        if not part_time_settlement_all_allowed(actor):
            access = finance_field_access(actor, "finance_approval")
            if any(access[key]["read"] != "full" for key in ("approved_amount", "currency")):
                return empty
    except PermissionDenied:
        return empty
    rows = PartTimeApprovalCost.objects.filter(project=project, record__in=records)
    pending_rows = records.filter(
        project=project, conclusion="APPROVED", parttimeapprovalcost__isnull=True
    )
    pending = 0
    for record in pending_rows.select_related(None).only(
        "approved_snapshot", "approved_generation"
    ):
        # Only frozen native end evidence supplies a coherent attribution. Old
        # rows awaiting adoption and missing native dates remain unknown gaps.
        stamp = record.approved_snapshot.get("application", {}).get("source_end_time")
        day = None
        if record.approved_generation and type(stamp) is int and stamp > 0:
            with suppress(OverflowError, OSError, ValueError):
                day = (
                    datetime.fromtimestamp(stamp / 1000, tz=UTC)
                    .astimezone(ZoneInfo("Asia/Shanghai"))
                    .date()
                )
        if date_from is None or day is None or date_from <= day <= date_to:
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
