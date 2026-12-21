"""Permitted operands and known subtotals, separate from strict financial totals."""

from fractions import Fraction

from modules.annotation.pricing import PricingMethod

from ..output_trial_scope import is_trial_work
from .aggregation import (
    ROLE_GROUPS,
    automatic_quantity,
    is_cost_only_work,
    number,
    only_cost_work,
    uses_project_payment,
)
from .cost_basis import cost_basis_projection
from .cost_detail import external_subject_identity
from .formulas import FormulaResult, weekly_value
from .position_attendance import position_attendance
from .recalculation import issue_message


def build_calculation_detail(report, source, calculated, metrics, *, include_rows=False):
    from .report_queries import DETAIL_METRICS
    from .sources import RETAINED_OUTPUT, _decimal, amount_text, position_cost_lineage

    rows = source["inputs"]
    facts = {fact.pk: fact for fact in source["facts"]}
    quote = source["quote"]
    method = quote.pricing_method if quote else None
    trial_only = source.get("trial_only", False)
    cost_only = source.get("cost_only", False)
    zero_revenue = trial_only or cost_only or only_cost_work(rows)
    checked = None if zero_revenue else _decimal(report.checked_quantity)
    global_codes = list(source["issues"])
    groups = {}

    def issue(code):
        return {"code": code, "message": issue_message(code)}

    def collect(code, row=None, *, job_id=None):
        # Derived missing totals add no remediation beyond their root operands.
        item = groups.setdefault(
            code, {**issue(code), "count": 0, "source_ids": [], "dates": [], "job_id": job_id}
        )
        item["count"] += 1
        if row:
            item["source_ids"].append(row.source_id)
            item["dates"] = sorted(set(item["dates"]) | {row.day.isoformat()})
            current = facts[row.source_id].last_job_id
            item["job_id"] = (
                current if item["count"] == 1 else (current if item["job_id"] == current else None)
            )

    def usable(result, row):
        return result.value is not None and not result.issues and not row.issues

    quantities, row_values, costs = {}, {}, {}
    row_codes = {}
    for row in rows:
        quantity = automatic_quantity([row], method, trial_only=trial_only or cost_only)
        cost = calculated.source_costs[row.source_id]
        value = weekly_value(
            pricing_method=method,
            formula_unit_price=metrics["formula_price"].value,
            automatic_quantity=quantity.value,
            monthly_days=source["monthly"].required_days
            if source["monthly"] and report.first_submitted_at
            else None,
        )
        if "missing:deferred_quote" in source["price_issues"]:
            value = FormulaResult(None, ("missing:deferred_quote",))
        elif zero_revenue or is_cost_only_work(row.work_type):
            value = FormulaResult(Fraction(0))
        quantities[row.source_id] = quantity if usable(quantity, row) else FormulaResult(None)
        costs[row.source_id] = cost if usable(cost, row) else FormulaResult(None)
        row_values[row.source_id] = (
            value
            if is_cost_only_work(row.work_type)
            or checked is None
            and usable(value, row)
            and usable(quantity, row)
            else FormulaResult(None)
        )
        codes = list(dict.fromkeys(row.issues + quantity.issues + cost.issues))
        if row.source_kind not in {"internal", "external"}:
            codes = list(dict.fromkeys((*row.issues, "unknown:source_kind")))
        row_codes[row.source_id] = codes
        for code in codes:
            collect(code, row)

    for code in global_codes:
        if not any(code in codes for codes in row_codes.values()):
            collect(code)
    coverage_context = source.get("coverage_context")
    if coverage_context and "incomplete:output_date_coverage" in groups:
        groups["incomplete:output_date_coverage"].update(coverage_context)
    # A failed refresh names its dates and job while earlier imports stay in use.
    retained = source.get("retained_context") or {}
    if retained.get("count"):
        collect(RETAINED_OUTPUT)
        groups[RETAINED_OUTPUT].update(
            count=retained["count"], dates=retained["dates"], job_id=retained["job_id"]
        )
    if metrics["value"].value is None:
        for code in source["price_issues"] or list(metrics["formula_price"].issues):
            if code not in groups:
                collect(code)
        for code in metrics["value"].issues:
            if (
                code
                in {
                    "missing:first_submission_month",
                    "missing:monthly_days",
                    "nonpositive:monthly_days",
                }
                and code not in groups
            ):
                collect(code)
    fees = [number(_decimal(getattr(report, key)), key) for key in ("subsidy", "extra_cost")]
    for fee in fees:
        for code in fee.issues:
            collect(code)

    def subtotal(values, *, allow_empty=True):
        known = [item.value for item in values if item.value is not None and not item.issues]
        return (
            sum(known, Fraction(0))
            if known or not values and allow_empty and not global_codes
            else None
        )

    output = []

    def add(
        key,
        label,
        unit,
        values,
        *,
        additional_missing=0,
        subtotal_value=None,
        use_subtotal=False,
        derived=False,
        extra_codes=(),
    ):
        strict = metrics[key]
        codes = list(dict.fromkeys((*strict.issues, *extra_codes)))
        codes = [code for code in codes if not code.startswith("unconfirmed:")]
        complete = (
            strict.value is not None or key == "margin" and metrics["value"].value == 0
        ) and not codes
        value = strict.value if complete else None
        missing = sum(item.value is None or bool(item.issues) for item in values)
        missing += additional_missing
        if global_codes and not derived:
            complete, value = False, None
            missing += 1
            codes = list(dict.fromkeys((*codes, *global_codes)))
        # A known checked amount is independent of row coverage.
        if key == "value" and (checked is not None or zero_revenue):
            complete = strict.value is not None and not strict.issues
            value = strict.value if complete else None
            missing = 0 if complete else 1
        known_count = sum(item.value is not None and not item.issues for item in values)
        if key == "value" and (checked is not None or zero_revenue):
            known_count = int(complete)
        sub = (
            (
                subtotal_value
                if use_subtotal
                else subtotal(values, allow_empty=not additional_missing)
            )
            if not derived
            else value
        )
        output.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "value": amount_text(value),
                "subtotal": amount_text(sub),
                "complete": complete,
                "known_count": known_count,
                "missing_count": missing,
                "issues": [
                    issue(code)
                    for code in codes
                    if code
                    not in {
                        "missing:internal_cost",
                        "missing:external_cost",
                        "missing:automatic_quantity",
                        "missing:cost",
                        "missing:profit",
                        "missing:value",
                    }
                ],
            }
        )

    unknown = [row for row in rows if row.source_kind not in {"internal", "external"}]
    internal = [costs[row.source_id] for row in rows if row.source_kind == "internal"]
    external = [
        costs[row.source_id]
        for row in rows
        if row.source_kind == "external" and not uses_project_payment(row)
    ]
    quantity_unit = (
        "件" if not (trial_only or cost_only) and method == PricingMethod.PIECEWORK else "小时"
    )
    add("automatic_quantity", "系统产值计费量", quantity_unit, list(quantities.values()))
    value_subtotal = (
        metrics["value"].value if checked is not None else subtotal(list(row_values.values()))
    )
    if metrics["formula_price"].value is None or (
        not zero_revenue and method == PricingMethod.MONTHLY and not report.first_submitted_at
    ):
        value_subtotal = None
    add(
        "value",
        "产值",
        "元",
        list(row_values.values()),
        subtotal_value=value_subtotal,
        use_subtotal=True,
        extra_codes=metrics["formula_price"].issues,
    )
    add("internal_cost", "内部人员成本", "元", internal, additional_missing=len(unknown))
    trial_rows = [row for row in rows if is_trial_work(row.work_type)]
    add(
        "trial_hours",
        "试标出勤工时",
        "小时",
        [number(row.attendance_hours, "attendance_hours") for row in trial_rows],
    )
    add(
        "trial_cost_total",
        "试标成本（已计入总成本）",
        "元",
        [costs[row.source_id] for row in trial_rows],
    )
    add(
        "production_cost",
        "非试标人员成本",
        "元",
        [costs[row.source_id] for row in rows if not is_trial_work(row.work_type)],
    )
    add("external_cost", "外部理论成本", "元", external, additional_missing=len(unknown))
    add(
        "external_trial_cost",
        "外部试标理论成本",
        "元",
        [],
        additional_missing=len(unknown),
    )
    add(
        "cost",
        "理论成本",
        "元",
        [*internal, *external, *fees],
    )
    add("profit", "利润", "元", [], derived=True)
    add("margin", "利润率", "%", [], derived=True)
    staffing_labels = {key: label for key, label, _, _ in DETAIL_METRICS}
    for key in ROLE_GROUPS:
        values = [
            number(row.attendance_hours, "attendance_hours")
            for row in rows
            if row.source_kind == "internal" and row.role in ROLE_GROUPS[key]
        ]
        days = [
            FormulaResult(item.value / 8 if item.value is not None else None, item.issues)
            for item in values
        ]
        add(
            key,
            staffing_labels[key],
            "人天",
            days,
            additional_missing=len(unknown),
        )
    finances = [item for item in output if item["key"] in {"automatic_quantity", "value", "cost"}]
    complete = all(item["complete"] for item in finances)
    known = any(item["subtotal"] is not None for item in finances) and (
        bool(rows) or not global_codes or checked is not None
    )
    latest = source.get("latest_job")
    detail_rows = []
    if include_rows:
        for row in rows:
            fact = facts[row.source_id]
            cost_lineage = (
                position_cost_lineage(source, fact, row.role, row.day)
                if row.source_kind == "internal" and row.work_type != "培训"
                else None
            )

            def render(value, name):
                return amount_text(number(value, name).value)

            subject_id, subject_code = external_subject_identity(fact)
            detail_rows.append(
                {
                    "source_id": row.source_id,
                    "job_id": fact.last_job_id,
                    "date": row.day.isoformat(),
                    "employee_no": fact.employee_no,
                    "external_subject_id": subject_id,
                    "external_subject_code": subject_code,
                    "person_name": row.name,
                    "source_kind": row.source_kind,
                    "position_name": row.role,
                    "work_type": row.work_type,
                    "attendance_hours": render(row.attendance_hours, "attendance_hours"),
                    "settlement_hours": render(row.settlement_hours, "settlement_hours"),
                    "effective_quantity": render(row.effective_quantity, "effective_quantity"),
                    **cost_basis_projection(row),
                    "quantity": amount_text(quantities[row.source_id].value),
                    "unit_price": amount_text(metrics["formula_price"].value),
                    "hourly_cost": render(row.hourly_cost, "hourly_cost"),
                    "external_rate": render(row.external_rate, "external_rate"),
                    "external_trial_fee": None,
                    "external_cost_quantity": render(row.output_quantity, "output_quantity")
                    if row.external_pricing_method == PricingMethod.PIECEWORK
                    else render(row.attendance_hours, "attendance_hours")
                    if row.source_kind == "external" and row.external_pricing_method
                    else None,
                    "external_pricing_method": row.external_pricing_method,
                    "external_rate_date": row.external_rate_date.isoformat()
                    if row.external_rate_date
                    else None,
                    "external_person_type": row.external_person_type_name or row.person_type,
                    "cost_effective_month": str(cost_lineage[0])[:7]
                    if cost_lineage and cost_lineage[0]
                    else None,
                    "value": amount_text(row_values[row.source_id].value),
                    "cost": None
                    if uses_project_payment(row)
                    else amount_text(costs[row.source_id].value),
                    "issues": [issue(code) for code in row_codes[row.source_id]],
                }
            )
    config = source.get("config")
    return {
        "status": "COMPLETE" if complete else "PARTIAL" if known else "UNAVAILABLE",
        "cutoff": source["snapshot"]["cutoff"],
        "pricing_method": method,
        "trial_only": trial_only,
        "cost_only": cost_only,
        "source_url": config.table_url if config else "",
        "latest_sync_id": latest.pk if latest else None,
        "latest_sync_status": latest.status if latest else None,
        "metrics": output,
        "position_attendance": position_attendance(rows, facts, global_codes),
        "rows": detail_rows,
        "issues": list(groups.values()),
    }
