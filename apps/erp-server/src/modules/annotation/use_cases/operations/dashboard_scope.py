"""经营看板专用的只读期间范围；不得用这里的项目池授权写操作。"""

from copy import copy
from datetime import timedelta
from fractions import Fraction

from django.db.models import Exists, OuterRef, Q

from modules.organization.services import company_calendar_projection

from ...models import Project
from .access import _denied, _permission_parts
from .amount_access import amount_permission_map
from .groups import describe_groups, group_key, visible_projects
from .manager_periods import historical_project_ids, manager_segments
from .periods import DateRange

READ_CODES = ("view_operating_reports", "view_operating_finance")
DAY = timedelta(days=1)


def dashboard_pool(actor, auth, periods, *, selection=None):
    current = visible_projects(actor, auth=auth)
    person = auth["routing_subject"]["person_id"]
    historical = person and "self" in _permission_parts(auth, READ_CODES, ("view_project",))
    if historical:
        query = (
            Project.objects.filter(is_legacy=False)
            .annotate(current_read=Exists(current.filter(pk=OuterRef("pk"))))
            .filter(Q(current_read=True) | Q(pk__in=historical_project_ids(person)))
        )
    else:
        query = current
    if selection is not None:
        query = query.filter(selection)
    projects = list(
        query.select_related(None)
        .select_related("parent", "pm")
        .only(
            "project_name",
            "project_code",
            "project_origin",
            "quotation_timing",
            "is_legacy",
            "status",
            "created_at",
            "ended_on",
            "version",
            "mentor_pm_id",
            "pm__name",
            "parent__project_name",
        )
        .order_by("pk")
    )
    # 只在请求窗口之间共享任期事实，不生成跨度内每一天的查询。
    extent = DateRange(min(p.start for p in periods), max(p.end for p in periods))
    segments = manager_segments(projects, extent)
    result = []
    for project in projects:
        spans = segments[project.pk]
        former = not getattr(project, "current_read", True)
        if former:
            if any(_denied(auth, code, project.pm_id) for code in READ_CODES):
                continue
            spans = [s for s in spans if s.manager_id == person]
            if not any(s.start <= p.end and s.end >= p.start for s in spans for p in periods):
                continue
        project.operating_segments = spans
        project.operating_segment_only = former
        project.operating_former_reader = person if former else None
        result.append(project)
    amounts = amount_permission_map(actor, result, auth=auth)
    groups = describe_groups(actor, result, auth=auth)
    for project in result:
        project.operating_group = groups[group_key(project)]
        project.operating_hidden = project.operating_group.has_hidden_members
        project.operating_amounts = amounts[project.pk]
    return result


def select_scope(pool, ids, groups, manager_id=None):
    from .groups import GROUP_SCOPE_MESSAGE, parse_ids, select_projects

    chosen_groups = parse_ids(groups, GROUP_SCOPE_MESSAGE) if isinstance(groups, str) else groups
    selected = select_projects(pool, ids, group_ids=chosen_groups)
    if ids is not None or chosen_groups is not None:
        selected = [copy(p) for p in selected]
        for p in selected:
            p.operating_hidden = p.operating_group.has_hidden_members and group_key(p) in (
                chosen_groups or ()
            )
    return for_manager(selected, manager_id)


def for_manager(pool, manager_id):
    if manager_id is None:
        return pool
    result = []
    for project in pool:
        spans = [s for s in project.operating_segments if s.manager_id == manager_id]
        if spans:
            selected = copy(project)
            selected.operating_segments = spans
            selected.operating_segment_only = True
            result.append(selected)
    return result


def overlaps(report, project, period):
    start = max(period.start, report.week_start)
    end = min(period.end, report.week_start + 6 * DAY)
    if start > end:
        return []
    if not getattr(project, "operating_segment_only", False):
        return [DateRange(start, end)]
    return [
        DateRange(max(start, s.start), min(end, s.end))
        for s in project.operating_segments
        if s.start <= end and s.end >= start
    ]


def allocated_revenue(report, window):
    """新快照有逐日分摊分数；旧快照只按版本匹配的公司日历回读。"""
    result = report.result
    if not result.get("value_complete") or result.get("output_value") is None:
        return None
    dates = [
        (window.start + DAY * n).isoformat() for n in range((window.end - window.start).days + 1)
    ]
    daily = {row["day"]: row for row in result.get("daily", ())}
    if all("operating_allocated_value_exact" in daily.get(d, {}) for d in dates):
        fractions = [daily[d]["operating_allocated_value_exact"] for d in dates]
        return (
            sum((Fraction(*map(int, pair)) for pair in fractions), Fraction())
            if all(fractions)
            else None
        )
    exact = result.get("details", {}).get("value", {}).get("exact")
    total = Fraction(*map(int, exact)) if exact else Fraction(result["output_value"])
    if not total:
        return total
    snapshot = result.get("source_snapshot", {})
    if not hasattr(report, "_operating_workdays"):
        report._operating_workdays = None
        if snapshot.get("calendar_company_id") and snapshot.get("calendar"):
            calendar = company_calendar_projection(
                snapshot["calendar_company_id"], report.week_start, report.week_start + DAY * 6
            )
            if not calendar["missing_days"] and sorted(map(tuple, snapshot["calendar"])) == sorted(
                map(tuple, calendar["versions"])
            ):
                report._operating_workdays = [
                    day for day, working in calendar["days"].items() if working
                ]
    days = report._operating_workdays
    return (
        total * sum(window.start <= day <= window.end for day in days) / len(days) if days else None
    )
