"""Commercial migration inventory must be aggregate-only and read-only."""

import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from modules.annotation.models import Customer, Project, ProjectQuote


@pytest.mark.django_db
def test_commercial_preflight_counts_legacy_without_disclosing_or_writing():
    customer = Customer.objects.create(customer_name="PRIVATE_CUSTOMER")
    Project.objects.create(
        customer=customer,
        project_code="PRIVATE_CODE",
        project_name="PRIVATE_NAME",
        status="QUOTING",
        is_legacy=True,
    )
    ProjectQuote.objects.create(details={"secret": "PRIVATE_QUOTE"})
    output = StringIO()
    with CaptureQueriesContext(connection) as queries:
        call_command("commercial_preflight", stdout=output)
    report = json.loads(output.getvalue())
    assert report["projects"]["QUOTING"] == 1
    assert report["legacy_quote_rows"] == 1
    assert report["quoting_missing_trial_success"] == 1
    assert report["acceptance_batches"] == {}
    assert "PRIVATE_" not in output.getvalue()
    assert not any(
        query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "ALTER"))
        for query in queries
    )


@pytest.mark.django_db
def test_commercial_preflight_empty_inventory_is_not_fake_ready():
    output = StringIO()
    call_command("commercial_preflight", stdout=output)
    report = json.loads(output.getvalue())
    assert report["projects"] == {}
    assert report["legacy_quote_rows"] == 0
    assert report["automatic_migration_authorized"] is False


@pytest.mark.django_db
def test_preflight_only_counts_legacy_after_structure_upgrade():
    from tests.test_commercial_foundation import commercial_rows

    actor, project, revision = commercial_rows()
    ProjectQuote.objects.create()
    ProjectQuote.objects.create(
        project=project,
        trial_result_revision=revision,
        created_by=actor,
        round=1,
        status="DRAFT",
        is_legacy=False,
    )
    output = StringIO()
    call_command("commercial_preflight", stdout=output)
    assert json.loads(output.getvalue())["legacy_quote_rows"] == 1
