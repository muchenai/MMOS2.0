from datetime import timedelta

import pytest

from modules.annotation import services
from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelScheduleEvent,
    PersonnelScheduleNotice,
    ProjectOutputFact,
)
from modules.approval import services as approval_services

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


def test_hxfp007_037_roster_and_fulltime_expose_origin_and_confirmed_destination(loan_roster):
    """HXFP-007 & HXFP-037: 展示原项目与已确认去向，全职池隐藏未归还短期使用。"""
    f = loan_roster
    pub = transfers.release(f, starts_on=TODAY)
    confirmed_transfer = transfers.decide(f, transfers.request(f, pub))
    assert confirmed_transfer["status"] == "SUCCEEDED"

    # 在项人员名册里原项目 OWN 行展示已确认长期使用去向与日期
    origin_client = authenticated_client(f.original)
    roster_rows = origin_client.get(
        ROOT + "rows", {"view": "roster", "project_id": f.source.pk}
    ).json()["items"]
    own_row = next(r for r in roster_rows if r["person_id"] == f.worker.pk)
    assert own_row["confirmed_plan_kind"] == "TRANSFER"
    assert own_row["confirmed_plan_project_name"] == f.target.project_name
    assert own_row["confirmed_plan_starts_on"] == TOMORROW.isoformat()
    assert own_row["confirmed_plan_status"] == "CONFIRMED"

    # 全职池在无未归还借调时展示已确认去向（只读，不可再发起调配）
    receiver_client = authenticated_client(f.receiver)
    pool_rows = receiver_client.get(ROOT + "rows", {"view": "fulltime"}).json()["items"]
    pool_row = next(r for r in pool_rows if r["person_id"] == f.worker.pk)
    assert pool_row["actions"] == []
    assert pool_row["confirmed_plan_kind"] == "TRANSFER"
    assert pool_row["confirmed_plan_project_name"] == f.target.project_name

    # 取消长期使用后改走短期借调并开始：借入展示原项目，原项目展示借调去向，全职池隐藏未归还借调
    cancelled = services.cancel_personnel_transfers(
        f.receiver, request_key="cancel-tf", rows=[transfers.edit_row(f, confirmed_transfer)]
    )[0]
    assert cancelled["status"] == "SUCCEEDED"
    loan_confirmed = loans.decide(f, loans.request(f, pub, ends_on=TOMORROW))
    loan_active = loans.start(loan_confirmed)
    assert loan_active["status"] == "ACTIVE"

    borrowed_rows = receiver_client.get(
        ROOT + "rows", {"view": "roster", "project_id": f.target.pk}
    ).json()["items"]
    borrowed = next(r for r in borrowed_rows if r["person_id"] == f.worker.pk)
    assert borrowed["relation"] == "BORROWED"
    assert borrowed["origin_project_name"] == f.source.project_name

    origin_after = origin_client.get(
        ROOT + "rows", {"view": "roster", "project_id": f.source.pk}
    ).json()["items"]
    own_after = next(r for r in origin_after if r["person_id"] == f.worker.pk)
    assert own_after["confirmed_plan_kind"] == "SECONDMENT"
    assert own_after["confirmed_plan_project_name"] == f.target.project_name
    assert own_after["confirmed_plan_ends_on"] == TOMORROW.isoformat()

    # 未归还短期使用在全职池仍隐藏（符合 2026-11-28 口径）
    assert receiver_client.get(ROOT + "rows", {"view": "fulltime"}).json()["items"] == []


def test_fulltime_pool_filters_on_release_until_transfer_takes_effect(roster, monkeypatch):
    f = roster

    def pool_for(project, manager):
        return services.scheduling_rows(
            f.receiver, view="fulltime", project_ids=[project.pk], manager_ids=[manager.pk]
        )

    published = transfers.release(f, starts_on=TODAY)
    assert pool_for(f.source, f.original_person)["total"] == 1
    assert pool_for(f.target, f.receiver_person)["total"] == 0
    confirmed = transfers.decide(f, transfers.request(f, published))
    assert confirmed["status"] == "SUCCEEDED"
    page = pool_for(f.source, f.original_person)
    [row] = page["items"]
    assert [p["id"] for p in page["project_options"]] == [f.source.pk]
    assert [m["id"] for m in page["managers"]] == [f.original_person.pk]
    assert row["project_name"] == f.source.project_name
    assert row["project_code"] == f.source.project_code
    assert row["manager_name"] == f.original_person.name
    assert row["starts_on"] == TODAY
    assert row["arrangement_id"] == published["result"]["arrangement_id"]
    assert row["confirmed_plan_status"] == "CONFIRMED"
    assert row["confirmed_plan_project_name"] == f.target.project_name
    assert row["confirmed_plan_starts_on"] == TOMORROW
    assert row["actions"] == []
    assert pool_for(f.target, f.receiver_person)["total"] == 0
    assert pool_for(f.source, f.receiver_person)["total"] == 0
    assert pool_for(f.target, f.original_person)["total"] == 0

    cancelled = services.cancel_personnel_transfers(
        f.receiver, request_key="cancel", rows=[transfers.edit_row(f, confirmed)]
    )[0]
    assert cancelled["status"] == "SUCCEEDED"
    [available] = pool_for(f.source, f.original_person)["items"]
    assert "transfer" in available["actions"]
    assert not available.get("confirmed_plan_project_name")

    pending = transfers.request(f, published, key="request-again")
    confirmed = transfers.decide(f, pending, key="confirm-again")
    transfers.set_date(monkeypatch, TOMORROW)
    active = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert active["status"] == "ACTIVE"
    assert pool_for(f.source, f.original_person)["scope_total"] == 0


def test_hxfp032_048_duplicate_release_and_loan_overlap_return_conflict_details(loan_roster):
    """HXFP-032 & HXFP-048: 重复设置预计释放及借调/换项区间重叠时返回明确冲突安排详情。"""
    f = loan_roster
    pub = transfers.release(f, starts_on=TODAY)
    assert pub["status"] == "SUCCEEDED"
    dup = transfers.release(f, key="dup-release", starts_on=TOMORROW)
    assert dup["status"] == "FAILED"
    assert dup["error_code"] == "ALREADY_RELEASED"
    assert dup["conflict"] == {
        "kind": "RELEASE",
        "project_name": f.source.project_name,
        "starts_on": TODAY.isoformat(),
        "ends_on": None,
        "status": "PUBLISHED",
    }

    loan = loans.decide(f, loans.request(f, pub, ends_on=TOMORROW))
    assert loan["status"] == "SUCCEEDED"

    # 借调重叠返回 SECONDMENT_OVERLAP 并携带冲突项目与区间
    overlap_loan = loans.request(
        f, pub, key="overlap-loan", starts_on=TOMORROW.isoformat(), ends_on=TOMORROW.isoformat()
    )
    assert overlap_loan["error_code"] == "SECONDMENT_OVERLAP"
    assert overlap_loan["conflict"] == {
        "kind": "SECONDMENT",
        "project_name": f.target.project_name,
        "starts_on": TODAY.isoformat(),
        "ends_on": TOMORROW.isoformat(),
        "status": "CONFIRMED",
    }

    # 仅借调未归还（日期不重叠）返回 LOAN_NOT_RETURNED 并携带冲突项目与区间
    after_day = TOMORROW + timedelta(days=1)
    held_loan = loans.request(
        f, pub, key="held-loan", starts_on=after_day.isoformat(), ends_on=after_day.isoformat()
    )
    assert held_loan["error_code"] == "LOAN_NOT_RETURNED"
    assert held_loan["conflict"]["project_name"] == f.target.project_name


def test_hxfp053_122_stale_version_blocks_approve_after_cancel_and_double_withdraw(roster):
    """HXFP-053 & HXFP-122: 旧版本同意与重复取消预计释放均返回 VERSION_CONFLICT。"""
    f = roster
    pub = transfers.release(f, starts_on=TODAY)
    pending = transfers.request(f, pub)
    # 发起方先撤销申请
    cancelled = services.cancel_personnel_transfers(
        f.receiver, request_key="cancel-pending", rows=[transfers.edit_row(f, pending)]
    )[0]
    assert cancelled["status"] == "SUCCEEDED"
    # 原 PM 持旧版本同意 -> VERSION_CONFLICT，不覆盖 CANCELLED
    stale_approve = transfers.decide(f, pending, key="stale-approve")
    assert stale_approve["status"] == "FAILED"
    assert stale_approve["error_code"] == "VERSION_CONFLICT"
    assert (
        PersonnelArrangement.objects.get(pk=pending["result"]["arrangement_id"]).status
        == "CANCELLED"
    )

    # 预计释放取消后，旧版本再次取消返回失败（VERSION_CONFLICT）
    first_withdraw = services.withdraw_personnel_releases(
        f.original, request_key="w1", rows=[transfers.decision_row(f, pub)]
    )[0]
    assert first_withdraw["status"] == "SUCCEEDED"
    second_withdraw = services.withdraw_personnel_releases(
        f.original, request_key="w2", rows=[transfers.decision_row(f, pub)]
    )[0]
    assert second_withdraw["status"] == "FAILED"
    assert second_withdraw["error_code"] == "VERSION_CONFLICT"


def test_hxfp061_edit_transfer_to_ended_project_rejected_and_preserves_plan(roster):
    """HXFP-061: 修改已确认长期使用指向已结束项目必须拒绝并保留原安排。"""
    f = roster
    confirmed = transfers.decide(f, transfers.request(f, transfers.release(f)))
    f.extra.pm = f.receiver_person
    f.extra.status = "CLOSED"
    f.extra.save(update_fields=["pm", "status"])
    failed = services.change_personnel_transfers(
        f.receiver,
        request_key="edit-to-closed",
        rows=[transfers.edit_row(f, confirmed, new_project_id=f.extra.pk)],
    )[0]
    assert failed["status"] == "FAILED"
    assert failed["error_code"] == "PROJECT_INELIGIBLE"
    plan = PersonnelArrangement.objects.get(pk=confirmed["result"]["arrangement_id"])
    assert (plan.project_id, plan.version, plan.status) == (
        f.target.pk,
        confirmed["version"],
        "CONFIRMED",
    )


def test_hxfp114_requests_row_exposes_decided_at_timestamp(roster):
    """HXFP-114: 审批同意后的申请记录返回真实审批时间 decided_at。"""
    f = roster
    pending = transfers.request(f, transfers.release(f))
    confirmed = transfers.decide(f, pending)
    assert confirmed["status"] == "SUCCEEDED"
    client = authenticated_client(f.original)
    rows = client.get(
        ROOT + "rows",
        {
            "view": "requests",
            "project_id": f.source.pk,
            "arrangement_id": confirmed["result"]["arrangement_id"],
        },
    ).json()["items"]
    assert len(rows) == 1
    assert rows[0]["decided_at"]
    assert "T" in rows[0]["decided_at"]


def test_hxfp104_196_reconciliation_metrics_and_inbox_summary(historical):
    """HXFP-104/196: 待核实明细数/工时、来源工号、待办摘要字段及关联补办申请 ID。"""
    f, row, _ = historical
    configure(f)
    fact = ProjectOutputFact.objects.get(project=f.target)
    publish(fact)

    client = authenticated_client(f.receiver)
    cases = client.get(ROOT + "rows", {"view": "cases", "project_id": f.target.pk}).json()["items"]
    assert len(cases) == 1
    case_row = cases[0]
    assert case_row["unresolved_count"] == 1
    assert case_row["unresolved_hours"] == "3"
    assert case_row["pending_request_ids"] == []
    assert case_row["details"][0]["source_employee_no"] == fact.employee_no
    assert case_row["details"][0]["source_record_key"] == fact.source_record_key

    # 待办中心摘要包含期间与工时
    [inbox] = services.scheduling_pending_inbox_items(f.receiver)
    assert inbox["period_summary"]
    assert inbox["hours_summary"] == "1 条明细 · 3 小时"
    assert inbox["reason_label"] == "跨 PM 出勤缺少流程"

    # 发起补办申请后 cases 关联待审批申请 ID
    row.pop("ends_on", None)
    row.update(
        evidence_ids=[case_row["details"][0]["evidence_id"]],
        verified_through=row["starts_on"],
    )
    pending = services.request_personnel_backfills(
        f.receiver, kind="TRANSFER", request_key="link-case", rows=[row]
    )[0]
    assert pending["status"] == "SUCCEEDED", pending
    updated_case = client.get(
        ROOT + "rows",
        {"view": "cases", "project_id": f.target.pk, "case_id": case_row["case_id"]},
    ).json()["items"][0]
    assert updated_case["pending_request_ids"] == [pending["result"]["arrangement_id"]]


def test_hxfp133_identity_unverified_distinguishes_missing_and_mismatch(intern):
    """HXFP-133: 身份未核实细分 EMPLOYEE_NO_MISSING 与 EMPLOYEE_NO_MISMATCH，同时保留 reason。"""
    fi = intern
    configure(fi)
    missing_fact = loans.create_hours(fi, fi.target, "2")
    missing_fact.employee_no = ""
    missing_fact.person = None
    missing_fact.save()
    publish(missing_fact)

    mismatch_fact = ProjectOutputFact.objects.get(pk=missing_fact.pk)
    mismatch_fact.pk = None
    mismatch_fact.source_record_key = "entry-mismatch"
    mismatch_fact.work_date = TOMORROW
    mismatch_fact.employee_no = "NO_SUCH_EMP"
    mismatch_fact.person = None
    mismatch_fact.save()
    publish(mismatch_fact)

    intern_client = authenticated_client(fi.receiver)
    id_cases = intern_client.get(
        ROOT + "rows", {"view": "cases", "project_id": fi.target.pk}
    ).json()["items"]
    details = {c["reason_detail"] for c in id_cases}
    assert all(c["reason"] == "IDENTITY_UNVERIFIED" for c in id_cases)
    assert "EMPLOYEE_NO_MISSING" in details
    assert "EMPLOYEE_NO_MISMATCH" in details


def test_hxfp138_216_scope_total_workspace_counters_and_todo_count_summary(roster):
    """HXFP-138 & HXFP-216: scope_total、工作区四项待办计数与待办分类汇总接口。"""
    f = roster
    pending = transfers.request(f, transfers.release(f, starts_on=TODAY))
    assert pending["status"] == "SUCCEEDED"

    origin_client = authenticated_client(f.original)
    ws = origin_client.get(ROOT + "workspace").json()
    assert ws["todo_confirm"] == 1
    assert ws["returns"] == 0
    assert ws["backfill"] == 0

    # scope_total 反映当前权限范围总数，total 反映搜索过滤结果数
    filtered = origin_client.get(
        ROOT + "rows", {"view": "roster", "search": "肯定不存在的姓名"}
    ).json()
    assert filtered["scope_total"] >= 1
    assert filtered["total"] == 0

    # todo_count_summary 接口返回总计及按类别分布，且保持 todo_count 原结构不变
    assert approval_services.todo_count(f.original) == {"count": 1}
    summary_res = origin_client.get("/api/v1/approvals/todos/count-summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["count"] == 1
    assert summary["approval"] == 1
    assert summary["personnel_confirm"] == 1
    assert summary["personnel_backfill"] == 0
    assert summary["personnel_return"] == 0


def test_hxfp147_068_notice_retry_and_history_fields(roster, monkeypatch, settings):
    """HXFP-147 & HXFP-068: 失败通知仅本人可补发且不重放业务，日志返回接收人与标题。"""
    settings.FEISHU_REDIRECT_URI = "https://erp.example.test/api/v1/iam/feishu/callback"
    from modules.integration import services as integration

    f = roster
    confirmed = transfers.decide(f, transfers.request(f, transfers.release(f)), actor=f.pa)
    assert confirmed["status"] == "SUCCEEDED"
    event = PersonnelScheduleEvent.objects.get(action="transfer_confirmed")
    notice = event.notices.get(person=f.original_person)

    # 先让首次投递失败
    calls = []

    def fail_once(person_id, text, *, message_key):
        calls.append(message_key)
        if len(calls) == 1:
            raise RuntimeError("mock feishu timeout")
        return "om_retry_ok"

    monkeypatch.setattr(integration, "send_personnel_schedule_notice", fail_once)
    assert services.deliver_personnel_notice(notice.pk) == "FAILED"
    notice.refresh_from_db()
    assert notice.status == "FAILED"
    assert notice.attempts == 1

    # 原 PM 在通知与日志中看到失败原因、接收对象、标题及 retry_notice 动作
    origin_client = authenticated_client(f.original)
    history = origin_client.get(ROOT + "rows", {"view": "history"}).json()
    assert history["scope_total"] >= 1
    failed_row = next(r for r in history["items"] if r.get("notice_id") == notice.pk)
    assert failed_row["recipient_name"] == f.original_person.name
    assert failed_row["notice_error_code"] == "RuntimeError"
    assert "代办" in (failed_row["notice_title"] or "")
    assert "retry_notice" in failed_row["actions"]

    # 详情时间线把 represented_pm_id 翻译为 PM 姓名而非纯数字 ID
    detail_row = origin_client.get(
        ROOT + "rows", {"view": "history", "row_key": failed_row["key"]}
    ).json()["items"][0]
    assert detail_row["timeline"][0]["after"]["represented_pm_id"] == f.original_person.name

    # 非接收人（receiver）不能补发他人通知 -> 403
    receiver_client = authenticated_client(f.receiver)
    assert receiver_client.post(ROOT + f"notices/{notice.pk}/retry").status_code == 403

    # 本人手动补发成功，不重复生成业务事件，且再次补发已成功通知返回 409
    events_before = PersonnelScheduleEvent.objects.count()
    retry_ok = origin_client.post(ROOT + f"notices/{notice.pk}/retry")
    assert retry_ok.status_code == 200
    body = retry_ok.json()
    assert body["status"] == "SENT"
    assert body["attempts"] == 2
    assert PersonnelScheduleEvent.objects.count() == events_before

    retry_again = origin_client.post(ROOT + f"notices/{notice.pk}/retry")
    assert retry_again.status_code == 409

    # 确认不存在的通知返回 403/404（非本人可见）
    missing_id = PersonnelScheduleNotice.objects.order_by("-pk").first().pk + 999
    assert origin_client.post(ROOT + f"notices/{missing_id}/retry").status_code == 403


def test_r25_01_live_manager_unified_across_roster_and_fulltime_pool(roster):
    """R25-01: 在项人员列表与可用人员池统一实时读取人员主库当前所属 PM。"""
    f = roster
    pub = transfers.release(f, starts_on=TODAY)
    assert pub["status"] == "SUCCEEDED"
    confirmed = transfers.decide(f, transfers.request(f, pub))
    assert confirmed["status"] == "SUCCEEDED"

    origin_client = authenticated_client(f.original)
    receiver_client = authenticated_client(f.receiver)

    # 1) 清空主库 manager 后，名册与可用人员池（已确认去向只读行）同步为空，不残留旧 PM
    f.worker.manager = None
    f.worker.save(update_fields=["manager"])
    roster_empty = next(
        r
        for r in origin_client.get(
            ROOT + "rows", {"view": "roster", "project_id": f.source.pk}
        ).json()["items"]
        if r["person_id"] == f.worker.pk
    )
    pool_empty = next(
        r
        for r in receiver_client.get(ROOT + "rows", {"view": "fulltime"}).json()["items"]
        if r["person_id"] == f.worker.pk
    )
    assert roster_empty["manager_id"] is None and roster_empty["manager_name"] == ""
    assert pool_empty["manager_id"] is None and pool_empty["manager_name"] == ""

    # 2) 主库直属经理变更为另一位 PM 后，名册与可用人员池同步展示新 PM
    f.worker.manager = f.receiver_person
    f.worker.save(update_fields=["manager"])
    roster_after = next(
        r
        for r in origin_client.get(
            ROOT + "rows", {"view": "roster", "project_id": f.source.pk}
        ).json()["items"]
        if r["person_id"] == f.worker.pk
    )
    pool_after = next(
        r
        for r in receiver_client.get(ROOT + "rows", {"view": "fulltime"}).json()["items"]
        if r["person_id"] == f.worker.pk
    )
    assert roster_after["manager_name"] == f.receiver_person.name
    assert pool_after["manager_name"] == f.receiver_person.name


def test_r25_08_audit_timeline_resolves_project_name_and_hides_internal_ids(roster):
    """R25-08: 办理记录时间线把 project_id 翻译为项目名称，并隐藏内部版本与证据编号。"""
    f = roster
    pub = transfers.release(f, starts_on=TODAY)
    req = transfers.request(f, pub)
    confirmed = transfers.decide(f, req)
    assert confirmed["status"] == "SUCCEEDED"

    receiver_client = authenticated_client(f.receiver)
    detail_res = receiver_client.get(
        ROOT + "rows",
        {
            "view": "requests",
            "project_id": f.target.pk,
            "arrangement_id": confirmed["result"]["arrangement_id"],
        },
    )
    assert detail_res.status_code == 200, detail_res.content
    detail_rows = detail_res.json()["items"]
    assert len(detail_rows) == 1
    timeline = detail_rows[0]["timeline"]
    assert timeline, "expected non-empty audit timeline"

    forbidden_keys = {
        "project_id",
        "version",
        "evidence_id",
        "management_period_version",
        "restoration_evidence_id",
    }
    saw_project_name = False
    for entry in timeline:
        for side in (entry["before"], entry["after"]):
            assert forbidden_keys.isdisjoint(side.keys()), f"unexpected internal keys: {side}"
            if side.get("project_name") == f.target.project_name:
                saw_project_name = True
    assert saw_project_name
