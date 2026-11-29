"""Settlement capabilities query distinct owners only for active settlement actions."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests.test_settlement_ledger_summary import field_grants, login

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import Project
from test_finance_annotation_fields import finance_grants
from test_granular_settlement import grant

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("contract_only", [False, True])
def test_no_settlement_action_does_not_query_project_owners(settings, contract_only):
    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "iam.access_finance")
    if contract_only:
        grant(ctx, "view_contracts")
    with CaptureQueriesContext(connection) as queries:
        result = services.capabilities(ctx.actor)
    assert result["finance_access"] is True
    assert result["operations"]["annotation.view_contracts"] is contract_only
    assert not result["operations"]["annotation.create_settlement_invoice"]
    assert not [
        query["sql"]
        for query in queries
        if 'FROM "project"' in query["sql"] and not query["sql"].startswith("SELECT 1 AS")
    ]


@pytest.mark.parametrize("scope", ["self", "all_except_self"])
def test_settlement_capability_queries_distinct_owners_and_preserves_scope(settings, scope):
    ctx = create_settlement_context(settings)
    for code, owner in (("duplicate", ctx.person), ("other", ctx.other_person)):
        Project.objects.create(
            project_code=code,
            project_name=code,
            customer=ctx.project.customer,
            requirement=ctx.project.requirement,
            pm=owner,
            status="OPERATING",
            is_legacy=False,
        )
    if scope == "all_except_self":
        grant(ctx, "view_settlement_invoice", "create_settlement_invoice")
        grant(
            ctx, "view_settlement_invoice", "create_settlement_invoice", scope="self", effect="deny"
        )
    else:
        grant(ctx, "view_settlement_invoice", "create_settlement_invoice", scope=scope)
    finance_grants(ctx, "invoice")
    with CaptureQueriesContext(connection) as queries:
        result = services.capabilities(ctx.actor)
    assert result["operations"]["annotation.create_settlement_invoice"] is True
    owner_queries = [
        query["sql"]
        for query in queries
        if 'FROM "project"' in query["sql"] and not query["sql"].startswith("SELECT 1 AS")
    ]
    assert len(owner_queries) == 1
    assert owner_queries[0].startswith('SELECT DISTINCT "project"."pm_id"')
    assert "ORDER BY" not in owner_queries[0]


@pytest.mark.parametrize("admin", [False, True])
def test_invoice_search_fields_are_in_capabilities(settings, client, admin):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    finance_grants(ctx, "invoice")
    if admin:
        type(ctx.actor).objects.filter(pk=ctx.actor.pk).update(is_superuser=True)
    from modules.iam.models import FeishuIdentity

    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    response = client.get("/api/v1/annotation-projects/capabilities")
    assert response.status_code == 200, response.content
    fields = response.json()["finance_fields"]["invoice"]
    for name in ("project_name", "project_code", "customer_name", "acceptance_no"):
        assert fields[name]["read"] == "full"


@pytest.mark.parametrize("scope", ["all", "self"])
def test_receipt_and_receivable_filter_fields_are_in_capabilities(settings, client, scope):
    """Workspace filters run across owners, so only an "all" grant makes them full reads."""
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_receipt", "view_settlement_receivable")
    field_grants(ctx, "receipt", "receivable", scope=scope)
    login(client, ctx.actor)

    response = client.get("/api/v1/annotation-projects/capabilities")

    assert response.status_code == 200, response.content
    fields = response.json()["finance_fields"]
    reads = {
        (resource, key): fields[resource][key]["read"]
        for resource, keys in (
            ("receipt", ("status", "reference")),
            ("receivable", ("outstanding_amount", "overdue_amount", "invoice_no")),
        )
        for key in keys
    }
    assert set(reads.values()) == ({"full"} if scope == "all" else {"hidden"})


def test_invoice_search_capability_obeys_field_revocation(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    finance_grants(ctx, "invoice")
    assert (
        services.capabilities(ctx.actor)["finance_fields"]["invoice"]["customer_name"]["read"]
        == "full"
    )
    grant_operation(ctx.person, "iam.fin_invoice_customer_name_view", effect="deny")
    assert (
        services.capabilities(ctx.actor)["finance_fields"]["invoice"]["customer_name"]["read"]
        != "full"
    )
