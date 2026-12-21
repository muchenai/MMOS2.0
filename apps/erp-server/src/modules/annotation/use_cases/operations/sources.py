"""Read-only operating source adapter. Domain services authorize before calling.

Raw source JSON is never returned in report results. Stable hashes retain lineage;
current HR role and payroll versions are accessed only through public services.
"""

import hashlib
import json
from copy import copy
from datetime import timedelta
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from modules.annotation.models import (
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectQuote,
)
from modules.annotation.models.operating_sources import (
    OperatingCustomerMonthDays,
    OperatingExternalRate,
)
from modules.annotation.operations_schemas import decimal_text
from modules.annotation.pricing import PricingMethod
from modules.hr.services import operating_position_projection
from modules.organization.services import company_calendar_projection, sole_calendar_company_id
from modules.payroll.services import resolve_position_cost

from ..output_effective_quantity import apply_effective_quantities, captured_blank_quantity
from ..output_person_types import (
    classify_output_person,
    external_billing_category,
    recognized_external_type,
    source_field_value,
)
from ..output_trial_scope import is_trial_project, is_trial_work, trial_output_filter
from ..quotation_timing import deferred_completion
from .aggregation import (
    OutputInput,
    allocate_week,
    automatic_quantity,
    calculate_week,
    only_cost_work,
    select_external_rate,
)
from .formulas import FormulaResult, weekly_value
from .monthly_pricing import (
    GRADE_START,
    LABEL_MISSING,
    RATE_MISSING,
    read_monthly_pricing,
)
from .numeric_policy import BASELINE, EMPTY_PROJECT_PAYMENT_DIGEST, MissingSourceColumn

# "report": dashboard/weekly reports use the submitted checked quantity when present.
# "output": project details always use the output-table quantity (2.15.0 §4).
VALUE_BASES = frozenset({"report", "output"})
# Non-blocking: a later sync read nothing, so an earlier successful import stays
# in effect for the named dates (2.15.0 §8).
RETAINED_OUTPUT = "retained:output_sync_failure"

SOURCE_NUMERIC_COLUMNS = {
    "attendance_hours": "出勤工时",
    "settlement_hours": "项目结算工时",
    "effective_quantity": "有效产出量",
    "output_quantity": "产出量",
    "inspected_quantity": "被抽检量",
    "target_quantity": "目标产量",
    "rework_quantity": "返修量",
    "trial_cost": "试标成本",
}


def _fact_number(fact, name):
    column = SOURCE_NUMERIC_COLUMNS[name]
    if column in getattr(fact, "missing_columns", []):
        return MissingSourceColumn(name)
    if name == "effective_quantity":
        # The typed fact can contain an acceptance-dependent fallback. Only
        # captured source evidence is a billable quantity, including zero.
        if captured_blank_quantity(fact, column):
            return Decimal(0)
        return _decimal(source_field_value(fact, column))
    return getattr(fact, name, None)


def qc_passed_quantity(fact):
    if "质检通过量" in getattr(fact, "missing_columns", []):
        return MissingSourceColumn("qc_passed_quantity")
    value = source_field_value(fact, "质检通过量")
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return Decimal("NaN")
    parsed = _decimal(value)
    return parsed if parsed is not None else Decimal("NaN")


def _decimal(value):
    if value is None or value == "":
        return None
    try:
        return Decimal(decimal_text(str(value)))
    except ValueError:
        return None


def amount_text(value):
    if value is None:
        return None
    with localcontext(Context(prec=50)):
        return format(Decimal(value.numerator) / Decimal(value.denominator), "f")


def _exact(value):
    return None if value is None else [str(value.numerator), str(value.denominator)]


def _hash(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False
        ).encode()
    ).hexdigest()


def position_cost_lineage(source, fact, role, day):
    """Read ID lineage; old saved snapshots retain explicit name compatibility."""
    snapshot = source["snapshot"]
    labels = snapshot.get("monthly_cost_labels", {})
    person_id = getattr(fact, "person_id", None)
    if person_id is not None and f"{person_id}:{day:%Y-%m}" in labels:
        return [day.replace(day=1).isoformat()]
    # Snapshots written by the December pilot keyed labels by person alone.
    if person_id is not None and day.replace(day=1) == GRADE_START and str(person_id) in labels:
        return [GRADE_START.isoformat()]
    if not snapshot.get("position_cost_identity"):
        return snapshot.get("role_costs", {}).get(f"{role}:{day:%Y-%m}")
    roles = snapshot.get("roles", {})
    projection = (
        roles.get(person_id, roles.get(str(person_id), {})) if person_id is not None else {}
    )
    key = f"{projection.get('position_id')}:{projection.get('company_id')}:{day:%Y-%m}"
    return snapshot.get("role_costs", {}).get(key)


def _classification(fact, verified_person_type=None):
    return classify_output_person(fact, verified_person_type).kind


def job_blocks_date(job, errors, day):
    """Only recorded, date-local errors may be excluded from a sync coverage proof."""
    from ..output_normalization import RowError, work_date

    if job.status not in {"SUCCEEDED", "PARTIAL"} or len(errors) != job.error_count:
        return True
    kind = job.frozen_source.get("locator", {}).get("kind", "UNKNOWN")
    for error in errors:
        # Persisted error fields are projected to canonical columns and cannot
        # prove original-row emptiness. Only the live full-row parser may skip
        # note rows; historical unknown-date errors remain blocking.
        raw_day = error.raw_fields.get("日期")
        if kind not in {"SHEETS", "FILE", "BASE"} and (
            isinstance(raw_day, (int, float, Decimal))
            or isinstance(raw_day, str)
            and _decimal(raw_day) is not None
        ):
            # A sheet serial and Base milliseconds use incompatible epochs.
            return True
        try:
            error_day = work_date(raw_day, source_kind=kind)
        except RowError:
            return True
        if error_day == day:
            return True
    return False


def job_has_current_locator(job, config):
    frozen = job.frozen_source.get("locator")
    # Older jobs did not freeze locator fields; their current config version is
    # still checked by the query. An explicit different locator is never accepted.
    return not frozen or frozen == config.locator


def fact_has_current_attempt(fact, latest):
    return bool(
        latest and fact.last_job_id == latest.pk and latest.status in {"SUCCEEDED", "PARTIAL"}
    )


def job_read_source(job):
    """Whether an attempt read the source; only its rows can replace imported facts.

    Row-level failures read the source and keep blocking the affected dates. A
    whole-read failure, an unfinished or unapproved request and a canceled job
    read nothing, so the last successful import stays in effect (2.15.0 §8).
    Facts are written only by the successful read transaction, so none of these
    attempts leaves partial rows behind.
    """
    return job.status in {"SUCCEEDED", "PARTIAL"} or (
        job.status == "FAILED" and job.error_code == "row_errors"
    )


def _quote(project, source_reads=None):
    rows = (
        source_reads.quotes[project.pk]
        if source_reads is not None
        else list(
            ProjectQuote.objects.filter(
                project=project, is_legacy=False, status="SUCCEEDED"
            ).order_by("-round", "-pk")[:2]
        )
    )
    if not rows:
        return None, ["missing:approved_quote"]
    if len(rows) > 1 and rows[0].round == rows[1].round:
        return None, ["ambiguous:approved_quote"]
    return rows[0], []


def load_report_sources(report, *, coverage_start=None, source_reads=None):
    project = report.project
    start, end = report.week_start, report.week_start + timedelta(days=6)
    # A request crossing midnight must not relabel an earlier source batch as
    # covering the new day. Dashboard projection can then mark it stale.
    business_date = (
        source_reads.business_date
        if source_reads is not None
        else timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    )
    cutoff = min(end, business_date)
    config = (
        source_reads.configs.get(project.pk)
        if source_reads is not None
        else ProjectOutputConfiguration.objects.filter(project=project).first()
    )
    issues = []
    quote, price_issues = _quote(project, source_reads)
    piecework = quote is not None and quote.pricing_method == PricingMethod.PIECEWORK
    if not config or config.source_status != "CONFIGURED":
        issues.append("missing:configured_output_source")
    facts = (
        source_reads.facts_for(project.pk, start, cutoff)
        if source_reads is not None
        else list(
            ProjectOutputFact.objects.filter(
                trial_output_filter(),
                project=project,
                logical_source_id=config.logical_source_id,
                work_date__range=(start, cutoff),
                record_kind="DETAIL",
            )
            .select_related("last_job", "external_subject")
            .only(
                *(field.attname for field in ProjectOutputFact._meta.concrete_fields),
                "last_job__requested_at",
                "external_subject__subject_code",
            )
            .order_by("pk")
        )
        if config
        else []
    )
    if not piecework:
        apply_effective_quantities(
            facts, scope=getattr(source_reads, "output_acceptance_scope", None)
        )
    from ..output_type_rejections import (
        TYPE_REJECTION_CODES,
        TYPE_REJECTION_STALE,
        rejected_type_issues,
    )

    type_jobs = (
        source_reads.jobs_for(project.pk, start, cutoff, all_versions=True)
        if source_reads is not None
        else list(
            ProjectOutputSyncJob.objects.filter(
                project=project,
                logical_source_id=config.logical_source_id,
            )
            .filter(
                Q(date_from__lte=cutoff, date_to__gte=start)
                | Q(
                    row_errors__code__in=TYPE_REJECTION_CODES,
                    row_errors__source_record_key__in={
                        key
                        for fact in facts
                        for key in (fact.source_record_key, fact.business_key)
                        if key
                    },
                )
            )
            .distinct()
            .prefetch_related("row_errors")
            .order_by("requested_at", "pk")
        )
        if config
        else []
    )
    jobs = (
        [
            job
            for job in type_jobs
            if job.source_version == config.version
            and job.date_from <= cutoff
            and job.date_to >= start
        ]
        if config
        else []
    )

    type_issues = rejected_type_issues(
        [error for job in type_jobs for error in job.row_errors.all()],
        facts,
        start,
        cutoff,
        trial_only=is_trial_project(project),
        jobs=type_jobs,
    )
    rejected_fact_ids = {pk for issue in type_issues for pk in issue["_fact_ids"]}
    # Later overlapping reads replace earlier coverage, including row failures.
    # Attempts that read nothing never replace an earlier read (2.15.0 §8).
    coverage = set()
    latest_by_day = {}
    unread_by_day = {}
    for job in jobs:
        read = job_read_source(job)
        errors = list(job.row_errors.all()) if read else []
        lo, hi = max(start, job.date_from), min(cutoff, job.date_to)
        for offset in range((hi - lo).days + 1):
            day = lo + timedelta(days=offset)
            if not read:
                unread_by_day[day] = job
                continue
            unread_by_day.pop(day, None)
            latest_by_day[day] = job
            if not job_has_current_locator(job, config) or job_blocks_date(job, errors, day):
                coverage.discard(day)
            else:
                coverage.add(day)
    # Project-lifetime previews may start midweek. This is the earliest known
    # project activity, not a user-selected filter (which must not hide gaps).
    required_start = max(start, coverage_start) if coverage_start else start
    required = {
        required_start + timedelta(days=i)
        for i in range(max(0, (cutoff - required_start).days + 1))
    }
    # Empty dates need no output and no sync proof. Attempted dates without a
    # successful read stay blocking: a failed refresh never completes a period.
    uncovered = (required & (latest_by_day.keys() | unread_by_day.keys())) - coverage
    uncovered_jobs = {(latest_by_day.get(day) or unread_by_day[day]).pk for day in uncovered}
    coverage_context = {
        "count": len(uncovered),
        "dates": sorted(day.isoformat() for day in uncovered),
        "job_id": next(iter(uncovered_jobs)) if len(uncovered_jobs) == 1 else None,
    }
    if uncovered:
        issues.append("incomplete:output_date_coverage")
    warnings = []
    if jobs and jobs[-1].status != "SUCCEEDED":
        (issues if uncovered else warnings).append("incomplete:latest_output_sync")
    # Dates still shown from an earlier successful read after a later attempt
    # read nothing: keep the result, but name the failed refresh and its range.
    retained = sorted(day for day in required & unread_by_day.keys() if day in coverage)
    retained_jobs = sorted({unread_by_day[day].pk for day in retained})
    retained_context = {
        "count": len(retained),
        "dates": [day.isoformat() for day in retained],
        "job_ids": retained_jobs,
        "job_id": retained_jobs[0] if len(retained_jobs) == 1 else None,
    }
    if retained:
        warnings.append(RETAINED_OUTPUT)
    roles = (
        source_reads.roles_for(facts)
        if source_reads is not None
        else operating_position_projection([fact.person_id for fact in facts if fact.person_id])
    )
    rates = (
        source_reads.rates[project.pk]
        if source_reads is not None
        else list(
            OperatingExternalRate.objects.filter(project=project).order_by("-effective_from", "-pk")
        )
    )
    first_month = (
        timezone.localdate(report.first_submitted_at, timezone=ZoneInfo("Asia/Shanghai")).replace(
            day=1
        )
        if report.first_submitted_at
        else None
    )
    monthly = (
        source_reads.monthly_days.get((project.pk, first_month))
        if source_reads is not None
        else OperatingCustomerMonthDays.objects.filter(project=project, month=first_month).first()
        if first_month
        else None
    )
    inputs, role_lineage, rate_ids = [], {}, set()
    cost_cache = {}
    monthly_lineage = {}
    pricing = {}
    if any(fact.work_date >= GRADE_START for fact in facts):
        pricing = (
            source_reads.monthly_pricing
            if source_reads is not None
            else read_monthly_pricing(facts)
        )
    for fact in facts:
        projection = roles.get(fact.person_id, {})
        kind = _classification(fact, projection.get("person_type"))
        role = projection.get("position_name")
        position_id, company_id = projection.get("position_id"), projection.get("company_id")
        cost_key = (position_id, company_id, fact.work_date.replace(day=1))
        needs_position_cost = kind == "internal" and fact.work_type != "培训"
        monthly_cost = needs_position_cost and fact.work_date >= GRADE_START
        needs_position_cost = needs_position_cost and not monthly_cost
        if position_id and needs_position_cost and cost_key not in cost_cache:
            cost_cache[cost_key] = (
                source_reads.position_cost(position_id, company_id, fact.work_date)
                if source_reads is not None
                else resolve_position_cost(
                    position_id=position_id, company_id=company_id, business_month=fact.work_date
                )
            )
        cost = cost_cache.get(cost_key) if needs_position_cost else None
        hourly_cost = cost.hourly_cost if cost else None
        label, monthly_issue = None, None
        if monthly_cost:
            labels, monthly_rates = pricing[fact.work_date.replace(day=1)]
            assignment = labels.get(fact.person_id, {})
            label = assignment.get("label") or None
            rate = monthly_rates.get(label)
            hourly_cost = rate / 8 if rate is not None else None
            if rate is None:
                monthly_issue = (
                    LABEL_MISSING if not label and assignment.get("pending") else RATE_MISSING
                )
            monthly_lineage[f"{fact.person_id}:{fact.work_date:%Y-%m}"] = [
                label,
                monthly_issue,
                str(rate) if rate is not None else None,
            ]
        if role and cost:
            role_lineage[f"{position_id}:{company_id}:{fact.work_date:%Y-%m}"] = [
                cost.effective_month.isoformat() if cost.effective_month else None,
                _hash(str(cost.daily_cost)),
            ]
        category = external_billing_category(fact) or None
        stage = "TRIAL" if is_trial_work(fact.work_type) else "PRODUCTION"
        rate, rate_issues = (
            select_external_rate(rates, category, stage, fact.work_date)
            if kind == "external"
            and stage == "PRODUCTION"
            and category != "兼职"
            and fact.work_type != "兼职"
            else (None, ())
        )
        if rate:
            rate_ids.add((rate.pk, rate.version))
        row_issues = []
        if fact.pk in rejected_fact_ids:
            row_issues.append(TYPE_REJECTION_STALE)
        if config and fact.source_version != config.version:
            row_issues.append("stale:output_fact")
        if not fact_has_current_attempt(fact, latest_by_day.get(fact.work_date)):
            row_issues.append("stale:output_fact")
        latest = latest_by_day.get(fact.work_date)
        if config and (
            config.source_status != "CONFIGURED"
            or latest
            and not job_has_current_locator(latest, config)
        ):
            row_issues.append("stale:source_mapping")
        row_issues = list(dict.fromkeys(row_issues))
        if row_issues:
            issues.extend(row_issues)
        if cost and cost.reason in {"mapping_required", "position_company_missing"}:
            row_issues.append("missing:position_cost_mapping")
        elif cost and cost.reason == "position_company_mismatch":
            row_issues.append("invalid:position_cost_company")
        inputs.append(
            OutputInput(
                source_id=fact.pk,
                day=fact.work_date,
                source_kind=kind,
                name=fact.person_name,
                person_key=fact.person_key,
                work_type=fact.work_type,
                role=role,
                person_type=category,
                recognized_external_type=recognized_external_type(fact),
                external_person_type_name=(getattr(fact, "person_type_snapshot", {}) or {}).get(
                    "type_name"
                )
                or category,
                attendance_hours=_fact_number(fact, "attendance_hours"),
                settlement_hours=_fact_number(fact, "settlement_hours"),
                output_quantity=_fact_number(fact, "output_quantity"),
                effective_quantity=_fact_number(fact, "effective_quantity")
                if piecework
                else fact.effective_quantity,
                qc_passed_quantity=qc_passed_quantity(fact),
                hourly_cost=hourly_cost,
                cost_label=label,
                monthly_cost_issue=monthly_issue,
                external_rate=rate.unit_rate if rate else None,
                external_pricing_method=rate.pricing_method if rate else None,
                external_rate_date=rate.effective_from if rate else None,
                external_rate_issues=rate_issues,
                trial_cost=_fact_number(fact, "trial_cost"),
                issues=tuple(row_issues),
            )
        )
    trial_only = (
        is_trial_project(project)
        or bool(inputs)
        and all(is_trial_work(row.work_type) for row in inputs)
    )
    cost_only = quote is None and price_issues == ["missing:approved_quote"]
    if trial_only or cost_only:
        price_issues = []
    calendar_company_id = (
        source_reads.calendar_company_id if source_reads is not None else sole_calendar_company_id()
    )
    calendar = (
        source_reads.calendar_for(start, end)
        if source_reads is not None
        else company_calendar_projection(calendar_company_id, start, end)
        if calendar_company_id
        else {"days": {}, "missing_days": [], "versions": []}
    )
    snapshot = {
        "formula_version": BASELINE,
        "trial_only": trial_only,
        "cost_only": cost_only,
        # Preserve the V10 fingerprint for weeks that had no payment inputs.
        "project_payment_costs": EMPTY_PROJECT_PAYMENT_DIGEST,
        "report": [report.pk, report.version, report.desired_version],
        "project": [project.pk, project.version],
        "source": [config.pk, config.version, config.logical_source_id] if config else None,
        "quote": [quote.pk, quote.version] if quote else None,
        "facts": [
            [
                fact.pk,
                fact.source_version,
                fact.last_job_id,
                fact.updated_at.isoformat(),
                _hash(fact.raw_fields),
            ]
            for fact in facts
        ],
        "business_effective_quantities": [
            [
                fact.pk,
                str(row.effective_quantity) if row.effective_quantity is not None else None,
                "SOURCE_COLUMN" if piecework else getattr(fact, "_effective_quantity_basis", ""),
            ]
            for fact, row in zip(facts, inputs, strict=True)
        ],
        "jobs": [[job.pk, job.version, job.status, job.error_count] for job in jobs],
        "roles": roles,
        "position_cost_identity": True,
        "role_costs": role_lineage,
        "rates": sorted(rate_ids),
        "monthly_days": [monthly.pk, monthly.version] if monthly else None,
        "calendar": calendar["versions"],
        "calendar_company_id": calendar_company_id,
        "cutoff": str(cutoff),
    }
    if monthly_lineage:
        snapshot["monthly_cost_labels"] = monthly_lineage
    if piecework:
        snapshot["piecework_quantity_source"] = "有效产出量"
    classifications = {
        str(fact.pk): fact.person_type_snapshot
        for fact in facts
        if getattr(fact, "person_type_snapshot", {})
    }
    if classifications:
        snapshot["person_type_classifications"] = classifications
    return {
        "inputs": inputs,
        "trial_only": trial_only,
        "cost_only": cost_only,
        "facts": facts,
        "quote": quote,
        "monthly": monthly,
        "calendar": calendar,
        "snapshot": snapshot,
        "issues": tuple(dict.fromkeys(issues)),
        "price_issues": price_issues,
        "first_month": first_month,
        "config": config,
        "latest_job": jobs[-1] if jobs else None,
        "warnings": tuple(warnings),
        "coverage_context": coverage_context,
        "retained_context": retained_context,
    }


def calculate_report(
    report,
    *,
    include_cost_detail=False,
    include_calculation_detail=True,
    include_calculation_rows=False,
    include_output_snapshot=False,
    coverage_start=None,
    source_reads=None,
    value_basis="report",
):
    """Internal deterministic read calculation; never updates report or source facts.

    ``value_basis="output"`` ignores the PM-checked quantity, so project details
    always show the output-table value (2.15.0 §1.2, §4). Costs, manual charges
    and the first submission month still come from the report, and the input
    fingerprint excludes the checked quantity, so cache freshness is unchanged.
    """
    if value_basis not in VALUE_BASES:
        raise ValueError(f"unsupported value basis: {value_basis}")
    if value_basis == "output" and _decimal(report.checked_quantity) is not None:
        report = copy(report)
        report.checked_quantity = None
    source = (
        load_report_sources(report, coverage_start=coverage_start)
        if source_reads is None
        else load_report_sources(report, coverage_start=coverage_start, source_reads=source_reads)
    )
    payload, result, metrics, charges = _calculate_from_sources(report, source)
    archive_output = (
        include_output_snapshot and report.week_start + timedelta(days=6) >= GRADE_START
    )
    if archive_output:
        # Publish both bases from one source read. Even equal weekly quantities
        # can have different daily values (actual work vs. working-day shares).
        output = payload
        if _decimal(report.checked_quantity) is not None:
            automatic = copy(report)
            automatic.checked_quantity = None
            output, *_ = _calculate_from_sources(automatic, source)
        payload["details"]["output_snapshot"] = {
            "output_value": output["output_value"],
            "profit": output["profit"],
            "profit_margin": output["profit_margin"],
            "value_complete": output["value_complete"],
            "profit_complete": output["profit_complete"],
            "issues": output["issues"],
            "warnings": output["warnings"],
            "daily": output["daily"],
            "details": {
                key: output["details"][key] for key in ("value", "profit", "margin", "allocation")
            },
        }
    grade_detail = bool(source["snapshot"].get("monthly_cost_labels")) or any(
        row.day >= GRADE_START and row.source_kind == "internal" and row.work_type != "培训"
        for row in source["inputs"]
    )
    if include_cost_detail or archive_output or (grade_detail and report.pk):
        from .cost_detail import project_cost_detail

        payload["cost_detail"] = project_cost_detail(report, source, result, metrics, charges)
        if grade_detail or archive_output:
            for line in payload["cost_detail"]["rows"]:
                line["work_date"] = line["work_date"].isoformat()
                line["week_start"] = line["week_start"].isoformat()
    if include_calculation_detail:
        from .calculation_detail import build_calculation_detail

        payload["calculation_detail"] = build_calculation_detail(
            report, source, result, metrics, include_rows=include_calculation_rows
        )
    return payload


def _calculate_from_sources(report, source):
    trial_only = (
        source.get("trial_only", False)
        or bool(source["inputs"])
        and all(is_trial_work(row.work_type) for row in source["inputs"])
    )
    source["trial_only"] = trial_only
    cost_only = source.get("cost_only", False)
    zero_revenue = trial_only or cost_only or only_cost_work(source["inputs"])
    deferred = cost_only and not trial_only and deferred_completion(report.project)
    quote, monthly = source["quote"], source["monthly"]
    if zero_revenue:
        source["price_issues"] = []
    result = calculate_week(
        source["inputs"],
        pricing_method=quote.pricing_method if quote else None,
        unit_price=quote.unit_price if quote else None,
        checked_quantity=_decimal(report.checked_quantity),
        subsidy=_decimal(report.subsidy),
        extra_cost=_decimal(report.extra_cost),
        monthly_days=monthly.required_days if monthly else None,
        trial_only=trial_only,
        cost_only=cost_only,
    )
    metrics = dict(result.metrics)
    if deferred:
        source["price_issues"] = ["missing:deferred_quote"]
        for key in ("formula_price", "value", "profit", "margin"):
            metrics[key] = FormulaResult(None, ("missing:deferred_quote",))
    mapping_issues = tuple(
        dict.fromkeys(
            issue
            for row in source["inputs"]
            for issue in row.issues
            if issue in {"missing:position_cost_mapping", "invalid:position_cost_company"}
        )
    )
    if mapping_issues:
        # A migration anomaly blocks internal cost, without erasing external
        # fees or quantities that have independent, valid sources.
        for key in ("internal_cost", "cost", "profit", "margin"):
            metrics[key] = FormulaResult(None, metrics[key].issues + mapping_issues)
    if source["issues"]:
        for key in (
            "internal_cost",
            "external_cost",
            "cost",
            "profit",
            "margin",
            "automatic_quantity",
            "trial_hours",
            "trial_cost_total",
            "production_cost",
        ):
            metrics[key] = FormulaResult(None, metrics[key].issues + source["issues"])
        if not zero_revenue and _decimal(report.checked_quantity) is None:
            metrics["value"] = FormulaResult(None, metrics["value"].issues + source["issues"])
    if (
        not zero_revenue
        and not report.first_submitted_at
        and quote
        and quote.pricing_method == PricingMethod.MONTHLY
    ):
        metrics["value"] = FormulaResult(None, ("missing:first_submission_month",))
        metrics["profit"] = FormulaResult(None, ("missing:first_submission_month",))
        metrics["margin"] = FormulaResult(None, ("missing:first_submission_month",))
    # Numeric formula fallbacks with unresolved operands never become strict totals.
    for key in ("automatic_quantity", "value", "cost"):
        if metrics[key].issues:
            metrics[key] = FormulaResult(None, metrics[key].issues)
    if metrics["value"].value is None or metrics["cost"].value is None:
        metrics["profit"] = FormulaResult(None, metrics["value"].issues + metrics["cost"].issues)
        metrics["margin"] = FormulaResult(None, metrics["profit"].issues)
    all_issues = list(
        dict.fromkeys(
            result.issues
            + source["issues"]
            + tuple(source["price_issues"])
            + source.get("warnings", ())
        )
    )
    allocation = allocate_week(
        week_start=report.week_start,
        value=Fraction(0) if deferred else metrics["value"].value,
        subsidy=Fraction(0),
        extra_cost=Fraction(0),
        calendar=source["calendar"]["days"],
    )
    charges = allocate_week(
        week_start=report.week_start,
        value=Fraction(0),
        subsidy=_decimal(report.subsidy),
        extra_cost=_decimal(report.extra_cost),
        calendar=source["calendar"]["days"],
    )
    all_issues.extend(
        issue for metric in metrics.values() for issue in metric.issues if issue not in all_issues
    )
    all_issues.extend(
        issue for issue in allocation.issues + charges.issues if issue not in all_issues
    )
    inputs_by_day = {}
    internal_by_day = {}
    for item in source["inputs"]:
        inputs_by_day.setdefault(item.day, []).append(item)
        if item.source_kind != "external":
            item_cost = result.source_costs[item.source_id]
            internal_by_day.setdefault(item.day, []).append(
                item_cost
                if item.source_kind == "internal"
                else FormulaResult(None, ("unknown:source_kind",))
            )
    monthly_pricing = bool(source["snapshot"].get("monthly_cost_labels"))
    people_by_fact = (
        {fact.pk: fact.person_id for fact in source["facts"]} if monthly_pricing else {}
    )
    daily = []
    shares = {row.day: row for row in allocation.days}
    charge_shares = {row.day: row for row in charges.days}
    for offset in range(7):
        day = report.week_start + timedelta(days=offset)
        share = shares.get(day)
        day_inputs = inputs_by_day.get(day, [])
        day_costs = [result.source_costs[item.source_id] for item in day_inputs]
        # Inputs are already bounded by cutoff. An empty day contributes zero;
        # absence (including future dates) is not a failed or unreadable record.
        known_cost = not source["issues"] and all(
            cost.value is not None and not cost.issues for cost in day_costs
        )
        charge = charge_shares.get(day)
        manual = charge.subsidy + charge.extra_cost if charge else Fraction(0)
        cost = (
            sum((item.value for item in day_costs), Fraction(0)) + manual
            if known_cost and not charges.issues
            else None
        )
        allocated_value = (share.value if share else Fraction(0)) if not allocation.issues else None
        if deferred:
            allocated_value = None
        value = allocated_value
        internal_costs = internal_by_day.get(day, ())
        internal = (
            sum((item.value for item in internal_costs), Fraction(0))
            if not source["issues"]
            and all(item.value is not None and not item.issues for item in internal_costs)
            else None
        )
        if (
            not zero_revenue
            and _decimal(report.checked_quantity) is None
            and quote
            and quote.pricing_method != PricingMethod.MONTHLY
        ):
            reference = automatic_quantity(
                [item for item in source["inputs"] if item.day == day], quote.pricing_method
            )
            day_value = weekly_value(
                pricing_method=quote.pricing_method,
                formula_unit_price=metrics["formula_price"].value,
                automatic_quantity=reference.value,
            )
            value = day_value.value if not source["issues"] and not reference.issues else None
        daily.append(
            {
                "day": day.isoformat(),
                "value": amount_text(value),
                "cost": amount_text(cost),
                "profit": amount_text(value - cost)
                if value is not None and cost is not None
                else None,
                "value_exact": _exact(value),
                "operating_allocated_value_exact": _exact(allocated_value),
                "internal_cost_exact": _exact(internal),
                "cost_exact": _exact(cost),
                "profit_exact": _exact(value - cost)
                if value is not None and cost is not None
                else None,
                "allocation_basis": "按周核对产值及人工费用按公司工作日均摊，非实际逐日产值",
            }
        )
        if monthly_pricing:
            from .monthly_pricing import daily_pricing_evidence

            daily[-1]["monthly_pricing"] = daily_pricing_evidence(
                day_inputs,
                result.source_costs,
                people_by_fact,
                manual,
                source_issues=source["issues"],
                charge_issues=charges.issues,
            )
    details = {
        key: {
            "value": amount_text(metric.value),
            "exact": _exact(metric.value),
            "issues": list(dict.fromkeys(metric.issues)),
            "complete": (
                metric.value is not None or key == "margin" and metrics["value"].value == 0
            )
            and not metric.issues,
        }
        for key, metric in metrics.items()
    }
    blocking = list(
        dict.fromkeys(issue for key in ("value", "cost", "profit") for issue in metrics[key].issues)
    )
    if metrics["value"].value is None:
        blocking.extend(issue for issue in source["price_issues"] if issue not in blocking)
    warnings = [issue for issue in all_issues if issue not in blocking]
    details["warnings"] = {"issues": warnings}
    details["allocation"] = {"issues": list(dict.fromkeys(allocation.issues + charges.issues))}
    project = report.project
    details["lookups"] = {
        "project_id": project.pk,
        "project_name": project.project_name,
        "main_project_id": project.parent_id or project.pk,
        "main_project_name": project.parent.project_name
        if project.parent_id
        else project.project_name,
        "pm_id": project.pm_id,
        "mentor_pm_id": project.mentor_pm_id,
        "pricing_method": "试标"
        if trial_only
        else "待补报价"
        if deferred
        else "未报价，仅计成本"
        if cost_only
        else quote.pricing_method
        if quote
        else None,
        "unit_price": str(quote.unit_price)
        if not trial_only and quote and quote.unit_price is not None
        else None,
        "first_submission_month": str(source["first_month"]) if source["first_month"] else None,
    }
    payload = {
        "calculation_status": "SUCCEEDED",
        "computed_at": timezone.now().isoformat(),
        "input_version": report.desired_version,
        "baseline_version": BASELINE,
        "automatic_quantity": amount_text(metrics["automatic_quantity"].value),
        "output_value": amount_text(metrics["value"].value),
        "total_cost": amount_text(metrics["cost"].value),
        "profit": amount_text(metrics["profit"].value),
        "profit_margin": amount_text(metrics["margin"].value),
        "issues": blocking,
        "warnings": warnings,
        "quantity_unit": "小时"
        if trial_only or cost_only
        else {
            PricingMethod.PIECEWORK: "件",
            PricingMethod.MONTHLY: "人月",
            PricingMethod.HOURLY: "小时",
            PricingMethod.DAILY: "小时",
        }.get(quote.pricing_method if quote else None),
        "reference_unit": "小时"
        if trial_only or cost_only
        else {
            PricingMethod.PIECEWORK: "件",
            PricingMethod.MONTHLY: "小时",
            PricingMethod.HOURLY: "小时",
            PricingMethod.DAILY: "小时",
        }.get(quote.pricing_method if quote else None),
        "details": details,
        "daily": daily,
        "source_snapshot": source["snapshot"],
        "input_fingerprint": _hash(source["snapshot"]),
        "value_complete": details["value"]["complete"],
        "cost_complete": details["cost"]["complete"],
        "profit_complete": details["value"]["complete"] and details["cost"]["complete"],
    }
    return payload, result, metrics, charges
