"""Upgrade legacy explicit days without making them eligible for automatic overwrite."""

from datetime import date

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_legacy_days_become_manual_and_policy_defaults_off():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old_target = [leaf for leaf in leaves if leaf[0] != "organization"] + [
        ("organization", "0008_company_calendar")
    ]
    try:
        executor.migrate(old_target)
        # Rolling organization back also unapplies its dependants in other apps (hr,
        # annotation, payroll, ...). Replaying old_target would project their later
        # migrations back into the state, so build it from what is really applied.
        loader = MigrationExecutor(connection).loader
        old_apps = loader.project_state(
            [key for key in loader.applied_migrations if key in loader.graph.nodes]
        ).apps
        actor = old_apps.get_model("iam", "User").objects.create(username="holiday-upgrade")
        company = old_apps.get_model("organization", "Organization").objects.create(
            organization_code="holiday-upgrade",
            organization_name="Upgrade",
            organization_type="COMPANY",
        )
        original = old_apps.get_model("organization", "CompanyCalendarDay").objects.create(
            company_id=company.pk,
            day=date(2026, 10, 1),
            is_working_day=True,
            version=7,
            updated_by_id=actor.pk,
        )
        executor = MigrationExecutor(connection)
        executor.migrate(leaves)
        apps = executor.loader.project_state(leaves).apps
        upgraded = apps.get_model("organization", "CompanyCalendarDay").objects.get(pk=original.pk)
        assert (upgraded.source, upgraded.category, upgraded.dataset_id) == (
            "MANUAL",
            "MANUAL",
            None,
        )
        assert upgraded.is_working_day is True
        assert upgraded.version == 7
        policy = apps.get_model("organization", "CompanyCalendarSyncPolicy").objects.create(
            company_id=company.pk
        )
        assert policy.enabled is False
        assert policy.granted_by_id is None
    finally:
        MigrationExecutor(connection).migrate(leaves)
