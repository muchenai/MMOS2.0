from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.approval import services as approvals
from modules.approval.models import ApprovalAction, ApprovalTask
from modules.iam.models import User

from .test_monthly_attendance import attendance_fixture as _attendance_fixture

attendance_fixture = _attendance_fixture


def reviewer():
    return User.objects.create_user(username="attendance-hr", is_superuser=True)


def review(actor, submission, decision="APPROVE", reason="", **extra):
    return services.review_monthly_attendance(
        actor,
        submission["id"],
        {
            "version": submission["version"],
            "decision": decision,
            "reason": reason,
            "idempotency_key": str(uuid4()),
            **extra,
        },
    )


def test_late_fixed_task_approval_applies_frozen_rows(attendance_fixture):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    task = ApprovalTask.objects.get(instance__object_id=s["id"])
    assert task.instance.approval_type == "PROJECT_MONTHLY_ATTENDANCE"
    result = review(reviewer(), s)
    assert result["approval_status"] == "APPROVED"
    assert result["version"] == 2
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "20"
    task.refresh_from_db()
    assert task.status == "APPROVE"


def test_review_replay_preserves_first_effect_and_intent(attendance_fixture):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    hr = reviewer()
    key = str(uuid4())
    first = review(hr, s, idempotency_key=key)
    assert review(hr, s, idempotency_key=key) == first
    assert ApprovalAction.objects.count() == 1
    with pytest.raises(HttpError) as error:
        review(hr, s, "RETURN", "changed", idempotency_key=key)
    assert error.value.status_code == 409


def test_review_requires_reason_version_and_separate_actor(attendance_fixture):
    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    with pytest.raises(PermissionDenied):
        review(f.actor, s)
    hr = reviewer()
    with pytest.raises(HttpError) as error:
        review(hr, s, "RETURN", "  ")
    assert error.value.status_code == 422
    with pytest.raises(HttpError) as error:
        review(hr, s, version=2)
    assert error.value.status_code == 409
    rejected = review(hr, s, "RETURN", "材料不足")
    assert rejected["approval_status"] == "REJECTED"
    assert not models.EffectiveMonthlyAttendance.objects.exists()
    new = f.submit()
    assert new["id"] != s["id"]
    assert ApprovalTask.objects.count() == 2


def test_normal_submission_and_all_invalid_late_have_no_task(attendance_fixture):
    f = attendance_fixture
    f.submit()
    assert not ApprovalTask.objects.exists()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    f.submit(
        rows=[f.row("PM1", role="PM", days="bad"), f.row("E1", days="bad"), f.row("E2", days="bad")]
    )
    assert not ApprovalTask.objects.exists()


def test_hr_review_only_todo_without_view_or_pmo_eligibility(attendance_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    actor, person = create_ready_actor(settings, suffix="attendance-hr-only")
    grant_operation(person, "annotation.review_monthly_attendance", "all")
    page = approvals.todos(actor)
    assert page["count"] == 1
    detail = approvals.todo_detail(actor, page["items"][0]["id"])
    assert detail["attendance_request"]["id"] == s["id"]
    assert detail["attendance_request"]["can_view_submission"] is False
    assert detail["attendance_request"]["rows"][1]["values"]["wage_days"] == "20"
    with pytest.raises(PermissionDenied):
        services.effective_project_attendance(actor, f.project.pk, "2026-09", {})
    with pytest.raises(PermissionDenied):
        services.monthly_attendance_detail(actor, s["id"])
    result = approvals.review_todo(
        actor,
        page["items"][0]["id"],
        {
            "version": 1,
            "decision": "APPROVE",
            "reason": "",
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["reviewer_name"] != ""
    assert result["approval_status"] == "APPROVED"


def test_review_only_http_todo_pagination_and_permission_revocation(attendance_fixture, settings):
    from ninja.testing import TestClient
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.annotation.attendance_api import router
    from modules.approval.api import router as todo_router
    from modules.iam.models import PermissionScope

    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    actor, person = create_ready_actor(settings, suffix="attendance-http")
    grant_operation(person, "annotation.review_monthly_attendance", "all")
    client = TestClient(router)
    page = client.get(f"/attendance/review-requests/{s['id']}/rows?offset=1&limit=1", auth=actor)
    assert page.status_code == 200 and page.json()["count"] == 3
    assert page.json()["items"][0]["employee_no"] == "E1"
    assert page.json()["items"][0]["can_edit"] is False
    todo = TestClient(todo_router)
    task_id = approvals.todos(actor)["items"][0]["id"]
    assert todo.get(f"todos/{task_id}", auth=actor).json()["attendance_request"]["id"] == s["id"]
    assert approvals.todo_count(actor) == {"count": 1}
    PermissionScope.objects.filter(person=person).delete()
    with pytest.raises(PermissionDenied):
        approvals.todo_count(actor)
    with pytest.raises(PermissionDenied):
        services.attendance_review_request_rows(actor, s["id"], {})
    with pytest.raises(PermissionDenied):
        review(actor, s)


def test_pmo_without_explicit_hr_grant_cannot_review(attendance_fixture, settings):
    from django.contrib.auth.models import Group, Permission
    from tests.granular_helpers import create_ready_actor

    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    actor, _ = create_ready_actor(settings, suffix="attendance-pmo")
    group, _ = Group.objects.get_or_create(name="PMO")
    group.permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="manage_all_projects")
    )
    actor.groups.add(group)
    with pytest.raises(PermissionDenied):
        review(actor, s)
    assert approvals.todo_count(actor)["count"] == 0


def test_submit_only_initiated_todo_never_exposes_salary_candidates(attendance_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-submit-todo")
    grant_operation(person, "annotation.submit_monthly_attendance", "self")
    f.project.role_assignments.create(role="PA", person=person)
    f.project.save()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = services.submit_monthly_attendance(
        actor,
        {
            "project_id": f.project.pk,
            "month": "2026-09",
            "rows": [f.row("PM1", role="PM"), f.row("E1"), f.row("E2")],
            "idempotency_key": str(uuid4()),
        },
    )
    task = approvals.todos(actor, tab="INITIATED")["items"][0]
    detail = approvals.todo_detail(actor, task["id"])
    assert detail["attendance_request"] is None
    assert set(detail["submitted_snapshot"]) <= {
        "project_id",
        "project_name",
        "month",
        "version",
        "initiator_name",
        "initiator_department",
    }
    with pytest.raises(PermissionDenied):
        services.attendance_review_request_rows(actor, s["id"], {})


@pytest.mark.parametrize(
    "view_scope,submit_scope,owns_project",
    [("all_except_self", "self", True), ("self", "all", False)],
)
def test_initiated_todo_unions_mixed_view_submit_without_wage_access(
    attendance_fixture, settings, client, view_scope, submit_scope, owns_project
):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import FeishuIdentity

    f = attendance_fixture
    actor, person = create_ready_actor(settings, suffix="attendance-mixed-initiated")
    if view_scope == "all_except_self":
        grant_operation(person, "annotation.view_monthly_attendance", "all")
        grant_operation(person, "annotation.view_monthly_attendance", "self", effect="deny")
    else:
        grant_operation(person, "annotation.view_monthly_attendance", view_scope)
    grant_operation(person, "annotation.submit_monthly_attendance", submit_scope)
    if owns_project:
        f.project.role_assignments.create(role="PA", person=person)
        f.project.save()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    submission = services.submit_monthly_attendance(
        actor,
        {
            "project_id": f.project.pk,
            "month": "2026-09",
            "rows": [f.row("PM1", role="PM"), f.row("E1"), f.row("E2")],
            "idempotency_key": str(uuid4()),
        },
    )
    task_id = submission["todo_id"]
    page = approvals.todos(actor, tab="INITIATED")
    assert page["count"] == 1
    assert page["items"][0]["id"] == task_id
    assert approvals.todo_count(actor)["count"] == 0
    detail = approvals.todo_detail(actor, task_id)
    assert detail["attendance_request"] is None
    assert detail["can_review"] is False
    assert detail["submitted_snapshot"]["project_id"] == f.project.pk
    assert set(detail["submitted_snapshot"]) <= {
        "project_id",
        "project_name",
        "month",
        "version",
        "initiator_name",
        "initiator_department",
    }
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    page = client.get("/api/v1/approvals/todos?tab=INITIATED")
    assert page.status_code == 200 and page.json()["count"] == 1
    assert client.get(f"/api/v1/approvals/todos/{task_id}").json()["attendance_request"] is None
    base = "/api/v1/annotation-projects/attendance"
    for path in (
        f"{base}/submissions/{submission['id']}",
        f"{base}/review-requests/{submission['id']}/rows",
        f"{base}/projects/{f.project.pk}/effective?month=2026-09",
        f"{base}/projects/{f.project.pk}/history?month=2026-09",
    ):
        assert client.get(path).status_code == 403


def test_review_scope_cannot_read_unrelated_ontime_salary_candidates(attendance_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    f = attendance_fixture
    s = f.submit()
    actor, person = create_ready_actor(settings, suffix="attendance-review-only-unrelated")
    grant_operation(person, "annotation.review_monthly_attendance", "all")
    with pytest.raises(PermissionDenied):
        services.attendance_review_request_rows(actor, s["id"], {})


def test_real_session_http_edit_and_hr_review_scope(attendance_fixture, settings, client):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import FeishuIdentity

    f = attendance_fixture
    original = f.submit()
    row = models.MonthlyAttendanceRow.objects.get(submission_id=original["id"], employee_no="E1")
    pa, pa_person = create_ready_actor(settings, suffix="attendance-http-pa")
    grant_operation(pa_person, "annotation.submit_monthly_attendance", "self")
    grant_operation(pa_person, "annotation.view_monthly_attendance", "self")
    f.project.role_assignments.create(role="PA", person=pa_person)
    f.project.save()
    hr, hr_person = create_ready_actor(settings, suffix="attendance-http-hr")
    grant_operation(hr_person, "annotation.review_monthly_attendance", "all")
    settings.SESSION_COOKIE_SECURE = False

    def login(actor):
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()

    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    login(pa)
    response = client.post(
        f"/api/v1/annotation-projects/attendance/rows/{row.pk}/edit",
        {"version": 1, "idempotency_key": str(uuid4()), "values": {"wage_days": "18"}},
        content_type="application/json",
    )
    assert response.status_code == 200
    pending = response.json()
    login(hr)
    base = "/api/v1/annotation-projects/attendance"
    assert client.get(f"{base}/projects/{f.project.pk}/effective?month=2026-09").status_code == 403
    assert client.get(f"{base}/submissions/{pending['id']}").status_code == 403
    assert client.get(f"{base}/review-requests/{pending['id']}/rows").status_code == 200
    payload = {"version": 1, "idempotency_key": str(uuid4()), "decision": "APPROVE", "reason": ""}
    assert (
        client.post(
            f"{base}/submissions/{pending['id']}/review",
            {**payload, "month": "2026-10"},
            content_type="application/json",
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{base}/submissions/{pending['id']}/review", payload, content_type="application/json"
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{base}/submissions/{pending['id']}/review", payload, content_type="application/json"
        ).status_code
        == 200
    )
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "18"
    assert ApprovalAction.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_direct_and_todo_review_race_replay_once(attendance_fixture):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    f = attendance_fixture
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    s = f.submit()
    hr = reviewer()
    task_id = s["todo_id"]
    payload = {"version": 1, "decision": "APPROVE", "reason": "", "idempotency_key": str(uuid4())}
    barrier = Barrier(2)

    def perform(todo):
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            if todo:
                return approvals.review_todo(hr, task_id, payload)["approval_status"]
            return services.review_monthly_attendance(hr, s["id"], payload)["approval_status"]
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(perform, [True, False]))
    assert results == ["APPROVED", "APPROVED"]
    assert ApprovalAction.objects.count() == 1
    assert models.EffectiveMonthlyAttendance.objects.count() == 3


def test_older_late_approval_never_overwrites_newer_effective_key(attendance_fixture):
    f = attendance_fixture
    original = f.submit()
    f.clock[0] = datetime(2026, 10, 4, tzinfo=ZoneInfo("Asia/Shanghai"))
    pending = f.submit()
    # Simulate an already imported newer effective fact, a supported ordering defense.
    newer = models.MonthlyAttendanceSubmission.objects.create(
        project=f.project,
        month="2026-09-01",
        actor=f.actor,
        submitted_at=datetime(2026, 10, 5, tzinfo=ZoneInfo("Asia/Shanghai")),
        source_kind="ROW_EDIT",
        kind="ROW_EDIT",
        intent={},
        idempotency_key=uuid4(),
        read_status="SUCCEEDED",
    )
    original_row = models.MonthlyAttendanceRow.objects.get(
        submission_id=original["id"], employee_no="E1"
    )
    row = models.MonthlyAttendanceRow.objects.create(
        submission=newer,
        ordinal=1,
        person_key=original_row.person_key,
        employee_no="E1",
        role="ANNOTATOR",
        values={"wage_days": "15"},
    )
    models.EffectiveMonthlyAttendance.objects.filter(row=original_row).update(
        row=row, values={"wage_days": "15"}, effective_at=newer.submitted_at
    )
    review(reviewer(), pending)
    assert f.effective_days("2026-09", "E1", "ANNOTATOR") == "15"
    assert f.effective_days("2026-09", "E2", "ANNOTATOR") == "20"


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_permissions_and_pairs_legacy_pending_task(attendance_fixture):
    from django.contrib.auth.models import Permission
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    f = attendance_fixture
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="review_monthly_attendance"
    )
    permission_id, ct_id = permission.pk, permission.content_type_id
    f.actor.user_permissions.add(permission)
    old = ("annotation", "0055_monthlyattendancesubmission_dispatch_status_and_more")
    new = (
        "annotation",
        "0056_remove_monthlyattendancesubmission_attendance_active_project_month_uq_and_more",
    )
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    executor.migrate([old])
    try:
        historical = executor.loader.project_state([old]).apps
        submission = historical.get_model(
            "annotation", "MonthlyAttendanceSubmission"
        ).objects.create(
            project_id=f.project.pk,
            month="2026-09-01",
            actor_id=f.actor.pk,
            submitted_at=f.clock[0],
            source_kind="ROSTER",
            intent={},
            source_snapshot={"project_name": "Attendance"},
            idempotency_key=uuid4(),
            read_status="SUCCEEDED",
            approval_status="PENDING_REVIEW",
            late=True,
            valid_count=1,
        )
        MigrationExecutor(connection).migrate([new])
        assert Permission.objects.get(pk=permission_id).content_type_id == ct_id
        assert f.actor.user_permissions.filter(pk=permission_id).exists()
        assert (
            ApprovalTask.objects.filter(
                instance__approval_type="PROJECT_MONTHLY_ATTENDANCE",
                instance__object_id=submission.pk,
                status="PENDING",
            ).count()
            == 1
        )
        upgraded = MigrationExecutor(connection).loader.project_state([new]).apps
        assert (
            upgraded.get_model("annotation", "MonthlyAttendanceSubmission")
            .objects.get(pk=submission.pk)
            .version
            == 1
        )
    finally:
        MigrationExecutor(connection).migrate(leaves)
