"""Historical imports retain real ownership and expose only recorded workflow evidence."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectStatusHistory,
    ProjectTrial,
)
from modules.annotation.schemas import ProjectHistory, ProjectOut
from modules.annotation.use_cases.quotation_queries import source_for_project
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


@pytest.fixture
def ownership(settings):
    # Transactional tests flush registrations introduced only by data migrations.
    # Restore registration in this disposable fixture, then grant each real scope.
    for code in ("pause_project_execution", "resume_project_execution"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(Project),
            codename=code,
            defaults={"name": code},
        )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="history-owner")
    other, other_person = create_ready_actor(settings, suffix="history-other")
    for current in (person, other_person):
        grant_operation(current, "annotation.view_project", "self")
        grant_operation(current, "annotation.view_project_history", "self")
        grant_operation(current, "annotation.update_project_progress", "self")
        grant_operation(current, "annotation.view_quotation", "self")
        grant_operation(current, "annotation.pause_project_execution", "self")
        grant_operation(current, "annotation.resume_project_execution", "self")
    return SimpleNamespace(
        actor=actor,
        person=person,
        other=other,
        other_person=other_person,
        customer=Customer.objects.create(
            customer_name="历史项目客户", customer_code="HISTORY", project_prefix="HISTORY"
        ),
    )


@pytest.fixture
def historical(ownership):
    project = Project.objects.create(
        project_code="SOURCE-ORIGINAL-001",
        project_name="历史导入项目",
        customer=ownership.customer,
        pm=ownership.person,
        project_origin="HISTORICAL_IMPORT",
        historical_import_metadata={
            "batch_id": 17,
            "row_key": "source-row-1",
            "source_url": "https://example.com/source",
            "source_label": "历史项目清单",
            "original_project_code": "SOURCE-ORIGINAL-001",
        },
        project_type="ORDINARY",
        is_legacy=False,
        status="OPERATING",
        commercial_workflow_version=2,
    )
    ProjectStatusHistory.objects.create(
        project=project,
        from_status="",
        to_status="OPERATING",
        changed_by_id=ownership.actor.pk,
        reason="历史项目正式导入",
    )
    return project


def test_historical_detail_has_real_source_and_no_requirement(ownership, historical):
    detail = ProjectOut.model_validate(services.project_detail(ownership.actor, historical.pk))

    assert detail.project_origin == "HISTORICAL_IMPORT"
    assert detail.historical_import_metadata == {
        "batch_id": 17,
        "row_key": "source-row-1",
        "source_url": "https://example.com/source",
        "source_label": "历史项目清单",
        "original_project_code": "SOURCE-ORIGINAL-001",
    }
    assert detail.requirement_id is None
    assert detail.requirement_name == ""
    assert detail.requirement_code is None
    assert detail.project_code == "SOURCE-ORIGINAL-001"
    assert detail.pm_id == ownership.person.pk
    assert detail.can_update_progress is True
    assert detail.execution_plan == ""


def test_historical_history_exposes_only_recorded_import_status(ownership, historical):
    history = ProjectHistory.model_validate(
        services.project_history(ownership.actor, historical.pk)
    )

    assert history.application is None
    assert history.project_origin == "HISTORICAL_IMPORT"
    assert history.historical_import_metadata["row_key"] == "source-row-1"
    assert [(item.from_status, item.to_status) for item in history.statuses] == [("", "OPERATING")]
    assert history.operations == []
    assert not ProjectInitiationRequest.objects.filter(project=historical).exists()
    assert not ProjectTrial.objects.filter(project=historical).exists()
    assert not ProjectQuote.objects.filter(project=historical).exists()


def test_historical_list_search_returns_actual_stage_evidence(ownership, historical):
    rows = services.projects(ownership.actor, search="SOURCE-ORIGINAL", status="OPERATING")

    assert rows["count"] == 1
    item = rows["items"][0]
    assert item["project_id"] == historical.pk
    assert item["project_origin"] == "HISTORICAL_IMPORT"
    assert [entry["to_status"] for entry in item["stage_history"]] == ["OPERATING"]
    assert services.projects(ownership.actor, status="TRIAL")["count"] == 0


def test_unrelated_pm_cannot_read_or_edit_historical_project(ownership, historical):
    assert services.projects(ownership.other)["items"] == []
    for read in (services.project_detail, services.project_history, services.quotation_context):
        with pytest.raises(Http404):
            read(ownership.other, historical.pk)
    with pytest.raises(Http404):
        services.update_project(ownership.other, historical.pk, {"version": 1, "remarks": "越权"})
    historical.refresh_from_db()
    assert historical.remarks == ""
    assert historical.version == 1


@pytest.mark.parametrize("scope", ["all", "all_except_self"])
def test_wider_project_scopes_keep_legacy_hidden(ownership, historical, scope):
    from modules.iam.models import PermissionScope

    PermissionScope.objects.filter(
        person=ownership.other_person, permission__codename="view_project"
    ).update(scope="all")
    if scope == "all_except_self":
        grant_operation(ownership.other_person, "annotation.view_project", "self", effect="deny")
    legacy = Project.objects.create(
        project_code="HIDDEN-LEGACY",
        project_name="仍未回填的旧项目",
        customer=ownership.customer,
        pm=ownership.person,
        is_legacy=True,
    )
    own = Project.objects.create(
        project_code="OTHER-PM-HISTORY",
        project_name="另一经理本人历史项目",
        customer=ownership.customer,
        pm=ownership.other_person,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
        status="OPERATING",
        commercial_workflow_version=2,
    )

    assert services.project_detail(ownership.other, historical.pk)["project_id"] == historical.pk
    expected = {historical.pk, own.pk} if scope == "all" else {historical.pk}
    assert {row["project_id"] for row in services.projects(ownership.other)["items"]} == expected
    with pytest.raises(Http404):
        services.project_detail(ownership.other, legacy.pk)


def test_progress_edit_preserves_source_evidence_and_original_number(ownership, historical):
    result = services.update_project(
        ownership.actor, historical.pk, {"version": 1, "remarks": "已核对历史项目"}
    )
    historical.refresh_from_db()

    assert result["remarks"] == "已核对历史项目"
    assert historical.project_code == "SOURCE-ORIGINAL-001"
    assert historical.project_origin == "HISTORICAL_IMPORT"
    assert historical.historical_import_metadata["row_key"] == "source-row-1"
    assert historical.requirement_id is None
    assert historical.version == 2


def test_authorized_basic_edit_preserves_historical_source(ownership, historical):
    grant_operation(ownership.other_person, "annotation.view_project", "all")
    grant_operation(ownership.other_person, "annotation.edit_project_basics", "all")

    result = services.update_project(
        ownership.other,
        historical.pk,
        {"version": 1, "project_name": "核实后的历史项目名称"},
    )

    assert result["project_name"] == "核实后的历史项目名称"
    assert result["project_code"] == "SOURCE-ORIGINAL-001"
    assert result["project_origin"] == "HISTORICAL_IMPORT"
    assert result["historical_import_metadata"]["row_key"] == "source-row-1"


@pytest.mark.parametrize(
    "change",
    [
        {"project_origin": "NATIVE"},
        {"historical_import_metadata": {"row_key": "replaced"}},
        {"project_code": "RENUMBERED"},
    ],
)
def test_project_edit_rejects_changes_to_import_identity(ownership, historical, change):
    with pytest.raises(HttpError) as error:
        services.update_project(ownership.actor, historical.pk, {"version": 1, **change})
    assert error.value.status_code == 422
    historical.refresh_from_db()
    assert historical.project_origin == "HISTORICAL_IMPORT"
    assert historical.project_code == "SOURCE-ORIGINAL-001"
    assert historical.historical_import_metadata["row_key"] == "source-row-1"
    assert historical.version == 1


def test_historical_reassignment_revokes_previous_pm_visibility(ownership, historical):
    grant_operation(ownership.other_person, "annotation.view_project", "all")
    grant_operation(ownership.other_person, "annotation.reassign_project", "all")

    result = services.reassign_project(
        ownership.other,
        historical.pk,
        {"version": 1, "pm_id": ownership.other_person.pk, "reason": "负责人调整"},
    )

    assert result["pm_id"] == ownership.other_person.pk
    assert result["project_origin"] == "HISTORICAL_IMPORT"
    assert result["historical_import_metadata"]["row_key"] == "source-row-1"
    with pytest.raises(Http404):
        services.project_detail(ownership.actor, historical.pk)


def test_historical_pause_resume_uses_current_lifecycle_without_fake_predecessors(
    ownership, historical
):
    for version, action, target in ((1, "PAUSE", "PAUSED"), (2, "RESUME", "OPERATING")):
        result = services.project_delivery_action(
            ownership.actor,
            historical.pk,
            {"version": version, "action": action, "reason": "正常维护"},
        )
        assert result["project_status"] == target
    assert list(historical.status_history.values_list("to_status", flat=True)) == [
        "OPERATING",
        "PAUSED",
        "OPERATING",
    ]
    assert not ProjectInitiationRequest.objects.filter(project=historical).exists()
    assert not ProjectTrial.objects.filter(project=historical).exists()
    assert not ProjectQuote.objects.filter(project=historical).exists()


def test_historical_quotation_context_is_readable_but_not_eligible(ownership, historical):
    context = services.quotation_context(ownership.actor, historical.pk)

    assert context["source"]["requirement_id"] is None
    assert context["source"]["requirement_name"] == ""
    assert context["source"]["initiation_id"] is None
    assert context["source"]["trial_id"] is None
    assert context["eligible"] is False
    assert context["capabilities"]["can_create"] is False
    assert context["latest_quote"] is None
    assert context["history"] == []


def test_preflight_accepts_explicit_historical_origin_but_still_reports_legacy(
    ownership, historical
):
    legacy = Project.objects.create(
        project_code="UNRESOLVED-LEGACY",
        project_name="缺关联旧项目",
        customer=ownership.customer,
        pm=ownership.person,
        is_legacy=True,
    )

    report = services.project_v1_preflight()

    project_issues = [row for row in report["issues"] if row["table"] == "project"]
    assert project_issues == [
        {
            "table": "project",
            "issue": "legacy_project_backfill",
            "count": 1,
            "ids": [legacy.pk],
        }
    ]


def test_history_without_initiation_returns_no_application(ownership):
    from modules.annotation.models import ProjectRequirement

    requirement = ProjectRequirement.objects.create(
        customer=ownership.customer, name="已有项目需求", is_legacy=False
    )
    project = Project.objects.create(
        project_code="HISTORY-NO-APPLICATION",
        project_name="未提供立项资料的项目",
        customer=ownership.customer,
        requirement=requirement,
        pm=ownership.person,
        is_legacy=False,
        status="OPERATING",
    )

    history = services.project_history(ownership.actor, project.pk)

    assert history["application"] is None
    assert history["statuses"] == []
    assert history["operations"] == []


def test_quotation_source_tolerates_missing_requirement_without_fabricating_evidence():
    # Legacy is the legal pre-migration null-requirement fixture. This projection
    # must tolerate missing relations; access controls still hide legacy projects.
    customer = Customer.objects.create(customer_name="历史来源客户")
    pm = Person.objects.create(employee_no="HISTORY-SOURCE-PM", name="来源负责人")
    project = Project.objects.create(
        project_code="HISTORY-SOURCE-001",
        project_name="历史来源投影",
        customer=customer,
        pm=pm,
        is_legacy=True,
        status="OPERATING",
    )

    source = source_for_project(project)

    assert source["requirement_id"] is None
    assert source["requirement_name"] == ""
    assert source["requirement_code"] is None
    assert source["requirement_pricing_method"] == ""
    assert source["initiation_id"] is None
    assert source["initiation_status"] is None
    assert source["trial_id"] is None
    assert source["trial_result"] == ""


def test_historical_import_does_not_grant_attendance_project_selection(ownership, historical):
    query = {"search": "SOURCE-ORIGINAL-001"}
    assert services.monthly_attendance_projects(ownership.actor, query)["items"] == []
    assert services.monthly_attendance_projects(ownership.other, query)["items"] == []

    grant_operation(ownership.person, "annotation.view_monthly_attendance", "self")
    grant_operation(ownership.person, "annotation.submit_monthly_attendance", "self")

    assert services.monthly_attendance_projects(ownership.actor, query)["items"] == [
        {
            "project_id": historical.pk,
            "project_code": "SOURCE-ORIGINAL-001",
            "project_name": "历史导入项目",
            "can_submit": True,
            "can_read": True,
        }
    ]
    assert services.monthly_attendance_projects(ownership.other, query)["items"] == []


def test_attendance_batch_preview_matches_historical_source_code_with_real_permissions(
    ownership, historical, monkeypatch
):
    from ninja.testing import TestClient

    from modules.annotation.attendance_api import router
    from modules.annotation.models import EffectiveMonthlyAttendance, MonthlyAttendanceSubmission
    from modules.integration import services as integration

    for code in ("view_monthly_attendance", "submit_monthly_attendance"):
        grant_operation(ownership.person, "annotation." + code, "self")
    month = services.monthly_attendance_capabilities(ownership.actor)["selectable_months"][0]
    locator = integration.ProjectTableLocator("SHEETS", "history-attendance", "tab")

    def source(project_name):
        return integration.ProjectTableSnapshot(
            integration.ATTENDANCE_COLUMNS,
            (
                integration.ProjectTableRow(
                    "",
                    {
                        "员工编号": ownership.person.employee_no,
                        "成员": ownership.person.name,
                        "员工类型（线上/线下）": "线上",
                        "工资天数": "1",
                        "出勤总天数": "1",
                        "项目编号": "SOURCE-ORIGINAL-001",
                        "项目名称": project_name,
                    },
                    source_row=4,
                ),
            ),
            True,
            "SOURCE",
            (),
            revision="1",
            content_digest="e" * 64,
        )

    current = [source("源表旧名称")]
    monkeypatch.setattr(integration, "resolve_project_table_source", lambda _: locator)
    monkeypatch.setattr(integration, "read_attendance_sheet_source", lambda _: current[0])

    def payload():
        return {
            "month": month,
            "source_url": "https://tenant.feishu.cn/sheets/history-attendance?sheet=tab",
            "idempotency_key": str(uuid4()),
        }

    with pytest.raises(PermissionDenied):
        services.create_attendance_batch(ownership.other, payload())

    # ATT-074 (fd8cd8da): the source code still locates the historical project, but a
    # source name other than its current name is a row error and is skipped.
    stale = services.create_attendance_batch(ownership.actor, payload())
    assert services.read_attendance_batch(stale["id"]) == {
        "id": stale["id"],
        "read_status": "FAILED",
        "error_code": "no_valid_rows",
    }
    detail = services.attendance_batch_detail(ownership.actor, stale["id"])
    assert detail["valid_count"] == 0 and detail["error_count"] == 1
    assert detail["projects"][0]["project_id"] == historical.pk
    assert detail["projects"][0]["source_project_names"] == ["源表旧名称"]
    assert detail["projects"][0]["name_mismatch"] is True
    rows = services.attendance_batch_rows(ownership.actor, stale["id"], {})["items"]
    assert [row["errors"] for row in rows] == [["project_mismatch:project_name"]]

    current[0] = source("历史导入项目")
    batch = services.create_attendance_batch(ownership.actor, payload())
    assert services.read_attendance_batch(batch["id"])["read_status"] == "SUCCEEDED"

    response = TestClient(router).post(
        f"/attendance/batches/{batch['id']}/preview",
        json={"version": batch["version"]},
        auth=ownership.actor,
    )

    assert response.status_code == 200
    preview = response.json()
    assert preview["valid_count"] == 1 and preview["error_count"] == 0
    assert preview["projects"][0]["project_id"] == historical.pk
    assert preview["projects"][0]["project_code"] == "SOURCE-ORIGINAL-001"
    assert preview["projects"][0]["source_project_names"] == ["历史导入项目"]
    assert preview["projects"][0]["name_mismatch"] is False
    assert not MonthlyAttendanceSubmission.objects.exists()
    assert not EffectiveMonthlyAttendance.objects.exists()
