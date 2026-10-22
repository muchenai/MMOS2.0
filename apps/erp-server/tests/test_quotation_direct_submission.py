"""PMO submissions must apply pricing without creating a pending approval."""

import pytest
from tests.test_quotation_signing import local_files, upload_signing  # noqa: F401
from tests.test_quotations import BASE, create, post, setup_quote

from modules.annotation.models import ProjectQuote, ProjectQuoteEvent
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("plan, status", [("", "OPERATING"), ("交付计划", "ESTABLISHED")])
@pytest.mark.parametrize("draft", [False, True])
def test_pmo_submission_succeeds_once_without_pending_task(plan, status, draft):
    pmo, pm, project, _, payload = setup_quote()
    payload["project_plan"] = plan
    if draft:
        row = create(pm, {**payload, "submit": False})
        payload = {"version": row["version"], "idempotency_key": "direct-submit"}
        url = f"{BASE}/{row['quote_id']}/submit"
    else:
        url = BASE
    result = post(pmo, url, payload)
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "SUCCEEDED"
    assert post(pmo, url, payload).json() == result.json()
    project.refresh_from_db()
    assert project.status == status
    assert not ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()
    assert (
        ProjectQuoteEvent.objects.filter(
            quote_id=result.json()["quote_id"], action="APPROVE"
        ).count()
        == 1
    )


def test_direct_signing_requires_complete_evidence_and_exposes_policy_before_draft():
    pmo, pm, project, _, payload = setup_quote()
    project.customer.requires_quotation_signing = True
    project.customer.save()
    url = f"/api/v1/annotation-projects/projects/{project.pk}/quotation-context"
    context = pmo.get(url).json()
    assert context["requires_signing_confirmation"] is True
    assert context["capabilities"]["can_submit_directly"] is True
    assert pm.get(url).json()["capabilities"]["can_submit_directly"] is False
    result = post(pmo, BASE, payload)
    assert result.status_code == 422
    assert not ProjectQuote.objects.exists()
    uploaded = upload_signing(pmo, project.pk)
    assert uploaded.status_code == 200, uploaded.content
    payload.update(
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-20T09:00:00+08:00",
        signing_file_id=uploaded.json()["file_id"],
        aidp_project_id=" AIDP-1 ",
    )
    result = post(pmo, BASE, payload)
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "SUCCEEDED"
    assert result.json()["signing_required_at_review"] is True
    assert result.json()["aidp_project_id"] == "AIDP-1"
    assert result.json()["signing_file_id"] == payload["signing_file_id"]


def test_pmo_can_retry_draft_after_missing_signing_without_version_change():
    pmo, pm, project, _, payload = setup_quote()
    project.customer.requires_quotation_signing = True
    project.customer.save()
    row = create(pm, {**payload, "submit": False})
    url = f"{BASE}/{row['quote_id']}/submit"
    data = {"version": row["version"], "idempotency_key": "signing-retry"}
    assert post(pmo, url, data).status_code == 422
    saved = ProjectQuote.objects.get(pk=row["quote_id"])
    assert saved.status == "DRAFT"
    assert saved.version == row["version"]
    uploaded = upload_signing(pmo, project.pk)
    assert uploaded.status_code == 200, uploaded.content
    data.update(
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-20T09:00:00+08:00",
        signing_file_id=uploaded.json()["file_id"],
    )
    result = post(pmo, url, data)
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "SUCCEEDED"
    assert post(pmo, url, data).json() == result.json()


def test_pm_submission_still_requires_review_and_cannot_choose_direct_mode():
    _, pm, _, _, payload = setup_quote()
    assert post(pm, BASE, {**payload, "direct": True}).status_code == 422
    row = create(pm, payload)
    assert row["status"] == "SUBMITTED"
    assert ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION").status == "PENDING"


@pytest.mark.parametrize("draft", [False, True])
def test_existing_unsigned_idempotency_receipts_replay_after_contract_extension(draft):
    from erp_server.business import validated
    from modules.annotation.quotation_schemas import QuotationCreate
    from modules.annotation.use_cases.quotations import fingerprint

    _, pm, _, _, payload = setup_quote()
    row = create(pm, {**payload, "submit": not draft})
    if draft:
        url = f"{BASE}/{row['quote_id']}/submit"
        payload = {"version": row["version"], "idempotency_key": "old-submit"}
        response = post(pm, url, payload)
        assert response.status_code == 200, response.content
        frozen = response.json()
        field = "submit_request_hash"
        old_hash = fingerprint({"quote_id": row["quote_id"], **payload})
    else:
        url, frozen, field = BASE, row, "request_hash"
        normalized = validated(QuotationCreate, payload)
        old_hash = fingerprint(
            {
                key: normalized[key]
                for key in (
                    "project_id",
                    "submit",
                    "idempotency_key",
                    "pricing_method",
                    "unit_price",
                    "project_plan",
                    "theoretical_output",
                    "profit_file_id",
                    "profit_url",
                )
            }
        )
    ProjectQuote.objects.filter(pk=row["quote_id"]).update(**{field: old_hash})
    result = post(pm, url, payload)
    assert result.status_code == 200, result.content
    assert result.json() == frozen


@pytest.mark.parametrize(
    "scope, expected",
    [
        ("all", "SUCCEEDED"),
        ("self", "SUCCEEDED"),
        ("deny", "SUBMITTED"),
        ("none", "SUBMITTED"),
    ],
)
def test_granular_direct_submission_uses_current_scoped_bypass_authority(settings, scope, expected):
    from django.utils import timezone

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.annotation.models import ProjectTrial, ProjectTrialResultRevision

    ctx = create_settlement_context(settings)
    from tests.granular_helpers import create_ready_actor

    _, reviewer = create_ready_actor(settings, suffix="direct-reviewer")
    for code in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(reviewer, "annotation." + code)
    ctx.project.commercial_workflow_version = 2
    ctx.project.status = "WAITING_QUOTE"
    ctx.project.save()
    trial = ProjectTrial.objects.create(project=ctx.project, status="SUCCEEDED", result="SUCCESS")
    ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=ctx.actor, recorded_at=timezone.now()
    )
    for code in ("view_quotation", "change_quotation"):
        grant_operation(ctx.person, "annotation." + code)
    review_grant = grant_operation(ctx.person, "annotation.bypass_quotation_review", "all")
    context = services.quotation_context(ctx.actor, ctx.project.pk)
    assert context["capabilities"]["can_submit_directly"] is True
    if scope == "deny":
        grant_operation(ctx.person, "annotation.bypass_quotation_review", effect="deny")
    elif scope == "none":
        review_grant.delete()
    else:
        review_grant.scope = scope
        review_grant.save()
    result = services.quotation_create(
        ctx.actor,
        dict(
            project_id=ctx.project.pk,
            pricing_method="计件",
            unit_price="2",
            submit=True,
            idempotency_key="granular-direct",
        ),
    )
    assert result["status"] == expected
    assert ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists() == (
        expected == "SUBMITTED"
    )


@pytest.mark.parametrize(
    "invalid", ["wrong_purpose", "not_ready", "missing_object", "unconfirmed", "naive_time"]
)
def test_direct_submission_rejects_invalid_signing_and_rolls_back(invalid):
    from django.core.files.storage import default_storage

    from modules.integration.models import FileObject

    pmo, _, project, _, payload = setup_quote()
    project.customer.requires_quotation_signing = True
    project.customer.save()
    uploaded = upload_signing(pmo, project.pk)
    assert uploaded.status_code == 200, uploaded.content
    file = FileObject.objects.get(pk=uploaded.json()["file_id"])
    payload.update(
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-20T09:00:00+08:00",
        signing_file_id=file.pk,
    )
    if invalid == "wrong_purpose":
        file.purpose = "PROFIT"
    elif invalid == "not_ready":
        file.status = "ACTIVE"
    elif invalid == "missing_object":
        default_storage.delete(file.storage_key)
    elif invalid == "unconfirmed":
        payload["signing_confirmation_result"] = "NOT_CONFIRMED"
    else:
        payload["signing_confirmed_at"] = "2026-10-20T09:00:00"
    file.save()
    response = post(pmo, BASE, payload)
    assert response.status_code in {422, 404}, response.content
    assert not ProjectQuote.objects.exists()
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
