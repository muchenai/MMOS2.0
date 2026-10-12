"""扩展阶段不建立公司，不补造历史，保留 ID 和权限绑定。"""

from datetime import date

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader


def test_expansion_graph_contains_nullable_company_fields():
    loader = MigrationLoader(None)
    assert ("organization", "0004_company_position_expand") in loader.graph.nodes
    assert ("hr", "0013_assignment_company_expand") in loader.graph.nodes
    state = loader.project_state().apps
    for app, name in [
        ("organization", "Organization"),
        ("organization", "Position"),
        ("hr", "Person"),
        ("hr", "EmploymentAssignment"),
    ]:
        field = state.get_model(app, name)._meta.get_field("company")
        assert field.null and field.db_index


@pytest.mark.django_db(transaction=True)
def test_expansion_preserves_existing_fields_ids_permissions_and_same_name_positions():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    assert ("hr", "0013_assignment_company_expand") in executor.loader.graph.nodes
    leaves = executor.loader.graph.leaf_nodes()
    old = [
        ("organization", "0003_granular_business_permissions"),
        ("hr", "0012_merge_permission_runtime"),
    ]
    try:
        executor.migrate(old)
        state = MigrationExecutor(connection).loader.project_state(old).apps
        department = state.get_model("organization", "Organization").objects.create(
            organization_code="M-D", organization_name="不是公司节点"
        )
        positions = [
            state.get_model("organization", "Position").objects.create(
                position_code=code, position_name="同名职位", organization_id=department.pk
            )
            for code in ["M-P1", "M-P2"]
        ]
        person = state.get_model("hr", "Person").objects.create(
            employee_no="M-E1",
            name="人员",
            organization_id=department.pk,
            position_id=positions[1].pk,
        )
        assignment = state.get_model("hr", "EmploymentAssignment").objects.create(
            person_id=person.pk,
            organization_id=department.pk,
            position_id=positions[1].pk,
            effective_from=date(2026, 1, 1),
        )
        old_change = state.get_model("hr", "PersonnelChange").objects.create(
            status="APPROVED", details={"instance_code": "old-instance", "person_id": person.pk}
        )
        rows = [
            (app, model, list(state.get_model(app, model).objects.order_by("pk").values()))
            for app, model in [
                ("organization", "Organization"),
                ("organization", "Position"),
                ("hr", "Person"),
                ("hr", "EmploymentAssignment"),
                ("hr", "PersonnelChange"),
                ("auth", "Permission"),
                ("contenttypes", "ContentType"),
            ]
        ]
        permission = state.get_model("auth", "Permission").objects.first()
        group = state.get_model("auth", "Group").objects.create(name="mapping-keep-permission")
        group.permissions.add(permission)
        MigrationExecutor(connection).migrate(leaves)
        final = MigrationExecutor(connection).loader.project_state(leaves).apps
        for app, model, originals in rows:
            for row in originals:
                pk = final.get_model(app, model)._meta.pk.attname
                assert final.get_model(app, model).objects.values(*row).get(pk=row[pk]) == row
        assert (
            not final.get_model("organization", "Organization")
            .objects.filter(organization_type="COMPANY")
            .exists()
        )
        assert final.get_model("hr", "Person").objects.get(pk=person.pk).company_id is None
        kept = final.get_model("hr", "EmploymentAssignment").objects.get(pk=assignment.pk)
        assert kept.company_name_snapshot is None
        assert kept.position_name_snapshot is None
        unchanged = final.get_model("hr", "PersonnelChange").objects.get(pk=old_change.pk)
        assert unchanged.person_id is None and unchanged.assignment_id is None
        assert unchanged.idempotency_key is None and unchanged.result_version is None
        assert unchanged.request_digest == ""
        assert list(
            final.get_model("auth", "Group")
            .objects.get(pk=group.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
    finally:
        MigrationExecutor(connection).migrate(leaves)
