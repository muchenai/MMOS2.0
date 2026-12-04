"""Beat discovers durable business facts. Every worker rechecks the fact under its lock."""

from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from modules.hr.models import Person

from ..models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleExecution,
    PersonnelScheduleNotice,
    Project,
)
from .intern_rests import resume_intern_rest, start_intern_rest
from .personnel_loans import expire_personnel_loan, start_personnel_loan
from .personnel_notices import (
    coordinator_ids,
    is_system_event,
    prepare_schedule_notices,
    system_event,
)
from .personnel_reconciliation import CROSS_PROJECT_HOURS, process_personnel_observations
from .personnel_routing import live_route
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_state import (
    LIVE_SECONDMENT,
    UNRETURNED_SECONDMENT_STATUSES,
    active_memberships,
    arrangement_snapshot,
    covering_day,
    is_overdue_loan,
    lock_schedule_projects,
    require_work_project,
    schedule_today,
)
from .personnel_transfers import activate_personnel_transfer


def discover_personnel_jobs():
    today = schedule_today()
    due = PersonnelArrangement.objects.filter(starts_on__lte=today)
    expired_loans = due.filter(kind="SECONDMENT", status="ACTIVE", ends_on__lt=today)
    rules = [
        ("transfer", due.filter(kind="TRANSFER", status="CONFIRMED")),
        ("start_loan", due.filter(kind="SECONDMENT", status="CONFIRMED")),
        # 只有历史补办的借调按截止日自动结束；当前借调到期后提醒借入方归还。
        ("end_loan", expired_loans.filter(source__has_key="historical_evidence")),
        ("overdue_loan", expired_loans.filter(LIVE_SECONDMENT)),
        ("start_rest", due.filter(kind="LEAVE", status="CONFIRMED")),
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
    """Remind the borrowing side once per loan version; the loan stays held until returned."""
    plan = PersonnelArrangement.objects.filter(pk=pk, kind="SECONDMENT").first()
    if plan is None:
        return {"status": "STALE"}
    Person.objects.select_for_update(no_key=True).get(pk=plan.person_id)
    plan = PersonnelArrangement.objects.select_for_update().get(pk=pk)
    if plan.version != version or plan.status != "ACTIVE" or "historical_evidence" in plan.source:
        return {"status": "STALE"}
    if not is_overdue_loan(plan):
        return {"status": "NOT_DUE"}
    data = {
        **arrangement_snapshot(plan),
        **{
            name: plan.source.get(name)
            for name in ("original_pm_id", "original_project_id", "planned_ends_on")
        },
    }
    system_event(f"loan_overdue:{pk}:{version}", "loan_overdue", data, plan.manager_id)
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


def recover_personnel_schedules():
    from ..tasks import deliver_personnel_notice_task, run_personnel_job_task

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
        PersonnelOutputCase.objects.filter(closed_at__isnull=True).exclude(
            reason=CROSS_PROJECT_HOURS
        )
    )
    existing_case_keys = (
        set(
            PersonnelScheduleEvent.objects.filter(
                event_key__in=[f"case:{case.pk}" for case in open_cases]
            ).values_list("event_key", flat=True)
        )
        if open_cases
        else set()
    )
    for case in open_cases:
        event_key = f"case:{case.pk}"
        if event_key in existing_case_keys:
            continue
        action = (
            "backfill_due"
            if case.manager_id and case.using_pm_id and case.reason == "UNCOVERED"
            else "coordination"
        )
        with transaction.atomic():
            system_event(
                event_key,
                action,
                {
                    "case_id": case.pk,
                    "person_id": case.person_id,
                    "project_id": case.project_id,
                    "manager_id": case.using_pm_id,
                },
                case.using_pm_id,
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
    notices = list(
        PersonnelScheduleNotice.objects.filter(status__in=["PENDING", "FAILED"])
        .filter(attempts__lt=4)
        .values_list("pk", flat=True)
    )
    for pk in notices:
        transaction.on_commit(lambda pk=pk: deliver_personnel_notice_task.delay(pk))
    return {"jobs": len(jobs), "notices": len(notices)}
