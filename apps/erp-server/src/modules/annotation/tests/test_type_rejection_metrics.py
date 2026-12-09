from datetime import date

from modules.annotation.models import ProjectOutputError, ProjectOutputFact, ProjectOutputSyncJob
from modules.annotation.tests.test_output_effective_policy import accepted
from modules.annotation.tests.test_project_metrics import metrics_fixture as metrics_fixture
from modules.annotation.use_cases.project_metric_numbers import rejected_number_issues
from modules.annotation.use_cases.project_metrics import summarize_metrics


def test_rejected_type_preserves_fact_but_excludes_it_until_valid_observation(
    metrics_fixture, sync_fixture
):
    f = sync_fixture
    f.sync([f.row()])
    fact = ProjectOutputFact.objects.get()
    rejected = f.job()
    ProjectOutputSyncJob.objects.filter(pk=rejected.pk).update(status="PARTIAL")
    ProjectOutputError.objects.create(
        job=rejected,
        row_index=0,
        source_record_key=fact.source_record_key,
        code="person_type_unknown",
        raw_fields={
            "日期": "2026-10-10",
            "工号": f.person.employee_no,
            "姓名": f.person.name,
            "人员类型": "未知类型",
            "工作类型": "标注",
        },
    )
    issues = rejected_number_issues(
        f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
    )
    assert len(issues) == 1
    assert issues[0]["reason"] == "REJECTED_PERSON_TYPE"
    assert issues[0]["column"] == "人员类型"
    assert ProjectOutputFact.objects.filter(pk=fact.pk).exists()
    assert summarize_metrics([fact], rejected_issues=issues)["detail_count"] == 0
    from modules.annotation import services

    details = services.project_metric_data_issues(f.actor, f.project.pk, month="2026-10")
    assert details["count"] == 1
    assert details["items"][0]["reason"] == "REJECTED_PERSON_TYPE"
    f.sync([f.row()])
    assert (
        rejected_number_issues(
            f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
        )
        == []
    )


def test_type_error_business_key_excludes_retained_multiline_facts(sync_fixture):
    from modules.annotation.models import OutputPersonType
    from modules.annotation.use_cases import output_person_type_settings as settings_service
    from modules.annotation.use_cases.output_person_type_registry import registry_snapshot
    from modules.iam.models import User

    f = sync_fixture
    f.sync(
        [
            f.row(工号="", 姓名="外部甲", 人员类型="兼职", 产出量="10"),
            f.row(工号="", 姓名="外部甲", 人员类型="兼职", 产出量="20"),
        ]
    )
    facts = list(ProjectOutputFact.objects.all())
    admin = User.objects.create(username="type-rejection-admin", is_superuser=True)
    item = OutputPersonType.objects.get(billing_key="兼职")
    settings_service.update_output_person_type(
        admin,
        item.pk,
        name=item.name,
        aliases=[],
        enabled=False,
        notes="",
        version=item.version,
        registry_version=registry_snapshot()["version"],
    )
    rejected = f.sync([f.row(工号="", 姓名="外部甲", 人员类型="兼职", 产出量="15")])
    assert rejected.row_errors.get().code == "person_type_disabled"
    assert rejected.row_errors.get().source_record_key == facts[0].business_key
    issues = rejected_number_issues(
        f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
    )
    assert summarize_metrics(facts, rejected_issues=issues)["detail_count"] == 0


def test_unkeyed_type_error_excludes_only_older_facts_on_its_day(sync_fixture):
    f = sync_fixture
    f.sync([f.row(), f.row(日期="2026-10-11")])
    original = ProjectOutputFact.objects.get(work_date=date(2026, 10, 10))
    f.sync(
        [
            f.row(人员类型="内部", 外部人员类型="兼职"),
            f.row(工作类型="质检", 产出量="7"),
            f.row(日期="2026-10-11"),
        ]
    )
    facts = list(ProjectOutputFact.objects.all())
    issues = rejected_number_issues(
        f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
    )
    summary = summarize_metrics(facts, rejected_issues=issues)
    assert summary["detail_count"] == 2
    assert summary["metrics"]["total_output"]["value"] == "17"
    assert ProjectOutputFact.objects.filter(pk=original.pk).exists()
    f.sync([f.row(), f.row(工作类型="质检", 产出量="7"), f.row(日期="2026-10-11")])
    assert (
        rejected_number_issues(
            f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31)
        )
        == []
    )


def test_operating_calculation_excludes_type_rejected_fact_and_recovers(sync_fixture):
    from types import SimpleNamespace

    from modules.annotation.pricing import PricingMethod
    from modules.annotation.use_cases.operations.aggregation import calculate_week
    from modules.annotation.use_cases.operations.sources import load_report_sources

    f = sync_fixture
    # Source 有效产出量 only replaces 产出量 inside an accepted period.
    accepted(f, end=date(2026, 10, 11))
    f.sync([f.row(有效产出量="10", 出勤工时="8")])
    f.sync(
        [
            f.row(人员类型="外部", 外部人员类型="Unknown"),
            f.row(日期="2026-10-11", 有效产出量="7", 出勤工时="4"),
        ]
    )
    report = SimpleNamespace(
        project=f.project,
        week_start=date(2026, 10, 9),
        first_submitted_at=None,
        pk=1,
        version=1,
        desired_version=1,
    )

    def calculated():
        source = load_report_sources(report)
        return calculate_week(
            source["inputs"],
            pricing_method=PricingMethod.PIECEWORK,
            unit_price=1,
            checked_quantity=None,
            subsidy=0,
            extra_cost=0,
        )

    result = calculated()
    assert result.metrics["automatic_quantity"].value == 7
    assert "stale:rejected_person_type" in result.issues
    f.sync(
        [
            f.row(有效产出量="10", 出勤工时="8"),
            f.row(日期="2026-10-11", 有效产出量="7", 出勤工时="4"),
        ]
    )
    result = calculated()
    assert result.metrics["automatic_quantity"].value == 17
    assert "stale:rejected_person_type" not in result.issues


def test_verified_successful_source_removal_clears_unmatched_type_error(sync_fixture):
    f = sync_fixture
    invalid = f.row(工号="", 姓名="外部未知", 人员类型="Unknown")
    rejected = f.sync([invalid])
    assert rejected.status == "FAILED"
    period = (f.project, f.config.logical_source_id, date(2026, 10, 1), date(2026, 10, 31))
    assert len(rejected_number_issues(*period)) == 1
    cleared = f.sync([], headers=tuple(invalid.values))
    assert cleared.status == "SUCCEEDED"
    assert cleared.deletion_status == "VERIFIED"
    assert rejected_number_issues(*period) == []
    f.sync([invalid])
    assert len(rejected_number_issues(*period)) == 1


def test_type_rejection_scopes_by_retained_fact_not_changed_source_fields(
    sync_fixture, monkeypatch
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
    f.sync([integration.ProjectTableRow("r1", f.row(确认状态="已确认", 工作类型="试标").values)])
    fact = ProjectOutputFact.objects.get()
    f.sync(
        [
            integration.ProjectTableRow(
                "r1",
                f.row(
                    人员类型="外部",
                    外部人员类型="Unknown",
                    确认状态="待确认",
                    日期="2026-10-11",
                    工作类型="质检",
                ).values,
            )
        ]
    )
    # The failed edit was observed in a new date window, outside the retained fact's day.
    ProjectOutputSyncJob.objects.filter(pk=ProjectOutputSyncJob.objects.latest("pk").pk).update(
        date_from=date(2026, 10, 11), date_to=date(2026, 10, 11)
    )
    issues = rejected_number_issues(
        f.project, f.config.logical_source_id, date(2026, 10, 10), date(2026, 10, 10), "已确认"
    )
    assert len(issues) == 1
    assert issues[0]["work_date"] == date(2026, 10, 10)
    assert summarize_metrics([fact], rejected_issues=issues)["detail_count"] == 0


def test_operating_type_exclusion_survives_same_source_config_version_change(sync_fixture):
    from types import SimpleNamespace

    from modules.annotation.use_cases.operations.source_reads import ReportSourceReads
    from modules.annotation.use_cases.operations.sources import load_report_sources

    f = sync_fixture
    f.sync([f.row(有效产出量="10")])
    f.sync([f.row(人员类型="外部", 外部人员类型="Unknown")])
    f.config.version += 1
    f.config.save()
    report = SimpleNamespace(
        project=f.project,
        project_id=f.project.pk,
        week_start=date(2026, 10, 9),
        first_submitted_at=None,
        pk=1,
        version=1,
        desired_version=1,
    )
    for reads in (None, ReportSourceReads([report])):
        source = load_report_sources(report, source_reads=reads)
        assert "stale:rejected_person_type" in source["inputs"][0].issues
