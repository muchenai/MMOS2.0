from datetime import datetime, time, timedelta
from unittest.mock import Mock

import pytest
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services, tasks
from modules.annotation.models import (
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    PersonnelScheduleNotice,
)
from modules.annotation.use_cases.personnel_notices import system_event
from modules.annotation.use_cases.personnel_scheduling_state import BUSINESS_ZONE
from modules.hr.models import Person
from modules.integration import services as integration
from modules.integration.models import FeishuPersonalAttendanceRead

from .test_personnel_loans import create_hours
from .test_personnel_loans import historical as historical
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_reconciliation import hours_sources as hours_sources
from .test_personnel_reconciliation import publish
from .test_personnel_transfers import TODAY, TOMORROW
from .test_personnel_transfers import roster as roster
from .test_scheduling_workspace import ROOT, authenticated_client

pytestmark = pytest.mark.django_db


def set_time(monkeypatch, hour, minute=0, day=TODAY):
    instant = datetime.combine(day, time(hour, minute), BUSINESS_ZONE)
    monkeypatch.setattr(timezone, "now", lambda: instant)


def warning(f, project, day):
    key = f"clockin:{project.pk}:{f.worker.pk}:{day.isoformat()}"
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="feishu_personal_attendance",
        source_key=key,
        source_version="1",
        snapshot={"attendance_hours": "8"},
    )
    obs = PersonnelOutputObservation.objects.create(
        evidence=evidence,
        person_id=f.worker.pk,
        project=project,
        source_key=key,
        work_date=day,
        current=True,
        processed=True,
    )
    case = PersonnelOutputCase.objects.create(
        project=project,
        person_id=f.worker.pk,
        using_pm_id=project.pm_id,
        reason="CLOCKIN_WITHOUT_OUTPUT",
        starts_on=day,
        ends_on=day,
    )
    case.observations.add(obs)
    event = system_event(
        f"case:{case.pk}",
        "clockin_without_output",
        {
            "case_id": case.pk,
            "person_id": f.worker.pk,
            "project_id": project.pk,
            "manager_id": project.pm_id,
            "starts_on": day.isoformat(),
        },
        project.pm_id,
    )
    return event.notices.get(person_id=project.pm_id)


@pytest.fixture
def punches(roster, monkeypatch):
    f = roster
    set_time(monkeypatch, 8, 59)
    days = [TODAY - timedelta(days=i) for i in (4, 1, 0)]
    FeishuPersonalAttendanceRead.objects.create(
        person=f.worker,
        month=TODAY.replace(day=1),
        attempted_at=timezone.now(),
        state="SUCCESS",
        daily=[{"date": d.isoformat(), "status": "Normal"} for d in days],
    )
    return [warning(f, p, d) for p in (f.local, f.extra) for d in days[:2]]


@pytest.fixture
def delivery(monkeypatch, settings):
    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = True
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    card = Mock()
    monkeypatch.setattr(integration, "send_personnel_schedule_digest", card)
    monkeypatch.setattr(integration, "send_personnel_schedule_notice", Mock())
    monkeypatch.setattr(tasks.deliver_personnel_digest_task, "delay", Mock())
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", Mock())
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", Mock())
    return card


def scan():
    with TestCase.captureOnCommitCallbacks(execute=True):
        return services.recover_personnel_schedules()["notices"]


def test_cross_project_rechecks_date_pm_and_routes_to_coordinator(
    hours_sources, delivery, monkeypatch, settings
):
    from modules.iam.models import PermissionScope

    f, target = hours_sources
    set_time(monkeypatch, 8)
    _, pmo = create_ready_actor(settings, suffix="digest-fallback")
    for key in ("view_project", "confirm_personnel_schedule", "read_personnel_schedule"):
        grant_operation(pmo, f"annotation.{key}", scope="all")
    publish(create_hours(f, f.source, 7, day=target.work_date))
    publish(target)
    event = PersonnelScheduleEvent.objects.get(
        action="cross_project_hours", payload__project_id=f.target.pk
    )
    set_time(monkeypatch, 9)
    scan()
    original = event.notices.get(person=f.receiver_person)
    PermissionScope.objects.filter(
        person=f.receiver_person, permission__codename="read_personnel_schedule"
    ).delete()
    for call in tasks.deliver_personnel_digest_task.delay.call_args_list:
        if call.args[0] == original.digest_id:
            tasks.deliver_personnel_digest_task(*call.args)
    original.refresh_from_db()
    assert original.status == "CANCELLED"
    scan()
    fallback = event.notices.get(person=pmo)
    assert fallback.digest_id
    assert tasks.deliver_personnel_digest_task.delay.call_args.args[0] == fallback.digest_id
    tasks.deliver_personnel_digest_task(*tasks.deliver_personnel_digest_task.delay.call_args.args)
    fallback.refresh_from_db()
    assert fallback.status == "SENT"
    assert delivery.call_args.args[0] == pmo.pk


def test_publication_in_progress_waits_until_relinked(roster, punches, delivery, monkeypatch):
    case = PersonnelOutputCase.objects.get(pk=punches[0].event.payload["case_id"])
    PersonnelOutputCase.objects.exclude(pk=case.pk).update(closed_at=timezone.now())
    previous = case.observations.get()
    previous.current = False
    previous.save(update_fields=["current"])
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="feishu_personal_attendance",
        source_key=previous.source_key,
        source_version="2",
        snapshot={"attendance_hours": "7"},
    )
    revision = PersonnelOutputObservation.objects.create(
        source_key=previous.source_key,
        project_id=case.project_id,
        person_id=case.person_id,
        work_date=case.starts_on,
        current=True,
        processed=False,
        evidence=evidence,
    )
    set_time(monkeypatch, 9)
    assert scan() == 1
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "PENDING"
    )
    delivery.assert_not_called()
    case.observations.add(revision)
    revision.processed = True
    revision.save(update_fields=["processed"])
    set_time(monkeypatch, 9, 1)
    assert scan() == 1
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "SENT"
    )
    delivery.assert_called_once()


def test_group_before_pagination_after_project_scope_and_day_filters(roster, punches):
    f = roster
    hidden = warning(f, f.target, TODAY)
    row = services.scheduling_rows(f.original, view="cases", limit=1)
    assert row["scope_total"] == row["total"] == 1
    (item,) = row["items"]
    assert item["key"] == f"g:{f.worker.pk}:CLOCKIN_WITHOUT_OUTPUT"
    assert item["unresolved_hours"] == "16"
    assert {p["case_id"] for p in item["case_parts"]} == {
        n.event.payload["case_id"] for n in punches
    }
    assert services.scheduling_workspace(f.original)["reviews"] == 1
    scoped = services.scheduling_rows(
        f.original,
        view="cases",
        project_id=f.local.pk,
        row_key=item["key"],
        starts_from=TODAY - timedelta(days=2),
    )
    assert [p["work_dates"] for p in scoped["items"][0]["case_parts"]] == [
        [(TODAY - timedelta(days=1)).isoformat()]
    ]
    assert not services.scheduling_rows(f.original, view="cases", offset=1)["items"]
    with pytest.raises(PermissionDenied):
        services.scheduling_rows(
            f.original,
            view="cases",
            project_id=f.target.pk,
            case_id=hidden.event.payload["case_id"],
        )
    client = authenticated_client(f.original)
    response = client.get(ROOT + "rows", {"view": "cases", "row_key": item["key"]})
    assert response.status_code == 200
    assert len(response.json()["items"][0]["case_parts"]) == 4
    case_id = punches[0].event.payload["case_id"]
    old = services.scheduling_rows(f.original, view="cases", project_id=f.local.pk, case_id=case_id)
    assert old["items"][0]["key"] == f"c:{case_id}"
    assert old["items"][0]["details"][0]["attendance_hours"] == "8"


def test_daily_cutoff_delivery_scope_and_next_day(roster, punches, delivery, monkeypatch):
    f = roster
    assert scan() == 0
    assert services.deliver_personnel_notice(punches[0].pk) == "PENDING"
    integration.send_personnel_schedule_notice.assert_not_called()
    set_time(monkeypatch, 9)
    assert scan() == 1
    assert scan() == 0
    args = tasks.deliver_personnel_digest_task.delay.call_args.args
    set_time(monkeypatch, 9, 1)
    late = warning(f, f.local, TODAY)
    assert tasks.deliver_personnel_digest_task(*args) == "SENT"
    assert tasks.deliver_personnel_digest_task(*args) == "SENT"
    delivery.assert_called_once()
    person, card = delivery.call_args.args
    assert person == f.original_person.pk
    assert "1 人" in str(card) and "2 个项目" in str(card)
    assert "有飞书打卡" in str(card)
    assert f"https://erp.example.test/project-people?view=cases&digest_id={args[0]}" in str(card)
    assert (
        not PersonnelScheduleEvent.objects.filter(action="clockin_without_output")
        .exclude(pk=late.event_id)
        .exclude(delivery_status="COMPLETE")
        .exists()
    )
    client = authenticated_client(f.original)
    params = {"view": "cases", "digest_id": args[0]}
    response = client.get(ROOT + "rows", params)
    assert response.status_code == 200
    assert len(response.json()["items"][0]["case_parts"]) == 4
    with pytest.raises(HttpError) as exc:
        services.scheduling_rows(f.receiver, **params)
    assert exc.value.status_code == 404
    with pytest.raises(HttpError):
        services.scheduling_rows(
            f.original, **params, project_id=f.local.pk, case_id=late.event.payload["case_id"]
        )
    PersonnelOutputCase.objects.filter(project=f.extra).update(closed_at=timezone.now())
    assert len(services.scheduling_rows(f.original, **params)["items"][0]["case_parts"]) == 2
    assert scan() == 0
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 1
    second = tasks.deliver_personnel_digest_task.delay.call_args.args
    assert second[0] != args[0]
    assert tasks.deliver_personnel_digest_task(*second) == "SENT"
    assert scan() == 0
    assert delivery.call_count == 2


def test_closed_or_revoked_before_delivery_never_sent(roster, punches, delivery, monkeypatch):
    set_time(monkeypatch, 9)
    assert scan() == 1
    PersonnelOutputCase.objects.filter(project=roster.local).update(closed_at=timezone.now())
    grant_operation(
        roster.original_person, "annotation.read_personnel_schedule", "self", effect="deny"
    )
    args = tasks.deliver_personnel_digest_task.delay.call_args.args
    assert tasks.deliver_personnel_digest_task(*args) == "CANCELLED"
    assert scan() == 0
    assert PersonnelScheduleNotice.objects.filter(status="CANCELLED").count() == 4
    delivery.assert_not_called()


def test_notice_queue_lease_expires_and_broker_failure_recovers(roster, delivery, monkeypatch):
    notice = system_event("test", "rest_started", {"person_id": roster.worker.pk}).notices.get()
    publish = tasks.deliver_personnel_notice_task.delay
    publish.side_effect = RuntimeError("broker unavailable")
    scan()
    notice.refresh_from_db()
    assert notice.queued_at is None
    publish.side_effect = None
    assert scan() == 1
    first = publish.call_args.args
    assert scan() == 0
    set_time(monkeypatch, 10, 1)
    assert scan() == 0
    set_time(monkeypatch, 11)
    assert scan() == 1
    second = publish.call_args.args
    # Delivery attempts survive a lost task and long broker delays.
    assert first == second
    assert tasks.deliver_personnel_notice_task(*first) == "SENT"
    assert tasks.deliver_personnel_notice_task(*second) == "SENT"
    assert scan() == 0
    integration.send_personnel_schedule_notice.assert_called_once()


@pytest.mark.django_db(transaction=True)
def test_concurrent_scans_and_workers_publish_and_send_once(punches, delivery, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    def together(call):
        start = Barrier(2, timeout=15)

        def run():
            try:
                start.wait()
                return call()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(run), pool.submit(run)
            return first.result(timeout=30), second.result(timeout=30)

    set_time(monkeypatch, 9)
    scans = together(services.recover_personnel_schedules)
    assert sum(batch["notices"] for batch in scans) == 1
    publish = tasks.deliver_personnel_digest_task.delay
    publish.assert_called_once()
    results = together(lambda: tasks.deliver_personnel_digest_task(*publish.call_args.args))
    assert "SENT" in results
    delivery.assert_called_once()
    assert PersonnelScheduleNotice.objects.filter(status="SENT").count() == 4


def test_eighteen_scans_do_not_requeue_56_notices(roster, delivery, monkeypatch):
    from types import SimpleNamespace

    grant_operation(roster.pa_role.person, "annotation.read_personnel_schedule", "self")
    set_time(monkeypatch, 8)
    for i in range(28):
        worker = Person.objects.create(employee_no=f"LOAD-{i}", name=f"员工{i}")
        FeishuPersonalAttendanceRead.objects.create(
            person=worker,
            month=TODAY.replace(day=1),
            attempted_at=timezone.now(),
            state="SUCCESS",
            daily=[{"date": TODAY.isoformat(), "status": "Normal"}],
        )
        warning(SimpleNamespace(worker=worker), roster.source, TODAY)
    assert PersonnelScheduleNotice.objects.count() == 56
    publish = tasks.deliver_personnel_digest_task.delay
    for minute in range(18):
        set_time(monkeypatch, 9, minute)
        assert scan() == (2 if minute == 0 else 0)
    assert publish.call_count == 2
    tasks.deliver_personnel_notice_task.delay.assert_not_called()
    for call in publish.call_args_list:
        assert tasks.deliver_personnel_digest_task(*call.args) == "SENT"
    assert {call.args[0] for call in delivery.call_args_list} == {
        roster.original_person.pk,
        roster.pa_role.person_id,
    }
    assert delivery.call_count == 2
    assert all("28 人" in str(call.args[1]) for call in delivery.call_args_list)
    assert PersonnelScheduleNotice.objects.filter(status="SENT", attempts=1).count() == 56


def test_broker_outage_stops_after_four_failures(punches, delivery, monkeypatch):
    set_time(monkeypatch, 9)
    publish = tasks.deliver_personnel_digest_task.delay
    publish.side_effect = RuntimeError("broker error")
    for _ in range(4):
        assert scan() == 1
    assert scan() == 0
    assert PersonnelScheduleNotice.objects.filter(status="FAILED", attempts=4).count() == 4
    delivery.assert_not_called()


def test_uncertain_response_stays_manual(punches, delivery, monkeypatch):
    set_time(monkeypatch, 9)
    delivery.side_effect = integration.PersonnelDeliveryUnconfirmed()
    assert scan() == 1
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "FAILED"
    )
    assert scan() == 0
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 0
    delivery.assert_called_once()


def test_republished_digest_uses_same_attempt_when_worker_backlogged(
    punches, delivery, monkeypatch
):
    set_time(monkeypatch, 9)
    assert scan() == 1
    old = tasks.deliver_personnel_digest_task.delay.call_args.args
    set_time(monkeypatch, 9, 34)
    assert scan() == 1
    assert tasks.deliver_personnel_digest_task(*old) == "SENT"
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "SENT"
    )
    delivery.assert_called_once()


def test_uncertain_delivery_does_not_autoresend_after_worker_crash(punches, delivery, monkeypatch):
    from modules.annotation.use_cases import personnel_digest

    set_time(monkeypatch, 9)
    assert scan() == 1
    args = tasks.deliver_personnel_digest_task.delay.call_args.args
    with monkeypatch.context() as m:
        m.setattr(personnel_digest, "_record_delivery", Mock(side_effect=RuntimeError("crash")))
        with pytest.raises(RuntimeError, match="crash"):
            tasks.deliver_personnel_digest_task(*args)
    set_time(monkeypatch, 11)
    assert scan() == 0
    assert tasks.deliver_personnel_digest_task(*args) == "FAILED"
    assert (
        PersonnelScheduleNotice.objects.filter(
            status="FAILED", error_code="DELIVERY_UNCONFIRMED"
        ).count()
        == 4
    )
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 0
    delivery.assert_called_once()


def test_manual_retry_of_exhausted_member_after_partial_digest_success(
    roster, punches, delivery, monkeypatch
):
    delivery.side_effect = RuntimeError()
    publish = tasks.deliver_personnel_digest_task.delay
    for minute in range(3):
        set_time(monkeypatch, 9, minute)
        assert scan() == 1
        assert tasks.deliver_personnel_digest_task(*publish.call_args.args) == "FAILED"

    late = warning(roster, roster.local, TODAY)
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 1
    assert tasks.deliver_personnel_digest_task(*publish.call_args.args) == "FAILED"
    delivery.side_effect = None
    assert scan() == 1
    assert tasks.deliver_personnel_digest_task(*publish.call_args.args) == "SENT"
    late.refresh_from_db()
    assert late.status == "SENT"

    result = services.retry_personnel_schedule_notice(roster.original, notice_id=punches[0].pk)
    assert result["status"] == "PENDING" and result["attempts"] == 4
    assert scan() == 0 and delivery.call_count == 5
    set_time(monkeypatch, 9, day=TOMORROW + timedelta(days=1))
    assert scan() == 1
    assert tasks.deliver_personnel_digest_task(*publish.call_args.args) == "SENT"
    punches[0].refresh_from_db()
    assert punches[0].status == "SENT" and punches[0].attempts == 5
    assert punches[0].digest_id != late.digest_id


def test_rollover_obeys_member_limit_and_keeps_attempt_history(
    roster, punches, delivery, monkeypatch
):
    delivery.side_effect = RuntimeError()
    for i in range(3):
        set_time(monkeypatch, 9, i)
        assert scan() == 1
        assert (
            tasks.deliver_personnel_digest_task(
                *tasks.deliver_personnel_digest_task.delay.call_args.args
            )
            == "FAILED"
        )
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 1
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "FAILED"
    )
    assert scan() == 0
    set_time(monkeypatch, 10, day=TOMORROW + timedelta(days=1))
    result = services.retry_personnel_schedule_notice(roster.original, notice_id=punches[0].pk)
    assert result["status"] == "PENDING" and result["attempts"] == 4
    delivery.side_effect = None
    assert scan() == 1
    assert (
        tasks.deliver_personnel_digest_task(
            *tasks.deliver_personnel_digest_task.delay.call_args.args
        )
        == "SENT"
    )
    punches[0].refresh_from_db()
    assert punches[0].attempts == 5


def test_digest_limited_retries_and_manual_replay_use_one_card(
    roster, punches, delivery, monkeypatch
):
    delivery.side_effect = RuntimeError("must not persist external response")
    for attempt in range(4):
        set_time(monkeypatch, 9, attempt)
        assert scan() == 1
        args = tasks.deliver_personnel_digest_task.delay.call_args.args
        assert tasks.deliver_personnel_digest_task(*args) == "FAILED"
        assert tasks.deliver_personnel_digest_task(*args) == "FAILED"
        assert delivery.call_count == attempt + 1
    assert scan() == 0
    assert (
        PersonnelScheduleNotice.objects.filter(
            status="FAILED", attempts=4, error_code="RuntimeError"
        ).count()
        == 4
    )
    with pytest.raises(PermissionDenied):
        services.retry_personnel_schedule_notice(roster.receiver, notice_id=punches[0].pk)
    delivery.side_effect = None
    result = services.retry_personnel_schedule_notice(roster.original, notice_id=punches[0].pk)
    assert result["status"] == "SENT"
    assert len({call.kwargs["message_key"] for call in delivery.call_args_list}) == 1
    assert PersonnelScheduleNotice.objects.filter(status="SENT", attempts=5).count() == 4
    integration.send_personnel_schedule_notice.assert_not_called()


def test_digest_skips_resolved_days_and_old_workers(
    roster, punches, delivery, monkeypatch, settings
):
    set_time(monkeypatch, 9)
    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = False
    assert scan() == 0
    settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED = True
    assert scan() == 1
    old = tasks.deliver_personnel_digest_task.delay.call_args.args
    set_time(monkeypatch, 8, day=TOMORROW)
    assert scan() == 0
    assert tasks.deliver_personnel_digest_task(*old) == "PENDING"
    set_time(monkeypatch, 9, day=TOMORROW)
    assert scan() == 1
    args = tasks.deliver_personnel_digest_task.delay.call_args.args
    assert tasks.deliver_personnel_digest_task(*old) == "CANCELLED"
    FeishuPersonalAttendanceRead.objects.create(
        person=roster.worker,
        month=TODAY.replace(day=1),
        attempted_at=timezone.now(),
        state="SUCCESS",
        daily=[{"date": (TODAY - timedelta(days=1)).isoformat(), "status": "Normal"}],
    )
    assert tasks.deliver_personnel_digest_task(*args) == "SENT"
    assert PersonnelScheduleNotice.objects.filter(status="CANCELLED").count() == 2
    assert PersonnelScheduleNotice.objects.filter(status="SENT").count() == 2
    delivery.assert_called_once()
    assert (
        services.scheduling_rows(roster.original, view="cases", digest_id=args[0])["items"][0][
            "unresolved_hours"
        ]
        == "8"
    )


def test_recipients_have_independent_project_sets_and_pa_rechecked(roster, delivery, monkeypatch):
    from modules.iam.services import active_person_id

    f = roster
    grant_operation(f.pa_role.person, "annotation.read_personnel_schedule", "self")
    set_time(monkeypatch, 8)
    FeishuPersonalAttendanceRead.objects.create(
        person=f.worker,
        month=TODAY.replace(day=1),
        attempted_at=timezone.now(),
        state="SUCCESS",
        daily=[{"date": TODAY.isoformat(), "status": "Normal"}],
    )
    warning(f, f.source, TODAY)
    warning(f, f.extra, TODAY)
    warning(f, f.target, TODAY)
    set_time(monkeypatch, 9)
    assert scan() == 3
    f.pa_role.delete()
    for call in tasks.deliver_personnel_digest_task.delay.call_args_list:
        tasks.deliver_personnel_digest_task(*call.args)
    assert delivery.call_count == 2
    for actor, n in ((f.original, 2), (f.receiver, 1)):
        sent = PersonnelScheduleNotice.objects.filter(
            person_id=active_person_id(actor), status="SENT"
        )
        assert sent.count() == n
        page = services.scheduling_rows(actor, view="cases", digest_id=sent.first().digest_id)
        assert page["total"] == 1 and len(page["items"][0]["case_parts"]) == n
    assert (
        PersonnelScheduleNotice.objects.get(person_id=active_person_id(f.pa)).status == "CANCELLED"
    )
    assert not PersonnelScheduleEvent.objects.exclude(delivery_status="COMPLETE").exists()


def test_same_name_different_id_and_different_reasons_stay_separate(
    roster, punches, delivery, monkeypatch
):
    f = roster
    other = Person.objects.create(name=f.worker.name, employee_no="SECOND-WORKER")
    for person in (f.worker, other):
        for project in (f.local, f.extra):
            key = f"fact:{project.pk}:{person.pk}"
            evidence = PersonnelScheduleEvidence.objects.create(
                source_system="output",
                source_key=key,
                source_version="1",
                snapshot={
                    "record_kind": "DETAIL",
                    "attendance_hours": "2",
                    "settlement_hours": "3",
                },
            )
            obs = PersonnelOutputObservation.objects.create(
                evidence=evidence,
                source_key=key,
                person_id=person.pk,
                project=project,
                work_date=TODAY,
                current=True,
                processed=True,
            )
            case = PersonnelOutputCase.objects.create(
                project=project,
                person_id=person.pk,
                using_pm_id=project.pm_id,
                starts_on=TODAY,
                ends_on=TODAY,
                reason="SETTLEMENT_EXCEEDS_ATTENDANCE",
            )
            case.observations.add(obs)
            system_event(
                f"case:{case.pk}",
                case.reason.lower(),
                {
                    "case_id": case.pk,
                    "person_id": person.pk,
                    "project_id": project.pk,
                    "manager_id": project.pm_id,
                },
            )
    set_time(monkeypatch, 9)
    assert scan() == 1
    args = tasks.deliver_personnel_digest_task.delay.call_args.args
    assert tasks.deliver_personnel_digest_task(*args) == "SENT"
    text = delivery.call_args.args[1]["elements"][0]["content"]
    assert "2 人" in text and "3 条问题" in text and "2 个项目" in text
    page = services.scheduling_rows(f.original, view="cases", digest_id=args[0], limit=2)
    assert (
        page["total"]
        == page["scope_total"]
        == services.scheduling_workspace(f.original)["reviews"]
        == 3
    )
    page2 = services.scheduling_rows(f.original, view="cases", digest_id=args[0], offset=2)
    assert len(page2["items"]) == 1
    assert {
        (r["person_id"], r["reason"], r["unresolved_hours"]) for r in page["items"] + page2["items"]
    } == {
        (f.worker.pk, "CLOCKIN_WITHOUT_OUTPUT", "16"),
        (f.worker.pk, "SETTLEMENT_EXCEEDS_ATTENDANCE", "4"),
        (other.pk, "SETTLEMENT_EXCEEDS_ATTENDANCE", "4"),
    }
