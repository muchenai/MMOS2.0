"""Beat discovers durable business facts. Every worker rechecks the fact under its lock."""

import logging
from collections import defaultdict
from datetime import UTC, time, timedelta
from functools import partial

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from modules.hr.models import Person

from ..models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleExecution,
    PersonnelScheduleNotice,
    Project,
    SchedulingProjectManagerPeriod,
)
from .intern_rests import expire_planned_intern_rest, resume_intern_rest, start_intern_rest
from .personnel_digest import digest_publish_failed, prepare_daily_digests
from .personnel_loans import expire_personnel_loan, start_personnel_loan
from .personnel_notices import (
    DIGEST_ACTIONS,
    MANAGER_SYNC_BLOCK_REASON_LABELS,
    coordinator_ids,
    is_system_event,
    prepare_schedule_notices,
    system_event,
)
from .personnel_reconciliation import (
    DATA_QUALITY_CASE_REASONS,
    NON_COVERAGE_CASE_REASONS,
    process_personnel_observations,
)
from .personnel_routing import live_route
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    LIVE_SECONDMENT,
    UNRETURNED_SECONDMENT_STATUSES,
    active_memberships,
    arrangement_snapshot,
    covering_day,
    is_overdue_loan,
    lock_schedule_projects,
    require_work_project,
    schedule_date,
    schedule_today,
    unreturned_secondments,
)
from .personnel_transfers import activate_personnel_transfer


def _overdue_day_token(day) -> int:
    return int(day.strftime("%Y%m%d"))


def _overdue_reminder_due_now() -> bool:
    return timezone.now().astimezone(BUSINESS_ZONE).time() >= time(10, 0)


def discover_personnel_jobs():
    today = schedule_today()
    due = PersonnelArrangement.objects.filter(starts_on__lte=today)
    expired_loans = due.filter(kind="SECONDMENT", status="ACTIVE", ends_on__lt=today)
    rules = [
        ("transfer", due.filter(kind="TRANSFER", status="CONFIRMED")),
        ("start_loan", due.filter(kind="SECONDMENT", status="CONFIRMED")),
        # 只有历史补办的借调按截止日自动结束；当前借调到期后每日 10:00 持续提醒借入方归还。
        ("end_loan", expired_loans.filter(source__has_key="historical_evidence")),
        ("start_rest", due.filter(kind="LEAVE", status="CONFIRMED")),
        (
            "expire_planned_rest",
            due.filter(
                kind="LEAVE",
                rest_mode="PLANNED",
                status="ACTIVE",
                ends_on__lt=today,
            ),
        ),
        ("resume_rest", due.filter(kind="EXTRACT", status="CONFIRMED")),
        ("release", due.filter(kind="RELEASE", status="PUBLISHED")),
    ]
    jobs = []
    for op, rows in rules:
        finished = PersonnelScheduleExecution.objects.filter(
            operation=op, subject_id=OuterRef("pk"), version=OuterRef("version")
        ).filter(Q(status__in=["COMPLETE", "STALE"]) | Q(status="FAILED", failure_count__gte=4))
        jobs.extend(
            (op, pk, version)
            for pk, version in rows.filter(~Exists(finished)).values_list("pk", "version")
        )
    if _overdue_reminder_due_now():
        day_token = _overdue_day_token(today)
        today_iso = today.isoformat()
        live_overdue_ids = list(
            expired_loans.filter(LIVE_SECONDMENT).order_by("pk").values_list("pk", flat=True)
        )
        if live_overdue_ids:
            finished_overdue = set(
                PersonnelScheduleExecution.objects.filter(
                    operation="overdue_loan",
                    subject_id__in=live_overdue_ids,
                    version=day_token,
                )
                .filter(
                    Q(status__in=["COMPLETE", "STALE"]) | Q(status="FAILED", failure_count__gte=4)
                )
                .values_list("subject_id", flat=True)
            )
            already_emitted = {
                int(key.split(":")[1])
                for key in PersonnelScheduleEvent.objects.filter(
                    event_key__in=[f"loan_overdue:{pk}:{today_iso}" for pk in live_overdue_ids]
                ).values_list("event_key", flat=True)
            }
            for pk in live_overdue_ids:
                if pk not in finished_overdue and pk not in already_emitted:
                    jobs.append(("overdue_loan", pk, day_token))
    exhausted = PersonnelScheduleExecution.objects.filter(
        operation="observation",
        subject_id=OuterRef("pk"),
        version=OuterRef("processing_version"),
        status="FAILED",
        failure_count__gte=4,
    )
    jobs.extend(
        ("observation", pk, version)
        for pk, version in PersonnelOutputObservation.objects.filter(
            ~Exists(exhausted), processed=False
        ).values_list("pk", "processing_version")
    )
    return jobs


def _release(pk, version):
    plan = PersonnelArrangement.objects.filter(pk=pk, kind="RELEASE").first()
    if plan is None:
        return {"status": "STALE"}
    Person.objects.select_for_update(no_key=True).get(pk=plan.person_id)
    plan = PersonnelArrangement.objects.select_for_update().get(pk=pk)
    if plan.version != version or plan.status != "PUBLISHED":
        return {"status": "STALE"}
    if plan.starts_on > schedule_today():
        return {"status": "NOT_DUE"}
    # 当前借调归还前一直占用此人，计划截止日已过也一样；历史补办的借调仍按截止日。
    if (
        PersonnelArrangement.objects.filter(person_id=plan.person_id)
        .filter(
            Q(kind="TRANSFER", status="CONFIRMED")
            | Q(kind="SECONDMENT", status__in=UNRETURNED_SECONDMENT_STATUSES)
            & (LIVE_SECONDMENT | Q(ends_on__gte=schedule_today()))
        )
        .exists()
    ):
        return {"status": "BLOCKED", "error_code": "AWAITING_HANDOVER"}
    data = arrangement_snapshot(plan)
    system_event(f"release_due:{pk}:{version}", "release_due", data, plan.manager_id)
    projects = Project.objects.filter(
        pk__in=active_memberships(plan.person_id).values("project_id")
    ) | Project.objects.filter(
        pk__in=covering_day(
            PersonnelArrangement.objects.filter(
                person_id=plan.person_id, kind="WORK", status__in=["ACTIVE", "ENDED"]
            ),
            schedule_today(),
        ).values("project_id")
    )
    for project in projects:
        try:
            require_work_project(project, schedule_today())
        except (SchedulingConflict, SchedulingVerificationRequired):
            continue
        break
    else:
        system_event(f"release_coordination:{pk}:{version}", "coordination", data, plan.manager_id)
    return {"status": "COMPLETE"}


def _overdue_loan(pk, version):
    """每日北京时间 10:00 后向三方持续发送超期未归还双通道催办；手动归还后次日自动停止。"""
    plan = PersonnelArrangement.objects.filter(pk=pk, kind="SECONDMENT").first()
    if plan is None:
        return {"status": "STALE"}
    Person.objects.select_for_update(no_key=True).get(pk=plan.person_id)
    plan = PersonnelArrangement.objects.select_for_update().get(pk=pk)
    today = schedule_today()
    day_token = _overdue_day_token(today)
    if (
        version not in {plan.version, day_token}
        or plan.status != "ACTIVE"
        or "historical_evidence" in plan.source
    ):
        return {"status": "STALE"}
    if not is_overdue_loan(plan, today) or not _overdue_reminder_due_now():
        return {"status": "NOT_DUE"}
    raw_planned = plan.source.get("planned_ends_on")
    planned = schedule_date(raw_planned) if raw_planned else plan.ends_on
    overdue_days = (today - planned).days
    data = {
        **arrangement_snapshot(plan),
        "original_pm_id": plan.source.get("handling_pm_id") or plan.source.get("original_pm_id"),
        "original_project_id": plan.source.get("handling_project_id")
        or plan.source.get("original_project_id"),
        "planned_ends_on": planned.isoformat(),
        "overdue_days": overdue_days,
        "overdue_date": today.isoformat(),
        "loan_subtype": plan.source.get("loan_subtype", ""),
    }
    system_event(f"loan_overdue:{pk}:{today.isoformat()}", "loan_overdue", data, plan.manager_id)
    return {"status": "COMPLETE"}


def _observation(pk, version):
    if not PersonnelOutputObservation.objects.filter(
        pk=pk, processing_version=version, processed=False
    ).exists():
        return {"status": "STALE"}
    process_personnel_observations([pk], version=version)
    return {"status": "COMPLETE"}


@transaction.atomic
def run_personnel_job(operation, subject_id, version):
    handlers = {
        "transfer": activate_personnel_transfer,
        "start_loan": start_personnel_loan,
        "end_loan": expire_personnel_loan,
        "overdue_loan": _overdue_loan,
        "start_rest": start_intern_rest,
        "expire_planned_rest": expire_planned_intern_rest,
        "resume_rest": resume_intern_rest,
        "observation": _observation,
        "release": _release,
    }
    handler = handlers[operation]
    row, _ = PersonnelScheduleExecution.objects.select_for_update().get_or_create(
        operation=operation, subject_id=subject_id, version=version
    )
    if row.status in {"COMPLETE", "STALE"} or (row.status == "FAILED" and row.failure_count >= 4):
        return {"status": row.status, "error_code": row.error_code}
    try:
        with transaction.atomic():
            result = handler(subject_id, version=version)
    except Exception as exc:
        result = {"status": "FAILED", "error_code": type(exc).__name__[:64]}
    status = result["status"]
    row.status = status if status in {"BLOCKED", "FAILED", "NOT_DUE", "STALE"} else "COMPLETE"
    row.error_code = result.get("error_code", "")
    row.attempts += 1
    if row.status == "FAILED":
        row.failure_count += 1
    row.save(update_fields=["status", "error_code", "attempts", "failure_count", "updated_at"])
    if (
        operation in {"transfer", "resume_rest"}
        and row.status == "BLOCKED"
        and row.error_code in MANAGER_SYNC_BLOCK_REASON_LABELS
    ):
        plan = (
            PersonnelArrangement.objects.select_related("leave_record")
            .filter(pk=subject_id)
            .first()
        )
        if plan is not None:
            origin_pm_id = (
                plan.leave_record.manager_id
                if operation == "resume_rest" and plan.leave_record is not None
                else plan.source.get("handling_pm_id") or plan.source.get("original_pm_id")
            )
            origin_project_id = (
                plan.leave_record.project_id
                if operation == "resume_rest" and plan.leave_record is not None
                else plan.source.get("handling_project_id")
                or plan.source.get("original_project_id")
            )
            system_event(
                f"manager_sync_blocked:{operation}:{subject_id}:{version}:{row.error_code}",
                "manager_sync_blocked",
                {
                    **arrangement_snapshot(plan),
                    "original_pm_id": origin_pm_id,
                    "original_project_id": origin_project_id,
                    "operation": operation,
                    "error_code": row.error_code,
                },
                plan.manager_id,
            )
    if operation == "transfer" and row.status == "BLOCKED" and row.error_code == "AWAITING_RETURN":
        plan = PersonnelArrangement.objects.filter(pk=subject_id, kind="TRANSFER").first()
        if plan is not None:
            blocking = (
                unreturned_secondments(plan.person_id)
                .filter(status="ACTIVE")
                .order_by("starts_on", "pk")
                .first()
            )
            system_event(
                f"transfer_blocked_return:{subject_id}:{version}",
                "transfer_blocked_return",
                {
                    **arrangement_snapshot(plan),
                    "original_pm_id": plan.source.get("handling_pm_id")
                    or plan.source.get("original_pm_id"),
                    "original_project_id": plan.source.get("handling_project_id")
                    or plan.source.get("original_project_id"),
                    "borrowing_pm_id": blocking.manager_id if blocking is not None else None,
                    "borrowing_project_id": blocking.project_id if blocking is not None else None,
                    "blocking_loan_id": blocking.pk if blocking is not None else None,
                    "error_code": "AWAITING_RETURN",
                },
                plan.manager_id,
            )
    return result


@transaction.atomic
def refresh_pending_route(pk):
    plan = PersonnelArrangement.objects.filter(pk=pk, status="PENDING").first()
    if plan is None or "historical_evidence" in plan.source:
        return
    Person.objects.select_for_update(no_key=True).get(pk=plan.person_id)
    plan = PersonnelArrangement.objects.select_for_update().get(pk=pk)
    if plan.status != "PENDING":
        return
    try:
        route = live_route(plan)
        lock_schedule_projects(
            route["handling_project_id"], plan.project_id, plan.source["original_project_id"]
        )
        route = live_route(plan)
        state = [route["handling_project_id"], route["handling_pm_id"]]
    except SchedulingVerificationRequired as exc:
        state = [exc.code]
        route = {}
    previous = plan.source.get(
        "pending_route", [plan.source["original_project_id"], plan.source["original_pm_id"]]
    )
    if previous == state:
        return
    plan.source = {**plan.source, "pending_route": state}
    plan.version += 1
    plan.save(update_fields=["version", "source"])
    system_event(
        f"handling:{pk}:{plan.version}",
        "route_changed" if route else "coordination",
        {**arrangement_snapshot(plan), **route},
        route.get("handling_pm_id"),
    )


def _publish_delivery(model, task, pk, attempt, claimed_at):
    try:
        task.delay(pk, attempt)
    except Exception as exc:
        # A late broker failure must not release a newer worker's reservation.
        error = type(exc).__name__[:64]
        if model is PersonnelScheduleNotice:
            with transaction.atomic():
                event = PersonnelScheduleEvent.objects.select_for_update().get(notices__pk=pk)
                if event.notices.filter(pk=pk, queued_at=claimed_at, attempts=attempt).update(
                    queued_at=None, status="FAILED", attempts=F("attempts") + 1, error_code=error
                ):
                    event.delivery_status = "FAILED"
                    event.attempts += 1
                    event.save(update_fields=["delivery_status", "attempts"])
        else:
            digest_publish_failed(pk, attempt, claimed_at, error)
        logging.getLogger(__name__).error(
            "Personnel delivery publish failed: %s %s %s", model.__name__, pk, type(exc).__name__
        )


@transaction.atomic
def _queue_deliveries(rows, task, now):
    # Claim before publishing so every subsequent beat sees a durable lease,
    # including when workers are backlogged or the broker loses a task.
    claims = list(
        rows.filter(status__in=["PENDING", "FAILED"], attempts__lt=4)
        .filter(Q(queued_at__isnull=True) | Q(queued_at__lte=now - timedelta(minutes=30)))
        .select_for_update(skip_locked=True, of=("self",))
        .values_list("pk", "attempts")
    )
    rows.model.objects.filter(pk__in=[pk for pk, _ in claims]).update(queued_at=now)
    # Lease renewal republishes the same attempt. The first worker to acquire
    # the row lock wins even if the backlog is longer than the lease.
    for pk, attempt in claims:
        transaction.on_commit(partial(_publish_delivery, rows.model, task, pk, attempt, now))
    return len(claims)


def recover_personnel_schedules():
    from ..tasks import (
        deliver_personnel_digest_task,
        deliver_personnel_notice_task,
        run_personnel_job_task,
    )

    for pk in PersonnelArrangement.objects.filter(
        status="PENDING",
        kind__in=["SECONDMENT", "TRANSFER"],
        source__original_project_id__isnull=False,
        source__historical_evidence__isnull=True,
    ).values_list("pk", flat=True):
        try:
            refresh_pending_route(pk)
        except SchedulingConflict as exc:
            if exc.code != "PROJECT_BUSY":
                raise
    cached_coordinators = None

    def get_coordinators():
        nonlocal cached_coordinators
        if cached_coordinators is None:
            cached_coordinators = coordinator_ids()
        return cached_coordinators

    open_cases = list(
        PersonnelOutputCase.objects.filter(closed_at__isnull=True)
        .exclude(reason__in=NON_COVERAGE_CASE_REASONS | DATA_QUALITY_CASE_REASONS)
        .order_by("project_id", "pk")
    )
    backfill_cases = []
    coord_cases_by_project = defaultdict(list)
    for case in open_cases:
        if case.manager_id and case.using_pm_id and case.reason == "UNCOVERED":
            backfill_cases.append(case)
        else:
            coord_cases_by_project[case.project_id].append(case)

    existing_backfill_keys = (
        set(
            PersonnelScheduleEvent.objects.filter(
                event_key__in=[f"case:{case.pk}" for case in backfill_cases]
            ).values_list("event_key", flat=True)
        )
        if backfill_cases
        else set()
    )
    for case in backfill_cases:
        event_key = f"case:{case.pk}"
        if event_key in existing_backfill_keys:
            continue
        with transaction.atomic():
            system_event(
                event_key,
                "backfill_due",
                {
                    "case_id": case.pk,
                    "person_id": case.person_id,
                    "project_id": case.project_id,
                    "manager_id": case.using_pm_id,
                },
                case.using_pm_id,
                coordinators=get_coordinators,
            )

    push_enabled = getattr(settings, "PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED", True)
    if coord_cases_by_project and push_enabled:
        initialized_projects = set(
            SchedulingProjectManagerPeriod.objects.filter(
                project_id__in=coord_cases_by_project.keys(),
                superseded_at__isnull=True,
                evidence__verified=True,
            ).values_list("project_id", flat=True)
        )
        if initialized_projects:
            today_iso = schedule_today().isoformat()
            candidate_case_ids = [
                case.pk for pid in initialized_projects for case in coord_cases_by_project[pid]
            ]
            notified_case_ids = {
                int(key.split(":", 1)[1])
                for key in PersonnelScheduleEvent.objects.filter(
                    event_key__in=[f"case:{pk}" for pk in candidate_case_ids]
                ).values_list("event_key", flat=True)
            }
            summary_events = list(
                PersonnelScheduleEvent.objects.filter(
                    action="coordination",
                    event_key__startswith="case_coordination:",
                ).values_list("event_key", "payload")
            )
            existing_summary_keys = {key for key, _ in summary_events}
            for _, payload in summary_events:
                for cid in payload.get("case_ids") or ():
                    if isinstance(cid, int) and not isinstance(cid, bool):
                        notified_case_ids.add(cid)
            for project_id in sorted(initialized_projects):
                event_key = f"case_coordination:{project_id}:{today_iso}"
                if event_key in existing_summary_keys:
                    continue
                unnotified = [
                    case
                    for case in coord_cases_by_project[project_id]
                    if case.pk not in notified_case_ids
                ]
                if not unnotified:
                    continue
                using_pm_ids = sorted({case.using_pm_id for case in unnotified if case.using_pm_id})
                represented = using_pm_ids[0] if len(using_pm_ids) == 1 else None
                with transaction.atomic():
                    system_event(
                        event_key,
                        "coordination",
                        {
                            "project_id": project_id,
                            "case_ids": [case.pk for case in unnotified],
                            "case_count": len(unnotified),
                            "using_pm_ids": using_pm_ids,
                            "starts_on": today_iso,
                            "summary": True,
                        },
                        represented,
                        coordinators=get_coordinators,
                    )
    for event_id in PersonnelScheduleEvent.objects.filter(delivery_status="PENDING").values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            event = PersonnelScheduleEvent.objects.select_for_update().get(pk=event_id)
            if event.delivery_status == "PENDING":
                prepare_schedule_notices(
                    event, system=is_system_event(event), coordinators=get_coordinators
                )
    jobs = discover_personnel_jobs()
    for key in jobs:
        transaction.on_commit(lambda key=key: run_personnel_job_task.delay(*key))
    notice_qs = PersonnelScheduleNotice.objects.exclude(event__action__in=DIGEST_ACTIONS)
    if not push_enabled:
        notice_qs = notice_qs.exclude(
            Q(event__action="coordination")
            & (
                Q(event__event_key__startswith="case:")
                | Q(event__event_key__startswith="case_coordination:")
            )
        )
    now = timezone.now().astimezone(UTC)
    count = _queue_deliveries(notice_qs, deliver_personnel_notice_task, now)
    if push_enabled:
        count += _queue_deliveries(prepare_daily_digests(now), deliver_personnel_digest_task, now)
    return {"jobs": len(jobs), "notices": count}
