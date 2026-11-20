"""Real permission, persistence and concurrent-version boundaries for weekly reports."""

from datetime import UTC, date, datetime

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectRoleAssignment,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(settings):
    pm, person = create_ready_actor(settings, suffix="operating-pm")
    other, other_person = create_ready_actor(settings, suffix="operating-other")
    pmo, _ = create_ready_actor(settings, suffix="operating-pmo")
    for user in (pm, other):
        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="annotation",
                codename__in=("view_project", "change_project"),
            )
        )
    pmo.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="manage_all_projects")
    )
    customer = Customer.objects.create(customer_code="OW", customer_name="周报客户")
    project = Project.objects.create(
        project_code="OW1",
        project_name="周报项目一",
        status="OPERATING",
        customer=customer,
        pm=person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    foreign = Project.objects.create(
        project_code="OW2",
        project_name="周报项目二",
        status="OPERATING",
        customer=customer,
        pm=other_person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    return pm, person, other, other_person, pmo, project, foreign


def payload(project, **changes):
    return {
        "project_id": project.pk,
        "idempotency_key": "initial",
        "checked_quantity": "12.3400000000001",
        "subsidy": "0",
        "extra_cost": "-2.5",
        "deviation": "无偏差",
        "measures": "持续核对",
        **changes,
    }


def add_actual_week_source(actor, project, day=None):
    """Explicit eligibility for tests of valid submissions; shared setup stays empty."""
    from modules.annotation.use_cases.operations.access import current_week

    day = day or current_week()[0]
    config, _ = ProjectOutputConfiguration.objects.get_or_create(
        project=project,
        defaults={
            "updated_by": actor,
            "logical_source_id": "weekly-test-source",
            "source_status": "CONFIGURED",
        },
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        status="SUCCEEDED",
        date_from=day,
        date_to=day,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
    )
    return ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        source_record_key=f"weekly-test:{day}",
        business_key=f"weekly-test:{day}",
        person_key="weekly-test-person",
        work_date=day,
        work_type="标注",
        record_kind="DETAIL",
        attendance_hours=1,
    )


def test_report_service_exists():
    assert callable(getattr(services, "create_operating_report", None))


def test_first_submission_current_shanghai_week_and_idempotency(setup, monkeypatch):
    pm, _, _, _, _, project, _ = setup
    monkeypatch.setattr(
        "django.utils.timezone.now", lambda: datetime(2026, 10, 22, 16, 30, tzinfo=UTC)
    )
    add_actual_week_source(pm, project)
    first = services.create_operating_report(pm, payload(project))
    assert str(first["week_start"]) == "2026-10-23"
    assert str(first["week_end"]) == "2026-10-29"
    assert first["checked_quantity"] == "12.3400000000001"
    assert first["plan_quantity"] is None
    assert first["output_value"] is None
    assert services.create_operating_report(pm, payload(project))["id"] == first["id"]
    with pytest.raises(HttpError) as duplicate:
        services.create_operating_report(pm, payload(project, idempotency_key="different"))
    assert duplicate.value.status_code == 409
    with pytest.raises(HttpError) as mismatch:
        services.create_operating_report(pm, payload(project, subsidy="1"))
    assert mismatch.value.status_code == 409


def test_partial_update_preserves_first_submission_and_independent_comment(setup):
    pm, _, _, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    first = services.create_operating_report(pm, payload(project))
    changed = services.update_operating_report(
        pm, first["id"], {"version": 1, "remarks": "更新说明"}
    )
    assert changed["first_submitted_at"] == first["first_submitted_at"]
    assert changed["checked_quantity"] == first["checked_quantity"]
    assert changed["version"] == 2
    commented = services.comment_operating_report(
        pmo, first["id"], {"version": 0, "comment": "关注交付"}
    )
    assert commented["version"] == 2
    assert commented["comment_version"] == 1
    assert commented["pmo_comment"] == "关注交付"
    assert commented["audit"][0]["actor_id"] == pmo.pk
    with pytest.raises(HttpError) as stale:
        services.update_operating_report(pm, first["id"], {"version": 1, "remarks": "覆盖"})
    assert stale.value.status_code == 409
    with pytest.raises(HttpError) as stale_comment:
        services.comment_operating_report(pmo, first["id"], {"version": 0, "comment": "覆盖"})
    assert stale_comment.value.status_code == 409


def test_true_pm_only_and_reassignment_revokes_existing_report(setup):
    pm, person, other, other_person, pmo, project, foreign = setup
    add_actual_week_source(pm, project)
    add_actual_week_source(other, foreign)
    ProjectRoleAssignment.objects.create(project=foreign, person=person, role="PA")
    foreign.mentor_pm = person
    foreign.save(update_fields=["mentor_pm"])
    with pytest.raises((Http404, PermissionDenied)):
        services.create_operating_report(pm, payload(foreign))
    first = services.create_operating_report(pmo, payload(project))
    assert first["audit"][0]["actor_id"] == pmo.pk
    assert services.operating_report_page(pm)["total"] == 1
    assert services.operating_report_page(other)["total"] == 0
    with pytest.raises(PermissionDenied):
        services.comment_operating_report(pm, first["id"], {"version": 0, "comment": "越权"})
    project.pm = other_person
    project.save(update_fields=["pm"])
    with pytest.raises((Http404, PermissionDenied)):
        services.operating_report_detail(pm, first["id"])
    assert services.operating_report_detail(other, first["id"])["can_edit"] is True


@pytest.mark.parametrize(
    "changes",
    [
        {"checked_quantity": None},
        {"checked_quantity": "NaN"},
        {"subsidy": "Infinity"},
        {"extra_cost": True},
        {"measures": "  "},
        {"deviation": ""},
        {"week_start": "2020-01-03"},
        {"profit": "100"},
        {"checked_quantity": "1e999999999"},
        {"checked_quantity": "1e-999999999"},
        {"checked_quantity": "9" * 257},
        {"subsidy": "1e257"},
        {"extra_cost": "1e-257"},
    ],
)
def test_invalid_input_never_creates_report(setup, changes):
    from modules.audit.models import BusinessOperation

    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    with pytest.raises(HttpError) as error:
        services.create_operating_report(pm, payload(project, **changes))
    assert error.value.status_code == 422
    assert services.operating_report_page(pm)["total"] == 0
    failed = BusinessOperation.objects.get(action="operating_report.failed")
    assert failed.actor_id == pm.pk
    assert failed.after == {
        "operation": "CREATE",
        "reason_code": "VALIDATION_FAILED",
        "project_id": project.pk,
        "report_id": None,
    }


def test_historical_edit_allowed_but_new_create_is_current_week(setup):
    from modules.annotation.models import OperatingWeeklyReport

    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    first = services.create_operating_report(pm, payload(project))
    OperatingWeeklyReport.objects.filter(pk=first["id"]).update(week_start=date(2025, 12, 26))
    changed = services.update_operating_report(pm, first["id"], {"version": 1, "subsidy": "1"})
    assert changed["week_start"] == date(2025, 12, 26)
    current = services.create_operating_report(pm, payload(project, idempotency_key="current"))
    assert current["id"] != first["id"]


def test_finance_dedicated_permission_is_read_only(setup, settings):
    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    first = services.create_operating_report(pm, payload(project))
    finance, _ = create_ready_actor(settings, suffix="operating-finance")
    finance.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="view_operating_finance"
        )
    )
    detail = services.operating_report_detail(finance, first["id"])
    assert detail["can_edit"] is False
    assert detail["can_comment"] is False
    assert services.operating_capabilities(finance)["is_finance"] is True
    with pytest.raises(PermissionDenied):
        services.update_operating_report(finance, first["id"], {"version": 1, "subsidy": "10"})


def test_pending_detail_keeps_cached_value_price_and_calculation_snapshot(setup, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation.models import OperatingWeeklyReport
    from modules.annotation.use_cases.operations import sources

    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    created = services.create_operating_report(pm, payload(project))
    computed_at = timezone.now() - timedelta(days=1)
    cached_detail = {"metrics": [{"key": "value", "value": "100"}], "rows": []}
    OperatingWeeklyReport.objects.filter(pk=created["id"]).update(
        calculation_status="PENDING",
        calculation_version=1,
        desired_version=2,
        computed_at=computed_at,
        result={
            "output_value": "100",
            "total_cost": "20",
            "profit": "80",
            "details": {"lookups": {"unit_price": "10"}},
            "calculation_detail": cached_detail,
            "input_fingerprint": "published",
        },
    )
    reads = []

    def calculate(*args, **kwargs):
        reads.append(True)
        return {"calculation_detail": {"metrics": [{"key": "value", "value": "200"}]}}

    monkeypatch.setattr(sources, "calculate_report", calculate)
    detail = services.operating_report_detail(pm, created["id"])
    assert detail["output_value"] == "100"
    assert detail["lookups"]["unit_price"] == "10"
    assert detail["computed_at"] == computed_at
    visible_detail = {
        **cached_detail,
        "can_view_quote": True,
        "amount_permissions": {"value": True, "cost": True, "profit": True},
        "metrics": [{**row, "permitted": True} for row in cached_detail["metrics"]],
    }
    assert detail["calculation_detail"] == visible_detail
    assert detail["calculated_version"] == 1
    assert detail["input_version"] == 2
    assert reads == []
    assert services.operating_report_page(pm)["items"][0]["calculation_detail"] == visible_detail


def test_granular_permissions_require_explicit_scope_and_actual_ownership(setup):
    pm, person, _, _, _, project, foreign = setup
    add_actual_week_source(pm, project)
    add_actual_week_source(pm, foreign)
    activate_granular_permissions()
    grant_operation(person, "annotation.view_operating_reports", "self")
    grant_operation(person, "annotation.submit_operating_reports", "self")
    own = services.create_operating_report(pm, payload(project))
    assert own["can_edit"] is True
    with pytest.raises((PermissionDenied, Http404)):
        services.create_operating_report(pm, payload(foreign))
    grant_operation(person, "annotation.submit_operating_reports", "self", effect="deny")
    with pytest.raises(PermissionDenied):
        services.update_operating_report(pm, own["id"], {"version": 1, "remarks": "denied"})


def http_client(user):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    return client


def test_real_session_api_round_trip_and_direct_write_rejection(setup):
    pm, _, other, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    base = "/api/v1/annotation-projects/operations"
    client = http_client(pm)
    created = client.post(base + "/reports", payload(project), content_type="application/json")
    assert created.status_code == 200, created.content
    value = created.json()
    assert value["checked_quantity"] == "12.3400000000001"
    assert value["plan_quantity"] is None
    path = base + f"/reports/{value['id']}"
    assert http_client(other).get(path).status_code == 404
    assert client.get(base + "/reports").json()["total"] == 1
    assert client.get(base + "/projects").json()["total"] == 1
    assert (
        client.patch(
            path, {"version": 1, "profit": "500"}, content_type="application/json"
        ).status_code
        == 422
    )
    assert (
        client.patch(
            path, {"version": 1, "checked_quantity": None}, content_type="application/json"
        ).status_code
        == 422
    )
    assert (
        client.patch(
            path + "/comment", {"version": 0, "comment": "无权"}, content_type="application/json"
        ).status_code
        == 403
    )
    updated = http_client(pmo).patch(
        path, {"version": 1, "plan_quantity": "0"}, content_type="application/json"
    )
    assert updated.status_code == 200, updated.content
    assert updated.json()["plan_quantity"] == "0"
    assert updated.json()["audit"][0]["actor_id"] == pmo.pk
    cleared = client.patch(
        path, {"version": 2, "plan_quantity": None}, content_type="application/json"
    )
    assert cleared.status_code == 200, cleared.content
    assert cleared.json()["plan_quantity"] is None


def test_role_name_and_payroll_permissions_do_not_grant_operating_access(setup, settings):
    from django.contrib.auth.models import Group

    _, _, _, _, _, project, _ = setup
    stranger, _ = create_ready_actor(settings, suffix="operating-stranger")
    stranger.groups.add(Group.objects.create(name="PMO"), Group.objects.create(name="Finance"))
    stranger.user_permissions.add(*Permission.objects.filter(content_type__app_label="payroll"))
    assert services.operating_capabilities(stranger)["can_view"] is False
    assert services.operating_capabilities(stranger)["can_view_cash"] is False
    with pytest.raises((PermissionDenied, Http404)):
        services.create_operating_report(stranger, payload(project))


def test_pagination_and_filters_keep_total_and_business_week_overlap(setup):
    pm, _, _, _, pmo, project, foreign = setup
    add_actual_week_source(pm, project)
    add_actual_week_source(pmo, foreign)
    first = services.create_operating_report(pm, payload(project))
    services.create_operating_report(pmo, payload(foreign, idempotency_key="foreign"))
    page = services.operating_report_page(pmo, limit=1)
    assert page["total"] == 2
    assert len(page["items"]) == 1
    assert services.operating_report_page(pmo, project_id=project.pk)["total"] == 1
    assert services.operating_report_page(pmo, search="项目二")["total"] == 1
    assert (
        services.operating_report_page(pm, start=first["week_end"], end=first["week_end"])["total"]
        == 1
    )


def test_audit_uses_actual_actor_display_name_and_finance_summary_keeps_original_permission(setup):
    pm, _, _, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    report = services.create_operating_report(pmo, payload(project))
    assert report["audit"][0]["actor_name"] == "测试人员"
    assert report["audit"][0]["actor_name"] != pmo.username
    granted = services.operating_report_detail(pm, report["id"])
    assert granted["financial_summary"]["available"] is True
    assert granted["financial_summary"]["invoiced_amount"] == "0.00"
    assert granted["financial_summary"]["receipt_status"] == "NOT_APPLICABLE"
    assert "batches" not in granted["financial_summary"]
    assert not pm.has_perm("annotation.view_settlement")
    client = http_client(pm)
    assert client.get("/api/v1/annotation-projects/cash-journal").status_code == 403
    assert client.get(
        f"/api/v1/annotation-projects/settlement/invoice-options?project_id={project.pk}"
    ).status_code in (403, 404)


def test_http_dto_validation_failure_is_audited_without_body_values(setup):
    from modules.audit.models import BusinessOperation

    pm, _, _, _, _, project, _ = setup
    response = http_client(pm).post(
        "/api/v1/annotation-projects/operations/reports",
        payload(project, extra_cost="sensitive-invalid-value"),
        content_type="application/json",
    )
    assert response.status_code == 422
    event = BusinessOperation.objects.get(action="operating_report.failed")
    assert event.after["reason_code"] == "VALIDATION_FAILED"
    assert event.after["project_id"] == project.pk
    assert "sensitive-invalid-value" not in str(event.after)


def test_reports_filter_calculation_and_search_pm_business_week_and_record_number(setup):
    from modules.annotation.models import OperatingWeeklyReport

    pm, person, _, _, _, project, _ = setup
    person.name = "独立甲经理"
    person.save(update_fields=["name"])
    add_actual_week_source(pm, project)
    report = services.create_operating_report(pm, payload(project))
    OperatingWeeklyReport.objects.filter(pk=report["id"]).update(calculation_status="FAILED")
    assert services.operating_report_page(pm, calculation_status="FAILED")["total"] == 1
    assert services.operating_report_page(pm, calculation_status="SUCCEEDED")["total"] == 0
    for search in ("独立甲经理", str(report["week_start"]), f"#{report['id']}"):
        assert services.operating_report_page(pm, search=search)["total"] == 1
    with pytest.raises(HttpError) as invalid:
        services.operating_report_page(pm, calculation_status="INVALID")
    assert invalid.value.status_code == 422


def test_issue_filter_includes_data_failures_but_not_complete_zero_margin(setup):
    from modules.annotation.models import OperatingWeeklyReport

    pm, _, _, _, _, project, _ = setup
    add_actual_week_source(pm, project)
    report = services.create_operating_report(pm, payload(project))
    rows = OperatingWeeklyReport.objects.filter(pk=report["id"])
    assert services.operating_report_page(pm, has_issues=True)["total"] == 1
    rows.update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        result={
            "issues": ["missing:price"],
            "value_complete": False,
        },
    )
    assert services.operating_report_page(pm, has_issues=True)["total"] == 1
    rows.update(
        result={
            "issues": [],
            "value_complete": True,
            "cost_complete": True,
            "profit_complete": True,
            "profit_margin": None,
        }
    )
    assert services.operating_report_page(pm, has_issues=True)["total"] == 0
    rows.update(calculation_status="FAILED")
    assert services.operating_report_page(pm, has_issues=True)["total"] == 1


def test_self_comment_scope_does_not_grant_all_manager_supervision(setup):
    from modules.annotation.use_cases.operations.access import require_operating_supervision

    pm, person, _, _, pmo, _, _ = setup
    grant_operation(person, "annotation.comment_operating_reports", "self")
    assert services.operating_capabilities(pm)["can_supervise"] is False
    with pytest.raises(PermissionDenied):
        require_operating_supervision(pm)
    require_operating_supervision(pmo)


@pytest.mark.parametrize("scope", ["all", "self"])
def test_explicit_legacy_operating_denies_override_old_project_grants(setup, scope):
    pm, person, _, _, pmo, project, _ = setup
    add_actual_week_source(pm, project)
    first = services.create_operating_report(pm, payload(project))
    grant_operation(person, "annotation.submit_operating_reports", scope, effect="deny")
    assert services.operating_report_detail(pm, first["id"])["can_edit"] is False
    with pytest.raises(PermissionDenied):
        services.update_operating_report(pm, first["id"], {"version": 1, "remarks": "denied"})
    grant_operation(person, "annotation.view_operating_reports", scope, effect="deny")
    assert services.operating_report_page(pm)["total"] == 0
    with pytest.raises((PermissionDenied, Http404)):
        services.operating_report_detail(pm, first["id"])
    grant_operation(
        pmo.userpersonlink.person, "annotation.comment_operating_reports", "all", effect="deny"
    )
    assert services.operating_report_detail(pmo, first["id"])["can_comment"] is False
    with pytest.raises(PermissionDenied):
        services.comment_operating_report(pmo, first["id"], {"version": 0, "comment": "denied"})


def test_operating_permissions_are_registered_for_manual_grants_only():
    from modules.annotation.use_cases.operations.access import OPERATING_CODES
    from modules.iam.use_cases.permission_conversion import (
        IMPLEMENTED_CONVERSION_OPERATIONS,
        MANUAL_ONLY_OPERATIONS,
    )

    codes = {f"annotation.{code}" for code in OPERATING_CODES}
    assert codes <= MANUAL_ONLY_OPERATIONS
    assert not codes & IMPLEMENTED_CONVERSION_OPERATIONS


def test_pending_report_exposes_real_main_project_and_mentor_display_name(setup):
    pm, _, _, mentor, _, project, _ = setup
    add_actual_week_source(pm, project)
    mentor.name = "带教王经理"
    mentor.save(update_fields=["name"])
    project.mentor_pm = mentor
    project.save(update_fields=["mentor_pm"])
    report = services.create_operating_report(pm, payload(project))
    assert report["lookups"]["main_project_id"] == project.pk
    assert report["lookups"]["main_project_name"] == project.project_name
    assert report["lookups"]["mentor_pm_name"] == "带教王经理"


def test_operating_scope_excludes_json_skeletons_but_keeps_real_historical_imports(setup):
    pm, person, _, _, pmo, project, foreign = setup
    add_actual_week_source(pm, project)
    skeleton = Project.objects.create(
        project_code="OW-JSON",
        project_name="历史JSON骨架",
        customer=project.customer,
        pm=person,
        is_legacy=True,
    )
    assert {item["id"] for item in services.operating_projects(pm)["items"]} == {project.pk}
    assert {item["id"] for item in services.operating_projects(pmo)["items"]} == {
        project.pk,
        foreign.pk,
    }
    with pytest.raises(Http404):
        services.create_operating_report(pm, payload(skeleton))
    assert services.create_operating_report(pm, payload(project))["project_id"] == project.pk
