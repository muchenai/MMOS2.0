from types import SimpleNamespace

import pytest

from modules.annotation import models
from modules.annotation.use_cases.output_normalization import RowError, digest, normalize, prepare
from modules.annotation.use_cases.output_person_types import classify_output_person
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, User
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableRow,
    ProjectTableSnapshot,
)


def external_row(*, record_key="", **values):
    return ProjectTableRow(
        record_key,
        {
            "项目名称": "Output",
            "日期": "2026-10-10",
            "姓名": "外部甲",
            "人员类型": "兼职",
            "工作类型": "标注",
            "出勤工时": "8",
            "产出量": "10",
            **values,
        },
    )


@pytest.mark.parametrize("person_type", ["兼职", "外包", "旌渝", "方案一"])
@pytest.mark.parametrize("employee", ["", "EXT-001"])
def test_explicit_external_identity_needs_no_hr_record(output_fixture, person_type, employee):
    result = normalize(
        output_fixture.project,
        external_row(工号=employee, 人员类型=person_type),
        source_kind="SHEETS",
    )

    assert result["person"] is None
    assert result["person_type"] == person_type
    assert result["employee_no"] == employee
    assert result["person_name"] == "外部甲"


@pytest.mark.parametrize("person_type", ["兼职", "EXTERNAL", "外部"])
def test_external_id_keeps_identity_across_name_changes_and_separates_namesakes(
    output_fixture, person_type
):
    project = output_fixture.project
    first = normalize(
        project, external_row(工号="EXT-001", 人员类型=person_type), source_kind="SHEETS"
    )
    renamed = normalize(
        project,
        external_row(工号="EXT-001", 姓名="更正后的姓名", 人员类型=person_type),
        source_kind="SHEETS",
    )
    namesake = normalize(
        project, external_row(工号="EXT-002", 人员类型=person_type), source_kind="SHEETS"
    )

    assert first["person_key"] == renamed["person_key"]
    assert first["person_key"] != namesake["person_key"]


@pytest.mark.parametrize("person_type", ["EXTERNAL", "外部"])
def test_new_generic_external_namesakes_with_distinct_ids_sync_as_distinct_people(
    sync_fixture, person_type
):
    rows = [
        external_row(工号=employee, 人员类型=person_type) for employee in ("EXT-001", "EXT-002")
    ]

    result = sync_fixture.sync(rows)

    assert result.status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.count() == 2
    assert len(set(models.ProjectOutputFact.objects.values_list("person_key", flat=True))) == 2
    assert (
        len(set(models.ProjectOutputFact.objects.values_list("external_subject_id", flat=True)))
        == 2
    )


def test_external_name_key_is_stable_by_day_and_separate_by_category_and_project(output_fixture):
    project = output_fixture.project
    first = normalize(project, external_row(), source_kind="SHEETS")
    next_day = normalize(project, external_row(日期="2026-10-11"), source_kind="SHEETS")
    other_category = normalize(project, external_row(人员类型="学校"), source_kind="SHEETS")
    other_project = SimpleNamespace(
        pk=project.pk + 1, project_code="OTHER", project_name=project.project_name
    )
    other_project_row = normalize(other_project, external_row(), source_kind="SHEETS")

    assert first["person_key"] == next_day["person_key"]
    assert first["business_key"] != next_day["business_key"]
    assert first["person_key"] != other_category["person_key"]
    assert first["person_key"] != other_project_row["person_key"]


@pytest.mark.parametrize("person_type", ["", "EXTERNAL"])
def test_optional_external_category_resolves_identity_and_is_retained(output_fixture, person_type):
    result = normalize(
        output_fixture.project,
        external_row(人员类型=person_type, 外部人员类型=[{"text": "兼职"}]),
        source_kind="BASE",
    )

    assert result["person"] is None
    assert result["person_type"] == person_type
    assert result["raw_fields"]["外部人员类型"] == [{"text": "兼职"}]
    assert result["normalized_fields"]["外部人员类型"] == "兼职"


@pytest.mark.parametrize(
    "values",
    [
        {"人员类型": "兼职"},
        {"人员类型": "外包"},
        {"人员类型": "", "外部人员类型": "兼职"},
    ],
)
def test_registered_internal_identity_rejects_external_declaration(output_fixture, values):
    with pytest.raises(RowError, match="^identity_type_conflict$"):
        normalize(
            output_fixture.project,
            external_row(工号=output_fixture.person.employee_no, **values),
            source_kind="SHEETS",
        )


@pytest.mark.parametrize(
    "values, error",
    [
        ({"工号": "MISSING", "人员类型": "内部"}, "person_not_found"),
        ({"工号": "", "人员类型": "内部"}, "unidentified_person"),
        (
            {"工号": "MISSING", "人员类型": "内部", "外部人员类型": "兼职"},
            "identity_type_conflict",
        ),
        ({"人员类型": "兼职", "外部人员类型": "学校"}, "identity_type_conflict"),
        ({"人员类型": "未分类"}, "person_type_unknown"),
    ],
)
def test_unresolved_internal_or_conflicting_category_never_falls_back_external(
    output_fixture, values, error
):
    with pytest.raises(RowError, match=f"^{error}$"):
        normalize(output_fixture.project, external_row(**values), source_kind="SHEETS")


def test_registered_external_person_remains_bound(output_fixture):
    person = Person.objects.create(
        employee_no="EXT-REGISTERED", name="登记外部", person_type="EXTERNAL"
    )
    result = normalize(
        output_fixture.project,
        external_row(工号=person.employee_no, 人员类型="兼职"),
        source_kind="SHEETS",
    )

    assert result["person"] == person


def test_external_base_rows_keep_source_ids_and_do_not_collapse_categories(output_fixture):
    rows = (
        external_row(record_key="source-a"),
        external_row(record_key="source-b", 人员类型="学校"),
    )
    snapshot = ProjectTableSnapshot(tuple(rows[0].values), rows, True, "SOURCE", ())
    valid, errors = prepare(output_fixture.project, snapshot, "BASE", {})

    assert not errors
    assert [item[2] for item in valid] == ["source-a", "source-b"]
    assert len({item[3]["person_key"] for item in valid}) == 2


def test_external_sync_replay_creates_no_hr_or_login_records(sync_fixture):
    before = [model.objects.count() for model in (Person, User, LoginGrant, FeishuIdentity)]
    row = external_row(工号="EXT-001")
    first = sync_fixture.sync([row])
    second = sync_fixture.sync([row])

    assert first.status == "SUCCEEDED"
    assert second.status == "SUCCEEDED" and second.updated_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    assert models.ProjectOutputFact.objects.get().person_id is None
    assert models.ProjectOutputRevision.objects.count() == 1
    participation = models.ProjectOutputParticipation.objects.get()
    assert participation.person_id is None
    assert (
        participation.external_subject_id
        == models.ProjectOutputFact.objects.get().external_subject_id
    )
    assert [model.objects.count() for model in (Person, User, LoginGrant, FeishuIdentity)] == before


def test_shared_classification_rejects_two_conflicting_external_categories():
    fact = SimpleNamespace(person_type="兼职", person_id=None, raw_fields={"外部人员类型": "学校"})

    result = classify_output_person(fact)

    assert result.kind == "unknown"
    assert result.reason == "SOURCE_TYPE_CONFLICT"


@pytest.mark.parametrize("category", ["", "兼职"])
def test_legacy_generic_external_sheet_replay_preserves_source_and_person_keys(
    sync_fixture, category
):
    row = external_row(人员类型="EXTERNAL", 工号="LEGACY-EXT", 外部人员类型=category)
    assert sync_fixture.sync([row]).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    legacy_person_key = digest(["external", "外部甲"])
    legacy_business_key = digest(
        [sync_fixture.project.pk, "", legacy_person_key, "标注", "2026-10-10", "DETAIL"]
    )
    models.ProjectOutputFact.objects.filter(pk=fact.pk).update(
        person_key=legacy_person_key,
        business_key=legacy_business_key,
        source_record_key=legacy_business_key,
    )

    replay = sync_fixture.sync([row])

    assert replay.status == "SUCCEEDED" and replay.updated_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    fact.refresh_from_db()
    assert fact.person_key == legacy_person_key
    assert fact.business_key == legacy_business_key
    assert fact.source_record_key == legacy_business_key


def test_conflicting_legacy_external_keys_are_not_silently_merged(output_fixture):
    existing = {
        key: SimpleNamespace(
            person_id=None,
            person_type="EXTERNAL",
            employee_no="EXT-001",
            person_name="外部甲",
            person_key=key,
            record_kind="DETAIL",
            business_key=key,
            source_record_key=key,
            raw_fields={"外部人员类型": "兼职"},
        )
        for key in ("legacy-key", "other-key")
    }
    row = external_row(人员类型="EXTERNAL", 工号="EXT-001", 外部人员类型="兼职")
    snapshot = ProjectTableSnapshot(tuple(row.values), (row,), True, "SOURCE", ())

    valid, errors = prepare(output_fixture.project, snapshot, "SHEETS", existing)

    assert not valid
    assert [error[2] for error in errors] == ["identity_type_conflict"]


def test_legacy_summary_identity_cannot_replace_external_detail_identity(output_fixture):
    summary = SimpleNamespace(
        person_id=None,
        person_type="EXTERNAL",
        employee_no="",
        person_name="外部甲",
        person_key="",
        business_key="summary",
        source_record_key="summary",
        record_kind="SUMMARY",
        raw_fields={"外部人员类型": "兼职"},
    )
    row = external_row()
    snapshot = ProjectTableSnapshot(tuple(row.values), (row,), True, "SOURCE", ())

    valid, errors = prepare(output_fixture.project, snapshot, "SHEETS", {"summary": summary})

    assert not errors
    assert valid[0][3]["person_key"]


@pytest.mark.parametrize("legacy", [False, True], ids=["new-key", "legacy-key"])
@pytest.mark.parametrize("employee", ["", "EXT-001"], ids=["name", "external-id"])
def test_external_identity_survives_category_column_omission_and_restoration(
    sync_fixture, legacy, employee
):
    row = external_row(人员类型="EXTERNAL", 工号=employee, 外部人员类型="兼职")
    assert sync_fixture.sync([row]).status == "SUCCEEDED"
    fact = models.ProjectOutputFact.objects.get()
    if legacy:
        legacy_person_key = digest(["external", "外部甲"])
        legacy_business_key = digest(
            [sync_fixture.project.pk, "", legacy_person_key, "标注", "2026-10-10", "DETAIL"]
        )
        models.ProjectOutputFact.objects.filter(pk=fact.pk).update(
            person_key=legacy_person_key,
            business_key=legacy_business_key,
            source_record_key=legacy_business_key,
        )
        fact.refresh_from_db()
    expected_keys = (fact.person_key, fact.business_key, fact.source_record_key)
    revisions = models.ProjectOutputRevision.objects.count()

    omitted = sync_fixture.sync(
        [external_row(人员类型="EXTERNAL", 工号=employee)],
        headers=tuple(key for key in OUTPUT_COLUMNS if key != "外部人员类型"),
    )

    assert omitted.status == "SUCCEEDED" and omitted.updated_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    fact.refresh_from_db()
    assert (fact.person_key, fact.business_key, fact.source_record_key) == expected_keys
    assert "外部人员类型" in fact.missing_columns
    assert fact.normalized_fields["外部人员类型"] == "兼职"

    restored = sync_fixture.sync([row])

    assert restored.status == "SUCCEEDED" and restored.updated_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    fact.refresh_from_db()
    assert (fact.person_key, fact.business_key, fact.source_record_key) == expected_keys
    assert "外部人员类型" not in fact.missing_columns
    assert fact.person_id is None
    assert models.ProjectOutputRevision.objects.count() == revisions


@pytest.mark.parametrize("shared_key", [False, True])
def test_missing_external_category_rejects_ambiguous_prior_categories(output_fixture, shared_key):
    existing = {
        category: SimpleNamespace(
            person_id=None,
            person_type="EXTERNAL",
            employee_no="EXT-001",
            person_name="外部甲",
            person_key="legacy-key" if shared_key else category,
            record_kind="DETAIL",
            business_key=category,
            source_record_key=category,
            normalized_fields={"外部人员类型": category},
            missing_columns=["外部人员类型"],
        )
        for category in ("兼职", "学校")
    }
    row = external_row(人员类型="EXTERNAL", 工号="EXT-001")
    snapshot = ProjectTableSnapshot(tuple(row.values), (row,), True, "SOURCE", ())

    valid, errors = prepare(output_fixture.project, snapshot, "SHEETS", existing)

    assert not valid
    assert [error[2] for error in errors] == ["identity_type_conflict"]
