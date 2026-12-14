"""Derived output quantities; source evidence is never replaced by business fallbacks."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from ..models import AcceptanceBatch

QUANTITY_COLUMNS = ("产出量", "有效产出量")


def is_blank_quantity(column, value):
    return column in QUANTITY_COLUMNS and (
        value is None or isinstance(value, str) and not value.strip()
    )


def captured_blank_quantity(row, column):
    """Older syncs stored blank cells as null. Absent columns have no such evidence."""
    if column in getattr(row, "missing_columns", []):
        return False
    for mapping in (getattr(row, "normalized_fields", {}), getattr(row, "raw_fields", {})):
        if column in mapping:
            return is_blank_quantity(column, mapping[column])
    return False


class OutputAcceptanceScope:
    """One read/sync scope, batched by authorized project ids, never cached globally."""

    def __init__(self, project_ids):
        self.periods = defaultdict(list)
        for row in AcceptanceBatch.objects.filter(
            project_id__in=set(project_ids), status="ACCEPTED"
        ).values(
            "project_id", "period_start", "period_end", "is_final", "confirmed_on", "effective_at"
        ):
            start, end = row["period_start"], row["period_end"]
            if start is not None and end is not None:
                self.periods[row["project_id"]].append((start, end))
            elif row["is_final"]:
                # Undated partial acceptance cannot certify unrelated output.
                end = end or row["confirmed_on"]
                if end is None and row["effective_at"] is not None:
                    end = row["effective_at"].astimezone(ZoneInfo("Asia/Shanghai")).date()
                if end is not None:
                    self.periods[row["project_id"]].append((start, end))

    def accepted(self, project_id, work_date):
        return any(
            (start is None or start <= work_date) and work_date <= end
            for start, end in self.periods.get(project_id, ())
        )


def quantity(value):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def effective_value(output, source_effective, *, accepted, column_missing=False):
    if column_missing:
        return None, "MISSING_COLUMN"
    if source_effective is None:
        return output, "EMPTY_SOURCE"
    if not accepted:
        return output, "AWAITING_ACCEPTANCE"
    return source_effective, "SOURCE"


def source_effective_quantity(row):
    for mapping in (getattr(row, "normalized_fields", {}), getattr(row, "raw_fields", {})):
        if "有效产出量" in mapping:
            return quantity(mapping["有效产出量"])
    # Old synthetic/legacy facts may have only the typed source value.
    return getattr(row, "_source_effective_quantity", getattr(row, "effective_quantity", None))


def apply_effective_quantities(rows, *, scope=None):
    """Project on in-memory rows only; legacy facts need no destructive backfill."""
    rows = list(rows)
    project_ids = {row.project_id for row in rows if getattr(row, "project_id", None)}
    if not project_ids:
        return rows
    scope = scope or OutputAcceptanceScope(project_ids)
    for row in rows:
        if not getattr(row, "project_id", None):
            continue
        missing_columns = getattr(row, "missing_columns", [])
        if "产出量" in missing_columns:
            row.output_quantity = None
        defaults = {
            column: "0" for column in QUANTITY_COLUMNS if captured_blank_quantity(row, column)
        }
        if defaults:
            row.normalized_fields = {**getattr(row, "normalized_fields", {}), **defaults}
            if "产出量" in defaults:
                row.output_quantity = Decimal(0)
        original = source_effective_quantity(row)
        row._source_effective_quantity = original
        value, basis = effective_value(
            row.output_quantity,
            original,
            accepted=scope.accepted(row.project_id, row.work_date),
            column_missing="有效产出量" in missing_columns,
        )
        row.effective_quantity = value
        row._effective_quantity_basis = basis
    return rows
