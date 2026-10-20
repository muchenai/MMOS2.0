"""恢复真实历史迁移，不合并客户计数、不改已有编号或权限。"""

from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

LEGACY = ("annotation", "0026_customer_number_sequence")
CURRENT = ("annotation", "0045_merge_current_basics_permissions")


def test_recorded_customer_sequence_history_is_recognized_without_conflicting_leaves():
    loader = MigrationLoader(None)
    assert LEGACY in loader.graph.nodes, "已应用的旧序列迁移必须恢复到代码迁移图"
    assert not loader.detect_conflicts()
    sequence = loader.project_state().apps.get_model("annotation", "CustomerNumberSequence")
    assert sequence._meta.db_table == "annotation_customer_identifier_sequence"
    assert {field.name for field in sequence._meta.fields} == {
        "key",
        "customer_code_value",
        "project_prefix_value",
    }


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("origin", [LEGACY, CURRENT, "both"])
def test_each_sequence_branch_preserves_counters_business_rows_and_permissions(origin):
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    assert LEGACY in executor.loader.graph.nodes, "缺失历史迁移，不能验证安全升级"
    leaves = executor.loader.graph.leaf_nodes()
    try:
        # 两支都已在复用测试库应用；先回到公共祖先，才是真实旧分支起点。
        executor.migrate([("annotation", "0025_external_provider_namespace")])
        executor = MigrationExecutor(connection)
        targets = [LEGACY, CURRENT] if origin == "both" else [origin]
        executor.migrate(targets)
        state = MigrationExecutor(connection).loader.project_state(targets).apps
        customer = state.get_model("annotation", "Customer").objects.create(
            customer_code="KH900123", customer_name="迁移专项客户", project_prefix="C9123"
        )
        project = state.get_model("annotation", "Project").objects.create(
            project_code="sequence-history-project",
            project_name="迁移专项项目",
            customer_id=customer.pk,
        )
        group = state.get_model("auth", "Group").objects.create(name="sequence-history-group")
        permission = state.get_model("auth", "Permission").objects.first()
        group.permissions.add(permission)
        before_customer = (
            state.get_model("annotation", "Customer").objects.values().get(pk=customer.pk)
        )
        before_project = (
            state.get_model("annotation", "Project").objects.values().get(pk=project.pk)
        )
        # Approved PA/QA normalization removes these scalar columns while
        # preserving their identities in ProjectRoleAssignment. All other
        # historical storage facts must still compare exactly.
        old_roles = {
            role: before_project.pop(field, None)
            for field, role in (("pa_id", "PA"), ("qa_lead_id", "QA"))
        }
        before_permissions = list(
            state.get_model("auth", "Permission").objects.order_by("pk").values()
        )
        before_types = list(
            state.get_model("contenttypes", "ContentType").objects.order_by("pk").values()
        )
        if origin in (LEGACY, "both"):
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO customer_number_sequence (id, code_value, prefix_value) "
                    "VALUES (900001, 901, 902)"
                )
        if origin != LEGACY:
            # 在两条历史支线并存时 state 顺序可能不一致，写入已确认的物理表。
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO annotation_customer_identifier_sequence "
                    "(key, customer_code_value, project_prefix_value) VALUES ('customer', 123, 456)"
                )
        before_history = dict(
            MigrationRecorder(connection).migration_qs.values_list("id", "applied")
        )

        MigrationExecutor(connection).migrate(leaves)
        final = MigrationExecutor(connection).loader.project_state(leaves).apps
        assert (
            final.get_model("annotation", "Customer")
            .objects.values(*before_customer)
            .get(pk=customer.pk)
            == before_customer
        )
        assert (
            final.get_model("annotation", "Project")
            .objects.values(*before_project)
            .get(pk=project.pk)
            == before_project
        )
        assert list(
            final.get_model("annotation", "ProjectRoleAssignment")
            .objects.filter(project_id=project.pk)
            .order_by("role", "person_id")
            .values_list("role", "person_id")
        ) == sorted(
            (role, person_id) for role, person_id in old_roles.items() if person_id is not None
        )
        # 完整历史图会合法注册后续权限；要求旧行不变，不禁止新增权限行。
        for model, rows in [("Permission", before_permissions), ("ContentType", before_types)]:
            app = "auth" if model == "Permission" else "contenttypes"
            for row in rows:
                assert final.get_model(app, model).objects.values().get(pk=row["id"]) == row
        assert list(
            final.get_model("auth", "Group")
            .objects.get(pk=group.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        after_history = dict(
            MigrationRecorder(connection).migration_qs.values_list("id", "applied")
        )
        assert all(after_history[key] == value for key, value in before_history.items())
        with connection.cursor() as cursor:
            if origin in (LEGACY, "both"):
                cursor.execute(
                    "SELECT code_value, prefix_value FROM customer_number_sequence WHERE id=900001"
                )
                assert cursor.fetchone() == (901, 902)
            if origin == LEGACY:
                assert not final.get_model("annotation", "CustomerNumberSequence").objects.exists()
            else:
                kept = final.get_model("annotation", "CustomerNumberSequence").objects.get(
                    pk="customer"
                )
                assert (kept.customer_code_value, kept.project_prefix_value) == (123, 456)
                if origin == CURRENT:
                    cursor.execute("SELECT count(*) FROM customer_number_sequence")
                    assert cursor.fetchone() == (0,)
        output = StringIO()
        call_command("makemigrations", check=True, dry_run=True, stdout=output)
        loader = MigrationLoader(connection)
        loader.check_consistent_history(connection)
        assert not set(loader.applied_migrations) - set(loader.disk_migrations)
    finally:
        MigrationExecutor(connection).migrate(leaves)
        # 无运行时模型的历史表不被 Django flush 清理，只清理本测试创建的精确行。
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM customer_number_sequence WHERE id=900001")
