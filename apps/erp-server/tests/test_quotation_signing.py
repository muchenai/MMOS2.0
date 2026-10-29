from unittest.mock import patch

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from tests.test_controlled_files import PNG
from tests.test_quotations import BASE, create, post, setup_quote

from modules.annotation.models import Project, ProjectQuote, ProjectQuoteEvent, ProjectSigning
from modules.approval.models import ApprovalAction, ApprovalTask
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db


def test_preview_contract_describes_actual_binary_media_not_json():
    from erp_server.api import api

    response = api.get_openapi_schema()["paths"]["/api/v1/integrations/files/{file_id}/preview"][
        "get"
    ]["responses"][200]
    assert set(response["content"]) == {"image/png", "image/jpeg", "image/webp", "application/pdf"}
    assert response["content"]["application/pdf"]["schema"] == {
        "type": "string",
        "format": "binary",
    }


@pytest.fixture(autouse=True)
def local_files(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def signing_quote():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    project.customer.requires_quotation_signing = True
    project.customer.save(update_fields=["requires_quotation_signing"])
    # This helper models a project whose frozen requirement was already enabled.
    ProjectSigning.objects.update_or_create(
        project=project, defaults={"required": True, "state": "PENDING"}
    )
    return pmo, pm, project, pm.get(f"{BASE}/{row['quote_id']}").json()


def upload_signing(client, project_id):
    return client.post(
        "/api/v1/integrations/files",
        {
            "project_id": project_id,
            "purpose": "SIGNING",
            "file": SimpleUploadedFile("signing.png", PNG),
        },
    )


def approval(row, **extra):
    return {"version": row["version"], "decision": "APPROVE", **extra}


@pytest.mark.parametrize(
    "extra",
    [
        {"signing_confirmation_result": "NOT_CONFIRMED"},
        {"signing_confirmation_result": "CONFIRMED"},
        {
            "signing_confirmation_result": "CONFIRMED",
            "signing_confirmed_at": "2026-10-14T09:00:00+08:00",
        },
    ],
)
@pytest.mark.parametrize("decision", ["APPROVE", "RETURN"])
def test_quotation_review_rejects_signing_writes_without_side_effects(extra, decision):
    pmo, _, project, row = signing_quote()
    events = ProjectQuoteEvent.objects.count()
    response = post(
        pmo,
        f"{BASE}/{row['quote_id']}/review",
        approval(row, **extra, decision=decision, reason="复核资料"),
    )
    assert response.status_code == 422, response.content
    project.refresh_from_db()
    assert project.status == "QUOTING"
    assert ProjectQuote.objects.get(pk=row["quote_id"]).status == "SUBMITTED"
    assert ProjectQuoteEvent.objects.count() == events
    assert ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION").status == "PENDING"
    assert not ApprovalAction.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()


def complete_payload(pmo, project, row):
    uploaded = upload_signing(pmo, project.pk)
    assert uploaded.status_code == 200, uploaded.content
    return approval(
        row,
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-14T09:00:00+08:00",
        signing_file_id=uploaded.json()["file_id"],
    )


def test_real_project_signing_upload_keeps_quote_history_and_optional_ids_empty():
    pmo, pm, project, row = signing_quote()
    assert row["requires_signing_confirmation"] is False
    data = complete_payload(pmo, project, row)
    response = pmo.put(
        f"/api/v1/annotation-projects/projects/{project.pk}/signing",
        {
            "version": 1,
            "idempotency_key": "confirm-signing",
            "signing_confirmed_at": data["signing_confirmed_at"],
            "signing_file_id": data["signing_file_id"],
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["state"] == "CONFIRMED"
    assert result["aidp_project_id"] == ""
    assert result["aidp_subproject_id"] == ""
    assert result["signing_file_id"] == data["signing_file_id"]
    assert result["signing_file_name"] == "signing.png"
    assert post(pmo, f"{BASE}/{row['quote_id']}/review", approval(row)).status_code == 200
    event = ProjectQuoteEvent.objects.get(quote_id=row["quote_id"], action="APPROVE")
    assert event.after["signing_file_id"] is None
    project.customer.requires_quotation_signing = False
    project.customer.save(update_fields=["requires_quotation_signing"])
    assert pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/signing").json()["required"]
    assert pm.get(f"{BASE}/{row['quote_id']}").json()["signing_file_id"] is None
    preview = pm.get(f"/api/v1/integrations/files/{data['signing_file_id']}/preview")
    assert preview.status_code == 200
    assert b"".join(preview.streaming_content) == PNG
    assert preview["Content-Disposition"].startswith("inline;")
    assert preview["X-Content-Type-Options"] == "nosniff"


def test_return_does_not_require_signing_and_todo_cannot_write_signing():
    pmo, _, _, row = signing_quote()
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION")
    response = post(
        pmo, f"/api/v1/approvals/todos/{task.pk}/review", approval(row, aidp_project_id="bypass")
    )
    assert response.status_code == 422, response.content
    response = post(
        pmo,
        f"{BASE}/{row['quote_id']}/review",
        {"version": row["version"], "decision": "RETURN", "reason": "补齐报价"},
    )
    assert response.status_code == 200, response.content
    assert response.json()["signing_file_id"] is None


def test_todo_approves_quote_with_pending_signing():
    pmo, _, project, row = signing_quote()
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION")
    response = post(pmo, f"/api/v1/approvals/todos/{task.pk}/review", approval(row))
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "SUCCEEDED"
    assert response.json()["aidp_project_id"] == ""
    assert project.signing.state == "PENDING"


@pytest.mark.parametrize(
    "invalid",
    ["wrong_project", "wrong_purpose", "not_ready", "missing_object", "missing_time", "naive_time"],
)
def test_invalid_signing_material_cannot_confirm_project(invalid):
    pmo, _, project, row = signing_quote()
    data = complete_payload(pmo, project, row)
    data = {
        "version": 1,
        "idempotency_key": "invalid-signing",
        "signing_confirmed_at": data["signing_confirmed_at"],
        "signing_file_id": data["signing_file_id"],
    }
    file = FileObject.objects.get(pk=data["signing_file_id"])
    if invalid == "wrong_project":
        other = Project.objects.get(pk=project.pk)
        other.pk = None
        other.project_code = "SIGNING-OTHER"
        other.project_name = "其他签约项目"
        other.save()
        file.project_id = other.pk
    elif invalid == "wrong_purpose":
        file.purpose = "PROFIT"
    elif invalid == "not_ready":
        file.status = "ACTIVE"
    elif invalid == "missing_object":
        default_storage.delete(file.storage_key)
    elif invalid == "missing_time":
        data["signing_confirmed_at"] = None
    else:
        data["signing_confirmed_at"] = "2026-10-14T09:00:00"
    file.save()
    response = pmo.put(
        f"/api/v1/annotation-projects/projects/{project.pk}/signing",
        data,
        content_type="application/json",
    )
    assert response.status_code in {422, 404}, response.content
    assert ProjectQuote.objects.get(pk=row["quote_id"]).status == "SUBMITTED"
    assert project.signing.state == "PENDING"
    assert not project.signing.revisions.exists()


def test_pm_cannot_upload_signing_or_review_and_failed_transaction_leaves_no_review_data():
    pmo, pm, project, row = signing_quote()
    assert upload_signing(pm, project.pk).status_code == 403
    data = approval(row)
    assert post(pm, f"{BASE}/{row['quote_id']}/review", data).status_code == 403
    with (
        patch(
            "modules.annotation.use_cases.quotation_reviews.record_business_operation",
            side_effect=DatabaseError("audit unavailable"),
        ),
        pytest.raises(DatabaseError),
    ):
        post(pmo, f"{BASE}/{row['quote_id']}/review", data)
    saved = ProjectQuote.objects.get(pk=row["quote_id"])
    assert saved.status == "SUBMITTED"
    assert saved.signing_file_id is None
    assert saved.signing_confirmed_at is None
    assert not ApprovalAction.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()


def test_customer_admin_policy_is_explicit_preserved_on_rename_and_not_inferred_from_name():
    pmo, pm, project, row = signing_quote()
    url = f"/api/v1/annotation-projects/customers/{project.customer_id}"
    assert (
        pm.patch(
            url,
            {
                "customer_name": "绕过",
                "requires_quotation_signing": False,
                "version": project.customer.version,
            },
            content_type="application/json",
        ).status_code
        == 403
    )
    updated = pmo.patch(
        url,
        {"customer_name": "重命名客户", "version": project.customer.version},
        content_type="application/json",
    )
    assert updated.status_code == 200, updated.content
    assert updated.json()["requires_quotation_signing"] is True
    assert project.signing.required is True
    disabled = pmo.patch(
        url,
        {
            "customer_name": "字节",
            "requires_quotation_signing": False,
            "version": updated.json()["version"],
        },
        content_type="application/json",
    )
    assert disabled.status_code == 200, disabled.content
    project.signing.refresh_from_db()
    assert project.signing.required is True
    assert post(pmo, f"{BASE}/{row['quote_id']}/review", approval(row)).status_code == 200


def test_policy_enabled_later_does_not_relabel_or_modify_approved_history():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    assert post(pmo, f"{BASE}/{row['quote_id']}/review", approval(row)).status_code == 200
    # Simulate a historical review that explicitly froze the old no-signing policy.
    ProjectQuote.objects.filter(pk=row["quote_id"]).update(signing_required_at_review=False)
    project.customer.requires_quotation_signing = True
    project.customer.save(update_fields=["requires_quotation_signing"])
    detail = pm.get(f"{BASE}/{row['quote_id']}").json()
    assert detail["requires_signing_confirmation"] is False
    assert detail["signing_file_id"] is None
    assert detail["status"] == "SUCCEEDED"


def test_stale_version_does_not_persist_signing_and_cross_scope_cannot_download():
    from tests.test_project_review import _actor

    pmo, _, project, row = signing_quote()
    data = complete_payload(pmo, project, row)
    response = post(
        pmo, f"{BASE}/{row['quote_id']}/review", approval(row, version=row["version"] + 1)
    )
    assert response.status_code == 409, response.content
    assert ProjectQuote.objects.get(pk=row["quote_id"]).signing_file_id is None
    other = _actor(
        "SIGNING-STRANGER", permissions=("annotation.view_project", "annotation.view_quotation")
    )
    for suffix in ("download", "preview"):
        assert other.get(
            f"/api/v1/integrations/files/{data['signing_file_id']}/{suffix}"
        ).status_code in {403, 404}


def test_granular_quote_reviewer_cannot_upload_signing_without_independent_authority(settings):
    from django.utils import timezone

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services as annotation
    from modules.annotation.models import ProjectTrial, ProjectTrialResultRevision
    from modules.integration import services as integration

    ctx = create_settlement_context(settings)
    ctx.project.commercial_workflow_version = 2
    ctx.project.status = "WAITING_QUOTE"
    ctx.project.save()
    ctx.project.customer.requires_quotation_signing = False
    ctx.project.customer.save()
    trial = ProjectTrial.objects.create(project=ctx.project, status="SUCCEEDED", result="SUCCESS")
    ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=ctx.actor, recorded_at=timezone.now()
    )
    for code in ("view_quotation", "change_quotation"):
        grant_operation(ctx.person, "annotation." + code)
    for code in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(ctx.other_person, "annotation." + code)
    row = annotation.quotation_create(
        ctx.actor,
        dict(
            project_id=ctx.project.pk,
            pricing_method="计件",
            unit_price="1",
            submit=True,
            idempotency_key="signing-granular",
        ),
    )
    ctx.project.customer.requires_quotation_signing = True
    ctx.project.customer.save()
    from django.core.exceptions import PermissionDenied

    grant_operation(ctx.person, "annotation.review_quotation")
    with pytest.raises(PermissionDenied):
        integration.upload_file(
            ctx.actor, ctx.project.pk, "SIGNING", SimpleUploadedFile("self.png", PNG)
        )
    with pytest.raises(PermissionDenied):
        integration.upload_file(
            ctx.other, ctx.project.pk, "SIGNING", SimpleUploadedFile("proof.png", PNG)
        )
    result = annotation.quotation_review(
        ctx.other,
        row["quote_id"],
        approval(row),
    )
    assert result["status"] == "SUCCEEDED"
    assert not result["capabilities"]["can_edit"]


def test_pm_draft_submit_and_review_tolerate_empty_legacy_signing_fields():
    pmo, pm, project, _, payload = setup_quote()
    project.customer.requires_quotation_signing = True
    project.customer.save()
    ProjectSigning.objects.filter(project=project).update(required=True, state="PENDING")
    assert upload_signing(pm, project.pk).status_code == 403
    draft = create(pm, {**payload, "submit": False, "signing_file_id": None})
    assert draft["signing_file_id"] is None
    assert draft["status"] == "DRAFT"
    response = post(
        pm,
        f"{BASE}/{draft['quote_id']}/submit",
        {
            "version": draft["version"],
            "idempotency_key": "unsigned-submit",
            "signing_confirmation_result": "",
            "signing_confirmed_at": None,
        },
    )
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["status"] == "SUBMITTED"
    reviewed = post(pmo, f"{BASE}/{row['quote_id']}/review", approval(row))
    assert reviewed.status_code == 200, reviewed.content
    assert reviewed.json()["signing_file_id"] is None
    assert project.signing.state == "PENDING"


def test_empty_legacy_fields_do_not_erase_historical_quote_material_during_review():
    from datetime import datetime

    pmo, _, project, row = signing_quote()
    data = complete_payload(pmo, project, row)
    ProjectQuote.objects.filter(pk=row["quote_id"]).update(
        signing_required_at_review=True,
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at=datetime.fromisoformat(data["signing_confirmed_at"]),
        signing_file_id=data["signing_file_id"],
        aidp_project_id="HISTORICAL-AIDP",
    )
    response = post(
        pmo,
        f"{BASE}/{row['quote_id']}/review",
        approval(
            row,
            aidp_project_id="",
            aidp_subproject_id="",
            signing_confirmation_result="",
            signing_confirmed_at=None,
            signing_file_id=None,
        ),
    )
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["status"] == "SUCCEEDED"
    assert result["signing_required_at_review"] is True
    assert result["signing_confirmation_result"] == "CONFIRMED"
    assert result["signing_file_id"] == data["signing_file_id"]
    assert result["aidp_project_id"] == "HISTORICAL-AIDP"
    assert result["requires_signing_confirmation"] is False
    assert result["capabilities"]["can_confirm_signing"] is False
    event = ProjectQuoteEvent.objects.get(quote_id=row["quote_id"], action="APPROVE")
    assert event.after["signing_file_id"] == data["signing_file_id"]
