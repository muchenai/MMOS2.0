from types import SimpleNamespace

import pytest

from modules.annotation.use_cases.output_normalization import prepare
from modules.annotation.use_cases.output_source_validation import validate_output_headers
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableRow,
    ProjectTableSnapshot,
    ProjectTableSourceError,
)


def project_row(value, **extra):
    return ProjectTableRow(
        "r1",
        {"项目名称": value, "日期": "2026-10-10", "人员类型": "项目汇总", "产出量": "10", **extra},
    )


def prepared(rows, kind="SHEETS", existing=None):
    project = SimpleNamespace(pk=1, project_code="P1", project_name="Project A")
    snapshot = ProjectTableSnapshot(tuple(OUTPUT_COLUMNS), tuple(rows), True, "SOURCE", ())
    return prepare(project, snapshot, kind, existing or {})


@pytest.mark.parametrize("kind", ["SHEETS", "BASE", "FILE"])
def test_foreign_project_rows_do_not_enter_duplicate_or_person_validation(kind):
    valid, errors = prepared(
        [project_row("Project A"), project_row("Other", 工号="UNKNOWN", 日期="bad")], kind
    )
    assert len(valid) == 1
    assert errors == []
    assert valid[0][3]["output_quantity"] == 10


@pytest.mark.parametrize("kind", ["SHEETS", "BASE", "FILE"])
@pytest.mark.parametrize(
    "name", ["Project A", " project a\u3000", ["Project A"], [{"text": "Project "}, {"text": "A"}]]
)
def test_project_name_uses_single_selected_display_text(kind, name):
    valid, errors = prepared([project_row(name)], kind)
    assert len(valid) == 1 and errors == []
    assert valid[0][3]["normalized_fields"]["项目名称"].lower() == "project a"


@pytest.mark.parametrize(
    "name", [None, "", "  ", [], [""], ["Project A", "Other"], {"id": "option-only"}, True, 12]
)
def test_missing_or_ambiguous_project_name_never_imports(name):
    valid, errors = prepared([project_row(name)])
    assert valid == []
    assert len(errors) == 1
    assert errors[0][2] in {"missing_project_name", "invalid_project_name"}


@pytest.mark.parametrize("name", ["Project", "Project A child", "Other"])
def test_name_match_is_not_substring_or_fuzzy(name):
    assert prepared([project_row(name)]) == ([], [])


def test_missing_live_base_name_does_not_fall_back_to_old_saved_name():
    row = project_row(None)
    old = SimpleNamespace(raw_fields={"项目名称": "Project A"})
    valid, errors = prepared([row], "BASE", {"r1": old})
    assert valid == [] and errors[0][2] == "missing_project_name"


def test_project_name_header_is_required():
    with pytest.raises(ProjectTableSourceError, match="missing_project_name_column"):
        validate_output_headers(("日期", "工号", "产出量"))


@pytest.mark.parametrize("kind", ["SHEETS", "FILE"])
def test_first_column_section_notes_do_not_become_project_name_errors(kind):
    valid, errors = prepared(
        [
            project_row("Project A"),
            ProjectTableRow("", {"日期": "专家众测checklist", "姓名": None}),
        ],
        kind,
    )
    assert len(valid) == 1
    assert errors == []


@pytest.mark.parametrize(
    "values",
    [
        {"日期": "专家众测checklist", "出勤工时": 0},
        {"日期": "专家众测checklist", "工号": "UNKNOWN"},
        {"日期": "专家众测checklist", "自定义字段": "实际业务内容"},
        {"日期": "2026-10-10"},
        {"日期": "2026-02-30"},
        {"日期": 0},
        {"日期": "#REF!"},
        {"日期": "=IMPORTRANGE()"},
    ],
)
def test_note_detection_does_not_hide_invalid_business_rows(values):
    valid, errors = prepared([ProjectTableRow("", values)])
    assert valid == [] and len(errors) == 1


def test_base_records_are_not_sheet_section_titles():
    valid, errors = prepared([ProjectTableRow("r1", {"日期": "专家众测checklist"})], "BASE")
    assert valid == [] and len(errors) == 1


def test_mapping_cannot_turn_populated_unknown_columns_into_an_empty_note():
    from modules.annotation.use_cases.output_mapping import map_snapshot

    project = SimpleNamespace(pk=1, project_code="P1", project_name="Project A")
    snapshot = ProjectTableSnapshot(
        ("日期", "项目名称", "人员类型", "实际产量", "自定义字段"),
        (ProjectTableRow("", {"日期": "专家众测checklist", "自定义字段": "实际业务内容"}),),
        True,
        "SOURCE",
        (),
    )
    mapped = map_snapshot(snapshot, {"产出量": "实际产量"})
    valid, errors = prepare(project, mapped, "SHEETS", {})
    assert valid == [] and len(errors) == 1


@pytest.mark.parametrize(
    "headers", [["日期", "项目名称", "人员类型", ""], ["日期", "项目名称", "人员类型"]]
)
def test_unnamed_or_trailing_populated_cells_are_not_section_notes(headers):
    from modules.integration.use_cases.project_tables import _snapshot

    project = SimpleNamespace(pk=1, project_code="P1", project_name="Project A")
    snapshot = _snapshot([headers, ["专家众测checklist", None, None, "实际业务内容"]], "SOURCE")
    valid, errors = prepare(project, snapshot, "SHEETS", {})
    assert valid == [] and len(errors) == 1


def test_section_notes_are_not_whole_sheet_deletion_evidence(sync_fixture):
    from modules.annotation import models

    f = sync_fixture
    f.sync([f.row(), f.row(日期="2026-10-11")])
    job = f.sync([f.row(), ProjectTableRow("", {"日期": "专家众测checklist"})])
    assert job.status == "SUCCEEDED" and job.error_count == 0
    assert job.deletion_status == "PENDING_VERIFICATION"
    assert models.ProjectOutputFact.objects.count() == 2


def test_shared_sheet_sync_imports_only_own_project(sync_fixture):
    from modules.annotation import models

    f = sync_fixture
    job = f.sync([f.row(), f.row(项目名称="Other", 日期="bad", 工号="UNKNOWN", 产出量="#REF!")])
    assert job.status == "SUCCEEDED"
    assert (job.processed_count, job.error_count, job.updated_count) == (1, 0, 1)
    assert models.ProjectOutputFact.objects.get().project_id == f.project.pk
    assert not models.ProjectOutputError.objects.exists()


def test_no_matching_project_does_not_succeed_or_delete_history(sync_fixture):
    from modules.annotation import models

    f = sync_fixture
    f.sync([f.row()])
    job = f.sync([f.row(项目名称="Other")])
    assert job.status == "FAILED" and job.error_code == "project_name_not_found"
    assert job.updated_count == job.deleted_count == 0
    assert models.ProjectOutputFact.objects.count() == 1


def test_missing_project_column_preserves_existing_facts(sync_fixture):
    from modules.annotation import models

    f = sync_fixture
    f.sync([f.row()])
    job = f.sync([f.row(产出量="999")], headers=("日期", "工号", "产出量"))
    assert job.status == "FAILED" and job.error_code == "missing_project_name_column"
    assert models.ProjectOutputFact.objects.get().output_quantity == 10


def test_project_filter_is_not_whole_sheet_deletion_evidence(sync_fixture):
    from modules.annotation import models

    f = sync_fixture
    f.sync([f.row(), f.row(日期="2026-10-11")])
    job = f.sync([f.row(), f.row(项目名称="Other", 日期="2026-10-11")])
    assert job.status == "SUCCEEDED" and job.updated_count == job.deleted_count == 0
    assert job.deletion_status == "PENDING_VERIFICATION"
    assert models.ProjectOutputFact.objects.count() == 2


def test_rename_during_read_cannot_publish_under_stale_name(sync_fixture, monkeypatch):
    from modules.annotation import models, services
    from modules.annotation.use_cases import output_sources

    f = sync_fixture

    def read(*args, **kwargs):
        models.Project.objects.filter(pk=f.project.pk).update(project_name="Renamed")
        row = f.row()
        return ProjectTableSnapshot(tuple(OUTPUT_COLUMNS), (row,), True, "SOURCE", ())

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", read)
    job = f.job()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "FAILED" and job.error_code == "project_name_changed"
    assert not models.ProjectOutputFact.objects.exists()
