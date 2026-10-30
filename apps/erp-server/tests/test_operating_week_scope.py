from datetime import UTC, date, datetime

import pytest
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.models import (
    OperatingWeeklyReport,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
    ProjectStatusHistory,
    ProjectWorkItem,
)
from modules.annotation.use_cases.operations.work_items import recover_operating_weekly_reminders
from test_operating_weekly_reports import payload
from test_operating_weekly_reports import setup as weekly_setup

setup = weekly_setup
pytestmark = pytest.mark.django_db
WEEK = date(2026, 10, 30)
NOW = datetime(2026, 11, 4, 4, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: NOW)


def transition(project, before, after, at):
    event = ProjectStatusHistory.objects.create(
        project=project, from_status=before, to_status=after
    )
    ProjectStatusHistory.objects.filter(pk=event.pk).update(changed_at=at)
    project.status = after
    project.save(update_fields=["status"])


def fact(project, actor, day, *, work="试标", source="live", kind="DETAIL"):
    config, _ = ProjectOutputConfiguration.objects.get_or_create(
        project=project,
        defaults={"updated_by": actor, "logical_source_id": "live", "source_status": "CONFIGURED"},
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        status="SUCCEEDED",
        date_from=day,
        date_to=day,
        source_version=config.version,
        logical_source_id=source,
    )
    return ProjectOutputFact.objects.create(
        project=project,
        last_job=job,
        logical_source_id=source,
        source_version=config.version,
        source_record_key=str(job.pk),
        business_key=str(job.pk),
        person_key="p1",
        work_date=day,
        work_type=work,
        record_kind=kind,
        attendance_hours=4,
    )


@pytest.mark.parametrize(
    "state,at,expected",
    [
        ("CLOSED", datetime(2026, 11, 2, 4, tzinfo=UTC), True),
        ("PAUSED", datetime(2026, 11, 2, 4, tzinfo=UTC), True),
        ("CLOSED", datetime(2026, 10, 29, 15, 59, tzinfo=UTC), False),
        ("PAUSED", datetime(2026, 10, 29, 15, 59, tzinfo=UTC), False),
        ("PAUSED", datetime(2026, 10, 29, 16, 0, tzinfo=UTC), True),
    ],
)
def test_unsubmitted_uses_business_week_transition_not_current_status(setup, state, at, expected):
    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", state, at)
    result = services.operating_unsubmitted(pm, project_id=project.pk, start=WEEK, end=WEEK)
    assert result["total"] == int(expected)
    if expected:
        assert result["items"][0]["inclusion_reasons"]
    recover_operating_weekly_reminders(now=NOW, project_id=project.pk)
    assert (
        ProjectWorkItem.objects.filter(project=project, kind="OPERATING_RECONCILE").exists()
        == expected
    )


@pytest.mark.parametrize(
    "source,kind,expected",
    [("live", "DETAIL", True), ("old", "DETAIL", False), ("live", "SUMMARY", False)],
)
def test_waiting_start_requires_current_detail_facts(setup, source, kind, expected):
    pm, _, _, _, _, project, _ = setup
    project.status = "WAITING_START"
    project.save(update_fields=["status"])
    fact(project, pm, date(2026, 11, 1), source=source, kind=kind)
    result = services.operating_unsubmitted(pm, project_id=project.pk, start=WEEK, end=WEEK)
    assert result["total"] == int(expected)
    if expected:
        assert "本周有试标记录" in result["items"][0]["inclusion_reasons"]


def test_historical_source_backfill_keeps_actual_week_and_submission_time(setup):
    pm, _, _, _, _, project, _ = setup
    old = date(2026, 10, 16)
    fact(project, pm, date(2026, 10, 20))
    preview = services.operating_week_preview(pm, project.pk, old)
    assert preview["can_create"] is True
    from modules.annotation.use_cases.operations.explanations import explanations

    explanation = explanations(pm, kind="week", selected_date=old, project_ids=str(project.pk))
    assert explanation["items"][0]["can_create"] is True
    report = services.create_operating_report(pm, payload(project, week_start=str(old)))
    assert report["week_start"] == old
    assert report["first_submitted_at"] == NOW
    assert (
        services.create_operating_report(pm, payload(project, week_start=str(old)))["id"]
        == report["id"]
    )
    assert not OperatingWeeklyReport.objects.filter(project=project, week_start=WEEK).exists()


@pytest.mark.parametrize("week", ["2026-11-06", "2026-10-31", "2020-01-03"])
def test_ineligible_future_or_non_friday_cannot_be_submitted(setup, week):
    pm, _, _, _, _, project, _ = setup
    with pytest.raises(HttpError) as error:
        services.create_operating_report(pm, payload(project, week_start=week))
    assert error.value.status_code == 422
    assert not OperatingWeeklyReport.objects.exists()


def test_paused_before_week_with_new_output_is_kept_and_flagged(setup):
    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", "PAUSED", datetime(2026, 10, 28, 4, tzinfo=UTC))
    fact(project, pm, date(2026, 11, 1))
    row = services.operating_unsubmitted(pm, project_id=project.pk)["items"][0]
    assert row["can_create"]
    assert any(i["code"] == "output_after_pause_or_end" for i in row["scope_issues"])


def test_current_status_does_not_rewrite_prior_active_week(setup):
    pm, _, _, _, _, project, _ = setup
    Project.objects.filter(pk=project.pk).update(created_at=datetime(2026, 10, 1, tzinfo=UTC))
    project.refresh_from_db()
    transition(project, "OPERATING", "PAUSED", datetime(2026, 10, 28, 4, tzinfo=UTC))
    row = services.operating_unsubmitted(
        pm, project_id=project.pk, start=date(2026, 10, 23), end=date(2026, 10, 29)
    )
    assert row["total"] == 1
    assert row["items"][0]["can_create"]


def test_dashboard_and_unsubmitted_share_ended_week_eligibility(setup):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange

    _, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", "CLOSED", datetime(2026, 11, 2, 4, tzinfo=UTC))
    rows = _period_reports([project], DateRange(WEEK, date(2026, 11, 5)))
    assert len(rows) == 1 and rows[0].pk is None


@pytest.mark.parametrize(
    "before,after,warn", [("PAUSED", "OPERATING", False), ("OPERATING", "PAUSED", True)]
)
def test_midnight_transition_applies_to_that_business_days_output(setup, before, after, warn):
    from modules.annotation.use_cases.operations.week_scope import project_week_scope

    pm, _, _, _, _, project, _ = setup
    transition(project, before, after, datetime(2026, 10, 31, 16, tzinfo=UTC))
    fact(project, pm, date(2026, 11, 1))
    scope = project_week_scope(project, WEEK)
    assert ("output_after_pause_or_end" in scope.issues) == warn


def test_no_week_retry_matches_pre_upgrade_request_digest(setup):
    import hashlib
    import json

    from erp_server.business import validated
    from modules.annotation.operations_schemas import OperatingReportCreate

    pm, _, _, _, _, project, _ = setup
    intent = payload(project)
    report = services.create_operating_report(pm, intent)
    old = validated(OperatingReportCreate, intent)
    old.pop("week_start")
    old_digest = hashlib.sha256(
        json.dumps(old, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    OperatingWeeklyReport.objects.filter(pk=report["id"]).update(request_digest=old_digest)
    assert services.create_operating_report(pm, intent)["id"] == report["id"]


def test_dashboard_keeps_scope_warning_for_output_after_pause(setup):
    from modules.annotation.use_cases.operations.dashboard import summary

    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", "PAUSED", datetime(2026, 10, 28, 4, tzinfo=UTC))
    fact(project, pm, date(2026, 11, 1))
    result = summary(pm, selected_date=WEEK, project_ids=str(project.pk))
    assert "output_after_pause_or_end" in result["issues"]


@pytest.mark.parametrize("old_version", ["V4", "V5"])
def test_old_cache_upgrades_without_erasing_manual_input_or_published_result(setup, old_version):
    from modules.annotation.use_cases.operations.recalculation import invalidate_legacy_calculations

    pm, _, _, _, _, project, _ = setup
    created = services.create_operating_report(pm, payload(project))
    old = {
        "baseline_version": f"MMOS1.0-WEEKLY-20261030-{old_version}",
        "output_value": "30",
        "calculation_detail": {"position_attendance": [], "metrics": []},
    }
    OperatingWeeklyReport.objects.filter(pk=created["id"]).update(
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        result=old,
    )
    assert invalidate_legacy_calculations(limit=1) == 1
    report = OperatingWeeklyReport.objects.get(pk=created["id"])
    assert report.result == old and report.deviation == "无偏差"
    assert report.desired_version == 2 and report.calculation_status == "PENDING"


def test_repeated_pause_resume_keeps_one_week_and_does_not_guess_intraday_output_time(setup):
    from modules.annotation.use_cases.operations.week_scope import project_week_scope

    pm, _, _, _, _, project, _ = setup
    for before, after, at in [
        ("OPERATING", "PAUSED", datetime(2026, 10, 30, 4, tzinfo=UTC)),
        ("PAUSED", "OPERATING", datetime(2026, 10, 31, 4, tzinfo=UTC)),
        ("OPERATING", "PAUSED", datetime(2026, 11, 1, 4, tzinfo=UTC)),
        ("PAUSED", "OPERATING", datetime(2026, 11, 2, 4, tzinfo=UTC)),
    ]:
        transition(project, before, after, at)
    fact(project, pm, date(2026, 11, 2))
    scope = project_week_scope(project, WEEK)
    assert scope.required and "本周暂停" in scope.reasons
    assert "output_after_pause_or_end" not in scope.issues
    assert recover_operating_weekly_reminders(now=NOW, project_id=project.pk) == 2
    assert recover_operating_weekly_reminders(now=NOW, project_id=project.pk) == 0


def test_http_historical_backfill_retains_permission_and_original_week(setup):
    from test_operating_weekly_reports import http_client

    pm, _, other, _, _, project, _ = setup
    fact(project, pm, date(2026, 10, 20))
    body = payload(project, week_start="2026-10-16")
    url = "/api/v1/annotation-projects/operations/reports"
    assert http_client(other).post(url, body, content_type="application/json").status_code in (
        403,
        404,
    )
    response = http_client(pm).post(url, body, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["week_start"] == "2026-10-16"
    assert "本周有试标记录" in response.json()["inclusion_reasons"]
