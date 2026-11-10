"""Minimum options do not require or expose other complete ledgers."""

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404

from finance_test_helpers import business_values, grant_finance
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.acceptance import AcceptanceBatch
from test_granular_settlement import facts, grant

pytestmark = pytest.mark.django_db


def accepted_invoice_candidate(ctx):
    return AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=2,
        title="第二期",
        amount="20.00",
        status="ACCEPTED",
        recorded_by=ctx.actor,
    )


def test_invoice_options_need_no_acceptance_read_and_exclude_draft_candidates(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    facts(ctx)
    candidate = accepted_invoice_candidate(ctx)
    grant(ctx, "view_settlement_invoice", "create_settlement_invoice")
    # An unbilled draft cannot be offered, even when the actor may create invoices.
    candidate.status = "DRAFT"
    candidate.save(update_fields=["status"])
    assert services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)["count"] == 0
    candidate.status = "ACCEPTED"
    candidate.save(update_fields=["status"])
    # A previously invoiced acceptance must not be offered a second time.
    ctx.batch.status = "ACCEPTED"
    ctx.batch.save(update_fields=["status"])
    result = services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)
    assert result["field_access"]
    assert business_values(result) == {
        "count": 1,
        "items": [
            {"id": candidate.pk, "sequence": 2, "title": "第二期", "available_amount": "20.00"}
        ],
    }
    with pytest.raises(PermissionDenied):
        services.acceptance_list(ctx.actor, project_id=ctx.project.pk)
    assert (
        services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk, search="absent")[
            "count"
        ]
        == 0
    )


def test_allocation_options_need_no_receivable_read_and_only_return_balance(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    invoice, due, _, _ = facts(ctx)
    grant(ctx, "view_settlement_receipt", "allocate_settlement_receipt")
    result = services.settlement_allocation_options(ctx.actor, project_id=ctx.project.pk)
    assert result["field_access"]
    assert business_values(result) == {
        "count": 1,
        "items": [
            {
                "id": due.pk,
                "label": f"{invoice.invoice_no} · 第1期 第一期",
                "outstanding_amount": "70.00",
            }
        ],
    }
    with pytest.raises(PermissionDenied):
        services.settlement_receivables(ctx.actor, project_id=ctx.project.pk)


@pytest.mark.parametrize(
    "kind,read,action",
    [
        ("invoice", "view_settlement_invoice", "create_settlement_invoice"),
        ("allocation", "view_settlement_receipt", "allocate_settlement_receipt"),
    ],
)
@pytest.mark.parametrize("missing", ["read", "action", "scope"])
def test_options_require_action_and_corresponding_read_in_current_scope(
    settings, kind, read, action, missing
):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    facts(ctx)
    if missing != "read":
        grant(ctx, read)
    if missing != "action":
        grant(ctx, action, scope="self" if missing == "scope" else "all")
    if missing == "scope":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])
    with pytest.raises((PermissionDenied, Http404)):
        getattr(services, "settlement_" + kind + "_options")(ctx.actor, project_id=ctx.project.pk)


def test_options_filter_voided_full_reversed_before_search_count_page(settings):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    invoice, _, _, _ = facts(ctx)
    candidate = accepted_invoice_candidate(ctx)
    grant(
        ctx,
        "view_settlement_invoice",
        "create_settlement_invoice",
        "view_settlement_receipt",
        "allocate_settlement_receipt",
    )
    assert services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)["count"] == 1
    candidate.status = "VOIDED"
    candidate.save(update_fields=["status"])
    assert services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)["count"] == 0
    invoice.status = "REVERSED"
    invoice.save(update_fields=["status"])
    assert (
        services.settlement_allocation_options(
            ctx.actor, project_id=ctx.project.pk, search=invoice.invoice_no, limit=1
        )["count"]
        == 0
    )


def test_options_api_validates_required_project_and_minimum_serialized_fields(settings):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    facts(ctx)
    accepted_invoice_candidate(ctx)
    grant(
        ctx,
        "view_settlement_invoice",
        "create_settlement_invoice",
        "view_settlement_receipt",
        "allocate_settlement_receipt",
    )
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    for kind, keys in (
        ("invoice", {"id", "sequence", "title", "available_amount"}),
        ("allocation", {"id", "label", "outstanding_amount"}),
    ):
        path = f"/api/v1/annotation-projects/settlement/{kind}-options"
        assert client.get(path).status_code == 422
        for params in (
            {"project_id": 0},
            {"project_id": ctx.project.pk, "limit": 101},
            {"project_id": ctx.project.pk, "offset": -1},
        ):
            assert client.get(path, params).status_code == 422
        response = client.get(path, {"project_id": ctx.project.pk})
        assert response.status_code == 200, response.content
        assert response.json()["count"] == 1
        assert set(response.json()["items"][0]) == keys | {"field_access"}
        assert business_values(
            client.get(path, {"project_id": ctx.project.pk, "offset": 1}).json()
        ) == {
            "count": 1,
            "items": [],
        }
        assert Client().get(path, {"project_id": ctx.project.pk}).status_code == 401


@pytest.mark.parametrize("kind", ["invoice", "allocation"])
@pytest.mark.parametrize(
    "search,expected",
    [
        pytest.param("²", 0, id="unicode-nondecimal"),
        pytest.param("9" * 5000, 0, id="overlong-numeric"),
        pytest.param("1", 1, id="decimal-sequence"),
        pytest.param("１", 1, id="unicode-decimal-sequence"),
    ],
)
def test_numeric_search_is_bounded_and_preserves_valid_sequence_matches(
    settings, kind, search, expected
):
    ctx = create_settlement_context(settings)
    grant_finance(ctx.person, "invoice", "receivable")
    facts(ctx)
    accepted_invoice_candidate(ctx)
    grant(
        ctx,
        "view_settlement_invoice",
        "create_settlement_invoice",
        "view_settlement_receipt",
        "allocate_settlement_receipt",
    )
    if kind == "invoice":
        search = {"1": "2", "１": "２"}.get(search, search)
    assert (
        getattr(services, "settlement_" + kind + "_options")(
            ctx.actor, project_id=ctx.project.pk, search=search
        )["count"]
        == expected
    )
