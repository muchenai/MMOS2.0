import importlib

import pytest
from django.apps import apps as django_apps

from modules.annotation import models, services
from modules.annotation.use_cases.output_normalization import record_fingerprint
from modules.integration.dto.project_tables import OUTPUT_COLUMNS

pytestmark = pytest.mark.django_db

migration = importlib.import_module(
    "modules.annotation.migrations.0174_remove_output_legacy_columns"
)
REMOVED = ("子任务名称", "外部人员类型", "质检通过量")


def test_migration_strips_removed_columns_and_keeps_configuration_readable(sync_fixture):
    f = sync_fixture
    f.sync([f.row(备注="保留备注")])
    fact = models.ProjectOutputFact.objects.get()

    f.config.present_columns = [*OUTPUT_COLUMNS, *REMOVED, "旧子任务列"]
    f.config.missing_columns = ["子任务名称", "备注", "外部人员类型", "质检通过量"]
    f.config.field_mapping = {
        "子任务名称": "旧子任务列",
        "外部人员类型": "外部人员类型",
        "质检通过量": "质检通过量",
    }
    f.config.save()

    other_project = models.Project.objects.create(
        project_code="MIG-REM-2",
        project_name="Migration Mapped Source",
        customer=f.project.customer,
        pm=f.project.pm,
    )
    mapped_config = models.ProjectOutputConfiguration.objects.create(
        project=other_project,
        updated_by=f.actor,
        logical_source_id="mapped-source",
        source_status="CONFIGURED",
        present_columns=[c for c in OUTPUT_COLUMNS if c != "备注"] + [*REMOVED],
        missing_columns=["外部人员类型", "质检通过量"],
        field_mapping={"备注": "子任务名称", "外部人员类型": "外部人员类型"},
    )

    pending_job = f.job()
    pending_job.frozen_source = {
        **pending_job.frozen_source,
        "field_mapping": {"子任务名称": "旧子任务列", "备注": "备注"},
        "present_columns": [*OUTPUT_COLUMNS, *REMOVED],
        "missing_columns": ["质检通过量", "备注"],
    }
    pending_job.save(update_fields=["frozen_source"])

    fact.normalized_fields = {
        **fact.normalized_fields,
        "子任务名称": "旧子任务",
        "外部人员类型": "兼职",
        "质检通过量": "10",
    }
    fact.raw_fields = {
        **fact.raw_fields,
        "子任务名称": "旧子任务",
        "外部人员类型": "兼职",
        "质检通过量": 10,
    }
    fact.missing_columns = ["子任务名称", "外部人员类型", "质检通过量", "特殊人员备注"]
    fact.save()

    error = models.ProjectOutputError.objects.create(
        job=pending_job,
        row_index=2,
        code="invalid_number",
        raw_fields={"姓名": "张三", "子任务名称": "旧", "外部人员类型": "兼职", "质检通过量": "x"},
        missing_columns=["质检通过量", "备注"],
    )

    migration.remove_legacy_output_columns(django_apps, None)

    f.config.refresh_from_db()
    assert f.config.field_mapping == {}
    assert all(col not in f.config.present_columns for col in REMOVED)
    assert f.config.missing_columns == ["备注"]
    config_response = services.project_output_configuration(f.actor, f.project.pk)
    assert config_response["field_mapping"] == {}
    assert all(col not in config_response["present_columns"] for col in REMOVED)

    mapped_config.refresh_from_db()
    assert mapped_config.field_mapping == {"备注": "子任务名称"}
    assert "子任务名称" in mapped_config.present_columns
    assert "外部人员类型" not in mapped_config.present_columns
    assert "质检通过量" not in mapped_config.present_columns
    assert mapped_config.missing_columns == []
    mapped_response = services.project_output_configuration(f.actor, other_project.pk)
    assert mapped_response["field_mapping"] == {"备注": "子任务名称"}

    pending_job.refresh_from_db()
    assert pending_job.frozen_source["field_mapping"] == {"备注": "备注"}
    assert all(col not in pending_job.frozen_source["present_columns"] for col in REMOVED)
    assert pending_job.frozen_source["missing_columns"] == ["备注"]

    fact.refresh_from_db()
    for col in REMOVED:
        assert col not in fact.normalized_fields
        assert col not in fact.raw_fields
        assert col not in fact.missing_columns
    assert fact.normalized_fields["备注"] == "保留备注"
    assert fact.missing_columns == ["特殊人员备注"]

    error.refresh_from_db()
    for col in REMOVED:
        assert col not in error.raw_fields
        assert col not in error.missing_columns
    assert error.raw_fields["姓名"] == "张三"
    assert error.missing_columns == ["备注"]


def test_migration_recomputes_multiline_fingerprints_for_idempotent_resync(sync_fixture):
    f = sync_fixture
    rows = [
        f.row(出勤工时="4", 项目结算工时="4", 产出量="12", 备注="正常"),
        f.row(出勤工时="4", 项目结算工时="4", 产出量="1", 备注="支援"),
    ]
    first = f.sync(rows)
    assert first.status == "SUCCEEDED"
    facts = list(models.ProjectOutputFact.objects.order_by("pk"))
    assert len(facts) == 2
    expected_keys = [fact.source_record_key for fact in facts]
    assert all(key.startswith("m2:") for key in expected_keys)

    for index, fact in enumerate(facts):
        models.ProjectOutputFact.objects.filter(pk=fact.pk).update(
            source_record_key=f"m2:legacy-hash-{index}",
            normalized_fields={**fact.normalized_fields, "子任务名称": f"子任务-{index}"},
            raw_fields={**fact.raw_fields, "子任务名称": f"子任务-{index}"},
        )

    migration.remove_legacy_output_columns(django_apps, None)

    migrated = list(models.ProjectOutputFact.objects.order_by("pk"))
    assert [fact.source_record_key for fact in migrated] == expected_keys
    for fact in migrated:
        assert "子任务名称" not in fact.normalized_fields
        assert "子任务名称" not in fact.raw_fields
        assert fact.source_record_key == "m2:" + record_fingerprint(
            {
                "business_key": fact.business_key,
                "parent_record_key": fact.parent_record_key,
                "normalized_fields": fact.normalized_fields,
                "raw_fields": fact.raw_fields,
            }
        )

    replay = f.sync(rows)
    assert replay.status == "SUCCEEDED"
    assert replay.updated_count == 0
    assert replay.deleted_count == 0
    assert models.ProjectOutputFact.objects.count() == 2


def test_migration_raises_on_multiline_fingerprint_collision(sync_fixture):
    f = sync_fixture
    rows = [
        f.row(出勤工时="4", 项目结算工时="4", 产出量="12", 备注="第一行"),
        f.row(出勤工时="4", 项目结算工时="4", 产出量="12", 备注="第二行"),
    ]
    assert f.sync(rows).status == "SUCCEEDED"
    first, second = list(models.ProjectOutputFact.objects.order_by("pk"))
    shared_normalized = {**first.normalized_fields, "备注": ""}
    shared_raw = {**first.raw_fields, "备注": ""}
    models.ProjectOutputFact.objects.filter(pk=first.pk).update(
        source_record_key="m2:legacy-a",
        normalized_fields={**shared_normalized, "子任务名称": "子任务A"},
        raw_fields={**shared_raw, "子任务名称": "子任务A"},
    )
    models.ProjectOutputFact.objects.filter(pk=second.pk).update(
        source_record_key="m2:legacy-b",
        normalized_fields={**shared_normalized, "子任务名称": "子任务B"},
        raw_fields={**shared_raw, "子任务名称": "子任务B"},
    )

    with pytest.raises(RuntimeError, match="Multiline fingerprint collision"):
        migration.remove_legacy_output_columns(django_apps, None)
