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
    assert "日期" in str(error.value)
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
            headers=("记录日期", "员工编码", "项目", "说明"), complete=True, errors=()
        ),
    )
    preview = services.preview_output_source(
        f.actor,
        f.project.pk,
        dict(version=0, table_url="https://tenant.feishu.cn/sheets/doc?sheet=s"),
    )
    assert preview["actual_columns"] == ["记录日期", "员工编码", "项目", "说明"]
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
            headers=("日期", "人员类型", "产出量", "项目名称"), complete=True, errors=()
        ),
    )
    assert f.configure()["status"] == "CONFIGURED"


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
    job = f.sync([f.row(备注="=IMPORTRANGE(private)")])
    assert job.status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    assert "备注" not in fact.raw_fields
    assert fact.output_quantity == Decimal("10")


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
