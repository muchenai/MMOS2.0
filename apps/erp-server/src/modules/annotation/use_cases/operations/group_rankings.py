"""每个主子项目组只占一个名次。权限不足与缺数分别列出，不按隐藏金额排序。"""

from collections import defaultdict
from fractions import Fraction

from .amount_access import permits_metric
from .amount_projection import metric_projection
from .groups import group_key
from .scoped_totals import scoped_totals


def public_totals(entries, projects, *, hidden=False):
    totals = scoped_totals(entries, projects, hidden=hidden)
    return {
        k: metric_projection(v, any(permits_metric(p.operating_amounts, k) for p in projects))
        for k, v in totals.items()
    }


def rank_groups(entries, projects, mode):
    from .dashboard import aggregate_entries

    by_group, by_project = defaultdict(list), defaultdict(list)
    for p in projects:
        by_group[group_key(p)].append(p)
    for entry in entries:
        by_project[entry["project_id"]].append(entry)
    eligible, unranked = [], []
    for group_id, members in by_group.items():
        rows = [r for p in members for r in by_project[p.pk]]
        if not rows:
            continue
        group = members[0].operating_group
        partial = group.has_hidden_members or any(
            not all(p.operating_amounts.values()) for p in members
        )
        totals = public_totals(rows, members, hidden=group.has_hidden_members)
        details = []
        for p in members:
            if not (part := by_project[p.pk]):
                continue
            values = aggregate_entries(part)
            details.append(
                {
                    "project_id": p.pk,
                    "project_name": p.project_name,
                    "metrics": {
                        k: metric_projection(v, permits_metric(p.operating_amounts, k))
                        for k, v in values.items()
                    },
                    "includes_unsubmitted": any(not r["confirmed"] for r in part),
                }
            )
        row = {
            "group_id": group_id,
            "group_name": group.name,
            "group_code": group.code,
            "rank": None,
            "members": details,
            "metrics": totals,
            "includes_unsubmitted": any(not r["confirmed"] for r in rows),
            "reason": None,
        }
        if partial or not all(totals[k]["complete"] for k in ("value", "cost", "profit")):
            row["reason"] = "permission_partial" if partial else "incomplete_amount"
            unranked.append(row)
        else:
            eligible.append((sum((r["profit"] for r in rows), Fraction()), row))
    eligible.sort(key=lambda pair: (-pair[0], pair[1]["group_code"] or "", pair[1]["group_id"]))
    previous = None
    for index, (amount, row) in enumerate(eligible, 1):
        if amount != previous:
            rank = index
        row["rank"] = rank
        previous = amount
    positive = [r for v, r in eligible if v >= 0]
    negative = sorted(
        ((v, r) for v, r in eligible if v < 0),
        key=lambda item: (item[0], item[1]["group_code"] or "", item[1]["group_id"]),
    )
    losses = [r for _, r in negative]
    ranked = (
        positive[:5] + losses[:5]
        if mode == "default"
        else positive[:10]
        if mode == "positive"
        else losses[:10]
        if mode == "negative"
        else [r for _, r in eligible]
    )
    return {
        "ranked_groups": ranked,
        "unranked": sorted(unranked, key=lambda r: (r["group_code"] or "", r["group_id"])),
    }
