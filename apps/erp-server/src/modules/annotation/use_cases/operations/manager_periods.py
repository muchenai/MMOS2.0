"""经营查询使用的项目负责人任期，起止日均包含在内。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.db.models import Q

from ...models import SchedulingProjectManagerPeriod


@dataclass(frozen=True, slots=True)
class ManagerSegment:
    start: date
    end: date
    manager_id: int | None


def historical_project_ids(person_id):
    """只作候选过滤。实际读取还需验证权限和查询日对应的有效任期。"""
    rows = SchedulingProjectManagerPeriod.objects.filter(evidence__verified=True)
    if person_id is None:
        return rows.none().values_list("project_id", flat=True)
    return rows.filter(
        Q(manager_id=person_id, superseded_at__isnull=True)
        | Q(
            evidence__source_system="project_pm_change",
            evidence__snapshot__previous_pm_id=person_id,
        )
    ).values_list("project_id", flat=True)


def _previous_manager(rows, first):
    if first.evidence.source_system != "project_pm_change":
        return None
    # 同一天连续改派时，首条已被取代。按写入顺序核对整条链，取当天首次改派前的负责人。
    changes = [
        row
        for row in rows
        if row.starts_on == first.starts_on and row.evidence.source_system == "project_pm_change"
    ]
    if changes[-1].pk != first.pk:
        return None
    previous = None
    for index, row in enumerate(changes):
        snapshot = row.evidence.snapshot
        if not row.evidence.verified or not isinstance(snapshot, dict):
            return None
        manager = snapshot.get("previous_pm_id")
        if (
            type(manager) is not int
            or manager <= 0
            or index
            and manager != changes[index - 1].manager_id
        ):
            return None
        if index == 0:
            previous = manager
    return previous


def _segments(project, rows, period):
    active = [row for row in rows if row.superseded_at is None]
    if not active:
        return [ManagerSegment(period.start, period.end, None if rows else project.pm_id)]
    first = active[0]
    prior = (
        _previous_manager(rows, first)
        if sum(row.starts_on == first.starts_on for row in active) == 1
        else None
    )
    bounds = {period.start}
    for row in active:
        if period.start < row.starts_on <= period.end:
            bounds.add(row.starts_on)
        if row.ends_on and period.start <= row.ends_on < period.end:
            bounds.add(row.ends_on + date.resolution)
    result = []
    starts = sorted(bounds)
    for index, start in enumerate(starts):
        end = starts[index + 1] - date.resolution if index + 1 < len(starts) else period.end
        covering = [
            row
            for row in active
            if row.starts_on <= start and (row.ends_on is None or start <= row.ends_on)
        ]
        manager = prior if start < first.starts_on else None
        if len(covering) == 1 and covering[0].evidence.verified:
            manager = covering[0].manager_id
        if result and result[-1].manager_id == manager:
            result[-1] = ManagerSegment(result[-1].start, end, manager)
        else:
            result.append(ManagerSegment(start, end, manager))
    return result


def manager_segments(projects, period):
    """批量返回覆盖整个查询区间的连续分段，空档或相互冲突的证据保留为空。"""
    projects = list(projects)
    grouped = defaultdict(list)
    rows = (
        SchedulingProjectManagerPeriod.objects.filter(project_id__in=[p.pk for p in projects])
        .select_related("evidence")
        .order_by("project_id", "starts_on", "pk")
    )
    for row in rows:
        grouped[row.project_id].append(row)
    return {project.pk: _segments(project, grouped[project.pk], period) for project in projects}
