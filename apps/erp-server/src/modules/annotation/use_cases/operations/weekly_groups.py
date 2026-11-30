"""详细周报的周、项目组、成员三级金额，未提交的周不写入数据库。"""

from collections import defaultdict
from datetime import timedelta

from ninja.errors import HttpError

from .access import authorization, current_week
from .amount_access import permits_metric
from .amount_projection import metric_projection
from .dashboard import _period_entries, _period_weeks, _projects, _ReportReads, aggregate_entries
from .group_rankings import public_totals
from .groups import group_key
from .periods import DateRange


def weekly_groups(
    actor, *, start=None, end=None, pm_id=None, project_ids=None, group_ids=None, offset=0, limit=12
):
    week_start, _ = current_week()
    start = start or (end - timedelta(days=6) if end else week_start)
    end = end or (start + timedelta(days=6))
    if end < start or (end - start).days > 366 or offset < 0 or not 1 <= limit <= 53:
        raise HttpError(422, "周合计查询范围不合法")
    period = DateRange(start, end)
    auth = authorization(actor)
    projects = _projects(
        actor, project_ids, pm_id, group_ids=group_ids, auth=auth, periods=[period]
    )
    by_id = {p.pk: p for p in projects}
    weeks = list(reversed(_period_weeks(period)))
    windows = [
        (week, DateRange(max(start, week), min(end, week + timedelta(days=6))))
        for week in weeks[offset : offset + limit]
    ]
    reads = _ReportReads(projects, [window for _, window in windows])
    result = []
    members_by_group = defaultdict(list)
    for p in projects:
        members_by_group[group_key(p)].append(p)
    for week, window in windows:
        entries = _period_entries(projects, window, report_reads=reads)
        grouped = defaultdict(list)
        for row in entries:
            grouped[group_key(by_id[row["project_id"]])].append(row)
        groups = []
        for key, rows in sorted(grouped.items()):
            members = members_by_group[key]
            group = members[0].operating_group
            children = []
            for row in sorted(rows, key=lambda r: r["project_id"]):
                p = by_id[row["project_id"]]
                amounts = aggregate_entries([row])
                children.append(
                    {
                        "project_id": p.pk,
                        "project_name": p.project_name,
                        "report_id": row["report_id"],
                        "source": "REPORT" if row["confirmed"] else "OUTPUT_PREVIEW",
                        "totals": {
                            k: metric_projection(v, permits_metric(p.operating_amounts, k))
                            for k, v in amounts.items()
                        },
                    }
                )
            groups.append(
                {
                    "group_id": key,
                    "group_name": group.name,
                    "group_code": group.code,
                    "totals": public_totals(rows, members, hidden=group.has_hidden_members),
                    "members": children,
                }
            )
        result.append(
            {
                "week_start": week,
                "week_end": week + timedelta(days=6),
                "totals": public_totals(entries, projects),
                "groups": groups,
            }
        )
    return {"items": result, "total": len(weeks)}
