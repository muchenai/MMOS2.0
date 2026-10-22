import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)


def test_old_group_configurations_migrate_without_expanding_members():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    target = ("integration", "0027_flexible_group_audience")
    old = [
        ("integration", "0026_merge_hr_execution_person_links") if n[0] == "integration" else n
        for n in latest
    ]
    try:
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        Person = apps.get_model("hr", "Person")
        Organization = apps.get_model("organization", "Organization")
        Tenant = apps.get_model("integration", "FeishuTenant")
        Sync = apps.get_model("integration", "FeishuSyncConfig")
        Config = apps.get_model("integration", "ProjectGroupConfiguration")
        company = Organization.objects.create(
            organization_code="MIG-C", organization_name="迁移公司", organization_type="COMPANY"
        )
        department = Organization.objects.create(
            organization_code="MIG-D", organization_name="迁移部门", company=company, parent=company
        )
        person = Person.objects.create(name="迁移人员", employee_no="MIG-P", company=company)
        tenant = Tenant.objects.create(tenant_key="migration-tenant")
        sync = Sync.objects.create(app_id="migration-app", tenant=tenant, company=company)
        config = Config.objects.create(
            sync_config=sync, enabled=True, version=4, ceo_person=person, pmo_department=department
        )
        stamp = config.updated_at
        executor = MigrationExecutor(connection)
        executor.migrate([target])
        apps = executor.loader.project_state(latest).apps
        Config = apps.get_model("integration", "ProjectGroupConfiguration")
        config = Config.objects.get(pk=config.pk)
        assert list(config.people.values_list("pk", flat=True)) == [person.pk]
        assert list(config.departments.values_list("pk", flat=True)) == [department.pk]
        assert config.enabled and config.version == 4 and config.updated_at == stamp
        # An untouched configuration can return to the previous schema exactly.
        MigrationExecutor(connection).migrate(old)
        apps = MigrationExecutor(connection).loader.project_state(old).apps
        original = apps.get_model("integration", "ProjectGroupConfiguration").objects.get(
            pk=config.pk
        )
        assert original.ceo_person_id == person.pk and original.pmo_department_id == department.pk
        MigrationExecutor(connection).migrate(latest)
        apps = MigrationExecutor(connection).loader.project_state(latest).apps
        config = apps.get_model("integration", "ProjectGroupConfiguration").objects.get(
            pk=config.pk
        )
        config.people.clear()
        with pytest.raises(RuntimeError, match="selections changed"):
            MigrationExecutor(connection).migrate(old)
        assert not config.people.exists()  # Refusal is atomic and preserves the new selection.
    finally:
        MigrationExecutor(connection).migrate(latest)
