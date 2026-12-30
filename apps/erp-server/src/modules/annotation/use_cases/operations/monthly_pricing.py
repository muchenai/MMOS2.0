"""Ordinary internal work uses the person's grade and applicable business-month rate."""

from collections import defaultdict
from datetime import date
from fractions import Fraction

GRADE_START = date(2026, 12, 1)
LABEL_MISSING = "missing:monthly_cost_label"
RATE_MISSING = "missing:monthly_cost_rate"
LAST_SUCCESS = "calculation:last_success"
ARCHIVE_MISSING = "calculation:last_success_no_detail"
MONTHLY_COST_ISSUES = {LABEL_MISSING, RATE_MISSING, LAST_SUCCESS, ARCHIVE_MISSING}


def read_monthly_pricing(facts):
    from modules.hr.services import effective_monthly_cost_labels_for_pricing
    from modules.payroll.services import monthly_cost_rates

    by_month = defaultdict(set)
    for fact in facts:
        if fact.work_date >= GRADE_START:
            people = by_month[fact.work_date.replace(day=1)]
            if fact.person_id:
                people.add(fact.person_id)
    pricing = {}
    for month, people in sorted(by_month.items()):
        ids = sorted(people)
        assignments = {}
        for offset in range(0, len(ids), 5000):
            assignments.update(
                effective_monthly_cost_labels_for_pricing(ids[offset : offset + 5000], month)
            )
        pricing[month] = assignments, monthly_cost_rates(month)
    return pricing


def daily_pricing_evidence(rows, costs, people_by_fact, manual, *, source_issues, charge_issues):
    from .aggregation import uses_project_payment

    pending_people = set()
    rate_missing = False
    known, internal = [], []
    for row in rows:
        if row.issues:
            continue
        if row.monthly_cost_issue == LABEL_MISSING:
            pending_people.add(people_by_fact[row.source_id])
        elif row.monthly_cost_issue == RATE_MISSING:
            rate_missing = True
        else:
            cost = costs[row.source_id]
            if cost.value is not None and not cost.issues and not uses_project_payment(row):
                known.append(cost.value)
                if row.source_kind == "internal":
                    internal.append(cost.value)
    if source_issues:
        known.clear()
        internal.clear()
    if manual and not charge_issues:
        known.append(manual)
    return {
        "pending_people": sorted(pending_people),
        "rate_missing": rate_missing,
        "known_cost": str(sum(known, Fraction(0))) if known else None,
        "known_internal_cost": str(sum(internal, Fraction(0))) if internal else None,
    }


def project_pricing_evidence(days):
    from .sources import amount_text

    people = {person for day in days for person in day["pending_people"]}

    def subtotal(field):
        amounts = [Fraction(day[field]) for day in days if day.get(field) is not None]
        return amount_text(sum(amounts, Fraction(0))) if amounts else None

    return (
        len(people),
        any(day["rate_missing"] for day in days),
        subtotal("known_cost"),
        subtotal("known_internal_cost"),
    )
