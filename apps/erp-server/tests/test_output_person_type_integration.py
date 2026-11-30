from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from modules.annotation.use_cases import output_person_types as types
from modules.annotation.use_cases.operations.aggregation import OutputInput, external_output_cost

REGISTRY = {
    "version": 7,
    "types": [
        {
            "code": "opt_custom",
            "billing_key": "opt_custom",
            "name": "新团队",
            "aliases": ["CUSTOM"],
            "enabled": True,
        }
    ],
}


def fact(**changes):
    data = dict(
        person_type=" custom ",
        person_id=None,
        normalized_fields={},
        raw_fields={},
        missing_columns=[],
    )
    data.update(changes)
    return SimpleNamespace(**data)


def test_registry_alias_is_external_but_legacy_reads_do_not_reinterpret():
    item = fact()
    assert types.classify_output_person(item).kind == "unknown"
    assert types.classify_output_person(item, registry=REGISTRY).kind == "external"


def test_snapshot_freezes_billing_name_and_current_master_conflicts():
    item = fact()
    item.person_type_snapshot = types.build_person_type_snapshot(item, REGISTRY)
    assert types.external_billing_category(item) == "opt_custom"
    assert types.recognized_external_type(item)
    assert item.person_type_snapshot["type_name"] == "新团队"
    assert types.classify_output_person(item).kind == "external"
    item.person_id = 9
    assert types.classify_output_person(item, "内部").reason == "IDENTITY_CONFLICT"


def test_registered_custom_cost_uses_explicit_recognition_without_db_queries():
    row = OutputInput(
        source_id=1,
        day=date(2026, 10, 10),
        source_kind="external",
        person_type="opt_custom",
        recognized_external_type=True,
        external_rate=Decimal(3),
        external_pricing_method="包时",
        attendance_hours=Decimal(2),
    )
    assert external_output_cost(row).value == 6


def test_unsnapshotted_legacy_lowercase_is_not_reinterpreted():
    item = fact(person_type="external", person_id=3)
    assert types.classify_output_person(item, "内部").kind == "internal"


def test_disabled_prior_snapshot_cannot_override_current_master_conflict():
    item = fact(person_type="CUSTOM", person_id=3)
    item.person_type_snapshot = {
        "revision": 6,
        "source_kind": "external",
        "reason": "",
        "type_code": "opt_custom",
        "billing_key": "opt_custom",
        "type_name": "Old",
    }
    registry = {"version": 8, "types": [{**REGISTRY["types"][0], "enabled": False}]}
    after = types.build_person_type_snapshot(
        item, registry, previous=item, verified_person_type="内部"
    )
    assert after["source_kind"] == "unknown"
    assert after["reason"] == "IDENTITY_CONFLICT"


def test_base_existing_identity_preserves_person_key_but_rekeys_current_business_fields():
    from modules.annotation.use_cases.output_normalization import digest, prepare
    from modules.integration.dto.project_tables import ProjectTableRow, ProjectTableSnapshot

    project = SimpleNamespace(pk=1, project_name="Project", project_code="P")
    values = {
        "项目名称": "Project",
        "姓名": "External",
        "人员类型": "CUSTOM",
        "日期": "2026-10-10",
        "工作类型": "标注",
        "出勤工时": "8",
        "产出量": "1",
    }

    def snapshot(values):
        return ProjectTableSnapshot(
            tuple(values), (ProjectTableRow("rec1", values),), True, "SOURCE", ()
        )

    first, errors = prepare(project, snapshot(values), "BASE", {}, registry=REGISTRY)
    assert not errors
    previous = SimpleNamespace(**first[0][3], person_id=None, source_record_key="rec1")
    changed = {**values, "日期": "2026-10-11", "工作类型": "质检"}
    current, errors = prepare(
        project, snapshot(changed), "BASE", {"rec1": previous}, registry=REGISTRY
    )
    assert not errors
    fields = current[0][3]
    assert fields["person_key"] == previous.person_key
    assert fields["business_key"] != previous.business_key
    assert fields["business_key"] == digest(
        [1, "", previous.person_key, "质检", "2026-10-11", "DETAIL"]
    )


def test_multiline_source_keys_do_not_include_registry_metadata():
    from modules.annotation.use_cases.output_normalization import prepare
    from modules.integration.dto.project_tables import ProjectTableRow, ProjectTableSnapshot

    project = SimpleNamespace(pk=1, project_name="Project", project_code="P")
    values = {
        "项目名称": "Project",
        "姓名": "External",
        "人员类型": "CUSTOM",
        "日期": "2026-10-10",
        "工作类型": "标注",
        "出勤工时": "8",
        "产出量": "1",
    }
    rows = (ProjectTableRow("", values), ProjectTableRow("", {**values, "产出量": "2"}))
    snapshot = ProjectTableSnapshot(tuple(values), rows, True, "SOURCE", ())
    first, errors = prepare(project, snapshot, "SHEETS", {}, registry=REGISTRY)
    assert not errors and all(row[2].startswith("m2:") for row in first)
    existing = {
        row[2]: SimpleNamespace(**row[3], person_id=None, source_record_key=row[2]) for row in first
    }
    renamed = {"version": 8, "types": [{**REGISTRY["types"][0], "name": "Changed"}]}
    current, errors = prepare(project, snapshot, "SHEETS", existing, registry=renamed)
    assert not errors
    assert [row[2] for row in first] == [row[2] for row in current]
