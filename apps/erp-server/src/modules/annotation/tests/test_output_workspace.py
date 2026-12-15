from datetime import UTC, date
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ninja.errors import HttpError
from ninja.testing import TestClient

from modules.annotation import services
from modules.annotation.attendance_scope_api import router as attendance_router
from modules.annotation.models import (
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    Project,
    ProjectOutputConfiguration,
)
from modules.annotation.output_api import router
from modules.hr.models import Person
from modules.integration.dto.project_tables import ProjectTableRow, ProjectTableSnapshot
from modules.integration.use_cases.project_tables import OUTPUT_COLUMNS


def test_workspace_includes_unconfigured_and_uses_summary(sync_fixture):
    f = sync_fixture
    f.sync([f.row(), f.row(人员类型="项目汇总", 工号="", 姓名="", 产出量="20")])
    empty = Project.objects.create(
        project_code="ZERO", project_name="Empty", customer=f.project.customer, pm=f.person
    )
    response = TestClient(router).get(
        "/output-workspace?date_from=2026-10-10&date_to=2026-10-10", auth=f.actor
    )
    assert response.status_code == 200
    rows = {r["project_id"]: r for r in response.json()["items"]}
    assert rows[f.project.pk]["summary"]["totals"]["output_quantity"] == "20.000000"
    assert rows[f.project.pk]["person_entry_count"] == 1
    assert rows[empty.pk]["summary"]["totals"] == {}
    assert rows[empty.pk]["pending_quantity"] is None
    assert rows[empty.pk]["can_sync"] is False


def test_workspace_source_only_does_not_leak_facts(output_fixture):
    f = output_fixture
    editor = f.actor
    editor.user_permissions.clear()
    editor.user_permissions.add(
        Permission.objects.get(
            codename="manage_project_output_configuration", content_type__app_label="annotation"
        )
    )
    response = TestClient(router).get("/output-workspace", auth=editor)
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["can_edit_source"] is True
    assert row["can_view_output"] is False
    assert row["summary"] is None and row["person_entry_count"] is None


def test_granular_source_editor_has_independent_ui_capability(output_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import BusinessPermissionCutover

    actor, person = create_ready_actor(settings, suffix="workspace-source-editor")
    grant_operation(person, "annotation.manage_project_output_configuration", "all")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    caps = services.capabilities(actor)
    assert caps["operations"]["annotation.manage_project_output_configuration"] is True
    assert caps["operations"]["annotation.view_project"] is False
    assert caps["operations"]["annotation.view_project_output"] is False
    row = services.output_workspace(actor, {})["items"][0]
    assert row["can_edit_source"] is True
    assert row["summary"] is None


def test_mapping_preview_is_not_confirmation_and_save_freezes(output_fixture, monkeypatch):
    f = output_fixture
    from modules.annotation.use_cases import output_sources

    snapshot = ProjectTableSnapshot(
        tuple(
            "实际产量" if key == "产出量" else "职务" if key == "项目角色" else key
            for key in OUTPUT_COLUMNS
        ),
        (),
        True,
        "SCHEMA",
        (),
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    data = dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc1?sheet=tab1")
    response = TestClient(router).post(
        f"/projects/{f.project.pk}/output-config/preview", json=data, auth=f.actor
    )
    assert response.status_code == 200
    preview = response.json()
    assert preview["suggested_mapping"] == {"产出量": "实际产量", "项目角色": "职务"}
    assert preview["field_mapping"] == {}
    assert not ProjectOutputConfiguration.objects.filter(project=f.project).exists()
    with pytest.raises(HttpError):
        f.configure(field_mapping={"产出量": "实际产量"})
    saved = f.configure(
        field_mapping={"产出量": "实际产量", "项目角色": "职务"}, mapping_confirmed=True
    )
    assert saved["field_mapping"] == {"产出量": "实际产量", "项目角色": "职务"}
    assert "产出量" not in saved["missing_columns"]
    from modules.annotation.use_cases.output_sources import _state

    assert (
        _state(ProjectOutputConfiguration.objects.get(project=f.project))["field_mapping"]
        == saved["field_mapping"]
    )


@pytest.mark.parametrize(
    "mapping",
    [
        {"产出量": "不存在"},
        {"产出量": "实际产量", "有效产出量": "实际产量"},
        {"身份证": "实际产量"},
    ],
)
def test_invalid_mapping_preserves_source(output_fixture, mapping):
    f = output_fixture
    original = f.configure()
    with pytest.raises(HttpError):
        f.configure(version=1, field_mapping=mapping, mapping_confirmed=True)
    assert services.project_output_configuration(f.actor, f.project.pk) == original


def attendance_grant(actor, code="view_monthly_attendance"):
    permission = Permission.objects.get(content_type__app_label="annotation", codename=code)
    actor.user_permissions.add(permission)
    return permission


def saved_month_change(f, month, status="APPLIED"):
    return AttendanceMonthChange.objects.create(
        month=month,
        actor=f.actor,
        status=status,
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
    )


def test_attendance_list_current_effective_projection(output_fixture):
    f = output_fixture
    attendance_grant(f.actor)
    month = AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, 10, 1))
    change = saved_month_change(f, month)
    removed_person = Person.objects.create(name="Removed")
    rows = []
    for ordinal, (person, removed) in enumerate(((f.person, False), (removed_person, True)), 1):
        row = AttendanceMonthRow.objects.create(
            change=change,
            ordinal=ordinal,
            project=f.project,
            person=person,
            action="REMOVE" if removed else "UPSERT",
            values={"attendance_days": "4"},
        )
        AttendanceMonthEffective.objects.create(
            month=month,
            project=f.project,
            person=person,
            row=row,
            values=row.values,
            submitted_at=change.submitted_at,
            effective_at=change.submitted_at,
            is_removed=removed,
        )
        rows.append(row.pk)
    response = TestClient(attendance_router).get(
        f"/attendance/months/{month.pk}/effective?target_type=PROJECT&target_id={f.project.pk}",
        auth=f.actor,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["total"] == 1
    assert [(r["row_id"], r["values"]["attendance_days"]) for r in result["items"]] == [
        (rows[0], "4")
    ]


def test_workspace_query_count_does_not_grow_per_project(sync_fixture, settings):
    from tests.granular_helpers import create_ready_actor, grant_operation

    from modules.iam.models import BusinessPermissionCutover

    f = sync_fixture
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    for code in (
        "view_project_output",
        "sync_project_output",
        "bypass_project_output_backfill",
        "view_project_output_configuration",
        "manage_project_output_configuration",
    ):
        grant_operation(f.person, "annotation." + code, "self")
    # PA output reads come from project member delegation, which only applies to
    # non-legacy projects; those require a PM, so another person owns the projects.
    _, manager = create_ready_actor(settings, suffix="workspace-pm")
    f.project.pm = manager
    f.project.is_legacy = False
    f.project.project_origin = "HISTORICAL_IMPORT"
    f.project.save(update_fields=["pm", "is_legacy", "project_origin"])
    f.project.role_assignments.create(role="PA", person=f.person)
    f.sync([f.row()])
    with CaptureQueriesContext(connection) as initial:
        one = services.output_workspace(
            f.actor, {"date_from": date(2026, 10, 10), "date_to": date(2026, 10, 10)}
        )
    for i in range(8):
        project = Project.objects.create(
            project_code=f"BATCH-{i}",
            project_name=f"Batch {i}",
            customer=f.project.customer,
            pm=manager,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
        )
        project.role_assignments.create(role="PA", person=f.person)
    with CaptureQueriesContext(connection) as expanded:
        many = services.output_workspace(
            f.actor, {"date_from": date(2026, 10, 10), "date_to": date(2026, 10, 10)}
        )
    assert many["count"] == one["count"] + 8
    assert len(expanded) <= len(initial) + 1
    assert all(row["can_view_output"] and row["can_sync_permission"] for row in many["items"])


def test_workspace_date_search_pagination_and_latest_success(sync_fixture, monkeypatch):
    from datetime import datetime

    f = sync_fixture
    good = f.sync([f.row(产出量="0", 有效产出量=None)])
    bad = f.job()
    bad.status = "FAILED"
    bad.finished_at = timezone.now()
    bad.save()
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 10, 9, 17, tzinfo=UTC))
    page = services.output_workspace(f.actor, {"search": f.person.name})
    assert page["date_from"] == date(2026, 10, 10)
    row = page["items"][0]
    assert row["latest_job"]["id"] == bad.pk
    assert row["last_successful_collection_at"] == good.finished_at
    assert row["summary"]["totals"]["output_quantity"] == "0.000000"
    assert row["summary"]["totals"]["effective_quantity"] == "0.000000"
    assert services.output_workspace(f.actor, {"sync_status": "FAILED", "limit": 1})["count"] == 1
    assert services.output_workspace(f.actor, {"offset": 1})["items"] == []
    assert (
        services.output_workspace(
            f.actor, {"date_from": date(2026, 10, 11), "date_to": date(2026, 10, 11)}
        )["items"][0]["person_entry_count"]
        == 0
    )
    with pytest.raises(HttpError):
        services.output_workspace(
            f.actor, {"date_from": date(2026, 10, 12), "date_to": date(2026, 10, 10)}
        )
    assert row["can_sync"] is True
    bad.status = "QUEUED"
    bad.save()
    assert services.output_workspace(f.actor, {})["items"][0]["can_sync"] is False


def test_sync_only_workspace_permission_does_not_grant_view(output_fixture):
    f = output_fixture
    f.actor.user_permissions.clear()
    f.actor.user_permissions.add(
        Permission.objects.get(codename="sync_project_output", content_type__app_label="annotation")
    )
    row = services.output_workspace(f.actor, {})["items"][0]
    assert row["can_sync_permission"] is True
    assert row["can_view_output"] is False
    assert row["summary"] is None and row["latest_job"] is None


def test_mapping_uses_frozen_snapshot_filters_unknown_fields_and_old_jobs_work(
    sync_fixture, monkeypatch
):
    from modules.annotation.models import ProjectOutputError, ProjectOutputFact
    from modules.annotation.use_cases import output_sources

    f = sync_fixture
    headers = tuple("实际产量" if key == "产出量" else key for key in OUTPUT_COLUMNS) + ("身份证",)
    snapshot = ProjectTableSnapshot(
        headers,
        (
            ProjectTableRow(
                "",
                {
                    "工号": f.person.employee_no,
                    "日期": "2026-10-10",
                    "姓名": f.person.name,
                    "出勤工时": "8",
                    "工作类型": "标注",
                    "实际产量": "7",
                    "身份证": "SECRET",
                    "项目名称": f.project.project_name,
                },
            ),
        ),
        True,
        "SOURCE",
        (),
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    f.configure(version=1, field_mapping={"产出量": "实际产量"}, mapping_confirmed=True)
    f.config.refresh_from_db()
    job = f.job()
    # Mutation proves execution consults frozen job mapping, not the live configuration field.
    ProjectOutputConfiguration.objects.filter(project=f.project).update(field_mapping={})
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
    fact = ProjectOutputFact.objects.get(project=f.project)
    assert str(fact.output_quantity) == "7.000000"
    assert "身份证" not in fact.raw_fields and "实际产量" not in fact.raw_fields
    snapshot = ProjectTableSnapshot(
        headers,
        (
            ProjectTableRow(
                "",
                {
                    "工号": f.person.employee_no,
                    "日期": "2026-10-10",
                    "姓名": f.person.name,
                    "出勤工时": "8",
                    "工作类型": "标注",
                    "实际产量": "bad",
                    "身份证": "SECRET",
                    "项目名称": f.project.project_name,
                },
            ),
        ),
        True,
        "SOURCE",
        (),
    )
    bad = f.job()
    services.execute_output_sync(bad.pk)
    assert "SECRET" not in str(
        list(ProjectOutputError.objects.filter(job=bad).values("raw_fields"))
    )
    old = f.job()
    old.frozen_source.pop("field_mapping")
    old.save()
    snapshot = ProjectTableSnapshot(tuple(OUTPUT_COLUMNS), (f.row(产出量="3"),), True, "SOURCE", ())
    services.execute_output_sync(old.pk)
    old.refresh_from_db()
    assert old.status == "SUCCEEDED"


def test_preview_canonical_priority_and_ambiguous_headers(output_fixture, monkeypatch):
    from modules.annotation.use_cases import output_sources

    f = output_fixture

    def preview(headers, mapping=None):
        monkeypatch.setattr(
            output_sources.integration,
            "read_project_table_source",
            lambda *a, **kw: ProjectTableSnapshot(headers, (), True, "SCHEMA", ()),
        )
        return services.preview_output_source(
            f.actor,
            f.project.pk,
            dict(
                version=0,
                table_url="https://tenant.feishu.cn/sheets/doc1?sheet=tab1",
                field_mapping=mapping or {},
            ),
        )

    assert preview(("产出量", "实际产量"))["suggested_mapping"] == {}
    with pytest.raises(HttpError):
        preview(("产出量", "实际产量"), {"产出量": "实际产量"})
    with pytest.raises(HttpError):
        preview(("实际产量", "实际产量"), {"产出量": "实际产量"})


def test_attendance_submit_only_can_read_metadata_not_effective_rows(output_fixture):
    f = output_fixture
    f.actor.user_permissions.clear()
    attendance_grant(f.actor, "submit_monthly_attendance")
    month = AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, 10, 1))
    assert services.attendance_month_detail(f.actor, month.pk)["totals"] is None
    with pytest.raises(PermissionDenied):
        services.attendance_month_effective(f.actor, month.pk, {})


def test_attendance_history_is_not_rewritten_by_a_new_online_version(output_fixture):
    f = output_fixture
    attendance_grant(f.actor)
    month = AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, 10, 1))
    old, current, pending = (
        saved_month_change(f, month, status)
        for status in (
            "APPLIED",
            "APPLIED",
            "PENDING_REVIEW",
        )
    )
    for change in (old, current, pending):
        AttendanceMonthRow.objects.create(
            change=change, project=f.project, person=f.person, ordinal=1
        )
    page = services.attendance_month_changes(f.actor, month.pk, {})
    assert page["total"] == 3
    assert [(r["id"], r["status"], r["is_replaced"]) for r in page["items"]] == [
        (pending.pk, "PENDING_REVIEW", False),
        (current.pk, "APPLIED", False),
        (old.pk, "APPLIED", True),
    ]
    old.refresh_from_db()
    assert (old.status, old.version) == ("APPLIED", 1)


@pytest.mark.parametrize(
    "scope,expected",
    [("self", {"OUT-1"}), ("all_except_self", {"OTHER"}), ("all", {"OUT-1", "OTHER"})],
)
def test_workspace_scopes_and_revocation(output_fixture, monkeypatch, scope, expected):
    from modules.annotation.use_cases import output_workspace as workspace
    from modules.annotation.use_cases.output_access import VIEW

    f = output_fixture
    Project.objects.create(project_code="OTHER", project_name="Other", customer=f.project.customer)
    auth = {"scopes": {VIEW: scope}, "person_id": f.person.pk, "granular": True}
    monkeypatch.setattr(workspace, "output_authorization", lambda *a, **kw: auth)
    assert {r["project_code"] for r in services.output_workspace(f.actor, {})["items"]} == expected
    auth["scopes"] = {}
    with pytest.raises(PermissionDenied):
        services.output_workspace(f.actor, {})


def test_attendance_month_workspace_limits_owner_scope_and_query_count(output_fixture):
    f = output_fixture
    permission = attendance_grant(f.actor)
    own = AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, 10, 1))
    other = Person.objects.create(name="Other owner")
    AttendanceMonth.objects.create(owner_pm=other, month=own.month)
    with CaptureQueriesContext(connection) as before:
        page = services.attendance_months(f.actor, {})
    assert [r["id"] for r in page["items"]] == [own.pk]
    assert services.attendance_months(f.actor, {"owner_pm_id": other.pk})["total"] == 0
    for number in range(1, 7):
        AttendanceMonth.objects.create(owner_pm=f.person, month=date(2026, number, 1))
    with CaptureQueriesContext(connection) as after:
        expanded = services.attendance_months(f.actor, {})
    assert expanded["total"] == 7
    assert len(after) <= len(before) + 1
    f.actor.user_permissions.remove(permission)
    with pytest.raises(PermissionDenied):
        services.attendance_months(f.actor, {})


def test_workspace_counts_blank_output_as_zero_without_marking_totals_incomplete(sync_fixture):
    f = sync_fixture
    f.sync(
        [f.row(产出量="0", 有效产出量="2"), f.row(日期="2026-10-11", 产出量=None, 有效产出量="3")]
    )
    query = {"date_from": date(2026, 10, 10), "date_to": date(2026, 10, 11)}
    item = services.output_workspace(f.actor, query)["items"][0]
    assert item["summary"] == services.output_summary(f.actor, f.project.pk, query)
    assert item["summary"]["totals"]["output_quantity"] == "0.000000"
    assert item["incomplete_metrics"] == []


def test_workspace_marks_removed_output_incomplete_until_effective_quantity_is_accepted(
    sync_fixture,
):
    from modules.annotation.tests.test_output_effective_policy import accepted

    f = sync_fixture
    row = f.row(产出量="", 有效产出量="4")
    assert f.sync([row]).status == "SUCCEEDED"
    values = {k: v for k, v in row.values.items() if k != "产出量"}
    assert f.sync([ProjectTableRow("", values)], headers=tuple(values)).status == "SUCCEEDED"
    query = {"date_from": date(2026, 10, 10), "date_to": date(2026, 10, 10)}
    item = services.output_workspace(f.actor, query)["items"][0]
    assert item["summary"]["totals"] == {"attendance_hours": "8.000000"}
    assert "output_quantity" in item["incomplete_metrics"]
    assert "effective_quantity" in item["incomplete_metrics"]
    accepted(f)
    item = services.output_workspace(f.actor, query)["items"][0]
    assert item["incomplete_metrics"] == ["output_quantity"]
    assert item["summary"]["totals"]["effective_quantity"] == "4"


def test_workspace_orders_newest_first_with_project_id_tiebreaker_across_pages_and_search(
    output_fixture,
):
    from datetime import datetime

    f = output_fixture
    nov = Project.objects.create(
        project_code="C0015202611150001",
        project_name="十一月采集项目",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_first = Project.objects.create(
        project_code="C0015202612050001",
        project_name="十二月同刻项目甲",
        customer=f.project.customer,
        pm=f.person,
    )
    dec_second = Project.objects.create(
        project_code="C0015202612050002",
        project_name="十二月同刻项目乙",
        customer=f.project.customer,
        pm=f.person,
    )
    older_higher_id = Project.objects.create(
        project_code="C0015202610280001",
        project_name="十月补录采集项目",
        customer=f.project.customer,
        pm=f.person,
    )
    Project.objects.filter(pk=f.project.pk).update(
        created_at=datetime(2026, 10, 27, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=older_higher_id.pk).update(
        created_at=datetime(2026, 10, 28, 8, 0, tzinfo=UTC)
    )
    Project.objects.filter(pk=nov.pk).update(created_at=datetime(2026, 11, 15, 10, 0, tzinfo=UTC))
    same_time = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)
    Project.objects.filter(pk__in=(dec_first.pk, dec_second.pk)).update(created_at=same_time)

    expected_ids = [dec_second.pk, dec_first.pk, nov.pk, older_higher_id.pk, f.project.pk]
    client = TestClient(router)
    default_resp = client.get("/output-workspace?search=&offset=0&limit=20", auth=f.actor)
    assert default_resp.status_code == 200
    assert default_resp.json()["count"] == 5
    assert [row["project_id"] for row in default_resp.json()["items"]] == expected_ids

    paged_ids = []
    for offset in (0, 2, 4):
        resp = client.get(f"/output-workspace?search=&offset={offset}&limit=2", auth=f.actor)
        assert resp.status_code == 200
        assert resp.json()["count"] == 5
        paged_ids.extend(row["project_id"] for row in resp.json()["items"])
    assert paged_ids == expected_ids

    search_p1 = client.get("/output-workspace?search=项目&offset=0&limit=2", auth=f.actor)
    search_p2 = client.get("/output-workspace?search=项目&offset=2&limit=2", auth=f.actor)
    assert search_p1.status_code == 200 and search_p2.status_code == 200
    assert search_p1.json()["count"] == 4
    assert [row["project_id"] for row in search_p1.json()["items"] + search_p2.json()["items"]] == [
        dec_second.pk,
        dec_first.pk,
        nov.pk,
        older_higher_id.pk,
    ]
