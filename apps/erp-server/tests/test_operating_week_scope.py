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
from modules.annotation.use_cases.operations.week_scope import project_week_scope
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


@pytest.mark.parametrize("source_state", ["absent", "empty", "DISABLED", "NEEDS_VALIDATION"])
def test_active_without_current_source_details_has_no_new_submission_obligation(
    setup, source_state
):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange

    pm, _, _, _, _, project, _ = setup
    if source_state != "absent":
        row = fact(project, pm, WEEK)
        if source_state == "empty":
            row.delete()
            ProjectOutputSyncJob.objects.filter(project=project).update(
                date_to=NOW.date(), deletion_status="VERIFIED"
            )
        else:
            ProjectOutputConfiguration.objects.filter(project=project).update(
                source_status=source_state
            )
    assert project_week_scope(project, WEEK).required is False
    assert services.operating_unsubmitted(pm, project_id=project.pk)["total"] == 0
    assert services.operating_week_preview(pm, project.pk, WEEK)["can_create"] is False
    assert _period_reports([project], DateRange(WEEK, NOW.date())) == []
    assert recover_operating_weekly_reminders(now=NOW, project_id=project.pk) == 0
    with pytest.raises(HttpError) as error:
        services.create_operating_report(pm, payload(project))
    assert error.value.status_code == 422
    assert not OperatingWeeklyReport.objects.exists()


@pytest.mark.parametrize("attendance", [0, 8])
def test_cost_only_or_zero_quantity_detail_still_requires_report(setup, attendance):
    pm, _, _, _, _, project, _ = setup
    row = fact(project, pm, WEEK, work="生产")
    row.attendance_hours = attendance
    row.output_quantity = 0
    row.effective_quantity = 0
    row.save()
    assert project_week_scope(project, WEEK).required
    page = services.operating_unsubmitted(pm, project_id=project.pk)
    assert page["total"] == 1 and page["items"][0]["can_create"]
    assert services.create_operating_report(pm, payload(project))["week_start"] == WEEK


@pytest.mark.parametrize("state", ["UNKNOWN", "QUEUED", "FAILED", "PARTIAL"])
def test_source_uncertainty_is_reconciliation_without_fabricated_submission(setup, state):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, other, _, pmo, project, _ = setup
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=pm, logical_source_id="live", source_status="CONFIGURED"
    )
    if state != "UNKNOWN":
        ProjectOutputSyncJob.objects.create(
            project=project,
            actor=pm,
            logical_source_id="live",
            source_version=1,
            date_from=WEEK,
            date_to=NOW.date(),
            status=state,
            error_count=int(state == "PARTIAL"),
        )
    scope = project_week_scope(project, WEEK)
    assert not scope.required
    assert scope.reconciliation_required
    assert scope.issues
    assert services.operating_unsubmitted(pm, project_id=project.pk)["total"] == 0
    assert services.operating_week_preview(pm, project.pk, WEEK)["can_create"] is False
    rows = _period_reports([project], DateRange(WEEK, NOW.date()))
    assert len(rows) == 1 and rows[0].scope_issues
    from modules.annotation.use_cases.operations.dashboard import summary

    dashboard = summary(pm, selected_date=WEEK, project_ids=str(project.pk))
    assert dashboard["unconfirmed_week_count"] == 0
    assert dashboard["project_count"] == 0
    assert dashboard["source_issue_project_count"] == 1
    assert dashboard["totals"]["cost"]["complete"] is True
    assert dashboard["totals"]["cost"]["value"] == "0"
    preview = services.operating_week_preview(pm, project.pk, WEEK)
    assert preview["total_cost"] is None
    source_operating_work_items(project.pk)
    for actor in (pm, pmo):
        page = services.operating_issues(actor, scope="supervision" if actor == pmo else "mine")
        assert page["count"] == 1
        item = page["items"][0]
        assert not item["can_create"]
        assert not {"UNSUBMITTED", "HISTORICAL_UNSUBMITTED"} & {
            issue["code"] for issue in item["issues"]
        }
    assert services.operating_issues(other)["count"] == 0
    assert not OperatingWeeklyReport.objects.exists()


@pytest.mark.parametrize("change", ["removed", "rebound"])
def test_saved_report_is_accessible_after_source_removed_or_rebound(setup, change):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange

    pm, _, _, _, _, project, _ = setup
    fact(project, pm, WEEK)
    created = services.create_operating_report(pm, payload(project))
    config = ProjectOutputConfiguration.objects.get(project=project)
    if change == "removed":
        config.delete()
    else:
        config.logical_source_id = "rebound"
        config.version += 1
        config.save()
    assert project_week_scope(project, WEEK).required
    assert services.operating_report_detail(pm, created["id"])["id"] == created["id"]
    reports = _period_reports([project], DateRange(WEEK, NOW.date()))
    assert [report.pk for report in reports] == [created["id"]]
    assert (
        services.update_operating_report(pm, created["id"], {"version": 1, "remarks": "保留"})[
            "remarks"
        ]
        == "保留"
    )


def test_verified_empty_does_not_close_reconciliation_after_newer_failed_read(setup):
    from modules.annotation.use_cases.operations.work_items import (
        reconcile_source_work_item_absence,
    )

    pm, _, _, _, _, project, _ = setup
    row = fact(project, pm, WEEK)
    row.delete()
    ProjectOutputSyncJob.objects.filter(project=project).update(
        date_to=date(2026, 11, 5), deletion_status="VERIFIED"
    )
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=pm,
        logical_source_id="live",
        source_version=1,
        date_from=WEEK,
        date_to=date(2026, 11, 5),
        status="FAILED",
    )
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="OPERATING_RECONCILE",
        title="历史来源核对",
        source_key=f"operating:{project.pk}:{WEEK}",
        evidence={"week_start": str(WEEK), "source": "OUTPUT_FACT"},
    )
    reconcile_source_work_item_absence(project.pk)
    item.refresh_from_db()
    assert item.status == "OPEN"
    assert not services.operating_issues(pm)["items"][0]["can_create"]


def test_verified_empty_resolves_previous_status_reminders_without_reopening(setup):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    row = fact(project, pm, WEEK)
    recover_operating_weekly_reminders(now=NOW, project_id=project.pk)
    row.delete()
    ProjectOutputSyncJob.objects.filter(project=project).update(
        date_to=date(2026, 11, 5), deletion_status="VERIFIED"
    )
    source_operating_work_items(project.pk)
    assert services.operating_issues(pm)["count"] == 0
    assert recover_operating_weekly_reminders(now=NOW, project_id=project.pk) == 0
    assert not OperatingWeeklyReport.objects.exists()


def test_previous_detail_reminder_remains_reconciliation_without_deletion_proof(setup):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    row = fact(project, pm, WEEK)
    recover_operating_weekly_reminders(now=NOW, project_id=project.pk)
    row.delete()
    source_operating_work_items(project.pk)
    page = services.operating_issues(pm)
    assert page["count"] == 1
    assert page["items"][0]["kind"] == "OPERATING_RECONCILE"
    assert page["items"][0]["can_create"] is False
    assert "source_absence_unverified" in str(page["items"][0]["issues"])


def test_absence_reconciliation_progresses_past_unchanged_failed_source(setup):
    from modules.annotation.use_cases.operations.work_items import (
        reconcile_source_work_item_absence,
    )

    pm, _, other, _, _, project, foreign = setup
    items = []
    for target, actor in [(project, pm), (foreign, other)]:
        fact(target, actor, WEEK).delete()
        ProjectOutputSyncJob.objects.filter(project=target).update(
            date_to=NOW.date(), deletion_status="VERIFIED"
        )
        items.append(
            ProjectWorkItem.objects.create(
                project=target,
                kind="OPERATING_RECONCILE",
                title="来源核对",
                source_key=f"operating:{target.pk}:{WEEK}",
                evidence={"week_start": str(WEEK), "source": "OUTPUT_FACT"},
            )
        )
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=pm,
        logical_source_id="live",
        source_version=1,
        date_from=WEEK,
        date_to=NOW.date(),
        status="FAILED",
    )
    assert reconcile_source_work_item_absence(limit=1) == 1
    assert reconcile_source_work_item_absence(limit=1) == 1
    for item in items:
        item.refresh_from_db()
    assert [item.status for item in items] == ["OPEN", "DONE"]
    assert reconcile_source_work_item_absence(limit=1) == 0


def test_successful_empty_read_resolves_unknown_without_full_week_deletion_proof(setup):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=pm, logical_source_id="live", source_status="CONFIGURED"
    )
    source_operating_work_items(project.pk)
    assert services.operating_issues(pm)["count"] == 1
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=pm,
        logical_source_id="live",
        source_version=1,
        date_from=WEEK,
        date_to=WEEK,
        status="SUCCEEDED",
    )
    source_operating_work_items(project.pk)
    assert services.operating_issues(pm)["count"] == 0
    assert not project_week_scope(project, WEEK).required


def test_new_failed_read_reopens_resolved_source_item_without_submission_obligation(setup):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    row = fact(project, pm, WEEK)
    row.delete()
    ProjectOutputSyncJob.objects.filter(project=project).update(
        date_to=NOW.date(), deletion_status="VERIFIED"
    )
    item = ProjectWorkItem.objects.create(
        project=project,
        kind="OPERATING_RECONCILE",
        title="已核对来源",
        source_key=f"operating:{project.pk}:{WEEK}",
        status="DONE",
        completed_at=NOW,
        evidence={"week_start": str(WEEK), "source": "OUTPUT_FACT", "source_absence_checked": True},
    )
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=pm,
        logical_source_id="live",
        source_version=1,
        date_from=WEEK,
        date_to=NOW.date(),
        status="FAILED",
    )
    source_operating_work_items(project.pk)
    item.refresh_from_db()
    assert item.status == "OPEN" and item.completed_at is None
    assert services.operating_issues(pm)["count"] == 1
    assert not services.operating_issues(pm)["items"][0]["can_create"]


def test_actual_fact_replaces_resolved_sync_only_work_item_evidence(setup):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=pm, logical_source_id="live", source_status="CONFIGURED"
    )
    source_operating_work_items(project.pk)
    fact(project, pm, WEEK)
    source_operating_work_items(project.pk)
    item = ProjectWorkItem.objects.get(source_key=f"operating:{project.pk}:{WEEK}")
    assert item.evidence["source"] == "OUTPUT_FACT"
    assert item.evidence["issues"] == []
    assert services.operating_issues(pm)["items"][0]["can_create"]


@pytest.mark.parametrize(
    "ended_at,failed,expected_reconciliation",
    [
        (datetime(2026, 10, 28, 4, tzinfo=UTC), False, False),
        (datetime(2026, 10, 28, 4, tzinfo=UTC), True, True),
        (datetime(2026, 11, 2, 4, tzinfo=UTC), False, True),
    ],
)
def test_terminal_history_limits_new_unknown_checks_but_keeps_attempted_failures(
    setup, ended_at, failed, expected_reconciliation
):
    from modules.annotation.use_cases.operations.work_items import source_operating_work_items

    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", "CLOSED", ended_at)
    ProjectOutputConfiguration.objects.create(
        project=project, updated_by=pm, logical_source_id="live", source_status="CONFIGURED"
    )
    if failed:
        ProjectOutputSyncJob.objects.create(
            project=project,
            actor=pm,
            logical_source_id="live",
            source_version=1,
            date_from=WEEK,
            date_to=NOW.date(),
            status="FAILED",
        )
    scope = project_week_scope(project, WEEK)
    assert not scope.required
    assert scope.reconciliation_required is expected_reconciliation
    source_operating_work_items(project.pk)
    assert services.operating_issues(pm)["count"] == int(expected_reconciliation)


@pytest.mark.parametrize(
    "state,at",
    [
        ("CLOSED", datetime(2026, 11, 2, 4, tzinfo=UTC)),
        ("PAUSED", datetime(2026, 11, 2, 4, tzinfo=UTC)),
        ("CLOSED", datetime(2026, 10, 29, 15, 59, tzinfo=UTC)),
        ("PAUSED", datetime(2026, 10, 29, 15, 59, tzinfo=UTC)),
        ("PAUSED", datetime(2026, 10, 29, 16, 0, tzinfo=UTC)),
    ],
)
def test_status_transition_alone_never_requires_empty_report(setup, state, at):
    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", state, at)
    result = services.operating_unsubmitted(pm, project_id=project.pk, start=WEEK, end=WEEK)
    assert result["total"] == 0
    recover_operating_weekly_reminders(now=NOW, project_id=project.pk)
    assert (
        ProjectWorkItem.objects.filter(project=project, kind="OPERATING_RECONCILE").exists()
        is False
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
    fact(project, pm, date(2026, 10, 26))
    row = services.operating_unsubmitted(
        pm, project_id=project.pk, start=date(2026, 10, 23), end=date(2026, 10, 29)
    )
    assert row["total"] == 1
    assert row["items"][0]["can_create"]


def test_dashboard_and_unsubmitted_share_ended_week_eligibility(setup):
    from modules.annotation.use_cases.operations.dashboard import _period_reports
    from modules.annotation.use_cases.operations.periods import DateRange

    pm, _, _, _, _, project, _ = setup
    transition(project, "OPERATING", "CLOSED", datetime(2026, 11, 2, 4, tzinfo=UTC))
    fact(project, pm, WEEK)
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
    fact(project, pm, WEEK)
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
    fact(project, pm, WEEK)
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
