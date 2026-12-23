import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from threading import Event

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleEvent,
    PersonnelScheduleEvidence,
    Project,
    ProjectMember,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectRoleAssignment,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases import personnel_loans
from modules.audit.models import BusinessOperation

from .test_personnel_transfers import (
    TODAY,
    TOMORROW,
    decision_row,
    edit_row,
    pool,
    release,
    request_row,
    set_date,
)
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


@pytest.fixture
def loan_roster(roster):
    grant_operation(roster.receiver_person, "annotation.return_personnel_schedule", scope="self")
    return roster


def request(f, published, key="loan-request", **updates):
    row = request_row(f, published, starts_on=TODAY, ends_on=TOMORROW)
    row.update(updates)
    return services.request_personnel_loans(f.receiver, request_key=key, rows=[row])[0]


def decide(f, pending, key="loan-decision", *, actor=None, **updates):
    return services.decide_personnel_loans(
        actor or f.original, request_key=key, rows=[decision_row(f, pending, **updates)]
    )[0]


def start(confirmed):
    return services.start_personnel_loan(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )


def return_loan(f, active, key="loan-return"):
    plan = {"result": active, "version": active["version"]}
    return services.return_personnel_loans(f.receiver, request_key=key, rows=[edit_row(f, plan)])[0]


def staffing(f, day):
    return services.personnel_project_loans(f.receiver, project_id=f.target.pk, day=day)


def create_hours(f, project, hours, day=TODAY):
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        status="SUCCEEDED",
        source_version=1,
        logical_source_id="time-source",
        date_from=day,
        date_to=day,
    )
    return ProjectOutputFact.objects.create(
        project=project,
        person=f.worker,
        employee_no=f.worker.employee_no,
        person_key=f"person:{f.worker.pk}",
        source_version=1,
        logical_source_id="time-source",
        source_record_key="entry",
        last_job=job,
        work_date=day,
        confirmation_status="已确认",
        attendance_hours=hours,
    )


def test_same_day_loan_return_preserves_original_ownership_and_hours(loan_roster):
    f = loan_roster
    own = create_hours(f, f.source, "5")
    borrowed = create_hours(f, f.target, "3")
    published = release(f, starts_on=TODAY)
    pending = request(f, published, ends_on=TODAY)
    assert pending["result"]["status"] == "PENDING"
    assert pool(f) == [published["result"]]
    confirmed = decide(f, pending, actor=f.pa)
    assert confirmed["result"]["status"] == "CONFIRMED"
    assert staffing(f, TODAY) == []
    assert pool(f) == []
    active = start(confirmed)
    assert active["status"] == "ACTIVE"
    assert [record["person_id"] for record in staffing(f, TODAY)] == [f.worker.pk]
    returned = return_loan(f, active)
    assert returned["result"]["status"] == "RETURNED"
    assert staffing(f, TODAY)[0]["arrangement_id"] == active["arrangement_id"]
    assert staffing(f, TOMORROW) == []
    f.period.refresh_from_db()
    assert (f.period.manager_id, f.period.ends_on) == (f.original_person.pk, None)
    assert set(
        ProjectMember.objects.filter(person=f.worker, status="ACTIVE").values_list(
            "project_id", flat=True
        )
    ) == {f.source.pk, f.extra.pk}
    own.refresh_from_db()
    borrowed.refresh_from_db()
    assert (own.attendance_hours, borrowed.attendance_hours) == (Decimal(5), Decimal(3))
    event = PersonnelScheduleEvent.objects.get(action="loan_confirmed")
    assert (event.actor_id, event.represented_pm_id) == (f.pa.pk, f.original_person.pk)
    assert BusinessOperation.objects.filter(action="personnel_schedule.loan_returned").count() == 1


@pytest.mark.parametrize("withdraw", [False, True])
def test_early_return_frees_only_following_dates(loan_roster, monkeypatch, withdraw):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    active = start(decide(f, request(f, published, ends_on=TODAY + timedelta(days=5))))
    if withdraw:
        row = edit_row(f, published, project_id=f.source.pk, represented_pm_id=f.original_person.pk)
        assert (
            services.withdraw_personnel_releases(f.original, request_key="withdraw", rows=[row])[0][
                "result"
            ]["status"]
            == "WITHDRAWN"
        )
    returned = return_loan(f, active)
    assert returned["result"]["ends_on"] == TODAY.isoformat()
    assert returned["result"]["planned_ends_on"] == (TODAY + timedelta(days=5)).isoformat()
    assert pool(f) == []
    assert len(staffing(f, TODAY)) == 1
    assert staffing(f, TOMORROW) == []
    set_date(monkeypatch, TOMORROW)
    assert pool(f) == ([] if withdraw else [published["result"]])


def test_overdue_loan_stays_held_and_reminds_three_parties_daily_at_10am(
    loan_roster, settings, monkeypatch
):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    from tests.granular_helpers import create_ready_actor

    from .test_scheduling_workspace import ROOT, authenticated_client

    f = loan_roster
    _, target_pa_person = create_ready_actor(settings, suffix="loan-target-pa")
    target_pa = ProjectRoleAssignment.objects.create(
        project=f.target, person=target_pa_person, role="PA"
    )
    pmo_actor, pmo_person = create_ready_actor(settings, suffix="loan-pmo")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(pmo_person, code, scope="all")

    confirmed = decide(f, request(f, release(f, starts_on=TODAY)))
    active = start(confirmed)
    loan_id, version = active["arrangement_id"], active["version"]
    assert start(confirmed)["status"] == "STALE"
    set_date(monkeypatch, TOMORROW)
    assert services.expire_personnel_loan(loan_id, version=version)["status"] == "NOT_DUE"
    assert not any(op == "overdue_loan" for op, _, _ in services.discover_personnel_jobs())

    overdue_day1 = TOMORROW + timedelta(days=1)
    # 1. 北京时间 10:00 之前（09:59）不触发当日超期催办。
    before_10 = datetime.combine(overdue_day1, time(9, 59), ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(timezone, "now", lambda: before_10)
    assert not any(op == "overdue_loan" for op, _, _ in services.discover_personnel_jobs())
    assert services.expire_personnel_loan(loan_id, version=version) == {
        "status": "BLOCKED",
        "version": version,
        "error_code": "RETURN_REQUIRED",
    }

    # 2. 到达北京时间 10:00：向借入 PM/PA、原所属 PM/PA、PMO 发送第 1 天双通道催办。
    set_date(monkeypatch, overdue_day1)
    jobs = services.discover_personnel_jobs()
    assert ("end_loan", loan_id, version) not in jobs
    day1_key = ("overdue_loan", loan_id, int(overdue_day1.strftime("%Y%m%d")))
    assert day1_key in jobs
    assert services.run_personnel_job(*day1_key)["status"] == "COMPLETE"
    services.run_personnel_job(*day1_key)
    assert day1_key not in services.discover_personnel_jobs()
    assert PersonnelArrangement.objects.get(pk=loan_id).status == "ACTIVE"
    assert [row["person_id"] for row in staffing(f, overdue_day1)] == [f.worker.pk]
    assert pool(f) == []

    event_day1 = PersonnelScheduleEvent.objects.get(
        event_key=f"loan_overdue:{loan_id}:{overdue_day1.isoformat()}"
    )
    assert set(event_day1.notices.values_list("person_id", flat=True)) == {
        f.receiver_person.pk,
        target_pa.person_id,
        f.original_person.pk,
        f.pa_role.person_id,
        pmo_person.pk,
    }
    for title in event_day1.notices.values_list("title", flat=True):
        assert "短期使用超期未归还" in title and "已超期 1 天" in title and "借调" not in title

    # 3. 次日（第 2 天）10:00 仍未归还：继续发送第 2 天催办，页面行展示 overdue_days=2。
    overdue_day2 = overdue_day1 + timedelta(days=1)
    set_date(monkeypatch, overdue_day2)
    day2_key = ("overdue_loan", loan_id, int(overdue_day2.strftime("%Y%m%d")))
    assert day2_key in services.discover_personnel_jobs()
    assert services.run_personnel_job(*day2_key)["status"] == "COMPLETE"
    event_day2 = PersonnelScheduleEvent.objects.get(
        event_key=f"loan_overdue:{loan_id}:{overdue_day2.isoformat()}"
    )
    assert any("已超期 2 天" in t for t in event_day2.notices.values_list("title", flat=True))

    roster_resp = authenticated_client(f.receiver).get(
        ROOT + "rows", {"view": "roster", "project_id": f.target.pk}
    )
    assert roster_resp.status_code == 200
    (borrowed_row,) = [r for r in roster_resp.json()["items"] if r["person_id"] == f.worker.pk]
    assert (
        borrowed_row["overdue"],
        borrowed_row["overdue_days"],
        borrowed_row["planned_ends_on"],
        borrowed_row["actual_returned_on"],
    ) == (True, 2, TOMORROW.isoformat(), None)

    # 4. PMO 调用归还接口被拒绝，仅借入方手动归还成功并同时通知原 PM 与原项目 PA。
    row = edit_row(f, {"result": active, "version": active["version"]})
    pmo_refused = services.return_personnel_loans(pmo_actor, request_key="pmo-return", rows=[row])
    assert pmo_refused[0]["error_code"] == "FORBIDDEN"

    returned = return_loan(f, active)
    assert returned["result"]["status"] == "RETURNED"
    assert returned["result"]["actual_returned_on"] == overdue_day2.isoformat()
    assert returned["result"]["return_mode"] == "MANUAL_RETURN"
    ret_event = PersonnelScheduleEvent.objects.get(action="loan_returned")
    assert {f.original_person.pk, f.pa_role.person_id} <= set(
        ret_event.notices.values_list("person_id", flat=True)
    )

    req_resp = authenticated_client(f.receiver).get(
        ROOT + "rows", {"view": "requests", "project_id": f.target.pk}
    )
    (ret_row,) = [r for r in req_resp.json()["items"] if r["arrangement_id"] == loan_id]
    assert (
        ret_row["overdue"],
        ret_row["planned_ends_on"],
        ret_row["actual_returned_on"],
        ret_row["return_mode"],
        ret_row["overdue_days"],
    ) == (False, TOMORROW.isoformat(), overdue_day2.isoformat(), "MANUAL_RETURN", 2)

    # 5. 第 3 天 10:00 自动停止催办。
    set_date(monkeypatch, overdue_day2 + timedelta(days=1))
    assert not any(op == "overdue_loan" for op, _, _ in services.discover_personnel_jobs())
    assert PersonnelScheduleEvent.objects.filter(action="loan_overdue").count() == 2
    assert not PersonnelScheduleEvent.objects.filter(action="loan_ended").exists()
    assert not BusinessOperation.objects.filter(action="personnel_schedule.loan_ended").exists()


@pytest.mark.parametrize("as_pa", [False, True])
def test_borrowing_side_returns_overdue_loan_and_original_pm_cannot(
    loan_roster, monkeypatch, as_pa
):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    active = start(decide(f, request(f, published)))
    overdue_day = TOMORROW + timedelta(days=2)
    set_date(monkeypatch, overdue_day)
    # 原 PM 不能代为归还，借入项目的 PM 或其 PA 才能归还。
    grant_operation(f.original_person, "annotation.return_personnel_schedule", scope="self")
    row = edit_row(f, {"result": active, "version": active["version"]})
    refused = services.return_personnel_loans(f.original, request_key="original-pm", rows=[row])
    assert refused[0]["error_code"] == "FORBIDDEN"
    if as_pa:
        grant_operation(f.pa_role.person, "annotation.return_personnel_schedule", scope="self")
        ProjectRoleAssignment.objects.create(project=f.target, person=f.pa_role.person, role="PA")
    actor = f.pa if as_pa else f.receiver
    returned = services.return_personnel_loans(actor, request_key="overdue-return", rows=[row])[0]
    assert returned["result"]["status"] == "RETURNED"
    assert returned["result"]["ends_on"] == overdue_day.isoformat()
    assert returned["result"]["planned_ends_on"] == TOMORROW.isoformat()
    assert len(staffing(f, overdue_day)) == 1
    assert staffing(f, overdue_day + timedelta(days=1)) == []
    set_date(monkeypatch, overdue_day + timedelta(days=1))
    assert pool(f) == [published["result"]]


def test_unreturned_loan_blocks_every_new_booking(loan_roster, monkeypatch):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    initial = request(f, published)
    duplicate = request(f, published, key="overlap", starts_on=TOMORROW)
    confirmed = decide(f, initial)
    conflict = decide(f, duplicate, key="overlap-decision")
    assert conflict["error_code"] == "SECONDMENT_OVERLAP"
    assert conflict["version"] == duplicate["version"]
    # 确认后、归还前，计划截止日之后的短期或长期使用都不能再申请。
    following = TOMORROW + timedelta(days=1)
    later = request(f, published, key="later", starts_on=following, ends_on=following)
    assert later["error_code"] == "LOAN_NOT_RETURNED"
    transfer = services.request_personnel_transfers(
        f.receiver,
        request_key="transfer-while-held",
        rows=[request_row(f, published, starts_on=following)],
    )[0]
    assert transfer["error_code"] == "LOAN_NOT_RETURNED"
    active = start(confirmed)
    assert active["status"] == "ACTIVE"
    set_date(monkeypatch, following)
    overdue = request(f, published, key="later-overdue", starts_on=following, ends_on=following)
    assert overdue["error_code"] == "LOAN_NOT_RETURNED"
    assert return_loan(f, active)["result"]["status"] == "RETURNED"
    after = following + timedelta(days=1)
    again = request(f, published, key="after-return", starts_on=after, ends_on=after)
    assert decide(f, again, key="after-return-decision")["result"]["status"] == "CONFIRMED"


def legacy_following_booking(f, monkeypatch, later_day):
    """Build a booking confirmed before the upgrade while an earlier loan is still unreturned."""
    published = release(f, starts_on=TODAY)
    first = request(f, published, ends_on=TODAY)
    following = request(f, published, key="following", starts_on=later_day, ends_on=later_day)
    active = start(decide(f, first))
    with monkeypatch.context() as patch:
        patch.setattr(personnel_loans, "secondment_conflicts", lambda *args, **kwargs: None)
        booked = decide(f, following, key="following-decision")
    assert booked["result"]["status"] == "CONFIRMED"
    return active, booked


@pytest.mark.parametrize("returned_in_time", [True, False])
def test_legacy_following_booking_waits_for_return(loan_roster, monkeypatch, returned_in_time):
    f = loan_roster
    later_day = TODAY + timedelta(days=2)
    active, booked = legacy_following_booking(f, monkeypatch, later_day)
    if returned_in_time:
        set_date(monkeypatch, TOMORROW)
        assert return_loan(f, active)["result"]["ends_on"] == TOMORROW.isoformat()
        set_date(monkeypatch, later_day)
        assert start(booked)["status"] == "ACTIVE"
        return
    set_date(monkeypatch, later_day)
    blocked = start(booked)
    assert (blocked["status"], blocked["error_code"]) == ("BLOCKED", "AWAITING_RETURN")
    # 归还会占到后续计划的日期，须先取消后续安排。
    assert return_loan(f, active)["error_code"] == "FOLLOWING_PLAN_EXISTS"
    cancelled = services.cancel_personnel_loans(
        f.receiver, request_key="cancel-following", rows=[edit_row(f, booked)]
    )[0]
    assert cancelled["result"]["status"] == "CANCELLED"
    returned = return_loan(f, active, key="return-after-cancel")
    assert returned["result"]["ends_on"] == later_day.isoformat()


@pytest.mark.django_db(transaction=True)
def test_preflight_lists_bookings_made_before_return(loan_roster, monkeypatch):
    f = loan_roster
    active, booked = legacy_following_booking(f, monkeypatch, TODAY + timedelta(days=2))
    report = StringIO()
    call_command("preview_personnel_scheduling", stdout=report)
    rows = [json.loads(line) for line in report.getvalue().splitlines()]
    flagged = [row for row in rows if row.get("classification") == "BOOKED_BEFORE_RETURN"]
    assert [(row["id"], row["kind"], row["blocking_loan_ids"]) for row in flagged] == [
        (booked["result"]["arrangement_id"], "SECONDMENT", [active["arrangement_id"]])
    ]
    assert rows[-1]["record_count"] == len(rows) - 1


def test_requester_can_cancel_a_due_plan_after_lifecycle_blocks_start(loan_roster):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    confirmed = decide(f, request(f, published))
    f.worker.employment_status = "LEAVING"
    f.worker.save(update_fields=["employment_status"])
    assert start(confirmed)["error_code"] == "PERSON_INELIGIBLE"
    row = edit_row(f, confirmed)
    cancelled = services.cancel_personnel_loans(f.receiver, request_key="cancel", rows=[row])[0]
    assert cancelled["result"]["status"] == "CANCELLED"
    assert start(confirmed)["status"] == "STALE"
    assert return_loan(f, cancelled["result"])["error_code"] == "INVALID_STATE"


@pytest.mark.parametrize("action", ["cancel", "return"])
@pytest.mark.parametrize("as_pa", [False, True])
def test_current_borrowing_project_operator_can_finish_loan_after_reassignment(
    loan_roster, action, as_pa
):
    f = loan_roster
    confirmed = decide(f, request(f, release(f, starts_on=TODAY)))
    if action == "return":
        active = start(confirmed)
        plan = {"result": active, "version": active["version"]}
    else:
        plan = confirmed
    original = PersonnelArrangement.objects.get(pk=plan["result"]["arrangement_id"])
    operation = getattr(services, f"{action}_personnel_loans")

    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    old_row = edit_row(f, plan)
    current_row = edit_row(f, plan, represented_pm_id=f.original_person.pk)
    for row in (old_row, current_row):
        result = operation(f.receiver, request_key=f"old-pm-{row['represented_pm_id']}", rows=[row])
        assert result[0]["error_code"] == "FORBIDDEN"

    if as_pa:
        permission = "change" if action == "cancel" else action
        grant_operation(
            f.pa_role.person, f"annotation.{permission}_personnel_schedule", scope="self"
        )
        assert (
            operation(f.pa, request_key="pa-outside-project", rows=[current_row])[0]["error_code"]
            == "FORBIDDEN"
        )
        ProjectRoleAssignment.objects.create(project=f.target, person=f.pa_role.person, role="PA")
    else:
        grant_operation(f.original_person, "annotation.return_personnel_schedule", scope="self")
    actor = f.pa if as_pa else f.original
    result = operation(actor, request_key="finish-after-reassignment", rows=[current_row])[0]
    expected_status = {"cancel": "CANCELLED", "return": "RETURNED"}[action]
    assert result["status"] == "SUCCEEDED"
    assert result["result"]["status"] == expected_status
    assert result["result"]["manager_id"] == f.receiver_person.pk
    assert result["version"] == plan["version"] + 1
    stored = PersonnelArrangement.objects.get(pk=original.pk)
    expected_source = (
        {
            **original.source,
            "actual_returned_on": TODAY.isoformat(),
            "return_mode": "MANUAL_RETURN",
        }
        if action == "return"
        else original.source
    )
    assert (stored.actor_id, stored.manager_id, stored.source) == (
        f.receiver.pk,
        f.receiver_person.pk,
        expected_source,
    )
    event_action = f"loan_{expected_status.lower()}"
    event = PersonnelScheduleEvent.objects.get(action=event_action)
    audit = BusinessOperation.objects.get(action=f"personnel_schedule.{event_action}")
    assert (event.actor_id, event.represented_pm_id) == (actor.pk, f.original_person.pk)
    assert (audit.actor_id, audit.after["represented_pm_id"]) == (actor.pk, f.original_person.pk)
    assert audit.after["manager_id"] == f.receiver_person.pk
    assert operation(actor, request_key="finish-after-reassignment", rows=[current_row]) == [result]
    f.target.pm = f.receiver_person
    f.target.save(update_fields=["pm"])
    assert (
        operation(actor, request_key="finish-after-reassignment", rows=[current_row])[0][
            "error_code"
        ]
        == "FORBIDDEN"
    )
    assert PersonnelScheduleEvent.objects.filter(action=event_action).count() == 1
    assert (
        BusinessOperation.objects.filter(action=f"personnel_schedule.{event_action}").count() == 1
    )


@pytest.mark.parametrize("status", ["ACTIVE", "RETURNED", "ENDED"])
def test_database_rejects_overlaps_with_executed_loans(loan_roster, status):
    f = loan_roster
    fields = dict(
        person=f.worker,
        project=f.target,
        manager=f.receiver_person,
        actor=f.receiver,
        kind="SECONDMENT",
        starts_on=TODAY,
        ends_on=TODAY,
    )
    PersonnelArrangement.objects.create(**fields, status=status)
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelArrangement.objects.create(**fields, status="CONFIRMED")


def test_pa_cannot_confirm_for_another_project_of_the_same_pm(loan_roster):
    f = loan_roster
    published = release(f, starts_on=TODAY, project_id=f.extra.pk)
    pending = request(f, published, original_project_id=f.extra.pk)
    refused = decide(f, pending, actor=f.pa, project_id=f.extra.pk)
    assert refused["error_code"] == "FORBIDDEN"


def test_request_masks_unscoped_present_and_missing_people(loan_roster):
    f = loan_roster
    rows = [
        request_row(f, person_id=person_id, starts_on=TODAY, ends_on=TODAY)
        for person_id in (f.worker.pk, f.worker.pk + 10_000)
    ]
    result = services.request_personnel_loans(f.receiver, request_key="out-of-scope", rows=rows)
    assert [row["error_code"] for row in result] == ["FORBIDDEN", "FORBIDDEN"]


def test_same_pm_requires_authority_for_both_projects(loan_roster):
    f = loan_roster
    row = request_row(
        f,
        project_id=f.local.pk,
        represented_pm_id=f.original_person.pk,
        starts_on=TODAY,
        ends_on=TODAY,
    )
    grant_operation(f.pa_role.person, "annotation.request_personnel_schedule", scope="self")
    refused = services.request_personnel_loans(f.pa, request_key="local-pa", rows=[row])[0]
    assert refused["error_code"] == "FORBIDDEN"
    direct = services.request_personnel_loans(f.original, request_key="local", rows=[row])[0]
    assert direct["result"]["status"] == "CONFIRMED"
    assert start(direct)["status"] == "ACTIVE"


@pytest.mark.parametrize("include_release_id", [False, True])
def test_same_pm_loan_requires_withdrawing_own_release(loan_roster, include_release_id):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    row = request_row(
        f,
        published if include_release_id else None,
        project_id=f.local.pk,
        represented_pm_id=f.original_person.pk,
        starts_on=TODAY,
        ends_on=TODAY,
    )

    refused = services.request_personnel_loans(f.original, request_key="published", rows=[row])[0]

    assert refused["error_code"] == "WITHDRAW_RELEASE_FIRST"
    assert not PersonnelArrangement.objects.filter(person=f.worker, kind="SECONDMENT").exists()
    withdrawal = edit_row(
        f, published, project_id=f.source.pk, represented_pm_id=f.original_person.pk
    )
    withdrawn = services.withdraw_personnel_releases(
        f.original, request_key="withdraw", rows=[withdrawal]
    )[0]
    assert withdrawn["result"]["status"] == "WITHDRAWN"
    row.pop("release_id", None)
    confirmed = services.request_personnel_loans(f.original, request_key="internal", rows=[row])[0]
    assert confirmed["result"]["status"] == "CONFIRMED"


@pytest.fixture
def historical(loan_roster):
    f = loan_roster
    historical_day = TODAY - timedelta(days=2)
    for project, pm, actor in (
        (f.source, f.original_person, f.original),
        (f.target, f.receiver_person, f.receiver),
    ):
        SchedulingProjectManagerPeriod.objects.create(
            project=project,
            manager=pm,
            evidence=f.evidence,
            confirmed_by=actor,
            starts_on=historical_day - timedelta(days=1),
            ends_on=historical_day,
        )
    PersonnelArrangement.objects.filter(person=f.worker, project=f.source, kind="WORK").update(
        source={"evidence_id": f.evidence.pk}
    )
    grant_operation(f.receiver_person, "annotation.recheck_personnel_schedule", scope="self")
    fact = create_hours(f, f.target, "3", day=historical_day)
    proof = PersonnelScheduleEvidence.objects.create(
        source_system="project_output",
        source_key=f"time-source:{fact.pk}",
        source_version="1",
        verified=True,
        snapshot={
            "person_id": f.worker.pk,
            "project_id": f.target.pk,
            "work_date": historical_day.isoformat(),
            "logical_source_id": fact.logical_source_id,
            "source_record_key": fact.source_record_key,
            "attendance_hours": "3",
            "confirmation_status": "已确认",
        },
    )
    row = request_row(f, starts_on=historical_day, ends_on=historical_day, evidence_ids=[proof.pk])
    return f, row, proof


def test_historical_loan_uses_business_date_pm_evidence_and_real_confirmation_time(historical):
    f, row, evidence = historical
    f.worker.employment_status = "LEFT"
    f.worker.save(update_fields=["employment_status"])
    f.source.pm = f.receiver_person
    f.source.save(update_fields=["pm"])
    f.target.status = "CLOSED"
    f.target.save(update_fields=["status"])
    pending = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="past-request", rows=[row]
    )[0]
    assert pending["result"]["status"] == "PENDING"
    wrong_pm = decision_row(f, pending, represented_pm_id=f.receiver_person.pk)
    denied = personnel_loans.decide_historical_personnel_loans(
        f.receiver, request_key="past-wrong-decider", rows=[wrong_pm]
    )[0]
    assert denied["error_code"] == "FORBIDDEN"
    blocked_regular = services.decide_personnel_loans(
        f.receiver, request_key="regular-wrong-decider", rows=[wrong_pm]
    )[0]
    assert blocked_regular["error_code"] == "FORBIDDEN"
    confirmed = personnel_loans.decide_historical_personnel_loans(
        f.original, request_key="past-decision", rows=[decision_row(f, pending)]
    )[0]
    assert confirmed["result"]["status"] == "ENDED"
    assert confirmed["result"]["confirmed_at"] == timezone.now().isoformat()
    assert confirmed["result"]["ends_on"] == row["ends_on"].isoformat()
    assert staffing(f, row["ends_on"])[0]["arrangement_id"] == confirmed["result"]["arrangement_id"]
    assert staffing(f, TODAY) == []
    stored = PersonnelArrangement.objects.get(pk=confirmed["result"]["arrangement_id"])
    assert stored.source["historical_evidence"][0]["snapshot"] == evidence.snapshot


def test_historical_loan_requires_evidence_for_this_person_project_and_day(historical):
    f, row, evidence = historical
    evidence.snapshot = {**evidence.snapshot, "project_id": f.extra.pk}
    evidence.save(update_fields=["snapshot"])
    denied = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="wrong-evidence", rows=[row]
    )[0]
    assert denied["error_code"] == "FORBIDDEN"
    assert not PersonnelArrangement.objects.filter(kind="SECONDMENT").exists()


def test_historical_loan_cannot_fill_project_pm_gap_with_current_pm(historical):
    f, row, _ = historical
    SchedulingProjectManagerPeriod.objects.filter(project=f.source).delete()
    result = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="pm-gap", rows=[row]
    )[0]
    assert result["status"] == "NEEDS_VERIFICATION"
    assert result["error_code"] == "PROJECT_PM_UNVERIFIED"
    assert not PersonnelArrangement.objects.filter(kind="SECONDMENT").exists()


@pytest.mark.parametrize(
    ("period_classification", "employment_type", "status", "error_code"),
    [
        # 历史补办沿用当时期间记录的类型，不因人员主库现在是全职而放行。
        ("UNKNOWN", "FULL_TIME", "NEEDS_VERIFICATION", "CLASSIFICATION_UNVERIFIED"),
        ("INTERN", "FULL_TIME", "FAILED", "CLASSIFICATION_INELIGIBLE"),
        # 当时按全职管理的历史，人员主库后来改成实习生也照常补办。
        ("FULL_TIME", "实习生", "SUCCEEDED", ""),
    ],
)
def test_historical_loan_uses_type_recorded_in_period(
    historical, period_classification, employment_type, status, error_code
):
    f, row, _ = historical
    f.period.classification = period_classification
    f.period.save(update_fields=["classification"])
    f.worker.employment_type = employment_type
    f.worker.save(update_fields=["employment_type"])
    result = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="historical-type", rows=[row]
    )[0]
    assert (result["status"], result["error_code"]) == (status, error_code)
    assert PersonnelArrangement.objects.filter(kind="SECONDMENT").exists() == (not error_code)


@pytest.mark.parametrize(
    ("employment_type", "status", "error_code"),
    [
        ("实习生", "FAILED", "CLASSIFICATION_INELIGIBLE"),
        ("兼职劳务", "NEEDS_VERIFICATION", "CLASSIFICATION_UNVERIFIED"),
    ],
)
def test_current_loan_follows_person_master_employment_type(
    loan_roster, employment_type, status, error_code
):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    assert published["status"] == "SUCCEEDED"
    pending = request(f, published)
    assert pending["status"] == "SUCCEEDED"
    # 期间仍记着全职，人员主库改了之后，原 PM 确认时按新的员工类型复核。
    f.worker.employment_type = employment_type
    f.worker.save(update_fields=["employment_type"])
    result = decide(f, pending)
    assert (result["status"], result["error_code"]) == (status, error_code)
    assert PersonnelArrangement.objects.get(kind="SECONDMENT").status == "PENDING"
    # 申请入口先复核释放记录，员工类型变了之后申请方不可见该人员。
    again = request(f, published, key="loan-request-again")
    assert (again["status"], again["error_code"]) == ("FAILED", "FORBIDDEN")


@pytest.mark.parametrize("hours", ["NaN", "Infinity", 3, True, None, "0"])
def test_historical_evidence_requires_finite_positive_decimal_text(historical, hours):
    f, row, evidence = historical
    evidence.snapshot = {**evidence.snapshot, "attendance_hours": hours}
    evidence.save(update_fields=["snapshot"])
    result = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="invalid-hours", rows=[row]
    )[0]
    assert result["error_code"] == "FORBIDDEN"


def test_historical_approval_rechecks_verified_evidence_version(historical):
    f, row, evidence = historical
    pending = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="past-request", rows=[row]
    )[0]
    evidence.verified = False
    evidence.save(update_fields=["verified"])
    changed = personnel_loans.decide_historical_personnel_loans(
        f.original, request_key="past-decision", rows=[decision_row(f, pending)]
    )[0]
    assert (changed["status"], changed["error_code"], changed["version"]) == (
        "NEEDS_VERIFICATION",
        "LOAN_EVIDENCE_CHANGED",
        pending["version"],
    )
    assert PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"]).status == (
        "PENDING"
    )


def test_historical_approval_records_current_period_and_management_basis(historical):
    f, row, _ = historical
    pending = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="request-before-correction", rows=[row]
    )[0]
    plan_id = pending["result"]["arrangement_id"]
    requested = PersonnelArrangement.objects.get(pk=plan_id).source
    amended = PersonnelScheduleEvidence.objects.create(
        source_system="roster", source_key="worker-1", source_version="corrected", verified=True
    )
    f.period.evidence = amended
    f.period.save(update_fields=["evidence"])
    current_period_ids = []
    for project in (f.source, f.target):
        period = SchedulingProjectManagerPeriod.objects.get(project=project)
        period.delete()
        period.evidence = amended
        period.save()
        current_period_ids.append(period.pk)
    assert requested["project_manager_period_ids"] != current_period_ids
    decision = decision_row(f, pending)
    result = personnel_loans.decide_historical_personnel_loans(
        f.original, request_key="decision-after-correction", rows=[decision]
    )[0]
    assert result["status"] == "SUCCEEDED"
    plan = PersonnelArrangement.objects.get(pk=plan_id)
    assert plan.source["project_manager_period_ids"] == requested["project_manager_period_ids"]
    assert plan.source["management_evidence_id"] == requested["management_evidence_id"]
    confirmation = plan.source["historical_confirmation"]
    assert confirmation["project_manager_period_ids"] == current_period_ids
    assert confirmation["project_manager_evidence_ids"] == [amended.pk, amended.pk]
    assert confirmation["management_period_id"] == f.period.pk
    assert confirmation["management_evidence_id"] == amended.pk
    assert confirmation["work_evidence_ids"] == [f.evidence.pk]
    event = PersonnelScheduleEvent.objects.get(action="loan_confirmed")
    audit = BusinessOperation.objects.get(action="personnel_schedule.loan_confirmed")
    for record in (result["result"], event.payload, audit.after):
        assert record["historical_confirmation"] == confirmation
        assert record["project_manager_period_ids"] == current_period_ids
    assert audit.before["project_manager_period_ids"] == requested["project_manager_period_ids"]
    assert personnel_loans.decide_historical_personnel_loans(
        f.original, request_key="decision-after-correction", rows=[decision]
    ) == [result]


@pytest.mark.parametrize("ends_today", [False, True])
def test_historical_approval_covers_full_verified_interval_without_filling_hours(
    historical, monkeypatch, ends_today
):
    f, row, evidence = historical
    work_day = row["starts_on"]
    first_day = work_day - timedelta(days=4)
    last_day = work_day + timedelta(days=1)
    set_date(monkeypatch, last_day if ends_today else last_day + timedelta(days=1))
    SchedulingProjectManagerPeriod.objects.filter(project__in=[f.source, f.target]).update(
        starts_on=first_day, ends_on=last_day
    )
    row.update(starts_on=first_day, ends_on=last_day)
    pending = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="interval-request", rows=[row]
    )[0]
    assert pending["status"] == "SUCCEEDED"
    assert staffing(f, first_day) == []
    decision = decision_row(f, pending)
    result = personnel_loans.decide_historical_personnel_loans(
        f.pa, request_key="interval-decision", rows=[decision]
    )[0]
    assert result["status"] == "SUCCEEDED"
    assert result["result"]["status"] == ("ACTIVE" if ends_today else "ENDED")
    plan_id = result["result"]["arrangement_id"]
    plan = PersonnelArrangement.objects.get(pk=plan_id)
    confirmation = plan.source["historical_confirmation"]
    assert confirmation["actor_id"] == f.pa.pk
    assert confirmation["represented_pm_id"] == f.original_person.pk
    assert confirmation["confirmed_at"] == timezone.now().isoformat()
    assert (confirmation["starts_on"], confirmation["ends_on"]) == (
        first_day.isoformat(),
        last_day.isoformat(),
    )
    assert [proof["snapshot"] for proof in plan.source["historical_evidence"]] == [
        evidence.snapshot
    ]
    for offset in range(6):
        assert [
            entry["arrangement_id"] for entry in staffing(f, first_day + timedelta(days=offset))
        ] == [plan_id]
    assert staffing(f, first_day - timedelta(days=1)) == []
    assert staffing(f, last_day + timedelta(days=1)) == []
    with pytest.raises(IntegrityError), transaction.atomic():
        PersonnelArrangement.objects.create(
            person=f.worker,
            project=f.extra,
            manager=f.original_person,
            actor=f.original,
            kind="SECONDMENT",
            status="CONFIRMED",
            starts_on=last_day,
            ends_on=last_day,
        )
    assert list(
        ProjectOutputFact.objects.filter(person=f.worker).values_list(
            "work_date", "attendance_hours"
        )
    ) == [(work_day, Decimal(3))]


def test_roster_cannot_issue_output_evidence(historical):
    f, row, evidence = historical
    f.period.ends_on = TODAY
    f.period.save(update_fields=["ends_on"])
    grant_operation(f.original_person, "annotation.view_project", scope="all")
    grant_operation(f.original_person, "annotation.confirm_personnel_schedule", scope="all")
    result = services.confirm_personnel_roster(
        f.original,
        request_key="forged-output-proof",
        rows=[
            {
                "person_id": f.worker.pk,
                "represented_pm_id": f.original_person.pk,
                "starts_on": TOMORROW,
                "evidence": {
                    "source_system": "project_output",
                    "source_key": "false-output-proof",
                    "source_version": "1",
                    "snapshot": {
                        **evidence.snapshot,
                        "work_date": row["starts_on"].isoformat(),
                    },
                },
            }
        ],
    )[0]
    assert result["error_code"] == "ROSTER_EVIDENCE_CONFLICT"
    assert not PersonnelScheduleEvidence.objects.filter(source_key="false-output-proof").exists()


def test_same_day_confirmed_work_can_be_backfilled_after_leaving(historical, monkeypatch):
    f, row, _ = historical
    day = row["starts_on"]
    set_date(monkeypatch, day)
    f.worker.employment_status = "LEAVING"
    f.worker.save(update_fields=["employment_status"])
    pending = personnel_loans.request_historical_personnel_loans(
        f.receiver, request_key="past-request", rows=[row]
    )[0]
    result = personnel_loans.decide_historical_personnel_loans(
        f.original, request_key="past-decision", rows=[decision_row(f, pending)]
    )[0]
    assert result["result"]["status"] == "ACTIVE"
    assert len(staffing(f, day)) == 1
    assert staffing(f, day + timedelta(days=1)) == []
    set_date(monkeypatch, day + timedelta(days=1))
    active = result["result"]
    # 历史补办的借调仍按截止日自动结束，超过截止日不能再归还。
    late = return_loan(f, active, key="historical-late-return")
    assert late["error_code"] == "OUTSIDE_LOAN_WINDOW"
    assert (
        services.expire_personnel_loan(active["arrangement_id"], version=active["version"])[
            "status"
        ]
        == "ENDED"
    )


def test_early_return_allows_permanent_transfer_start_next_day(loan_roster):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    pending = request(f, published, ends_on=TODAY + timedelta(days=5))
    active = start(decide(f, pending))
    assert return_loan(f, active)["result"]["status"] == "RETURNED"
    before = services.request_personnel_transfers(
        f.receiver,
        request_key="transfer-same-day",
        rows=[request_row(f, published, starts_on=TODAY)],
    )[0]
    denied = services.decide_personnel_transfers(
        f.original, request_key="decide-same-day", rows=[decision_row(f, before)]
    )[0]
    assert denied["error_code"] == "SECONDMENT_OVERLAP"
    after = services.request_personnel_transfers(
        f.receiver,
        request_key="transfer-next-day",
        rows=[request_row(f, published, starts_on=TOMORROW)],
    )[0]
    confirmed = services.decide_personnel_transfers(
        f.original, request_key="decide-next-day", rows=[decision_row(f, after)]
    )[0]
    assert confirmed["result"]["status"] == "CONFIRMED"


@pytest.mark.django_db(transaction=True)
def test_busy_project_can_retry_loan_with_same_request_key(loan_roster):
    f = loan_roster
    published = release(f, starts_on=TODAY)
    locked = Event()
    unlocked = Event()

    def edit_project():
        try:
            with transaction.atomic():
                Project.objects.select_for_update(no_key=True).get(pk=f.target.pk)
                locked.set()
                assert unlocked.wait(timeout=10)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as executor:
        edit = executor.submit(edit_project)
        try:
            assert locked.wait(timeout=10)
            busy = request(f, published)
            assert busy["error_code"] == "PROJECT_BUSY"
            assert not PersonnelArrangement.objects.filter(kind="SECONDMENT").exists()
        finally:
            unlocked.set()
        edit.result(timeout=10)
    assert request(f, published)["result"]["status"] == "PENDING"


@pytest.mark.parametrize("status,worker", [("CONFIRMED", "start"), ("ACTIVE", "expire")])
def test_worker_reports_incomplete_legacy_plan_without_recording_a_transition(
    loan_roster, status, worker
):
    f = loan_roster
    loan = PersonnelArrangement.objects.create(
        person=f.worker,
        project=f.target,
        manager=f.receiver_person,
        actor=f.receiver,
        kind="SECONDMENT",
        status=status,
        starts_on=TODAY - timedelta(days=3),
        ends_on=TODAY if worker == "start" else TODAY - timedelta(days=1),
        version=1,
    )
    run = services.start_personnel_loan if worker == "start" else services.expire_personnel_loan
    assert run(loan.pk, version=loan.version) == {
        "status": "BLOCKED",
        "version": loan.version,
        "error_code": "LOAN_SOURCE_UNVERIFIED",
    }
    loan.refresh_from_db()
    assert loan.status == status
    assert not PersonnelScheduleEvent.objects.filter(action__startswith="loan_").exists()


def test_origin_project_ended_return_and_unreturned_loan_transfer_block_notices(
    loan_roster, settings, monkeypatch
):
    """PRD 案例 11② & 12：前笔借调未还阻断后续换项并通知三方；原项目已结束归还发无项目提醒。"""
    from tests.granular_helpers import create_ready_actor

    from modules.annotation.use_cases import personnel_transfers

    f = loan_roster
    third_actor, third_pm = create_ready_actor(settings, suffix="case12-target-pm")
    for action in ("request", "read"):
        grant_operation(third_pm, f"annotation.{action}_personnel_schedule", scope="self")
    third_project = Project.objects.create(
        project_code="CASE12-P",
        project_name="后续预约换项项目",
        customer=f.source.customer,
        pm=third_pm,
        status="OPERATING",
    )
    _, pmo_person = create_ready_actor(settings, suffix="case12-pmo")
    for code in (
        "annotation.view_project",
        "annotation.read_personnel_schedule",
        "annotation.confirm_personnel_schedule",
    ):
        grant_operation(pmo_person, code, scope="all")

    published = release(f, starts_on=TODAY)
    active = start(decide(f, request(f, published, ends_on=TODAY)))

    # 模拟历史已确认的后续预约换项：生效日到达时因前笔借调未归还而挂起 AWAITING_RETURN 并通知三方。
    later_day = TODAY + timedelta(days=2)
    with monkeypatch.context() as patch:
        patch.setattr(
            personnel_transfers, "find_secondment_conflict", lambda *a, **kw: (None, None)
        )
        t_pending = services.request_personnel_transfers(
            third_actor,
            request_key="case12-transfer-req",
            rows=[
                request_row(
                    f,
                    published,
                    project_id=third_project.pk,
                    represented_pm_id=third_pm.pk,
                    starts_on=later_day,
                )
            ],
        )[0]
        t_confirmed = services.decide_personnel_transfers(
            f.original,
            request_key="case12-transfer-ok",
            rows=[decision_row(f, t_pending)],
        )[0]
    assert t_confirmed["status"] == "SUCCEEDED"

    set_date(monkeypatch, later_day)
    transfer_id = t_confirmed["result"]["arrangement_id"]
    blocked = services.run_personnel_job("transfer", transfer_id, t_confirmed["version"])
    assert (blocked["status"], blocked["error_code"]) == ("BLOCKED", "AWAITING_RETURN")
    block_event = PersonnelScheduleEvent.objects.get(action="transfer_blocked_return")
    assert {
        f.original_person.pk,
        f.receiver_person.pk,
        third_pm.pk,
        pmo_person.pk,
    } <= set(block_event.notices.values_list("person_id", flat=True))

    # 借入方手动归还时原项目已终态结束：立即推送原项目已结束提醒给原 PM、原项目 PA 及 PMO。
    f.source.status = "CANCELLED"
    f.source.save(update_fields=["status"])
    returned = return_loan(f, active, key="case11-ended-return")
    assert returned["result"]["status"] == "RETURNED"
    ended_event = PersonnelScheduleEvent.objects.get(action="return_origin_project_ended")
    assert {f.original_person.pk, f.pa_role.person_id, pmo_person.pk} <= set(
        ended_event.notices.values_list("person_id", flat=True)
    )


def test_monthly_attendance_roster_includes_active_overdue_and_returned_secondments(
    loan_roster, monkeypatch
):
    """月度出勤名册覆盖借入中、超期未归还及归还当月的 SECONDMENT 人员，归还次月起自动移出。"""
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from modules.annotation.attendance_roster import roster_snapshot

    f = loan_roster
    nov_start = date(2026, 11, 20)
    nov_planned_end = date(2026, 11, 25)
    dec_return_day = date(2026, 12, 5)
    set_date(monkeypatch, nov_start)
    published = release(f, starts_on=nov_start)
    active = start(decide(f, request(f, published, starts_on=nov_start, ends_on=nov_planned_end)))

    # 12 月 3 日仍超期未归还：借入项目 11 月与 12 月的出勤名册均包含该借入人员。
    dec_3_ts = datetime(2026, 12, 3, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    nov_keys = {r["person_id"] for r in roster_snapshot(f.target, dec_3_ts, date(2026, 11, 1))}
    dec_keys = {r["person_id"] for r in roster_snapshot(f.target, dec_3_ts, date(2026, 12, 1))}
    assert f.worker.pk in nov_keys
    assert f.worker.pk in dec_keys

    # 12 月 5 日手动归还后：12 月名册仍保留，次年 1 月名册不再包含。
    set_date(monkeypatch, dec_return_day)
    assert return_loan(f, active)["result"]["status"] == "RETURNED"
    jan_10_ts = datetime(2027, 1, 10, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    dec_after_keys = {
        r["person_id"] for r in roster_snapshot(f.target, jan_10_ts, date(2026, 12, 1))
    }
    jan_keys = {r["person_id"] for r in roster_snapshot(f.target, jan_10_ts, date(2027, 1, 1))}
    assert f.worker.pk in dec_after_keys
    assert f.worker.pk not in jan_keys
