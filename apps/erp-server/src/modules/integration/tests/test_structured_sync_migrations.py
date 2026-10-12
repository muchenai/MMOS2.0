"""在受保护随机库验证扩展完整迁移图，绝不迁移原库。"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_structured_upgrade_preserves_json_ids_and_unresolved_mapping_without_guessing():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old_targets = [
        ("integration", "0004_fileobject_checksum_fileobject_content_type_and_more"),
        ("organization", "0006_position_department_nullable"),
    ]
    try:
        executor.migrate(old_targets)
        old = MigrationExecutor(connection).loader.project_state(old_targets).apps
        tenant = old.get_model("integration", "FeishuTenant").objects.create(
            details={"tenant_key": "not-authoritative", "source": "legacy"},
        )
        batch = old.get_model("integration", "IntegrationSyncBatch").objects.create(
            status="CONFIRMED",
            tenant_key="",
            details={"items": [{"open_id": "ou-old"}]},
        )
        failure = old.get_model("integration", "IntegrationSyncFailure").objects.create(
            status="CONFLICT",
            details={"inbox_id": 99, "error_code": "old-conflict"},
        )
        department = old.get_model("organization", "Organization").objects.create(
            organization_code="LEGACY-D",
            organization_name="历史部门",
        )
        mapping = old.get_model("organization", "FeishuDepartmentMapping").objects.create(
            tenant_key="tenant-old",
            external_id="od-old",
            organization_id=department.pk,
        )
        originals = [
            (app, name, pk, dict(old.get_model(app, name).objects.values().get(pk=pk)))
            for app, name, pk in [
                ("integration", "FeishuTenant", tenant.pk),
                ("integration", "IntegrationSyncBatch", batch.pk),
                ("integration", "IntegrationSyncFailure", failure.pk),
                ("organization", "FeishuDepartmentMapping", mapping.pk),
            ]
        ]
        permission_ids = dict(
            old.get_model("auth", "Permission").objects.values_list("pk", "codename")
        )
        content_type_ids = dict(
            old.get_model("contenttypes", "ContentType").objects.values_list("pk", "model")
        )
        MigrationExecutor(connection).migrate(leaves)
        final = MigrationExecutor(connection).loader.project_state(leaves).apps
        for app, name, pk, fields in originals:
            assert final.get_model(app, name).objects.values(*fields).get(pk=pk) == fields
        assert (
            final.get_model("integration", "FeishuTenant").objects.get(pk=tenant.pk).tenant_key
            is None
        )
        restored = final.get_model("integration", "IntegrationSyncBatch").objects.get(pk=batch.pk)
        assert restored.schema_version == 1 and restored.config_id is None
        assert restored.tenant_id is None and restored.app_id is None
        assert (
            final.get_model("organization", "FeishuDepartmentMapping")
            .objects.get(pk=mapping.pk)
            .app_id
            is None
        )
        assert (
            final.get_model("integration", "IntegrationSyncFailure")
            .objects.get(pk=failure.pk)
            .event_id
            is None
        )
        for app, name in [
            ("integration", "FeishuSyncConfig"),
            ("integration", "FeishuPersonMapping"),
            ("integration", "IntegrationSyncItem"),
            ("organization", "FeishuPositionMapping"),
        ]:
            assert not final.get_model(app, name).objects.exists()
        assert (
            dict(
                final.get_model("auth", "Permission")
                .objects.filter(pk__in=permission_ids)
                .values_list("pk", "codename")
            )
            == permission_ids
        )
        assert (
            dict(
                final.get_model("contenttypes", "ContentType")
                .objects.filter(pk__in=content_type_ids)
                .values_list("pk", "model")
            )
            == content_type_ids
        )
    finally:
        MigrationExecutor(connection).migrate(leaves)
