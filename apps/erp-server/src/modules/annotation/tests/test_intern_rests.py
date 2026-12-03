from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import OperationalError, connections, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    AttendanceResponsibility,
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    ProjectMember,
    ProjectTrial,
    TrialRecommendationRequest,
    TrialResourceCandidate,
    TrialSecondmentRequest,
)
from modules.annotation.use_cases.personnel_scheduling import SchedulingVerificationRequired
from modules.annotation.use_cases.personnel_scheduling_state import day_start, management_on
from modules.audit.models import BusinessOperation
from modules.iam.models import PermissionScope

from .test_personnel_loans import create_hours
from .test_personnel_transfers import TODAY, TOMORROW, initial_roster_row, set_date
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


@pytest.fixture
def intern(roster):
    f = roster
    # 当前办理按人员主库员工类型判断；期间类型只供历史补办和产出核对沿用。
    f.worker.employment_type = "在校实习生"
    f.worker.save(update_fields=["employment_type"])
    f.period.classification = "INTERN"
    f.period.save(update_fields=["classification"])
    for person, actions in (
        (f.original_person, ("leave", "extract")),
        (f.receiver_person, ("extract",)),
        (f.pa_role.person, ("leave", "extract")),
    ):
        for action in actions:
            grant_operation(person, f"annotation.{action}_personnel_schedule", scope="self")
    for person in (f.original_person, f.receiver_person):
        grant_operation(person, "annotation.view_monthly_attendance", scope="self")
    return f


def plan(f, *, starts_on=TODAY, key="leave", actor=None, **updates):
    row = {
        "person_id": f.worker.pk,
        "project_id": f.source.pk,
        "represented_pm_id": f.original_person.pk,
        "starts_on": starts_on,
        **updates,
    }
    return services.plan_intern_rests(actor or f.original, request_key=key, rows=[row])[0]


def start(leave):
    return services.start_intern_rest(leave["result"]["arrangement_id"], version=leave["version"])


def claim(f, leave, *, starts_on=TODAY, local=False, key="claim", actor=None):
    pm = f.original_person if local else f.receiver_person
    row = {
        "person_id": f.worker.pk,
        "project_id": (f.local if local else f.target).pk,
        "represented_pm_id": pm.pk,
        "arrangement_id": leave["arrangement_id"],
        "version": leave["version"],
        "starts_on": starts_on,
    }
    return services.claim_intern_rests(
        actor or (f.original if local else f.receiver), request_key=key, rows=[row]
    )[0]


def resume(claimed):
    return services.resume_intern_rest(
        claimed["result"]["arrangement_id"], version=claimed["version"]
    )


def pool(f):
    return services.available_intern_rests(f.receiver, project_id=f.target.pk)


def intervals(f, month=TODAY, *, actor=None, project=None):
    return services.personnel_rest_intervals(
        actor or f.original, project_id=(project or f.source).pk, person_id=f.worker.pk, month=month
    )


@pytest.fixture
def trial_secondment(intern):
    f = intern
    f.local.status = "TRIAL"
    f.local.save(update_fields=["status"])
    trial = ProjectTrial.objects.create(project=f.local, status="IN_PROGRESS")
    recommendation = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool="OTHER_PROJECT",
        status="SUCCEEDED",
        requested_by=f.original,
        idempotency_key="trial-candidates",
    )
    candidate = TrialResourceCandidate.objects.create(
        recommendation_request=recommendation,
        person=f.worker,
        source_pool="OTHER_PROJECT",
        source_project=f.source,
        stable_subject_key=f"person:{f.worker.pk}",
        display_name_snapshot=f.worker.name,
    )
    return TrialSecondmentRequest.objects.create(
        trial=trial,
        candidate=candidate,
        person=f.worker,
        source_project=f.source,
        requested_by=f.original,
        idempotency_key="trial-secondment",
    )


def approve_trial_secondment(request):
    return services.apply_secondment_result(
        request.pk, {"result_key": "trial-approved", "status": "APPROVED"}
    )


@pytest.mark.parametrize("employment_type", ["在校实习生", "往届实习生", "INTERN"])
def test_future_rest_keeps_projects_until_due_and_snapshots_former_pm(
    intern, monkeypatch, employment_type
):
    f = intern
    f.worker.employment_type = employment_type
    f.worker.save(update_fields=["employment_type"])
    planned = plan(f, starts_on=TOMORROW, actor=f.pa)
    assert planned["result"]["status"] == "CONFIRMED"
    assert start(planned)["status"] == "NOT_DUE"
    assert pool(f) == intervals(f) == []
    assert ProjectMember.objects.filter(person=f.worker, status="ACTIVE").count() == 2
    set_date(monkeypatch, TOMORROW)
    active = start(planned)
    assert active["status"] == "ACTIVE"
    assert active["manager_id"] == f.original_person.pk
    assert ProjectMember.objects.filter(person=f.worker, status="EXITED").count() == 2
    assert all(
        value.date() == TODAY
        for value in ProjectMember.objects.filter(person=f.worker).values_list(
            "exited_at", flat=True
        )
    )
    assert management_on(f.worker.pk, TODAY).pk == f.period.pk
    with pytest.raises(SchedulingVerificationRequired, match="MANAGEMENT_UNVERIFIED"):
        management_on(f.worker.pk, TOMORROW)
    assert [row["arrangement_id"] for row in pool(f)] == [active["arrangement_id"]]
    event = PersonnelScheduleEvent.objects.get(action="rest_started")
    assert (event.actor_id, event.represented_pm_id) == (f.pa.pk, f.original_person.pk)
    assert event.payload["original_pm_id"] == f.original_person.pk
    audit = BusinessOperation.objects.get(action="personnel_schedule.rest_started")
    assert audit.after["evidence_id"] == event.payload["evidence_id"]
    # 调休记录的类型证据指向办理当时人员主库的员工类型。
    rest_evidence = PersonnelScheduleEvidence.objects.get(pk=event.payload["evidence_id"])
    assert rest_evidence.snapshot["classification"] == "INTERN"
    employment = PersonnelScheduleEvidence.objects.get(
        pk=rest_evidence.snapshot["classification_evidence_id"]
    )
    assert (employment.source_system, employment.source_key, employment.source_version) == (
        "hr_employment_type",
        str(f.worker.pk),
        employment_type,
    )
    assert employment.snapshot == {
        "employment_source_value": employment_type,
        "classification": "INTERN",
    }
    assert start(planned)["status"] == "STALE"


@pytest.mark.parametrize(
    ("employment_type", "period_classification", "error_code"),
    [
        # 兼职协议不能单独认定实习生；期间里记过实习生也不再作数。
        ("PART_TIME", "INTERN", "CLASSIFICATION_UNVERIFIED"),
        ("兼职劳务", "INTERN", "CLASSIFICATION_UNVERIFIED"),
        ("", "INTERN", "CLASSIFICATION_UNVERIFIED"),
        ("FULL_TIME", "INTERN", "CLASSIFICATION_INELIGIBLE"),
    ],
)
def test_rest_follows_person_master_employment_type_not_period(
    intern, employment_type, period_classification, error_code
):
    f = intern
    f.worker.employment_type = employment_type
    f.worker.save(update_fields=["employment_type"])
    f.period.classification = period_classification
    f.period.save(update_fields=["classification"])
    assert plan(f)["error_code"] == error_code
    assert not PersonnelArrangement.objects.filter(person=f.worker, kind="LEAVE").exists()


def test_intern_employment_type_can_rest_even_if_period_recorded_unknown(intern):
    f = intern
    f.period.classification = "UNKNOWN"
    f.period.save(update_fields=["classification"])
    assert plan(f)["status"] == "SUCCEEDED"


def test_claim_blocks_pool_immediately_and_resumes_only_on_due_date(intern, monkeypatch):
    f = intern
    active = start(plan(f))
    planned_resume = claim(f, active, starts_on=TOMORROW)
    assert planned_resume["result"]["status"] == "CONFIRMED"
    assert pool(f) == []
    assert claim(f, active, local=True, key="other")["error_code"] == "VERSION_CONFLICT"
    assert claim(f, active, starts_on=TOMORROW) == planned_resume
    assert resume(planned_resume)["status"] == "NOT_DUE"
    projection = intervals(f)[0]
    assert projection["starts_on"] == TODAY.isoformat()
    assert projection["ends_before"] is None
    assert projection["planned_resume_on"] == TOMORROW.isoformat()
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()
    set_date(monkeypatch, TOMORROW)
    restored = resume(planned_resume)
    assert restored["status"] == "ACTIVE"
    assert resume(planned_resume)["status"] == "STALE"
    assert management_on(f.worker.pk, TOMORROW).manager_id == f.receiver_person.pk
    member = ProjectMember.objects.get(person=f.worker, status="ACTIVE")
    assert (member.project_id, member.project_role, member.work_type) == (f.target.pk, "", "")
    assert intervals(f)[0]["ends_before"] == TOMORROW.isoformat()
    rest = PersonnelArrangement.objects.get(pk=active["arrangement_id"])
    assert rest.status == "RESTORED"
    assert rest.restored_on == TOMORROW
    assert rest.manager_id == f.original_person.pk


def test_same_day_roster_rest_and_resume_preserves_period_without_rest_days(intern):
    f = intern
    f.period.delete()
    PersonnelArrangement.objects.filter(person=f.worker, project=f.source, kind="WORK").delete()
    confirmed = services.confirm_personnel_roster(
        f.original,
        request_key="same-day-roster",
        rows=[
            {
                "person_id": f.worker.pk,
                "represented_pm_id": f.original_person.pk,
                "starts_on": TODAY,
                "evidence": {
                    "source_system": "roster",
                    "source_key": "same-day",
                    "source_version": "1",
                    "snapshot": {"roster_row": "same-day"},
                },
                "projects": [
                    {
                        "project_id": f.source.pk,
                        "manager_id": f.original_person.pk,
                        "starts_on": TODAY,
                    }
                ],
            }
        ],
    )[0]
    assert confirmed["status"] == "SUCCEEDED"
    period_id = confirmed["result"]["management_period_id"]
    hours = create_hours(f, f.target, "3")
    active = start(plan(f))
    with pytest.raises(SchedulingVerificationRequired, match="MANAGEMENT_UNVERIFIED"):
        management_on(f.worker.pk, TODAY)
    assert resume(claim(f, active))["status"] == "ACTIVE"
    period = PersonnelManagementPeriod.objects.get(pk=period_id)
    assert period.superseded_at is not None
    assert period.evidence_id == confirmed["result"]["evidence_id"]
    assert period.manager_id == f.original_person.pk
    assert management_on(f.worker.pk, TODAY).manager_id == f.receiver_person.pk
    with pytest.raises(SchedulingVerificationRequired, match="MANAGEMENT_UNVERIFIED"):
        management_on(f.worker.pk, TODAY - timedelta(days=1))
    hours.refresh_from_db()
    assert hours.attendance_hours == Decimal(3)
    assert intervals(f) == []
    assert not PersonnelArrangement.objects.filter(
        person=f.worker, project=f.source, kind="WORK", ends_on__isnull=True
    ).exists()
    grant_operation(f.receiver_person, "annotation.leave_personnel_schedule", scope="self")
    assert (
        plan(
            f,
            actor=f.receiver,
            key="next-rest",
            project_id=f.target.pk,
            represented_pm_id=f.receiver_person.pk,
        )["status"]
        == "SUCCEEDED"
    )


@pytest.mark.parametrize(
    ("duration", "day_offset", "error_code"),
    [
        (3, -1, "MANAGEMENT_PERIOD_OVERLAP"),
        (3, 0, "REST_OCCUPIED"),
        (3, 2, "REST_OCCUPIED"),
        (3, 3, "MANAGEMENT_PERIOD_OVERLAP"),
        (0, 0, "MANAGEMENT_PERIOD_OVERLAP"),
    ],
)
def test_initial_roster_protects_actual_rest_days(
    intern, settings, monkeypatch, duration, day_offset, error_code
):
    f = intern
    pmo, pmo_person = create_ready_actor(settings, suffix="rest-roster-pmo")
    grant_operation(pmo_person, "annotation.view_project", scope="all")
    grant_operation(pmo_person, "annotation.confirm_personnel_schedule", scope="all")
    restoration_day = TODAY + timedelta(days=duration)
    claimed = claim(f, start(plan(f)), starts_on=restoration_day)
    set_date(monkeypatch, restoration_day)
    assert resume(claimed)["status"] == "ACTIVE"

    day = TODAY + timedelta(days=day_offset)
    row = {
        **initial_roster_row(f, starts_on=day),
        "ends_on": day,
        "projects": [],
    }
    result = services.confirm_personnel_roster(pmo, request_key="rest-roster", rows=[row])[0]

    assert result["error_code"] == error_code
    if error_code == "REST_OCCUPIED":
        with pytest.raises(SchedulingVerificationRequired, match="MANAGEMENT_UNVERIFIED"):
            management_on(f.worker.pk, day)


@pytest.mark.parametrize("history", ["active-member", "exited-member", "verified-work"])
def test_delayed_rest_leaves_later_project_facts_and_remains_cancellable(
    intern, trial_secondment, monkeypatch, history
):
    f = intern
    planned = plan(f)
    monkeypatch.setattr(timezone, "now", lambda: day_start(TOMORROW) + timedelta(hours=1))
    if history == "verified-work":
        PersonnelArrangement.objects.create(
            project=f.target,
            person=f.worker,
            actor=f.receiver,
            manager=f.receiver_person,
            kind="WORK",
            status="ENDED",
            starts_on=TOMORROW,
            ends_on=TOMORROW,
            source={"evidence_id": f.evidence.pk},
        )
    else:
        result = approve_trial_secondment(trial_secondment)
        if history == "exited-member":
            ProjectMember.objects.filter(pk=result["project_member_id"]).update(
                status="EXITED", exited_at=timezone.now() + timedelta(hours=1)
            )
    members = f.worker.project_members.order_by("pk")
    work = PersonnelArrangement.objects.filter(person=f.worker, kind="WORK").order_by("pk")
    members_before = list(members.values())
    work_before = list(work.values())
    evidence_count = PersonnelScheduleEvidence.objects.count()
    set_date(monkeypatch, TOMORROW + timedelta(days=1))

    result = start(planned)

    assert result == {
        "status": "BLOCKED",
        "version": planned["version"],
        "error_code": (
            "FUTURE_PROJECT_WORK" if history == "verified-work" else "FUTURE_PROJECT_MEMBERSHIP"
        ),
    }
    assert list(members.values()) == members_before
    assert list(work.values()) == work_before
    assert PersonnelScheduleEvidence.objects.count() == evidence_count
    assert management_on(f.worker.pk, TOMORROW).pk == f.period.pk
    assert pool(f) == intervals(f) == []
    assert not PersonnelScheduleEvent.objects.filter(action="rest_started").exists()
    cancelled = services.cancel_intern_rests(
        f.original,
        request_key="cancel-delayed-rest",
        rows=[
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": planned["result"]["arrangement_id"],
                "version": planned["version"],
            }
        ],
    )[0]
    assert cancelled["result"]["status"] == "CANCELLED"


@pytest.mark.django_db(transaction=True)
def test_trial_approval_waits_for_person_lock_then_respects_rest_occupation(
    intern, trial_secondment
):
    f = intern
    planned = plan(f)

    def approve_with_lock_timeout():
        connection = connections["default"]
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '500ms'")
                return approve_trial_secondment(trial_secondment)
        except OperationalError as exc:
            return exc.__cause__.sqlstate
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as executor, transaction.atomic():
        active = start(planned)
        assert active["status"] == "ACTIVE"
        assert executor.submit(approve_with_lock_timeout).result(timeout=10) == "55P03"

    with pytest.raises(HttpError, match="调休") as exc:
        approve_trial_secondment(trial_secondment)
    assert exc.value.status_code == 409
    claimed = claim(f, active)
    with pytest.raises(HttpError, match="调休"):
        approve_trial_secondment(trial_secondment)
    trial_secondment.refresh_from_db()
    assert trial_secondment.status == "PENDING"
    assert trial_secondment.project_member_id is None
    assert resume(claimed)["status"] == "ACTIVE"
    assert approve_trial_secondment(trial_secondment)["status"] == "APPROVED"


@pytest.mark.django_db(transaction=True)
def test_two_pms_only_one_claims_same_rest(intern):
    f = intern
    active = start(plan(f))
    barrier = Barrier(2)

    def try_claim(local):
        try:
            barrier.wait(timeout=10)
            return claim(f, active, local=local, starts_on=TOMORROW)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(try_claim, (False, True)))
    assert {result["status"] for result in results} == {"SUCCEEDED", "FAILED"}
    assert [result["error_code"] for result in results if result["status"] == "FAILED"] == [
        "VERSION_CONFLICT"
    ]
    assert PersonnelArrangement.objects.filter(kind="EXTRACT", occupies_leave=True).count() == 1
    assert PersonnelScheduleEvent.objects.filter(action="rest_claimed").count() == 1


def test_activation_failure_rolls_back_ownership_relationships_and_evidence(intern, monkeypatch):
    f = intern
    planned = plan(f)
    from modules.annotation.use_cases import intern_rests

    def fail(*args, **kwargs):
        raise RuntimeError("audit insert failed")

    evidence_count = PersonnelScheduleEvidence.objects.count()
    with monkeypatch.context() as patch:
        patch.setattr(intern_rests, "record_arrangement_change", fail)
        with pytest.raises(RuntimeError, match="audit insert failed"):
            start(planned)
    assert management_on(f.worker.pk, TODAY).pk == f.period.pk
    assert ProjectMember.objects.filter(person=f.worker, status="ACTIVE").count() == 2
    assert PersonnelScheduleEvidence.objects.count() == evidence_count
    assert start(planned)["status"] == "ACTIVE"


def test_resume_failure_preserves_claim_for_retry(intern, monkeypatch):
    f = intern
    claimed = claim(f, start(plan(f)))
    from modules.annotation.use_cases import intern_rests

    def fail(*args, **kwargs):
        raise RuntimeError("audit insert failed")

    evidence_count = PersonnelScheduleEvidence.objects.count()
    with monkeypatch.context() as patch:
        patch.setattr(intern_rests, "record_arrangement_change", fail)
        with pytest.raises(RuntimeError, match="audit insert failed"):
            resume(claimed)
    assert not PersonnelManagementPeriod.objects.filter(
        person=f.worker, manager=f.receiver_person
    ).exists()
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()
    assert PersonnelScheduleEvidence.objects.count() == evidence_count
    assert pool(f) == []
    assert resume(claimed)["status"] == "ACTIVE"


def test_leaving_blocks_activation_and_resume_but_allows_cancellation(intern):
    f = intern
    planned = plan(f)
    f.worker.employment_status = "LEAVING"
    f.worker.save(update_fields=["employment_status"])
    assert start(planned)["error_code"] == "PERSON_INELIGIBLE"
    original = {
        "person_id": f.worker.pk,
        "project_id": f.source.pk,
        "represented_pm_id": f.original_person.pk,
        "arrangement_id": planned["result"]["arrangement_id"],
        "version": planned["version"],
    }
    result = services.cancel_intern_rests(f.original, request_key="cancel", rows=[original])[0]
    assert result["result"]["status"] == "CANCELLED"
    f.worker.employment_status = "EMPLOYED"
    f.worker.save(update_fields=["employment_status"])
    active = start(plan(f, key="second"))
    claimed = claim(f, active)
    f.worker.employment_status = "LEAVING"
    f.worker.save(update_fields=["employment_status"])
    assert resume(claimed)["error_code"] == "PERSON_INELIGIBLE"
    target = {
        **original,
        "project_id": f.target.pk,
        "represented_pm_id": f.receiver_person.pk,
        "arrangement_id": claimed["result"]["arrangement_id"],
        "version": claimed["version"],
    }
    result = services.cancel_intern_rest_claims(f.receiver, request_key="cancel", rows=[target])[0]
    assert result["result"]["status"] == "CANCELLED"
    rest = PersonnelArrangement.objects.get(pk=active["arrangement_id"])
    assert rest.status == "ACTIVE"
    assert pool(f) == []


def test_attendance_projection_references_submitted_and_effective_rows_without_writing(intern):
    f = intern
    stamp = timezone.now()
    month = AttendanceMonth.objects.create(owner_pm=f.original_person, month=TODAY.replace(day=1))

    def change(record=month, status="APPLIED", **fields):
        return AttendanceMonthChange.objects.create(
            month=record,
            actor=f.original,
            submitted_at=stamp,
            idempotency_key=uuid4(),
            status=status,
            **fields,
        )

    def submitted(
        source, ordinal=1, *, project=None, department=None, person=None, action="UPSERT"
    ):
        return AttendanceMonthRow.objects.create(
            change=source,
            ordinal=ordinal,
            person=person or f.worker,
            project=None if department else project or f.source,
            department=department,
            action=action,
            values={"attendance_days": "12"},
        )

    read = {"read_at": stamp.isoformat()}
    row = submitted(change(source_snapshot=read))
    effective = AttendanceMonthEffective.objects.create(
        project=f.source,
        month=month,
        person=f.worker,
        row=row,
        values=row.values,
        submitted_at=stamp,
        effective_at=stamp,
    )
    # Approval is distinct from a completed source read. A rejected submission still has
    # historical evidence, unlike failed/never-read changes and synthetic removals.
    rejected = submitted(change(status="REJECTED", source_snapshot=read))
    submitted(change(status="FAILED"))
    submitted(change(status="CANCELLED"))
    submitted(change(status="REJECTED"))
    submitted(change(status="REJECTED", source_snapshot={"read_at": None}))
    submitted(rejected.change, 2, department=f.original_person.organization)
    submitted(rejected.change, 3, project=f.target)
    submitted(rejected.change, 4, person=f.original_person)
    removal = submitted(change(source_snapshot=read), action="REMOVE")
    local_row = submitted(change(kind="ROSTER", confirmed_at=stamp))
    migrated = submitted(change(kind="MIGRATION"))
    other = AttendanceMonth.objects.create(owner_pm=f.receiver_person, month=month.month)
    hidden = submitted(change(record=other, source_snapshot=read))
    AttendanceMonthEffective.objects.create(
        project=f.source,
        month=other,
        person=f.worker,
        row=hidden,
        values=hidden.values,
        submitted_at=stamp,
        effective_at=stamp,
    )
    earlier = AttendanceMonth.objects.create(
        owner_pm=f.original_person, month=month.month - timedelta(days=31)
    )
    submitted(change(record=earlier, source_snapshot=read))
    active = start(plan(f))
    found = intervals(f)[0]
    assert found["arrangement_id"] == active["arrangement_id"]
    assert found["affected_starts_on"] == TODAY.isoformat()
    assert found["affected_ends_on"] == TODAY.isoformat()
    assert found["settlement_status"] == "UNVERIFIED"
    assert found["submitted_row_ids"] == [row.pk, rejected.pk, local_row.pk, migrated.pk]
    assert found["effective_row_ids"] == [effective.row_id]
    assert found["review_required"]
    effective.refresh_from_db()
    assert effective.values == {"attendance_days": "12"}
    AttendanceMonthEffective.objects.filter(pk=effective.pk).update(row=removal, is_removed=True)
    after_removal = intervals(f)[0]
    assert after_removal["effective_row_ids"] == []
    assert after_removal["submitted_row_ids"] == found["submitted_row_ids"]
    other_scope = AttendanceResponsibility.objects.create(
        owner_pm=f.receiver_person, project=f.source, from_month=month.month
    )
    other_scope.pa_delegates.add(f.original_person)
    delegated = intervals(f)[0]
    assert delegated["submitted_row_ids"] == [*found["submitted_row_ids"], hidden.pk]
    assert delegated["effective_row_ids"] == [hidden.pk]
    with pytest.raises(PermissionDenied):
        intervals(f, actor=f.receiver)
    assert intervals(f, actor=f.receiver, project=f.target) == []


@pytest.mark.parametrize("has_history", [False, True])
def test_historical_rest_evidence_requires_global_access_to_clear_review(intern, has_history):
    f = intern
    start(plan(f))
    expected_ids = []
    if has_history:
        month = AttendanceMonth.objects.create(
            owner_pm=f.receiver_person, month=TODAY.replace(day=1)
        )
        stamp = timezone.now()
        change = AttendanceMonthChange.objects.create(
            month=month,
            actor=f.receiver,
            submitted_at=stamp,
            idempotency_key=uuid4(),
            kind="MIGRATION",
            status="APPLIED",
        )
        row = AttendanceMonthRow.objects.create(
            change=change, ordinal=1, person=f.worker, project=f.source
        )
        AttendanceMonthEffective.objects.create(
            month=month,
            person=f.worker,
            project=f.source,
            row=row,
            submitted_at=stamp,
            effective_at=stamp,
        )
        expected_ids = [row.pk]
    scoped = intervals(f)[0]
    assert scoped["submitted_row_ids"] == scoped["effective_row_ids"] == []
    assert scoped["review_required"]
    PermissionScope.objects.filter(
        person=f.original_person, permission__codename="view_monthly_attendance"
    ).update(scope="all")
    grant_operation(f.original_person, "annotation.view_attendance_month_summary", scope="all")
    full = intervals(f)[0]
    assert full["submitted_row_ids"] == full["effective_row_ids"] == expected_ids
    assert full["review_required"] is has_history


def test_rest_preserves_independently_verified_finite_work(intern):
    f = intern
    work = PersonnelArrangement.objects.get(person=f.worker, project=f.extra, kind="WORK")
    work.ends_on = TOMORROW
    work.source = {"evidence_id": f.evidence.pk}
    work.save(update_fields=["ends_on", "source"])
    assert start(plan(f))["status"] == "ACTIVE"
    work.refresh_from_db()
    assert work.ends_on == TOMORROW
    assert work.source == {"evidence_id": f.evidence.pk}
    assert not ProjectMember.objects.filter(
        person=f.worker, project=f.extra, status="ACTIVE"
    ).exists()


def test_resume_keeps_existing_verified_target_work_and_starts_continuation_after_it(intern):
    f = intern
    historical = PersonnelArrangement.objects.create(
        person=f.worker,
        project=f.target,
        manager=f.receiver_person,
        actor=f.receiver,
        kind="WORK",
        status="ENDED",
        starts_on=TODAY,
        ends_on=TODAY,
        source={"evidence_id": f.evidence.pk},
    )
    claimed = claim(f, start(plan(f)))
    restored = resume(claimed)
    assert restored["status"] == "ACTIVE"
    historical.refresh_from_db()
    assert (historical.starts_on, historical.ends_on, historical.source) == (
        TODAY,
        TODAY,
        {"evidence_id": f.evidence.pk},
    )
    assert PersonnelArrangement.objects.get(pk=restored["target_work_id"]).starts_on == TOMORROW


def test_future_rest_is_outside_extract_scope_until_it_enters_pool(intern):
    planned = plan(intern, starts_on=TOMORROW)
    result = claim(intern, planned["result"], starts_on=TOMORROW)
    assert (result["error_code"], result["version"]) == ("FORBIDDEN", 0)


def test_claim_replay_rechecks_live_target_project_permission(intern):
    f = intern
    active = start(plan(f))
    accepted = claim(f, active)
    assert accepted["status"] == "SUCCEEDED"
    assert resume(accepted)["status"] == "ACTIVE"
    assert claim(f, active) == accepted
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    assert claim(f, active)["error_code"] == "FORBIDDEN"


def test_attendance_review_ids_require_attendance_scope(intern):
    f = intern
    start(plan(f))
    PermissionScope.objects.filter(
        person=f.original_person, permission__codename="view_monthly_attendance"
    ).delete()
    with pytest.raises(PermissionDenied):
        intervals(f)
