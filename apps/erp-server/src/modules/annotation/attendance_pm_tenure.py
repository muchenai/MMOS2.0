"""月度出勤的“前任 PM”口径：只认 PM 任期记录覆盖到的月份。

2026-12-23 用户口径：项目的当前 PM 和做过这个项目的历史 PM 都可以提交该项目的月度出勤，
历史 PM 只能提交自己任期覆盖的月份；当前 PM 的范围不变。任期取自 PMO 改派时写入的
``SchedulingProjectManagerPeriod``（经营查询同一读取方式），不另存副本。
"""

from calendar import monthrange

from .models import Project, SchedulingProjectManagerPeriod
from .use_cases.operations.manager_periods import historical_project_ids, manager_segments
from .use_cases.operations.periods import DateRange


def month_end(month):
    return month.replace(day=monthrange(month.year, month.month)[1])


class PmTenure:
    """一批项目在若干月份内的 PM 任期分段。"""

    def __init__(self, project_ids, first_month, last_month):
        project_ids = set(project_ids)
        self._segments = (
            manager_segments(
                Project.objects.filter(pk__in=project_ids).only("pk", "pm_id"),
                DateRange(first_month, month_end(last_month)),
            )
            if project_ids
            else {}
        )

    def _in_month(self, project_id, month):
        start, end = month, month_end(month)
        return [
            segment
            for segment in self._segments.get(project_id, ())
            if segment.manager_id is not None and segment.start <= end and segment.end >= start
        ]

    def held(self, project_id, person_id, month):
        """该人员在这个月里至少有一天是该项目的 PM。"""
        return any(segment.manager_id == person_id for segment in self._in_month(project_id, month))

    def managers(self, project_id, month):
        return {segment.manager_id for segment in self._in_month(project_id, month)}


def recorded_pm_history(project_ids):
    """有 PM 任期记录的项目，以及其中出现过的各任 PM（与 historical_project_ids 同一口径）。

    没有任期记录的项目只按当前 PM 计，不会产生前任 PM，调用方可直接跳过。
    """
    project_ids = set(project_ids)
    if not project_ids:
        return set(), set()
    rows = SchedulingProjectManagerPeriod.objects.filter(
        project_id__in=project_ids, evidence__verified=True
    )
    projects = set(rows.values_list("project_id", flat=True))
    if not projects:
        return set(), set()
    people = set(rows.filter(superseded_at__isnull=True).values_list("manager_id", flat=True))
    for snapshot in rows.filter(evidence__source_system="project_pm_change").values_list(
        "evidence__snapshot", flat=True
    ):
        previous = snapshot.get("previous_pm_id") if isinstance(snapshot, dict) else None
        if type(previous) is int:
            people.add(previous)
    return projects, people


def former_pm_candidates(person_id):
    """有此人 PM 任期记录、但现在已不由此人担任 PM 的项目（只作候选，还要按月份核对任期）。"""
    if not person_id:
        return set()
    return set(
        Project.objects.filter(pk__in=historical_project_ids(person_id))
        .exclude(pm_id=person_id)
        .values_list("pk", flat=True)
    )


def former_pm_project_ids(person_id, month):
    """此人在该月做过 PM、但现在已不是当前 PM 的项目。"""
    candidates = former_pm_candidates(person_id)
    if not candidates:
        return set()
    tenure = PmTenure(candidates, month, month)
    return {pk for pk in candidates if tenure.held(pk, person_id, month)}
