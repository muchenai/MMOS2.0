"""Read-only project metrics; output and attendance retain separate permissions."""

from calendar import monthrange
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from ..attendance_access import VIEW, allowed, authorization
from ..attendance_queries import month_date
from ..models import (
    EffectiveMonthlyAttendance,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from .access import project_for_actor
from .output_access import output_project_allowed, output_sync_allowed
from .output_person_types import classify_output_person, source_field_value
from .output_queries import summarize_output_rows
from .output_trial_scope import trial_output_filter


def metric(value=None, reason=""):
    return {"value": str(value) if value is not None else None, "reason": reason}


def complete_sum(rows, field, *, empty_zero=False):
    if not rows:
        return metric(0) if empty_zero else metric(reason="NO_DATA")
    if any(getattr(row, field) is None for row in rows):
        return metric(reason="MISSING_FIELD")
    return metric(sum((getattr(row, field) for row in rows), Decimal(0)))


def person_classification(row):
    person = getattr(row, "person", None) if getattr(row, "person_id", None) else None
    return classify_output_person(row, person.person_type if person else None)


def person_identity(row):
    for field in ("person_id", "employee_no", "person_key"):
        value = getattr(row, field, None)
        if value:
            return field, value
    return "unidentified_row", row.pk


def summarize_metrics(rows):
    details = [row for row in rows if row.record_kind == "DETAIL"]
    groups = {"internal": [], "external": [], "unknown": []}
    for row in details:
        groups[person_classification(row).kind].append(row)
    internal, external = groups["internal"], groups["external"]
    warnings = []
    unknown = bool(groups["unknown"])
    if unknown:
        warnings.append("UNKNOWN_PERSON_TYPE")
    metrics = {}
    for name, group in (("internal", internal), ("external", external)):
        for suffix, field in (("output", "output_quantity"), ("hours", "attendance_hours")):
            metrics[f"{name}_{suffix}"] = {
                **complete_sum(group, field, empty_zero=bool(details)),
                "partial": unknown,
            }
    summary = summarize_output_rows(0, rows, include_completeness=True)
    total = summary["totals"].get("output_quantity")
    reason = summary.get("error_code") or (
        "MISSING_FIELD" if "output_quantity" in summary["incomplete_metrics"] else ""
    )
    metrics["total_output"] = metric(
        total if not reason else None, reason or ("NO_DATA" if total is None else "")
    )
    detail_total = complete_sum(details, "output_quantity")
    hours = complete_sum(details, "attendance_hours")
    if (
        total is not None
        and detail_total["value"] is not None
        and Decimal(total) != Decimal(detail_total["value"])
    ):
        warnings.append("SUMMARY_MISMATCH")
    efficiency = metric(reason="NO_DATA")
    if details:
        if detail_total["value"] is None or hours["value"] is None:
            efficiency = metric(reason="MISSING_FIELD")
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
        "detail_count": len(details),
        "summary_count": len(rows) - len(details),
        "unknown_type_rows": len(groups["unknown"]),
        "unknown_type_people": len({person_identity(row) for row in groups["unknown"]}),
    }


def metric_period(month, confirmation_status):
    if len(confirmation_status) > 64:
        raise HttpError(422, "确认状态过长")
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    start = month_date(month or today.strftime("%Y-%m"))
    return start, start.replace(day=monthrange(start.year, start.month)[1])


def metric_rows(project, source, start, end):
    return (
        ProjectOutputFact.objects.filter(
            trial_output_filter(),
            project=project,
            logical_source_id=source,
            work_date__range=(start, end),
        )
        .select_related("person")
        .only(
            "record_kind",
            "person_type",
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
    actor, project_id, *, month="", confirmation_status="", offset=0, limit=20
):
    project = project_for_actor(actor, project_id)
    if not output_project_allowed(actor, project):
        raise PermissionDenied
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    start, end = metric_period(month, confirmation_status)
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    rows = metric_rows(project, config.logical_source_id if config else "", start, end)
    if confirmation_status:
        rows = rows.filter(confirmation_status=confirmation_status)
    items, count = [], 0
    for row in (
        rows.filter(record_kind="DETAIL").order_by("work_date", "pk").iterator(chunk_size=1000)
    ):
        classification = person_classification(row)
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


def project_metrics(actor, project_id, *, month="", confirmation_status=""):
    project = project_for_actor(actor, project_id)
    start, end = metric_period(month, confirmation_status)
    result = dict(
        project_id=project.pk,
        month=start.strftime("%Y-%m"),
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
        facts = list(rows)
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
            **summarize_metrics(facts),
            source_status=config.source_status if config else "UNCONFIGURED",
            logical_source_id=source,
            confirmation_statuses=statuses,
            last_sync_status=latest.status if latest else "NOT_SYNCED",
            last_sync_at=latest.finished_at or latest.requested_at if latest else None,
            last_success_at=success.finished_at if success else None,
            error_count=latest.error_count if latest else 0,
            coverage_from=min((row.work_date for row in facts), default=None),
            coverage_to=max((row.work_date for row in facts), default=None),
            can_sync=output_sync_allowed(actor, project),
            active_job=active,
        )
    try:
        _, scopes, person = authorization(actor)
        can_attend = allowed(project, scopes, person, VIEW)
    except PermissionDenied:
        can_attend = False
    if can_attend:
        rows = list(EffectiveMonthlyAttendance.objects.filter(project=project, month=start))
        days = [row.values.get("attendance_days") for row in rows]
        result["attendance"] = dict(
            row_count=len(rows),
            people_count=len({row.person_key for row in rows}),
            total_days=metric(sum((Decimal(str(day)) for day in days), Decimal(0)))
            if days and all(day not in (None, "") for day in days)
            else metric(reason="MISSING_FIELD" if days else "NO_DATA"),
            latest_effective_at=max((row.effective_at for row in rows), default=None),
        )
    return result
