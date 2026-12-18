from datetime import date
from decimal import Decimal

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.annotation.tests.test_output_effective_policy import accepted
from modules.annotation.tests.test_project_metrics import metrics_fixture as metrics_fixture
from modules.annotation.tests.test_project_metrics import row
from modules.annotation.use_cases.project_metric_numbers import rejected_number_issues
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
    for month in ("", "2026-10"):
        report = services.project_metrics(f.actor, f.project.pk, month=month)["output"]
        assert report["data_issue_count"] == 1
        assert report["metrics"]["total_output"]["value"] is None
        issues = services.project_metric_data_issues(f.actor, f.project.pk, month=month)
        assert issues["count"] == 1
        assert issues["items"][0]["source_value"] == "bad"
        assert issues["items"][0]["job_id"] == broken.pk
    for start, end in ((broken.date_from, None), (None, broken.date_to)):
        issues = rejected_number_issues(f.project, broken.logical_source_id, start, end)
        assert [issue["job_id"] for issue in issues] == [broken.pk]
    f.sync([f.row(有效产出量="8", 出勤工时="2")])
    for month in ("", "2026-10"):
        report = services.project_metrics(f.actor, f.project.pk, month=month)["output"]
        assert report["data_issue_count"] == 0
        assert Decimal(report["metrics"]["total_output"]["value"]) == 8


@pytest.mark.parametrize("edit_day", [date(2026, 10, 10), date(2026, 11, 1)])
def test_rejected_number_follows_retained_date_status_and_work_until_corrected(
    metrics_fixture, sync_fixture, monkeypatch, edit_day
):
    from modules.integration import services as integration

    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )

    def sync(day, status, work, quantity):
        row = f.row(日期=day.isoformat(), 确认状态=status, 工作类型=work, 产出量=quantity)
        snapshot = integration.ProjectTableSnapshot(
            tuple(integration.OUTPUT_COLUMNS),
            (integration.ProjectTableRow("r1", row.values),),
            True,
            "SOURCE",
            (),
        )
        monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: snapshot)
        job = f.job()
        models.ProjectOutputSyncJob.objects.filter(pk=job.pk).update(date_from=day, date_to=day)
        services.execute_output_sync(job.pk)
        return job

    old_day = date(2026, 10, 10)
    sync(old_day, "已确认", "试标", "10")
    fact = models.ProjectOutputFact.objects.get(project=f.project)
    rejected = sync(edit_day, "待确认", "质检", "bad")
    error = rejected.row_errors.get()
    assert error.code == "invalid_number" and error.source_record_key == fact.source_record_key
    assert models.ProjectOutputFact.objects.filter(pk=fact.pk, output_quantity=10).exists()
    confirmed = dict(month="2026-10", confirmation_status="已确认")
    output = services.project_metrics(f.actor, f.project.pk, **confirmed)["output"]
    assert output["detail_count"] == 0 and output["data_issue_count"] == 1
    assert output["metrics"]["total_output"]["value"] is None
    issues = services.project_metric_data_issues(f.actor, f.project.pk, **confirmed)
    assert issues["count"] == 1 and issues["items"][0]["work_date"] == old_day
    assert issues["items"][0]["job_id"] == rejected.pk
    source = f.config.logical_source_id
    assert not rejected_number_issues(f.project, source, edit_day, edit_day, "待确认")
    assert len(rejected_number_issues(f.project, source, None, None)) == 1
    with monkeypatch.context() as patch:
        patch.setattr(f.project, "status", "TRIAL")
        assert len(rejected_number_issues(f.project, source, old_day, old_day)) == 1

    sync(edit_day, "待确认", "质检", "7")
    assert not rejected_number_issues(f.project, source, old_day, old_day)
    recovered = services.project_metrics(
        f.actor, f.project.pk, date_from=edit_day, date_to=edit_day, confirmation_status="待确认"
    )["output"]
    assert recovered["detail_count"] == 1 and recovered["data_issue_count"] == 0
    assert Decimal(recovered["metrics"]["total_output"]["value"]) == 7


def test_numeric_rejection_excludes_retained_multiline_business_key(metrics_fixture, sync_fixture):
    f = sync_fixture
    f.sync([f.row(产出量="12"), f.row(产出量="1")])
    rejected = f.sync([f.row(产出量="bad")])
    facts = list(models.ProjectOutputFact.objects.filter(project=f.project))
    assert len(facts) == 2
    assert {row.business_key for row in facts} == {rejected.row_errors.get().source_record_key}
    for month in ("", "2026-10"):
        output = services.project_metrics(f.actor, f.project.pk, month=month)["output"]
        assert output["metrics"]["total_output"]["value"] is None
        assert output["data_issue_count"] == 1
    f.sync([f.row(产出量="12"), f.row(产出量="1")])
    output = services.project_metrics(f.actor, f.project.pk)["output"]
    assert Decimal(output["metrics"]["total_output"]["value"]) == 13
    assert output["data_issue_count"] == 0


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
