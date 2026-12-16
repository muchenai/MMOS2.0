"""Reconcile immutable output snapshots with business-date scheduling evidence."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
from itertools import groupby

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Prefetch, Q
from django.utils import timezone

from modules.hr.models import Person
from modules.iam.services import active_person_id, require_business_permission

from ..models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvidence,
    Project,
    ProjectMember,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    SchedulingProjectManagerPeriod,
)
from .feishu_historical_output_import import HISTORICAL_LOGICAL_SOURCE_ID
from .output_person_types import classify_output_person
from .personnel_loans import _historical_evidence, _historical_project_pm
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_scheduling_state import (
    covering_day,
    covering_secondments,
    management_on,
    require_work_project,
    schedule_date,
    schedule_today,
)
from .personnel_transfers import _verified_work

CROSS_PROJECT_HOURS = "CROSS_PROJECT_HOURS"
SETTLEMENT_EXCEEDS_ATTENDANCE = "SETTLEMENT_EXCEEDS_ATTENDANCE"
OUTPUT_WITHOUT_CLOCKIN = "OUTPUT_WITHOUT_CLOCKIN"
CLOCKIN_WITHOUT_OUTPUT = "CLOCKIN_WITHOUT_OUTPUT"
NON_COVERAGE_CASE_REASONS = frozenset(
    {
        CROSS_PROJECT_HOURS,
        SETTLEMENT_EXCEEDS_ATTENDANCE,
        OUTPUT_WITHOUT_CLOCKIN,
        CLOCKIN_WITHOUT_OUTPUT,
    }
)
# 产出源数据质量或来源失效原因：保留核实案件与禁止误恢复调休，但不作为人员归属协调推送。
DATA_QUALITY_CASE_REASONS = frozenset(
    {
        "UNCONFIRMED",
        "SOURCE_INACTIVE",
        "SOURCE_UNVERIFIED",
        "ZERO_HOURS",
        "MISSING_HOURS",
        "NEGATIVE_HOURS",
        "IDENTITY_UNVERIFIED",
        "FUTURE_ATTENDANCE",
        "WITHDRAWN",
    }
)
_TERMINAL_PROJECT_STATUSES = frozenset(
    {"CLOSED", "DELIVERY_COMPLETED", "ENDED", "VOIDED", "CANCELLED"}
)


def project_manager_on(actor, *, project_id, day):
    personnel_schedule_project(actor, project_id, None, "read")
    day = schedule_date(day)
    try:
        period = _historical_project_pm(project_id, day, day)
    except SchedulingVerificationRequired as exc:
        return {"manager_id": None, "reason": exc.code}
    return {
        "manager_id": period.manager_id,
        "evidence_id": period.evidence_id,
        "period_id": period.pk,
    }


def record_project_pm_change(project, before, actor):
    day = schedule_today()
    periods = SchedulingProjectManagerPeriod.objects.filter(
        project=project, superseded_at__isnull=True
    )
    proof = PersonnelScheduleEvidence.objects.create(
        source_system="project_pm_change",
        source_key=str(project.pk),
        source_version=str(project.version),
        verified=True,
        snapshot={
            "previous_pm_id": before["pm_id"],
            "manager_id": project.pm_id,
            "starts_on": day.isoformat(),
            "actor_id": actor.pk,
            "recorded_at": timezone.now().isoformat(),
        },
    )
    for period in covering_day(periods, day):
        if period.starts_on == day or period.manager_id != before["pm_id"]:
            period.superseded_at = timezone.now()
        else:
            period.ends_on = day - date.resolution
        period.version += 1
        period.save()
    following = periods.filter(starts_on__gt=day).order_by("starts_on").first()
    periods.create(
        project=project,
        manager_id=project.pm_id,
        starts_on=day,
        ends_on=following.starts_on - date.resolution if following else None,
        evidence=proof,
        confirmed_by=actor,
        version=1,
    )
    queue_project_recheck(project.pk, day)


def queue_project_recheck(project_id, day, end=None):
    affected = PersonnelOutputObservation.objects.filter(
        project_id=project_id, current=True, work_date__gte=day
    )
    if end:
        affected = affected.filter(work_date__lte=end)
    affected.update(processed=False, processing_version=F("processing_version") + 1)
    schedule_observations(affected)


def _source_reason(fact):
    if fact.record_kind != "DETAIL":
        return "SUMMARY"
    if (
        not fact.person_id
        or not fact.employee_no
        or fact.external_subject_id
        or fact.external_identity_id
        or fact.person.employee_no != fact.employee_no
        or fact.person.person_type != "INTERNAL"
        or (fact.person_type_snapshot and "source_kind" not in fact.person_type_snapshot)
        or classify_output_person(fact, fact.person.person_type).kind != "internal"
    ):
        return "IDENTITY_UNVERIFIED"
    config = ProjectOutputConfiguration.objects.filter(project_id=fact.project_id).first()
    if (
        not config
        or config.logical_source_id != fact.logical_source_id
        or config.source_status != "CONFIGURED"
    ):
        return "SOURCE_INACTIVE"
    if (
        fact.last_job.status not in {"SUCCEEDED", "PARTIAL"}
        or fact.last_job.project_id != fact.project_id
        or fact.last_job.logical_source_id != fact.logical_source_id
        or not fact.source_record_key
    ):
        return "SOURCE_UNVERIFIED"
    if fact.confirmation_status != "已确认":
        return "UNCONFIRMED"
    if fact.attendance_hours is None:
        return "MISSING_HOURS"
    if fact.attendance_hours == 0:
        return "ZERO_HOURS"
    if fact.attendance_hours < 0:
        return "NEGATIVE_HOURS"
    return ""


def _observation_source_key(fact):
    return sha256(
        f"{fact.project_id}:{len(fact.logical_source_id)}:{fact.logical_source_id}:{fact.source_record_key}".encode()
    ).hexdigest()


def capture_output(fact, *, withdrawal=None, job_id=None):
    """Caller holds Project lock. Publication never acquires a scheduling/person lock."""
    key = _observation_source_key(fact)
    previous = (
        PersonnelOutputObservation.objects.select_related("evidence")
        .filter(source_key=key, current=True)
        .first()
    )
    reason = withdrawal or _source_reason(fact)
    snapshot = {
        "project_id": fact.project_id,
        "person_id": fact.person_id,
        "person_key": fact.person_key,
        "matched_employee_no": fact.employee_no,
        "publication_job_id": fact.last_job_id,
        "fact_id": fact.pk,
        "logical_source_id": fact.logical_source_id,
        "source_record_key": fact.source_record_key,
        "source_config_version": fact.source_version,
        "revision_id": fact.revisions.order_by("-pk").values_list("pk", flat=True).first(),
        "work_date": fact.work_date.isoformat(),
        "attendance_hours": format(fact.attendance_hours, ".6f")
        if fact.attendance_hours is not None
        else None,
        "settlement_hours": format(fact.settlement_hours, ".6f")
        if fact.settlement_hours is not None
        else None,
        "work_type": fact.work_type or "",
        "confirmation_status": fact.confirmation_status,
        "reason": reason,
        "withdrawal_job_id": job_id,
        "record_kind": fact.record_kind,
    }
    volatile = {"source_config_version", "revision_id", "publication_job_id"}
    if previous and all(
        previous.evidence.snapshot.get(k) == v for k, v in snapshot.items() if k not in volatile
    ):
        return previous
    if previous:
        previous.current = False
        previous.save(update_fields=["current"])
        previous.evidence.verified = False
        previous.evidence.save(update_fields=["verified"])
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="project_output",
        source_key=key,
        source_version=str(previous.pk + 1 if previous else 1),
        snapshot=snapshot,
        verified=not reason,
    )
    return PersonnelOutputObservation.objects.create(
        evidence=evidence,
        source_key=key,
        project_id=fact.project_id,
        person_id=fact.person_id,
        work_date=fact.work_date,
        reason=reason,
        previous_person_id=previous.person_id if previous else None,
    )


def capture_withdrawals(facts, job, reason):
    observations = []
    for fact in facts:
        capture_output(fact)
        observations.append(capture_output(fact, withdrawal=reason, job_id=job.pk))
    schedule_observations(observations)


def schedule_observations(observations):
    from ..tasks import run_personnel_job_task

    keys = {(row.pk, row.processing_version) for row in observations if not row.processed}
    for pk, version in sorted(keys):
        transaction.on_commit(
            lambda pk=pk, version=version: run_personnel_job_task.delay("observation", pk, version),
            robust=True,
        )


def capture_project_output(project_id, *, job_id=None):
    facts = ProjectOutputFact.objects.filter(project_id=project_id).select_related(
        "person", "last_job"
    )
    if job_id:
        facts = facts.filter(last_job_id=job_id)
        schedule_observations(capture_output(fact) for fact in facts.iterator())
        return
    # 数据源切换或停用时，只重核当前有效来源事实以及历史上已被观测过的旧来源事实；
    # 未观测的历史导入归档（historical-feishu-output）或旧源不新建 SOURCE_INACTIVE 案件。
    config = (
        ProjectOutputConfiguration.objects.filter(project_id=project_id)
        .only("source_status", "logical_source_id")
        .first()
    )
    active_source_id = (
        config.logical_source_id
        if config
        and config.source_status == "CONFIGURED"
        and config.logical_source_id
        and config.logical_source_id != HISTORICAL_LOGICAL_SOURCE_ID
        else ""
    )
    observed_keys = set(
        PersonnelOutputObservation.objects.filter(project_id=project_id, current=True).values_list(
            "source_key", flat=True
        )
    )
    if not active_source_id and not observed_keys:
        return
    if not observed_keys:
        facts = facts.filter(logical_source_id=active_source_id)
        schedule_observations(capture_output(fact) for fact in facts.iterator())
        return
    selected = []
    for fact in facts.iterator():
        is_active = bool(active_source_id and fact.logical_source_id == active_source_id)
        if is_active or _observation_source_key(fact) in observed_keys:
            selected.append(capture_output(fact))
    if selected:
        schedule_observations(selected)


def reconcile_personnel_output_fact(fact_id):
    with transaction.atomic():
        project_id = ProjectOutputFact.objects.values_list("project_id", flat=True).get(pk=fact_id)
        Project.objects.select_for_update(no_key=True).get(pk=project_id)
        fact = ProjectOutputFact.objects.select_related("person", "last_job").get(pk=fact_id)
        row = capture_output(fact)
    process_personnel_observations([row.pk])
    return row.evidence_id


@transaction.atomic
def reconcile_person_attendance_anomalies(person_id):
    person = Person.objects.select_for_update(no_key=True).filter(pk=person_id).first()
    if person is None:
        return
    refresh_output_cases(person.pk)


def process_personnel_observations(ids, *, version=None):
    from .personnel_rest_corrections import correct_personnel_rests

    groups = {}
    rows = PersonnelOutputObservation.objects.filter(pk__in=ids)
    if version is not None:
        rows = rows.filter(processing_version=version, processed=False)
    unidentified = set(
        PersonnelOutputObservation.objects.filter(
            person_id__isnull=True, source_key__in=rows.values("source_key")
        ).values_list("source_key", flat=True)
    )
    for row in rows.order_by("pk"):
        people = tuple(
            sorted(
                {value for value in (row.person_id, row.previous_person_id) if value is not None}
            )
        )
        # A former unknown identity has no Person lock. Serialize its case by stable source.
        orphan = row.source_key if row.source_key in unidentified else ""
        groups.setdefault((people, orphan, row.processing_version), []).append(row.pk)
    for (people, orphan, generation), pks in groups.items():
        with transaction.atomic():
            for person in (
                Person.objects.select_for_update(no_key=True).filter(pk__in=people).order_by("pk")
            ):
                correct_personnel_rests(person)
                refresh_output_cases(person.pk)
            if orphan:
                PersonnelOutputObservation.objects.select_for_update(no_key=True).filter(
                    source_key=orphan
                ).order_by("pk").first()
                refresh_output_cases(None, source_key=orphan)
            PersonnelOutputObservation.objects.filter(
                pk__in=pks, processing_version=generation
            ).update(processed=True)


def _coverage(row, proof):
    if row.reason:
        return row.reason, None, None
    if row.work_date > schedule_today():
        return "FUTURE_ATTENDANCE", None, None
    try:
        project_pm = _historical_project_pm(row.project_id, row.work_date, row.work_date)
    except SchedulingVerificationRequired as exc:
        return exc.code, None, None
    pm = project_pm.manager_id
    proof.update(
        project_manager_period_id=project_pm.pk, project_manager_evidence_id=project_pm.evidence_id
    )
    try:
        period = management_on(row.person_id, row.work_date)
    except SchedulingVerificationRequired as exc:
        return exc.code, None, pm
    proof.update(
        management_period_id=period.pk,
        management_evidence_id=period.evidence_id,
        classification=period.classification,
    )
    if period.classification == "UNKNOWN":
        return "CLASSIFICATION_UNVERIFIED", period.manager_id, pm
    arrangements = PersonnelArrangement.objects.filter(
        person_id=row.person_id, project_id=row.project_id, manager_id=pm
    )
    # 超过计划截止日但尚未归还的借调，仍覆盖借入项目的出勤。
    covered = (
        covering_secondments(
            arrangements.filter(kind="SECONDMENT", status__in=["ACTIVE", "RETURNED", "ENDED"]),
            row.work_date,
        )
        .filter(
            Q(source__handling_pm_id=period.manager_id)
            | Q(source__handling_pm_id__isnull=True, source__original_pm_id=period.manager_id)
        )
        .first()
    )
    if not covered and period.manager_id == pm:
        covered = next(
            (
                work
                for work in covering_day(
                    arrangements.filter(kind="WORK", status__in=["ACTIVE", "ENDED"]),
                    row.work_date,
                )
                if _verified_work(work)
            ),
            None,
        )
        if covered is None:
            # 同 PM 同日出勤按既有出勤规则处理，不生成跨 PM UNCOVERED 补办案件。
            proof.update(same_pm=True)
            return "", period.manager_id, pm
    if covered:
        proof.update(arrangement_id=covered.pk, arrangement_version=covered.version)
        return "", period.manager_id, pm
    return "UNCOVERED", period.manager_id, pm


def output_coverage(row):
    return _coverage(row, {})


def _assess(row):
    snapshot = {
        "evidence_id": row.evidence_id,
        "person_id": row.person_id,
        "project_id": row.project_id,
        "work_date": row.work_date.isoformat(),
    }
    reason, owner, pm = _coverage(row, snapshot)
    snapshot.update(reason=reason or "COVERED", manager_id=owner, using_pm_id=pm)
    previous = _last_assessment(row)
    if not previous or previous.snapshot != snapshot:
        PersonnelScheduleEvidence.objects.create(
            source_system="personnel_output_review",
            source_key=str(row.pk),
            source_version=str(previous.pk + 1 if previous else 1),
            snapshot=snapshot,
            verified=not reason,
        )
    return reason, owner, pm


def _last_assessment(row):
    return (
        PersonnelScheduleEvidence.objects.filter(
            source_system="personnel_output_review", source_key=str(row.pk)
        )
        .order_by("-pk")
        .first()
    )


def _hours_projects(rows):
    """Each row is the latest revision of a distinct logical-source record."""
    projects = {}
    total = Decimal(0)
    for row in rows:
        if row.person_id and not row.reason and row.evidence.verified:
            projects.setdefault(row.project_id, []).append(row)
            total += Decimal(row.evidence.snapshot["attendance_hours"])
    return projects if len(projects) >= 2 and total > 8 else {}


def _hours_manager(project_id, day):
    try:
        return _historical_project_pm(project_id, day, day).manager_id
    except SchedulingVerificationRequired:
        return None


def hours_case_has_current_manager(case):
    return _hours_manager(case.project_id, case.starts_on) == case.using_pm_id


def current_hours_case_rows(case):
    if case.closed_at or not hours_case_has_current_manager(case):
        return set()
    rows = PersonnelOutputObservation.objects.filter(
        person_id=case.person_id, work_date=case.starts_on, current=True
    ).select_related("evidence")
    return {row.pk for row in _hours_projects(rows).get(case.project_id, [])}


def case_group_key(person_id, reason, case_id):
    if person_id is not None and reason in NON_COVERAGE_CASE_REASONS:
        return f"g:{person_id}:{reason}"
    return f"c:{case_id}"


def current_case_observations(cases):
    """Batch the current observations of an already authorized case queryset."""
    return cases.prefetch_related(
        Prefetch(
            "observations",
            queryset=PersonnelOutputObservation.objects.filter(current=True).select_related(
                "evidence"
            ),
            to_attr="_current_observations",
        )
    )


def has_unrequested_output(case):
    """A mixed case stays actionable while any current uncovered day can still be submitted."""
    expected = (case.reason, case.manager_id, case.using_pm_id)
    return any(
        output_coverage(row) == expected
        and (
            not case.has_pending_request
            or not any(pending_output_requests(row, case.manager_id, case.using_pm_id))
        )
        for row in case._current_observations
    )


def _fact_settlement_map(rows):
    fact_ids = {
        fid
        for row in rows
        if not row.source_key.startswith("clockin:")
        and type(fid := row.evidence.snapshot.get("fact_id")) is int
    }
    if not fact_ids:
        return {}
    return dict(
        ProjectOutputFact.objects.filter(pk__in=fact_ids).values_list("pk", "settlement_hours")
    )


def _is_settlement_exceeds_row(row, fact_settlement):
    if row.source_key.startswith("clockin:"):
        return False
    snap = row.evidence.snapshot
    if snap.get("record_kind") != "DETAIL" or snap.get("withdrawal_job_id") is not None:
        return False
    att_raw = snap.get("attendance_hours")
    if att_raw is None:
        return False
    att = Decimal(str(att_raw))
    fact_id = snap.get("fact_id")
    if type(fact_id) is int and fact_id in fact_settlement:
        live_settle = fact_settlement[fact_id]
        settle = live_settle if live_settle is not None else None
    else:
        settle_raw = snap.get("settlement_hours")
        settle = Decimal(str(settle_raw)) if settle_raw is not None else None
    return settle is not None and settle > att


def preload_clockin_rows(cases):
    """A punch belongs to a project, but output anywhere clears that person's day."""
    from modules.integration.services import clocked_person_days

    candidates = [
        case
        for case in cases
        if case.reason == CLOCKIN_WITHOUT_OUTPUT
        and case.person_id is not None
        and not case.closed_at
    ]
    if not candidates:
        return
    days = clocked_person_days({(case.person_id, case.starts_on) for case in candidates})
    people_by_day = defaultdict(set)
    for person_id, day in days:
        people_by_day[day].add(person_id)
    scope = Q(pk__in=[])
    for day, people in people_by_day.items():
        scope |= Q(work_date=day, person_id__in=people)
    days.difference_update(
        ProjectOutputFact.objects.filter(scope, record_kind="DETAIL")
        .filter(Q(attendance_hours__gt=0) | Q(output_quantity__gt=0))
        .values_list("person_id", "work_date")
        .distinct()
    )
    observations = PersonnelOutputObservation.objects.filter(scope, current=True)
    for person_id, day, snap in observations.exclude(source_key__startswith="clockin:").values_list(
        "person_id", "work_date", "evidence__snapshot"
    ):
        if (person_id, day) not in days:
            continue
        if snap.get("record_kind") == "DETAIL" and snap.get("withdrawal_job_id") is None:
            raw_hours = snap.get("attendance_hours")
            if raw_hours is not None and Decimal(str(raw_hours)) > 0:
                days.discard((person_id, day))
    active = defaultdict(set)
    if days:
        punches = observations.filter(
            source_key__startswith="clockin:", project_id__in={c.project_id for c in candidates}
        ).values_list("person_id", "work_date", "project_id", "pk")
        for person_id, day, project_id, pk in punches:
            if (person_id, day) in days:
                active[person_id, day, project_id].add(pk)
    for case in candidates:
        case._current_clockin_rows = active[case.person_id, case.starts_on, case.project_id]


def _active_person_projects_on(person_id, day):
    found: list[tuple[int, int | None]] = []
    seen: set[int] = set()

    def add(pid, fallback_pm):
        if pid and pid not in seen:
            seen.add(pid)
            found.append((pid, _hours_manager(pid, day) or fallback_pm))

    loans = covering_secondments(
        PersonnelArrangement.objects.filter(
            person_id=person_id,
            kind="SECONDMENT",
            status__in=["ACTIVE", "RETURNED", "ENDED"],
        ),
        day,
    )
    for loan in loans.order_by("pk"):
        add(loan.project_id, loan.manager_id)
    if found:
        return found

    works = covering_day(
        PersonnelArrangement.objects.filter(
            person_id=person_id, kind="WORK", status__in=["ACTIVE", "ENDED"]
        ),
        day,
    )
    for work in works.order_by("pk"):
        if _verified_work(work):
            add(work.project_id, work.manager_id)
    if found:
        return found

    members = (
        ProjectMember.objects.select_related("project")
        .filter(person_id=person_id, member_type="INTERNAL", status="ACTIVE")
        .filter(Q(joined_at__isnull=True) | Q(joined_at__date__lte=day))
        .filter(Q(exited_at__isnull=True) | Q(exited_at__date__gte=day))
        .order_by("pk")
    )
    for member in members:
        add(member.project_id, member.project.pm_id)
    if found:
        return found

    try:
        period = management_on(person_id, day)
    except SchedulingVerificationRequired:
        return found
    proj = (
        Project.objects.filter(pm_id=period.manager_id)
        .exclude(status__in=_TERMINAL_PROJECT_STATUSES)
        .order_by("pk")
        .first()
    )
    if proj is not None:
        add(proj.pk, period.manager_id)
    return found


def current_anomaly_case_rows(case):
    if case.closed_at:
        return set()
    if case.reason == CROSS_PROJECT_HOURS:
        return current_hours_case_rows(case)
    if case.reason == SETTLEMENT_EXCEEDS_ATTENDANCE:
        qs = PersonnelOutputObservation.objects.filter(
            project_id=case.project_id, work_date=case.starts_on, current=True
        ).select_related("evidence")
        qs = qs.filter(person_id=case.person_id) if case.person_id else qs.filter(cases=case)
        rows = list(qs)
        fact_map = _fact_settlement_map(rows)
        return {row.pk for row in rows if _is_settlement_exceeds_row(row, fact_map)}
    if case.person_id is None:
        return set()
    from modules.hr import services as hr_services
    from modules.integration import services as integration_services

    if case.reason == OUTPUT_WITHOUT_CLOCKIN:
        if hr_services.is_person_in_training_on(case.person_id, case.starts_on):
            return set()
        clocked = integration_services.person_month_clocked_days(
            case.person_id, case.starts_on.replace(day=1)
        )
        if clocked is None or case.starts_on in clocked:
            return set()
        rows = [
            row
            for row in PersonnelOutputObservation.objects.filter(
                person_id=case.person_id,
                project_id=case.project_id,
                work_date=case.starts_on,
                current=True,
            )
            .exclude(source_key__startswith="clockin:")
            .select_related("evidence")
            if not row.reason and row.evidence.verified
        ]
        if not rows or all(row.evidence.snapshot.get("work_type") == "培训" for row in rows):
            return set()
        return {row.pk for row in rows}
    if case.reason == CLOCKIN_WITHOUT_OUTPUT:
        if not hasattr(case, "_current_clockin_rows"):
            preload_clockin_rows([case])
        return case._current_clockin_rows
    return set()


def output_case_state(case, *, pending=True):
    if case.closed_at:
        return "CLOSED"
    observations = case._current_observations
    if case.reason in NON_COVERAGE_CASE_REASONS:
        active_rows = current_anomaly_case_rows(case)
        return "OPEN" if any(row.pk in active_rows for row in observations) else "CLOSED"
    expected = (case.reason, case.manager_id, case.using_pm_id)
    state = "CLOSED"
    for row in observations:
        if output_coverage(row) != expected:
            continue
        if not pending:
            return "OPEN"
        state = "OPEN"
        if (
            case.manager_id
            and case.using_pm_id
            and any(pending_output_requests(row, case.manager_id, case.using_pm_id))
        ):
            return "PENDING_CONFIRMATION"
    return state


def _refresh_hours_cases(person_id, rows, previous):
    from .personnel_notices import system_event

    open_cases = {
        (case.starts_on, case.project_id, case.using_pm_id): case
        for case in previous
        if case.reason == CROSS_PROJECT_HOURS
    }
    active = set()
    for day, observations in groupby(rows, key=lambda row: row.work_date):
        for project_id, own_rows in _hours_projects(observations).items():
            pm = _hours_manager(project_id, day)
            case = open_cases.get((day, project_id, pm))
            created = case is None
            if created:
                case = PersonnelOutputCase.objects.create(
                    project_id=project_id,
                    person_id=person_id,
                    reason=CROSS_PROJECT_HOURS,
                    using_pm_id=pm,
                    starts_on=day,
                    ends_on=day,
                )
            case.observations.add(*own_rows)
            if created:
                system_event(
                    f"case:{case.pk}",
                    "cross_project_hours",
                    {
                        "case_id": case.pk,
                        "person_id": person_id,
                        "project_id": project_id,
                        "manager_id": pm,
                        "starts_on": day.isoformat(),
                    },
                    pm,
                )
            active.add(case.pk)
    return active


def _upsert_anomaly_case(open_cases, *, reason, action, person_id, project_id, day, pm, own_rows):
    from .personnel_notices import system_event

    if pm is None:
        pm = Project.objects.filter(pk=project_id).values_list("pm_id", flat=True).first()
    case = open_cases.get((day, project_id, pm))
    created = case is None
    if created:
        case = PersonnelOutputCase.objects.create(
            project_id=project_id,
            person_id=person_id,
            reason=reason,
            using_pm_id=pm,
            starts_on=day,
            ends_on=day,
        )
        open_cases[(day, project_id, pm)] = case
    case.observations.add(*own_rows)
    if created:
        system_event(
            f"case:{case.pk}",
            action,
            {
                "case_id": case.pk,
                "person_id": person_id,
                "project_id": project_id,
                "manager_id": pm,
                "starts_on": day.isoformat(),
            },
            pm,
        )
    return case.pk


def _refresh_settlement_exceeds_cases(person_id, rows, previous):
    fact_map = _fact_settlement_map(rows)
    exceeding = [row for row in rows if _is_settlement_exceeds_row(row, fact_map)]
    if not exceeding:
        return set()
    open_cases = {
        (case.starts_on, case.project_id, case.using_pm_id): case
        for case in previous
        if case.reason == SETTLEMENT_EXCEEDS_ATTENDANCE
    }
    grouped: dict[tuple[date, int], list] = {}
    for row in exceeding:
        grouped.setdefault((row.work_date, row.project_id), []).append(row)
    active = set()
    for (day, project_id), own_rows in grouped.items():
        pm = _hours_manager(project_id, day)
        active.add(
            _upsert_anomaly_case(
                open_cases,
                reason=SETTLEMENT_EXCEEDS_ATTENDANCE,
                action="settlement_exceeds_attendance",
                person_id=person_id,
                project_id=project_id,
                day=day,
                pm=pm,
                own_rows=own_rows,
            )
        )
    return active


def _refresh_output_without_clockin_cases(person_id, rows, previous):
    if person_id is None:
        return set()
    from modules.hr import services as hr_services
    from modules.integration import services as integration_services

    valid_rows = [
        row
        for row in rows
        if not row.source_key.startswith("clockin:") and not row.reason and row.evidence.verified
    ]
    if not valid_rows:
        return set()
    month_cache: dict[date, set[date] | None] = {}
    training_cache: dict[date, bool] = {}
    open_cases = {
        (case.starts_on, case.project_id, case.using_pm_id): case
        for case in previous
        if case.reason == OUTPUT_WITHOUT_CLOCKIN
    }
    grouped: dict[tuple[date, int], list] = {}
    for row in valid_rows:
        grouped.setdefault((row.work_date, row.project_id), []).append(row)
    active = set()
    for (day, project_id), own_rows in grouped.items():
        if all(row.evidence.snapshot.get("work_type") == "培训" for row in own_rows):
            continue
        month_key = day.replace(day=1)
        if month_key not in month_cache:
            month_cache[month_key] = integration_services.person_month_clocked_days(
                person_id, month_key
            )
        clocked = month_cache[month_key]
        if clocked is None or day in clocked:
            continue
        if day not in training_cache:
            training_cache[day] = hr_services.is_person_in_training_on(person_id, day)
        if training_cache[day]:
            continue
        pm = _hours_manager(project_id, day)
        active.add(
            _upsert_anomaly_case(
                open_cases,
                reason=OUTPUT_WITHOUT_CLOCKIN,
                action="output_without_clockin",
                person_id=person_id,
                project_id=project_id,
                day=day,
                pm=pm,
                own_rows=own_rows,
            )
        )
    return active


def _refresh_clockin_without_output_cases(person_id, rows, previous):
    if person_id is None:
        return set()
    from modules.integration import services as integration_services

    clocked_map = integration_services.person_all_clocked_days(person_id)
    active_source_keys: set[str] = set()
    active_cases: set[int] = set()
    if clocked_map:
        output_days = set(
            ProjectOutputFact.objects.filter(person_id=person_id, record_kind="DETAIL")
            .filter(Q(attendance_hours__gt=0) | Q(output_quantity__gt=0))
            .values_list("work_date", flat=True)
        )
        for row in rows:
            if row.source_key.startswith("clockin:"):
                continue
            snap = row.evidence.snapshot
            if snap.get("record_kind") == "DETAIL" and snap.get("withdrawal_job_id") is None:
                raw_hours = snap.get("attendance_hours")
                if raw_hours is not None and Decimal(str(raw_hours)) > 0:
                    output_days.add(row.work_date)
        open_cases = {
            (case.starts_on, case.project_id, case.using_pm_id): case
            for case in previous
            if case.reason == CLOCKIN_WITHOUT_OUTPUT
        }
        today = schedule_today()
        for day, info in sorted(clocked_map.items()):
            if day > today or day in output_days:
                continue
            for project_id, pm in _active_person_projects_on(person_id, day):
                src_key = f"clockin:{project_id}:{person_id}:{day.isoformat()}"
                active_source_keys.add(src_key)
                obs = (
                    PersonnelOutputObservation.objects.select_related("evidence")
                    .filter(source_key=src_key, current=True)
                    .first()
                )
                snapshot = {
                    "project_id": project_id,
                    "person_id": person_id,
                    "work_date": day.isoformat(),
                    "attendance_hours": info.get("hours"),
                    "clockin_status": info.get("status", ""),
                    "read_id": info.get("read_id"),
                    "reason": CLOCKIN_WITHOUT_OUTPUT,
                    "record_kind": "CLOCKIN",
                }
                if obs is None or obs.evidence.snapshot != snapshot:
                    prev_obs = obs
                    if prev_obs is not None:
                        prev_obs.current = False
                        prev_obs.save(update_fields=["current"])
                    evidence = PersonnelScheduleEvidence.objects.create(
                        source_system="feishu_personal_attendance",
                        source_key=src_key,
                        source_version=str(prev_obs.pk + 1 if prev_obs else 1),
                        snapshot=snapshot,
                        verified=False,
                    )
                    obs = PersonnelOutputObservation.objects.create(
                        evidence=evidence,
                        source_key=src_key,
                        project_id=project_id,
                        person_id=person_id,
                        work_date=day,
                        reason=CLOCKIN_WITHOUT_OUTPUT,
                        processed=True,
                    )
                active_cases.add(
                    _upsert_anomaly_case(
                        open_cases,
                        reason=CLOCKIN_WITHOUT_OUTPUT,
                        action="clockin_without_output",
                        person_id=person_id,
                        project_id=project_id,
                        day=day,
                        pm=pm,
                        own_rows=[obs],
                    )
                )
    stale_clockin_obs = PersonnelOutputObservation.objects.filter(
        person_id=person_id, source_key__startswith="clockin:", current=True
    ).exclude(source_key__in=active_source_keys)
    stale_clockin_obs.update(current=False)
    return active_cases


def refresh_output_cases(person_id, *, source_key=None):
    """Serialize under the Person lock. Unidentified rows belong only to their own source."""
    rows = PersonnelOutputObservation.objects.filter(
        person_id=person_id, current=True
    ).select_related("evidence")
    cases = PersonnelOutputCase.objects.filter(person_id=person_id, closed_at__isnull=True)
    if person_id is None:
        rows = rows.filter(source_key=source_key)
        cases = cases.filter(observations__source_key=source_key).distinct()
    previous = list(cases.order_by("pk"))
    rows = list(rows.order_by("work_date", "pk"))
    active = _refresh_hours_cases(person_id, rows, previous) if person_id else set()
    active |= _refresh_settlement_exceeds_cases(person_id, rows, previous)
    active |= _refresh_output_without_clockin_cases(person_id, rows, previous)
    active |= _refresh_clockin_without_output_cases(person_id, rows, previous)
    for row in rows:
        if row.source_key.startswith("clockin:"):
            continue
        reason, owner, pm = _assess(row)
        # 汇总、被替代及已停用/更换的旧产出来源仅保留底层观测与证据失效记录，不新建待核实异常单。
        if reason in {"", "SUMMARY", "REPLACED", "SOURCE_INACTIVE"}:
            continue
        matching = [
            case
            for case in previous
            if (case.project_id, case.reason, case.manager_id, case.using_pm_id)
            == (row.project_id, reason, owner, pm)
            and case.starts_on - date.resolution <= row.work_date <= case.ends_on + date.resolution
        ]
        if matching:
            case = matching[0]
            if row.work_date < case.starts_on or row.work_date > case.ends_on:
                case.starts_on = min(case.starts_on, row.work_date)
                case.ends_on = max(case.ends_on, row.work_date)
                case.save(update_fields=["starts_on", "ends_on"])
            for other in matching[1:]:
                case.observations.add(*other.observations.all())
                case.starts_on = min(case.starts_on, other.starts_on)
                case.ends_on = max(case.ends_on, other.ends_on)
                case.save(update_fields=["starts_on", "ends_on"])
                other.closed_at = timezone.now()
                other.save(update_fields=["closed_at"])
                previous.remove(other)
                active.discard(other.pk)
        else:
            case = PersonnelOutputCase.objects.create(
                person_id=person_id,
                project_id=row.project_id,
                reason=reason,
                manager_id=owner,
                using_pm_id=pm,
                starts_on=row.work_date,
                ends_on=row.work_date,
            )
            previous.append(case)
        case.observations.add(row)
        active.add(case.pk)
    PersonnelOutputCase.objects.filter(
        pk__in=[case.pk for case in previous if case.pk not in active]
    ).update(closed_at=timezone.now())


def pending_output_requests(row, owner, pm):
    # A transfer replaces only its starting management period, even if another
    # independently verified period later names the same PM.
    period = management_on(row.person_id, row.work_date)
    pending = covering_day(
        PersonnelArrangement.objects.filter(
            person_id=row.person_id,
            project_id=row.project_id,
            manager_id=pm,
            source__original_pm_id=owner,
            kind__in=["TRANSFER", "SECONDMENT"],
            status="PENDING",
            starts_on__gte=period.starts_on,
        ),
        row.work_date,
    )
    for request in pending.select_related("project", "person"):
        saved = request.source.get("historical_evidence")
        if saved is not None:
            through = (
                request.ends_on
                if request.kind == "SECONDMENT"
                else date.fromisoformat(request.source["verified_through"])
            )
            try:
                current = _historical_evidence(
                    {
                        "person_id": row.person_id,
                        "project_id": row.project_id,
                        "evidence_ids": [proof["id"] for proof in saved],
                    },
                    (request.starts_on, through),
                )
            except PermissionDenied:
                continue
            if current != saved:
                continue
            if row.work_date > through:
                if (
                    request.person.status != "ACTIVE"
                    or request.person.employment_status != "EMPLOYED"
                ):
                    continue
                try:
                    require_work_project(request.project, schedule_today())
                except (SchedulingConflict, SchedulingVerificationRequired):
                    continue
        yield request.pk


def case_observation_rows():
    # Coverage only needs identity, date and reason. Capture the three displayed
    # evidence fields in that same read without loading the full source snapshot.
    return (
        PersonnelOutputObservation.objects.only(
            "project_id", "person_id", "current", "work_date", "reason", "source_key", "evidence_id"
        )
        .annotate(
            source_version_value=F("evidence__source_version"),
            source_revision_value=F("evidence__snapshot__revision_id"),
            attendance_hours_value=F("evidence__snapshot__attendance_hours"),
            source_employee_no_value=F("evidence__snapshot__matched_employee_no"),
            source_record_key_value=F("evidence__snapshot__source_record_key"),
        )
        .order_by("work_date", "pk")
    )


def _case_findings(case):
    """Evaluate current coverage once for both pagination and the returned evidence."""
    observations = getattr(case, "_ordered_observations", None)
    if observations is None:
        observations = list(case_observation_rows().filter(cases=case))
    anomaly_case = case.reason in NON_COVERAGE_CASE_REASONS
    anomaly_rows = current_anomaly_case_rows(case) if anomaly_case else set()
    findings = []
    for row in observations:
        if anomaly_case and row.current:
            reason = case.reason if row.pk in anomaly_rows else "RESOLVED"
            owner, pm = None, case.using_pm_id
        else:
            reason, owner, pm = output_coverage(row) if row.current else ("SUPERSEDED", None, None)
        resolved = case.closed_at is not None or (reason, owner, pm) != (
            case.reason,
            case.manager_id,
            case.using_pm_id,
        )
        pending = (
            list(pending_output_requests(row, owner, pm)) if not resolved and pm and owner else []
        )
        findings.append((row, reason, resolved, pending))
    return findings


def _case_result(case, *, defer_history=False):
    findings = _case_findings(case)
    open_rows = [row for row, _, resolved, _ in findings if not resolved]
    pending_ids = {pk for _, _, _, pending in findings for pk in pending}
    result = {
        "case_id": case.pk,
        "person_id": case.person_id,
        "project_id": case.project_id,
        "reason": case.reason,
        "manager_id": case.manager_id,
        "using_pm_id": case.using_pm_id,
        "starts_on": case.starts_on.isoformat(),
        "ends_on": case.ends_on.isoformat(),
        "status": "CLOSED" if not open_rows else "PENDING_CONFIRMATION" if pending_ids else "OPEN",
        "evidence_id": (open_rows[0] if open_rows else findings[0][0]).evidence_id,
        "pending_ids": sorted(pending_ids),
        "_findings": findings,
    }
    if not defer_history:
        complete_case_histories([result])
    return result


def complete_case_histories(results):
    rows = [row for result in results for row, *_ in result["_findings"]]
    if not rows:
        return
    # Predecessors belong to the same project, identity, source and business day.
    predecessors = {}
    last = {}
    for pk, project, person, source, day, evidence_id, hours in (
        PersonnelOutputObservation.objects.filter(
            project_id__in={row.project_id for row in rows},
            source_key__in={row.source_key for row in rows},
        )
        .order_by("pk")
        .values_list(
            "pk",
            "project_id",
            "person_id",
            "source_key",
            "work_date",
            "evidence_id",
            "evidence__snapshot__attendance_hours",
        )
    ):
        key = (project, person, source, day)
        predecessors[pk] = last.get(key)
        last[key] = (evidence_id, hours)
    for result in results:
        _attach_case_history(result, predecessors)


def _attach_case_history(result, predecessors):
    findings = result.pop("_findings")
    assessments = {}
    if result["reason"] not in NON_COVERAGE_CASE_REASONS:
        assessments = dict(
            PersonnelScheduleEvidence.objects.filter(
                source_system="personnel_output_review",
                source_key__in=[str(row.pk) for row, _, _, _ in findings],
            )
            .order_by("pk")
            .values_list("source_key", "pk")
        )
    details = []
    for row, reason, resolved, pending in findings:
        previous = predecessors.get(row.pk)
        details.append(
            {
                "assessment_id": assessments.get(str(row.pk)),
                "source_version": row.source_version_value,
                "source_revision_id": row.source_revision_value,
                "previous_evidence_id": previous[0] if previous else None,
                "previous_hours": previous[1] if previous else None,
                "evidence_id": row.evidence_id,
                "work_date": row.work_date.isoformat(),
                "attendance_hours": row.attendance_hours_value,
                "resolved": resolved,
                "pending": bool(pending),
                "current_reason": reason or "COVERED",
                "source_employee_no": str(getattr(row, "source_employee_no_value", "") or ""),
                "source_record_key": str(getattr(row, "source_record_key_value", "") or ""),
            }
        )
    result["details"] = details


def _visible_output_cases(actor, project_id, **filters):
    cases = PersonnelOutputCase.objects.filter(project_id=project_id, **filters)
    try:
        personnel_schedule_project(actor, project_id, None, "read")
        return cases
    except PermissionDenied:
        fresh = active_schedule_actor(actor)
        person_id = active_person_id(fresh)
        if not person_id:
            raise
        require_business_permission(
            fresh, "annotation.read_personnel_schedule", owner_person_id=person_id
        )
        historic = []
        for case in cases.filter(using_pm_id=person_id):
            days = case.observations.values_list("work_date", flat=True).distinct()
            try:
                if all(
                    _historical_project_pm(project_id, day, day).manager_id == person_id
                    for day in days
                ):
                    historic.append(case.pk)
            except SchedulingVerificationRequired:
                continue
        if not historic:
            raise
        return cases.filter(pk__in=historic)


def personnel_output_case(actor, *, project_id, case_id):
    return _case_result(visible_output_case(actor, project_id=project_id, case_id=case_id))


def visible_output_case(actor, *, project_id, case_id):
    return _visible_output_cases(actor, project_id, pk=case_id).get()


def can_read_personnel_output_case(actor, case):
    try:
        return _visible_output_cases(actor, case.project_id, pk=case.pk).exists()
    except PermissionDenied:
        return False


def review_cases(cases):
    rows = cases.order_by("starts_on", "pk").prefetch_related(
        Prefetch("observations", queryset=case_observation_rows(), to_attr="_ordered_observations")
    )
    # An unlinked live warning may appear in coordination, but has no review evidence yet.
    linked = [case for case in rows if case._ordered_observations]
    preload_clockin_rows(linked)
    return linked


def personnel_output_reviews(actor, *, project_id):
    cases = _visible_output_cases(actor, project_id, closed_at__isnull=True)
    return [
        result
        for case in review_cases(cases)
        if (result := _case_result(case))["status"] != "CLOSED"
    ]


def cleanup_historical_source_inactive_cases(*, project_id=None, apply=False):
    """Close open SOURCE_INACTIVE cases caused strictly by historical-feishu-output backfill."""
    from ..models import PersonnelScheduleNotice

    obs_qs = PersonnelOutputObservation.objects.filter(
        current=True,
        reason="SOURCE_INACTIVE",
        evidence__snapshot__logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
    )
    case_qs = PersonnelOutputCase.objects.filter(closed_at__isnull=True, reason="SOURCE_INACTIVE")
    if project_id is not None:
        obs_qs = obs_qs.filter(project_id=project_id)
        case_qs = case_qs.filter(project_id=project_id)
    historical_obs_ids = set(obs_qs.values_list("pk", flat=True))
    case_ids = []
    if historical_obs_ids:
        for case in case_qs.prefetch_related(
            Prefetch(
                "observations",
                queryset=PersonnelOutputObservation.objects.filter(current=True).only("pk"),
                to_attr="_current_obs",
            )
        ).order_by("pk"):
            current_ids = {row.pk for row in case._current_obs}
            if current_ids and current_ids.issubset(historical_obs_ids):
                case_ids.append(case.pk)
    pending_notice_qs = PersonnelScheduleNotice.objects.filter(
        event__event_key__in=[f"case:{pk}" for pk in case_ids],
        status__in=["PENDING", "FAILED"],
    )
    cancelled_notices = pending_notice_qs.count() if case_ids else 0
    if apply and (historical_obs_ids or case_ids):
        with transaction.atomic():
            if historical_obs_ids:
                PersonnelOutputObservation.objects.filter(
                    pk__in=historical_obs_ids, current=True
                ).update(current=False, processed=True)
            if case_ids:
                PersonnelOutputCase.objects.filter(pk__in=case_ids, closed_at__isnull=True).update(
                    closed_at=timezone.now()
                )
                cancelled_notices = pending_notice_qs.update(status="CANCELLED")
    return {
        "applied": bool(apply),
        "project_id": project_id,
        "observation_count": len(historical_obs_ids),
        "case_count": len(case_ids),
        "case_ids": case_ids,
        "cancelled_notice_count": cancelled_notices,
    }
