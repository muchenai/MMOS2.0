"""Explicit response redaction. Stored results and formula operands are never mutated."""

from copy import deepcopy

from .amount_access import permits_metric
from .monthly_pricing import MONTHLY_COST_ISSUES


def redact_monthly_cost_issues(data):
    """Issue lists may belong to value/profit metrics as well as cost metrics."""
    if isinstance(data, list):
        for item in data:
            redact_monthly_cost_issues(item)
    elif isinstance(data, dict):
        for key, value in data.items():
            if key in {"issues", "warnings", "reasons"} and isinstance(value, list):
                data[key] = [
                    issue
                    for issue in value
                    if (issue.get("code") if isinstance(issue, dict) else issue)
                    not in MONTHLY_COST_ISSUES
                ]
            elif isinstance(value, (list, dict)):
                redact_monthly_cost_issues(value)


def metric_projection(metric, allowed):
    result = {**metric, "permitted": allowed}
    if not allowed:
        result.update(value=None, complete=False, issues=[])
        result.pop("stale_ranges", None)
        for key in ("subtotal", "exact"):
            if key in result:
                result[key] = None
        for key in ("known_count", "missing_count", "missing_project_count"):
            if key in result:
                result[key] = 0
        if "confirmed" in result:
            result["confirmed"] = False
    return result


def totals_projection(totals, permissions):
    result = {
        key: metric_projection(value, permits_metric(permissions, key))
        for key, value in totals.items()
    }
    if not permissions["cost"]:
        redact_monthly_cost_issues(result)
    return result


def report_projection(
    data, permissions, *, quote_allowed=None, source_allowed=None, personnel_cost_allowed=None
):
    # Internal caches and exact operands are not part of any public report contract.
    internal = {
        "details",
        "daily",
        "cost_detail",
        "exact",
        "input_fingerprint",
        "source_snapshot",
        "value_exact",
        "cost_exact",
        "profit_exact",
    }
    result = deepcopy({key: value for key, value in data.items() if key not in internal})
    result["amount_permissions"] = permissions
    quote_allowed = permissions["value"] if quote_allowed is None else quote_allowed
    result["can_view_quote"] = quote_allowed
    source_allowed = all(permissions.values()) if source_allowed is None else source_allowed
    personnel_cost_allowed = (
        permissions["cost"] if personnel_cost_allowed is None else personnel_cost_allowed
    )

    def permitted(key):
        return (
            quote_allowed
            if key in {"formula_price", "unit_price"}
            else permits_metric(permissions, key)
        )

    for key in ("output_value", "total_cost", "profit", "profit_margin", "subsidy", "extra_cost"):
        if key in result and not permits_metric(permissions, key):
            result[key] = None
    result["metrics"] = [
        metric_projection(row, permitted(row["key"])) for row in result.get("metrics", [])
    ]
    if not quote_allowed:
        result.get("lookups", {})["unit_price"] = None
    detail = result.get("calculation_detail")
    if detail:
        detail["can_view_quote"] = quote_allowed
        detail["amount_permissions"] = permissions
        detail["metrics"] = [
            metric_projection(row, permitted(row["key"])) for row in detail["metrics"]
        ]
        if not source_allowed:
            detail["source_url"] = ""
        if not personnel_cost_allowed:
            for issue in detail.get("issues", []):
                if issue.get("code") in MONTHLY_COST_ISSUES:
                    issue.update(source_ids=[], dates=[], job_id=None)
        for row in detail["rows"]:
            if not personnel_cost_allowed:
                redact_monthly_cost_issues(row)
            # The paired billable quantity and line value reveal the effective unit price.
            if not quote_allowed:
                row["value"] = None
            for key in (
                "value",
                "unit_price",
                "cost",
                "hourly_cost",
                "cost_label",
                "cost_effective_month",
                "external_rate",
                "cost_unit_price",
                "external_trial_fee",
                "additional_trial_cost",
                "cost_quantity",
                "external_cost_quantity",
            ):
                if not permitted(key) or (
                    key not in {"value", "unit_price"} and not personnel_cost_allowed
                ):
                    row[key] = None
    if not permissions["cost"]:
        redact_monthly_cost_issues(result)
    return result


def summary_projection(data, permissions):
    return {
        **data,
        "amount_permissions": permissions,
        "totals": totals_projection(data["totals"], permissions),
        **{
            key: metric_projection(data[key], permissions["cost"])
            for key in ("company_borne_cost", "cost_including_company")
            if key in data
        },
        "quick": {
            key: totals_projection(totals, permissions) for key, totals in data["quick"].items()
        },
    }


def trend_projection(data, permissions):
    points = []
    for point in data["points"]:
        metrics = totals_projection(point["metrics"], permissions)
        points.append(
            {
                **point,
                "metrics": metrics,
                **{key: metrics[key]["value"] for key in ("value", "cost", "profit")},
            }
        )
    return {**data, "amount_permissions": permissions, "points": points}


def comparison_projection(
    data, permissions_by_project, aggregate_permissions, *, ranking_permitted=True
):
    items = []
    if ranking_permitted:
        for row in data["items"]:
            permissions = permissions_by_project[row["project_id"]]
            metrics = totals_projection(row["metrics"], permissions)
            items.append(
                {
                    **row,
                    "amount_permissions": permissions,
                    "metrics": metrics,
                    **{key: metrics[key]["value"] for key in ("value", "cost", "profit", "margin")},
                }
            )
    return {
        **data,
        "amount_permissions": aggregate_permissions,
        "ranking_permitted": ranking_permitted,
        "items": items,
        "project_ids": [row["project_id"] for row in items],
    }


def periods_projection(data, permissions):
    metrics = {}
    for key, metric in data["metrics"].items():
        metrics[key] = (
            metric
            if permits_metric(permissions, key)
            else {
                "status": "forbidden",
                "label": "无权限",
                "change": None,
                "direction": None,
                "color": "neutral",
                "raw_difference": None,
                "display_difference": None,
                "percent": None,
                "includes_unconfirmed": False,
                "reasons": [],
            }
        )
    if not permissions["cost"]:
        metrics = deepcopy(metrics)
        redact_monthly_cost_issues(metrics)
    return {
        **data,
        "amount_permissions": permissions,
        "metrics": metrics,
        **{
            key: totals_projection(data[key], permissions) if data[key] is not None else None
            for key in ("current", "previous")
        },
    }


def project_cost_projection(data, permissions):
    settlement = data.get("approved_settlement")
    if settlement is not None:
        allowed = permissions["cost"] and settlement.get("permitted", False)
        settlement = metric_projection(settlement, allowed)
        if not allowed:
            settlement.update(
                currency=None,
                record_count=0,
                undated_count=0,
                pending_count=0,
                undated_amount=None,
                period_complete=False,
            )
    result = {
        **data,
        **({"approved_settlement": settlement} if settlement is not None else {}),
        "daily": [
            {
                "day": row["day"],
                **{
                    key: row[key] if permissions[key] else None
                    for key in ("value", "cost", "profit")
                },
            }
            for row in data.get("daily", [])
        ],
        "amount_permissions": permissions,
        "totals": totals_projection(data["totals"], permissions),
        "components": {
            key: metric_projection(row, permissions["cost"])
            for key, row in data["components"].items()
        },
        "rows": data["rows"] if permissions["cost"] else [],
        "row_count": data["row_count"] if permissions["cost"] else 0,
        "can_view_details": data["can_view_details"] and permissions["cost"],
    }
    if not permissions["cost"]:
        result = deepcopy(result)
        result["pending_cost_label_count"] = None
        redact_monthly_cost_issues(result)
    return result
