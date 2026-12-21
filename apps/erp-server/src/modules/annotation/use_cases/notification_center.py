"""Authorized union of durable historical notices and current incident generations."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import BooleanField, Case, CharField, Exists, F, OuterRef, Q, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.services import authorization_read_scope

from ..models import (
    ProjectNotification,
    ProjectNotificationRead,
    ProjectOutputNotice,
    ReminderIncident,
    ReminderRead,
)
from .output_access import output_project_allowed
from .output_diagnostics import job_error_message
from .output_notifications import output_notice_rows
from .output_requests import fresh_actor
from .personnel_notices import format_schedule_notice_titles, visible_personnel_schedule_notices
from .project_notifications import _notifications
from .reminders import _visible

CATEGORIES = {"output_sync": "output", "runtime": "system"}


def _other_sources(actor, *, unread_only=False):
    from modules.audit.services import operation_notifications
    from modules.hr.services import training_reminder_notifications
    from modules.payroll.services import (
        payroll_attendance_notifications,
        payroll_social_security_notifications,
        payroll_subsidy_notifications,
    )

    try:
        projects = _notifications(actor)
    except PermissionDenied:
        projects = ProjectNotification.objects.none().annotate(is_read=Value(False))
    schedules = visible_personnel_schedule_notices(actor, unread_only=unread_only).annotate(
        is_read=Case(When(read_at__isnull=False, then=Value(True)), default=Value(False))
    )
    payroll_notices = payroll_attendance_notifications(actor, unread_only=unread_only).annotate(
        is_read=Case(When(read_at__isnull=False, then=Value(True)), default=Value(False))
    )
    payroll_subsidy_notices = payroll_subsidy_notifications(
        actor, unread_only=unread_only
    ).annotate(is_read=Case(When(read_at__isnull=False, then=Value(True)), default=Value(False)))
    payroll_social_notices = payroll_social_security_notifications(
        actor, unread_only=unread_only
    ).annotate(is_read=Case(When(read_at__isnull=False, then=Value(True)), default=Value(False)))
    return {
        "delegated": operation_notifications(actor),
        "project": projects,
        "schedule": schedules,
        "training": training_reminder_notifications(actor),
        "payroll": payroll_notices,
        "payroll_subsidy": payroll_subsidy_notices,
        "payroll_social_security": payroll_social_notices,
    }


def _sources(actor, *, unread_only=False):
    actor, outputs, output_auth = output_notice_rows(actor)
    actor, incidents, costs = _visible(actor, output_auth=output_auth)
    # A read of the current job after the occurrence preserves legacy state. A
    # read of an earlier job (or earlier generation) cannot acknowledge a recurrence.
    legacy_read = outputs.filter(
        job_id=OuterRef("source_job_id"), read_at__gte=OuterRef("last_occurred_at")
    )
    incidents = incidents.annotate(legacy_read=Exists(legacy_read)).annotate(
        is_read=Case(
            When(
                Q(is_read=True) | Q(legacy_read=True) | Q(resolved_at__isnull=False),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        )
    )
    # Suppress only notices covered by an incident this user can actually read.
    # In particular REVIEW recipients without VIEW keep their historical notices.
    covering = incidents.filter(
        kind="output_sync",
        project_id=OuterRef("job__project_id"),
        source_job__logical_source_id=OuterRef("job__logical_source_id"),
        last_occurred_at__gte=Coalesce(OuterRef("job__finished_at"), OuterRef("job__requested_at")),
    )
    outputs = outputs.annotate(
        covered=Exists(covering),
        is_read=Case(
            When(read_at__isnull=False, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )
    return (
        actor,
        {
            **_other_sources(actor, unread_only=unread_only),
            "output": outputs.filter(covered=False),
            "reminder": incidents,
        },
        outputs,
        costs,
        output_auth,
    )


def _unread(sources):
    unread_ids = [
        (rows.filter(resolved_at__isnull=True) if source == "reminder" else rows)
        .filter(is_read=False)
        .order_by()
        .values("pk")
        for source, rows in sources.items()
    ]
    return unread_ids[0].union(*unread_ids[1:], all=True).count()


@authorization_read_scope
def notification_center_unread_count(actor):
    actor = fresh_actor(actor)
    # Either an unread historical output or an open incident requires the full
    # visibility and de-duplication rules. An empty pair cannot contribute.
    outputs = ProjectOutputNotice.objects.filter(recipient=actor, read_at__isnull=True).values("pk")
    incidents = ReminderIncident.objects.filter(resolved_at__isnull=True).values("pk")
    if outputs.order_by().union(incidents.order_by(), all=True).exists():
        _, sources, _, _, _ = _sources(actor, unread_only=True)
    else:
        sources = _other_sources(actor, unread_only=True)
    return {"unread_count": _unread(sources)}


def _filter(source, rows, status, category):
    if category != "all":
        if source != "reminder":
            mapped_cat = (
                "operating"
                if source in {"payroll", "payroll_subsidy", "payroll_social_security"}
                else ("project" if source in {"schedule", "training"} else source)
            )
            if mapped_cat != category:
                return rows.none()
        elif category == "output":
            rows = rows.filter(kind="output_sync")
        elif category == "system":
            rows = rows.filter(kind="runtime")
        elif category == "operating":
            rows = rows.filter(kind__in=["weekly_calculation", "position_cost"])
        else:
            return rows.none()
    if status in {"open", "resolved"}:
        if source == "training":
            return rows.filter(closed_at__isnull=status == "open")
        if source != "reminder":
            return rows.none()
        rows = rows.filter(resolved_at__isnull=status == "open")
    elif status == "unread":
        rows = rows.filter(is_read=False)
        if source == "reminder":
            rows = rows.filter(resolved_at__isnull=True)
    return rows


def _item(source, row, actor, costs, output_auth, *, schedule_titles=None):
    if source == "training":
        category, project = "project", row.project
        title, reason, kind = (
            "项目培训待评定",
            f"评定截止日 {row.deadline_on} 18:00",
            "project_training",
        )
        first = last = row.created_at
        resolved, severity = row.closed_at, "info"
        target = f"/todos/{row.task_id}"
    elif source == "reminder":
        category = CATEGORIES.get(row.kind, "operating")
        target = ""
        if row.kind == "output_sync":
            target = (
                f"/outputs/jobs/{row.source_job_id}"
                if row.source_job_id
                else f"/outputs/projects/{row.project_id}"
                if row.project_id
                else ""
            )
        elif row.kind in {"weekly_calculation", "position_cost"}:
            can_manage = costs["allowed"] and (
                costs["company_id"] is None or row.evidence.get("company_id") == costs["company_id"]
            )
            target = (
                "/position-costs"
                if row.kind == "position_cost" and can_manage
                else (
                    f"/workbench/reports/{row.report_id}"
                    if row.report_id
                    else f"/workbench?tab=reports&project={row.project_id}"
                    if row.project_id
                    else "/workbench?tab=reports"
                )
            )
        project = row.project
        title, reason, kind = row.title, row.reason, row.kind
        if (
            row.kind == "output_sync"
            and row.source_job_id
            and row.source_job.status in {"FAILED", "PARTIAL"}
        ):
            reason = f"任务#{row.source_job_id} · {job_error_message(row.source_job)}"
        first, last, resolved = row.first_occurred_at, row.last_occurred_at, row.resolved_at
        severity = row.severity
    elif source == "delegated":
        category, project = "delegated", None
        title = row.operation.summary_text
        reason = f"共 {row.batch_count} 条" if row.batch_count > 1 else ""
        kind = "delegated_operation"
        first = last = row.created_at
        resolved, severity = None, "info"
        target = f"/todos?operation_batch={row.batch_key}"
    elif source == "schedule":
        category, project = "project", None
        title = (schedule_titles or {}).get(row.pk, row.title)
        kind, reason = row.event.action, ""
        target = row.target_url
        first = last = row.created_at
        resolved, severity = None, "info"
    elif source == "payroll":
        category, project = "operating", None
        title = row.title
        reason = row.reason
        kind = "payroll_attendance_push"
        target = row.target_url
        first = last = row.created_at
        resolved, severity = None, row.severity or "warning"
    elif source == "payroll_subsidy":
        category, project = "operating", None
        title = row.title
        reason = row.reason
        kind = "payroll_subsidy_push"
        target = row.target_url
        first = last = row.created_at
        resolved, severity = None, row.severity or "warning"
    elif source == "payroll_social_security":
        category, project = "operating", None
        title = row.title
        reason = row.reason
        kind = "payroll_social_security_push"
        target = row.target_url
        first = last = row.created_at
        resolved, severity = None, row.severity or "warning"
    elif source == "project":
        category, project = "project", row.project
        title = {
            "PAUSE": "项目暂停",
            "RESUME": "恢复执行",
            "QUOTE_READY": "报价完成，准备启动",
            "PROJECT_TRIAL_FAILED": "试标失败已完结",
        }.get(row.event, "项目动态")
        reason, kind = row.reason, row.event
        first = last = row.created_at
        resolved, severity = None, "info"
        target = f"/projects/{row.project_id}" if row.project_id else ""
    else:
        category, project = "output", row.job.project
        title, kind = "产出同步通知", "output_notice"
        # Do not expose arbitrary legacy JSON or raw external errors.
        reason = (
            f"任务#{row.job_id} · {row.job.date_from}至{row.job.date_to} · "
            f"{job_error_message(row.job)}"
        )
        first = last = row.created_at
        resolved, severity = None, "warning"
        target = (
            f"/outputs/jobs/{row.job_id}"
            if output_project_allowed(actor, project, authorization=output_auth)
            else ""
        )
    return dict(
        id=f"{source}:{row.pk}",
        kind=kind,
        category=category,
        title=title,
        reason=reason,
        project_id=project.pk if project else None,
        project_name=project.project_name if project else "",
        first_occurred_at=first,
        last_occurred_at=last,
        resolved_at=resolved,
        is_anomaly=source == "reminder",
        is_read=bool(row.is_read or (source == "reminder" and resolved is not None)),
        target_url=target,
        action_label="查看处理" if target else "",
        severity=severity,
    )


def notification_center_list(actor, *, status="all", category="all", offset=0, limit=20):
    if (
        status not in {"all", "open", "unread", "resolved"}
        or category not in {"all", "project", "output", "operating", "system", "delegated"}
        or type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise HttpError(422, "通知查询参数无效")
    actor, sources, _, costs, output_auth = _sources(actor)
    unread = _unread(sources)
    category_unread = (
        unread
        if category == "all"
        else _unread({s: _filter(s, rows, "all", category) for s, rows in sources.items()})
    )
    filtered = {s: _filter(s, rows, status, category) for s, rows in sources.items()}
    keys = [
        rows.order_by()
        .annotate(
            entry_id=F("pk"),
            source=Value(source, output_field=CharField()),
            occurred_at=F("last_occurred_at" if source == "reminder" else "created_at"),
        )
        .values("entry_id", "source", "occurred_at")
        for source, rows in filtered.items()
    ]
    combined = keys[0].union(*keys[1:], all=True).order_by("-occurred_at", "-entry_id", "source")
    count = combined.count()
    page = list(combined[offset : offset + limit])
    hydrated = {}
    for source, rows in filtered.items():
        ids = [key["entry_id"] for key in page if key["source"] == source]
        if source == "reminder":
            rows = rows.select_related("project", "source_job__project")
        if source == "training":
            rows = rows.select_related("project")
        if source == "schedule":
            rows = rows.select_related("event")
        hydrated[source] = {row.pk: row for row in rows.filter(pk__in=ids)}
    schedule_rows = list(hydrated.get("schedule", {}).values())
    schedule_titles = (
        dict(
            zip(
                [row.pk for row in schedule_rows],
                format_schedule_notice_titles(schedule_rows),
                strict=True,
            )
        )
        if schedule_rows
        else {}
    )
    items = [
        _item(
            key["source"],
            hydrated[key["source"]][key["entry_id"]],
            actor,
            costs,
            output_auth,
            schedule_titles=schedule_titles,
        )
        for key in page
        if key["entry_id"] in hydrated[key["source"]]
    ]
    return {
        "count": count,
        "unread_count": unread,
        "category_unread_count": category_unread,
        "items": items,
    }


def _read_incident_outputs(outputs, incident):
    if incident.kind == "output_sync" and incident.source_job_id:
        outputs.filter(
            job__project_id=incident.project_id,
            job__logical_source_id=incident.source_job.logical_source_id,
            read_at__isnull=True,
        ).annotate(occurred_at=Coalesce("job__finished_at", "job__requested_at")).filter(
            occurred_at__lte=incident.last_occurred_at,
        ).update(read_at=timezone.now())


@transaction.atomic
def notification_center_read(actor, notification_id):
    actor, sources, outputs, _, _ = _sources(actor)
    try:
        source, raw_id = notification_id.split(":", 1)
        pk = int(raw_id)
    except (ValueError, AttributeError):
        raise HttpError(404, "通知不存在") from None
    rows = outputs if source == "output" else sources.get(source)
    row = rows.filter(pk=pk).first() if rows is not None else None
    if row is None:
        raise HttpError(404, "通知不存在")
    if source == "training":
        from modules.hr.services import read_training_notifications

        read_training_notifications(actor, [pk])
    elif source == "payroll":
        from modules.payroll.services import read_payroll_attendance_notifications

        read_payroll_attendance_notifications(actor, [pk])
    elif source == "payroll_subsidy":
        from modules.payroll.services import read_payroll_subsidy_notifications

        read_payroll_subsidy_notifications(actor, [pk])
    elif source == "payroll_social_security":
        from modules.payroll.services import read_payroll_social_security_notifications

        read_payroll_social_security_notifications(actor, [pk])
    elif source == "delegated":
        from modules.audit.services import read_operation_notifications

        read_operation_notifications(actor, row.batch_key)
    elif source == "project":
        ProjectNotificationRead.objects.get_or_create(notification=row, user=actor)
    elif source == "schedule":
        sources["schedule"].filter(pk=pk, read_at__isnull=True).update(read_at=timezone.now())
    elif source == "output":
        ProjectOutputNotice.objects.filter(pk=row.pk, read_at__isnull=True).update(
            read_at=timezone.now()
        )
    else:
        ReminderRead.objects.update_or_create(
            incident=row, user=actor, defaults={"generation": row.generation}
        )
        _read_incident_outputs(outputs, row)
    return {"ok": True}


@transaction.atomic
def notification_center_read_all(actor, *, category="all"):
    from modules.hr.services import read_training_notifications
    from modules.payroll.services import (
        read_payroll_attendance_notifications,
        read_payroll_social_security_notifications,
        read_payroll_subsidy_notifications,
    )

    if category not in {"all", "project", "output", "operating", "system", "delegated"}:
        raise HttpError(422, "通知分类参数无效")
    actor, sources, outputs, _, _ = _sources(actor)
    if category in {"all", "delegated"}:
        from modules.audit.services import read_operation_notifications

        read_operation_notifications(actor)
    if category in {"all", "project"}:
        read_training_notifications(actor)
        ProjectNotificationRead.objects.bulk_create(
            [
                ProjectNotificationRead(notification_id=pk, user=actor)
                for pk in sources["project"].filter(is_read=False).values_list("pk", flat=True)
            ],
            ignore_conflicts=True,
        )
        sources["schedule"].filter(read_at__isnull=True).update(read_at=timezone.now())
    if category in {"all", "operating"}:
        read_payroll_attendance_notifications(actor)
        read_payroll_subsidy_notifications(actor)
        read_payroll_social_security_notifications(actor)
    reminders = _filter("reminder", sources["reminder"], "all", category)
    ReminderRead.objects.bulk_create(
        [
            ReminderRead(incident_id=pk, user=actor, generation=generation)
            for pk, generation in reminders.values_list("pk", "generation")
        ],
        update_conflicts=True,
        update_fields=["generation", "read_at"],
        unique_fields=["incident", "user"],
    )
    if category in {"all", "output"}:
        outputs.filter(read_at__isnull=True).update(read_at=timezone.now())
    return {"ok": True}
