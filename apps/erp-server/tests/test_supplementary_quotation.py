"""REQ-0053 F02: a quote for accepted pre-closure output must not restart production."""

from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_acceptance_single_approve import api_client, review, submit
from tests.test_acceptance_single_approve import ctx as ctx
from tests.test_quotations import BASE, create, post

from granular_helpers import attach_company_fixture, bind_project_pmo, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    ProjectQuote,
    ProjectStatusHistory,
    ProjectTrial,
    ProjectTrialResultRevision,
)
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db


@pytest.fixture
def trial(ctx):
    attach_company_fixture(ctx.other_person)
    bind_project_pmo(ctx.other_person)
    grant_operation(ctx.other_person, "annotation.close_project_manually")
    for code in ("view_quotation", "change_quotation", "perform_project_quotation"):
        grant_operation(ctx.other_person, "annotation." + code)
    ctx.project.status = "TRIAL"
    ctx.project.save()
    ctx.trial = ProjectTrial.objects.create(project=ctx.project, status="IN_PROGRESS")
    ctx.payload = {
        "project_id": ctx.project.pk,
        "pricing_method": "计件",
        "unit_price": "3.125",
        "quoted_efficiency": "12.5",
        "submit": True,
        "idempotency_key": "supplement",
    }
    return ctx


def close(c):
    services.close_project_manually(
        c.pmo,
        c.project.pk,
        {"version": c.project.version, "reason": "停止生产", "idempotency_key": "end"},
    )
    c.project.refresh_from_db()
    return c.payload | {"manual_closure_id": c.project.manual_closure.pk}


def test_trial_interrupted_before_result_can_quote_then_accept_once(trial):
    c = trial
    payload = close(c)
    before = list(ProjectStatusHistory.objects.values())
    ended_on = c.project.ended_on
    client = api_client(c.pmo)
    url = f"/api/v1/annotation-projects/projects/{c.project.pk}"
    assert client.get(url).json()["can_supplement_quote"]
    context = client.get(url + "/quotation-context").json()
    assert context["source"]["manual_closure_id"] == payload["manual_closure_id"]
    assert context["capabilities"]["can_create"]
    assert context["capabilities"]["can_submit_directly"]
    assert not services.acceptance_project_options(c.pm)["count"]
    # An ordinary form opened before closure cannot silently become a supplementary quote.
    assert post(client, BASE, c.payload).status_code == 409
    assert post(client, BASE, payload | {"manual_closure_id": 999999}).status_code == 409
    assert post(client, BASE, payload | {"unit_price": "0"}).status_code == 422
    assert not ProjectQuote.objects.filter(project=c.project).exists()
    row = create(client, payload)
    assert row["source_type"] == "SUPPLEMENTARY" and row["status"] == "SUCCEEDED"
    assert create(client, payload) == row
    assert post(client, BASE, payload | {"idempotency_key": "second"}).status_code == 409
    quote = ProjectQuote.objects.get(project=c.project)
    assert quote.manual_closure == c.project.manual_closure
    assert quote.trial_result_revision_id is None and quote.source_application_id is None
    assert (
        quote.events.get(action="APPROVE").after["source"]["manual_closure_id"]
        == quote.manual_closure_id
    )
    assert not ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()
    detail = client.get(url).json()
    assert not detail["can_supplement_quote"]
    assert detail["quotation_summary"]["is_supplementary"]
    assert detail["quotation_summary"]["submitted_by_name"] == c.other_person.name
    assert review(c.pmo, submit(c, final=True))["status"] == "ACCEPTED"
    c.project.refresh_from_db()
    c.trial.refresh_from_db()
    assert c.project.quoted_efficiency == Decimal("12.5")
    assert c.project.status == "CLOSED" and c.project.ended_on == ended_on
    assert c.project.first_started_at is None
    assert list(ProjectStatusHistory.objects.values()) == before
    assert not c.trial.result and not c.trial.result_revisions.exists()


def test_terminated_draft_does_not_supply_supplementary_fields(trial):
    c = trial
    c.trial.status, c.trial.result = "SUCCEEDED", "SUCCESS"
    c.trial.save()
    revision = ProjectTrialResultRevision.objects.create(
        trial=c.trial, revision=1, result="SUCCESS", recorded_by=c.pmo, recorded_at=timezone.now()
    )
    c.project.status = "WAITING_QUOTE"
    c.project.save()
    draft = services.quotation_create(
        c.pmo,
        {
            "project_id": c.project.pk,
            "project_plan": "旧计划",
            "idempotency_key": "old",
        },
    )
    payload = close(c)
    old = ProjectQuote.objects.get(pk=draft["quote_id"])
    assert old.status == "TERMINATED" and not old.submitted_at
    listing = services.quotations(c.pmo, stage="ACTIONABLE")
    assert listing["items"][0]["capabilities"]["can_requote"]
    new = services.quotation_create(c.pmo, payload | {"submit": False})
    assert not new["project_plan"] and new["previous_quote_id"] == old.pk
    assert new["source"]["trial_result_revision_id"] == revision.pk
    assert not services.acceptance_project_options(c.pm)["count"]
    result = services.quotation_submit(
        c.pmo,
        new["quote_id"],
        {
            "version": new["version"],
            "idempotency_key": "submit",
        },
    )
    assert result["status"] == "SUCCEEDED"
    assert services.acceptance_project_options(c.pm)["count"] == 1
    assert services.quotation_detail(c.pmo, old.pk)["status"] == "TERMINATED"


@pytest.mark.parametrize("status", ["TRIAL", "ENDED", "CLOSED"])
def test_without_manual_closure_no_quote_exception(trial, status):
    c = trial
    c.project.status = status
    c.project.save()
    with pytest.raises(HttpError):
        services.quotation_create(c.pmo, c.payload | {"manual_closure_id": 1})
    assert not services.quotation_context(c.pmo, c.project.pk)["capabilities"]["can_create"]
    assert not ProjectQuote.objects.exists()


def test_non_pmo_cannot_quote_even_with_quote_permissions(trial):
    c = trial
    payload = close(c)
    attach_company_fixture(c.person)
    for code in ("view_quotation", "change_quotation", "perform_project_quotation"):
        grant_operation(c.person, "annotation." + code)
    assert not services.quotation_context(c.pm, c.project.pk)["capabilities"]["can_create"]
    assert not services.project_detail(c.pm, c.project.pk)["can_supplement_quote"]
    with pytest.raises(PermissionDenied):
        services.quotation_create(c.pm, payload)


def test_supplementary_and_ordinary_quote_require_distinct_links(trial):
    c = trial
    close(c)
    for source in ("ORDINARY", "SUPPLEMENTARY"):
        with pytest.raises(IntegrityError), transaction.atomic():
            ProjectQuote.objects.create(
                source=source,
                status="DRAFT",
                project=c.project,
                round=1,
                created_by=c.pmo,
                is_legacy=False,
            )
