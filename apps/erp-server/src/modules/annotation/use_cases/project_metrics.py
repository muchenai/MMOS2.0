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


def summarize_metrics(rows):
    details = [row for row in rows if row.record_kind == "DETAIL"]
    internal = [row for row in details if row.person_type in {"内部", "INTERNAL"}]
    external = [row for row in details if row.person_type in {"外部", "EXTERNAL"}]
    warnings = []
    unknown = len(details) != len(internal) + len(external)
    if unknown:
        warnings.append("UNKNOWN_PERSON_TYPE")
    metrics = {}
    for name, group in (("internal", internal), ("external", external)):
        for suffix, field in (("output", "output_quantity"), ("hours", "attendance_hours")):
            metrics[f"{name}_{suffix}"] = (
                metric(reason="UNKNOWN_PERSON_TYPE")
                if unknown
                else complete_sum(group, field, empty_zero=bool(details))
            )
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
    }


def project_metrics(actor, project_id, *, month="", confirmation_status=""):
    project = project_for_actor(actor, project_id)
    if len(confirmation_status) > 64:
        raise HttpError(422, "确认状态过长")
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    start = month_date(month or today.strftime("%Y-%m"))
    end = start.replace(day=monthrange(start.year, start.month)[1])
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
        rows = (
            ProjectOutputFact.objects.filter(
                trial_output_filter(),
                project=project,
                logical_source_id=source,
                work_date__range=(start, end),
            )
            if source
            else ProjectOutputFact.objects.none()
        )
        statuses = list(
            rows.exclude(confirmation_status="")
            .order_by("confirmation_status")
            .values_list("confirmation_status", flat=True)
            .distinct()
        )
        if confirmation_status:
            rows = rows.filter(confirmation_status=confirmation_status)
        facts = list(
            rows.only(
                "record_kind",
                "person_type",
                "output_quantity",
                "attendance_hours",
                "effective_quantity",
                "work_date",
                "work_type",
                "subproject_identifier",
            )
        )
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
