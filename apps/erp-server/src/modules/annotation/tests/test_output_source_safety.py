from decimal import Decimal
from types import SimpleNamespace

import pytest
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.integration import services as integration


@pytest.mark.parametrize("headers", [(), ("工号",), ("备注",), ("日期", "姓名")])
def test_unusable_empty_source_cannot_delete_history(sync_fixture, headers):
    f = sync_fixture
    f.sync([f.row()])
    before_revisions = models.ProjectOutputRevision.objects.count()
    job = f.sync([], headers=headers)
    assert job.status == "FAILED"
    assert job.error_code == "invalid_output_headers"
    assert job.deleted_count == 0
    assert models.ProjectOutputFact.objects.get().output_quantity == Decimal("10")
    assert models.ProjectOutputRevision.objects.count() == before_revisions
    assert not models.ProjectOutputDeletionLog.objects.exists()


@pytest.mark.parametrize("headers", [("工号",), ("日期", "姓名"), ("随便一列",)])
def test_source_save_rejects_unusable_headers_preserving_configuration(
    output_fixture, monkeypatch, headers
):
    f = output_fixture
    good = f.configure()
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(headers=headers, complete=True, errors=()),
    )
    with pytest.raises(HttpError) as error:
        f.configure(version=1)
    assert error.value.status_code == 422
    assert "产出必填字段" in str(error.value)
    assert services.project_output_configuration(f.actor, f.project.pk) == good
    assert models.ProjectOutputConfigurationEvent.objects.count() == 1


def test_custom_identity_headers_can_be_previewed_then_explicitly_mapped(
    output_fixture, monkeypatch
):
    f = output_fixture
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(
            headers=(
                "记录日期",
                "员工编码",
                "项目",
                "说明",
                *(c for c in integration.OUTPUT_COLUMNS if c not in {"日期", "工号", "项目名称"}),
            ),
            complete=True,
            errors=(),
        ),
    )
    preview = services.preview_output_source(
        f.actor,
        f.project.pk,
        dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc?sheet=s"),
    )
    assert preview["actual_columns"][:4] == ["记录日期", "员工编码", "项目", "说明"]
    result = f.configure(
        field_mapping={"日期": "记录日期", "工号": "员工编码", "项目名称": "项目"},
        mapping_confirmed=True,
    )
    assert result["status"] == "CONFIGURED"
    assert result["field_mapping"] == {"日期": "记录日期", "工号": "员工编码", "项目名称": "项目"}


def test_summary_only_source_can_be_configured(output_fixture, monkeypatch):
    f = output_fixture
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(
            headers=integration.OUTPUT_COLUMNS, complete=True, errors=()
        ),
    )
    assert f.configure()["status"] == "CONFIGURED"


@pytest.mark.parametrize("identity_column", ["工号", "人员类型"])
def test_document_required_headers_allow_optional_output_fields_to_be_omitted(
    output_fixture, monkeypatch, identity_column
):
    f = output_fixture
    headers = ("日期", "姓名", "项目名称", "工作类型", "出勤工时", identity_column)
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(headers=headers, complete=True, errors=()),
    )

    saved = f.configure()

    assert saved["status"] == "CONFIGURED"
    assert saved["sync_ready"] is True
    assert set(saved["missing_columns"]) == set(integration.OUTPUT_COLUMNS) - set(headers)


def test_document_required_headers_reject_missing_identity_columns(output_fixture, monkeypatch):
    f = output_fixture
    headers = ("日期", "姓名", "项目名称", "工作类型", "出勤工时")
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(headers=headers, complete=True, errors=()),
    )

    with pytest.raises(HttpError) as error:
        f.configure()

    assert error.value.status_code == 422
    assert "必填" in str(error.value)


def test_computed_preview_exposes_read_mode(output_fixture, monkeypatch):
    f = output_fixture
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(
            headers=("工号", "日期", "项目名称"),
            complete=True,
            errors=(),
            read_mode="CALCULATED",
        ),
    )
    preview = services.preview_output_source(
        f.actor,
        f.project.pk,
        dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc?sheet=s"),
    )
    assert preview["read_mode"] == "CALCULATED"


def test_computed_sync_updates_values_but_preserves_missing_history(sync_fixture, monkeypatch):
    f = sync_fixture
    f.sync([f.row(), f.row(**{"日期": "2026-10-11"})])
    snapshot = integration.ProjectTableSnapshot(
        headers=integration.OUTPUT_COLUMNS,
        rows=(f.row(**{"产出量": "12", "日期": "2026/10/10"}),),
        complete=True,
        scope="SOURCE",
        errors=(),
        read_mode="CALCULATED",
        revision="157",
        content_digest="a" * 64,
    )
    monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: snapshot)
    job = f.job()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
    assert job.deleted_count == 0
    assert models.ProjectOutputFact.objects.count() == 2
    assert models.ProjectOutputFact.objects.get(work_date="2026-10-10").output_quantity == 12
    assert not models.ProjectOutputDeletionLog.objects.exists()
    assert job.schema_attempts[-1]["read_mode"] == "CALCULATED"
    assert job.schema_attempts[-1]["source_revision"] == "157"


@pytest.mark.parametrize("code", ["calculated_source_incomplete", "calculated_source_changed"])
def test_computed_read_failure_does_not_publish_partial_values(sync_fixture, monkeypatch, code):
    f = sync_fixture
    f.sync([f.row()])
    before = models.ProjectOutputRevision.objects.count()

    def fail(*a, **kw):
        raise integration.ProjectTableSourceError(code, read_mode="CALCULATED")

    monkeypatch.setattr(integration, "read_project_table_source", fail)
    job = f.job()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.error_code == code
    assert job.schema_attempts[-1]["read_mode"] == "CALCULATED"
    assert job.status == ("QUEUED" if code == "calculated_source_changed" else "FAILED")
    assert models.ProjectOutputFact.objects.get().output_quantity == 10
    assert models.ProjectOutputRevision.objects.count() == before


@pytest.mark.parametrize(
    "fields",
    [
        {"姓名": 'IF(A2="","",A2)'},
        {"产出量": "=SUM(A1:A3)"},
        {"日期": "#REF!"},
        {"姓名": "HLOOKUP(A2,A1:C3,2,FALSE)"},
        {"姓名": 'TEXT(A2,"yyyy-mm-dd")'},
        {"工作类型": "COUNTIF(A2:A5,1)"},
    ],
)
def test_formula_residue_in_matched_fields_preserves_entire_snapshot(sync_fixture, fields):
    f = sync_fixture
    f.sync([f.row()])
    job = f.sync([f.row(**{"产出量": "99", **fields})])
    assert job.status == "FAILED"
    assert job.error_code == "source_formula_not_expanded"
    assert models.ProjectOutputFact.objects.get().output_quantity == Decimal("10")
    assert job.updated_count == 0 and job.deleted_count == 0


def test_formula_in_unmatched_field_is_ignored(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(未映射说明="=IMPORTRANGE(private)")])
    assert job.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert "备注" not in fact.raw_fields
    assert fact.output_quantity == Decimal("10")


@pytest.mark.parametrize("mapped", [True, False])
def test_calculated_error_values_follow_existing_field_mapping_rules(
    sync_fixture, monkeypatch, mapped
):
    f = sync_fixture
    f.sync([f.row()])
    column = "产出量" if mapped else "人员所属"
    row = f.row(**{column: "#N/A"})
    snapshot = integration.ProjectTableSnapshot(
        tuple(dict.fromkeys((*integration.OUTPUT_COLUMNS, *row.values))),
        (row,),
        True,
        "SOURCE",
        (),
        read_mode="CALCULATED",
    )
    monkeypatch.setattr(integration, "read_project_table_source", lambda *a, **kw: snapshot)
    job = f.job()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == ("FAILED" if mapped else "SUCCEEDED")
    assert models.ProjectOutputFact.objects.get().output_quantity == 10
    assert job.deleted_count == 0


@pytest.mark.parametrize("action", ["preview", "save"])
@pytest.mark.parametrize("code", ["unsupported_source_formula", "source_formula_not_expanded"])
def test_formula_source_errors_provide_actionable_guidance(
    output_fixture, monkeypatch, action, code
):
    f = output_fixture

    def fail(*a, **kw):
        raise integration.ProjectTableSourceError(code)

    monkeypatch.setattr(integration, "read_project_table_source", fail)
    with pytest.raises(HttpError) as error:
        if action == "save":
            f.configure()
        else:
            services.preview_output_source(
                f.actor,
                f.project.pk,
                dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc?sheet=s"),
            )
    assert error.value.status_code == 422
    assert "公式" in str(error.value)
    assert code not in str(error.value)


@pytest.mark.parametrize(
    "omitted", [None, "子任务名称", "备注", "特殊人员备注", "质检通过量", "外部人员类型"]
)
def test_standard_22_columns_save_with_optional_extensions_omitted(
    output_fixture, monkeypatch, omitted
):
    optional = {"子任务名称", "备注", "特殊人员备注", "质检通过量", "外部人员类型"}
    headers = tuple(
        column
        for column in integration.OUTPUT_COLUMNS
        if column not in (optional if omitted is None else {omitted})
    )
    if omitted is None:
        assert len(headers) == 22
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: SimpleNamespace(headers=headers, complete=True, errors=()),
    )
    saved = output_fixture.configure()
    assert saved["status"] == "CONFIGURED"
    assert saved["version"] == 1
    assert saved["sync_ready"] is True
