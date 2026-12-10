"""Bounded incident reconciliation; no external effects or unsafe diagnostics."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import BooleanField, Exists, OuterRef, Q
from django.db.models.expressions import RawSQL
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.project_roles import operator_filter
from modules.payroll import services as payroll

from ..models import (
    OperatingWeeklyReport,
    Project,
    ProjectOutputSyncJob,
    ReminderIncident,
    ReminderRead,
    ReminderSweep,
)
from .operations.access import authorization as operating_authorization
from .operations.access import visible_operating_projects
from .output_access import output_authorization, output_scope
from .output_health import _worker_heartbeat
from .output_requests import fresh_actor


def _observe(
    key,
    *,
    active,
    occurred_at,
    kind,
    title,
    reason,
    project_id=None,
    source_job=None,
    report=None,
    evidence=None,
):
    row = ReminderIncident.objects.filter(key=key).first()
    if not active:
        if row and row.resolved_at is None:
            row.resolved_at = timezone.now()
            row.save(update_fields=["resolved_at"])
        return
    if row is None:
        ReminderIncident.objects.create(
            key=key,
            kind=kind,
            project_id=project_id,
            source_job=source_job,
            report=report,
            title=title,
            reason=reason,
            first_occurred_at=occurred_at,
            last_occurred_at=occurred_at,
            evidence=evidence or {},
        )
        return
    # Display the current outstanding cause even when a newer failure recovered
    # first. Occurrence/read watermark must never move backwards.
    if row.resolved_at is not None or occurred_at > row.last_occurred_at:
        row.generation += 1
    row.resolved_at = None
    row.last_occurred_at = max(row.last_occurred_at, occurred_at)
    row.source_job = source_job
    row.reason = reason
    if evidence is not None:
        row.evidence = evidence
    row.save(
        update_fields=[
            "resolved_at",
            "last_occurred_at",
            "generation",
            "source_job",
            "reason",
            "evidence",
        ]
    )


def _batch(model, cursor, highwater, limit):
    if cursor >= highwater:
        cursor = 0
        highwater = model.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
    rows = list(model.objects.filter(pk__gt=cursor, pk__lte=highwater).order_by("pk")[:limit])
    return rows, rows[-1].pk if rows else highwater, highwater


def _job(job, now):
    key = f"output:{job.project_id}:{job.logical_source_id}"
    # PostgreSQL multiranges merge adjacent/overlapping successes without expanding
    # days or materializing unbounded historical attempts in the monitor process.
    recovery = RawSQL(
        """SELECT COALESCE(range_agg(daterange(s.date_from, s.date_to, '[]'))
            @> daterange(project_output_sync_job.date_from,
                         project_output_sync_job.date_to, '[]'), false)
        FROM project_output_sync_job s
        WHERE s.project_id = project_output_sync_job.project_id
          AND s.logical_source_id = project_output_sync_job.logical_source_id
          AND s.status = 'SUCCEEDED'
          AND s.requested_at > project_output_sync_job.requested_at
          AND (s.finished_at IS NULL OR s.finished_at >= COALESCE(
              project_output_sync_job.finished_at, project_output_sync_job.requested_at))""",
        (),
        output_field=BooleanField(),
    )
    # Every outstanding window is checked independently. A short successful retry
    # cannot erase a different failed date range from the same source incident.
    failures = (
        ProjectOutputSyncJob.objects.filter(
            project_id=job.project_id, logical_source_id=job.logical_source_id
        )
        .filter(
            Q(status__in=["FAILED", "PARTIAL"])
            | Q(status="QUEUED", dispatched_at__lte=now - timedelta(minutes=10))
            | Q(
                status="QUEUED",
                dispatched_at__isnull=True,
                requested_at__lte=now - timedelta(minutes=10),
            )
            | Q(status="RUNNING", lease_expires_at__lte=now)
        )
        .annotate(recovered=recovery)
        .filter(recovered=False)
    )
    latest = failures.order_by("-requested_at", "-pk").first()
    if latest is None:
        _observe(key, active=False, occurred_at=now, kind="output_sync", title="", reason="")
        return
    reasons = {
        "permission_denied": "发起人的ERP产出权限已失效，请联系管理员恢复权限后重试。",
        "source_permission_denied": "飞书项目应用没有来源文档访问权限，请授权后重试。",
        "feishu_app_not_configured": "项目应用尚未配置，请联系管理员配置。",
        "feishu_credentials_invalid": "项目应用凭据无效，请联系管理员更新。",
        "feishu_rate_limited": "飞书接口限流，请稍后重试。",
        "file_unavailable": "来源文件无法读取，请检查文件与应用访问权限。",
        "worksheet_selection_required": "来源有多个工作表，请指定正确的工作表。",
        "project_name_not_found": "来源表中找不到项目名称，请检查表头和项目名。",
        "project_name_changed": "来源项目名称已变化，请核对来源配置。",
        "external_identity_reconciliation_required": "外部人员身份需要核对，请先处理人员映射。",
        "invalid_field_mapping": "来源字段映射无效，请重新校验来源配置。",
        "missing_work_type_column": "来源缺少工作类型列，请补齐后重试。",
        "missing_project_name_column": "来源缺少项目名称列，请补齐后重试。",
        "retry_exhausted": "重试次数已用尽，请修复来源后重新发起。",
    }
    code = latest.error_code
    reason = reasons.get(code, "产出同步失败，请打开任务查看校验结果后重试。")
    if code in {"feishu_unavailable", "source_unavailable", "feishu_rejected", "upstream_invalid"}:
        reason = "飞书来源服务暂不可用，请稍后重试。"
    elif code in {"sheet_not_found", "table_not_found", "view_not_found", "worksheet_not_found"}:
        reason = "来源工作表、数据表或视图不存在，请检查来源配置。"
    elif code in {
        "invalid_headers",
        "output_headers_not_found",
        "ambiguous_output_headers",
        "invalid_output_headers",
    }:
        reason = "来源表头缺失或不明确，请修正表头后重新校验。"
    elif code in {
        "incomplete_pagination",
        "invalid_record_batch",
        "calculated_source_incomplete",
        "row_reconciliation_unverified",
    }:
        reason = "来源数据读取不完整，请确认数据完整后重试。"
    elif code in {
        "unsupported_source_formula",
        "source_formula_not_expanded",
        "calculated_source_changed",
    }:
        reason = "来源公式结果未完整展开或已变化，请核对来源公式后重试。"

    if latest.status == "PARTIAL":
        row_labels = {
            "invalid_date": "日期格式无效",
            "invalid_number": "数字格式无效",
            "missing_project_name": "缺少项目名称",
            "invalid_project_name": "项目名称无效",
            "unknown_hierarchy": "项目层级无法匹配",
        }
        codes = list(latest.row_errors.order_by("pk").values_list("code", flat=True)[:3])
        labels = list(dict.fromkeys(row_labels.get(item, "数据行校验失败") for item in codes))
        detail = "、".join(labels) or "数据校验失败"
        reason = f"{latest.error_count}行数据未同步：{detail}，请修正后重试。"
    elif latest.status in {"QUEUED", "RUNNING"}:
        reason = "产出任务等待超时或执行停滞，请检查任务状态。"
    elif latest.error_code == "retry_exhausted":
        reason = "产出同步重试次数已用尽，请修复来源后重新发起。"
    reason = f"任务#{latest.pk} · {latest.date_from}至{latest.date_to}：{reason}"
    _observe(
        key,
        active=True,
        occurred_at=latest.finished_at or latest.requested_at,
        kind="output_sync",
        title="产出同步异常",
        reason=reason,
        project_id=latest.project_id,
        source_job=latest,
        evidence={
            "unresolved_actor_ids": list(
                failures.exclude(actor_id=None).values_list("actor_id", flat=True).distinct()
            )
        },
    )


def _report(report):
    current = (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version >= report.desired_version
    )
    failed = report.calculation_status == "FAILED"
    if failed or current:
        _observe(
            f"weekly_calculation:{report.pk}",
            active=failed,
            occurred_at=(report.calculation_started_at or report.updated_at)
            if failed
            else report.computed_at or report.updated_at,
            kind="weekly_calculation",
            title="经营周报计算失败",
            reason="周报计算未完成，请检查来源后重新计算。",
            project_id=report.project_id,
            report=report,
        )


def _runtime(now):
    if not getattr(settings, "OUTPUT_RUNTIME_MONITORING_ENABLED", False):
        return
    heartbeat = _worker_heartbeat(now)
    path = getattr(settings, "REMINDER_PROJECT_APP_CONFIG_FILE", "")
    if path:
        from erp_server.settings.project_app import load_project_app_config

        try:
            load_project_app_config(path)
            missing = False
        except ImproperlyConfigured:
            missing = True
    else:
        missing = not (settings.FEISHU_PROJECT_APP_ID and settings.FEISHU_PROJECT_APP_SECRET)
    missing = missing or (heartbeat is not None and heartbeat.get("credential_presence") is False)
    for code, active, title, reason in (
        (
            "worker_unavailable",
            heartbeat is None,
            "后台任务服务离线",
            "未收到有效的产出任务服务心跳，请检查后台任务服务。",
        ),
        (
            "project_app_not_configured",
            missing,
            "项目应用配置异常",
            "项目应用配置缺失或无效，请检查服务配置。",
        ),
    ):
        row = ReminderIncident.objects.filter(
            key=f"runtime:{code}", resolved_at__isnull=True
        ).first()
        _observe(
            f"runtime:{code}",
            active=active,
            occurred_at=row.last_occurred_at if row else now,
            kind="runtime",
            title=title,
            reason=reason,
        )


@transaction.atomic
def reconcile_reminders(*, limit=200):
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid reminder sweep limit")
    ReminderSweep.objects.get_or_create(pk=1)
    state = ReminderSweep.objects.select_for_update().get(pk=1)
    jobs, state.job_cursor, state.job_highwater = _batch(
        ProjectOutputSyncJob, state.job_cursor, state.job_highwater, limit
    )
    reports, state.report_cursor, state.report_highwater = _batch(
        OperatingWeeklyReport, state.report_cursor, state.report_highwater, limit
    )
    now = timezone.now()
    checked_sources = set()
    for job in jobs:
        source = (job.project_id, job.logical_source_id)
        if source not in checked_sources:
            _job(job, now)
            checked_sources.add(source)
    for report in reports:
        _report(report)
    _runtime(now)
    from .reminder_costs import reconcile_cost_reminders

    state.cost_fact_cursor, state.cost_incident_cursor = reconcile_cost_reminders(
        cursor=state.cost_fact_cursor,
        incident_cursor=state.cost_incident_cursor,
        limit=limit,
        now=now,
        observe=_observe,
    )
    state.save()
    return {"jobs_checked": len(jobs), "reports_checked": len(reports)}


def _visible(actor, *, output_auth=None):
    actor = fresh_actor(actor)
    auth = output_auth if output_auth is not None else output_authorization(actor)
    scope, person = output_scope(actor, authorization=auth)
    projects = Project.objects.all()
    if scope == "none":
        projects = projects.none()
    elif scope == "self":
        from .output_access import pa_read_projects

        projects = projects.filter(
            operator_filter(person, pa_project_ids=pa_read_projects(actor, auth))
        )
    elif scope == "all_except_self":
        projects = projects.exclude(operator_filter(person))
    # Domain read authority is necessary even for the original initiator.
    recipient = Q(project__pm_id=person) if person else Q(pk__in=[])
    recipient |= Q(evidence__unresolved_actor_ids__contains=[actor.pk])
    if actor.is_superuser:
        recipient = Q(pk__isnull=False)
    permitted = Q(kind="output_sync", project__in=projects) & recipient
    operating = visible_operating_projects(actor, auth=operating_authorization(actor))
    report_recipient = Q(project__pm_id=person) if person else Q(pk__in=[])
    report_recipient |= Q(report__created_by=actor)
    if actor.is_superuser:
        report_recipient = Q(pk__isnull=False)
    permitted |= (
        Q(kind__in=["weekly_calculation", "position_cost"], project__in=operating)
        & report_recipient
    )
    cost_scope = payroll.position_cost_reminder_company_scope(actor)
    cost_admin = cost_scope["allowed"]
    if cost_admin:
        cost_filter = Q(kind="position_cost")
        if cost_scope["company_id"] is not None:
            cost_filter &= Q(evidence__company_id=cost_scope["company_id"])
        permitted |= cost_filter
    if actor.is_superuser or actor.has_perm("audit.view_all_audit_events"):
        permitted |= Q(kind="runtime")
    reads = ReminderRead.objects.filter(
        incident_id=OuterRef("pk"), user=actor, generation=OuterRef("generation")
    )
    rows = ReminderIncident.objects.filter(permitted).annotate(is_read=Exists(reads))
    return actor, rows, cost_scope


def reminder_unread_count(actor):
    _, rows, _ = _visible(actor)
    return {"unread_count": rows.filter(resolved_at__isnull=True, is_read=False).count()}


def reminder_list(actor, *, status="open", offset=0, limit=20):
    if status not in {"open", "unread", "resolved", "all"} or offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "提醒查询参数无效")
    _, rows, cost_scope = _visible(actor)
    unread = rows.filter(resolved_at__isnull=True, is_read=False).count()
    if status in {"open", "unread"}:
        rows = rows.filter(resolved_at__isnull=True)
    if status == "unread":
        rows = rows.filter(is_read=False)
    if status == "resolved":
        rows = rows.filter(resolved_at__isnull=False)
    count = rows.count()
    items = []
    for row in rows.select_related("project").order_by("-last_occurred_at", "-pk")[
        offset : offset + limit
    ]:
        can_manage_cost = cost_scope["allowed"] and (
            cost_scope["company_id"] is None
            or row.evidence.get("company_id") == cost_scope["company_id"]
        )
        target = "/position-costs" if row.kind == "position_cost" and can_manage_cost else ""
        if row.kind == "output_sync":
            target = f"/outputs/projects/{row.project_id}" if row.project_id else ""
        elif row.kind in {"weekly_calculation", "position_cost"} and not target:
            target = (
                f"/workbench/reports/{row.report_id}"
                if row.report_id
                else f"/workbench?tab=reports&project={row.project_id}"
                if row.project_id
                else "/workbench?tab=reports"
            )
        items.append(
            dict(
                id=row.pk,
                kind=row.kind,
                title=row.title,
                reason=row.reason,
                project_id=row.project_id,
                project_name=row.project.project_name if row.project else "",
                first_occurred_at=row.first_occurred_at,
                last_occurred_at=row.last_occurred_at,
                resolved_at=row.resolved_at,
                is_read=bool(row.is_read or row.resolved_at is not None),
                target_url=target,
                action_label="查看处理" if target else "",
                severity=row.severity,
            )
        )
    return {"count": count, "unread_count": unread, "items": items}


@transaction.atomic
def reminder_read(actor, incident_id):
    actor, rows, _ = _visible(actor)
    row = rows.filter(pk=incident_id).first()
    if row is None:
        raise HttpError(404, "提醒不存在")
    ReminderRead.objects.update_or_create(
        incident=row, user=actor, defaults={"generation": row.generation}
    )
    return {"ok": True}


@transaction.atomic
def reminder_read_all(actor):
    actor, rows, _ = _visible(actor)
    ReminderRead.objects.bulk_create(
        [
            ReminderRead(incident_id=pk, user=actor, generation=generation)
            for pk, generation in rows.filter(is_read=False).values_list("pk", "generation")
        ],
        update_conflicts=True,
        update_fields=["generation", "read_at"],
        unique_fields=["incident", "user"],
    )
    return {"ok": True}
