from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.annotation.tests.test_output_effective_policy import accepted
from modules.annotation.tests.test_project_metrics import metrics_fixture as metrics_fixture
from modules.annotation.tests.test_project_metrics import row
from modules.annotation.use_cases.project_metrics import summarize_metrics


def fact(number, *, effective=None, hours=None, missing=()):
    item = row(number, quantity=None, hours=hours)
    item.effective_quantity = Decimal(effective) if effective is not None else None
    item.normalized_fields = {"有效产出量": effective, "出勤工时": hours}
    item.raw_fields = {}
    item.missing_columns = list(missing)
    return item


def test_effective_basis_blanks_are_zero_without_falling_back_to_raw_quantity():
    rows = [fact(1, effective="10", hours="2"), fact(2)]
    result = summarize_metrics(rows, quantity_basis="EFFECTIVE")
    assert result["metrics"]["total_output"]["value"] == "10"
    assert result["metrics"]["internal_hours"]["value"] == "2"
    assert result["metrics"]["efficiency"]["value"] == "5.000000"
    assert result["data_issue_count"] == 0
    raw = summarize_metrics(rows, quantity_basis="OUTPUT")
    assert raw["metrics"]["total_output"]["value"] is None
    assert raw["metrics"]["total_output"]["reason"] == "MISSING_COLUMN"


def test_missing_column_and_bad_number_keep_known_subtotal_and_explain_issues():
    rows = [fact(1, effective="10", hours="2"), fact(2, missing=["有效产出量"]), fact(3)]
    rows[2].normalized_fields["有效产出量"] = "不是数字"
    result = summarize_metrics(rows, quantity_basis="EFFECTIVE")
    assert result["data_issue_count"] == 2
    assert result["metrics"]["total_output"]["value"] == "10"
    assert result["metrics"]["total_output"]["partial"]
    assert result["metrics"]["efficiency"]["value"] is None


def test_effective_summaries_are_deduplicated_and_zero_hours_do_not_divide():
    detail = fact(1, effective="5", hours="0")
    summary = fact(2, effective="5")
    summary.record_kind = "SUMMARY"
    result = summarize_metrics([detail, summary], quantity_basis="EFFECTIVE")
    assert result["metrics"]["total_output"]["value"] == "5"
    assert result["data_issue_count"] == 0
    assert result["metrics"]["efficiency"]["reason"] == "ZERO_HOURS"


def test_basis_update_is_versioned_audited_and_does_not_change_sync_source(
    metrics_fixture, monkeypatch
):
    from modules.annotation.use_cases import output_sources

    f = metrics_fixture
    config = f.configure()
    current = models.ProjectOutputConfiguration.objects.get(project=f.project)
    frozen = output_sources._state(current)
    job = models.ProjectOutputSyncJob.objects.create(
        project=f.project,
        actor=f.actor,
        date_from=date(2026, 10, 1),
        date_to=date(2026, 10, 31),
        source_version=current.version,
        logical_source_id=current.logical_source_id,
    )
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *a, **kw: pytest.fail("no Feishu IO"),
    )
    changed = services.update_output_metric_basis(
        f.actor, f.project.pk, {"version": 1, "quantity_basis": "EFFECTIVE"}
    )
    assert changed["quantity_basis"] == "EFFECTIVE"
    assert changed["metric_version"] == 2
    assert changed["version"] == config["version"]
    current.refresh_from_db()
    assert output_sources._state(current) == frozen
    job.refresh_from_db()
    assert job.status == "QUEUED"
    event = models.ProjectOutputConfigurationEvent.objects.latest("pk")
    assert event.after_state["quantity_basis"] == "EFFECTIVE"
    with pytest.raises(HttpError) as error:
        services.update_output_metric_basis(
            f.actor, f.project.pk, {"version": 1, "quantity_basis": "OUTPUT"}
        )
    assert error.value.status_code == 409


def test_rejected_numeric_rows_are_visible_until_fixed(metrics_fixture, sync_fixture):
    f = sync_fixture
    # Source 有效产出量 only replaces 产出量 inside an accepted period.
    accepted(f)
    services.update_output_metric_basis(
        f.actor, f.project.pk, {"version": 1, "quantity_basis": "EFFECTIVE"}
    )
    # First capture a good row, then reject a changed numeric cell; do not count the stale fact.
    f.sync([f.row(有效产出量="8", 出勤工时="2")])
    broken = f.sync([f.row(产出量="bad", 有效产出量="8", 出勤工时="2")])
    assert broken.status == "FAILED"
    report = services.project_metrics(f.actor, f.project.pk, month="2026-10")["output"]
    assert report["data_issue_count"] == 1
    assert report["metrics"]["total_output"]["value"] is None
    issues = services.project_metric_data_issues(f.actor, f.project.pk, month="2026-10")
    assert issues["count"] == 1
    assert issues["items"][0]["source_value"] == "bad"
    assert issues["items"][0]["job_id"] == broken.pk
    f.sync([f.row(有效产出量="8", 出勤工时="2")])
    report = services.project_metrics(f.actor, f.project.pk, month="2026-10")["output"]
    assert report["data_issue_count"] == 0
    assert Decimal(report["metrics"]["total_output"]["value"]) == 8


def test_basis_write_and_numeric_details_preserve_authorization(metrics_fixture, monkeypatch):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.use_cases import output_sources, project_metrics

    f = metrics_fixture
    f.configure()
    monkeypatch.setattr(output_sources, "output_allowed", lambda *a, **kw: False)
    with pytest.raises(PermissionDenied):
        services.update_output_metric_basis(
            f.actor, f.project.pk, {"version": 1, "quantity_basis": "EFFECTIVE"}
        )
    monkeypatch.setattr(project_metrics, "output_project_allowed", lambda *a, **kw: False)
    with pytest.raises(PermissionDenied):
        services.project_metric_data_issues(f.actor, f.project.pk, month="2026-10")
