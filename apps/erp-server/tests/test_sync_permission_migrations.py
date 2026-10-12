"""在独立测试库验证扩展迁移，不修改历史授权或业务身份。"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from test_sync_permissions import SYNC_CODES


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_identity_permissions_and_never_grants_sync():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    assert ("iam", "0016_register_sync_permissions") in {
        node for leaf in latest for node in executor.loader.graph.forwards_plan(leaf)
    }
    old_target = [("iam", "0014_register_project_configuration_permissions")]
    try:
        executor.migrate(old_target)
        old = MigrationExecutor(connection).loader.project_state(old_target).apps
        permissions = old.get_model("auth", "Permission").objects
        # 逆向迁移保留定义。只删除本次新增的八项测试定义来验证首次注册；绝不删生产数据。
        for code in SYNC_CODES:
            app, codename = code.split(".")
            permissions.filter(content_type__app_label=app, codename=codename).delete()
        existing_ids = dict(permissions.values_list("pk", "codename"))
        types = old.get_model("contenttypes", "ContentType").objects
        type_ids = dict(types.values_list("pk", "app_label"))
        user = old.get_model("iam", "User").objects.create(username="pre-sync-user", password="!")
        grant = old.get_model("iam", "LoginGrant").objects.create(
            user_id=user.pk,
            tenant_key="migration-tenant",
            employee_no="M-SYNC",
            display_name="测试",
        )
        identity = old.get_model("iam", "FeishuIdentity").objects.create(
            user_id=user.pk,
            app_id="migration-app",
            tenant_key="migration-tenant",
            open_id="migration-open",
            employee_no="M-SYNC",
        )
        permission = permissions.filter(
            content_type__app_label="organization", codename="manage_structure"
        ).get()
        group = old.get_model("auth", "Group").objects.create(name="原组织维护角色")
        group.permissions.add(permission)
        user.groups.add(group)
        user.user_permissions.add(permission)
        role = old.get_model("iam", "RoleProfile").objects.create(group=group)
        role.permissions.add(permission)
        before_grant = dict(old.get_model("iam", "LoginGrant").objects.values().get(pk=grant.pk))
        before_identity = dict(
            old.get_model("iam", "FeishuIdentity").objects.values().get(pk=identity.pk)
        )
        MigrationExecutor(connection).migrate(latest)
        final = MigrationExecutor(connection).loader.project_state(latest).apps
        new_user = final.get_model("iam", "User").objects.get(pk=user.pk)
        assert not new_user.is_integration_principal
        assert new_user.password == "!"
        assert final.get_model("iam", "IntegrationAuthorityGrant").objects.count() == 0
        assert (
            dict(final.get_model("iam", "LoginGrant").objects.values().get(pk=grant.pk))
            == before_grant
        )
        assert (
            dict(final.get_model("iam", "FeishuIdentity").objects.values().get(pk=identity.pk))
            == before_identity
        )
        assert (
            dict(
                final.get_model("auth", "Permission")
                .objects.filter(pk__in=existing_ids)
                .values_list("pk", "codename")
            )
            == existing_ids
        )
        assert (
            dict(
                final.get_model("contenttypes", "ContentType")
                .objects.filter(pk__in=type_ids)
                .values_list("pk", "app_label")
            )
            == type_ids
        )
        assert list(new_user.user_permissions.values_list("pk", flat=True)) == [permission.pk]
        assert list(new_user.groups.values_list("pk", flat=True)) == [group.pk]
        assert list(
            final.get_model("auth", "Group")
            .objects.get(pk=group.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        assert list(
            final.get_model("iam", "RoleProfile")
            .objects.get(pk=role.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        for code in SYNC_CODES:
            app, codename = code.split(".")
            assert (
                final.get_model("auth", "Permission")
                .objects.filter(content_type__app_label=app, codename=codename)
                .count()
                == 1
            )
    finally:
        MigrationExecutor(connection).migrate(latest)
