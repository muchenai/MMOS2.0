"""封薪时只读收集经营实际分摊权重，覆盖人员完整工资月，不按单个项目或局部同步截断。"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import F

from ..models import ProjectOutputFact, ProjectOutputSyncJob
from .operations.sources import job_blocks_date, job_has_current_locator, job_read_source
from .output_person_types import classify_output_person
from .output_trial_scope import trial_output_filter


def _project_sync_state(configs, start, end):
    if not configs:
        return {}, {}
    jobs_by_project = defaultdict(list)
    for job in (
        ProjectOutputSyncJob.objects.filter(
            project_id__in=configs.keys(),
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            source_version=F("project__projectoutputconfiguration__version"),
            date_from__lte=end,
            date_to__gte=start,
        )
        .prefetch_related("row_errors")
        .order_by("requested_at", "pk")
    ):
        jobs_by_project[job.project_id].append(job)
    covered_day_counts = {}
    valid_latest_by_project = {}
    for proj_id, config in configs.items():
        if not config.logical_source_id or config.source_status in {"DISABLED", "UNCONFIGURED"}:
            continue
        req_start = max(start, config.sync_effective_from) if config.sync_effective_from else start
        if req_start > end:
            continue
        covered = set()
        latest_by_day = {}
        unread_by_day = {}
        for job in jobs_by_project[proj_id]:
            read = job_read_source(job)
            errors = list(job.row_errors.all()) if read else []
            lo, hi = max(req_start, job.date_from), min(end, job.date_to)
            for offset in range((hi - lo).days + 1):
                day = lo + timedelta(days=offset)
                if not read:
                    unread_by_day[day] = job
                    continue
                unread_by_day.pop(day, None)
                latest_by_day[day] = job
                if not job_has_current_locator(job, config) or job_blocks_date(job, errors, day):
                    covered.discard(day)
                else:
                    covered.add(day)
        required = {req_start + timedelta(days=i) for i in range((end - req_start).days + 1)}
        if required <= covered and not (required & unread_by_day.keys()):
            covered_day_counts[proj_id] = len(required)
            valid_latest_by_project[proj_id] = (req_start, latest_by_day)
    return covered_day_counts, valid_latest_by_project


def payroll_cost_weights(person_ids, start, end, *, lock=False):
    qs = (
        ProjectOutputFact.objects.filter(
            trial_output_filter(),
            person_id__in=person_ids,
            work_date__range=(start, end),
            record_kind="DETAIL",
            attendance_hours__gt=0,
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
        )
        .select_related("person", "project", "project__projectoutputconfiguration")
        .order_by("pk")
    )
    if lock:
        qs = qs.select_for_update(of=("self", "project"))
    internal_facts = []
    configs = {}
    for r in qs:
        if classify_output_person(r, r.person.person_type).kind == "internal":
            internal_facts.append(r)
            configs[r.project_id] = r.project.projectoutputconfiguration
    covered_day_counts, valid_latest = _project_sync_state(configs, start, end)
    weights = defaultdict(lambda: defaultdict(Decimal))
    project_codes = {}
    incomplete_people = set()
    for r in internal_facts:
        config = configs[r.project_id]
        state = valid_latest.get(r.project_id)
        if state is None or r.source_version != config.version:
            incomplete_people.add(r.person_id)
            continue
        req_start, latest_by_day = state
        latest = latest_by_day.get(r.work_date)
        if r.work_date < req_start or latest is None or r.last_job_id != latest.pk:
            incomplete_people.add(r.person_id)
            continue
        weights[r.person_id][(r.project_id, r.work_date)] += r.attendance_hours
        project_codes[r.project_id] = (r.project.project_code, covered_day_counts[r.project_id])
    for pid in incomplete_people:
        weights.pop(pid, None)
    return (
        {
            p: [(proj, day, h) for (proj, day), h in sorted(items.items())]
            for p, items in weights.items()
        },
        project_codes,
        incomplete_people,
    )
