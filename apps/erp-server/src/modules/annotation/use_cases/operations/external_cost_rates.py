"""Select effective external cost rates independently of customer quotes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from modules.annotation.pricing import PricingMethod

if TYPE_CHECKING:
    from modules.annotation.models.operating_sources import OperatingExternalRate


@dataclass(frozen=True, slots=True)
class ExternalCostRateSelection:
    rate: OperatingExternalRate | None = None
    issue: str | None = None


def select_external_cost_rate(rates, *, person_type, business_date):
    """Callers supply project-scoped rates; conflicting active bases stay unresolved."""
    candidates = [
        rate
        for rate in rates
        if rate.effective_from <= business_date
        and (
            rate.person_type == person_type
            or person_type == "方案一"
            and rate.person_type == "台湾晶赞"
            and rate.pricing_method == PricingMethod.PIECEWORK
        )
    ]
    if not candidates:
        return ExternalCostRateSelection(issue="missing:external_rate")
    latest = max(rate.effective_from for rate in candidates)
    candidates = [rate for rate in candidates if rate.effective_from == latest]
    if len({rate.pricing_method for rate in candidates}) > 1:
        return ExternalCostRateSelection(issue="ambiguous:external_rate")
    exact = [rate for rate in candidates if rate.person_type == person_type]
    candidates = exact or candidates
    if len(candidates) != 1:
        return ExternalCostRateSelection(issue="ambiguous:external_rate")
    return ExternalCostRateSelection(rate=candidates[0])
