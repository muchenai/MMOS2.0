"""经营读模型在求和之前逐项目、逐指标裁剪金额。"""

from .amount_access import permits_metric


def scoped_totals(entries, projects, *, company=None, hidden=False):
    from .dashboard import _company_cost, aggregate_entries

    entries = list(entries)
    rows = {p.pk: p for p in projects}

    def calculate(selected):
        return (
            aggregate_entries(selected)
            if company is None
            else {"cost": _company_cost(selected, include_project=company)}
        )

    totals = calculate(entries)
    cache = {}
    for key, original in list(totals.items()):
        allowed = frozenset(
            pk for pk, p in rows.items() if permits_metric(p.operating_amounts, key)
        )
        full = (
            len(allowed) == len(rows)
            and not hidden
            and not any(p.operating_hidden for p in projects)
        )
        if not full:
            if allowed not in cache:
                cache[allowed] = calculate([r for r in entries if r["project_id"] in allowed])
            metric = {
                **cache[allowed][key],
                "value": None,
                "complete": False,
                "scope_label": "可见小计",
                "permission_scope": "PARTIAL",
            }
            if not allowed or key == "margin":
                metric["subtotal"] = None
            totals[key] = metric
        else:
            totals[key] = {
                **original,
                "scope_label": original.get("scope_label")
                or ("完整合计" if original["complete"] else "已知小计"),
                "permission_scope": "FULL",
            }
    return totals
