"""Tests for personnel coordination notice storm safeguards and stale historical cleanup."""

import io
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.test import TestCase
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services, tasks
from modules.annotation.models import (
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    PersonnelScheduleNotice,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases.feishu_historical_output_import import (
    HISTORICAL_LOGICAL_SOURCE_ID,
)
from modules.annotation.use_cases.personnel_reconciliation import (
    DATA_QUALITY_CASE_REASONS,
    capture_project_output,
)

from .test_personnel_transfers import TODAY, set_date
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def _grant_coordinator(settings, suffix):
    user, person = create_ready_actor(settings, suffix=suffix)
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(person, code, scope="all")
    return user, person


def _create_fact(project, person, actor, *, logical_source_id, record_key, work_date=TODAY):
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        trigger="BACKFILL" if logical_source_id == HISTORICAL_LOGICAL_SOURCE_ID else "MANUAL",
        status="SUCCEEDED",
        source_version=1,
        logical_source_id=logical_source_id,
        date_from=work_date,
        date_to=work_date,
    )
    return ProjectOutputFact.objects.create(
        project=project,
        logical_source_id=logical_source_id,
        source_record_key=record_key,
        source_version=1,
        last_job=job,
        person=person,
        person_key=f"person:{person.pk}",
        employee_no=person.employee_no,
        person_name=person.name,
        work_date=work_date,
        work_type="标注",
        attendance_hours=Decimal("8.000000"),
        confirmation_status="已确认",
        record_kind="DETAIL",
        person_type_snapshot={"source_kind": "internal"},
    )


def test_source_switch_skips_unobserved_historical_and_inactive_facts(roster, monkeypatch):
    f = roster
    _create_fact(
        f.target,
        f.worker,
        f.receiver,
        logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        record_key="hist-1",
    )
    _create_fact(
        f.target,
        f.worker,
        f.receiver,
        logical_source_id="old-unobserved-source",
        record_key="old-1",
    )
    ProjectOutputConfiguration.objects.update_or_create(
        project=f.target,
        defaults={
            "source_status": "CONFIGURED",
            "logical_source_id": "new-live-source",
            "updated_by": f.receiver,
        },
    )
    queued = []
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *args: queued.append(args))
    with TestCase.captureOnCommitCallbacks(execute=True):
        capture_project_output(f.target.pk)
    assert queued == []
    assert not PersonnelOutputObservation.objects.filter(project=f.target).exists()
    assert not PersonnelOutputCase.objects.filter(project=f.target).exists()


def test_source_switch_still_invalidates_previously_observed_source_facts(roster, monkeypatch):
    f = roster
    ProjectOutputConfiguration.objects.update_or_create(
        project=f.target,
        defaults={
            "source_status": "CONFIGURED",
            "logical_source_id": "source-a",
            "updated_by": f.receiver,
        },
    )
    fact = _create_fact(
        f.target,
        f.worker,
        f.receiver,
        logical_source_id="source-a",
        record_key="live-1",
    )
    services.reconcile_personnel_output_fact(fact.pk)
    assert PersonnelOutputObservation.objects.filter(
        project=f.target, current=True, reason=""
    ).exists()

    ProjectOutputConfiguration.objects.filter(project=f.target).update(logical_source_id="source-b")
    queued = []
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *args: queued.append(args))
    with TestCase.captureOnCommitCallbacks(execute=True):
        capture_project_output(f.target.pk)
    assert len(queued) == 1
    latest = PersonnelOutputObservation.objects.get(project=f.target, current=True)
    assert latest.reason == "SOURCE_INACTIVE"
    assert not latest.evidence.verified

    assert services.run_personnel_job(*queued[0])["status"] == "COMPLETE"
    assert not PersonnelOutputCase.objects.filter(
        project=f.target, reason="SOURCE_INACTIVE"
    ).exists()
    assert not PersonnelOutputCase.objects.filter(project=f.target, closed_at__isnull=True).exists()


def test_data_quality_cases_never_trigger_coordination_events_or_notices(
    roster, settings, monkeypatch
):
    f = roster
    coord_user, _ = _grant_coordinator(settings, "dq-coord")
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        starts_on=TODAY - timedelta(days=30),
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    for idx, reason in enumerate(sorted(DATA_QUALITY_CASE_REASONS)):
        day = TODAY - timedelta(days=idx + 1)
        case = PersonnelOutputCase.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason=reason,
            starts_on=day,
            ends_on=day,
        )
        ev = PersonnelScheduleEvidence.objects.create(
            source_system="project_output",
            source_key=f"dq-key-{idx}",
            source_version="1",
            verified=False,
            snapshot={"attendance_hours": "8.000000"},
        )
        obs = PersonnelOutputObservation.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason=reason,
            work_date=day,
            source_key=f"dq-key-{idx}",
            current=True,
            processed=True,
            evidence=ev,
        )
        case.observations.add(obs)

    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *a: None)
    with TestCase.captureOnCommitCallbacks(execute=True):
        result = services.recover_personnel_schedules()
    assert result["notices"] == 0
    assert not PersonnelScheduleEvent.objects.filter(action="coordination").exists()
    assert not PersonnelScheduleNotice.objects.exists()
    assert services.personnel_schedule_todo_counts(coord_user)["coordination"] == 0
    assert len(services.personnel_output_reviews(coord_user, project_id=f.target.pk)) == len(
        DATA_QUALITY_CASE_REASONS
    )


def test_uninitialized_project_suppresses_output_case_coordination_push(
    roster, settings, monkeypatch
):
    f = roster
    _grant_coordinator(settings, "uninit-coord")
    assert not SchedulingProjectManagerPeriod.objects.filter(project=f.target).exists()
    for reason in ("PROJECT_PM_UNVERIFIED", "MANAGEMENT_UNVERIFIED"):
        PersonnelOutputCase.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason=reason,
            starts_on=TODAY,
            ends_on=TODAY,
        )
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *a: None)
    with TestCase.captureOnCommitCallbacks(execute=True):
        result = services.recover_personnel_schedules()
    assert result["notices"] == 0
    assert not PersonnelScheduleEvent.objects.filter(action="coordination").exists()
    assert not PersonnelScheduleNotice.objects.exists()


def test_initialized_project_aggregates_coordination_once_without_daily_nag(
    roster, settings, monkeypatch
):
    f = roster
    _, pmo = _grant_coordinator(settings, "agg-coord")
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        starts_on=TODAY - timedelta(days=30),
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    first_batch = [
        PersonnelOutputCase.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason="MANAGEMENT_UNVERIFIED",
            using_pm_id=f.receiver_person.pk,
            starts_on=TODAY - timedelta(days=offset + 1),
            ends_on=TODAY - timedelta(days=offset + 1),
        )
        for offset in range(4)
    ]
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *a: None)
    set_date(monkeypatch, TODAY)
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()

    event = PersonnelScheduleEvent.objects.get(action="coordination")
    assert event.event_key == f"case_coordination:{f.target.pk}:{TODAY.isoformat()}"
    assert event.payload["case_count"] == 4
    assert event.payload["case_ids"] == [c.pk for c in first_batch]
    notice = event.notices.get(person=pmo)
    assert f.target.project_name in notice.title
    assert f"项目#{f.target.pk}" not in notice.title
    assert "有 4 条人员归属待协调" in notice.title
    assert notice.target_url == f"/project-people?view=cases&project_id={f.target.pk}"
    assert set(event.notices.values_list("person_id", flat=True)) == {
        pmo.pk,
        f.receiver_person.pk,
    }

    # Next day with no new cases must NOT send a repeat reminder for the same cases.
    next_day = TODAY + timedelta(days=1)
    set_date(monkeypatch, next_day)
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    assert PersonnelScheduleEvent.objects.filter(action="coordination").count() == 1

    # Adding a brand-new case on the next day triggers one new summary for the new case only.
    new_case = PersonnelOutputCase.objects.create(
        project=f.target,
        person_id=f.worker.pk,
        reason="MANAGEMENT_UNVERIFIED",
        using_pm_id=f.receiver_person.pk,
        starts_on=TODAY,
        ends_on=TODAY,
    )
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    day2 = PersonnelScheduleEvent.objects.get(
        event_key=f"case_coordination:{f.target.pk}:{next_day.isoformat()}"
    )
    assert day2.payload["case_ids"] == [new_case.pk]
    assert day2.payload["case_count"] == 1


def test_feature_flag_suppresses_output_case_coordination_push_and_delivery(
    roster, settings, monkeypatch
):
    from modules.integration import services as integration

    f = roster
    _, pmo = _grant_coordinator(settings, "flag-coord")
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.receiver_person,
        starts_on=TODAY - timedelta(days=30),
        evidence=f.evidence,
        confirmed_by=f.receiver,
    )
    PersonnelOutputCase.objects.create(
        project=f.target,
        person_id=f.worker.pk,
        reason="MANAGEMENT_UNVERIFIED",
        using_pm_id=f.receiver_person.pk,
        starts_on=TODAY,
        ends_on=TODAY,
    )
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    enqueued_notices = []
    monkeypatch.setattr(
        tasks.deliver_personnel_notice_task, "delay", lambda pk, *_: enqueued_notices.append(pk)
    )

    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = False
    with TestCase.captureOnCommitCallbacks(execute=True):
        result = services.recover_personnel_schedules()
    assert result["notices"] == 0
    assert enqueued_notices == []
    assert not PersonnelScheduleEvent.objects.filter(action="coordination").exists()

    # Even if an earlier pending case coordination notice exists, flag=False stops auto-delivery.
    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = True
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    notice = PersonnelScheduleNotice.objects.get(person=pmo)

    sent = []
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    monkeypatch.setattr(
        integration, "send_personnel_schedule_notice", lambda *args, **kwargs: sent.append(args)
    )
    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = False
    assert services.deliver_personnel_notice(notice.pk) == "PENDING"
    notice.refresh_from_db()
    assert notice.attempts == 0
    assert sent == []

    # Manual retry explicitly bypasses the background auto-push switch.
    assert services.deliver_personnel_notice(notice.pk, manual_retry=True) == "SENT"
    assert len(sent) == 1


def test_cleanup_historical_source_inactive_cases_command(roster, settings):
    f = roster
    _, pmo = _grant_coordinator(settings, "cleanup-coord")

    def make_case(reason, logical_source_id, key, day):
        case = PersonnelOutputCase.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason=reason,
            starts_on=day,
            ends_on=day,
        )
        ev = PersonnelScheduleEvidence.objects.create(
            source_system="project_output",
            source_key=key,
            source_version="1",
            verified=False,
            snapshot={"logical_source_id": logical_source_id, "attendance_hours": "8.000000"},
        )
        obs = PersonnelOutputObservation.objects.create(
            project=f.target,
            person_id=f.worker.pk,
            reason=reason,
            work_date=day,
            source_key=key,
            current=True,
            processed=True,
            evidence=ev,
        )
        case.observations.add(obs)
        return case, obs

    hist1, hist_obs1 = make_case(
        "SOURCE_INACTIVE", HISTORICAL_LOGICAL_SOURCE_ID, "h1", TODAY - timedelta(days=4)
    )
    hist2, hist_obs2 = make_case(
        "SOURCE_INACTIVE", HISTORICAL_LOGICAL_SOURCE_ID, "h2", TODAY - timedelta(days=3)
    )
    live_inactive, live_obs = make_case(
        "SOURCE_INACTIVE", "real-source-old", "r1", TODAY - timedelta(days=2)
    )
    unconfirmed, _ = make_case("UNCONFIRMED", "real-source-new", "u1", TODAY - timedelta(days=1))

    event = PersonnelScheduleEvent.objects.create(
        event_key=f"case:{hist1.pk}",
        action="coordination",
        payload={"case_id": hist1.pk, "project_id": f.target.pk},
        delivery_status="READY",
    )
    pending_notice = PersonnelScheduleNotice.objects.create(
        event=event,
        person=pmo,
        title="stale",
        target_url=f"/project-people?case_id={hist1.pk}&project_id={f.target.pk}",
        status="PENDING",
    )

    # Dry-run by default: reports exact counts without modifying records.
    buf = io.StringIO()
    call_command("cleanup_historical_source_inactive_cases", project_id=f.target.pk, stdout=buf)
    preview = json.loads(buf.getvalue())
    assert preview["applied"] is False
    assert preview["case_count"] == 2
    assert preview["observation_count"] == 2
    assert preview["cancelled_notice_count"] == 1
    assert set(preview["case_ids"]) == {hist1.pk, hist2.pk}
    assert PersonnelOutputCase.objects.get(pk=hist1.pk).closed_at is None
    assert PersonnelScheduleNotice.objects.get(pk=pending_notice.pk).status == "PENDING"

    # Apply: closes only the 2 historical SOURCE_INACTIVE cases & cancels pending notice.
    buf = io.StringIO()
    call_command(
        "cleanup_historical_source_inactive_cases",
        project_id=f.target.pk,
        apply=True,
        stdout=buf,
    )
    applied = json.loads(buf.getvalue())
    assert applied["applied"] is True
    assert applied["case_count"] == 2
    assert applied["observation_count"] == 2
    assert applied["cancelled_notice_count"] == 1
    assert PersonnelOutputCase.objects.get(pk=hist1.pk).closed_at is not None
    assert PersonnelOutputCase.objects.get(pk=hist2.pk).closed_at is not None
    assert not PersonnelOutputObservation.objects.get(pk=hist_obs1.pk).current
    assert not PersonnelOutputObservation.objects.get(pk=hist_obs2.pk).current
    assert PersonnelScheduleNotice.objects.get(pk=pending_notice.pk).status == "CANCELLED"

    # Non-historical SOURCE_INACTIVE and UNCONFIRMED cases stay untouched.
    assert PersonnelOutputCase.objects.get(pk=live_inactive.pk).closed_at is None
    assert PersonnelOutputObservation.objects.get(pk=live_obs.pk).current
    assert PersonnelOutputCase.objects.get(pk=unconfirmed.pk).closed_at is None

    # Idempotent re-run reports zero work.
    buf = io.StringIO()
    call_command(
        "cleanup_historical_source_inactive_cases",
        project_id=f.target.pk,
        apply=True,
        stdout=buf,
    )
    second = json.loads(buf.getvalue())
    assert second["case_count"] == 0
    assert second["observation_count"] == 0
