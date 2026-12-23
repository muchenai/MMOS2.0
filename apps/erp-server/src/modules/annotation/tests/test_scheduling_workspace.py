from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import grant_operation

from modules.annotation import services
from modules.annotation.models import (
    AcceptanceBatch,
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvidence,
    Project,
    ProjectOutputFact,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.project_status import TERMINAL_PROJECT_STATUSES
from modules.annotation.use_cases.personnel_scheduling_state import WORK_PROJECT_STATUSES
from modules.iam.models import FeishuIdentity

from .test_intern_rests import claim, plan, resume, start
from .test_intern_rests import intern as intern
from .test_personnel_loans import create_hours
from .test_personnel_loans import historical as historical
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_reconciliation import configure, publish
from .test_personnel_transfers import TODAY, TOMORROW, decide, release, request, set_date
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db
ROOT = "/api/v1/annotation-projects/scheduling/"


def authenticated_client(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def test_session_and_project_boundaries(client, roster):
    assert client.get(ROOT + "workspace").status_code == 401
    client = authenticated_client(roster.receiver)
    data = client.get(ROOT + "workspace").json()
    ids = {p["id"] for p in data["projects"]}
    assert roster.target.pk in ids
    assert roster.source.pk not in ids
    assert next(p for p in data["projects"] if p["id"] == roster.target.pk)["project_code"] == (
        roster.target.project_code
    )
    response = client.get(ROOT + "rows", {"view": "roster", "project_id": roster.source.pk})
    assert response.status_code == 403


def test_pool_is_independent_of_target_and_matches_search(client, roster):
    release(roster)
    client = authenticated_client(roster.receiver)
    query = {
        "view": "fulltime",
        "project_id": roster.target.pk,
        "search": "nobody," + roster.worker.employee_no,
    }
    data = client.get(ROOT + "rows", query).json()
    assert data["total"] == 1
    assert data["items"][0]["person_id"] == roster.worker.pk
    assert "transfer" in data["items"][0]["actions"]
    assert "withdraw" not in data["items"][0]["actions"]
    client = authenticated_client(roster.original)
    row = client.get(ROOT + "rows", {**query, "project_id": roster.source.pk}).json()["items"][0]
    assert row["actions"] == ["withdraw"]


@pytest.mark.parametrize("view", ["intern", "fulltime"])
def test_pool_search_matches_only_eligible_and_visible_people(view, request, settings):
    from tests.granular_helpers import create_ready_actor

    from modules.hr.models import Person

    fixture = request.getfixturevalue("intern" if view == "intern" else "roster")
    worker = fixture.worker
    subtitle = "2024.03–2024.08（约 6 个月） A 公司实习，审核短视频字幕。"
    transcription = "项目实践：2023 年负责中文语音转写，标记方言误识别片段。"
    worker.work_experience_summary = subtitle + transcription
    worker.save(update_fields=["work_experience_summary"])
    Person.objects.create(
        name="未入池员工",
        employment_status="EMPLOYED",
        work_experience_summary=subtitle,
    )
    if view == "intern":
        start(plan(fixture))
    else:
        release(fixture)
    query = {"view": view}
    visible = authenticated_client(fixture.receiver)
    for keyword, sentence in [
        ("字幕", subtitle),
        ("语音转写", transcription),
        (worker.employee_no + ",字幕", subtitle),
        (worker.employee_no, None),
    ]:
        reply = visible.get(ROOT + "rows", {**query, "search": keyword})
        assert reply.status_code == 200
        result = reply.json()
        assert result["total"] == 1
        (row,) = result["items"]
        assert row["person_id"] == worker.pk and row["workExperienceMatch"] == sentence
        assert "workExperienceSummary" not in row

    outside_actor, outside_person = create_ready_actor(settings, suffix="resume-search-outside")
    grant_operation(outside_person, "annotation.read_personnel_schedule", scope="self")
    hidden = authenticated_client(outside_actor).get(ROOT + "rows", {**query, "search": "字幕"})
    assert hidden.status_code == 200 and hidden.json()["items"] == []
    denied = authenticated_client(outside_actor).get(
        ROOT + "rows", {**query, "search": "字幕", "project_id": fixture.target.pk}
    )
    assert denied.status_code == 403

    grant_operation(fixture.receiver_person, "hr.view_people", scope="all")
    detail_path = f"/api/v1/hr/people/{worker.pk}"
    detail = visible.get(detail_path)
    assert (
        detail.status_code == 200
        and detail.json()["workExperienceSummary"] == subtitle + transcription
    )
    grant_operation(outside_person, "hr.view_people", scope="self")
    assert authenticated_client(outside_actor).get(detail_path).status_code == 404
    # 摘要字段和附件下载分别授权；能读摘要的调配账号没有原件权限。
    attachment = visible.get(f"{detail_path}/feishu-source/attachments/fldJKhiU1w/{'a' * 64}/")
    assert attachment.status_code in (403, 404)

    worker.work_experience_summary = None
    worker.save(update_fields=["work_experience_summary"])
    assert visible.get(ROOT + "rows", {**query, "search": "字幕"}).json()["total"] == 0
    assert visible.get(ROOT + "rows", {**query, "search": worker.employee_no}).json()["total"] == 1


def test_pending_requester_cancellation_is_idempotent_and_ends_confirmation(roster):
    plan = request(roster, release(roster))["result"]
    client = authenticated_client(roster.receiver)
    assert client.get(ROOT + "workspace").json()["confirm"] == 1
    assert client.get(ROOT + "todo-counts").json()["confirm"] == 0
    body = {
        "request_key": "cancel-from-web",
        "rows": [
            {
                "arrangement_id": plan["arrangement_id"],
                "version": plan["version"],
                "person_id": roster.worker.pk,
                "project_id": roster.target.pk,
                "represented_pm_id": roster.receiver_person.pk,
            }
        ],
    }
    url = ROOT + "actions/cancel_transfer"
    first = client.post(url, body, content_type="application/json")
    assert first.json()[0]["status"] == "SUCCEEDED"
    assert client.post(url, body, content_type="application/json").json() == first.json()
    assert authenticated_client(roster.original).get(ROOT + "todo-counts").json()["confirm"] == 0


@pytest.mark.parametrize("has_snapshot", [True, False])
def test_request_rows_use_only_saved_original_pm(roster, has_snapshot):
    from tests.granular_helpers import grant_operation

    plan = request(roster, release(roster))["result"]
    if not has_snapshot:
        arrangement = PersonnelArrangement.objects.get(pk=plan["arrangement_id"])
        arrangement.source.pop("original_pm_id")
        arrangement.save(update_fields=["source"])
    roster.source.pm = roster.receiver_person
    roster.source.save(update_fields=["pm"])
    query = {"view": "requests", "project_id": roster.target.pk}
    response = authenticated_client(roster.receiver).get(ROOT + "rows", query)
    assert response.status_code == 200
    (row,) = response.json()["items"]
    assert row["manager_name"] == roster.receiver_person.name
    assert row["original_pm_name"] == (roster.original_person.name if has_snapshot else None)

    grant_operation(roster.pa_role.person, "annotation.read_personnel_schedule", scope="self")
    roster.pa_role.delete()
    outsider = authenticated_client(roster.pa)
    assert outsider.get(ROOT + "rows", {"view": "requests"}).json()["items"] == []
    response = outsider.get(ROOT + "rows", {**query, "arrangement_id": plan["arrangement_id"]})
    assert response.status_code == 403


def test_ineligible_target_and_partial_publish_use_real_state(roster):
    Project.objects.filter(pk=roster.extra.pk).update(status="CANCELLED")
    client = authenticated_client(roster.original)
    projects = client.get(ROOT + "workspace").json()["projects"]
    # 已取消项目仍随授权返回，供遗留人员和历史使用，但不再算未结束项目或调入目标。
    extra = next(p for p in projects if p["id"] == roster.extra.pk)
    assert (extra["current"], extra["eligible_target"]) == (False, False)
    row = {
        "person_id": roster.worker.pk,
        "project_id": roster.source.pk,
        "represented_pm_id": roster.original_person.pk,
        "starts_on": "2026-11-19",
    }
    body = {
        "request_key": "mixed-web",
        "rows": [row, {**row, "person_id": roster.receiver_person.pk}],
    }
    result = client.post(ROOT + "actions/publish", body, content_type="application/json").json()
    assert [(r["status"], r["error_code"]) for r in result] == [
        ("SUCCEEDED", ""),
        ("FAILED", "FORBIDDEN"),
    ]


def test_work_project_statuses_exclude_every_terminal_status():
    # 交付完成等终态若混入可接收状态，已结束项目会重新成为调入、借调或提取目标。
    assert not WORK_PROJECT_STATUSES & TERMINAL_PROJECT_STATUSES


@pytest.mark.parametrize(
    ("status", "final_accepted", "expected"),
    [
        ("CLOSED", False, (False, False)),
        ("DELIVERY_COMPLETED", False, (False, False)),
        ("ENDED", False, (False, False)),
        ("VOIDED", False, (False, False)),
        ("CANCELLED", False, (False, False)),
        # 最终验收通过即视为已结束，即使状态还停在验收中或结算中。
        ("ACCEPTING", True, (False, False)),
        ("SETTLING", True, (False, False)),
        ("OPERATING", False, (True, True)),
        # 未结束但不可接收新安排的项目仍列出，只是不能作为目标。
        ("PAUSED", False, (True, False)),
    ],
)
def test_workspace_marks_only_unfinished_projects_as_current(
    roster, status, final_accepted, expected
):
    Project.objects.filter(pk=roster.extra.pk).update(status=status)
    if final_accepted:
        AcceptanceBatch.objects.create(
            project=roster.extra,
            sequence=1,
            title="最终验收",
            delivery_scope="最终",
            amount=1,
            recorded_by=roster.original,
            is_final=True,
            status="ACCEPTED",
            workflow_version=2,
            effective_at=timezone.now(),
        )
    projects = authenticated_client(roster.original).get(ROOT + "workspace").json()["projects"]
    extra = next(p for p in projects if p["id"] == roster.extra.pk)
    assert (extra["current"], extra["eligible_target"]) == expected


def test_ended_projects_keep_leftover_people_for_the_original_pm(roster):
    client = authenticated_client(roster.original)

    def worker_rows(**query):
        items = client.get(ROOT + "rows", {"view": "roster", **query}).json()["items"]
        return [r for r in items if r["person_id"] == roster.worker.pk]

    (before,) = worker_rows(project_id=roster.extra.pk)
    assert before["actions"]
    ended = {roster.source.pk, roster.extra.pk}
    Project.objects.filter(pk__in=ended).update(status="CLOSED")
    projects = client.get(ROOT + "workspace").json()["projects"]
    assert {p["id"] for p in projects if not p["current"]} >= ended
    # 项目结束不自动释放人员：原 PM 仍能在“全部项目”和已结束项目里看到并办理遗留人员。
    (after,) = worker_rows(project_id=roster.extra.pk)
    assert after["actions"] == before["actions"]
    (merged,) = worker_rows()
    assert merged["project_id"] in ended
    assert merged["actions"]


@pytest.mark.parametrize("status", ["CLOSED", "DELIVERY_COMPLETED"])
def test_ended_target_refuses_transfer_request(roster, status):
    Project.objects.filter(pk=roster.target.pk).update(status=status)
    result = request(roster, release(roster))
    assert (result["status"], result["error_code"]) == ("FAILED", "PROJECT_INELIGIBLE")


def test_release_notice_detail_has_scoped_audit_and_foreign_project_refuses(roster):
    plan = release(roster)["result"]
    query = {
        "view": "requests",
        "project_id": roster.source.pk,
        "arrangement_id": plan["arrangement_id"],
    }
    response = authenticated_client(roster.original).get(ROOT + "rows", query)
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["timeline"][0]["action"] == "release_published"
    assert row["timeline"][0]["after"]["starts_on"] == "2026-11-19"
    assert authenticated_client(roster.receiver).get(ROOT + "rows", query).status_code == 403


def test_reserved_intern_visible_without_any_repeat_claim(intern):
    leave = start(plan(intern))
    assert claim(intern, leave, starts_on=TOMORROW)["status"] == "SUCCEEDED"
    client = authenticated_client(intern.receiver)
    data = client.get(
        ROOT + "rows", {"view": "intern", "status": "CLAIMED", "project_id": intern.target.pk}
    ).json()
    assert data["total"] == 1
    assert data["items"][0]["actions"] == []
    assert client.get(ROOT + "workspace").json()["interns"] == 0


def rest_row(actor, project, arrangement, *, view="rests"):
    response = authenticated_client(actor).get(
        ROOT + "rows", {"view": view, "project_id": project.pk}
    )
    assert response.status_code == 200
    return next(r for r in response.json()["items"] if r["arrangement_id"] == arrangement)


def test_rest_summary_separates_open_and_planned_dates_and_masks_private_receiver(intern):
    f = intern
    leave = start(plan(f))
    leave_id = leave["arrangement_id"]
    open_summary = dict(
        starts_on=TODAY.isoformat(),
        planned_resume_on=None,
        restored_on=None,
        rest_days=None,
        original_pm_name=f.original_person.name,
        receiver_pm_name=None,
        receiver_project_name=None,
        rest_mode="DIRECT",
        planned_ends_on=None,
        resolution_kind="",
        source_pm_name=f.original_person.name,
    )
    assert rest_row(f.original, f.source, leave_id)["rest_summary"] == open_summary
    assert rest_row(f.receiver, f.target, leave_id, view="intern")["rest_summary"] == open_summary
    planned = claim(f, leave, starts_on=TOMORROW)["result"]
    private_summary = {**open_summary, "planned_resume_on": TOMORROW.isoformat(), "rest_days": 1}
    assert rest_row(f.original, f.source, leave_id)["rest_summary"] == private_summary
    hidden_claim = authenticated_client(f.original).get(
        ROOT + "rows",
        {"view": "rests", "project_id": f.target.pk, "arrangement_id": planned["arrangement_id"]},
    )
    assert hidden_claim.status_code == 403
    visible_summary = {
        **private_summary,
        "receiver_pm_name": f.receiver_person.name,
        "receiver_project_name": f.target.project_name,
    }
    assert (
        rest_row(f.receiver, f.target, leave_id, view="intern")["rest_summary"] == visible_summary
    )
    assert (
        rest_row(f.receiver, f.target, planned["arrangement_id"])["rest_summary"] == visible_summary
    )


@pytest.mark.parametrize("duration", [0, 2])
def test_rest_summary_uses_verified_restoration_and_historical_pm(intern, monkeypatch, duration):
    f = intern
    if duration == 0:
        f.period.delete()
        f.period.pk = None
        f.period.starts_on = TODAY
        f.period.save()
    leave = start(plan(f))
    restored_day = TODAY + timedelta(days=duration)
    claimed = claim(f, leave, starts_on=restored_day)
    set_date(monkeypatch, restored_day)
    assert resume(claimed)["status"] == "ACTIVE"

    private = rest_row(f.original, f.source, leave["arrangement_id"])["rest_summary"]
    assert private["restored_on"] == restored_day.isoformat()
    assert private["receiver_pm_name"] is None
    assert private["receiver_project_name"] is None

    # A subsequent PM change must never rewrite who handled the original restoration.
    grant_operation(f.original_person, "annotation.read_personnel_schedule", scope="all")
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    summary = dict(
        starts_on=TODAY.isoformat(),
        planned_resume_on=None,
        restored_on=restored_day.isoformat(),
        rest_days=duration,
        original_pm_name=f.original_person.name,
        receiver_pm_name=f.receiver_person.name,
        receiver_project_name=f.target.project_name,
        rest_mode="DIRECT",
        planned_ends_on=None,
        resolution_kind="EXTRACTED",
        source_pm_name=f.original_person.name,
    )
    assert rest_row(f.original, f.source, leave["arrangement_id"])["rest_summary"] == summary
    claim_id = claimed["result"]["arrangement_id"]
    assert rest_row(f.original, f.target, claim_id)["rest_summary"] == summary

    record = PersonnelArrangement.objects.get(pk=leave["arrangement_id"])
    record.restoration_evidence.verified = False
    record.restoration_evidence.save(update_fields=["verified"])
    assert rest_row(f.original, f.source, record.pk)["rest_summary"] == {
        **summary,
        "restored_on": None,
        "rest_days": None,
        "receiver_pm_name": None,
        "receiver_project_name": None,
    }


def test_cancelled_rest_claim_does_not_display_replacement_receiver(intern):
    f = intern
    leave = start(plan(f))
    leave_id = leave["arrangement_id"]
    claimed = claim(f, leave, starts_on=TOMORROW)["result"]
    claim_id = claimed["arrangement_id"]
    result = services.cancel_intern_rest_claims(
        f.receiver,
        request_key="cancel-rest",
        rows=[
            dict(
                person_id=f.worker.pk,
                project_id=f.target.pk,
                represented_pm_id=f.receiver_person.pk,
                arrangement_id=claim_id,
                version=claimed["version"],
            )
        ],
    )
    assert result[0]["status"] == "SUCCEEDED"
    leave["version"] = PersonnelArrangement.objects.get(pk=leave_id).version
    assert claim(f, leave, local=True, key="replace-claim", starts_on=TOMORROW)["status"] == (
        "SUCCEEDED"
    )
    assert rest_row(f.original, f.source, leave_id)["rest_summary"]["receiver_project_name"] == (
        f.local.project_name
    )
    row = rest_row(f.receiver, f.target, claim_id)
    assert row["status"] == "CANCELLED"
    assert row["rest_summary"]["planned_resume_on"] is None
    assert row["rest_summary"]["receiver_pm_name"] is None
    assert row["rest_summary"]["receiver_project_name"] is None


@pytest.mark.parametrize("verified_destination", [False, True])
def test_corrected_rest_uses_current_evidence_and_only_proven_receiver(
    intern, monkeypatch, verified_destination
):
    f = intern
    configure(f)
    if verified_destination:
        SchedulingProjectManagerPeriod.objects.create(
            project=f.target,
            manager=f.receiver_person,
            starts_on=TODAY,
            confirmed_by=f.receiver,
            evidence=f.evidence,
        )
    grant_operation(f.original_person, "annotation.read_personnel_schedule", scope="all")
    leave = start(plan(f))
    leave_id = leave["arrangement_id"]
    proposed_day = TODAY + timedelta(days=3)
    claimed = claim(f, leave, starts_on=proposed_day)["result"]
    set_date(monkeypatch, TODAY + timedelta(days=2))
    fact = create_hours(f, f.target, "3", day=TOMORROW)
    publish(fact)

    correction = rest_row(f.original, f.source, leave_id)["rest_summary"]
    assert correction == dict(
        starts_on=TODAY.isoformat(),
        planned_resume_on=None,
        restored_on=TOMORROW.isoformat(),
        rest_days=1,
        original_pm_name=f.original_person.name,
        receiver_pm_name=f.receiver_person.name if verified_destination else None,
        receiver_project_name=f.target.project_name if verified_destination else None,
        rest_mode="DIRECT",
        planned_ends_on=None,
        resolution_kind="",
        source_pm_name=f.original_person.name,
    )
    superseded = rest_row(f.receiver, f.target, claimed["arrangement_id"])
    assert superseded["status"] == "SUPERSEDED"
    assert superseded["rest_summary"]["planned_resume_on"] is None
    assert superseded["rest_summary"]["receiver_pm_name"] is None

    fact.attendance_hours = 0
    fact.save(update_fields=["attendance_hours"])
    publish(fact)
    assert rest_row(f.original, f.source, leave_id)["rest_summary"] == {
        **correction,
        "restored_on": None,
        "planned_resume_on": proposed_day.isoformat(),
        "rest_days": 3,
        "receiver_pm_name": f.receiver_person.name,
        "receiver_project_name": f.target.project_name,
    }


def test_all_projects_selects_each_person_once_with_real_release_origin(roster):
    published = release(roster)["result"]
    client = authenticated_client(roster.original)
    rows = client.get(
        ROOT + "rows", {"view": "roster", "select_all": True, "search": roster.worker.employee_no}
    ).json()
    assert rows["total"] == 1
    assert rows["items"][0]["arrangement_id"] == published["arrangement_id"]
    assert rows["items"][0]["project_id"] == roster.source.pk


def roster_rows(f, **query):
    query = {"view": "roster", "project_id": f.source.pk, "search": f.worker.employee_no, **query}
    response = authenticated_client(f.original).get(ROOT + "rows", query)
    assert response.status_code == 200
    return response.json()["items"]


@pytest.mark.parametrize(
    "case,classification,reason,can_publish",
    [
        ("verified", "FULL_TIME", "", True),
        ("intern-to-full-time", "FULL_TIME", "", True),
        # 所属 PM 直接读取人员主库直属经理；管理期间缺失、未核实或重叠不再阻断当前在项显示与办理。
        ("no-period", "FULL_TIME", "", True),
        ("unverified", "FULL_TIME", "", True),
        ("overlap", "FULL_TIME", "", True),
        # 人员主库未设置直属经理时仍显示类型，但写明原因且不能办理。
        ("missing-manager", "FULL_TIME", "NO_MANAGER", False),
        # 兼职劳务等未对应的员工类型保持待核实。
        ("unmapped", "UNKNOWN", "EMPLOYMENT_TYPE_UNMAPPED", False),
        # 期间里记录的类型不再决定当前办理。
        ("period-unknown", "FULL_TIME", "", True),
        ("period-intern", "FULL_TIME", "", True),
    ],
)
def test_roster_person_type_follows_person_master(
    roster, case, classification, reason, can_publish
):
    if case == "no-period":
        roster.period.delete()
    elif case == "missing-manager":
        roster.worker.manager = None
        roster.worker.save(update_fields=["manager"])
    elif case == "unverified":
        roster.evidence.verified = False
        roster.evidence.save(update_fields=["verified"])
    elif case == "overlap":
        PersonnelManagementPeriod.objects.create(
            person=roster.worker,
            manager=roster.original_person,
            starts_on=TODAY - timedelta(days=3),
            classification="FULL_TIME",
            evidence=PersonnelScheduleEvidence.objects.create(
                source_system="roster",
                source_key="worker-1-overlap",
                source_version="2026",
                verified=True,
            ),
            confirmed_by=roster.original,
        )
    elif case == "intern-to-full-time":
        roster.worker.employment_type = "实习转全职"
        roster.worker.save(update_fields=["employment_type"])
    elif case == "unmapped":
        roster.worker.employment_type = "兼职劳务"
        roster.worker.save(update_fields=["employment_type"])
    elif case.startswith("period-"):
        roster.period.classification = case.removeprefix("period-").upper()
        roster.period.save(update_fields=["classification"])
    (row,) = roster_rows(roster)
    assert row["classification"] == classification
    assert row["classification_reason"] == reason
    if case == "missing-manager":
        assert row["manager_id"] is None
        assert row["manager_name"] == ""
    else:
        assert row["manager_id"] == roster.original_person.pk
        assert row["manager_name"] == roster.original_person.name
    # A person whose type awaits verification still has no published plan.
    assert row["status"] == "UNPUBLISHED"
    assert roster_rows(roster, status="UNPUBLISHED") == [row]
    assert roster_rows(roster, classification=classification) == [row]
    assert ("publish" in row["actions"]) == can_publish
    if can_publish:
        # 页面可办理的行，服务端按同一员工类型放行。
        assert release(roster)["status"] == "SUCCEEDED"


def test_intern_roster_row_carries_no_release_plan_status(intern):
    (row,) = roster_rows(intern)
    assert (row["classification"], row["classification_reason"], row["status"]) == (
        "INTERN",
        "",
        "",
    )
    assert row["actions"] == ["rest"]
    assert roster_rows(intern, status="UNPUBLISHED") == []
    assert roster_rows(intern, status="PUBLISHED") == []
    assert roster_rows(intern, classification="INTERN") == [row]


def test_borrowed_roster_row_returns_loan_and_stays_while_overdue(loan_roster, monkeypatch):
    from . import test_personnel_loans as loans

    f = loan_roster
    active = loans.start(loans.decide(f, loans.request(f, release(f, starts_on=TODAY))))
    loan_id = active["arrangement_id"]

    # 会话按当前（被替换的）时间签发，跨日后重新登录，避免会话过期误判为 401。
    def borrowed():
        query = {"view": "roster", "project_id": f.target.pk, "search": f.worker.employee_no}
        response = authenticated_client(f.receiver).get(ROOT + "rows", query)
        assert response.status_code == 200
        return response.json()["items"]

    def requested():
        query = {"view": "requests", "project_id": f.target.pk, "arrangement_id": loan_id}
        response = authenticated_client(f.receiver).get(ROOT + "rows", query)
        assert response.status_code == 200
        (row,) = response.json()["items"]
        return row

    (row,) = borrowed()
    # 借入行带上借调本身，借入 PM 可在名单上直接归还。
    assert (row["relation"], row["arrangement_id"], row["version"]) == (
        "BORROWED",
        loan_id,
        active["version"],
    )
    assert (row["starts_on"], row["ends_on"], row["overdue"]) == (
        TODAY.isoformat(),
        TOMORROW.isoformat(),
        False,
    )
    assert row["actions"] == ["return"]
    overdue_day = TOMORROW + timedelta(days=1)
    set_date(monkeypatch, overdue_day)
    # 到期不自动结束：此人仍在借入项目名单中，标记已到期待归还。
    (row,) = borrowed()
    assert (row["overdue"], row["actions"]) == (True, ["return"])
    assert requested()["overdue"] is True and "return" in requested()["actions"]
    assert loans.return_loan(f, active)["result"]["status"] == "RETURNED"
    (row,) = borrowed()
    assert (row["ends_on"], row["overdue"], row["actions"]) == (overdue_day.isoformat(), False, [])
    assert requested()["overdue"] is False
    set_date(monkeypatch, overdue_day + timedelta(days=1))
    assert borrowed() == []


def test_backfill_only_offers_verified_projects_and_stops_after_request(historical):
    f, row, _ = historical
    configure(f)
    publish(ProjectOutputFact.objects.get(project=f.target))
    client = authenticated_client(f.receiver)
    query = {"view": "cases", "project_id": f.target.pk}
    case = client.get(ROOT + "rows", query).json()["items"][0]
    assert case["origin_choices"] == [{"id": f.source.pk, "name": f.source.project_name}]
    assert case["actions"] == ["backfill"]
    row["evidence_ids"] = [case["details"][0]["evidence_id"]]
    response = client.post(
        ROOT + "actions/backfill_loan",
        {"request_key": "historic-ui", "rows": [row]},
        content_type="application/json",
    )
    assert response.json()[0]["status"] == "SUCCEEDED"
    changed = client.get(ROOT + "rows", {**query, "case_id": case["case_id"]}).json()["items"][0]
    assert changed["status"] == "PENDING_CONFIRMATION" and not changed["actions"]
    assert changed["details"][0]["pending"]


def test_former_pm_case_appears_in_workspace_without_project_roster_access(historical):
    f, _, _ = historical
    configure(f)
    publish(ProjectOutputFact.objects.get(project=f.target))
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    client = authenticated_client(f.receiver)
    workspace = client.get(ROOT + "workspace").json()
    assert f.target.pk not in {p["id"] for p in workspace["projects"]}
    assert workspace["reviews"] == 1
    assert workspace["can_handle_assigned"]
    result = client.get(ROOT + "rows", {"view": "cases"}).json()
    assert result["items"][0]["actions"] == ["backfill"]
    assert (
        client.get(ROOT + "rows", {"view": "roster", "project_id": f.target.pk}).status_code == 403
    )


@pytest.mark.parametrize("kind,suffix", [("SECONDMENT", "loan"), ("TRANSFER", "transfer")])
@pytest.mark.parametrize("proxy", [False, True])
def test_historical_cancel_uses_verifiable_requesting_side(historical, kind, suffix, proxy):
    from tests.granular_helpers import grant_operation

    from modules.annotation import services
    from modules.annotation.models import ProjectRoleAssignment, SchedulingProjectManagerPeriod

    f, row, _ = historical
    configure(f)
    case = publish(ProjectOutputFact.objects.get(project=f.target))(
        f.receiver, project_id=f.target.pk
    )[0]
    row["evidence_ids"] = [case["evidence_id"]]
    plan = services.request_personnel_backfills(
        f.receiver, kind=kind, request_key="hist", rows=[row]
    )[0]["result"]
    f.target.pm = f.original_person
    f.target.save(update_fields=["pm"])
    client = authenticated_client(f.original)
    target = f.target.pk
    query = dict(view="requests", project_id=target, arrangement_id=plan["arrangement_id"])
    action = "cancel_" + suffix
    assert action not in client.get(ROOT + "rows", query).json()["items"][0]["actions"]
    body = dict(
        request_key="cancel-history",
        rows=[
            dict(
                person_id=f.worker.pk,
                project_id=target,
                represented_pm_id=f.original_person.pk,
                arrangement_id=plan["arrangement_id"],
                version=plan["version"],
            )
        ],
    )
    url = ROOT + "actions/" + action
    assert (
        client.post(url, body, content_type="application/json").json()[0]["error_code"]
        == "FORBIDDEN"
    )
    if proxy:
        grant_operation(f.pa_role.person, "annotation.recheck_personnel_schedule", scope="self")
        grant_operation(f.pa_role.person, "annotation.change_personnel_schedule", scope="self")
        grant_operation(f.pa_role.person, "annotation.read_personnel_schedule", scope="self")
        ProjectRoleAssignment.objects.create(project=f.target, person=f.pa_role.person, role="PA")
    client = authenticated_client(f.pa if proxy else f.receiver)
    if proxy:
        before = client.get(ROOT + "rows", {"view": "cases", "project_id": target}).json()
        assert before["items"][0]["status"] == "PENDING_CONFIRMATION"
        assert "backfill" not in before["items"][0]["actions"]
    rows = client.get(ROOT + "rows", query)
    assert rows.status_code == 200
    (request_row,) = rows.json()["items"]
    assert action in request_row["actions"]
    assert request_row["original_pm_name"] == f.original_person.name
    assert request_row["manager_name"] == f.receiver_person.name
    body["rows"][0]["represented_pm_id"] = f.receiver_person.pk
    assert (
        client.post(url, body, content_type="application/json").json()[0]["status"] == "SUCCEEDED"
    )
    assert (
        client.post(url, body, content_type="application/json").json()[0]["status"] == "SUCCEEDED"
    )
    if proxy:
        assert client.get(ROOT + "todo-counts").json()["backfill"] == 1
    SchedulingProjectManagerPeriod.objects.filter(project=f.target).update(
        manager=f.original_person
    )
    assert (
        client.post(url, body, content_type="application/json").json()[0]["error_code"]
        == "FORBIDDEN"
    )


def test_cross_project_history_and_private_delivery_filters(loan_roster):
    from modules.annotation.models import PersonnelScheduleEvent
    from modules.annotation.use_cases.personnel_notices import system_event

    from . import test_personnel_loans as loans
    from .test_personnel_transfers import TODAY

    f = loan_roster
    pending = loans.request(f, release(f, starts_on=TODAY))
    confirmed = loans.decide(f, pending, actor=f.pa)
    active = loans.start(confirmed)
    assert loans.return_loan(f, active)["status"] == "SUCCEEDED"
    event = PersonnelScheduleEvent.objects.get(action="loan_requested")
    event.notices.filter(person=f.original_person).update(status="SENT", attempts=2)
    reminder = system_event(
        "test-release-due",
        "release_due",
        dict(person_id=f.worker.pk, project_id=f.source.pk),
        f.original_person.pk,
    )
    reminder.notices.update(status="FAILED", attempts=3)

    def history(actor, project, **filters):
        return (
            authenticated_client(actor)
            .get(
                ROOT + "rows",
                dict(view="history", project_id=project.pk, search=f.worker.employee_no, **filters),
            )
            .json()["items"]
        )

    original = history(f.original, f.source, status="SENT")
    assert [(r["key"], r["actor_name"], r["delivery_attempts"]) for r in original] == [
        (f"e:{event.pk}", f.receiver_person.name, 2)
    ]
    assert history(f.receiver, f.target, status="SENT") == []
    assert history(f.original, f.extra) == []
    failed = history(f.original, f.source, status="FAILED")
    assert [(r["key"], r["actor_name"], r["delivery_attempts"]) for r in failed] == [
        (f"e:{reminder.pk}", "系统", 3)
    ]

    def event_row(rows, action):
        event = PersonnelScheduleEvent.objects.get(action=action)
        return next(r for r in rows if r["key"] == f"e:{event.pk}")

    origin = history(f.original, f.source)
    target = history(f.receiver, f.target)
    assert len({r["key"] for r in origin}) == len(origin)
    page = (
        authenticated_client(f.original)
        .get(
            ROOT + "rows",
            dict(
                view="history",
                project_id=f.source.pk,
                search=f.worker.employee_no,
                limit=1,
                offset=1,
            ),
        )
        .json()
    )
    assert page["total"] == len(origin)
    assert [r["key"] for r in page["items"]] == [origin[1]["key"]]
    assert event_row(origin, "loan_returned")["key"] == event_row(target, "loan_returned")["key"]
    decided = event_row(origin, "loan_confirmed")
    assert (decided["actor_name"], decided["manager_name"]) == (
        f.pa_role.person.name,
        f.original_person.name,
    )
    system = event_row(origin, "loan_started")
    assert system["actor_name"] == "系统" and system["authorizer_name"] == f.receiver_person.name


def test_rejection_limit_matches_domain():
    from pydantic import ValidationError

    from modules.annotation.scheduling_schemas import ScheduleCommandRow

    with pytest.raises(ValidationError, match="reason"):
        ScheduleCommandRow(person_id=1, project_id=1, represented_pm_id=1, reason="甲" * 1001)


def test_rest_correction_is_visible_to_the_verified_restoration_project(roster):
    from modules.annotation.models import PersonnelScheduleEvent

    f = roster
    event = PersonnelScheduleEvent.objects.create(
        event_key="rest-correction-scope",
        action="rest_corrected",
        payload={
            "project_id": f.source.pk,
            "target_project_id": f.target.pk,
            "person_id": f.worker.pk,
        },
    )
    client = authenticated_client(f.receiver)
    query = {"view": "history", "project_id": f.target.pk, "row_key": f"e:{event.pk}"}
    response = client.get(ROOT + "rows", query)
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert (row["project_id"], row["person_id"], row["status"]) == (
        f.target.pk,
        f.worker.pk,
        "NO_DELIVERY",
    )
    query["project_id"] = f.extra.pk
    assert authenticated_client(f.original).get(ROOT + "rows", query).status_code == 404
    assert client.get(ROOT + "rows", query).status_code == 403


@pytest.mark.parametrize("endpoint", ["workspace", "rows"])
def test_read_queries_do_not_scale_with_empty_projects(roster, endpoint):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client = authenticated_client(roster.receiver)

    def read():
        with CaptureQueriesContext(connection) as queries:
            response = client.get(ROOT + endpoint, {"view": "roster"})
        assert response.status_code == 200
        return len(queries)

    baseline = read()
    for index in range(6):
        type(roster.target).objects.create(
            project_name=f"scale-{index}",
            project_code=f"SCALE-{index}",
            customer=roster.target.customer,
            pm=roster.target.pm,
            status="OPERATING",
        )
    assert read() <= baseline + 1


@pytest.mark.parametrize("scope", ["self", "all_except_self"])
def test_workspace_matches_project_read_authorization_for_pa(roster, scope):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.models import Project
    from modules.annotation.use_cases.personnel_scheduling_access import personnel_schedule_project

    permission = "annotation.read_personnel_schedule"
    person = roster.pa_role.person
    grant_operation(person, permission, "self" if scope == "self" else "all")
    if scope == "all_except_self":
        grant_operation(person, permission, "self", effect="deny")
    roster.extra.pm = None
    roster.extra.save(update_fields=["pm"])
    visible = set()
    for pid in Project.objects.values_list("pk", flat=True):
        try:
            personnel_schedule_project(roster.pa, pid, None, "read")
        except PermissionDenied:
            continue
        visible.add(pid)
    result = authenticated_client(roster.pa).get(ROOT + "workspace")
    assert result.status_code == 200
    assert {row["id"] for row in result.json()["projects"]} == visible
    assert (roster.source.pk in visible) == (scope == "self")
    assert (roster.extra.pk in visible) == (scope == "all_except_self")


def second_worker(f):
    """与夹具员工条件相同的第二名全职员工，让同一 PM 同时持有多条申请。"""
    from django.utils import timezone

    from modules.annotation.models import ProjectMember
    from modules.hr.models import Person

    worker = Person.objects.create(
        employee_no="WORKER-2",
        name="调配员工二",
        employment_status="EMPLOYED",
        manager=f.original_person,
    )
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="roster", source_key="worker-2", source_version="2026", verified=True
    )
    PersonnelManagementPeriod.objects.create(
        person=worker,
        manager=f.original_person,
        starts_on=TODAY - timedelta(days=30),
        classification="FULL_TIME",
        evidence=evidence,
        confirmed_by=f.original,
    )
    for project in (f.source, f.extra):
        ProjectMember.objects.create(
            project=project,
            member_type="INTERNAL",
            person=worker,
            project_role="ANNOTATOR",
            work_type="OFFICIAL",
            status="ACTIVE",
            joined_at=timezone.now() - timedelta(days=10),
            name_snapshot=worker.name,
        )
        PersonnelArrangement.objects.create(
            project=project,
            person=worker,
            actor=f.original,
            manager=f.original_person,
            kind="WORK",
            status="ACTIVE",
            starts_on=TODAY - timedelta(days=10),
        )
    return worker


def request_rows(client, **query):
    response = client.get(ROOT + "rows", {"view": "requests", **query})
    assert response.status_code == 200
    return response.json()["items"]


def test_request_todo_filter_matches_todo_counts_and_lists_pending_first(roster):
    other = second_worker(roster)
    pending = request(roster, release(roster))
    confirmed = request(
        roster,
        release(roster, key="release-2", person_id=other.pk),
        key="request-2",
        person_id=other.pk,
    )
    decide(roster, confirmed, key="decide-2", person_id=other.pk)
    pending_id = pending["result"]["arrangement_id"]
    confirmed_id = confirmed["result"]["arrangement_id"]
    assert pending_id < confirmed_id

    original = authenticated_client(roster.original)
    assert original.get(ROOT + "todo-counts").json()["confirm"] == 1
    # 原 PM 待确认的较早申请排在较新的已确认记录之前。
    rows = request_rows(original)
    assert [(r["arrangement_id"], r["status"]) for r in rows] == [
        (pending_id, "PENDING"),
        (confirmed_id, "CONFIRMED"),
    ]
    assert "decide_transfer" in rows[0]["actions"]
    # 按待办筛选的条数与待办中心计数一致。
    assert [r["arrangement_id"] for r in request_rows(original, todo="confirm")] == [pending_id]
    assert request_rows(original, todo="return") == []
    # 申请人等待对方确认的申请仍在全部记录中，但不是申请人本人的待办。
    receiver = authenticated_client(roster.receiver)
    assert {r["arrangement_id"] for r in request_rows(receiver)} == {pending_id, confirmed_id}
    assert receiver.get(ROOT + "todo-counts").json()["confirm"] == 0
    assert request_rows(receiver, todo="confirm") == []
    response = original.get(ROOT + "rows", {"view": "roster", "todo": "confirm"})
    assert response.status_code == 422


def test_request_todo_filter_lists_overdue_loans_for_borrowing_side(loan_roster, monkeypatch):
    from . import test_personnel_loans as loans

    f = loan_roster
    active = loans.start(loans.decide(f, loans.request(f, release(f, starts_on=TODAY))))
    set_date(monkeypatch, TOMORROW + timedelta(days=1))
    # 会话按替换后的时间签发，避免跨日后会话过期误判为 401。
    receiver = authenticated_client(f.receiver)
    assert receiver.get(ROOT + "todo-counts").json()["returns"] == 1
    rows = request_rows(receiver, todo="return")
    assert [(r["arrangement_id"], r["overdue"], "return" in r["actions"]) for r in rows] == [
        (active["arrangement_id"], True, True)
    ]
    assert request_rows(receiver, todo="confirm") == []
    assert request_rows(authenticated_client(f.original), todo="return") == []


def test_roster_project_search_matches_name_and_code_within_scope(roster):
    from modules.annotation.models import ProjectMember

    roster.source.project_name = "方言采集-上海"
    roster.source.project_code = "ZJ20260101"
    roster.source.save(update_fields=["project_name", "project_code"])
    roster.target.project_name = "方言采集-北京"
    roster.target.project_code = "ZJ20269999"
    roster.target.save(update_fields=["project_name", "project_code"])

    second = Project.objects.create(
        project_code="JY20260202",
        project_name="3D标注-杭州",
        customer=roster.source.customer,
        pm=roster.original_person,
        status="IN_PROGRESS",
    )
    ProjectMember.objects.create(
        project=second,
        person=roster.worker,
        member_type="INTERNAL",
        status="ACTIVE",
        joined_at=timezone.now() - timedelta(days=5),
    )

    client = authenticated_client(roster.original)
    # 同一人在两个授权项目任职，按第二个项目编号（小写）和名称搜索均可准确命中且不丢人。
    for keyword in ("jy20260202", "3D标注"):
        data = client.get(ROOT + "rows", {"view": "roster", "project_search": keyword}).json()
        assert data["scope_total"] == 1
        assert data["total"] == 1
        (row,) = data["items"]
        assert row["person_id"] == roster.worker.pk
        assert row["project_id"] == second.pk
        assert row["project_code"] == "JY20260202"

    # 按第一个项目编号搜索命中原项目，不会越权命中他人的“方言采集-北京”。
    hit = client.get(ROOT + "rows", {"view": "roster", "project_search": "zj20260101"}).json()
    assert hit["total"] == 1
    assert hit["items"][0]["project_id"] == roster.source.pk
    assert hit["items"][0]["project_code"] == "ZJ20260101"

    # 搜索权限范围外项目编号返回空，不泄露越权数据。
    outside = client.get(ROOT + "rows", {"view": "roster", "project_search": "ZJ20269999"}).json()
    assert outside["scope_total"] == 1
    assert outside["total"] == 0
    assert outside["items"] == []


@pytest.mark.parametrize("view", ["intern", "fulltime"])
def test_pool_project_search_filters_by_origin_project_and_enforces_access(view, request, settings):
    from tests.granular_helpers import create_ready_actor

    fixture = request.getfixturevalue("intern" if view == "intern" else "roster")
    fixture.source.project_name = "来源语音标注"
    fixture.source.project_code = "SRC2026001"
    fixture.source.save(update_fields=["project_name", "project_code"])
    fixture.target.project_name = "接收图像项目"
    fixture.target.project_code = "TGT2026002"
    fixture.target.save(update_fields=["project_name", "project_code"])

    if view == "intern":
        start(plan(fixture))
    else:
        release(fixture)

    receiver = authenticated_client(fixture.receiver)
    for keyword in ("src2026001", "来源语音"):
        reply = receiver.get(ROOT + "rows", {"view": view, "project_search": keyword})
        assert reply.status_code == 200
        body = reply.json()
        assert body["scope_total"] == 1
        assert body["total"] == 1
        assert body["items"][0]["person_id"] == fixture.worker.pk
        assert body["items"][0]["project_code"] == "SRC2026001"

    # 可用人员按来源项目过滤，而非接收方自身目标项目。
    wrong = receiver.get(ROOT + "rows", {"view": view, "project_search": "TGT2026002"}).json()
    assert wrong["scope_total"] == 1
    assert wrong["total"] == 0
    assert wrong["items"] == []

    # 无授权项目成员搜索来源项目编号也不可见，避免信息泄露。
    outside_actor, outside_person = create_ready_actor(settings, suffix=f"pool-proj-{view}")
    grant_operation(outside_person, "annotation.read_personnel_schedule", scope="self")
    hidden = authenticated_client(outside_actor).get(
        ROOT + "rows", {"view": view, "project_search": "SRC2026001"}
    )
    assert hidden.status_code == 200
    assert hidden.json()["items"] == []


def test_record_views_support_project_search_and_return_project_code(roster):
    roster.target.project_code = "REC2026888"
    roster.target.project_name = "调入目标项目"
    roster.target.save(update_fields=["project_code", "project_name"])
    request(roster, release(roster))

    receiver = authenticated_client(roster.receiver)
    req_hit = receiver.get(
        ROOT + "rows", {"view": "requests", "project_search": "rec2026888"}
    ).json()
    assert req_hit["total"] == 1
    assert req_hit["items"][0]["project_code"] == "REC2026888"
    assert (
        receiver.get(ROOT + "rows", {"view": "requests", "project_search": "NO-MATCH"}).json()[
            "total"
        ]
        == 0
    )

    hist_hit = receiver.get(
        ROOT + "rows", {"view": "history", "project_search": "rec2026888"}
    ).json()
    assert hist_hit["total"] >= 1
    assert all(row["project_code"] == "REC2026888" for row in hist_hit["items"])
    assert (
        receiver.get(ROOT + "rows", {"view": "history", "project_search": "NO-MATCH"}).json()[
            "total"
        ]
        == 0
    )
