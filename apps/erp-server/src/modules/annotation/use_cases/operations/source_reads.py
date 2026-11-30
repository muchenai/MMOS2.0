"""Source batches owned by one authorized read, never retained on a user or globally."""

from collections import defaultdict
from datetime import timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from django.db.models import F, Q, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from modules.annotation.models import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
)
from modules.hr.services import operating_position_projection
from modules.organization.services import company_calendar_projection, sole_calendar_company_id
from modules.payroll.services import resolve_position_cost

from ..output_trial_scope import trial_output_filter
from ..output_type_rejections import TYPE_REJECTION_CODES


class ReportSourceReads:
    """Only projects/weeks selected by the caller's current authorization are loaded."""

    def __init__(self, reports):
        ids = {report.project_id for report in reports}
        weeks = {report.week_start for report in reports}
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
        for week in weeks:
            cutoff = min(week + timedelta(days=6), self.business_date)
            fact_dates |= Q(work_date__range=(week, cutoff))
            job_dates |= Q(date_from__lte=cutoff, date_to__gte=week)
        self.facts, self.jobs = defaultdict(list), defaultdict(list)
        for fact in (
            ProjectOutputFact.objects.filter(
                trial_output_filter(),
                fact_dates,
                bindings,
                project_id__in=ids,
                record_kind="DETAIL",
            )
            .select_related("last_job")
            .only(
                *(field.attname for field in ProjectOutputFact._meta.concrete_fields),
                "last_job__requested_at",
            )
            .order_by("pk")
        ):
            self.facts[fact.project_id].append(fact)
        for job in (
            ProjectOutputSyncJob.objects.filter(
                job_dates
                | Q(
                    row_errors__code__in=TYPE_REJECTION_CODES,
                    row_errors__source_record_key__in={
                        key
                        for facts in self.facts.values()
                        for fact in facts
                        for key in (fact.source_record_key, fact.business_key)
                        if key
                    },
                ),
                bindings,
                project_id__in=ids,
            )
            .distinct()
            .prefetch_related("row_errors")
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
        self.calendars, self.position_costs = {}, {}

    @cached_property
    def december_pricing(self):
        from .december_costs import read_december_pricing

        return read_december_pricing(fact for rows in self.facts.values() for fact in rows)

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
