"""Project reads expose the independent signing snapshot within current scope."""

from datetime import datetime

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_granular_project_operations as granular
from tests import test_quotation_signing as signing
from tests.test_quotations import BASE, create, post, review, setup_quote

from granular_helpers import grant_operation
from modules.annotation.models import Project, ProjectQuote, ProjectSigning
from modules.annotation.services import project_detail, projects, reassign_project
from modules.iam.models import User

pytestmark = pytest.mark.django_db
local_files = signing.local_files
ctx = granular.ctx
PROJECTS = "/api/v1/annotation-projects/projects"


def approved_signing():
    pmo, pm, project, quote = signing.signing_quote()
    payload = signing.complete_payload(pmo, project, quote)
    response = post(pmo, f"{BASE}/{quote['quote_id']}/review", signing.approval(quote))
    assert response.status_code == 200, response.content
    # Represent a migrated historical approval without reopening the retired write API.
    values = {
        "aidp_project_id": "AIDP-001",
        "aidp_subproject_id": "AIDP-SUB-001",
        "signing_confirmed_at": datetime.fromisoformat(payload["signing_confirmed_at"]),
        "signing_file_id": payload["signing_file_id"],
    }
    ProjectQuote.objects.filter(pk=quote["quote_id"]).update(
        **values, signing_required_at_review=True, signing_confirmation_result="CONFIRMED"
    )
    ProjectSigning.objects.filter(project=project).update(
        **values, required=True, state="CONFIRMED", source_quote_id=quote["quote_id"]
    )
    return pm, project, pm.get(f"{BASE}/{quote['quote_id']}").json()


def test_project_list_and_detail_expose_the_same_approved_five_fields():
    pm, project, quote = approved_signing()
    detail = pm.get(f"{PROJECTS}/{project.pk}").json()["signing_summary"]
    page = pm.get(PROJECTS).json()["items"][0]["signing_summary"]
    assert page == detail
    assert detail == {
        "required": True,
        "state": "CONFIRMED",
        "version": 1,
        "can_manage": False,
        "can_view_quotation": True,
        "quote_id": quote["quote_id"],
        "quote_round": 1,
        "latest_quote_status": "SUCCEEDED",
        "has_newer_quote": False,
        "aidp_project_id": "AIDP-001",
        "aidp_subproject_id": "AIDP-SUB-001",
        "signing_confirmation_result": "CONFIRMED",
        "signing_confirmed_at": "2026-10-14T01:00:00Z",
        "signing_file_id": quote["signing_file_id"],
        "signing_file_name": "signing.png",
        "signing_file_content_type": "image/png",
    }
    assert "storage_key" not in str(detail)


def test_project_list_and_detail_expose_pricing_from_latest_successful_quote():
    pmo, pm, project, _, payload = setup_quote()
    first = create(pm, payload)
    assert review(pmo, first).status_code == 200

    latest_approved = ProjectQuote.objects.get(pk=first["quote_id"])
    latest_approved.pk = None
    latest_approved.round = 2
    latest_approved.status = "SUCCEEDED"
    latest_approved.idempotency_key = "approved-round-2"
    latest_approved.submit_idempotency_key = "approved-submit-round-2"
    latest_approved.pricing_method = "包天"
    latest_approved.unit_price = "8.500000"
    latest_approved.save()

    newer_draft = ProjectQuote.objects.get(pk=latest_approved.pk)
    newer_draft.pk = None
    newer_draft.round = 3
    newer_draft.status = "DRAFT"
    newer_draft.idempotency_key = "draft-round-3"
    newer_draft.submit_idempotency_key = None
    newer_draft.pricing_method = "计件"
    newer_draft.unit_price = "99.000000"
    newer_draft.save()

    expected = {
        "is_supplementary": False,
        "submitted_by_name": None,
        "quote_id": latest_approved.pk,
        "quote_round": 2,
        "latest_quote_status": "DRAFT",
        "has_newer_quote": True,
        "pricing_method": "包天",
        "unit_price": "8.500000",
    }
    detail = pm.get(f"{PROJECTS}/{project.pk}").json()["quotation_summary"]
    page = pm.get(PROJECTS).json()["items"][0]["quotation_summary"]
    assert detail == expected
    assert page == expected


def test_new_quote_draft_and_approval_do_not_replace_project_signing():
    pm, project, quote = approved_signing()
    newer = ProjectQuote.objects.get(pk=quote["quote_id"])
    newer.pk = None
    newer.round = 2
    newer.status = "DRAFT"
    newer.idempotency_key = "new-draft"
    newer.aidp_project_id = "UNAPPROVED-SECRET"
    newer.signing_file_id = None
    newer.signing_required_at_review = None
    newer.save()
    current = pm.get(f"{PROJECTS}/{project.pk}").json()["signing_summary"]
    assert current["quote_id"] == quote["quote_id"]
    assert current["aidp_project_id"] == "AIDP-001"
    assert current["signing_file_id"] == quote["signing_file_id"]
    assert current["has_newer_quote"] is True
    assert current["latest_quote_status"] == "DRAFT"
    newer.status = "SUCCEEDED"
    newer.signing_required_at_review = False
    newer.save()
    updated = pm.get(f"{PROJECTS}/{project.pk}").json()["signing_summary"]
    assert updated["quote_id"] == newer.pk
    assert updated["state"] == "CONFIRMED"
    assert updated["signing_file_id"] == quote["signing_file_id"]
    assert updated["aidp_project_id"] == "AIDP-001"
    assert updated["latest_quote_status"] == "SUCCEEDED"


@pytest.mark.parametrize("with_draft", [False, True])
def test_independent_signing_exposes_latest_successful_quote_for_price_correction(with_draft):
    pmo, pm, project, _, payload = setup_quote()
    quote = create(pmo, payload)
    assert project.signing.source_quote_id is None
    if with_draft:
        newer = ProjectQuote.objects.get(pk=quote["quote_id"])
        newer.pk = None
        newer.round = 2
        newer.status = "DRAFT"
        newer.idempotency_key = "correction-draft"
        newer.save()
    result = pm.get(f"{PROJECTS}/{project.pk}").json()["signing_summary"]
    assert result["quote_id"] == quote["quote_id"]
    assert result["quote_round"] == 1
    assert result["has_newer_quote"] is with_draft
    assert result["latest_quote_status"] == ("DRAFT" if with_draft else "SUCCEEDED")


@pytest.mark.parametrize("snapshot,state", [(None, "HISTORICAL"), (False, "NOT_REQUIRED")])
def test_project_distinguishes_historical_missing_data_from_no_signing_required(snapshot, state):
    pmo, pm, project, _, payload = setup_quote()
    quote = create(pm, payload)
    assert review(pmo, quote).status_code == 200
    ProjectQuote.objects.filter(pk=quote["quote_id"]).update(signing_required_at_review=snapshot)
    ProjectSigning.objects.filter(project=project).update(
        state=state, required=snapshot is not False, source_quote_id=quote["quote_id"]
    )
    project.customer.requires_quotation_signing = True
    project.customer.save()
    result = pm.get(f"{PROJECTS}/{project.pk}").json()["signing_summary"]
    assert result["state"] == state
    assert result["signing_confirmation_result"] == ""
    assert result["signing_file_id"] is None


def test_project_without_approved_quote_only_exposes_pending_not_draft_fields():
    _, pm, project, quote = signing.signing_quote()
    ProjectQuote.objects.filter(pk=quote["quote_id"]).update(aidp_project_id="DRAFT-SECRET")
    response = pm.get(f"{PROJECTS}/{project.pk}").json()
    result = response["signing_summary"]
    assert result["state"] == "PENDING"
    assert result["quote_id"] is None
    assert result["latest_quote_status"] == "SUBMITTED"
    assert result["aidp_project_id"] == ""
    assert response["quotation_summary"] == {
        "is_supplementary": False,
        "submitted_by_name": None,
        "quote_id": None,
        "quote_round": None,
        "latest_quote_status": "SUBMITTED",
        "has_newer_quote": False,
        "pricing_method": None,
        "unit_price": None,
    }


def test_signing_visibility_is_independent_of_quote_scope_and_revokes_on_next_read(ctx):
    grant_operation(ctx.person, "annotation.view_project", "all")
    assert project_detail(ctx.actor, ctx.project.pk)["signing_summary"]["state"] == "NOT_REQUIRED"
    assert (
        project_detail(ctx.actor, ctx.project.pk)["signing_summary"]["can_view_quotation"] is False
    )
    other = Project.objects.create(
        project_code="SIGNING-OTHER",
        project_name="Other",
        customer=ctx.customer,
        requirement=ctx.requirement,
        pm=ctx.other_person,
        is_legacy=False,
        status="OPERATING",
    )
    assert project_detail(ctx.actor, other.pk)["signing_summary"] is None
    signing_read = grant_operation(ctx.person, "annotation.view_project_signing", "all")
    assert project_detail(ctx.actor, other.pk)["signing_summary"] is not None
    signing_read.delete()
    assert project_detail(ctx.actor, other.pk)["signing_summary"] is None
    grant_operation(ctx.person, "annotation.view_project_signing", "self", effect="deny")
    assert project_detail(ctx.actor, ctx.project.pk)["signing_summary"] is None
    assert all(row["signing_summary"] is None for row in projects(ctx.actor)["items"])


def test_reassignment_response_drops_signing_when_project_read_scope_is_lost(ctx):
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_quotation", "all")
    grant_operation(ctx.person, "annotation.reassign_project", "self")
    assert project_detail(ctx.actor, ctx.project.pk)["signing_summary"] is not None
    result = reassign_project(
        ctx.actor,
        ctx.project.pk,
        {"version": ctx.project.version, "pm_id": ctx.other_person.pk, "reason": "范围转移"},
    )
    assert result["signing_summary"] is None


def test_signing_list_uses_bounded_queries_with_complete_approved_material():
    pm, project, quote = approved_signing()
    actor = User.objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as captured:
        result = projects(actor, limit=20)
    assert result["items"][0]["signing_summary"]["state"] == "CONFIRMED"
    baseline = len(captured)
    for number in range(4):
        clone = Project.objects.get(pk=project.pk)
        clone.pk = None
        clone.project_code = f"SIGNING-PERF-{number}"
        clone.project_name = f"签单查询项目-{number}"
        clone.save()
        copy = ProjectQuote.objects.get(pk=quote["quote_id"])
        copy.pk = None
        copy.project = clone
        copy.idempotency_key = f"signing-perf-{number}"
        copy.signing_file_id = None
        copy.signing_required_at_review = None
        copy.save()
        ProjectSigning.objects.create(
            project=clone, required=True, state="HISTORICAL", source_quote=copy
        )
    with CaptureQueriesContext(connection) as captured:
        result = projects(actor, limit=20)
    assert result["count"] == 5
    assert len(captured) <= baseline + 3
    assert len(captured) <= 65
