"""Retire only an empty duplicate mapping table; never discard configured rules."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_mapping_retirement_refuses_existing_data_then_drops_empty_table():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old_target = [leaf for leaf in leaves if leaf[0] != "annotation"] + [
        ("annotation", "0087_merge_operating_output_source")
    ]
    old_model = None
    try:
        executor.migrate(old_target)
        # Rolling annotation back also unapplies its dependants in other apps (hr,
        # integration, iam, ...). Replaying old_target would project their later
        # migrations back into the state, so build it from what is really applied.
        loader = MigrationExecutor(connection).loader
        apps = loader.project_state(
            [key for key in loader.applied_migrations if key in loader.graph.nodes]
        ).apps
        actor = apps.get_model("iam", "User").objects.create(username="mapping-retire")
        customer = apps.get_model("annotation", "Customer").objects.create(
            customer_code="RETIRE", customer_name="Retirement test"
        )
        project = apps.get_model("annotation", "Project").objects.create(
            project_code="RETIRE", project_name="Retirement test", customer_id=customer.pk
        )
        old_model = apps.get_model("annotation", "OperatingSourceMapping")
        row = old_model.objects.create(
            project_id=project.pk,
            updated_by_id=actor.pk,
            logical_source_id="protected-source",
            source_version=4,
            qc_passed_field="normalized:effective_quantity",
        )
        with pytest.raises(RuntimeError, match="existing operating mappings"):
            MigrationExecutor(connection).migrate(leaves)
        assert old_model.objects.get(pk=row.pk).source_version == 4
        old_model.objects.filter(pk=row.pk).delete()
        MigrationExecutor(connection).migrate(leaves)
        assert "operating_source_mapping" not in connection.introspection.table_names()
        assert "operating_external_rate" in connection.introspection.table_names()
        assert "operating_customer_month_days" in connection.introspection.table_names()
    finally:
        if old_model and "operating_source_mapping" in connection.introspection.table_names():
            old_model.objects.all().delete()
        MigrationExecutor(connection).migrate(leaves)
