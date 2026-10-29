"""Reproduce the old invoice default without changing existing invoice facts."""

from datetime import date

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_upgrade_marks_old_default_unverified_without_overwriting_it():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    origin = [("annotation", "0083_billing_request_customer_snapshot")]
    try:
        executor.migrate(origin)
        apps = MigrationExecutor(connection).loader.project_state(origin).apps
        customer = apps.get_model("annotation", "Customer").objects.create(
            customer_code="PROBE-1027", customer_name="Migration Probe"
        )
        project = apps.get_model("annotation", "Project").objects.create(
            project_code="PROBE-1027", project_name="Migration Probe", customer_id=customer.pk
        )
        actor = apps.get_model("iam", "User").objects.create(username="migration-probe-1027")
        invoice = apps.get_model("annotation", "SettlementInvoice").objects.create(
            project_id=project.pk,
            amount="100.00",
            actor_id=actor.pk,
            evidence_url="https://example.test/invoice",
            idempotency_key="probe-1027",
            request_hash="a" * 64,
            invoice_no="PROBE-1027",
            issued_on=date(2026, 10, 1),
        )
        MigrationExecutor(connection).migrate(leaves)
        apps = MigrationExecutor(connection).loader.project_state(leaves).apps
        upgraded = apps.get_model("annotation", "SettlementInvoice").objects.get(pk=invoice.pk)
        assert upgraded.is_tax_inclusive is True
        assert upgraded.is_tax_inclusive_verified is False
        assert upgraded.confirmed_at is None
        assert upgraded.confirmed_by_id is None
        assert upgraded.invoice_no == "PROBE-1027"
        assert str(upgraded.amount) == "100.00"
    finally:
        MigrationExecutor(connection).migrate(leaves)
