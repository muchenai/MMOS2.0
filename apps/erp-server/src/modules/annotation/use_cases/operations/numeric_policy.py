"""Operating V2: only observed blank business quantities/charges default to zero."""

import hashlib
from dataclasses import dataclass
from decimal import Decimal

BASELINE = "MMOS1.0-WEEKLY-20261118-V10"
# V10 hashed [daily payment amounts, approval lineage] in every input snapshot.
EMPTY_PROJECT_PAYMENT_DIGEST = hashlib.sha256(b"[[],[]]").hexdigest()
ZERO_FIELDS = frozenset(
    {
        "attendance_hours",
        "settlement_hours",
        "qc_passed_quantity",
        "output_quantity",
        "target_quantity",
        "inspected_quantity",
        "rework_quantity",
        "trial_cost",
        "subsidy",
        "extra_cost",
    }
)


@dataclass(frozen=True)
class MissingSourceColumn:
    name: str


def needs_piecework_review(result):
    return result.get("quantity_unit") == "件" and not (result.get("source_snapshot") or {}).get(
        "piecework_quantity_source"
    )


def includes_legacy_payment_costs(result):
    digest = (result.get("source_snapshot") or {}).get("project_payment_costs")
    return digest is not None and digest != EMPTY_PROJECT_PAYMENT_DIGEST


def blank_zero(value, name):
    # Missing rates, derived totals and checked-quantity fallback stay distinct.
    return Decimal(0) if value is None and name in ZERO_FIELDS else value
