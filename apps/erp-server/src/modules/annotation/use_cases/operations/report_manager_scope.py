"""详细周报的只读日期范围。写入和项目累计财务继续使用原有项目权限。"""

from collections import defaultdict
from datetime import date, timedelta

from django.db.models import Q

from ...models import Project
from .access import _denied, visible_operating_projects
from .amount_access import amount_permissions, report_amount_permissions
from .dashboard_scope import dashboard_pool, for_manager
from .manager_periods import historical_project_ids
from .periods import DateRange


class ReportManagerScope:
    def __init__(self, actor, auth, *, start=None, end=None, pm_id=None, project_id=None):
        period = DateRange(start or date.min, end or date.max)
        self.direct = visible_operating_projects(actor, auth=auth, member_actions=("weekly_read",))
        self.filtered = pm_id is not None
        if pm_id is None:
            person_id = auth["routing_subject"]["person_id"]
            selection = Q(pk__in=historical_project_ids(person_id)) & ~Q(
                pk__in=self.direct.values("pk")
            )
        else:
            selection = Q(pm_id=pm_id) | Q(pk__in=historical_project_ids(pm_id))
        if project_id is not None:
            self.direct = self.direct.filter(pk=project_id)
            selection &= Q(pk=project_id)
        projects = for_manager(dashboard_pool(actor, auth, [period], selection=selection), pm_id)
        self.selected = {project.pk: project for project in projects}
        self.windows = {project.pk: project.operating_segments for project in projects}
        self.historical = {
            project.pk for project in projects if project.operating_former_reader is not None
        }

    def projects(self):
        allowed = Q(pk__in=self.windows)
        if not self.filtered:
            allowed |= Q(pk__in=self.direct.values("pk"))
        return Project.objects.filter(allowed).select_related(
            "pm", "parent", "mentor_pm", "requirement"
        )

    def report_filter(self):
        allowed = Q(pk__in=[]) if self.filtered else Q(project__in=self.direct)
        by_range = defaultdict(list)
        for pk, windows in self.windows.items():
            for part in windows:
                by_range[part.start, part.end].append(pk)
        for (begin, finish), ids in by_range.items():
            # 周五至周四与授权期间相交，先过滤再计算分页总数。
            condition = Q(project_id__in=ids, week_start__lte=finish)
            if begin > date.min + timedelta(days=6):
                condition &= Q(week_start__gte=begin - timedelta(days=6))
            allowed |= condition
        return allowed

    def week_windows(self, project_id, week):
        if project_id not in self.windows:
            return [] if self.filtered else None
        end = week + timedelta(days=6)
        return [
            DateRange(max(part.start, week), min(part.end, end))
            for part in self.windows[project_id]
            if part.start <= end and week <= part.end
        ]

    def permissions(self, project, auth):
        if project.pk not in self.historical:
            return report_amount_permissions(project, auth)
        selected = self.selected[project.pk]
        metrics = amount_permissions(None, selected, auth=auth)
        assigned = auth.get("member_permissions", {}).get(project.pk, ())
        quote = (metrics["value"] or "quote" in assigned) and not any(
            _denied(auth, "view_quotation", owner)
            for owner in (project.pm_id, selected.operating_former_reader)
        )
        return {
            "permissions": metrics,
            "quote_allowed": quote,
            "source_allowed": False,
            "personnel_cost_allowed": False,
        }


def scoped_week_data(report, manager_scope, windows):
    """无法归属到具体日期的字段仅在整周可见时投影。"""
    from .dashboard import aggregate_entries, scoped_entry

    week = DateRange(report.week_start, report.week_start + timedelta(days=6))
    report.source_reconciliation_only = getattr(report, "source_reconciliation_only", False)
    entry = scoped_entry(report, manager_scope.selected[report.project_id], week)
    totals = aggregate_entries([entry])
    return {
        "automatic_quantity": None,
        "output_value": totals["value"]["value"],
        "total_cost": totals["cost"]["value"],
        "profit": totals["profit"]["value"],
        "profit_margin": totals["margin"]["value"],
        "metrics": [],
        "lookups": {},
        "inclusion_reasons": [],
        "scope_issues": [],
        "warnings": [],
        "issues": [
            {
                "code": "manager_period_subtotal",
                "message": "筛选范围小计（"
                + "、".join(f"{w.start} 至 {w.end}" for w in windows)
                + "）",
            }
        ],
        "calculation_detail": None,
    }


def partial_week(windows, week):
    return windows is not None and windows != [DateRange(week, week + timedelta(days=6))]
