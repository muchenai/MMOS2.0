"""MMOS 2.12.1 实习生双模式调休（直接调休 + 预计调休）、领用借调闭环与出勤提前恢复验收用例。"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelOutputCase,
    PersonnelScheduleEvent,
    ProjectMember,
    ProjectOutputConfiguration,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases.personnel_jobs import discover_personnel_jobs, run_personnel_job
from modules.annotation.use_cases.personnel_scheduling_state import management_on
from modules.annotation.use_cases.personnel_todos import COORDINATION_PERMISSIONS

from .test_intern_rests import claim, intern, plan, resume, start
from .test_personnel_loans import create_hours
from .test_personnel_transfers import TODAY, TOMORROW, roster, set_date

pytestmark = pytest.mark.django_db

__all__ = ["intern", "roster"]

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _grant_pmo(settings):
    _, pmo_person = create_ready_actor(settings, suffix="pmo_2121_p3")
    for perm in COORDINATION_PERMISSIONS:
        grant_operation(pmo_person, perm, scope="all")
    return pmo_person


def test_case7_direct_rest_preserves_manager_on_entry_and_syncs_on_extract(intern, monkeypatch):
    """Case 7：直接调休入池不清空直属经理，提取恢复时联动直属经理并记录 EXTRACTED。"""
    f = intern
    grant_operation(f.original_person, "annotation.change_personnel_schedule", scope="self")
    assert plan(f, rest_mode="DIRECT", ends_on=TOMORROW, key="bad-direct")["error_code"] == (
        "INVALID_DATES"
    )

    planned = plan(f, rest_mode="DIRECT", starts_on=TODAY, key="direct-ok")
    assert planned["status"] == "SUCCEEDED"
    active = start(planned)
    assert active["status"] == "ACTIVE"

    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()

    pool_rows = services.scheduling_rows(f.receiver, view="intern")["items"]
    row = next(r for r in pool_rows if r["arrangement_id"] == active["arrangement_id"])
    assert row["rest_mode"] == "DIRECT"
    assert row["source_pm_name"] == f.original_person.name
    assert row["actions"] == ["claim"]

    claimed = claim(f, active, starts_on=TOMORROW)
    assert claimed["status"] == "SUCCEEDED"
    set_date(monkeypatch, TOMORROW)
    resumed = resume(claimed)
    assert resumed["status"] == "ACTIVE"

    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.receiver_person.pk
    leave = PersonnelArrangement.objects.get(pk=active["arrangement_id"])
    assert leave.status == "RESTORED"
    assert leave.resolution_kind == "EXTRACTED"


def test_case8_planned_rest_edit_recall_convert_and_auto_expire(intern, monkeypatch, settings):
    """Case 8：预计调休保留原归属，支持改期、提前召回、转直接调休与到期自动归队通知。"""
    f = intern
    pmo_person = _grant_pmo(settings)
    for person in (f.original_person, f.pa_role.person):
        grant_operation(person, "annotation.change_personnel_schedule", scope="self")
    grant_operation(f.receiver_person, "annotation.request_personnel_schedule", scope="self")

    assert plan(f, rest_mode="PLANNED", starts_on=TODAY, key="missing-end")["error_code"] == (
        "INVALID_DATES"
    )
    day_end = TODAY + timedelta(days=4)
    planned = plan(f, rest_mode="PLANNED", starts_on=TOMORROW, ends_on=day_end, key="p-conf")
    assert planned["status"] == "SUCCEEDED"
    leave_id = planned["result"]["arrangement_id"]

    # CONFIRMED 阶段允许同时修改开始日与截止日
    edited = services.scheduling_command(
        f.original,
        "edit_rest",
        "edit-confirmed",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": leave_id,
                "version": 1,
                "starts_on": TODAY,
                "ends_on": day_end,
            }
        ],
    )[0]
    assert edited["status"] == "SUCCEEDED"

    active = services.start_intern_rest(leave_id, version=edited["version"])
    assert active["status"] == "ACTIVE"

    # 预计调休生效后：暂停在项成员，但保留调配管理期间与人员主库直属经理不变
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    assert management_on(f.worker.pk, TODAY).manager_id == f.original_person.pk
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()

    # 禁止按直接调休 claim 提取
    assert claim(f, active, starts_on=TODAY, key="forbid-claim")["error_code"] == (
        "CLASSIFICATION_INELIGIBLE"
    )

    # ACTIVE 阶段禁止改开始日，允许延长/缩短截止日
    bad_edit = services.scheduling_command(
        f.original,
        "edit_rest",
        "bad-active-start",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": leave_id,
                "version": active["version"],
                "starts_on": TOMORROW,
                "ends_on": day_end,
            }
        ],
    )[0]
    assert bad_edit["error_code"] == "INVALID_DATES"

    new_end = TODAY + timedelta(days=2)
    ext_edit = services.scheduling_command(
        f.original,
        "edit_rest",
        "ok-active-end",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": leave_id,
                "version": active["version"],
                "ends_on": new_end,
            }
        ],
    )[0]
    assert ext_edit["status"] == "SUCCEEDED"

    # 到期次日未领用：定时任务自动归队并通知实习生 + 原 PM + 原项目 PA
    after_end = new_end + timedelta(days=1)
    set_date(monkeypatch, after_end)
    jobs = discover_personnel_jobs()
    assert ("expire_planned_rest", leave_id, ext_edit["version"]) in jobs
    expired_res = run_personnel_job("expire_planned_rest", leave_id, ext_edit["version"])
    assert expired_res["status"] == "RESTORED"

    leave = PersonnelArrangement.objects.get(pk=leave_id)
    assert (leave.status, leave.restored_on, leave.resolution_kind) == (
        "RESTORED",
        after_end,
        "AUTO_EXPIRED",
    )
    assert ProjectMember.objects.filter(person=f.worker, project=f.source, status="ACTIVE").exists()
    exp_event = PersonnelScheduleEvent.objects.get(action="planned_rest_expired")
    recipients = set(exp_event.notices.values_list("person_id", flat=True))
    assert {f.worker.pk, f.original_person.pk, f.pa_role.person_id} <= recipients
    assert pmo_person.pk not in recipients

    # 第二段预计调休：验证原 PM 提前召回（RECALLED）
    p2 = plan(
        f,
        rest_mode="PLANNED",
        starts_on=after_end,
        ends_on=after_end + timedelta(days=5),
        key="p-recall",
    )
    a2 = start(p2)
    recall_day = after_end + timedelta(days=1)
    set_date(monkeypatch, recall_day)
    recalled = services.scheduling_command(
        f.original,
        "recall_rest",
        "do-recall",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": a2["arrangement_id"],
                "version": a2["version"],
                "starts_on": recall_day,
            }
        ],
    )[0]
    assert recalled["status"] == "SUCCEEDED"
    leave2 = PersonnelArrangement.objects.get(pk=a2["arrangement_id"])
    assert (leave2.status, leave2.restored_on, leave2.resolution_kind) == (
        "RESTORED",
        recall_day,
        "RECALLED",
    )
    assert ProjectMember.objects.filter(person=f.worker, project=f.source, status="ACTIVE").exists()

    # 第三段预计调休：验证转为直接调休（CONVERTED_TO_DIRECT）后可被新 PM 提取并切换直属经理
    p3 = plan(
        f,
        rest_mode="PLANNED",
        starts_on=recall_day,
        ends_on=recall_day + timedelta(days=5),
        key="p-convert",
    )
    a3 = start(p3)
    converted = services.scheduling_command(
        f.original,
        "convert_rest_direct",
        "do-convert",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": a3["arrangement_id"],
                "version": a3["version"],
            }
        ],
    )[0]
    assert converted["status"] == "SUCCEEDED"
    leave3 = PersonnelArrangement.objects.get(pk=a3["arrangement_id"])
    assert (leave3.rest_mode, leave3.ends_on, leave3.resolution_kind) == (
        "DIRECT",
        None,
        "CONVERTED_TO_DIRECT",
    )
    c3 = claim(
        f,
        {"arrangement_id": leave3.pk, "version": leave3.version},
        starts_on=recall_day,
        key="claim-after-convert",
    )
    assert c3["status"] == "SUCCEEDED"
    assert resume(c3)["status"] == "ACTIVE"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.receiver_person.pk


def test_case9_planned_rest_cross_pm_borrow_early_return_and_overdue_reminder(
    intern, monkeypatch, settings
):
    """Case 9：预计调休跨 PM 领用走借调闭环，不改直属经理，提前归还不回退调休并通知原 PM/PA。"""
    f = intern
    pmo_person = _grant_pmo(settings)
    for person in (f.original_person, f.pa_role.person):
        grant_operation(person, "annotation.confirm_personnel_schedule", scope="self")
        grant_operation(person, "annotation.change_personnel_schedule", scope="self")
    for action in ("request", "change", "return"):
        grant_operation(f.receiver_person, f"annotation.{action}_personnel_schedule", scope="self")

    rest_end = TODAY + timedelta(days=10)
    active = start(plan(f, rest_mode="PLANNED", starts_on=TODAY, ends_on=rest_end, key="p-borrow"))
    leave_id = active["arrangement_id"]

    # 跨 PM 发起领用（borrow_rest）
    borrow_end = TODAY + timedelta(days=3)
    req = services.scheduling_command(
        f.receiver,
        "borrow_rest",
        "req-borrow-1",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": leave_id,
                "version": active["version"],
                "starts_on": TOMORROW,
                "ends_on": borrow_end,
            }
        ],
    )[0]
    assert req["status"] == "SUCCEEDED"
    loan_id = req["result"]["arrangement_id"]

    # 存在待确认领用期间，原 PM 改期/召回/转直接调休均被 REST_HAS_ACTIVE_CLAIM 阻断
    blocked_recall = services.scheduling_command(
        f.original,
        "recall_rest",
        "recall-blocked",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": leave_id,
                "version": active["version"],
                "starts_on": TODAY,
            }
        ],
    )[0]
    assert blocked_recall["error_code"] == "REST_HAS_ACTIVE_CLAIM"

    # 原 PM 待办可见 PERSONNEL_CONFIRM，先拒绝一次验证释放占用，再重新申请同意
    todos = services.personnel_schedule_todos(f.original)
    assert any(t["kind"] == "PERSONNEL_CONFIRM" and t["arrangement_id"] == loan_id for t in todos)

    rejected = services.scheduling_command(
        f.original,
        "decide_loan",
        "reject-borrow-1",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": loan_id,
                "version": 1,
                "approved": False,
                "reason": "请调整领用时段",
            }
        ],
    )[0]
    assert rejected["status"] == "SUCCEEDED"
    assert not PersonnelArrangement.objects.get(pk=loan_id).occupies_leave

    # 重新发起领用并由原项目 PA 确认同意
    req2 = services.scheduling_command(
        f.receiver,
        "borrow_rest",
        "req-borrow-2",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": leave_id,
                "version": active["version"],
                "starts_on": TOMORROW,
                "ends_on": borrow_end,
            }
        ],
    )[0]
    assert req2["status"] == "SUCCEEDED"
    loan2_id = req2["result"]["arrangement_id"]
    decided = services.scheduling_command(
        f.pa,
        "decide_loan",
        "approve-borrow-2",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": loan2_id,
                "version": 1,
                "approved": True,
            }
        ],
    )[0]
    assert decided["status"] == "SUCCEEDED"
    assert PersonnelArrangement.objects.get(pk=leave_id).status == "CLAIMED"

    # 到领用开始日：借调生效，原预计调休不可逆终止（BORROWED_END），直属经理保持原 PM
    set_date(monkeypatch, TOMORROW)
    started = (
        services.run_personnel_job if hasattr(services, "run_personnel_job") else run_personnel_job
    )
    res_start = started("start_loan", loan2_id, decided["version"])
    assert res_start["status"] == "ACTIVE"
    leave = PersonnelArrangement.objects.get(pk=leave_id)
    assert (leave.status, leave.resolution_kind, leave.restored_on) == (
        "RESTORED",
        "BORROWED_END",
        TOMORROW,
    )
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk

    # 超期未归还：到期次日 10:00 后持续催办借入方、原所属方与 PMO
    overdue_day = borrow_end + timedelta(days=1)
    set_date(monkeypatch, overdue_day)
    monkeypatch.setattr(
        "modules.annotation.use_cases.personnel_jobs.timezone.now",
        lambda: datetime.combine(
            overdue_day, datetime.strptime("10:30", "%H:%M").time(), tzinfo=SHANGHAI
        ),
    )
    overdue_jobs = [j for j in discover_personnel_jobs() if j[0] == "overdue_loan"]
    assert len(overdue_jobs) == 1
    assert run_personnel_job(*overdue_jobs[0])["status"] == "COMPLETE"
    ov_event = PersonnelScheduleEvent.objects.get(
        event_key=f"loan_overdue:{loan2_id}:{overdue_day.isoformat()}"
    )
    ov_recipients = set(ov_event.notices.values_list("person_id", flat=True))
    assert {
        f.receiver_person.pk,
        f.original_person.pk,
        f.pa_role.person_id,
        pmo_person.pk,
    } <= ov_recipients
    assert any(
        "预计调休领用超期未归还" in t for t in ov_event.notices.values_list("title", flat=True)
    )

    # 领用方手动归还（此时 overdue_day < rest_end，早于原预计调休截止日）：
    # 次日起恢复原项目工作，不回退预计调休，并向原 PM + 原项目 PA 发送提前归还专项通知！
    returned = services.scheduling_command(
        f.receiver,
        "return",
        "return-borrow-2",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": loan2_id,
                "version": PersonnelArrangement.objects.get(pk=loan2_id).version,
            }
        ],
    )[0]
    assert returned["status"] == "SUCCEEDED"
    leave.refresh_from_db()
    assert (leave.status, leave.resolution_kind) == ("RESTORED", "BORROWED_END")
    resume_member = ProjectMember.objects.get(person=f.worker, project=f.source, status="ACTIVE")
    assert resume_member.joined_at.astimezone(SHANGHAI).date() == overdue_day + timedelta(days=1)

    early_event = PersonnelScheduleEvent.objects.get(action="planned_rest_early_returned")
    early_recipients = set(early_event.notices.values_list("person_id", flat=True))
    assert {f.original_person.pk, f.pa_role.person_id} <= early_recipients
    assert any("不再继续" in t for t in early_event.notices.values_list("title", flat=True))


def test_case10_unborrowed_planned_rest_attendance_early_resume_and_cross_pm_backfill(
    intern, monkeypatch
):
    """Case 10：未领用预计调休出现有效出勤自动提前结束；跨 PM 出勤生成待补办并支持补办借调。"""
    f = intern
    for person in (f.original_person, f.receiver_person):
        grant_operation(person, "annotation.recheck_personnel_schedule", scope="self")
        grant_operation(person, "annotation.confirm_personnel_schedule", scope="self")

    for proj, user, pm in (
        (f.source, f.original, f.original_person),
        (f.target, f.receiver, f.receiver_person),
    ):
        ProjectOutputConfiguration.objects.update_or_create(
            project=proj,
            defaults={
                "source_status": "CONFIGURED",
                "logical_source_id": "time-source",
                "updated_by": user,
            },
        )
        SchedulingProjectManagerPeriod.objects.get_or_create(
            project=proj,
            manager=pm,
            starts_on=TODAY - timedelta(days=10),
            defaults={"evidence": f.evidence, "confirmed_by": user, "version": 1},
        )

    # 1) 原 PM 项目在预计调休期间产生已确认出勤 -> 自动提前结束调休并恢复原项目，无异常补办单
    rest1_end = TODAY + timedelta(days=5)
    a1 = start(plan(f, rest_mode="PLANNED", starts_on=TODAY, ends_on=rest1_end, key="p-att-own"))
    set_date(monkeypatch, TOMORROW)
    own_fact = create_hours(f, f.source, "4", day=TOMORROW)
    services.reconcile_personnel_output_fact(own_fact.pk)

    leave1 = PersonnelArrangement.objects.get(pk=a1["arrangement_id"])
    assert (leave1.status, leave1.restored_on, leave1.resolution_kind) == (
        "RESTORED",
        TOMORROW,
        "ATTENDANCE_EARLY_RESUME",
    )
    assert not PersonnelOutputCase.objects.filter(
        person_id=f.worker.pk, closed_at__isnull=True
    ).exists()

    # 2) 其他 PM 项目在预计调休期间无单据出勤 -> 提前结束调休 + 生成待补办 + 支持实习生补办借调
    day2 = TOMORROW + timedelta(days=1)
    set_date(monkeypatch, day2)
    a2 = start(
        plan(
            f,
            rest_mode="PLANNED",
            starts_on=day2,
            ends_on=day2 + timedelta(days=5),
            key="p-att-cross",
        )
    )
    work_day = day2 + timedelta(days=1)
    set_date(monkeypatch, work_day)
    cross_fact = create_hours(f, f.target, "6", day=work_day)
    ev_id = services.reconcile_personnel_output_fact(cross_fact.pk)

    leave2 = PersonnelArrangement.objects.get(pk=a2["arrangement_id"])
    assert (leave2.status, leave2.restored_on, leave2.resolution_kind) == (
        "RESTORED",
        work_day,
        "ATTENDANCE_EARLY_RESUME",
    )
    open_case = PersonnelOutputCase.objects.get(
        person_id=f.worker.pk, reason="UNCOVERED", closed_at__isnull=True
    )
    assert (open_case.manager_id, open_case.using_pm_id) == (
        f.original_person.pk,
        f.receiver_person.pk,
    )

    case_rows = services.scheduling_rows(f.receiver, view="cases", project_id=f.target.pk)["items"]
    target_case_row = next(r for r in case_rows if r["case_id"] == open_case.pk)
    assert any(choice["id"] == f.source.pk for choice in target_case_row["origin_choices"])

    backfill_req = services.scheduling_command(
        f.receiver,
        "backfill_loan",
        "intern-backfill-loan",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "original_project_id": f.source.pk,
                "starts_on": work_day,
                "ends_on": work_day,
                "evidence_ids": [ev_id],
            }
        ],
    )[0]
    assert backfill_req["status"] == "SUCCEEDED"
    bf_loan_id = backfill_req["result"]["arrangement_id"]

    backfill_dec = services.scheduling_command(
        f.original,
        "decide_backfill_loan",
        "intern-backfill-confirm",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": bf_loan_id,
                "version": 1,
                "approved": True,
            }
        ],
    )[0]
    assert backfill_dec["status"] == "SUCCEEDED"
    open_case.refresh_from_db()
    assert open_case.closed_at is not None


def test_case11_planned_rest_auto_expire_when_origin_project_already_ended(
    intern, monkeypatch, settings
):
    """Case 11②：预计调休到期时若原项目已结束，不强制挂回已结项项目，保持直属经理并发送协调通知。"""
    f = intern
    pmo_person = _grant_pmo(settings)
    active = start(plan(f, rest_mode="PLANNED", starts_on=TODAY, ends_on=TODAY, key="p-ended-proj"))
    f.source.status = "CLOSED"
    f.source.save(update_fields=["status"])
    f.extra.status = "CLOSED"
    f.extra.save(update_fields=["status"])

    set_date(monkeypatch, TOMORROW)
    res = run_personnel_job("expire_planned_rest", active["arrangement_id"], active["version"])
    assert res["status"] == "RESTORED"
    assert not ProjectMember.objects.filter(person=f.worker, status="ACTIVE").exists()
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk

    ended_event = PersonnelScheduleEvent.objects.get(action="return_origin_project_ended")
    recipients = set(ended_event.notices.values_list("person_id", flat=True))
    assert {f.original_person.pk, f.pa_role.person_id, pmo_person.pk} <= recipients
    pa_notice = ended_event.notices.get(person_id=f.pa_role.person_id)
    assert f"project_id={f.source.pk}" in pa_notice.target_url


def test_review_regressions_cli_actor_owner_pm_cancel_active_borrow_and_past_period_unlock(
    intern, monkeypatch
):
    """覆盖独立复审发现项：CLI --actor、项目改派归属校验、跨日取消领用及历史期间解锁。"""
    from io import StringIO

    from django.core.management import CommandError, call_command
    from django.utils import timezone

    f = intern
    for person in (f.original_person, f.receiver_person, f.pa_role.person):
        for act in ("confirm", "change", "request", "leave"):
            grant_operation(person, f"annotation.{act}_personnel_schedule", scope="self")

    # [P1-1] CLI --apply 缺少 --actor 报错，传 --actor 正常落库
    with pytest.raises(CommandError):
        call_command("reconcile_scheduling_direct_managers", "--apply", stdout=StringIO())
    out = StringIO()
    call_command(
        "reconcile_scheduling_direct_managers",
        "--apply",
        "--actor",
        f.original.username,
        stdout=out,
    )
    assert '"mode": "apply"' in out.getvalue()

    # [P2-1] 生效前领用审批通过，到调休开始日取消领用后自动补建调休凭据并转 ACTIVE
    planned = plan(
        f,
        rest_mode="PLANNED",
        starts_on=TOMORROW,
        ends_on=TOMORROW + timedelta(days=5),
        key="p-cancel-init",
    )
    leave_id = planned["result"]["arrangement_id"]
    req = services.scheduling_command(
        f.receiver,
        "borrow_rest",
        "req-cancel-init",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": leave_id,
                "version": 1,
                "starts_on": TOMORROW + timedelta(days=1),
                "ends_on": TOMORROW + timedelta(days=3),
            }
        ],
    )[0]
    loan_id = req["result"]["arrangement_id"]
    pa_req_notice = (
        PersonnelScheduleEvent.objects.filter(action="loan_requested")
        .order_by("-pk")
        .first()
        .notices.get(person_id=f.pa_role.person_id)
    )
    assert f"project_id={f.source.pk}" in pa_req_notice.target_url

    dec = services.scheduling_command(
        f.original,
        "decide_loan",
        "dec-cancel-init",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.original_person.pk,
                "arrangement_id": loan_id,
                "version": 1,
                "approved": True,
            }
        ],
    )[0]
    assert dec["status"] == "SUCCEEDED"

    set_date(monkeypatch, TOMORROW)
    cancelled = services.scheduling_command(
        f.receiver,
        "cancel_loan",
        "do-cancel-init",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": loan_id,
                "version": dec["version"],
            }
        ],
    )[0]
    assert cancelled["status"] == "SUCCEEDED"
    leave = PersonnelArrangement.objects.get(pk=leave_id)
    assert leave.status == "ACTIVE"
    assert "evidence_id" in leave.source
    assert any(
        r["arrangement_id"] == leave_id
        for r in services.available_intern_rests(f.receiver, project_id=f.target.pk)
    )

    # [P1-2] 原项目改派给非归属 PM 后，禁止在 rests 暴露或执行转直接调休
    f.source.pm = f.receiver_person
    f.source.save(update_fields=["pm"])
    rest_rows = services.scheduling_rows(f.receiver, view="rests", project_id=f.source.pk)["items"]
    reassigned_row = next(r for r in rest_rows if r["arrangement_id"] == leave_id)
    assert reassigned_row["actions"] == []
    denied = services.scheduling_command(
        f.receiver,
        "convert_rest_direct",
        "hijack-convert",
        [
            {
                "person_id": f.worker.pk,
                "project_id": f.source.pk,
                "represented_pm_id": f.receiver_person.pk,
                "arrangement_id": leave_id,
                "version": leave.version,
            }
        ],
    )[0]
    assert denied["error_code"] == "FORBIDDEN"

    # [P2-2] 仅剩历史结束的管理期间与有限 WORK 时，不再永久锁定 HR 直属经理
    f.source.pm = f.original_person
    f.source.save(update_fields=["pm"])
    PersonnelArrangement.objects.filter(person=f.worker).exclude(kind="WORK").update(
        status="CANCELLED", occupies_leave=False
    )
    PersonnelArrangement.objects.filter(person=f.worker, kind="WORK").update(
        status="ENDED", ends_on=TODAY - timedelta(days=2)
    )
    ProjectMember.objects.filter(person=f.worker).update(status="EXITED", exited_at=timezone.now())
    f.period.ends_on = TODAY - timedelta(days=2)
    f.period.save(update_fields=["ends_on"])
    assert not services.is_person_managed_by_project_scheduling(f.worker.pk)
