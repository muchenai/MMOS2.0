import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

pytestmark = pytest.mark.django_db(transaction=True)


def test_v1_migration_preserves_legacy_rows_and_preflight_works_before_upgrade():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old = [
        ("annotation", "0007_transfer_model_ownership"),
        ("iam", "0003_move_owned_models"),
        ("hr", "0002_move_owned_models"),
        ("audit", "0003_move_owned_models"),
    ]
    executor.migrate(old)
    apps = executor.loader.project_state(old).apps
    try:
        customer = apps.get_model("annotation", "Customer").objects.create(
            customer_code="OLD", customer_name="历史客户"
        )
        project = apps.get_model("annotation", "Project").objects.create(
            project_code="OLD-01", project_name="历史项目", customer_id=customer.pk
        )
        requirement = apps.get_model("annotation", "ProjectRequirement").objects.create(
            details={"sensitive": "never-print"}
        )
        trial = apps.get_model("annotation", "ProjectTrial").objects.create(
            details={"private": "never-print"}
        )
        output = StringIO()
        call_command("project_v1_preflight", stdout=output)
        report = json.loads(output.getvalue())
        assert report["schema_ready"] is False
        assert "never-print" not in output.getvalue()
        assert any(
            issue["ids"] == [trial.pk] and issue["table"] == "project_trial"
            for issue in report["issues"]
        )
        executor = MigrationExecutor(connection)
        executor.migrate(leaves)
        new_apps = executor.loader.project_state(leaves).apps
        upgraded = new_apps.get_model("annotation", "Project").objects.get(pk=project.pk)
        assert upgraded.project_code == "OLD-01"
        assert upgraded.is_legacy and upgraded.requirement_id is None and upgraded.pm_id is None
        upgraded_requirement = new_apps.get_model("annotation", "ProjectRequirement").objects.get(
            pk=requirement.pk
        )
        assert upgraded_requirement.is_legacy
        assert upgraded_requirement.details == {"sensitive": "never-print"}
        output = StringIO()
        call_command("project_v1_preflight", stdout=output)
        assert json.loads(output.getvalue())["schema_ready"] is True
        assert "never-print" not in output.getvalue()
    finally:
        MigrationExecutor(connection).migrate(leaves)
