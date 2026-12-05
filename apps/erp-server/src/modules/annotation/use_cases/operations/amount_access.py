"""Amount visibility is a project-scoped intersection, never a calculation input."""

from .access import _denied, _matches, _permission_parts, authorization, standing_read

AMOUNT_CODES = {
    "value": "view_operating_value",
    "cost": "view_operating_cost",
    "profit": "view_operating_profit",
}
DETAIL_CODE = "view_project_cost_details"


def standing_amount_permissions(project, auth):
    person_id = auth["routing_subject"]["person_id"]
    readable = standing_read(auth, project)
    return {
        key: readable
        and not _denied(auth, code, project.pm_id)
        and (
            not auth["granular"]
            or _matches(auth["scopes"].get("annotation." + code, "none"), project.pm_id, person_id)
        )
        for key, code in AMOUNT_CODES.items()
    }


def standing_cost_detail_permission(actor, project, auth):
    person_id = auth["routing_subject"]["person_id"]
    if not standing_read(auth, project):
        return False
    if not auth["granular"]:
        from modules.payroll.services import can_manage_position_costs

        return can_manage_position_costs(actor)
    return not _denied(auth, DETAIL_CODE, project.pm_id) and _matches(
        auth["scopes"].get("annotation." + DETAIL_CODE, "none"),
        project.pm_id,
        person_id,
    )


def amount_permissions(actor, project, *, auth=None):
    auth = auth or authorization(actor)
    assigned = auth.get("member_permissions", {}).get(project.pk, ())
    standing = standing_amount_permissions(project, auth)
    former = getattr(project, "operating_former_reader", None)
    if former is not None:
        # 只在看板已按本人任期裁剪的读模型上恢复本人金额权限。
        return {
            key: not _denied(auth, code, former)
            and not _denied(auth, code, project.pm_id)
            and (
                not auth["granular"]
                or _matches(auth["scopes"].get("annotation." + code, "none"), former, former)
                or key in assigned
            )
            for key, code in AMOUNT_CODES.items()
        }
    return {key: allowed or key in assigned for key, allowed in standing.items()}


def report_amount_permissions(project, auth):
    standing = standing_amount_permissions(project, auth)
    assigned = auth.get("member_permissions", {}).get(project.pk, ())
    return {
        "permissions": {key: allowed or key in assigned for key, allowed in standing.items()},
        "quote_allowed": ("quote" in assigned or standing["value"])
        and not _denied(auth, "view_quotation", project.pm_id),
        # The linked sheet and individual compensation inputs require the original
        # operating access. A per-project amount grant exposes the projected totals.
        "source_allowed": all(standing.values())
        and not _denied(auth, "view_quotation", project.pm_id)
        and not _denied(auth, "view_project_output", project.pm_id),
        "personnel_cost_allowed": standing["cost"],
    }


def amount_permission_map(actor, projects, *, auth):
    return {p.pk: amount_permissions(actor, p, auth=auth) for p in projects}


def subtotal_permissions(actor, projects, *, auth):
    if not projects:
        return aggregate_amount_permissions(actor, projects, auth=auth)
    return {k: any(p.operating_amounts[k] for p in projects) for k in AMOUNT_CODES}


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
