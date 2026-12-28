"""Project-detail numbers: observed blanks are zero, absent columns are not."""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.db.models import Q

from ..models import ProjectOutputError, ProjectOutputFact, ProjectOutputSyncJob
from .metric_output_people import quantity_unit
from .output_normalization import NUMBERS, RowError, display_text, work_date
from .output_person_types import source_field_value
from .output_queries import summarize_output_rows
from .output_trial_scope import is_trial_project, is_trial_work
from .output_type_rejections import (
    in_range,
    rejected_fact_days,
    rejected_type_issues,
)

COLUMNS = {
    "output_quantity": "产出量",
    "effective_quantity": "有效产出量",
    "attendance_hours": "出勤工时",
}


def parse_number(value):
    if value is None or isinstance(value, str) and not value.strip():
        return Decimal(0), ""
    try:
        if isinstance(value, bool):
            raise InvalidOperation
        number = Decimal(str(value))
        if (
            not number.is_finite()
            or abs(number) >= Decimal("1e18")
            or number.as_tuple().exponent < -6
        ):
            raise InvalidOperation
        return number, ""
    except (InvalidOperation, ValueError, TypeError):
        return None, "INVALID_NUMBER"


def number(row, field):
    column = COLUMNS[field]
    if column in getattr(row, "missing_columns", []):
        return None, "MISSING_COLUMN"
    if field == "effective_quantity" and hasattr(row, "_effective_quantity_basis"):
        return parse_number(row.effective_quantity)
    normalized, raw = getattr(row, "normalized_fields", {}), getattr(row, "raw_fields", {})
    if column in normalized or column in raw:
        return parse_number(source_field_value(row, column))
    value = getattr(row, field, None)
    if value is None and (hasattr(row, "normalized_fields") or hasattr(row, "raw_fields")):
        return None, "MISSING_COLUMN"
    return parse_number(value)


def sum_metric(rows, field, *, empty_zero=False):
    if not rows:
        return {
            "value": "0" if empty_zero else None,
            "reason": "" if empty_zero else "NO_DATA",
            "partial": False,
        }
    if field != "attendance_hours":
        units = {quantity_unit(row) for row in rows}
        if None in units or len(units) > 1:
            return {"value": None, "reason": "MIXED_UNITS", "partial": False}
    values = [number(row, field) for row in rows]
    known = [value for value, reason in values if not reason]
    issues = [reason for _, reason in values if reason]
    return {
        "value": str(sum(known, Decimal(0))) if known else None,
        "reason": "" if known else issues[0],
        "partial": bool(issues),
    }


def contributing_rows(rows):
    # Reuse summary coverage rules without adding unrelated numeric fields.
    scopes = [
        SimpleNamespace(
            pk=r.pk,
            record_kind=r.record_kind,
            work_date=r.work_date,
            work_type=r.work_type,
            subproject_identifier=r.subproject_identifier,
            output_quantity=None,
            effective_quantity=None,
            attendance_hours=None,
        )
        for r in rows
    ]
    summary = summarize_output_rows(0, scopes, include_fact_ids=True)
    ids = set(summary.get("contributing_fact_ids", []))
    return [r for r in rows if r.pk in ids], summary


def fact_issues(rows, quantity_field):
    contributing, _ = contributing_rows(rows)
    selected = {row.pk for row in contributing}
    result = []
    for row in rows:
        fields = (
            [quantity_field, "attendance_hours"]
            if row.record_kind == "DETAIL"
            else [quantity_field]
            if row.pk in selected
            else []
        )
        for field in fields:
            _, reason = number(row, field)
            if not reason:
                continue
            person = getattr(row, "person", None) if getattr(row, "person_id", None) else None
            raw_value = source_field_value(row, COLUMNS[field])
            result.append(
                {
                    "key": f"fact:{row.pk}:{field}",
                    "work_date": row.work_date,
                    "employee_no": getattr(row, "employee_no", ""),
                    "person_name": person.name if person else getattr(row, "person_name", ""),
                    "column": COLUMNS[field],
                    "reason": reason,
                    "source_value": display_text(raw_value, 120),
                    "job_id": None,
                }
            )
    return result


def issue_summary(issues):
    counts = Counter((item["column"], item["reason"]) for item in issues)
    return [
        {"column": column, "reason": reason, "count": count}
        for (column, reason), count in sorted(counts.items())
    ]


def rejected_number_issues(project, source, start, end, confirmation=""):
    """Keep latest rejected rows until a newer valid observation or verified deletion."""
    if not source:
        return []
    trial_only = is_trial_project(project)
    facts = list(
        ProjectOutputFact.objects.filter(project=project, logical_source_id=source)
        .select_related("last_job")
        .only(
            "project_id",
            "logical_source_id",
            "source_record_key",
            "business_key",
            "work_date",
            "confirmation_status",
            "work_type",
            "last_job_id",
            "last_job__requested_at",
        )
    )
    error_scope = Q()
    if start is not None:
        error_scope &= Q(job__date_to__gte=start)
    if end is not None:
        error_scope &= Q(job__date_from__lte=end)
    # Without date bounds every error is in scope. Q() | other would keep only other.
    if error_scope:
        relevant_keys = {
            key
            for fact in facts
            if in_range(fact.work_date, start, end)
            and (not confirmation or fact.confirmation_status == confirmation)
            and (not trial_only or is_trial_work(fact.work_type))
            for key in (fact.source_record_key, fact.business_key)
            if key
        }
        error_scope |= Q(source_record_key__in=relevant_keys)
    errors = (
        ProjectOutputError.objects.filter(
            error_scope,
            job__project=project,
            job__logical_source_id=source,
            job__status__in=["SUCCEEDED", "PARTIAL", "FAILED"],
        )
        .select_related("job")
        .order_by("-job__requested_at", "-job_id", "-pk")
    )
    by_key = defaultdict(list)
    for fact in facts:
        for key in {fact.source_record_key, fact.business_key}:
            if key:
                by_key[key].append(fact)
    errors = list(errors)
    jobs = ProjectOutputSyncJob.objects.filter(
        project=project,
        logical_source_id=source,
        status="SUCCEEDED",
        deletion_status="VERIFIED",
    )
    if start is not None:
        jobs = jobs.filter(date_to__gte=start)
    if end is not None:
        jobs = jobs.filter(date_from__lte=end)
    issues = rejected_type_issues(
        errors,
        facts,
        start,
        end,
        confirmation=confirmation,
        trial_only=trial_only,
        jobs=list(
            jobs.only(
                "project_id",
                "logical_source_id",
                "status",
                "deletion_status",
                "date_from",
                "date_to",
                "requested_at",
            )
        ),
    )
    seen = set()
    for error in errors:
        key = error.source_record_key or f"job:{error.job_id}:row:{error.row_index}"
        if key in seen:
            continue
        seen.add(key)
        if error.code != "invalid_number":
            continue
        raw = error.raw_fields
        try:
            day = work_date(
                raw.get("日期"),
                source_kind=error.job.frozen_source.get("locator", {}).get("kind", ""),
            )
        except RowError:
            day = None
        matches = by_key.get(key, ())
        scoped = rejected_fact_days(
            error, matches, day, start, end, confirmation=confirmation, trial_only=trial_only
        )
        if not scoped:
            continue
        employee_no = display_text(raw.get("工号"), 64)
        person_name = display_text(raw.get("姓名"), 128)
        for column in NUMBERS:
            if column not in raw or not parse_number(raw[column])[1]:
                continue
            for issue_day, ids in scoped.items():
                issues.append(
                    {
                        "key": f"error:{error.pk}:{column}",
                        "work_date": issue_day,
                        "employee_no": employee_no,
                        "person_name": person_name,
                        "column": column,
                        "reason": "REJECTED_NUMBER",
                        "error_code": error.code,
                        "source_value": display_text(raw[column], 120),
                        "job_id": error.job_id,
                        "_fact_ids": ids,
                    }
                )
    return issues
