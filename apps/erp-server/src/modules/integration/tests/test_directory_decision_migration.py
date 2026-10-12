"""新增人工决策字段保留原明细，不追认历史预览为人工确认。"""

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import IntegrityError


@pytest.mark.django_db(transaction=True)
def test_decision_upgrade_keeps_item_ids_values_and_empty_provenance():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    previous = [("integration", "0006_directory_preview_evidence")]
    try:
        executor.migrate(previous)
        old = MigrationExecutor(connection).loader.project_state(previous).apps
        company = old.get_model("organization", "Organization").objects.create(
            organization_code="decision-upgrade",
            organization_name="测试公司",
            organization_type="COMPANY",
        )
        tenant = old.get_model("integration", "FeishuTenant").objects.create(
            tenant_key="test-tenant"
        )
        config = old.get_model("integration", "FeishuSyncConfig").objects.create(
            company=company,
            tenant=tenant,
            app_id="test-app",
        )
        batch = old.get_model("integration", "IntegrationSyncBatch").objects.create(
            schema_version=2,
            config=config,
            tenant=tenant,
            app_id="test-app",
            tenant_key="test-tenant",
            direction="INBOUND",
            status="PREVIEW",
        )
        item = old.get_model("integration", "IntegrationSyncItem").objects.create(
            batch=batch,
            entity_kind="PERSON",
            item_key="historical-preview",
            action="IMPORT",
            status="READY",
            classification="NEW",
            version=3,
            after_snapshot={"name": "历史证据"},
        )
        original = (
            old.get_model("integration", "IntegrationSyncItem").objects.values().get(pk=item.pk)
        )
        MigrationExecutor(connection).migrate(leaves)
        final = MigrationExecutor(connection).loader.project_state(leaves).apps
        model = final.get_model("integration", "IntegrationSyncItem")
        assert model.objects.values(*original).get(pk=item.pk) == original
        upgraded = model.objects.get(pk=item.pk)
        assert upgraded.decision == "" and upgraded.decided_by_id is None
        assert upgraded.decided_at is None
        with pytest.raises(IntegrityError), transaction.atomic():
            model.objects.filter(pk=item.pk).update(decision="APPLY")
    finally:
        MigrationExecutor(connection).migrate(leaves)
