from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import timedelta
from threading import Barrier

import pytest
from django.apps import apps
from django.db import close_old_connections, connection, connections
from django.test.utils import CaptureQueriesContext

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelScheduleEvent,
    PersonnelScheduleNotice,
    ProjectMember,
    ProjectOutputFact,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases.personnel_notices import prepare_schedule_notices
from modules.hr.models import Person

from . import test_intern_rests as rests
from . import test_personnel_loans as loans
from . import test_personnel_transfers as transfers
from .test_intern_rests import intern as intern
from .test_personnel_loans import historical as historical
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_reconciliation import configure, publish
from .test_personnel_transfers import TODAY, TOMORROW
from .test_personnel_transfers import roster as roster
from .test_scheduling_workspace import ROOT, authenticated_client

pytestmark = pytest.mark.django_db


def test_historical_transfer_payload_verifies_selected_days_without_loan_end(historical):
    f, row, _ = historical
    configure(f)
    review = publish(ProjectOutputFact.objects.get(project=f.target))(
        f.receiver, project_id=f.target.pk
    )[0]
    day = row["starts_on"]
    row.pop("ends_on")
    row.update(evidence_ids=[review["evidence_id"]], verified_through=day)
    client = authenticated_client(f.receiver)
    url = ROOT + "actions/backfill_transfer"
    SchedulingProjectManagerPeriod.objects.update(ends_on=day + timedelta(days=1))
    for index, invalid in enumerate(
        (
            {"ends_on": day},
            {"verified_through": day - timedelta(days=1)},
            {"verified_through": day + timedelta(days=1)},
        )
    ):
        response = client.post(
            url,
            {"request_key": f"invalid-{index}", "rows": [{**row, **invalid}]},
            content_type="application/json",
        )
        assert response.status_code == 200
        assert response.json()[0]["status"] == "FAILED"
    response = client.post(
        url, {"request_key": "history-ui", "rows": [row]}, content_type="application/json"
    )
    assert response.status_code == 200
    assert response.json()[0]["status"] == "SUCCEEDED"
    saved = PersonnelArrangement.objects.get(person=f.worker, kind="TRANSFER")
    assert saved.source["verified_through"] == day.isoformat()
    assert saved.ends_on is None


def test_release_operations_preserve_payroll_cost_and_membership(roster):
    f = roster
    work = list(PersonnelArrangement.objects.filter(kind="WORK", person=f.worker).values())
    members = list(ProjectMember.objects.filter(person=f.worker).values())
    with CaptureQueriesContext(connection) as captured:
        pub = transfers.release(f)
        change = services.change_personnel_releases(
            f.original,
            request_key="reschedule",
            rows=[transfers.decision_row(f, pub, starts_on=TODAY)],
        )[0]
        assert change["status"] == "SUCCEEDED"
        pending = transfers.request(f, change)
        withdrawn = services.withdraw_personnel_releases(
            f.original, request_key="withdraw", rows=[transfers.decision_row(f, change)]
        )[0]
        assert withdrawn["status"] == "SUCCEEDED"
    writes = [
        q["sql"].lower()
        for q in captured.captured_queries
        if q["sql"].startswith(("UPDATE ", "DELETE ", "INSERT "))
    ]
    cost_tables = {
        m._meta.db_table
        for m in apps.get_models()
        if m._meta.app_label == "payroll" or "cost" in m._meta.db_table
    }
    assert all(f'"{t}"' not in statement for t in cost_tables for statement in writes)
    assert list(ProjectMember.objects.filter(person=f.worker).values()) == members
    assert list(PersonnelArrangement.objects.filter(kind="WORK", person=f.worker).values()) == work
    f.period.refresh_from_db()
    assert (f.period.manager_id, f.period.ends_on) == (f.original_person.pk, None)
    assert (
        PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"]).status == "PENDING"
    )


@pytest.mark.parametrize("kind", ["TRANSFER", "SECONDMENT"])
def test_batch_decisions_apply_approval_rejection_and_keep_invalid_row_pending(roster, kind):
    f = roster
    module = transfers if kind == "TRANSFER" else loans
    pending_rows = []
    for index in range(3):
        subject = copy(f)
        if index:
            subject.worker = Person.objects.create(
                employee_no=f"batch-{index}",
                name="混合测试",
                employment_status="EMPLOYED",
                manager=f.original_person,
            )
            for baseline in (
                f.period,
                ProjectMember.objects.get(person=f.worker, project=f.source),
                PersonnelArrangement.objects.get(person=f.worker, project=f.source, kind="WORK"),
            ):
                duplicate = copy(baseline)
                duplicate.pk = None
                duplicate.person = subject.worker
                duplicate.save(force_insert=True)
        pub = transfers.release(subject, key=f"pub-{index}", starts_on=TODAY)
        pending = module.request(subject, pub, key=f"req-{index}")
        pending_rows.append(
            transfers.decision_row(
                subject, pending, approved=(index == 0), reason="有原项目安排" if index == 1 else ""
            )
        )
    decide = (
        services.decide_personnel_transfers
        if kind == "TRANSFER"
        else services.decide_personnel_loans
    )
    results = decide(f.pa, request_key="mixed", rows=pending_rows)
    assert [(r["status"], r["result"].get("status")) for r in results] == [
        ("SUCCEEDED", "CONFIRMED"),
        ("SUCCEEDED", "REJECTED"),
        ("FAILED", None),
    ]
    assert list(
        PersonnelArrangement.objects.filter(kind=kind)
        .order_by("pk")
        .values_list("status", flat=True)
    ) == ["CONFIRMED", "REJECTED", "PENDING"]


def test_changed_transfer_notifies_origin_and_invalid_change_preserves_plan(roster):
    f = roster
    initial = transfers.decide(f, transfers.request(f, transfers.release(f)))
    new_day = TOMORROW + timedelta(days=1)
    changed = services.change_personnel_transfers(
        f.receiver,
        request_key="valid-change",
        rows=[transfers.edit_row(f, initial, starts_on=new_day)],
    )[0]
    assert changed["status"] == "SUCCEEDED"
    event = PersonnelScheduleEvent.objects.get(action="transfer_changed")
    notice = event.notices.get(person=f.original_person)
    assert TOMORROW.isoformat() in notice.title and new_day.isoformat() in notice.title
    failed = services.change_personnel_transfers(
        f.receiver,
        request_key="bad-change",
        rows=[transfers.edit_row(f, changed, starts_on=TODAY - timedelta(days=1))],
    )[0]
    assert failed["status"] == "FAILED"
    plan = PersonnelArrangement.objects.get(pk=initial["result"]["arrangement_id"])
    assert (plan.starts_on, plan.status, plan.version) == (new_day, "CONFIRMED", changed["version"])
    assert PersonnelScheduleEvent.objects.filter(action="transfer_changed").count() == 1


@pytest.mark.parametrize("withdraw", [True, False])
def test_cancel_transfer_respects_source_release_and_returned_loan(
    loan_roster, monkeypatch, withdraw
):
    f = loan_roster
    pub = transfers.release(f, starts_on=TODAY)
    pending = transfers.request(f, pub)
    loan = loans.decide(f, loans.request(f, pub, ends_on=TODAY))
    assert loan["status"] == "SUCCEEDED"
    if withdraw:
        assert (
            services.withdraw_personnel_releases(
                f.original, request_key="withdraw", rows=[transfers.decision_row(f, pub)]
            )[0]["status"]
            == "SUCCEEDED"
        )
    # 2026-11-28 口径：借调确认后到归还前，任何 PM 都不能确认此人的长期使用。
    blocked = transfers.decide(f, pending)
    assert (blocked["status"], blocked["error_code"]) == ("FAILED", "LOAN_NOT_RETURNED")
    plan = PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"])
    assert (plan.status, plan.version) == ("PENDING", pending["version"])
    returned = loans.return_loan(f, loans.start(loan))
    assert returned["result"]["status"] == "RETURNED"
    confirmed = transfers.decide(f, pending, key="decide-after-return")
    assert confirmed["status"] == "SUCCEEDED"
    assert (
        services.cancel_personnel_transfers(
            f.receiver, request_key="cancel", rows=[transfers.edit_row(f, confirmed)]
        )[0]["status"]
        == "SUCCEEDED"
    )
    # 归还当日仍计入借调；取消长期使用不改动已归还的借调。
    assert transfers.pool(f) == []
    assert (
        PersonnelArrangement.objects.get(pk=loan["result"]["arrangement_id"]).status == "RETURNED"
    )
    transfers.set_date(monkeypatch, TOMORROW)
    assert bool(transfers.pool(f)) is (not withdraw)


def test_ended_target_claim_failure_preserves_pool_for_another_pm(intern):
    f = intern
    active = rests.start(rests.plan(f))
    f.target.status = "CLOSED"
    f.target.save(update_fields=["status"])
    assert rests.claim(f, active)["status"] == "FAILED"
    assert not PersonnelArrangement.objects.filter(
        leave_record_id=active["arrangement_id"], occupies_leave=True
    ).exists()
    assert rests.claim(f, active, local=True, key="second")["status"] == "SUCCEEDED"


def test_attendance_before_start_does_not_cancel_or_shorten_rest(intern, monkeypatch):
    f = intern
    configure(f)
    future = rests.plan(f, starts_on=TOMORROW)
    evidence = loans.create_hours(f, f.target, "3")
    publish(evidence)
    transfers.set_date(monkeypatch, TOMORROW)
    assert rests.start(future)["status"] == "ACTIVE"
    publish(evidence)
    leave = PersonnelArrangement.objects.get(pk=future["result"]["arrangement_id"])
    assert leave.restored_on is None and leave.starts_on == TOMORROW


def test_same_pm_other_project_attendance_preserves_actual_project_and_plan_difference(
    intern, monkeypatch
):
    f = intern
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    configure(f)
    SchedulingProjectManagerPeriod.objects.create(
        project=f.target,
        manager=f.original_person,
        starts_on=TODAY,
        evidence=f.evidence,
        confirmed_by=f.original,
    )
    active = rests.start(rests.plan(f))
    planned = rests.claim(f, active, local=True, starts_on=TODAY + timedelta(days=3))
    transfers.set_date(monkeypatch, TOMORROW)
    fact = loans.create_hours(f, f.target, "3", day=TOMORROW)
    publish(fact)
    fact.refresh_from_db()
    assert fact.project_id == f.target.pk and fact.attendance_hours == 3
    event = PersonnelScheduleEvent.objects.get(action="rest_corrected")
    assert event.payload["target_project_id"] == f.target.pk
    assert event.payload["claim_id"] == planned["result"]["arrangement_id"]
    assert event.payload["ownership_uncertain"]
    client = authenticated_client(f.original)
    for record in (active["arrangement_id"], planned["result"]["arrangement_id"]):
        query = {
            "view": "rests",
            "project_id": f.source.pk if record == active["arrangement_id"] else f.local.pk,
            "arrangement_id": record,
        }
        result = client.get(ROOT + "rows", query).json()["items"][0]["output_check"]
        assert result == {
            "work_date": TOMORROW.isoformat(),
            "status": "PROJECT_DIFFERENCE",
            "projects": [{"id": f.target.pk, "name": f.target.project_name}],
        }

    assert PersonnelArrangement.objects.get(pk=active["arrangement_id"]).restored_on == TOMORROW
    assert not ProjectMember.objects.filter(
        person=f.worker, status="ACTIVE", project=f.local
    ).exists()


@pytest.mark.parametrize(
    "action",
    [
        "transfer_requested",
        "transfer_confirmed",
        "transfer_changed",
        "transfer_cancelled",
        "release_published",
        "rest_planned",
        "rest_claimed",
        "loan_requested",
        "loan_cancelled",
        "loan_returned",
        # Historical proceedings emit the same transfer/loan actions with a distinct request item.
        "loan_confirmed",
    ],
)
def test_each_pa_action_notifies_the_represented_pm_once(roster, action):
    f = roster
    event = PersonnelScheduleEvent.objects.create(
        event_key="proxy-test",
        action=action,
        actor=f.pa,
        represented_pm=f.original_person,
        payload={
            "person_id": f.worker.pk,
            "original_pm_id": f.original_person.pk,
            "manager_id": f.receiver_person.pk,
            "project_id": f.target.pk,
            "arrangement_id": 1,
            "starts_on": TODAY.isoformat(),
            "ends_on": TOMORROW.isoformat(),
        },
    )
    prepare_schedule_notices(event)
    prepare_schedule_notices(event)
    notice = event.notices.get(person=f.original_person)
    assert f.pa_role.person.name in notice.title and "代办" in notice.title
    assert f.worker.name in notice.title and f"人员#{f.worker.pk}" not in notice.title
    assert "arrangement_id=1" in notice.target_url
    assert (TOMORROW if action == "loan_returned" else TODAY).isoformat() in notice.title


@pytest.mark.django_db(transaction=True)
def test_overdue_return_and_reminder_concurrently_produce_one_terminal_event(
    loan_roster, monkeypatch
):
    f = loan_roster
    active = loans.start(loans.decide(f, loans.request(f, transfers.release(f, starts_on=TODAY))))
    key, version = active["arrangement_id"], active["version"]
    overdue_day = TOMORROW + timedelta(days=1)
    barrier = Barrier(2)
    # 借入方在超期当天归还，与同一时刻的到期提醒任务竞争同一把人员锁。
    transfers.set_date(monkeypatch, overdue_day)

    def run(operation):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        returning = executor.submit(run, lambda: loans.return_loan(f, active))
        reminding = executor.submit(
            run, lambda: services.run_personnel_job("overdue_loan", key, version)
        )
        return_result = returning.result(timeout=20)
        remind_result = reminding.result(timeout=20)
    plan = PersonnelArrangement.objects.get(pk=key)
    assert return_result["status"] == "SUCCEEDED"
    assert (plan.status, plan.version, plan.ends_on) == ("RETURNED", version + 1, overdue_day)
    assert remind_result["status"] in {"COMPLETE", "STALE"}
    events = PersonnelScheduleEvent.objects
    assert events.filter(action="loan_returned").count() == 1
    assert not events.filter(action="loan_ended").exists()
    assert events.filter(action="loan_overdue").count() == (
        1 if remind_result["status"] == "COMPLETE" else 0
    )
    assert ("overdue_loan", key, version) not in services.discover_personnel_jobs()
    assert services.expire_personnel_loan(key, version=version)["status"] == "STALE"


@pytest.mark.parametrize("kind", ["TRANSFER", "EXTRACT"])
def test_effective_plan_detail_checks_actual_day_without_creating_todos(request, kind, monkeypatch):
    f = request.getfixturevalue("roster" if kind == "TRANSFER" else "intern")
    configure(f)
    if kind == "TRANSFER":
        pending = transfers.request(f, transfers.release(f))
        decided = transfers.decide(f, pending)
        transfers.set_date(monkeypatch, TOMORROW)
        activated = services.activate_personnel_transfer(
            decided["result"]["arrangement_id"], version=decided["version"]
        )
        view = "requests"
    else:
        active = rests.start(rests.plan(f))
        claimed = rests.claim(f, active, starts_on=TOMORROW)
        transfers.set_date(monkeypatch, TOMORROW)
        activated = rests.resume(claimed)
        view = "rests"
    assert activated["status"] == "ACTIVE"
    client = authenticated_client(f.receiver)
    query = {"view": view, "project_id": f.target.pk, "arrangement_id": activated["arrangement_id"]}

    def check():
        response = client.get(ROOT + "rows", query)
        assert response.status_code == 200
        return response.json()["items"][0]["output_check"]

    before = (
        PersonnelOutputCase.objects.count(),
        PersonnelScheduleNotice.objects.count(),
        services.personnel_schedule_todo_counts(f.receiver),
    )
    assert check() == {
        "work_date": TOMORROW.isoformat(),
        "status": "NEEDS_VERIFICATION",
        "projects": [],
    }
    assert before == (
        PersonnelOutputCase.objects.count(),
        PersonnelScheduleNotice.objects.count(),
        services.personnel_schedule_todo_counts(f.receiver),
    )
    fact = loans.create_hours(f, f.target, "3", day=TOMORROW)
    publish(fact)
    assert check() == {
        "work_date": TOMORROW.isoformat(),
        "status": "TARGET_ATTENDANCE",
        "projects": [{"id": f.target.pk, "name": f.target.project_name}],
    }
    if kind == "TRANSFER":
        origin = authenticated_client(f.original).get(
            ROOT + "rows", {**query, "project_id": f.source.pk}
        )
        assert origin.status_code == 200
        assert origin.json()["items"][0]["output_check"] == {
            "work_date": TOMORROW.isoformat(),
            "status": "NEEDS_VERIFICATION",
            "projects": [],
        }
    fact.attendance_hours = None
    fact.save()
    publish(fact)
    assert check()["status"] == "NEEDS_VERIFICATION"
    assert PersonnelArrangement.objects.get(pk=activated["arrangement_id"]).status == "ACTIVE"
