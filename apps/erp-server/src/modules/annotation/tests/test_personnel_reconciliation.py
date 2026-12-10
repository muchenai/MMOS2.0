from datetime import timedelta

import pytest

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    ProjectOutputConfiguration,
    ProjectOutputFact,
)

from .test_intern_rests import claim, plan, pool, start
from .test_intern_rests import intern as intern
from .test_personnel_loans import create_hours
from .test_personnel_loans import historical as historical
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_transfers import TODAY, decision_row, set_date
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def configure(f):
    ProjectOutputConfiguration.objects.update_or_create(
        project=f.target,
        defaults={
            "source_status": "CONFIGURED",
            "logical_source_id": "time-source",
            "updated_by": f.receiver,
        },
    )


def publish(fact):
    services.reconcile_personnel_output_fact(fact.pk)
    return services.personnel_output_reviews


@pytest.mark.parametrize(
    ("hours", "status", "reason"),
    [
        ("0", "已确认", "ZERO_HOURS"),
        (None, "已确认", "MISSING_HOURS"),
        ("-1", "已确认", "NEGATIVE_HOURS"),
        ("3", "待确认", "UNCONFIRMED"),
    ],
)
def test_invalid_source_never_ends_rest(intern, hours, status, reason):
    f = intern
    configure(f)
    leave = start(plan(f))
    fact = create_hours(f, f.target, hours)
    fact.confirmation_status = status
    fact.save()
    reviews = publish(fact)(f.receiver, project_id=f.target.pk)
    assert reviews[0]["reason"] == reason
    assert PersonnelArrangement.objects.get(pk=leave["arrangement_id"]).restored_on is None


def test_overdue_unreturned_loan_covers_borrowing_project_attendance(loan_roster, monkeypatch):
    from modules.annotation.models import SchedulingProjectManagerPeriod

    from . import test_personnel_loans as loans
    from .test_personnel_transfers import TOMORROW, release

    f = loan_roster
    configure(f)
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        starts_on=TODAY,
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    active = loans.start(loans.decide(f, loans.request(f, release(f, starts_on=TODAY))))
    overdue_day = TOMORROW + timedelta(days=1)
    set_date(monkeypatch, overdue_day)
    # 超过计划截止日但未归还时此人仍在借入项目，当天出勤不应判为缺流程。
    reviews = publish(create_hours(f, f.target, "3", day=overdue_day))
    assert reviews(f.receiver, project_id=f.target.pk) == []
    observation = PersonnelOutputObservation.objects.get(
        person_id=f.worker.pk, work_date=overdue_day
    )
    assert observation.processed
    assert PersonnelArrangement.objects.get(pk=active["arrangement_id"]).status == "ACTIVE"


@pytest.mark.parametrize(("work_offset", "activation_delay"), [(0, 0), (1, 2)])
def test_rest_activation_reconciles_previously_processed_attendance(
    intern, monkeypatch, work_offset, activation_delay
):
    f = intern
    configure(f)
    planned = plan(f) if activation_delay else None
    work_day = TODAY + timedelta(days=work_offset)
    set_date(monkeypatch, work_day)
    fact = create_hours(f, f.target, "3", day=work_day)
    publish(fact)
    observation = PersonnelOutputObservation.objects.get(person_id=f.worker.pk, work_date=work_day)
    assert observation.processed and observation.evidence.verified
    if planned is None:
        planned = plan(f)
    set_date(monkeypatch, TODAY + timedelta(days=activation_delay))

    leave_id = planned["result"]["arrangement_id"]
    job = ("start_rest", leave_id, planned["version"])
    result = services.run_personnel_job(*job)

    leave = PersonnelArrangement.objects.get(pk=leave_id)
    assert leave.status == "RESTORED"
    assert leave.restored_on == work_day
    assert leave.restoration_evidence_id == observation.evidence_id
    assert (result["status"], result["version"]) == (leave.status, leave.version)
    assert pool(f) == []
    assert not PersonnelArrangement.objects.filter(person=f.worker, project=f.target).exists()
    fact.refresh_from_db()
    assert fact.attendance_hours == 3

    corrections = PersonnelScheduleEvent.objects.filter(action="rest_corrected")
    correction = corrections.get()
    notice_ids = set(correction.notices.values_list("pk", flat=True))
    assert notice_ids
    assert services.run_personnel_job(*job)["status"] == "COMPLETE"
    publish(fact)
    assert list(corrections.values_list("pk", flat=True)) == [correction.pk]
    assert set(correction.notices.values_list("pk", flat=True)) == notice_ids


def test_late_partial_hours_supersede_claim_then_revision_restores_plan(intern, monkeypatch):
    f = intern
    configure(f)
    leave = start(plan(f))
    claimed = claim(f, leave, starts_on=TODAY + timedelta(days=3))
    set_date(monkeypatch, TODAY + timedelta(days=2))
    fact = create_hours(f, f.target, "3", day=TODAY + timedelta(days=1))
    publish(fact)
    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    assert record.restored_on == TODAY + timedelta(days=1)
    extract = PersonnelArrangement.objects.get(pk=claimed["result"]["arrangement_id"])
    assert not extract.occupies_leave
    assert PersonnelArrangement.objects.filter(kind="LEAVE").count() == 1
    original_evidence = record.restoration_evidence_id
    publish(fact)
    record.refresh_from_db()
    assert record.restoration_evidence_id == original_evidence
    fact.attendance_hours = 0
    fact.save()
    publish(fact)
    record.refresh_from_db()
    extract.refresh_from_db()
    assert record.restored_on is None and record.status == "CLAIMED"
    assert extract.occupies_leave and extract.starts_on == TODAY + timedelta(days=3)
    assert PersonnelScheduleEvidence.objects.filter(pk=original_evidence).exists()


@pytest.mark.parametrize("kind", ["SECONDMENT", "TRANSFER"])
def test_historical_submission_stays_open_until_reviewed(historical, kind):
    f, row, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    review = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    assert review["reason"] == "UNCOVERED"
    case_id = review["case_id"]
    row.update(evidence_ids=[review["evidence_id"]])
    f.target.status = "CLOSED"
    f.target.save()
    pending = services.request_personnel_backfills(
        f.receiver, kind=kind, request_key="past", rows=[row]
    )[0]
    assert pending["result"]["status"] == "PENDING"
    review = services.personnel_output_reviews(f.receiver, project_id=f.target.pk)[0]
    assert review["pending_ids"] == [pending["result"]["arrangement_id"]]
    decided = services.decide_personnel_backfills(
        f.original, kind=kind, request_key="confirm", rows=[decision_row(f, pending)]
    )[0]
    assert decided["status"] == "SUCCEEDED"
    assert services.personnel_output_reviews(f.receiver, project_id=f.target.pk) == []
    closed = services.personnel_output_case(f.receiver, project_id=f.target.pk, case_id=case_id)
    assert closed["status"] == "CLOSED" and closed["details"][0]["resolved"]
    verdict = PersonnelScheduleEvidence.objects.get(pk=closed["details"][0]["assessment_id"])
    assert verdict.snapshot["reason"] == "COVERED" and verdict.snapshot["arrangement_id"]
    if kind == "TRANSFER":
        from modules.annotation.models import ProjectMember

        assert not ProjectMember.objects.filter(
            project=f.target, person=f.worker, status="ACTIVE"
        ).exists()


def test_verified_source_deletion_preserves_proof_and_withdrawal_job(sync_fixture):
    from modules.annotation.models import PersonnelOutputObservation
    from modules.integration.dto.project_tables import OUTPUT_COLUMNS

    f = sync_fixture
    f.sync([f.row(确认状态="已确认", 出勤工时="3")])
    proof = PersonnelOutputObservation.objects.get(current=True)
    assert proof.evidence.verified
    f.sync([], complete=False)
    assert PersonnelOutputObservation.objects.get(current=True).pk == proof.pk
    deleted = f.sync([], headers=tuple(OUTPUT_COLUMNS))
    assert not ProjectOutputFact.objects.exists()
    latest = PersonnelOutputObservation.objects.get(current=True)
    assert (
        latest.reason == "WITHDRAWN" and latest.evidence.snapshot["withdrawal_job_id"] == deleted.pk
    )
    assert (
        proof.evidence.snapshot["revision_id"]
        and proof.evidence.snapshot["attendance_hours"] == "3.000000"
    )


def test_transfer_backfill_preserves_later_effective_work_and_management(historical):
    from modules.annotation.models import PersonnelManagementPeriod, ProjectMember
    from modules.annotation.use_cases.personnel_scheduling_state import day_start, management_on

    f, row, _ = historical
    configure(f)
    day = row["starts_on"]
    later = day + timedelta(days=1)
    f.period.ends_on = day
    f.period.save()
    subsequent = PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.original_person,
        starts_on=later,
        classification="FULL_TIME",
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    work = PersonnelArrangement.objects.create(
        person=f.worker,
        manager=f.original_person,
        project=f.local,
        kind="WORK",
        status="ACTIVE",
        starts_on=later,
        actor=f.original,
        source={"evidence_id": f.evidence.pk},
    )
    member = ProjectMember.objects.create(
        person=f.worker,
        project=f.local,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=day_start(later),
    )
    review = publish(ProjectOutputFact.objects.get(project=f.target))(
        f.receiver, project_id=f.target.pk
    )[0]
    row["evidence_ids"] = [review["evidence_id"]]
    pending = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="bounded", rows=[row]
    )[0]
    decision = services.decide_personnel_backfills(
        f.original, kind="TRANSFER", request_key="bounded-decision", rows=[decision_row(f, pending)]
    )[0]
    assert decision["status"] == "SUCCEEDED"
    assert management_on(f.worker.pk, day).manager_id == f.receiver_person.pk
    assert management_on(f.worker.pk, later).pk == subsequent.pk
    work.refresh_from_db()
    member.refresh_from_db()
    assert work.status == "ACTIVE" and work.ends_on is None and member.exited_at is None
    assert not ProjectMember.objects.filter(
        project=f.target, person=f.worker, status="ACTIVE"
    ).exists()


def test_transfer_backfill_keeps_type_recorded_in_historical_period(historical):
    from modules.annotation.models import PersonnelManagementPeriod

    f, row, _ = historical
    configure(f)
    # 人员主库现在是实习生，但补办的是当时按全职管理的那段历史。
    f.worker.employment_type = "实习生"
    f.worker.save(update_fields=["employment_type"])
    review = publish(ProjectOutputFact.objects.get(project=f.target))(
        f.receiver, project_id=f.target.pk
    )[0]
    row["evidence_ids"] = [review["evidence_id"]]
    pending = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="historical-type", rows=[row]
    )[0]
    assert pending["result"]["status"] == "PENDING"
    decision = services.decide_personnel_backfills(
        f.original,
        kind="TRANSFER",
        request_key="historical-type-decision",
        rows=[decision_row(f, pending)],
    )[0]
    assert decision["status"] == "SUCCEEDED"
    replacement = PersonnelManagementPeriod.objects.get(
        person=f.worker, manager=f.receiver_person, starts_on=row["starts_on"]
    )
    assert replacement.classification == "FULL_TIME"
    assert replacement.evidence.snapshot["classification"] == "FULL_TIME"
    assert replacement.evidence.snapshot["classification_evidence_id"] == f.evidence.pk
    assert not PersonnelScheduleEvidence.objects.filter(source_system="hr_employment_type").exists()


def test_business_date_pm_can_read_own_historical_exception_after_reassignment(historical):
    from django.core.exceptions import PermissionDenied

    f, row, _ = historical
    configure(f)
    review = publish(ProjectOutputFact.objects.get(project=f.target))(
        f.receiver, project_id=f.target.pk
    )[0]
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    assert (
        services.personnel_output_case(
            f.receiver, project_id=f.target.pk, case_id=review["case_id"]
        )["using_pm_id"]
        == f.receiver_person.pk
    )
    assert [
        case["case_id"]
        for case in services.personnel_output_reviews(f.receiver, project_id=f.target.pk)
    ] == [review["case_id"]]
    with pytest.raises(PermissionDenied):
        services.personnel_output_case(f.pa, project_id=f.target.pk, case_id=review["case_id"])


def test_partial_backfill_preserves_case_id_and_uncovered_detail(historical):
    from modules.annotation.models import SchedulingProjectManagerPeriod

    f, row, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    first = fact.work_date
    SchedulingProjectManagerPeriod.objects.update(ends_on=first + timedelta(days=1))
    review = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    fact.pk = None
    fact.source_record_key = "second"
    fact.work_date = first + timedelta(days=1)
    fact.save()
    linked = publish(fact)(f.receiver, project_id=f.target.pk)
    assert len(linked) == 1 and len(linked[0]["details"]) == 2
    row.update(evidence_ids=[review["evidence_id"]])
    pending = services.request_personnel_backfills(
        f.receiver, kind="SECONDMENT", request_key="partial", rows=[row]
    )[0]
    details = services.personnel_output_reviews(f.receiver, project_id=f.target.pk)[0]["details"]
    assert [(d["pending"], d["resolved"]) for d in details] == [(True, False), (False, False)]
    services.decide_personnel_backfills(
        f.original,
        kind="SECONDMENT",
        request_key="partial-decision",
        rows=[decision_row(f, pending)],
    )
    remaining = services.personnel_output_reviews(f.receiver, project_id=f.target.pk)[0]
    assert remaining["case_id"] == review["case_id"]
    assert [detail["resolved"] for detail in remaining["details"]] == [True, False]


def test_late_output_only_corrects_its_rest_with_different_pm_or_no_claim(intern, monkeypatch):
    from modules.annotation.models import PersonnelScheduleEvent
    from modules.annotation.use_cases.personnel_scheduling_state import effective_management_periods

    from .test_intern_rests import resume

    f = intern
    configure(f)
    leave = start(plan(f))
    claimed = claim(f, leave, local=True, starts_on=TODAY + timedelta(days=3))
    set_date(monkeypatch, TODAY + timedelta(days=3))
    assert resume(claimed)["status"] == "ACTIVE"
    set_date(monkeypatch, TODAY + timedelta(days=4))
    second = start(
        plan(f, starts_on=TODAY + timedelta(days=4), key="second-leave", project_id=f.local.pk)
    )
    assert second["status"] == "ACTIVE"
    late = create_hours(f, f.target, "2", day=TODAY + timedelta(days=1))
    publish(late)
    one = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    two = PersonnelArrangement.objects.get(pk=second["arrangement_id"])
    assert one.restored_on == late.work_date and two.restored_on is None
    assert not PersonnelArrangement.objects.get(
        pk=claimed["result"]["arrangement_id"]
    ).occupies_leave
    assert not effective_management_periods(f.worker.pk).filter(manager=f.receiver_person).exists()
    late.pk = None
    late.source_record_key = "second-rest"
    late.work_date = two.starts_on
    late.save()
    publish(late)
    two.refresh_from_db()
    assert two.restored_on == late.work_date
    assert (
        PersonnelScheduleEvent.objects.filter(action="rest_corrected", actor__isnull=True).count()
        == 2
    )


@pytest.mark.parametrize("employment", ["LEAVING", "LEFT"])
def test_late_attendance_after_unexecuted_claim_keeps_ineligible_person_out_of_live_projects(
    intern, monkeypatch, employment
):
    from modules.annotation.models import ProjectMember, SchedulingProjectManagerPeriod

    f = intern
    configure(f)
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        confirmed_by=f.receiver,
        evidence=f.evidence,
        starts_on=TODAY,
    )
    leave = start(plan(f))
    claim(f, leave, starts_on=TODAY + timedelta(days=1))
    f.worker.employment_status = employment
    f.worker.save(update_fields=["employment_status"])
    set_date(monkeypatch, TODAY + timedelta(days=4))
    fact = create_hours(f, f.target, "3", day=TODAY + timedelta(days=2))
    publish(fact)
    assert (
        PersonnelArrangement.objects.get(pk=leave["arrangement_id"]).restored_on == fact.work_date
    )
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()


def test_verified_withdrawal_selects_next_earliest_attendance(
    intern, monkeypatch, django_capture_on_commit_callbacks
):
    from django.db import transaction

    from modules.annotation.use_cases.personnel_reconciliation import capture_withdrawals

    f = intern
    configure(f)
    leave = start(plan(f))
    set_date(monkeypatch, TODAY + timedelta(days=3))
    late = create_hours(f, f.target, "2", day=TODAY + timedelta(days=2))
    publish(late)
    earlier = ProjectOutputFact.objects.get(pk=late.pk)
    earlier.pk = None
    earlier.source_record_key = "late-arrival"
    earlier.work_date = TODAY + timedelta(days=1)
    earlier.save()
    publish(earlier)
    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    assert record.restored_on == earlier.work_date
    with django_capture_on_commit_callbacks(execute=True), transaction.atomic():
        capture_withdrawals([earlier], earlier.last_job, "WITHDRAWN")
        earlier.delete()
    record.refresh_from_db()
    assert record.restored_on == late.work_date
    assert record.restoration_evidence.snapshot["source_record_key"] == late.source_record_key


def test_withdrawal_preserves_later_independent_management_boundary(intern, monkeypatch):
    from modules.annotation.models import PersonnelManagementPeriod

    f = intern
    configure(f)
    leave = start(plan(f))
    set_date(monkeypatch, TODAY + timedelta(days=4))
    fact = create_hours(f, f.target, "3", day=TODAY + timedelta(days=1))
    publish(fact)
    independent = PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.receiver_person,
        starts_on=TODAY + timedelta(days=3),
        classification="INTERN",
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    fact.attendance_hours = None
    fact.save()
    publish(fact)
    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    assert (
        record.restored_on == independent.starts_on
        and record.restoration_evidence_id == independent.evidence_id
    )
    independent.refresh_from_db()
    assert independent.superseded_at is None and independent.ends_on is None


def test_identifying_previously_unmatched_source_closes_old_case(intern):
    from modules.annotation.models import PersonnelOutputCase

    f = intern
    configure(f)
    fact = create_hours(f, f.target, "3")
    fact.person = None
    fact.save()
    case = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    fact.person = f.worker
    fact.save()
    publish(fact)
    assert PersonnelOutputCase.objects.get(pk=case["case_id"]).closed_at is not None


@pytest.mark.parametrize(
    "field,value",
    [("employee_no", "conflicting"), ("person_type_snapshot", {"source_kind": "external"})],
)
def test_unknown_identity_does_not_change_rest(intern, field, value):
    f = intern
    configure(f)
    leave = start(plan(f))
    fact = create_hours(f, f.target, "3")
    setattr(fact, field, value)
    fact.save()
    row = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    assert row["reason"] == "IDENTITY_UNVERIFIED"
    assert PersonnelArrangement.objects.get(pk=leave["arrangement_id"]).restored_on is None


def test_matching_verified_claim_uses_independent_management_proof(intern, monkeypatch):
    from modules.annotation.models import SchedulingProjectManagerPeriod
    from modules.annotation.use_cases.personnel_scheduling_state import management_on

    f = intern
    configure(f)
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        confirmed_by=f.receiver,
        evidence=f.evidence,
        starts_on=TODAY,
    )
    leave = start(plan(f))
    claimed = claim(f, leave, starts_on=TODAY + timedelta(days=3))
    set_date(monkeypatch, TODAY + timedelta(days=2))
    fact = create_hours(f, f.target, "3", day=TODAY + timedelta(days=1))
    publish(fact)
    period = management_on(f.worker.pk, fact.work_date)
    assert period.manager_id == f.receiver_person.pk
    assert period.evidence.snapshot["claim_id"] == claimed["result"]["arrangement_id"]
    assert (
        period.evidence.snapshot["attendance_evidence_id"]
        == PersonnelArrangement.objects.get(pk=leave["arrangement_id"]).restoration_evidence_id
    )


def test_earlier_independent_restoration_wins_over_remaining_attendance(intern, monkeypatch):
    from modules.annotation.models import PersonnelManagementPeriod

    f = intern
    configure(f)
    leave = start(plan(f))
    set_date(monkeypatch, TODAY + timedelta(days=4))
    first = create_hours(f, f.target, "3", day=TODAY + timedelta(days=1))
    publish(first)
    subsequent = ProjectOutputFact.objects.get(pk=first.pk)
    subsequent.pk = None
    subsequent.source_record_key = "subsequent"
    subsequent.work_date = TODAY + timedelta(days=4)
    subsequent.save()
    publish(subsequent)
    independent = PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.receiver_person,
        starts_on=TODAY + timedelta(days=2),
        classification="INTERN",
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    first.attendance_hours = None
    first.save()
    publish(first)
    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    assert (record.restored_on, record.restoration_evidence_id) == (
        independent.starts_on,
        independent.evidence_id,
    )
    publish(subsequent)
    record.refresh_from_db()
    assert record.restoration_evidence_id == independent.evidence_id


def test_revoked_claim_authority_only_changes_rest_end(intern, monkeypatch):
    from modules.annotation.models import (
        ProjectMember,
        ProjectRoleAssignment,
        SchedulingProjectManagerPeriod,
    )

    f = intern
    configure(f)
    role = ProjectRoleAssignment.objects.create(
        project=f.target, person=f.pa_role.person, role="PA"
    )
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        starts_on=TODAY,
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    leave = start(plan(f))
    claimed = claim(f, leave, actor=f.pa, starts_on=TODAY + timedelta(days=3))
    assert claimed["status"] == "SUCCEEDED"
    role.delete()
    set_date(monkeypatch, TODAY + timedelta(days=2))
    fact = create_hours(f, f.target, "3", day=TODAY + timedelta(days=1))
    reviews = publish(fact)(f.receiver, project_id=f.target.pk)
    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    assert record.restored_on == fact.work_date
    assert not ProjectMember.objects.filter(person=f.worker, project=f.target).exists()
    assert reviews[0]["reason"] == "MANAGEMENT_UNVERIFIED"


@pytest.mark.parametrize("changed_pm", [True, False])
def test_pending_transfer_does_not_cover_new_management_period(historical, changed_pm):
    from modules.annotation.models import PersonnelManagementPeriod, SchedulingProjectManagerPeriod

    f, row, _ = historical
    configure(f)
    first = ProjectOutputFact.objects.get(project=f.target)
    review = publish(first)(f.receiver, project_id=f.target.pk)[0]
    row["evidence_ids"] = [review["evidence_id"]]
    pending = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="first", rows=[row]
    )[0]
    assert pending["status"] == "SUCCEEDED"
    day = first.work_date + timedelta(days=1)
    f.period.ends_on = first.work_date
    f.period.save()
    manager = f.pa_role.person if changed_pm else f.original_person
    PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=manager,
        starts_on=day,
        classification="FULL_TIME",
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    SchedulingProjectManagerPeriod.objects.filter(project=f.target).update(ends_on=day)
    SchedulingProjectManagerPeriod.objects.create(
        project=f.local,
        manager=manager,
        starts_on=day,
        ends_on=day,
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    PersonnelArrangement.objects.create(
        person=f.worker,
        manager=manager,
        project=f.local,
        kind="WORK",
        status="ACTIVE",
        starts_on=day,
        source={"evidence_id": f.evidence.pk},
        actor=f.original,
    )
    first.pk = None
    first.source_record_key = "next-period"
    first.work_date = day
    first.save()
    reviews = publish(first)(f.receiver, project_id=f.target.pk)
    detail = next(
        d for case in reviews for d in case["details"] if d["work_date"] == day.isoformat()
    )
    row.update(
        starts_on=day,
        ends_on=day,
        evidence_ids=[detail["evidence_id"]],
        original_project_id=f.local.pk,
    )
    current = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="second", rows=[row]
    )[0]
    assert current["status"] == "SUCCEEDED", current
    assert any(
        current["result"]["arrangement_id"] in c["pending_ids"]
        for c in services.personnel_output_reviews(f.receiver, project_id=f.target.pk)
    )


@pytest.mark.django_db(transaction=True)
def test_publication_commits_while_observation_confirms_case(sync_fixture, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection, connections

    from modules.annotation.models import PersonnelOutputCase, PersonnelOutputObservation
    from modules.annotation.use_cases import personnel_reconciliation as reconciliation

    f = sync_fixture
    assert f.sync([f.row(确认状态="已确认", 出勤工时="3")]).status == "SUCCEEDED"
    obs = PersonnelOutputObservation.objects.get(current=True)
    PersonnelOutputCase.objects.all().delete()
    PersonnelOutputObservation.objects.update(processed=False)
    barrier = Barrier(2, timeout=15)
    original_capture = reconciliation.capture_output
    reached = False

    def on_publish(*args, **kwargs):
        nonlocal reached
        if not reached:
            reached = True
            barrier.wait()
        return original_capture(*args, **kwargs)

    def on_process(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if sql.startswith("UPDATE") and '"processed" = ' in sql:
            barrier.wait()
        return result

    def process():
        try:
            with connection.execute_wrapper(on_process):
                reconciliation.process_personnel_observations([obs.pk])
        finally:
            connections.close_all()

    monkeypatch.setattr(reconciliation, "capture_output", on_publish)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(process)
        job = f.sync([f.row(确认状态="已确认", 出勤工时="4")])
        future.result(timeout=20)
    assert job.status == "SUCCEEDED"
    assert (
        PersonnelOutputObservation.objects.get(current=True).evidence.snapshot["attendance_hours"]
        == "4.000000"
    )


@pytest.mark.parametrize("kind", ["TRANSFER", "SECONDMENT"])
def test_stale_historical_evidence_does_not_block_revised_output(historical, kind):
    f, row, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    review = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    row["evidence_ids"] = [review["evidence_id"]]
    assert (
        services.request_personnel_backfills(
            f.receiver, kind=kind, request_key="original", rows=[row]
        )[0]["status"]
        == "SUCCEEDED"
    )
    fact.attendance_hours = 4
    fact.save()
    revised = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    assert revised["status"] == "OPEN"
    current = next(d for d in revised["details"] if not d["resolved"])
    assert current["previous_evidence_id"] == review["evidence_id"]
    assert current["previous_hours"] == "3.000000"
    assert current["source_version"] != review["details"][0]["source_version"]
    row["evidence_ids"] = [revised["evidence_id"]]
    assert (
        services.request_personnel_backfills(
            f.receiver, kind=kind, request_key="revised", rows=[row]
        )[0]["status"]
        == "SUCCEEDED"
    )


def test_pending_historical_transfer_on_ended_project_only_links_verified_work(historical):
    from modules.annotation.models import SchedulingProjectManagerPeriod

    f, row, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    review = publish(fact)(f.receiver, project_id=f.target.pk)[0]
    row["evidence_ids"] = [review["evidence_id"]]
    assert (
        services.request_personnel_backfills(
            f.receiver, kind="TRANSFER", request_key="original", rows=[row]
        )[0]["status"]
        == "SUCCEEDED"
    )
    f.target.status = "CLOSED"
    f.target.save()
    fact.pk = None
    fact.source_record_key = "later"
    fact.work_date = TODAY
    SchedulingProjectManagerPeriod.objects.update(ends_on=TODAY)
    fact.save()
    reviews = publish(fact)(f.receiver, project_id=f.target.pk)
    later = next(c for c in reviews if c["starts_on"] == TODAY.isoformat())
    assert later["status"] == "OPEN"


@pytest.mark.django_db(transaction=True)
def test_project_edit_and_rest_correction_can_both_commit(intern, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection, connections, transaction
    from tests.granular_helpers import grant_operation

    from modules.annotation.use_cases import application_people, personnel_reconciliation

    f = intern
    configure(f)
    leave = start(plan(f))
    fact = create_hours(f, f.target, "3")
    with transaction.atomic():
        observation = personnel_reconciliation.capture_output(
            ProjectOutputFact.objects.get(pk=fact.pk)
        )
    f.target.is_legacy = False
    f.target.project_origin = "HISTORICAL_IMPORT"
    f.target.save()
    f.original_person.employment_status = "EMPLOYED"
    f.original_person.save(update_fields=["employment_status"])
    grant_operation(f.original_person, "annotation.view_project", scope="all")
    grant_operation(f.original_person, "annotation.edit_project_basics", scope="all")
    barrier = Barrier(2, timeout=15)
    validate = application_people.validate_role_ids

    def after_deputy_lock(*args, **kwargs):
        barrier.wait()
        return validate(*args, **kwargs)

    def on_process(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if sql.startswith("UPDATE") and '"processed" = ' in sql:
            barrier.wait()
        return result

    def process():
        try:
            with connection.execute_wrapper(on_process):
                personnel_reconciliation.process_personnel_observations([observation.pk])
        finally:
            connections.close_all()

    monkeypatch.setattr(application_people, "validate_role_ids", after_deputy_lock)
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(process)
        updated = services.update_project(
            f.original,
            f.target.pk,
            {
                "version": f.target.version,
                "deputy_pm_id": f.original_person.pk,
                "pa_ids": [f.worker.pk],
            },
        )
        result.result(timeout=20)
    assert updated["pa_ids"] == [f.worker.pk]
    assert (
        PersonnelArrangement.objects.get(pk=leave["arrangement_id"]).restored_on == fact.work_date
    )


@pytest.fixture
def hours_sources(historical):
    f, _, _ = historical
    configure(f)
    ProjectOutputConfiguration.objects.update_or_create(
        project=f.source,
        defaults={
            "source_status": "CONFIGURED",
            "logical_source_id": "time-source",
            "updated_by": f.original,
        },
    )
    target = ProjectOutputFact.objects.get(project=f.target)
    return f, target


@pytest.mark.parametrize(
    ("first", "second", "warn"), [(4, 4, False), (8, 8, True), (5, 4, True), (9, None, False)]
)
def test_cross_project_hours_are_reviewed_by_each_side(hours_sources, first, second, warn):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.models import PersonnelScheduleNotice

    f, target = hours_sources

    source = create_hours(f, f.source, first, day=target.work_date)
    publish(source)
    if second is not None:
        target.attendance_hours = second
        target.save()
        publish(target)
        publish(target)
    for actor, project, own in ((f.original, f.source, source), (f.receiver, f.target, target)):
        cases = [
            case
            for case in services.personnel_output_reviews(actor, project_id=project.pk)
            if case["reason"] == "CROSS_PROJECT_HOURS"
        ]
        assert len(cases) == int(warn)
        if warn:
            assert cases[0]["status"] == "OPEN" and not cases[0]["pending_ids"]
            assert [row["attendance_hours"] for row in cases[0]["details"]] == [
                f"{own.attendance_hours:.6f}"
            ]
            with pytest.raises(PermissionDenied):
                services.personnel_output_case(
                    f.receiver if actor == f.original else f.original,
                    project_id=project.pk,
                    case_id=cases[0]["case_id"],
                )
    services.recover_personnel_schedules()
    services.recover_personnel_schedules()
    notices = PersonnelScheduleNotice.objects.filter(event__action="cross_project_hours")
    assert sorted(notices.values_list("person_id", flat=True)) == (
        sorted([f.original_person.pk, f.receiver_person.pk]) if warn else []
    )
    if warn:
        case_id = cases[0]["case_id"]
        target.confirmation_status = "待确认"
        target.save()
        publish(target)
        assert (
            services.personnel_output_case(f.receiver, project_id=f.target.pk, case_id=case_id)[
                "status"
            ]
            == "CLOSED"
        )
        assert all(
            case["reason"] != "CROSS_PROJECT_HOURS"
            for case in services.personnel_output_reviews(f.original, project_id=f.source.pk)
        )


@pytest.mark.parametrize(
    "change", ["withdraw", "inactive", "unknown_person", "different_day", "corrected"]
)
def test_cross_project_hours_close_after_source_change(hours_sources, change):
    from modules.annotation.models import (
        PersonnelOutputCase,
        PersonnelOutputObservation,
        PersonnelScheduleEvent,
    )
    from modules.annotation.use_cases.personnel_reconciliation import capture_withdrawals

    f, target = hours_sources

    source = create_hours(f, f.source, 6, day=target.work_date)
    publish(source)
    publish(target)
    cases = PersonnelOutputCase.objects.filter(reason="CROSS_PROJECT_HOURS")
    assert cases.filter(closed_at__isnull=True).count() == 2
    assert PersonnelScheduleEvent.objects.filter(action="cross_project_hours").count() == 2
    if change == "withdraw":
        capture_withdrawals([target], target.last_job, "WITHDRAWN")
        obs = PersonnelOutputObservation.objects.get(project=f.target, current=True)
        services.run_personnel_job("observation", obs.pk, obs.processing_version)
    else:
        if change == "inactive":
            ProjectOutputConfiguration.objects.filter(project=f.target).update(
                logical_source_id="replaced"
            )
        elif change == "unknown_person":
            target.person = None
        elif change == "different_day":
            target.work_date += timedelta(days=1)
        else:
            target.attendance_hours = 2
        target.save()
        publish(target)
    assert cases.count() == 2 and not cases.filter(closed_at__isnull=True).exists()
    assert ProjectOutputFact.objects.get(pk=source.pk).attendance_hours == 6
    assert not PersonnelArrangement.objects.filter(person=f.worker).exclude(kind="WORK").exists()
    assert type(f.period).objects.get(pk=f.period.pk).manager_id == f.original_person.pk


def test_cross_project_hours_without_date_pm_go_to_coordination(hours_sources, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.models import PersonnelScheduleNotice, SchedulingProjectManagerPeriod

    f, target = hours_sources
    coordinator, pmo = create_ready_actor(settings, suffix="hours-coordinator")
    for key in ("view_project", "confirm_personnel_schedule", "read_personnel_schedule"):
        grant_operation(pmo, f"annotation.{key}", scope="all")

    SchedulingProjectManagerPeriod.objects.filter(project=f.source).delete()
    publish(create_hours(f, f.source, 6, day=target.work_date))
    publish(target)
    review = next(
        case
        for case in services.personnel_output_reviews(f.original, project_id=f.source.pk)
        if case["reason"] == "CROSS_PROJECT_HOURS"
    )
    assert review["using_pm_id"] is None and review["status"] == "OPEN"
    assert not PersonnelScheduleNotice.objects.filter(
        event__action="cross_project_hours", person_id=f.original_person.pk
    ).exists()
    assert PersonnelScheduleNotice.objects.filter(
        event__action="cross_project_hours",
        person_id=pmo.pk,
        event__payload__case_id=review["case_id"],
    ).exists()
    assert review["case_id"] in {
        todo.get("case_id")
        for todo in services.personnel_schedule_todos(coordinator)
        if todo["kind"] == "PERSONNEL_COORDINATE"
    }
    assert services.scheduling_pending_inbox_items(coordinator) == []
    assert services.personnel_schedule_todo_counts(coordinator)["coordination"] > 0
    project_page = services.project_work_items(coordinator, category="PROJECT")
    assert any(
        item["kind"] == "PERSONNEL_COORDINATE"
        and f"case_id={review['case_id']}" in item["target_url"]
        for item in project_page["items"]
    )


def test_cross_project_hours_retry_after_pm_permission_is_restored(hours_sources):
    from tests.granular_helpers import grant_operation

    from modules.annotation.models import PersonnelOutputCase, PersonnelScheduleEvent
    from modules.iam.models import PermissionScope

    f, target = hours_sources
    PermissionScope.objects.filter(
        person=f.receiver_person, permission__codename="read_personnel_schedule"
    ).delete()
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    publish(create_hours(f, f.source, 6, day=target.work_date))
    publish(target)

    case = PersonnelOutputCase.objects.get(project=f.target, reason="CROSS_PROJECT_HOURS")
    assert case.using_pm_id == f.receiver_person.pk
    event = PersonnelScheduleEvent.objects.get(event_key=f"case:{case.pk}")
    services.recover_personnel_schedules()
    assert not event.notices.exists()

    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", scope="self")
    services.recover_personnel_schedules()
    services.recover_personnel_schedules()

    assert list(event.notices.values_list("person_id", "target_url")) == [
        (f.receiver_person.pk, f"/project-people?case_id={case.pk}&project_id={f.target.pk}")
    ]


@pytest.mark.parametrize("prepared", [False, True])
def test_cross_project_hours_never_deliver_to_superseded_date_pm(
    hours_sources, prepared, monkeypatch, settings
):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError
    from tests.granular_helpers import grant_operation

    from modules.annotation.models import (
        PersonnelOutputCase,
        PersonnelScheduleEvent,
        SchedulingProjectManagerPeriod,
    )
    from modules.iam.models import PermissionScope
    from modules.integration import services as integration

    f, target = hours_sources
    if not prepared:
        PermissionScope.objects.filter(
            person=f.receiver_person, permission__codename="read_personnel_schedule"
        ).delete()
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    publish(create_hours(f, f.source, 6, day=target.work_date))
    publish(target)
    old_case = PersonnelOutputCase.objects.get(project=f.target, reason="CROSS_PROJECT_HOURS")
    old_event = PersonnelScheduleEvent.objects.get(event_key=f"case:{old_case.pk}")
    assert old_case.using_pm_id == f.receiver_person.pk
    assert old_event.notices.exists() is prepared

    SchedulingProjectManagerPeriod.objects.filter(project=f.target).update(
        manager=f.original_person, confirmed_by=f.original
    )
    if not prepared:
        grant_operation(f.receiver_person, "annotation.read_personnel_schedule", scope="self")
    with pytest.raises(PermissionDenied):
        services.personnel_output_case(f.receiver, project_id=f.target.pk, case_id=old_case.pk)
    if prepared:
        notice_id = old_event.notices.get(person=f.receiver_person).pk
        key = f"schedule:{notice_id}"
        page = services.notification_center_list(f.receiver)
        unread_before_delivery = services.notification_center_unread_count(f.receiver)
        calls = []
        settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
        monkeypatch.setattr(
            integration,
            "send_personnel_schedule_notice",
            lambda *args, **kwargs: calls.append(args),
        )
        services.deliver_personnel_notice(notice_id)
        services.deliver_personnel_notice(notice_id, manual_retry=True)
        assert not calls
        assert page == {"count": 0, "unread_count": 0, "category_unread_count": 0, "items": []}
        assert unread_before_delivery == {"unread_count": 0}
        with pytest.raises(HttpError) as exc:
            services.notification_center_read(f.receiver, key)
        assert exc.value.status_code == 404

    services.recover_personnel_schedules()
    services.recover_personnel_schedules()
    if not prepared:
        assert not old_event.notices.exists()

    old_event.refresh_from_db()
    assert old_event.delivery_status == "COMPLETE"
    target.attendance_hours = 4
    target.save(update_fields=["attendance_hours"])
    publish(target)
    replacement = PersonnelOutputCase.objects.get(
        project=f.target, reason="CROSS_PROJECT_HOURS", closed_at__isnull=True
    )
    assert replacement.pk != old_case.pk and replacement.using_pm_id == f.original_person.pk
    event = PersonnelScheduleEvent.objects.get(event_key=f"case:{replacement.pk}")
    assert list(event.notices.values_list("person_id", flat=True)) == [f.original_person.pk]


def test_cross_project_hours_upgrade_queues_existing_processed_sources(hours_sources):
    from importlib import import_module

    from django.apps import apps
    from django.db import connection

    from modules.annotation.models import PersonnelOutputCase, PersonnelOutputObservation
    from modules.annotation.use_cases.personnel_reconciliation import capture_output

    f, target = hours_sources
    first = capture_output(create_hours(f, f.source, 6, day=target.work_date))
    second = capture_output(target)
    PersonnelOutputObservation.objects.filter(pk__in=[first.pk, second.pk]).update(processed=True)
    migration = import_module("modules.annotation.migrations.0156_recheck_cross_project_hours")
    with connection.schema_editor() as editor:
        migration.requeue_cross_project_days(apps, editor)
    jobs = services.discover_personnel_jobs()
    assert jobs == [("observation", first.pk, first.processing_version + 1)]
    services.run_personnel_job(*jobs[0])
    assert (
        PersonnelOutputCase.objects.filter(
            reason="CROSS_PROJECT_HOURS", closed_at__isnull=True
        ).count()
        == 2
    )


def test_revisions_keep_project_review_until_threshold_crosses_again(hours_sources):
    from modules.annotation.models import PersonnelOutputCase, PersonnelScheduleEvent

    f, target = hours_sources
    source = create_hours(f, f.source, 6, day=target.work_date)
    publish(source)
    publish(target)
    cases = PersonnelOutputCase.objects.filter(reason="CROSS_PROJECT_HOURS")
    original_id = cases.get(project=f.target).pk
    target.attendance_hours = 4
    target.save()
    publish(target)
    review = services.personnel_output_case(f.receiver, project_id=f.target.pk, case_id=original_id)
    assert [row["resolved"] for row in review["details"]] == [True, False]
    assert cases.count() == 2
    source.attendance_hours = 4
    source.save()
    publish(source)
    assert not cases.filter(closed_at__isnull=True).exists()
    source.attendance_hours = 5
    source.save()
    publish(source)
    assert cases.count() == 4 and cases.filter(closed_at__isnull=True).count() == 2
    assert PersonnelScheduleEvent.objects.filter(action="cross_project_hours").count() == 4


def test_badge_skips_case_visibility_for_previously_read_hours_warnings(hours_sources):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import PersonnelOutputCase, PersonnelScheduleNotice

    f, fact = hours_sources
    publish(create_hours(f, f.source, 7, day=fact.work_date))
    publish(fact)
    notice = PersonnelScheduleNotice.objects.get(
        person=f.receiver_person, event__action="cross_project_hours"
    )
    before = services.notification_center_unread_count(f.receiver)["unread_count"]
    services.notification_center_read(f.receiver, f"schedule:{notice.pk}")
    with CaptureQueriesContext(connection) as queries:
        after = services.notification_center_unread_count(f.receiver)["unread_count"]
    assert before == after + 1
    assert not any(PersonnelOutputCase._meta.db_table in q["sql"] for q in queries)
    assert after == services.notification_center_list(f.receiver)["unread_count"]


def test_personal_warning_visibility_query_count_is_bounded(hours_sources):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import PersonnelScheduleEvent, PersonnelScheduleNotice
    from modules.annotation.use_cases.personnel_notices import visible_personnel_schedule_notices

    f, fact = hours_sources
    publish(create_hours(f, f.source, 7, day=fact.work_date))
    publish(fact)
    notice = PersonnelScheduleNotice.objects.get(
        person=f.receiver_person, event__action="cross_project_hours"
    )

    def measure():
        with CaptureQueriesContext(connection) as queries:
            count = visible_personnel_schedule_notices(f.receiver).count()
        return count, len(queries)

    before, cost = measure()
    for n in range(4):
        event = PersonnelScheduleEvent.objects.create(
            event_key=f"test-private-{n}", action=notice.event.action, payload=notice.event.payload
        )
        PersonnelScheduleNotice.objects.create(event=event, person=f.receiver_person)
    after, expanded = measure()
    assert after == before + 4
    assert expanded <= cost + 1
