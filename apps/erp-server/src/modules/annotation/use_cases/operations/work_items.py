"""One operating reconciliation fact, shared by the dashboard and work queue."""

import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import (
    CharField,
    DateField,
    Exists,
    ExpressionWrapper,
    F,
    IntegerField,
    OuterRef,
    Q,
    Value,
)
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Concat, ExtractIsoWeekDay, Least, Mod
from django.utils import timezone
from ninja.errors import HttpError

from ...models import (
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectStatusHistory,
    ProjectWorkItem,
)
from .week_scope import (
    ACTIVE,
    current_source_detail_filter,
    project_week_scope,
    project_week_scopes,
)

logger = logging.getLogger(__name__)


def sync_operating_work_item(report):
    complete = (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
        and not report.result.get("issues")
        and all(
            report.result.get(key) is True
            for key in ("value_complete", "cost_complete", "profit_complete")
        )
    )
    item, _ = ProjectWorkItem.objects.get_or_create(
        source_key=f"operating:{report.project_id}:{report.week_start}",
        defaults={
            "project_id": report.project_id,
            "kind": "OPERATING_RECONCILE",
            "assignee_id": report.project.pm_id,
            "title": "核对项目周经营数据",
        },
    )
    if item.status == "RETIRED":
        return item
    if report.project.status == "CLOSED" and hasattr(report.project, "manual_closure"):
        item.status = "RETIRED"
        item.completed_at = report.project.manual_closure.history.changed_at
        item.evidence = {"status_history_id": report.project.manual_closure.history_id}
        item.save(update_fields=["status", "completed_at", "evidence"])
        return item
    item.assignee_id = report.project.pm_id
    item.status = "DONE" if complete else "OPEN"
    item.completed_at = (item.completed_at or timezone.now()) if complete else None
    item.evidence = {
        "report_id": report.pk,
        "week_start": str(report.week_start),
        "issues": report.result.get("issues", []),
        "input_version": report.desired_version,
        "calculated_version": report.calculation_version,
        "calculation_status": report.calculation_status,
        "error_code": report.error_code,
    }
    item.save(update_fields=["assignee", "status", "completed_at", "evidence"])
    ProjectWorkItem.objects.filter(
        source_key=f"staffing:{report.project_id}:{report.week_start}"
    ).update(
        status="DONE" if report.staffing_plan.strip() else "OPEN",
        completed_at=timezone.now() if report.staffing_plan.strip() else None,
        evidence={
            "report_id": report.pk,
            "week_start": str(report.week_start),
            "issues": [
                {
                    "code": "OPTIONAL_STAFFING_PLAN",
                    "message": "下周上人计划按需填写，不阻断周报提交",
                }
            ],
        },
    )
    return item


def _batch_limit(limit):
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Operating work item batch must contain 1 to 200 project weeks")
    return limit


def _ensure_unsubmitted_week(project_id, week):
    with transaction.atomic():
        project = (
            Project.objects.select_for_update()
            .filter(pk=project_id, is_legacy=False, pm__isnull=False)
            .first()
        )
        if project is None or (project.status == "CLOSED" and hasattr(project, "manual_closure")):
            return 0
        report = OperatingWeeklyReport.objects.filter(project=project, week_start=week).first()
        if report is not None:
            sync_operating_work_item(report)
            return 0
        fact = (
            _current_source_facts(project_id, week)
            .values("id", "logical_source_id", "source_version")
            .first()
        )
        if fact is None:
            return 0
        item, created = ProjectWorkItem.objects.get_or_create(
            source_key=f"operating:{project.pk}:{week}",
            defaults={
                "project": project,
                "kind": "OPERATING_RECONCILE",
                "assignee_id": project.pm_id,
                "title": "核对项目周经营数据",
                "evidence": {
                    "week_start": str(week),
                    "source": "OUTPUT_FACT",
                    "issues": [],
                    "source_fact": fact,
                },
            },
        )
        refreshed = not created and (
            item.status != "OPEN"
            or item.evidence.get("source_absence_checked")
            or item.evidence.get("reconciliation_only")
            or item.evidence.get("source") in {"OUTPUT_SYNC", "PROJECT_PAYMENT"}
        )
        if refreshed:
            item.status = "OPEN"
            item.completed_at = None
            item.assignee_id = project.pm_id
            item.evidence = {
                **item.evidence,
                "source": "OUTPUT_FACT",
                "source_fact": fact,
                "source_absence_checked": False,
                "reconciliation_only": False,
                "resolution": "SOURCE_PRESENT",
                "issues": [],
            }
            item.save(update_fields=["status", "completed_at", "assignee", "evidence"])
        return int(created or refreshed)


def ensure_operating_source_work_items(project_id=None, *, limit=50):
    """Recover missing work facts in bounded progressing batches, never create reports."""
    _batch_limit(limit)
    rows = ProjectOutputFact.objects.filter(
        current_source_detail_filter(),
        project__is_legacy=False,
        project__manual_closure__isnull=True,
        project__pm__isnull=False,
        work_date__lte=timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai")),
    )
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    week = ExpressionWrapper(
        F("work_date")
        - Cast(Mod(ExtractIsoWeekDay("work_date") + Value(2), Value(7)), IntegerField()),
        output_field=DateField(),
    )
    covered = (
        ProjectWorkItem.objects.filter(status="OPEN", source_key__startswith="operating:")
        .filter(Q(evidence__source__isnull=True) | ~Q(evidence__source="PROJECT_PAYMENT"))
        .filter(
            Q(evidence__source_absence_checked=False)
            | Q(evidence__source_absence_checked__isnull=True)
        )
        .filter(
            Q(evidence__reconciliation_only=False) | Q(evidence__reconciliation_only__isnull=True)
        )
    )
    submitted = OperatingWeeklyReport.objects.all()
    if project_id is not None:
        submitted = submitted.filter(project_id=project_id)
    # The same project/week can have thousands of facts. Build the open key set
    # once and subtract submitted pairs before applying the ordered batch limit.
    rows = (
        rows.annotate(operating_week=week)
        .alias(
            operating_key=Concat(
                Value("operating:"),
                Cast("project_id", CharField()),
                Value(":"),
                Cast("operating_week", CharField()),
            )
        )
        .exclude(operating_key__in=covered.values("source_key"))
        .values_list("project_id", "operating_week")
        .difference(submitted.values_list("project_id", "week_start"))
        .order_by("project_id", "operating_week")
    )
    return sum(_ensure_unsubmitted_week(pk, week) for pk, week in rows[:limit])


def recover_operating_weekly_reminders(*, now=None, limit=50, project_id=None):
    """Current-week catch-up after Friday 10:00, including a missed scheduler run."""
    _batch_limit(limit)
    now = (now or timezone.now()).astimezone(ZoneInfo("Asia/Shanghai"))
    week = now.date() - timedelta(days=(now.weekday() - 4) % 7)
    if now < datetime.combine(week, time(10), tzinfo=ZoneInfo("Asia/Shanghai")):
        return 0
    projects = Project.objects.filter(
        is_legacy=False, pm__isnull=False, manual_closure__isnull=True
    )
    if project_id is not None:
        projects = projects.filter(pk=project_id)
    projects = (
        projects.annotate(
            has_staffing=Exists(
                ProjectWorkItem.objects.filter(
                    project_id=OuterRef("pk"),
                    source_key=Concat(
                        Value("staffing:"), Cast(OuterRef("pk"), CharField()), Value(f":{week}")
                    ),
                )
            ),
            has_reconcile=Exists(
                ProjectWorkItem.objects.filter(
                    project_id=OuterRef("pk"),
                    source_key=Concat(
                        Value("operating:"), Cast(OuterRef("pk"), CharField()), Value(f":{week}")
                    ),
                )
            ),
        )
        .exclude(has_staffing=True, has_reconcile=True)
        .order_by("pk")
    )
    candidates = list(projects)
    scopes = project_week_scopes(candidates, [week], now=now)
    eligible_ids = [p.pk for p in candidates if scopes[p.pk, week].required]
    created = 0
    for pk in eligible_ids[:limit]:
        with transaction.atomic():
            project = (
                Project.objects.select_for_update()
                .filter(pk=pk, is_legacy=False, pm__isnull=False)
                .first()
            )
            if (
                project is None
                or (project.status == "CLOSED" and hasattr(project, "manual_closure"))
                or not project_week_scope(project, week, now=now).required
            ):
                continue
            report = OperatingWeeklyReport.objects.filter(project=project, week_start=week).first()
            for prefix, kind, title in (
                ("staffing", "OPERATING_STAFFING", "填写下周上人计划"),
                ("operating", "OPERATING_RECONCILE", "核对项目周经营数据"),
            ):
                item, new = ProjectWorkItem.objects.get_or_create(
                    source_key=f"{prefix}:{pk}:{week}",
                    defaults={
                        "project": project,
                        "kind": kind,
                        "assignee_id": project.pm_id,
                        "title": title,
                        "evidence": {
                            "week_start": str(week),
                            "weekly_reminder": True,
                            **({"source": "OUTPUT_FACT"} if report is None else {}),
                        },
                    },
                )
                created += new
                if not item.evidence.get("weekly_reminder") or (
                    report is None and item.status != "OPEN"
                ):
                    item.evidence = {**item.evidence, "weekly_reminder": True}
                    if report is None:
                        item.status = "OPEN"
                        item.completed_at = None
                    item.save(update_fields=["evidence", "status", "completed_at"])
            if report:
                sync_operating_work_item(report)
    return created


def schedule_operating_weekly_reminders(*, now=None):
    now = (now or timezone.now()).astimezone(ZoneInfo("Asia/Shanghai"))
    if now.weekday() != 4 or now.hour != 10:
        return 0
    return recover_operating_weekly_reminders(now=now)


def source_operating_work_items(project_id=None):
    return (
        ensure_operating_source_work_items(project_id)
        + reconcile_operating_source_state(project_id)
        + reconcile_source_work_item_absence(project_id)
        + recover_operating_weekly_reminders(project_id=project_id)
    )


def reconcile_operating_source_state(project_id=None, *, limit=50):
    """Persist source reconciliation, never turn an unreadable source into a report."""
    _batch_limit(limit)
    today = timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    current = today - timedelta(days=(today.weekday() - 4) % 7)
    projects = Project.objects.filter(
        is_legacy=False,
        pm__isnull=False,
        projectoutputconfiguration__source_status="CONFIGURED",
        manual_closure__isnull=True,
    ).exclude(projectoutputconfiguration__logical_source_id="")
    if project_id is not None:
        projects = projects.filter(pk=project_id)
    projects = list(projects.order_by("pk"))
    by_id = {project.pk: project for project in projects}
    keys = {(project.pk, current) for project in projects}
    active_project_ids = set(
        ProjectStatusHistory.objects.filter(project_id__in=by_id)
        .filter(Q(from_status__in=ACTIVE) | Q(to_status__in=ACTIVE))
        .values_list("project_id", flat=True)
    ) | {project.pk for project in projects if project.status in ACTIVE}
    pre_start_ids = set(by_id) - active_project_ids
    if pre_start_ids:
        for pk, week_text in ProjectWorkItem.objects.filter(
            project_id__in=pre_start_ids,
            kind="OPERATING_RECONCILE",
            status="OPEN",
            evidence__source="OUTPUT_SYNC",
        ).values_list("project_id", "evidence__week_start"):
            if isinstance(week_text, str):
                try:
                    week = date.fromisoformat(week_text)
                except ValueError:
                    continue
                if week <= today:
                    keys.add((pk, week))
    for pk, start, end in ProjectOutputSyncJob.objects.filter(
        project_id__in=by_id,
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
        source_version=F("project__projectoutputconfiguration__version"),
        date_from__lte=today,
    ).values_list("project_id", "date_from", "date_to"):
        week = start - timedelta(days=(start.weekday() - 4) % 7)
        while week <= min(end, today):
            keys.add((pk, week))
            week += timedelta(days=7)
    scopes = project_week_scopes(projects, {week for _, week in keys})
    changed = 0
    for pk, week in sorted(keys):
        scope = scopes[pk, week]
        if scope.required:
            continue
        if (
            not scope.reconciliation_required
            and not ProjectWorkItem.objects.filter(
                source_key=f"operating:{pk}:{week}", evidence__source="OUTPUT_SYNC", status="OPEN"
            ).exists()
        ):
            continue
        with transaction.atomic():
            project = Project.objects.select_for_update().get(pk=pk)
            if project.status == "CLOSED" and hasattr(project, "manual_closure"):
                continue
            scope = project_week_scope(project, week)
            if scope.required:
                continue
            item = ProjectWorkItem.objects.filter(source_key=f"operating:{pk}:{week}").first()
            source = item.evidence.get("source") if item else None
            if (
                item
                and source not in {"OUTPUT_SYNC", "PROJECT_PAYMENT"}
                and (not scope.reconciliation_required or item.status == "OPEN")
            ):
                continue
            if scope.reconciliation_required:
                evidence = {
                    **(item.evidence if item else {}),
                    "week_start": str(week),
                    "source": "OUTPUT_SYNC" if source in {None, "PROJECT_PAYMENT"} else source,
                    "reconciliation_only": True,
                    "source_absence_checked": False,
                }
                evidence["issues"] = scope.projection()["scope_issues"]
                item, created = ProjectWorkItem.objects.get_or_create(
                    source_key=f"operating:{pk}:{week}",
                    defaults={
                        "project": project,
                        "kind": "OPERATING_RECONCILE",
                        "assignee_id": project.pm_id,
                        "title": "核对项目产出来源",
                        "evidence": evidence,
                    },
                )
                if created or item.status != "OPEN" or item.evidence != evidence:
                    item.status, item.completed_at, item.evidence = "OPEN", None, evidence
                    item.assignee_id = project.pm_id
                    item.save(update_fields=["status", "completed_at", "evidence", "assignee"])
                    changed += 1
            elif item and item.evidence.get("source") == "OUTPUT_SYNC" and item.status == "OPEN":
                resolution = (
                    "NO_LONGER_APPLICABLE" if project.pk in pre_start_ids else "SOURCE_VERIFIED"
                )
                item.status, item.completed_at = "DONE", timezone.now()
                item.evidence = {**item.evidence, "issues": [], "resolution": resolution}
                item.save(update_fields=["status", "completed_at", "evidence"])
                changed += 1
        if changed >= limit:
            break
    return changed


def dispatch_source_operating_work_items(project_id=None):
    from ...tasks import source_operating_work_items_task

    try:
        source_operating_work_items_task.delay(project_id)
    except Exception:
        # Missing-key recovery scans committed output facts; broker failure loses no work fact.
        logger.warning("Operating source work item dispatch deferred project=%s", project_id)
        return False
    return True


def operating_issue_projects(actor, *, auth=None):
    from .access import authorization, operating_flags, visible_operating_projects

    auth = auth or authorization(actor)
    # Only operating flags decide this queue; the finance workspace evaluation is not needed.
    caps = operating_flags(actor, auth=auth)
    projects = visible_operating_projects(actor, auth=auth)
    if (
        not caps["can_view"]
        or caps["is_finance"]
        and not (caps["can_comment"] or caps["can_submit"])
    ):
        return projects.none()
    return projects


def operating_issues(actor, *, pm_id=None, offset=0, limit=20, scope="mine"):
    from .access import authorization, can_edit, require_operating_supervision

    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    if scope not in {"mine", "supervision"}:
        raise HttpError(422, "待办范围不合法")
    if scope == "supervision":
        require_operating_supervision(actor)
    auth = authorization(actor)
    projects = operating_issue_projects(actor, auth=auth)
    if scope == "mine":
        person_id = auth["routing_subject"]["person_id"]
        projects = projects.filter(pm_id=person_id) if person_id else projects.none()
    if pm_id is not None:
        projects = projects.filter(pm_id=pm_id)
    rows = (
        ProjectWorkItem.objects.filter(
            project__in=projects,
            kind__in=["OPERATING_RECONCILE", "OPERATING_STAFFING"],
            status="OPEN",
        )
        .select_related("project__pm")
        .order_by("created_at", "pk")
    )
    count = rows.count()
    selected = list(rows[offset : offset + limit])
    weeks = {
        row.pk: date.fromisoformat(row.evidence["week_start"])
        for row in selected
        if row.evidence.get("week_start")
    }
    scopes = project_week_scopes(
        {row.project_id: row.project for row in selected if row.pk in weeks}.values(),
        set(weeks.values()),
    )
    return {
        "count": count,
        "items": [
            issue_result(
                row,
                can_write=can_edit(auth, row.project),
                scope=scopes.get((row.project_id, weeks.get(row.pk))),
            )
            for row in selected
        ],
    }


def issue_result(row, *, can_write=False, scope=None):
    from .access import current_week
    from .recalculation import issue_message

    week = row.evidence.get("week_start")
    report_id = row.evidence.get("report_id")
    current = week == current_week()[0].isoformat()
    if scope is None and week:
        scope = project_week_scope(row.project, date.fromisoformat(week))
    can_create = can_write and not report_id and scope is not None and scope.required
    raw_issues = row.evidence.get("issues", [])
    issues = [
        item if isinstance(item, dict) else {"code": item, "message": issue_message(item)}
        for item in raw_issues
    ]
    if not report_id and scope is not None and scope.required:
        issues.append(
            {
                "code": "UNSUBMITTED" if current else "HISTORICAL_UNSUBMITTED",
                "message": "本周尚未提交"
                if current
                else "历史周尚未提交，可在有权限且符合纳入规则时补报该周",
            }
        )
    elif row.evidence.get("calculation_status") == "FAILED":
        issues.append(
            {
                "code": row.evidence.get("error_code") or "CALCULATION_FAILED",
                "message": "本次计算失败，已保存输入和上次成功结果，请检查计算状态",
            }
        )
    elif row.evidence.get("input_version") != row.evidence.get("calculated_version"):
        issues.append({"code": "CALCULATION_PENDING", "message": "最新输入尚未完成计算"})
    return {
        "id": row.pk,
        "project_id": row.project_id,
        "project_name": row.project.project_name,
        "pm_id": row.project.pm_id,
        "pm_name": row.project.pm.name if row.project.pm else "",
        "kind": row.kind,
        "title": row.title,
        "week_start": week,
        "report_id": report_id,
        "issues": issues + (scope.projection()["scope_issues"] if scope else []),
        "created_at": row.created_at,
        "can_create": can_create,
        "target_url": f"/workbench/reports/{report_id}"
        if report_id
        else f"/workbench/projects/{row.project_id}/weeks/{week}"
        if week
        else f"/projects/{row.project_id}",
    }


def operating_issue_count(actor, *, authorization=None):
    from .access import authorization as read_authorization

    auth = authorization if authorization is not None else read_authorization(actor)
    person_id = auth["routing_subject"]["person_id"]
    if person_id is None:
        return 0
    projects = operating_issue_projects(actor, auth=auth).filter(pm_id=person_id)
    return ProjectWorkItem.objects.filter(
        project__in=projects,
        kind__in=["OPERATING_RECONCILE", "OPERATING_STAFFING"],
        status="OPEN",
    ).count()


def supervision_managers(actor, *, pm_id=None):
    from .supervision import supervision_managers as project_managers

    return project_managers(actor, pm_id=pm_id)


def _current_source_facts(project_id, week):
    return ProjectOutputFact.objects.filter(
        current_source_detail_filter(),
        project_id=project_id,
        work_date__range=(week, week + timedelta(days=6)),
    )


def _absence_proof_jobs(project_id, start, end):
    return ProjectOutputSyncJob.objects.filter(
        project_id=project_id,
        status="SUCCEEDED",
        error_count=0,
        deletion_status="VERIFIED",
        logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
        source_version=F("project__projectoutputconfiguration__version"),
        project__projectoutputconfiguration__source_status="CONFIGURED",
        date_from__lte=start,
        date_to__gte=end,
    )


def reconcile_source_work_item_absence(project_id=None, *, limit=50):
    """Retire empty obligations; unresolved source evidence remains reconciliation."""
    _batch_limit(limit)
    today = timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    rows = (
        ProjectWorkItem.objects.filter(
            project__is_legacy=False,
            kind__in=["OPERATING_RECONCILE", "OPERATING_STAFFING"],
            status="OPEN",
        )
        .filter(
            Q(evidence__source__in=["OUTPUT_FACT", "PROJECT_PAYMENT"])
            | Q(evidence__weekly_reminder=True)
        )
        # A recovered sync diagnostic follows its job, even if the old item was a reminder.
        .filter(Q(evidence__source__isnull=True) | ~Q(evidence__source="OUTPUT_SYNC"))
        .annotate(source_week=Cast(KeyTextTransform("week_start", "evidence"), DateField()))
        .annotate(
            source_end=Least(
                ExpressionWrapper(F("source_week") + Value(6), output_field=DateField()),
                Value(today),
            )
        )
    )
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    rows = (
        rows.annotate(
            has_absence_proof=Exists(
                _absence_proof_jobs(
                    OuterRef("project_id"), OuterRef("source_week"), OuterRef("source_end")
                )
            )
        )
        .filter(
            ~Exists(
                ProjectOutputFact.objects.filter(
                    current_source_detail_filter(),
                    project_id=OuterRef("project_id"),
                    work_date__gte=OuterRef("source_week"),
                    work_date__lte=OuterRef("source_end"),
                )
            ),
            ~Exists(
                OperatingWeeklyReport.objects.filter(
                    project_id=OuterRef("project_id"), week_start=OuterRef("source_week")
                )
            ),
        )
        .filter(
            Q(has_absence_proof=True)
            | Q(evidence__source="PROJECT_PAYMENT")
            | Q(evidence__source_absence_checked=False)
            | Q(evidence__source_absence_checked__isnull=True)
        )
        .order_by("pk")
    )
    changed = 0
    for item_id in rows.values_list("pk", flat=True).iterator(chunk_size=limit):
        with transaction.atomic():
            initial = ProjectWorkItem.objects.get(pk=item_id)
            project = Project.objects.select_for_update().get(pk=initial.project_id)
            item = ProjectWorkItem.objects.select_for_update().get(pk=item_id)
            if item.status != "OPEN":
                continue
            week = date.fromisoformat(item.evidence["week_start"])
            report = OperatingWeeklyReport.objects.filter(project=project, week_start=week).first()
            if report:
                sync_operating_work_item(report)
                continue
            if _current_source_facts(project.pk, week).exists():
                continue
            scope = project_week_scope(project, week)
            if scope.required:
                continue
            proof = (
                _absence_proof_jobs(project.pk, week, min(week + timedelta(days=6), today))
                .order_by("-pk")
                .first()
            )
            evidence = {**item.evidence, "source_absence_checked": True}
            status_only = (
                item.evidence.get("weekly_reminder")
                and item.evidence.get("source") not in {"OUTPUT_FACT", "OUTPUT_SYNC"}
                and not scope.reconciliation_required
                and not ProjectOutputConfiguration.objects.filter(
                    project=project, source_status="CONFIGURED"
                )
                .exclude(logical_source_id="")
                .exists()
            )
            if (
                (proof or item.evidence.get("source") == "PROJECT_PAYMENT")
                and not scope.reconciliation_required
                or status_only
                or item.kind == "OPERATING_STAFFING"
            ):
                item.status = "DONE"
                item.completed_at = timezone.now()
                evidence.update(
                    resolution="NO_LONGER_APPLICABLE",
                    absence_job_id=proof.pk if proof else None,
                    last_absence_resolution="NO_LONGER_APPLICABLE",
                    issues=[],
                )
            else:
                evidence["issues"] = [
                    {
                        "code": "source_absence_unverified",
                        "message": (
                            "当前来源已无该周明细，但尚无完整删除核验证据，"
                            "请核对来源；未自动视为业务完成"
                        ),
                    }
                ]
            if item.status == "OPEN" and item.evidence == evidence:
                continue
            item.evidence = evidence
            item.save(update_fields=["status", "completed_at", "evidence"])
            changed += 1
        if changed >= limit:
            break
    return changed


def reconcile_unsubmitted_position_cost_week(project_id, week):
    """Return exact work-item evidence, including a report created since discovery."""
    _ensure_unsubmitted_week(project_id, week)
    report = OperatingWeeklyReport.objects.filter(project_id=project_id, week_start=week).first()
    if report:
        return {
            "reconciled": True,
            "report_id": report.pk,
            "desired_version": report.desired_version,
        }
    present = _current_source_facts(project_id, week).exists()
    item = ProjectWorkItem.objects.filter(
        source_key=f"operating:{project_id}:{week}", status="OPEN", assignee_id__isnull=False
    ).exists()
    return {"reconciled": present and item, "report_id": None, "desired_version": None}
