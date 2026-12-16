"""Source batches owned by one authorized read, never retained on a user or globally."""

from collections import defaultdict
from datetime import timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from django.db.models import F, Prefetch, Q, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from modules.annotation.models import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
)
from modules.hr.services import operating_position_projection
from modules.organization.services import company_calendar_projection, sole_calendar_company_id
from modules.payroll.services import resolve_position_cost, resolve_position_costs

from ..output_trial_scope import trial_output_filter
from ..output_type_rejections import TYPE_REJECTION_CODES


class ReportSourceReads:
    """Only projects/weeks selected by the caller's current authorization are loaded."""

    def __init__(self, reports):
        projects_by_week = defaultdict(set)
        for report in reports:
            projects_by_week[report.week_start].add(report.project_id)
        ids = {report.project_id for report in reports}
        self.business_date = timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
        self.configs = {
            row.project_id: row
            for row in ProjectOutputConfiguration.objects.filter(project_id__in=ids)
        }
        bindings = Q(pk__in=[])
        for config in self.configs.values():
            binding = Q(project_id=config.project_id, logical_source_id=config.logical_source_id)
            bindings |= binding
        self.quotes, self.rates = defaultdict(list), defaultdict(list)
        quotes = (
            ProjectQuote.objects.filter(project_id__in=ids, is_legacy=False, status="SUCCEEDED")
            .alias(
                source_rank=Window(
                    RowNumber(),
                    partition_by=[F("project_id")],
                    order_by=[F("round").desc(), F("pk").desc()],
                )
            )
            .filter(source_rank__lte=2)
            .order_by("-round", "-pk")
        )
        for row in quotes:
            self.quotes[row.project_id].append(row)
        for row in OperatingExternalRate.objects.filter(project_id__in=ids).order_by(
            "-effective_from", "-pk"
        ):
            self.rates[row.project_id].append(row)
        fact_dates, job_dates = Q(pk__in=[]), Q(pk__in=[])
        # A submitted week for one project can still need a preview for another.
        # Keep the job history for cross-date corrections, but load only needed facts.
        for week, project_ids in projects_by_week.items():
            cutoff = min(week + timedelta(days=6), self.business_date)
            fact_dates |= Q(project_id__in=project_ids, work_date__range=(week, cutoff))
            job_dates |= Q(date_from__lte=cutoff, date_to__gte=week)
        self.facts, self.jobs = defaultdict(list), defaultdict(list)
        for fact in (
            ProjectOutputFact.objects.filter(
                trial_output_filter(),
                fact_dates,
                bindings,
                record_kind="DETAIL",
            )
            .select_related("last_job", "external_subject")
            .only(
                *(field.attname for field in ProjectOutputFact._meta.concrete_fields),
                "last_job__requested_at",
                "external_subject__subject_code",
            )
            .order_by("pk")
        ):
            self.facts[fact.project_id].append(fact)
        record_keys = {
            key
            for facts in self.facts.values()
            for fact in facts
            for key in (fact.source_record_key, fact.business_key)
            if key
        }
        error_job_ids = (
            set(
                ProjectOutputError.objects.filter(
                    code__in=TYPE_REJECTION_CODES,
                    source_record_key__in=record_keys,
                    job__project_id__in=ids,
                ).values_list("job_id", flat=True)
            )
            if record_keys
            else set()
        )
        job_filter = job_dates | Q(pk__in=error_job_ids) if error_job_ids else job_dates
        for job in (
            ProjectOutputSyncJob.objects.filter(
                job_filter,
                bindings,
                project_id__in=ids,
            )
            .defer("diagnostics", "schema_attempts", "request_intent", "deletion_evidence")
            .prefetch_related(
                Prefetch(
                    "row_errors",
                    queryset=ProjectOutputError.objects.only(
                        "job_id", "code", "source_record_key", "raw_fields"
                    ),
                )
            )
            .order_by("requested_at", "pk")
        ):
            self.jobs[job.project_id].append(job)
        person_ids = sorted(
            {fact.person_id for rows in self.facts.values() for fact in rows if fact.person_id}
        )
        self.positions = {}
        for offset in range(0, len(person_ids), 5000):
            self.positions.update(operating_position_projection(person_ids[offset : offset + 5000]))
        months = Q(pk__in=[])
        for report in reports:
            if report.first_submitted_at:
                month = timezone.localdate(
                    report.first_submitted_at, timezone=ZoneInfo("Asia/Shanghai")
                ).replace(day=1)
                months |= Q(project_id=report.project_id, month=month)
        self.monthly_days = {
            (row.project_id, row.month): row
            for row in OperatingCustomerMonthDays.objects.filter(months)
        }
        self.calendar_company_id = sole_calendar_company_id()
        position_cost_keys = {
            (projection["position_id"], projection.get("company_id"), fact.work_date.replace(day=1))
            for rows in self.facts.values()
            for fact in rows
            if fact.person_id and fact.work_type != "培训"
            for projection in (self.positions.get(fact.person_id),)
            if projection and projection.get("position_id")
        }
        self.calendars = {}
        self.position_costs = (
            resolve_position_costs(position_cost_keys) if position_cost_keys else {}
        )

    @cached_property
    def monthly_pricing(self):
        from .monthly_pricing import read_monthly_pricing

        return read_monthly_pricing(fact for rows in self.facts.values() for fact in rows)

    @cached_property
    def output_acceptance_scope(self):
        from ..output_effective_quantity import OutputAcceptanceScope

        return OutputAcceptanceScope(self.facts.keys())

    def facts_for(self, project_id, start, cutoff):
        return [fact for fact in self.facts[project_id] if start <= fact.work_date <= cutoff]

    def jobs_for(self, project_id, start, cutoff, *, all_versions=False):
        config = self.configs.get(project_id)
        return [
            job
            for job in self.jobs[project_id]
            if all_versions
            or (
                job.date_from <= cutoff
                and job.date_to >= start
                and config
                and job.source_version == config.version
            )
        ]

    def roles_for(self, facts):
        ids = {fact.person_id for fact in facts if fact.person_id}
        if len(ids) > 5000:
            # Keep the existing per-report validation boundary, even when the
            # whole authorized request legitimately needs several HR batches.
            return operating_position_projection(ids)
        return {key: value for key, value in self.positions.items() if key in ids}

    def position_cost(self, position_id, company_id, month):
        key = (position_id, company_id, month.replace(day=1))
        if key not in self.position_costs:
            self.position_costs[key] = resolve_position_cost(
                position_id=position_id, company_id=company_id, business_month=month
            )
        return self.position_costs[key]

    def calendar_for(self, start, end):
        key = (start, end)
        if key not in self.calendars:
            self.calendars[key] = (
                company_calendar_projection(self.calendar_company_id, start, end)
                if self.calendar_company_id
                else {"days": {}, "missing_days": [], "versions": []}
            )
        return self.calendars[key]
