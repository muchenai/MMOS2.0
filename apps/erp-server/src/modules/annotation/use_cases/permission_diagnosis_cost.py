"""Cost diagnosis only asks permission questions; no financial data is loaded."""

from django.core.exceptions import PermissionDenied
from django.http import Http404

from modules.iam.services import business_permissions_enabled

from .access import project_for_actor
from .operations.access import authorization, require_project
from .operations.cost_visibility import cost_visibility_decision
from .permission_diagnosis import check

FIELDS = {
    "cost": "成本汇总",
    "value": "产值",
    "profit": "利润",
    "margin": "利润率",
    "details": "人员成本明细",
}


def cost_facts(subject, project, result):
    codes = ["view_project", "view_operating_reports", "view_operating_finance"]
    if business_permissions_enabled():
        codes += [
            "view_operating_cost",
            "view_operating_value",
            "view_operating_profit",
            "view_project_cost_details",
        ]
    result["permission_codes"] = ["annotation." + code for code in codes]
    project_visible = operating_visible = False
    auth = None
    if subject:
        try:
            project_for_actor(subject, project.pk)
            project_visible = True
        except (PermissionDenied, Http404):
            pass
        auth = authorization(subject)
        try:
            require_project(subject, project.pk, auth=auth)
            operating_visible = True
        except (PermissionDenied, Http404):
            pass
    result["checks"].extend(
        [
            check("scope.project_visible", "scope", project_visible, "项目查看范围"),
            check("scope.operating_visible", "scope", operating_visible, "经营页面读取范围"),
        ]
    )
    visible = project_visible and operating_visible
    decision = cost_visibility_decision(subject, project, auth=auth) if visible else None
    for key, label in FIELDS.items():
        field = getattr(decision, key) if decision else None
        result["field_access"].append(
            {
                "key": key,
                "label": label,
                "allowed": bool(field and field.allowed),
                "reason_codes": list(field.reason_codes)
                if field
                else ["scope.cost_page_not_visible"],
            }
        )
    # Detail and amount grants do not decide page access. A readable redacted page
    # is allowed, with each field explicitly false rather than an overall refusal.
