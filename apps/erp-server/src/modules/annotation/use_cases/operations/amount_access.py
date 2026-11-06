"""Amount visibility is a project-scoped intersection, never a calculation input."""

from .access import _matches, _permission_parts, authorization

AMOUNT_CODES = {
    "value": "view_operating_value",
    "cost": "view_operating_cost",
    "profit": "view_operating_profit",
}


def amount_permissions(actor, project, *, auth=None):
    auth = auth or authorization(actor)
    person_id = auth["routing_subject"]["person_id"]
    read = _permission_parts(
        auth, ("view_operating_reports", "view_operating_finance"), ("view_project",)
    )
    own = person_id is not None and person_id == project.pm_id
    readable = ("self" if own else "other") in read
    return {
        key: readable
        and (
            not auth["granular"]
            or _matches(auth["scopes"].get("annotation." + code, "none"), project.pm_id, person_id)
        )
        for key, code in AMOUNT_CODES.items()
    }


def aggregate_amount_permissions(actor, projects, *, auth=None):
    auth = auth or authorization(actor)
    rows = [amount_permissions(actor, project, auth=auth) for project in projects]
    if rows:
        return {key: all(row[key] for row in rows) for key in AMOUNT_CODES}
    read = _permission_parts(
        auth, ("view_operating_reports", "view_operating_finance"), ("view_project",)
    )
    return {
        key: bool(read)
        and (not auth["granular"] or auth["scopes"].get("annotation." + code, "none") != "none")
        for key, code in AMOUNT_CODES.items()
    }


def metric_permission(key):
    if key in {"profit", "profit_margin", "margin"}:
        return "profit"
    if key in {"value", "output_value", "formula_price", "unit_price"}:
        return "value"
    if "cost" in key or key in {"subsidy", "external_rate", "external_trial_fee", "extra_cost"}:
        return "cost"
    return None


def permits_metric(permissions, key):
    if key in {"margin", "profit_margin"}:
        # Margin discloses the revenue denominator when profit is known.
        return permissions["profit"] and permissions["value"]
    kind = metric_permission(key)
    return kind is None or permissions[kind]
