"""Exercise the full old-to-new migration graph on the exclusive test database."""

import json
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_historical_commercial_rows_and_preflight_survive_upgrade():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old_targets = [
        ("annotation", "0035_project_execution_models"),
        ("integration", "0003_integrationsyncbatch_confirmed_at_and_more"),
    ]
    # Resolve the existing annotation leaf name without assuming this task's new files.
    old_targets[0] = next(
        node
        for node in executor.loader.graph.nodes
        if node[0] == "annotation" and node[1].startswith("0035_")
    )
    try:
        executor.migrate(old_targets)
        old_apps = executor.loader.project_state(old_targets).apps
        quote = old_apps.get_model("annotation", "ProjectQuote").objects.create(
            details={"historical": "preserved"}
        )
        file = old_apps.get_model("integration", "FileObject").objects.create(
            details={"historical": "private"}
        )
        actor = old_apps.get_model("iam", "User").objects.create(username="migration-actor")
        customer = old_apps.get_model("annotation", "Customer").objects.create(
            customer_code="MC1", customer_name="旧客户"
        )
        project = old_apps.get_model("annotation", "Project").objects.create(
            customer=customer, project_code="MP1", project_name="旧项目"
        )
        acceptance = old_apps.get_model("annotation", "AcceptanceBatch").objects.create(
            project=project,
            sequence=3,
            title="旧批次",
            delivery_scope="旧范围",
            amount=Decimal("123.45"),
            status="ACCEPTED",
            recorded_by=actor,
            evidence_url="https://example.com/old-evidence",
        )
        out = StringIO()
        call_command("commercial_preflight", stdout=out)
        assert json.loads(out.getvalue())["legacy_quote_rows"] == 1
        executor = MigrationExecutor(connection)
        executor.migrate(leaves)
        new_apps = executor.loader.project_state(leaves).apps
        new_quote = new_apps.get_model("annotation", "ProjectQuote").objects.get(pk=quote.pk)
        new_file = new_apps.get_model("integration", "FileObject").objects.get(pk=file.pk)
        assert new_quote.is_legacy and new_quote.status == "ACTIVE"
        assert new_quote.details == {"historical": "preserved"}
        assert new_file.status == "ACTIVE" and new_file.storage_key is None
        assert new_file.details == {"historical": "private"}
        new_acceptance = new_apps.get_model("annotation", "AcceptanceBatch").objects.get(
            pk=acceptance.pk
        )
        assert new_acceptance.pk == acceptance.pk
        assert new_acceptance.amount == Decimal("123.45") and new_acceptance.status == "ACCEPTED"
        assert (
            new_acceptance.sequence == 3
            and new_acceptance.evidence_url == "https://example.com/old-evidence"
        )
        assert new_acceptance.workflow_version == 1 and new_acceptance.acceptance_no is None
    finally:
        MigrationExecutor(connection).migrate(leaves)
