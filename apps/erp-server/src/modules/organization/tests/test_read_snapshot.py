"""Two-connection experiments use only the disposable PostgreSQL test database."""

import psycopg
import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from modules.iam.models import User
from modules.organization import services
from modules.organization.models import Organization

from .test_company_resources import roster as roster

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("kind", ["manager", "department"])
def test_options_read_does_not_wait_for_structure_writer_lock(roster, kind):
    r = roster
    with psycopg.connect(**connection.get_connection_params()) as writer:
        writer.execute("SELECT pg_advisory_xact_lock(815174221)")
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = '250ms'")
        try:
            if kind == "manager":
                services.manager_options(r.actor, company_id=r.company.pk)
            else:
                services.department_options(r.actor, operation="create_department")
        finally:
            with connection.cursor() as cursor:
                cursor.execute("RESET statement_timeout")


def test_structure_read_snapshot_is_coherent_and_new_call_checks_revocation(roster):
    from modules.organization.use_cases.resource_validation import structure_read_snapshot

    r = roster
    before = r.company.organization_name
    with structure_read_snapshot():
        assert Organization.objects.get(pk=r.company.pk).organization_name == before
        with psycopg.connect(**connection.get_connection_params()) as writer:
            writer.execute("SELECT pg_advisory_xact_lock(815174221)")
            writer.execute(
                "UPDATE organization SET organization_name = %s WHERE organization_id = %s",
                ["Changed concurrently", r.company.pk],
            )
        assert Organization.objects.get(pk=r.company.pk).organization_name == before
    assert Organization.objects.get(pk=r.company.pk).organization_name == "Changed concurrently"
    services.manager_options(r.actor, company_id=r.company.pk)
    User.objects.filter(pk=r.actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.manager_options(r.actor, company_id=r.company.pk)


def test_options_inside_existing_transaction_keep_structure_lock(roster):
    with transaction.atomic(), CaptureQueriesContext(connection) as queries:
        services.manager_options(roster.actor, company_id=roster.company.pk)
    assert any("pg_advisory_xact_lock" in row["sql"] for row in queries)
