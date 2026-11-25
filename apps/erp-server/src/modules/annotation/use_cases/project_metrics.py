"""Read-only project metrics; output and attendance retain separate permissions."""

from calendar import monthrange
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from ..attendance_access import VIEW, allowed, authorization
from ..attendance_queries import month_date
from ..models import (
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from .access import project_for_actor
from .metric_output_people import filter_metric_people, metric_person
from .output_access import output_project_allowed, output_sync_allowed
from .output_effective_quantity import apply_effective_quantities
from .output_person_types import source_field_value
from .output_trial_scope import trial_output_filter
from .project_metric_attendance import (
    legacy_metric_attendance,
    modern_metric_attendance,
    summarize_attendance,
)
from .project_metric_numbers import (
    contributing_rows,
    fact_issues,
    issue_summary,
    rejected_number_issues,
    sum_metric,
)


def metric(value=None, reason=""):
    return {"value": str(value) if value is not None else None, "reason": reason}


def person_identity(row):
    for field in ("person_id", "employee_no", "person_key"):
        value = getattr(row, field, None)
        if value:
            return field, value
    return "unidentified_row", row.pk


def exclude_rejected_facts(rows, rejected_issues):
    rejected_keys = {item["_record_key"] for item in rejected_issues if "_record_key" in item}
    rejected_ids = {pk for item in rejected_issues for pk in item.get("_fact_ids", [])}
    return [
        row
        for row in rows
        if getattr(row, "source_record_key", None) not in rejected_keys
        and row.pk not in rejected_ids
    ]


def summarize_metrics(rows, *, quantity_basis="OUTPUT", rejected_issues=(), person_scope="all"):
    quantity = "effective_quantity" if quantity_basis == "EFFECTIVE" else "output_quantity"
    rows = apply_effective_quantities(
        filter_metric_people(exclude_rejected_facts(rows, rejected_issues), person_scope)
    )
    if person_scope != "all":
        rejected_issues = ()
    details = [row for row in rows if row.record_kind == "DETAIL"]
    groups = {"internal": [], "external": [], "unknown": []}
    for row in details:
        groups[metric_person(row).kind].append(row)
    unknown = bool(groups["unknown"])
    issues = fact_issues(rows, quantity) + list(rejected_issues)
    metrics = {}
    for name in ("internal", "external") if person_scope == "all" else (person_scope,):
        for suffix, field in (("output", quantity), ("hours", "attendance_hours")):
            value = sum_metric(groups[name], field, empty_zero=bool(details))
            value["partial"] |= unknown or bool(rejected_issues)
            metrics[f"{name}_{suffix}"] = value
    contributing, summary = contributing_rows(rows)
    total = sum_metric(contributing, quantity)
    if summary.get("error_code"):
        total = metric(reason=summary["error_code"])
    total["partial"] = total.get("partial", False) or bool(rejected_issues)
    metrics["total_output"] = total
    detail_total = sum_metric(details, quantity)
    hours = sum_metric(details, "attendance_hours")
    warnings = ["UNKNOWN_PERSON_TYPE"] if unknown else []
    if (
        total["value"] is not None
        and detail_total["value"] is not None
        and not total.get("partial")
        and not detail_total["partial"]
        and Decimal(total["value"]) != Decimal(detail_total["value"])
    ):
        warnings.append("SUMMARY_MISMATCH")
    efficiency = metric(reason="NO_DATA")
    if details:
        if detail_total["partial"] or hours["partial"] or rejected_issues:
            efficiency = metric(reason="INCOMPLETE_EFFICIENCY")
        elif detail_total["reason"] == "MIXED_UNITS":
            efficiency = metric(reason="MIXED_UNITS")
        elif len({row.work_type for row in details}) != 1:
            efficiency = metric(reason="MIXED_WORK_TYPES")
        elif not details[0].work_type.strip():
            efficiency = metric(reason="WORK_TYPE_MISSING")
        elif Decimal(hours["value"]) <= 0:
            efficiency = metric(reason="ZERO_HOURS")
        else:
            with localcontext() as context:
                context.prec = 60
                efficiency = metric(
                    (Decimal(detail_total["value"]) / Decimal(hours["value"])).quantize(
                        Decimal("0.000001")
                    )
                )
    metrics["efficiency"] = efficiency
    return {
        "metrics": metrics,
        "warnings": warnings,
        "basis": summary["basis"],
        "quantity_basis": quantity_basis,
        "detail_count": len(details),
        "people_count": len({person_identity(row) for row in details}),
        "summary_count": len(rows) - len(details),
        "unknown_type_rows": len(groups["unknown"]),
        "unknown_type_people": len({person_identity(row) for row in groups["unknown"]}),
        "data_issue_count": len(issues),
        "data_issue_summary": issue_summary(issues),
    }


def metric_period(
    month="",
    confirmation_status="",
    *,
    attendance_month="",
    date_from=None,
    date_to=None,
):
    if len(confirmation_status) > 64:
        raise HttpError(422, "确认状态过长")
    if (date_from is None) != (date_to is None):
        raise HttpError(422, "产出日期必须同时填写开始和结束日期")
    if date_from and date_to and date_from > date_to:
        raise HttpError(422, "产出日期的开始日期不能晚于结束日期")
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    if date_from is not None:
        output_start, output_end = date_from, date_to
    elif month:
        output_start = month_date(month)
        output_end = output_start.replace(day=monthrange(output_start.year, output_start.month)[1])
    else:
        output_start = output_end = None
    attendance_start = month_date(attendance_month or month or today.strftime("%Y-%m"))
    return output_start, output_end, attendance_start


def metric_rows(project, source, start, end):
    filters = {"project": project, "logical_source_id": source}
    if start is not None:
        filters["work_date__gte"] = start
    if end is not None:
        filters["work_date__lte"] = end
    return (
        ProjectOutputFact.objects.filter(
            trial_output_filter(),
            **filters,
        )
        .select_related("person")
        .only(
            "record_kind",
            "project_id",
            "source_record_key",
            "person_type",
            "person_type_snapshot",
            "output_quantity",
            "attendance_hours",
            "effective_quantity",
            "work_date",
            "work_type",
            "subproject_identifier",
            "person_id",
            "person_key",
            "employee_no",
            "person_name",
            "normalized_fields",
            "raw_fields",
            "missing_columns",
            "person__person_type",
            "person__name",
        )
        if source
        else ProjectOutputFact.objects.none()
    )


def project_person_type_issues(
    actor,
    project_id,
    *,
    month="",
    attendance_month="",
    date_from=None,
    date_to=None,
    confirmation_status="",
    offset=0,
    limit=20,
):
    project = project_for_actor(actor, project_id)
    if not output_project_allowed(actor, project):
        raise PermissionDenied
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    start, end, _ = metric_period(
        month,
        confirmation_status,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
    )
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    rows = metric_rows(project, config.logical_source_id if config else "", start, end)
    if confirmation_status:
        rows = rows.filter(confirmation_status=confirmation_status)
    items, count = [], 0
    for row in (
        rows.filter(record_kind="DETAIL").order_by("work_date", "pk").iterator(chunk_size=1000)
    ):
        classification = metric_person(row)
        if classification.kind != "unknown":
            continue
        if offset <= count < offset + limit:
            external_type = source_field_value(row, "外部人员类型")
            items.append(
                {
                    "id": row.pk,
                    "work_date": row.work_date,
                    "employee_no": row.employee_no,
                    "person_name": row.person.name if row.person_id else row.person_name,
                    "source_person_type": row.person_type,
                    "source_external_type": external_type if isinstance(external_type, str) else "",
                    "master_person_type": row.person.person_type if row.person_id else "",
                    "work_type": row.work_type,
                    "reason": classification.reason,
                }
            )
        count += 1
    return {"count": count, "items": items}


def project_metric_data_issues(
    actor,
    project_id,
    *,
    month="",
    attendance_month="",
    date_from=None,
    date_to=None,
    confirmation_status="",
    offset=0,
    limit=20,
    person_scope="all",
):
    project = project_for_actor(actor, project_id)
    if not output_project_allowed(actor, project):
        raise PermissionDenied
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    start, end, _ = metric_period(
        month,
        confirmation_status,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
    )
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    source = config.logical_source_id if config else ""
    rows = metric_rows(project, source, start, end)
    if confirmation_status:
        rows = rows.filter(confirmation_status=confirmation_status)
    rejected = rejected_number_issues(project, source, start, end, confirmation_status)
    facts = apply_effective_quantities(
        filter_metric_people(exclude_rejected_facts(rows, rejected), person_scope)
    )
    quantity = (
        "effective_quantity"
        if config and config.quantity_basis == "EFFECTIVE"
        else "output_quantity"
    )
    issues = fact_issues(facts, quantity)
    if person_scope == "all":
        issues += rejected
    issues.sort(key=lambda item: (item["work_date"], item["key"]))
    return {"count": len(issues), "items": issues[offset : offset + limit]}


def project_metrics(
    actor,
    project_id,
    *,
    month="",
    attendance_month="",
    date_from=None,
    date_to=None,
    confirmation_status="",
    person_scope="all",
):
    project = project_for_actor(actor, project_id)
    start, end, attendance_start = metric_period(
        month,
        confirmation_status,
        attendance_month=attendance_month,
        date_from=date_from,
        date_to=date_to,
    )
    result = dict(
        project_id=project.pk,
        month=attendance_start.strftime("%Y-%m"),
        date_from=start,
        date_to=end,
        output=None,
        attendance=None,
    )
    if output_project_allowed(actor, project):
        config = ProjectOutputConfiguration.objects.filter(project=project).first()
        source = config.logical_source_id if config else ""
        rows = metric_rows(project, source, start, end)
        statuses = list(
            rows.exclude(confirmation_status="")
            .order_by("confirmation_status")
            .values_list("confirmation_status", flat=True)
            .distinct()
        )
        if confirmation_status:
            rows = rows.filter(confirmation_status=confirmation_status)
        rejected = rejected_number_issues(project, source, start, end, confirmation_status)
        facts = filter_metric_people(exclude_rejected_facts(rows, rejected), person_scope)
        jobs = (
            ProjectOutputSyncJob.objects.filter(project=project, logical_source_id=source)
            if source
            else ProjectOutputSyncJob.objects.none()
        )
        latest = jobs.order_by("-requested_at", "-pk").first()
        success = (
            jobs.filter(status__in=["SUCCEEDED", "PARTIAL"]).order_by("-finished_at", "-pk").first()
        )
        active = ProjectOutputSyncJob.objects.filter(
            project=project, status__in=["QUEUED", "PENDING_APPROVAL", "RUNNING"]
        ).exists()
        result["output"] = dict(
            **summarize_metrics(
                facts,
                quantity_basis=config.quantity_basis if config else "OUTPUT",
                rejected_issues=rejected,
                person_scope=person_scope,
            ),
            source_status=config.source_status if config else "UNCONFIGURED",
            logical_source_id=source,
            confirmation_statuses=statuses,
            last_sync_status=latest.status if latest else "NOT_SYNCED",
            last_sync_at=latest.finished_at or latest.requested_at if latest else None,
            last_success_at=success.finished_at if success else None,
            error_count=latest.error_count if latest and person_scope == "all" else 0,
            coverage_from=min((row.work_date for row in facts), default=None),
            coverage_to=max((row.work_date for row in facts), default=None),
            can_sync=output_sync_allowed(actor, project),
            active_job=active,
        )
    modern = getattr(settings, "ATTENDANCE_MONTH_ENABLED", False)
    try:
        if modern:
            attendance = modern_metric_attendance(actor, project.pk, attendance_start, person_scope)
        else:
            _, scopes, person = authorization(actor)
            if not allowed(project, scopes, person, VIEW):
                return result
            attendance = legacy_metric_attendance(project.pk, attendance_start, person_scope)
        result["attendance"] = summarize_attendance(attendance, modern=modern)
    except PermissionDenied:
        pass
    return result
