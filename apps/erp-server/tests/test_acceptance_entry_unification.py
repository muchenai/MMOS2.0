"""New full-form batches on pre-V2 projects preserve existing V1 records."""

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from tests.test_acceptance_v2 import BASE, action, post
from tests.test_staged_acceptance import setup_batch

from modules.annotation import services
from modules.annotation.models import AcceptanceBatch, Project
from modules.annotation.use_cases.acceptance_v2 import acceptance_task_scope
from modules.annotation.use_cases.billing_closure import (
    financial_status_allowed,
    financial_status_filter,
)
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def login_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def new_payload(pm, project, *, final=False):
    evidence = FileObject.objects.create(
        project=project,
        uploader_id=pm.session["_auth_user_id"],
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/full-acceptance.png",
        original_name="proof.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )
    return dict(
        project_id=project.pk,
        workflow_version=2,
        idempotency_key="full-form-legacy",
        amount="0.00",
        tax_basis="EXCLUSIVE",
        period_start="2026-11-01",
        period_end="2026-11-10",
        quantity_description="12.5",
        evidence_file_id=evidence.pk,
        remarks="full form",
        is_final=final,
    )


def test_v1_project_accepts_explicit_v2_without_rewriting_legacy_batch():
    pmo, pm, project, old, _ = setup_batch()
    assert project.commercial_workflow_version == 1
    old_snapshot = AcceptanceBatch.objects.filter(pk=old["acceptance_id"]).values().get()
    payload = new_payload(pm, project)
    created = post(pm, BASE, payload)
    assert created.status_code == 200, created.content
    row = created.json()
    assert row["workflow_version"] == 2
    assert row["period_start"] == payload["period_start"]
    assert row["quantity_description"] == "12.5"
    assert row["evidence_file_id"] == payload["evidence_file_id"]
    assert row["remarks"] == "full form"
    assert row["sequence"] == old["sequence"] + 1
    replay = post(pm, BASE, payload)
    assert replay.status_code == 200 and replay.json()["acceptance_id"] == row["acceptance_id"]
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200, submitted.content
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    assert acceptance_task_scope(actor, review=True).filter(pk=row["acceptance_id"]).exists()
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "ACCEPTED"
    assert AcceptanceBatch.objects.filter(pk=old["acceptance_id"]).values().get() == old_snapshot
    project.refresh_from_db()
    assert project.commercial_workflow_version == 1 and project.status == "OPERATING"
    assert action(pm, old, "submit").status_code == 200


def test_v2_final_on_old_project_keeps_finance_access_and_blocks_new_acceptance():
    pmo, pm, project, old, _ = setup_batch()
    AcceptanceBatch.objects.filter(pk=old["acceptance_id"]).update(status="VOIDED")
    response = post(pm, BASE, new_payload(pm, project, final=True))
    assert response.status_code == 200, response.content
    submitted = action(pm, response.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200, approved.content
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert financial_status_allowed(project)
    assert Project.objects.filter(financial_status_filter(), pk=project.pk).exists()
    assert not services.project_detail(
        get_user_model().objects.get(pk=pm.session["_auth_user_id"]), project.pk
    )["can_create_acceptance"]


@pytest.mark.parametrize("state,legacy", [("CLOSED", False), ("OPERATING", True)])
def test_unified_form_does_not_bypass_archived_or_closed_projects(state, legacy):
    _, pm, project, _, _ = setup_batch()
    payload = new_payload(pm, project)
    project.status = state
    project.is_legacy = legacy
    project.save(update_fields=["status", "is_legacy"])
    before = AcceptanceBatch.objects.filter(project=project).count()
    response = post(pm, BASE, payload)
    assert response.status_code in {403, 404, 409}, response.content
    assert AcceptanceBatch.objects.filter(project=project).count() == before


def test_full_form_still_requires_evidence_before_submit_and_preserves_idempotency():
    _, pm, project, _, _ = setup_batch()
    payload = new_payload(pm, project)
    payload["evidence_file_id"] = None
    result = post(pm, BASE, payload)
    assert result.status_code == 200, result.content
    assert action(pm, result.json(), "submit").status_code == 422
    replay = post(pm, BASE, {**payload, "amount": "10.00"})
    assert replay.status_code == 409


def test_v1_final_cannot_be_duplicated_by_new_form():
    _, pm, project, old, _ = setup_batch()
    AcceptanceBatch.objects.filter(pk=old["acceptance_id"]).update(is_final=True)
    response = post(pm, BASE, new_payload(pm, project, final=True))
    assert response.status_code == 409, response.content
    assert AcceptanceBatch.objects.filter(project=project).count() == 1


def test_explicit_v2_cannot_bypass_missing_granular_create_permission(settings):
    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_project")
    before = AcceptanceBatch.objects.filter(project=ctx.project).count()
    with pytest.raises(PermissionDenied):
        services.acceptance_create(
            ctx.actor,
            dict(
                project_id=ctx.project.pk,
                workflow_version=2,
                idempotency_key="forbidden-full-form",
                amount="0",
            ),
        )
    assert AcceptanceBatch.objects.filter(project=ctx.project).count() == before


@pytest.mark.parametrize("legacy_status", ["DRAFT", "SUBMITTED", "INTERNAL_APPROVED"])
def test_final_approval_waits_for_old_batches_to_finish(legacy_status):
    from django.utils import timezone

    pmo, pm, project, old, _ = setup_batch()
    if legacy_status != "DRAFT":
        old_response = action(pm, old, "submit")
        assert old_response.status_code == 200
        old = old_response.json()
    if legacy_status == "INTERNAL_APPROVED":
        old_response = action(pmo, old, "review", approve=True)
        assert old_response.status_code == 200
        old = old_response.json()
    created = post(pm, BASE, new_payload(pm, project, final=True))
    assert created.status_code == 200, created.content
    submitted = action(pm, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    final = submitted.json()
    blocked = action(pmo, final, "review", approve=True)
    assert blocked.status_code == 409, blocked.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert AcceptanceBatch.objects.get(pk=final["acceptance_id"]).status == "SUBMITTED"
    if legacy_status == "DRAFT":
        old = action(pm, old, "submit").json()
    if legacy_status != "INTERNAL_APPROVED":
        old = action(pmo, old, "review", approve=True).json()
    completed = action(
        pmo,
        old,
        "confirm",
        accepted=True,
        evidence_url="https://example.com/legacy-confirmed",
        confirmed_on=timezone.localdate().isoformat(),
    )
    assert completed.status_code == 200, completed.content
    approved = action(pmo, final, "review", approve=True)
    assert approved.status_code == 200, approved.content
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_old_project_final_review_cannot_capture_new_v2_final():
    from tests.test_project_delivery import delivery

    pmo, pm, project, old, _ = setup_batch()
    AcceptanceBatch.objects.filter(pk=old["acceptance_id"]).update(status="VOIDED")
    created = post(pm, BASE, new_payload(pm, project, final=True))
    assert created.status_code == 200, created.content
    submitted = action(pm, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    response = delivery(pm, project, "FINAL_REVIEW", scope_complete=True)
    assert response.status_code == 409, response.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert action(pmo, submitted.json(), "review", approve=True).status_code == 200
