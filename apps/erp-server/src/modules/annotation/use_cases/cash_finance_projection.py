"""Cash aggregates and candidates preserve unknown values and source intersections."""

from .finance_projection import FinanceProjection


def overview_projection(actor, value):
    projection = FinanceProjection(actor)
    result = projection.row("cash_overview", value)
    access = result["field_access"]
    result["computed_at"] = value["computed_at"]
    # Suppress arrays if their grouping or measures would disclose denied facts,
    # including amount ordering and count of hidden categories.
    result["trend"] = (
        [projection.row("cash_overview", row) for row in value["trend"]]
        if access["period"]["read"] == "full"
        and any(access[key]["read"] == "full" for key in ("income", "expense", "net"))
        else []
    )
    result["composition"] = (
        [
            projection.row("cash_overview", row, aliases={"amount": "category_amount"})
            for row in value["composition"]
        ]
        if all(access[key]["read"] == "full" for key in ("category", "category_amount"))
        else []
    )
    result["payers"] = (
        [
            projection.row(
                "cash_overview", row, aliases={"label": "payer", "amount": "payer_amount"}
            )
            for row in value["payers"]
        ]
        if all(access[key]["read"] == "full" for key in ("payer", "payer_amount"))
        else []
    )
    result["exclusions"] = (
        [
            projection.row("cash_overview", row, aliases={"reason": "exclusion_reason"})
            for row in value["exclusions"]
        ]
        if access["exclusion_reason"]["read"] == "full"
        else []
    )
    return result
