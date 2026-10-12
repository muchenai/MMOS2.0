"""在真实 PostgreSQL 测试库验证模型搬迁不丢数据或授权。"""

import pytest
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from tests.architecture.ownership_manifest import MOVED

FINAL = ("annotation", "0007_transfer_model_ownership")
TRANSFER_TARGET = [
    ("admin", "0003_logentry_add_action_flag_choices"),
    ("sessions", "0001_initial"),
    FINAL,
]
OLD = [
    ("admin", "0003_logentry_add_action_flag_choices"),
    ("sessions", "0001_initial"),
    ("annotation", "0006_integrationinboxevent_event_id_and_more"),
    ("hr", "0001_initial"),
    ("iam", "0002_oauthattempt_user_auth_version_feishuidentity_and_more"),
    ("audit", "0002_auditevent_target_user_alter_auditevent_actor"),
    ("approval", None),
    ("integration", None),
    ("payroll", None),
]


@pytest.fixture
def old_state(transactional_db):
    executor = MigrationExecutor(connection)
    assert FINAL in executor.loader.graph.nodes, "缺少保留数据的归属迁移"
    leaves = executor.loader.graph.leaf_nodes()
    executor.migrate(OLD)
    state = executor.loader.project_state([node for node in OLD if node[1]])
    try:
        yield state.apps, leaves
    finally:
        MigrationExecutor(connection).migrate(leaves)


def table_contracts():
    result = {}
    with connection.cursor() as cursor:
        for item in MOVED.values():
            table = item["table"]
            result[table] = connection.introspection.get_constraints(cursor, table)
    return result


def seed_permissions(apps, old_name):
    content_type, _ = apps.get_model("contenttypes", "ContentType").objects.get_or_create(
        app_label="annotation", model=old_name.lower()
    )
    permission, _ = apps.get_model("auth", "Permission").objects.get_or_create(
        content_type=content_type,
        codename=f"view_{old_name.lower()}",
        defaults={"name": "迁移测试"},
    )
    user = apps.get_model("iam", "User").objects.create(username=f"move-{old_name}")
    group = apps.get_model("auth", "Group").objects.create(name=f"move-{old_name}")
    user.user_permissions.add(permission)
    group.permissions.add(permission)
    user.groups.add(group)
    log = apps.get_model("admin", "LogEntry").objects.create(
        user_id=user.pk,
        content_type_id=content_type.pk,
        object_id="123",
        object_repr="合成对象",
        action_flag=2,
    )
    return content_type.pk, permission.pk, user.pk, group.pk, log.pk


def assert_permissions(apps, ids, app_label, model_name):
    ct_id, permission_id, user_id, group_id, log_id = ids
    ct = apps.get_model("contenttypes", "ContentType").objects.get(pk=ct_id)
    assert (ct.app_label, ct.model) == (app_label, model_name.lower())
    permission = apps.get_model("auth", "Permission").objects.get(pk=permission_id)
    assert permission.content_type_id == ct_id
    assert permission.codename == f"view_{model_name.lower()}"
    user = apps.get_model("iam", "User").objects.get(pk=user_id)
    group = apps.get_model("auth", "Group").objects.get(pk=group_id)
    assert user.user_permissions.filter(pk=permission_id).exists()
    assert group.permissions.filter(pk=permission_id).exists()
    assert apps.get_model("admin", "LogEntry").objects.get(pk=log_id).content_type_id == ct_id


def test_forward_and_reverse_preserve_rows_constraints_and_permissions(old_state):
    apps, _leaves = old_state
    original = {}
    for old_name in MOVED:
        model = apps.get_model("annotation", old_name)
        row = model.objects.create(status="RECORDED", details={"marker": old_name, "value": 17})
        original[old_name] = model.objects.values().get(pk=row.pk)
    permissions = {name: seed_permissions(apps, name) for name in MOVED}
    before = table_contracts()
    login_ct = (
        apps.get_model("contenttypes", "ContentType")
        .objects.get(app_label="iam", model="feishuidentity")
        .pk
    )

    executor = MigrationExecutor(connection)
    executor.migrate(TRANSFER_TARGET)
    new_apps = executor.loader.project_state(TRANSFER_TARGET).apps
    assert table_contracts() == before
    for old_name, item in MOVED.items():
        model = new_apps.get_model(item["app"], item["name"])
        assert model.objects.values().get(pk=original[old_name]["id"]) == original[old_name]
        assert model.objects.count() == 1
        assert_permissions(new_apps, permissions[old_name], item["app"], item["name"])
    assert (
        new_apps.get_model("contenttypes", "ContentType")
        .objects.get(app_label="iam", model="feishuidentity")
        .pk
        == login_ct
    )

    # Fresh user instances avoid masking stale authorization labels with permission caches.
    from django.contrib.auth import get_user_model

    # 这里只验证历史结构上的 Django 权限标签，不在旧结构上加载后续新增的 User 列。
    # 最新业务服务仍必须在完整迁移图执行完成后运行。
    user = (
        get_user_model()
        .objects.only("id", "is_active", "is_superuser")
        .get(pk=permissions["PersonnelChange"][2])
    )
    assert user.has_perm("hr.view_personnelchange")
    assert not user.has_perm("annotation.view_personnelchange")

    executor = MigrationExecutor(connection)
    executor.migrate(OLD)
    old_apps = executor.loader.project_state([node for node in OLD if node[1]]).apps
    for old_name in MOVED:
        model = old_apps.get_model("annotation", old_name)
        assert model.objects.values().get(pk=original[old_name]["id"]) == original[old_name]
        assert_permissions(old_apps, permissions[old_name], "annotation", old_name)
    assert table_contracts() == before


@pytest.mark.parametrize("conflict", ["content_type", "permission"])
def test_conflict_aborts_without_changing_authorizations(old_state, conflict):
    apps, _leaves = old_state
    ids = seed_permissions(apps, "FeishuIdentity")
    other_ids = seed_permissions(apps, "PersonnelChange")
    if conflict == "content_type":
        duplicate = apps.get_model("contenttypes", "ContentType").objects.create(
            app_label="iam", model="legacyfeishuidentity"
        )
    else:
        duplicate = apps.get_model("auth", "Permission").objects.create(
            content_type_id=ids[0], codename="view_legacyfeishuidentity", name="冲突测试"
        )
    try:
        with pytest.raises(RuntimeError, match="conflict"), transaction.atomic():
            MigrationExecutor(connection).migrate(TRANSFER_TARGET)
        assert_permissions(apps, ids, "annotation", "FeishuIdentity")
        assert_permissions(apps, other_ids, "annotation", "PersonnelChange")
    finally:
        duplicate.delete()


def test_moving_models_produces_no_business_table_ddl():
    executor = MigrationExecutor(None)
    assert FINAL in executor.loader.graph.nodes, "缺少保留数据的归属迁移"
    from django.db.migrations import RunPython, SeparateDatabaseAndState

    selected = [
        key for key in executor.loader.graph.nodes if key == FINAL or "move_owned" in key[1]
    ]
    assert len(selected) == 7
    for key in selected:
        for operation in executor.loader.graph.nodes[key].operations:
            if isinstance(operation, SeparateDatabaseAndState):
                assert operation.database_operations == []
            else:
                assert key == FINAL and isinstance(operation, RunPython)
                assert operation.reverse_code is not None
