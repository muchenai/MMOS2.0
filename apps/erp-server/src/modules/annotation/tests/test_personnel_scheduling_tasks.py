import pytest

from modules.annotation import services
from modules.annotation.models import PersonnelScheduleEvent

from .test_intern_rests import intern as intern
from .test_personnel_loans import historical as historical
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_transfers import (
    TOMORROW,
    decide,
    release,
    request,
    set_date,
)
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def test_beat_recovery_runs_due_plan_only_once(roster, monkeypatch):
    from django.conf import settings

    f = roster
    confirmed = decide(f, request(f, release(f)))
    assert confirmed["status"] == "SUCCEEDED", confirmed
    assert "recover-personnel-schedules" in settings.CELERY_BEAT_SCHEDULE
    set_date(monkeypatch, TOMORROW)
    jobs = services.discover_personnel_jobs()
    key = ("transfer", confirmed["result"]["arrangement_id"], confirmed["version"])
    assert key in jobs
    assert services.run_personnel_job(*key)["status"] == "ACTIVE"
    services.run_personnel_job(*key)
    assert PersonnelScheduleEvent.objects.filter(action="transfer_activated").count() == 1


def test_confirmation_todos_share_actual_actor_scope(roster):
    f = roster
    pending = request(f, release(f))
    for actor, count in [(f.original, 1), (f.pa, 1), (f.receiver, 0)]:
        todos = services.personnel_schedule_todos(actor)
        assert len(todos) == count
        if count:
            assert todos[0]["arrangement_id"] == pending["result"]["arrangement_id"]
    decide(f, pending, actor=f.pa)
    assert not services.personnel_schedule_todos(f.original)


def test_pa_notice_failure_retry_deduplicates_without_business_replay(
    roster, monkeypatch, settings
):
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    from modules.integration import services as integration

    f = roster
    confirmed = decide(f, request(f, release(f)), actor=f.pa)
    event = PersonnelScheduleEvent.objects.get(action="transfer_confirmed")
    assert hasattr(event, "notices")
    notice = event.notices.get(person=f.original_person)
    # PA 同意后通知原 PM：标题写明代办人和“长期使用已同意”。
    assert "代办" in notice.title and "长期使用已同意" in notice.title
    calls = []

    def send(person_id, text, *, message_key):
        calls.append(message_key)
        if len(calls) == 1:
            raise RuntimeError("private remote detail")
        return "om_test"

    monkeypatch.setattr(integration, "send_personnel_schedule_notice", send)
    assert services.deliver_personnel_notice(notice.pk) == "FAILED"
    assert services.deliver_personnel_notice(notice.pk) == "SENT"
    assert services.deliver_personnel_notice(notice.pk) == "SENT"
    assert len(calls) == 2 and calls[0] == calls[1]
    assert event.notices.filter(person=f.original_person).count() == 1
    assert confirmed["result"]["status"] == "CONFIRMED"


def test_pending_reroutes_only_with_current_work_proof_and_preserves_release(roster):
    from modules.annotation.models import PersonnelArrangement

    f = roster
    pending = request(f, release(f))
    plan = PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"])
    original = dict(plan.source)
    # Simulate an independently verified intervening transfer of management and WORK.
    f.worker.manager = f.receiver_person
    f.worker.save(update_fields=["manager"])
    f.period.manager = f.receiver_person
    f.period.save(update_fields=["manager"])
    f.extra.pm = f.receiver_person
    f.extra.save(update_fields=["pm"])
    work = PersonnelArrangement.objects.get(kind="WORK", project=f.extra, person=f.worker)
    work.manager = f.receiver_person
    work.source = {"evidence_id": f.evidence.pk}
    work.save(update_fields=["manager", "source"])
    assert not services.personnel_schedule_todos(f.original)
    assert services.personnel_schedule_todos(f.receiver)[0]["project_id"] == f.extra.pk
    assert decide(f, pending)["error_code"] == "FORBIDDEN"
    result = decide(
        f,
        pending,
        key="new",
        actor=f.receiver,
        project_id=f.extra.pk,
        represented_pm_id=f.receiver_person.pk,
    )
    assert result["status"] == "SUCCEEDED", result
    plan.refresh_from_db()
    assert plan.source["original_pm_id"] == original["original_pm_id"]
    assert plan.source["original_project_id"] == original["original_project_id"]
    assert plan.source["handling_project_id"] == f.extra.pk


def test_durable_personal_inbox_scope_and_read_count(roster):
    from modules.annotation.use_cases import notification_center as center

    f = roster
    pending = request(f, release(f))
    event = PersonnelScheduleEvent.objects.get(action="transfer_requested")
    notice = event.notices.get(person=f.original_person)
    page = center.notification_center_list(f.original)
    key = f"schedule:{notice.pk}"
    assert key in {row["id"] for row in page["items"]}
    assert key not in {row["id"] for row in center.notification_center_list(f.receiver)["items"]}
    assert (
        page["unread_count"] == center.notification_center_unread_count(f.original)["unread_count"]
    )
    center.notification_center_read(f.original, key)
    assert (
        center.notification_center_unread_count(f.original)["unread_count"]
        == page["unread_count"] - 1
    )
    assert str(pending["result"]["arrangement_id"]) in notice.target_url


def test_confirmed_same_pm_with_replaced_period_requires_new_validation(roster, monkeypatch):
    from datetime import timedelta

    from modules.annotation.models import PersonnelManagementPeriod

    f = roster
    plan = decide(f, request(f, release(f)))
    f.period.ends_on = TOMORROW - timedelta(days=1)
    f.period.save(update_fields=["ends_on"])
    PersonnelManagementPeriod.objects.create(
        person=f.worker,
        manager=f.original_person,
        starts_on=TOMORROW,
        evidence=f.evidence,
        confirmed_by=f.original,
        classification="FULL_TIME",
    )
    set_date(monkeypatch, TOMORROW)
    result = services.run_personnel_job(
        "transfer", plan["result"]["arrangement_id"], plan["version"]
    )
    assert result["status"] == "BLOCKED"


def test_beat_retries_paused_project_and_ignores_superseded_version(roster, monkeypatch):
    from modules.annotation.models import PersonnelScheduleExecution

    f = roster
    confirmed = decide(f, request(f, release(f)))
    pk = confirmed["result"]["arrangement_id"]
    key = ("transfer", pk, confirmed["version"])
    set_date(monkeypatch, TOMORROW)
    f.target.status = "PAUSED"
    f.target.save(update_fields=["status"])
    assert services.run_personnel_job(*key)["status"] == "BLOCKED"
    assert PersonnelScheduleExecution.objects.get(subject_id=pk).error_code == "PROJECT_INELIGIBLE"
    f.target.status = "OPERATING"
    f.target.save(update_fields=["status"])
    assert services.run_personnel_job("transfer", pk, confirmed["version"] - 1)["status"] == "STALE"
    assert key in services.discover_personnel_jobs()
    assert services.run_personnel_job(*key)["status"] == "ACTIVE"


def test_recovery_processes_unhandled_source_and_keeps_backfill_until_confirmed(
    historical, monkeypatch
):
    from modules.annotation import tasks
    from modules.annotation.models import PersonnelOutputObservation, ProjectOutputFact
    from modules.annotation.use_cases.personnel_reconciliation import capture_output

    from .test_personnel_reconciliation import configure
    from .test_personnel_transfers import decision_row

    f, row, _ = historical
    configure(f)
    obs = capture_output(ProjectOutputFact.objects.get(project=f.target))
    key = ("observation", obs.pk, obs.processing_version)
    jobs = []
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *args: jobs.append(args))
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *args: None)
    from django.test import TestCase

    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    assert key in jobs
    assert services.run_personnel_job(*key)["status"] == "COMPLETE"
    assert PersonnelOutputObservation.objects.get(pk=obs.pk).processed
    (todo,) = services.personnel_schedule_todos(f.receiver)
    assert todo["kind"] == "PERSONNEL_BACKFILL"
    [inbox] = services.scheduling_pending_inbox_items(f.receiver)
    assert inbox["key"] == f"PERSONNEL_BACKFILL:{todo['case_id']}"
    assert inbox["target_url"] == todo["target_url"]
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 1
    row.update(evidence_ids=[obs.evidence_id])
    (pending,) = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="past", rows=[row]
    )
    assert services.personnel_schedule_todos(f.receiver)[0]["case_id"] == todo["case_id"]
    assert services.scheduling_pending_inbox_items(f.receiver) == []
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 0
    assert services.personnel_schedule_todos(f.original)[0]["historical"]
    (decided,) = services.decide_personnel_backfills(
        f.original, kind="TRANSFER", request_key="past-ok", rows=[decision_row(f, pending)]
    )
    assert decided["status"] == "SUCCEEDED"
    assert services.personnel_schedule_todos(f.receiver) == []


def test_backfill_inbox_keeps_historical_read_and_excludes_denied_current_project(historical):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation

    from modules.annotation.models import ProjectOutputFact

    from .test_personnel_reconciliation import configure, publish

    f, _, _ = historical
    configure(f)
    publish(ProjectOutputFact.objects.get(project=f.target))
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    [item] = services.scheduling_pending_inbox_items(f.receiver)
    assert item["kind"] == "PERSONNEL_BACKFILL"
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 1

    f.target.pm = f.receiver_person
    f.target.save(update_fields=["pm"])
    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", "all")
    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", "self", effect="deny")
    case_id = int(item["key"].split(":")[1])
    with pytest.raises(PermissionDenied):
        services.personnel_output_case(f.receiver, project_id=f.target.pk, case_id=case_id)
    assert services.scheduling_pending_inbox_items(f.receiver) == []
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 0


def test_inbox_backfill_remains_for_a_later_unrequested_observation(historical):
    from datetime import timedelta

    from modules.annotation.models import ProjectOutputFact, SchedulingProjectManagerPeriod

    from .test_personnel_reconciliation import configure, publish

    f, command, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    publish(fact)
    [case] = services.personnel_output_reviews(f.receiver, project_id=f.target.pk)
    command["evidence_ids"] = [case["details"][0]["evidence_id"]]
    [loan] = services.request_personnel_backfills(
        f.receiver, kind="SECONDMENT", request_key="first-day-only", rows=[command]
    )
    assert loan["status"] == "SUCCEEDED"
    assert services.scheduling_pending_inbox_items(f.receiver) == []

    next_day = fact.work_date + timedelta(days=1)
    SchedulingProjectManagerPeriod.objects.filter(project__in=[f.source, f.target]).update(
        ends_on=next_day
    )
    fact.pk = None
    fact.work_date = next_day
    fact.source_record_key = "next-day"
    fact.save(force_insert=True)
    publish(fact)
    [mixed] = services.personnel_output_reviews(f.receiver, project_id=f.target.pk)
    assert mixed["case_id"] == case["case_id"] and mixed["status"] == "PENDING_CONFIRMATION"
    assert [d["pending"] for d in mixed["details"]] == [True, False]
    [item] = services.scheduling_pending_inbox_items(f.receiver)
    assert item["key"] == f"PERSONNEL_BACKFILL:{case['case_id']}"
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 1


def test_real_transfer_reassigns_outstanding_loan_to_new_pm(loan_roster, settings, monkeypatch):
    from datetime import timedelta

    from django.test import TestCase
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation import tasks
    from modules.annotation.models import PersonnelArrangement, Project

    from .test_personnel_loans import decide as loan_decide
    from .test_personnel_loans import request as loan_request

    f = loan_roster
    third, manager = create_ready_actor(settings, suffix="third-scheduler")
    for action in ("request", "confirm", "read"):
        grant_operation(manager, f"annotation.{action}_personnel_schedule", scope="self")
    intervening = Project.objects.create(
        project_code="HANDOVER",
        project_name="交接项目",
        customer=f.target.customer,
        pm=manager,
        status="OPERATING",
    )
    published = release(f)
    pending = loan_request(
        f, published, starts_on=TOMORROW + timedelta(days=1), ends_on=TOMORROW + timedelta(days=2)
    )
    from .test_personnel_transfers import request_row

    (moved,) = services.request_personnel_transfers(
        third,
        request_key="intervening",
        rows=[request_row(f, published, project_id=intervening.pk, represented_pm_id=manager.pk)],
    )
    approved = decide(f, moved)
    set_date(monkeypatch, TOMORROW)
    assert (
        services.run_personnel_job(
            "transfer", moved["result"]["arrangement_id"], approved["version"]
        )["status"]
        == "ACTIVE"
    )
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *a: None)
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
        services.recover_personnel_schedules()
    (todo,) = services.personnel_schedule_todos(third)
    assert todo["project_id"] == intervening.pk
    assert not services.personnel_schedule_todos(f.original)
    reroute = PersonnelScheduleEvent.objects.get(action="route_changed")
    assert set(reroute.notices.values_list("person_id", flat=True)) == {
        f.receiver_person.pk,
        manager.pk,
    }
    assert reroute.notices.get(person=manager).target_url == todo["target_url"]
    assert reroute.notices.get(person=f.receiver_person).target_url.endswith(
        f"project_id={f.target.pk}"
    )
    decision = loan_decide(
        f,
        pending,
        actor=third,
        project_id=intervening.pk,
        represented_pm_id=manager.pk,
        version=todo["version"],
    )
    assert decision["status"] == "SUCCEEDED", decision
    plan = PersonnelArrangement.objects.get(pk=todo["arrangement_id"])
    assert plan.source["original_pm_id"] == f.original_person.pk
    assert plan.source["handling_pm_id"] == manager.pk
    set_date(monkeypatch, TOMORROW + timedelta(days=1))
    assert services.run_personnel_job("start_loan", plan.pk, plan.version)["status"] == "ACTIVE"


def test_current_project_roles_receive_one_resume_without_confirm_rights(intern):
    from modules.annotation.models import ProjectRoleAssignment

    from .test_intern_rests import claim, plan

    f = intern
    for role in ("PA", "QA"):
        ProjectRoleAssignment.objects.create(project=f.target, person=f.pa_role.person, role=role)
    planned = plan(f)
    leave = services.run_personnel_job(
        "start_rest", planned["result"]["arrangement_id"], planned["version"]
    )
    claimed = claim(f, leave)
    assert (
        services.run_personnel_job(
            "resume_rest", claimed["result"]["arrangement_id"], claimed["version"]
        )["status"]
        == "ACTIVE"
    )
    event = PersonnelScheduleEvent.objects.get(action="rest_resumed")
    assert set(event.notices.values_list("person_id", flat=True)) == {
        f.pa_role.person_id,
        f.receiver_person.pk,
        f.worker.pk,
    }


def test_future_rest_notice_includes_planned_business_date_and_pa(intern):
    from .test_intern_rests import plan

    f = intern
    planned = plan(f, starts_on=TOMORROW, actor=f.pa)
    event = PersonnelScheduleEvent.objects.get(action="rest_planned")
    assert event.actor_id == f.pa.pk
    inbox = event.notices.get(person=f.original_person)
    assert "调休" in inbox.title and "长期使用" not in inbox.title
    assert TOMORROW.isoformat() in inbox.title
    assert f.pa_role.person.name in inbox.title
    # 调休记录统一在在项人员页的调休页签打开。
    assert inbox.target_url.startswith(
        f"/project-people?view=rests&arrangement_id={planned['result']['arrangement_id']}"
    )


def test_release_due_without_live_project_notifies_original_and_coordinator(
    roster, settings, monkeypatch
):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.models import PersonnelArrangement, ProjectMember

    f = roster
    _, pmo = create_ready_actor(settings, suffix="schedule-pmo")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(pmo, code, scope="all")
    plan = release(f)
    PersonnelArrangement.objects.filter(person=f.worker, kind="WORK").update(
        status="ENDED", ends_on=TOMORROW
    )
    ProjectMember.objects.filter(person=f.worker).update(status="EXITED")
    f.extra.status = f.source.status = "CANCELLED"
    f.extra.save()
    f.source.save()
    set_date(monkeypatch, TOMORROW)
    key = ("release", plan["result"]["arrangement_id"], plan["version"])
    assert services.run_personnel_job(*key)["status"] == "COMPLETE"
    services.run_personnel_job(*key)
    assert (
        PersonnelScheduleEvent.objects.get(action="release_due").notices.get().person_id
        == f.original_person.pk
    )
    assert set(
        PersonnelScheduleEvent.objects.get(action="coordination").notices.values_list(
            "person_id", flat=True
        )
    ) == {pmo.pk, f.original_person.pk}


def test_correction_notifies_claim_pm_and_coordinator_with_actual_day(
    intern, settings, monkeypatch
):
    from datetime import timedelta

    from tests.granular_helpers import create_ready_actor, grant_operation

    from .test_intern_rests import claim, plan, start
    from .test_personnel_loans import create_hours
    from .test_personnel_reconciliation import configure, publish
    from .test_personnel_transfers import TODAY

    f = intern
    _, pmo = create_ready_actor(settings, suffix="correction-pmo")
    for key in ("view_project", "confirm_personnel_schedule", "read_personnel_schedule"):
        grant_operation(pmo, f"annotation.{key}", scope="all")
    configure(f)
    leave = start(plan(f))
    claim(f, leave, starts_on=TODAY + timedelta(days=3))
    set_date(monkeypatch, TOMORROW)
    # No historical project PM proof: do not infer today's PM from a publication.
    publish(create_hours(f, f.target, "2", day=TOMORROW))
    event = PersonnelScheduleEvent.objects.get(action="rest_corrected")
    assert set(event.notices.values_list("person_id", flat=True)) == {
        f.worker.pk,
        f.original_person.pk,
        f.receiver_person.pk,
        pmo.pk,
    }
    assert TOMORROW.isoformat() in event.notices.get(person=f.worker).title


def test_manual_notice_redelivery_after_retry_limit_only_resends_notice(
    roster, monkeypatch, settings
):
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    from modules.integration import services as integration

    f = roster
    request(f, release(f))
    notice = PersonnelScheduleEvent.objects.get(action="transfer_requested").notices.get()
    calls = []

    def fail(*args, **kwargs):
        calls.append(kwargs["message_key"])
        raise RuntimeError

    monkeypatch.setattr(integration, "send_personnel_schedule_notice", fail)
    for _ in range(5):
        assert services.deliver_personnel_notice(notice.pk) == "FAILED"
    assert len(calls) == 4
    monkeypatch.setattr(
        integration,
        "send_personnel_schedule_notice",
        lambda *args, **kwargs: calls.append(kwargs["message_key"]),
    )
    assert services.deliver_personnel_notice(notice.pk, manual_retry=True) == "SENT"
    assert len(set(calls)) == 1
    assert len(services.personnel_schedule_todos(f.original)) == 1


def test_pending_inbox_requires_read_and_matches_confirmation_record(roster):
    from tests.granular_helpers import grant_operation

    f = roster
    requested = request(f, release(f))
    assert services.scheduling_pending_inbox_items(f.pa) == []
    assert services.personnel_schedule_todo_counts(f.pa)["confirm"] == 0
    grant_operation(f.pa_role.person, "annotation.read_personnel_schedule", "self")
    [item] = services.scheduling_pending_inbox_items(f.pa)
    pk = requested["result"]["arrangement_id"]
    assert item["key"] == f"PERSONNEL_CONFIRM:{pk}"
    assert item["project_id"] == f.source.pk and item["person_name"] == f.worker.name
    assert "arrangement_id=" + str(pk) in item["target_url"]
    assert services.scheduling_pending_inbox_items(f.receiver) == []
    assert services.personnel_schedule_todo_counts(f.pa)["confirm"] == 1
    decide(f, requested, actor=f.pa)
    assert services.scheduling_pending_inbox_items(f.pa) == []


def test_work_center_and_badge_match_confirmation_authority(roster):
    from tests.granular_helpers import grant_operation

    from modules.approval import services as approval

    f = roster
    grant_operation(f.pa_role.person, "annotation.read_personnel_schedule", "self")
    grant_operation(f.pa_role.person, "annotation.view_project", "self")
    before = approval.todo_count(f.pa)["count"]
    pending = request(f, release(f))
    assert approval.todo_count(f.pa)["count"] == before + 1
    project_rows = services.project_work_items(f.pa, category="PROJECT")
    assert all(row["kind"] != "PERSONNEL_CONFIRM" for row in project_rows["items"])
    rows = services.project_work_items(f.pa, category="ALL")
    actionable = [row for row in rows["items"] if row["kind"] == "PERSONNEL_CONFIRM"]
    assert len(actionable) == 1
    assert f"arrangement_id={pending['result']['arrangement_id']}" in actionable[0]["target_url"]
    counts = services.personnel_schedule_todo_counts(f.pa)
    assert counts == {"confirm": 1, "backfill": 0, "coordination": 0, "returns": 0}
    decide(f, pending, actor=f.pa)
    assert approval.todo_count(f.pa)["count"] == before


def test_inbox_does_not_offer_return_when_read_scope_excludes_borrowing_project(
    loan_roster, monkeypatch
):
    from datetime import timedelta

    from tests.granular_helpers import grant_operation

    from .test_personnel_loans import decide as decide_loan
    from .test_personnel_loans import request as request_loan
    from .test_personnel_loans import start
    from .test_personnel_transfers import TODAY

    f = loan_roster
    active = start(decide_loan(f, request_loan(f, release(f, starts_on=TODAY))))
    set_date(monkeypatch, TOMORROW + timedelta(days=1))
    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", "all")
    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", "self", effect="deny")
    page = services.scheduling_rows(
        f.receiver, view="requests", project_id=f.target.pk, arrangement_id=active["arrangement_id"]
    )
    assert "return" not in page["items"][0]["actions"]
    assert services.scheduling_pending_inbox_items(f.receiver) == []
    assert services.personnel_schedule_todo_counts(f.receiver)["returns"] == 0


def test_overdue_loan_return_todo_reaches_only_borrowing_side(loan_roster, monkeypatch):
    from datetime import timedelta

    from tests.granular_helpers import grant_operation

    from modules.annotation.models import ProjectRoleAssignment
    from modules.approval import services as approval

    from .test_personnel_loans import decide as decide_loan
    from .test_personnel_loans import request as request_loan
    from .test_personnel_loans import return_loan, start
    from .test_personnel_transfers import TODAY

    f = loan_roster
    active = start(decide_loan(f, request_loan(f, release(f, starts_on=TODAY))))
    grant_operation(f.pa_role.person, "annotation.return_personnel_schedule", scope="self")
    grant_operation(f.pa_role.person, "annotation.read_personnel_schedule", scope="self")
    ProjectRoleAssignment.objects.create(project=f.target, person=f.pa_role.person, role="PA")
    # 原 PM 即使有归还权限，也不是借入方，不收归还待办。
    grant_operation(f.original_person, "annotation.return_personnel_schedule", scope="self")
    set_date(monkeypatch, TOMORROW)
    assert services.personnel_schedule_todo_counts(f.receiver)["returns"] == 0
    set_date(monkeypatch, TOMORROW + timedelta(days=1))
    before = approval.todo_count(f.receiver)["count"]
    target = (
        f"/project-people?view=requests&arrangement_id={active['arrangement_id']}"
        f"&project_id={f.target.pk}"
    )
    for actor in (f.receiver, f.pa):
        (todo,) = [
            t for t in services.personnel_schedule_todos(actor) if t["kind"] == "PERSONNEL_RETURN"
        ]
        assert todo["target_url"] == target
        assert todo["title"] == "短期使用已到期待归还"
        assert todo["represented_pm_id"] == f.receiver_person.pk
        assert services.personnel_schedule_todo_counts(actor)["returns"] == 1
        [inbox] = services.scheduling_pending_inbox_items(actor)
        assert inbox["key"] == f"PERSONNEL_RETURN:{active['arrangement_id']}"
        assert inbox["target_url"] == target
    assert services.personnel_schedule_todo_counts(f.original)["returns"] == 0
    assert return_loan(f, active)["result"]["status"] == "RETURNED"
    assert services.personnel_schedule_todo_counts(f.receiver)["returns"] == 0
    assert approval.todo_count(f.receiver)["count"] == before - 1


def test_same_output_revision_requeued_after_project_history_change(historical, monkeypatch):
    from django.test import TestCase

    from modules.annotation import tasks
    from modules.annotation.models import ProjectOutputFact
    from modules.annotation.use_cases.personnel_reconciliation import (
        capture_output,
        queue_project_recheck,
    )

    from .test_personnel_reconciliation import configure

    f, _, _ = historical
    configure(f)
    observation = capture_output(ProjectOutputFact.objects.get(project=f.target))
    (first,) = services.discover_personnel_jobs()
    assert services.run_personnel_job(*first)["status"] == "COMPLETE"
    queued = []
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *key: queued.append(key))
    with TestCase.captureOnCommitCallbacks(execute=True):
        queue_project_recheck(f.target.pk, observation.work_date)
    assert queued and queued[0] != first
    assert queued == services.discover_personnel_jobs()
    services.run_personnel_job(*first)
    observation.refresh_from_db()
    assert not observation.processed
    assert services.run_personnel_job(*queued[0])["status"] == "COMPLETE"
    observation.refresh_from_db()
    assert observation.processed


@pytest.mark.parametrize("kind", ["TRANSFER", "SECONDMENT"])
def test_new_origin_equal_to_requested_target_cannot_approve_duplicate_work(
    loan_roster, monkeypatch, kind
):
    from datetime import timedelta

    from .test_personnel_loans import decide as decide_loan
    from .test_personnel_loans import request as request_loan

    f = loan_roster
    published = release(f)
    args = {"starts_on": TOMORROW + timedelta(days=1)}
    if kind == "SECONDMENT":
        args["ends_on"] = TOMORROW + timedelta(days=2)
    pending = (request_loan if kind == "SECONDMENT" else request)(
        f, published, key="pending", **args
    )
    moved = decide(f, request(f, published, key="now"))
    set_date(monkeypatch, TOMORROW)
    assert (
        services.run_personnel_job("transfer", moved["result"]["arrangement_id"], moved["version"])[
            "status"
        ]
        == "ACTIVE"
    )
    decision = (decide_loan if kind == "SECONDMENT" else decide)(
        f,
        pending,
        key="duplicate",
        actor=f.receiver,
        project_id=f.target.pk,
        represented_pm_id=f.receiver_person.pk,
    )
    assert decision["error_code"] == "SAME_PROJECT"


def test_blocked_scans_leave_transient_failure_budget(roster, monkeypatch):
    from modules.annotation.use_cases import personnel_jobs

    f = roster
    confirmed = decide(f, request(f, release(f)))
    key = ("transfer", confirmed["result"]["arrangement_id"], confirmed["version"])
    set_date(monkeypatch, TOMORROW)
    f.target.status = "PAUSED"
    f.target.save()
    for _ in range(4):
        assert services.run_personnel_job(*key)["status"] == "BLOCKED"
    f.target.status = "OPERATING"
    f.target.save()
    with monkeypatch.context() as m:

        def temporary_failure(*args, **kwargs):
            raise RuntimeError

        m.setattr(personnel_jobs, "activate_personnel_transfer", temporary_failure)
        assert services.run_personnel_job(*key)["status"] == "FAILED"
    assert key in services.discover_personnel_jobs()
    assert services.run_personnel_job(*key)["status"] == "ACTIVE"


@pytest.mark.parametrize("kind", ["transfer", "start_loan"])
def test_legacy_approval_without_period_version_needs_review(loan_roster, monkeypatch, kind):
    from modules.annotation.models import PersonnelArrangement

    from .test_personnel_loans import decide as loan_decide
    from .test_personnel_loans import request as loan_request

    f = loan_roster
    apply, approve = (request, decide) if kind == "transfer" else (loan_request, loan_decide)
    confirmed = approve(f, apply(f, release(f), starts_on=TOMORROW))
    plan = PersonnelArrangement.objects.get(pk=confirmed["result"]["arrangement_id"])
    plan.source = {k: v for k, v in plan.source.items() if not k.startswith("handling_")}
    plan.save(update_fields=["source"])
    event = PersonnelScheduleEvent.objects.get(
        action="transfer_confirmed" if kind == "transfer" else "loan_confirmed"
    )
    for record, field in ((event, "payload"), (event.item, "result")):
        setattr(
            record,
            field,
            {k: v for k, v in getattr(record, field).items() if not k.startswith("handling_")},
        )
        record.save(update_fields=[field])
    saved = dict(plan.source)
    set_date(monkeypatch, TOMORROW)
    result = services.run_personnel_job(kind, plan.pk, plan.version)
    assert result["status"] == "BLOCKED"
    plan.refresh_from_db()
    assert (plan.status, plan.source) == ("CONFIRMED", saved)


def test_only_verified_work_can_replace_exited_membership(roster):
    from modules.annotation.models import PersonnelArrangement, ProjectMember

    f = roster
    pending = request(f, release(f))
    ProjectMember.objects.filter(project=f.source, person=f.worker).update(status="EXITED")
    work = PersonnelArrangement.objects.get(project=f.extra, person=f.worker, kind="WORK")
    work.source = {"evidence_id": f.evidence.pk}
    work.save()
    assert services.personnel_schedule_todos(f.pa) == []
    assert decide(f, pending, actor=f.pa)["error_code"] == "FORBIDDEN"
    (todo,) = services.personnel_schedule_todos(f.original)
    assert todo["project_id"] == f.extra.pk
    assert decide(f, pending, key="rerouted", project_id=f.extra.pk)["status"] == "SUCCEEDED"
    plan = PersonnelArrangement.objects.get(pk=todo["arrangement_id"])
    assert plan.source["handling_work_id"] == work.pk


def test_origin_notice_link_and_absolute_feishu_entry(roster, settings, monkeypatch):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.models import ProjectRoleAssignment
    from modules.integration import services as integration

    from .test_personnel_transfers import request_row

    f = roster
    pa, person = create_ready_actor(settings, suffix="receiver-pa")
    grant_operation(person, "annotation.request_personnel_schedule", scope="self")
    ProjectRoleAssignment.objects.create(project=f.target, person=person, role="PA")
    (pending,) = services.request_personnel_transfers(
        pa, request_key="via-pa", rows=[request_row(f, release(f))]
    )
    event = PersonnelScheduleEvent.objects.get(action="transfer_requested")
    origin = event.notices.get(person=f.original_person)
    receiver = event.notices.get(person=f.receiver_person)
    assert origin.target_url == services.personnel_schedule_todos(f.pa)[0]["target_url"]
    assert receiver.target_url.endswith(f"project_id={f.target.pk}")
    decide(f, pending, actor=f.pa)
    decision = PersonnelScheduleEvent.objects.get(action="transfer_confirmed")
    assert decision.notices.get(person=f.original_person).target_url == origin.target_url
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    messages = []
    monkeypatch.setattr(
        integration,
        "send_personnel_schedule_notice",
        lambda pk, text, **kwargs: messages.append(text),
    )
    assert services.deliver_personnel_notice(origin.pk) == "SENT"
    assert messages[0].endswith("https://erp.example.test" + origin.target_url)


@pytest.mark.parametrize("coordinate", [False, True])
def test_unrelated_pm_plans_do_not_increase_badge_queries(roster, coordinate):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import grant_operation

    from modules.annotation.models import PersonnelArrangement

    f = roster
    if coordinate:
        for code in ("view_project", "read_personnel_schedule", "confirm_personnel_schedule"):
            grant_operation(f.receiver_person, f"annotation.{code}", scope="all")
    pending = request(f, release(f))
    plan = PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"])

    def measure():
        with CaptureQueriesContext(connection) as queries:
            assert services.personnel_schedule_todo_counts(f.receiver) == {
                "confirm": 0,
                "backfill": 0,
                "coordination": 0,
                "returns": 0,
            }
        return len(queries)

    before = measure()
    for _ in range(12):
        plan.pk = None
        plan.save()
    assert measure() <= before + 2


def test_count_ignores_other_historical_cases_and_skips_detail(historical, mocker, settings):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.models import PersonnelOutputCase, ProjectOutputFact
    from modules.annotation.use_cases import personnel_reconciliation as reconciliation

    from .test_personnel_reconciliation import configure

    f, _, _ = historical
    configure(f)
    obs = reconciliation.capture_output(ProjectOutputFact.objects.get(project=f.target))
    services.run_personnel_job("observation", obs.pk, obs.processing_version)
    case = PersonnelOutputCase.objects.get()
    outsider, employee = create_ready_actor(settings, suffix="other-case-reader")
    grant_operation(employee, "annotation.recheck_personnel_schedule", scope="self")

    def measure():
        with CaptureQueriesContext(connection) as queries:
            assert services.personnel_schedule_todo_counts(outsider)["backfill"] == 0
        return len(queries)

    before = measure()
    for _ in range(12):
        case.pk = None
        case.save()
        case.observations.add(obs)
    assert measure() <= before + 2
    details = mocker.spy(reconciliation, "_last_assessment")
    assert services.personnel_schedule_todo_counts(f.receiver)["backfill"] == 13
    assert details.call_count == 0


def test_approval_losing_membership_cannot_activate_on_unverified_work(roster, monkeypatch):
    from modules.annotation.models import ProjectMember

    f = roster
    approved = decide(f, request(f, release(f)))
    ProjectMember.objects.filter(person=f.worker, project=f.source).update(status="EXITED")
    set_date(monkeypatch, TOMORROW)
    result = services.run_personnel_job(
        "transfer", approved["result"]["arrangement_id"], approved["version"]
    )
    assert result["status"] == "BLOCKED"


def test_missing_plan_snapshot_uses_only_its_matching_approval_event(roster, monkeypatch):
    from modules.annotation.models import PersonnelArrangement

    f = roster
    approved = decide(f, request(f, release(f)), actor=f.pa)
    plan = PersonnelArrangement.objects.get(pk=approved["result"]["arrangement_id"])
    del plan.source["handling_management_version"]
    plan.save(update_fields=["source"])
    set_date(monkeypatch, TOMORROW)
    assert services.run_personnel_job("transfer", plan.pk, plan.version)["status"] == "ACTIVE"


def test_coordinator_ids_batches_in_constant_queries_and_matches_exact_eligibility(
    roster, settings
):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.use_cases.personnel_notices import coordinator_ids

    _, pmo = create_ready_actor(settings, suffix="batch-coord-pmo")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(pmo, code, scope="all")
    admin_user, admin_person = create_ready_actor(settings, suffix="batch-coord-admin")
    admin_user.is_superuser = True
    admin_user.save(update_fields=["is_superuser"])
    _, self_only = create_ready_actor(settings, suffix="batch-coord-self")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(self_only, code, scope="self")

    expected = {pmo.pk, admin_person.pk}

    def measure():
        with CaptureQueriesContext(connection) as queries:
            assert coordinator_ids() == expected
        return len(queries)

    before = measure()
    for index in range(10):
        create_ready_actor(settings, suffix=f"batch-coord-extra-{index}")
    assert measure() <= before + 2


def test_recover_personnel_schedules_reuses_coordinator_resolution_across_open_cases(
    roster, settings, monkeypatch, mocker
):
    from datetime import timedelta

    from django.test import TestCase
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation import tasks
    from modules.annotation.models import PersonnelOutputCase, SchedulingProjectManagerPeriod
    from modules.annotation.use_cases import personnel_jobs

    f = roster
    _, pmo = create_ready_actor(settings, suffix="recover-batch-pmo")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(pmo, code, scope="all")
    for project, manager, actor in (
        (f.source, f.original_person, f.original),
        (f.target, f.receiver_person, f.receiver),
    ):
        SchedulingProjectManagerPeriod.objects.create(
            project=project,
            manager=manager,
            starts_on=TOMORROW - timedelta(days=10),
            evidence=f.evidence,
            confirmed_by=actor,
        )
    cases = [
        PersonnelOutputCase.objects.create(
            project=f.source if offset < 2 else f.target,
            person_id=f.worker.pk,
            reason="MANAGEMENT_UNVERIFIED",
            starts_on=TOMORROW - timedelta(days=offset + 2),
            ends_on=TOMORROW - timedelta(days=offset + 2),
        )
        for offset in range(5)
    ]
    monkeypatch.setattr(tasks.run_personnel_job_task, "delay", lambda *a: None)
    monkeypatch.setattr(tasks.deliver_personnel_notice_task, "delay", lambda *a: None)
    spy = mocker.spy(personnel_jobs, "coordinator_ids")
    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    assert spy.call_count == 1
    summary_events = list(
        PersonnelScheduleEvent.objects.filter(
            action="coordination", event_key__startswith="case_coordination:"
        ).order_by("pk")
    )
    assert len(summary_events) == 2
    assert {event.payload["project_id"] for event in summary_events} == {f.source.pk, f.target.pk}
    assert {cid for event in summary_events for cid in event.payload["case_ids"]} == {
        case.pk for case in cases
    }
    for event in summary_events:
        assert event.notices.filter(person=pmo).count() == 1

    with TestCase.captureOnCommitCallbacks(execute=True):
        services.recover_personnel_schedules()
    assert spy.call_count == 1


def test_recover_personnel_schedules_task_skips_when_locked_and_releases_lock(
    settings, monkeypatch, mocker
):
    from django.core.cache import cache

    from modules.annotation import tasks

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    recover = mocker.patch.object(
        services, "recover_personnel_schedules", return_value={"jobs": 1, "notices": 2}
    )
    cache.set(tasks.RECOVER_PERSONNEL_SCHEDULES_LOCK_KEY, "other-worker", timeout=60)
    assert tasks.recover_personnel_schedules_task() == {"jobs": 0, "notices": 0, "skipped": True}
    assert recover.call_count == 0
    assert cache.get(tasks.RECOVER_PERSONNEL_SCHEDULES_LOCK_KEY) == "other-worker"

    cache.delete(tasks.RECOVER_PERSONNEL_SCHEDULES_LOCK_KEY)
    assert tasks.recover_personnel_schedules_task() == {"jobs": 1, "notices": 2}
    assert recover.call_count == 1
    assert cache.get(tasks.RECOVER_PERSONNEL_SCHEDULES_LOCK_KEY) is None

    recover.side_effect = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        tasks.recover_personnel_schedules_task()
    assert cache.get(tasks.RECOVER_PERSONNEL_SCHEDULES_LOCK_KEY) is None
