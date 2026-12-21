from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.utils import timezone
from ninja.errors import HttpError
from tests.legacy_cash_helpers import seed_receipt
from tests.legacy_invoice_helpers import seed_invoice
from tests.test_project_trials import _approved_trial

from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceNumberSequence,
    Project,
)
from modules.annotation.services import billing_requests, complete_zero_request
from modules.annotation.use_cases.settlements import (
    settlement_create_invoice,
    settlement_reverse_invoice,
)
from modules.approval.models import ApprovalTask
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/acceptances"


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def post(client, path, data):
    return client.post(path, data, content_type="application/json")


def setup_v2(*, amount="100.00", final=False):
    pmo, pm, project, _ = _approved_trial(commercial_workflow_version=2)
    from tests.finance_test_helpers import attach_company

    attach_company(project)
    project.status = "OPERATING"
    project.save(update_fields=["status"])
    file = FileObject.objects.create(
        project=project,
        uploader_id=pm.session["_auth_user_id"],
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/acceptance.png",
        original_name="acceptance.png",
        content_type="image/png",
        size=1,
        checksum="0" * 64,
    )
    payload = {
        "project_id": project.pk,
        "title": "第一期",
        "delivery_scope": "样本交付",
        "amount": amount,
        "is_final": final,
        "period_start": "2026-10-01",
        "period_end": "2026-10-08",
        "quantity_description": "100",
        "tax_basis": "EXCLUSIVE",
        "evidence_file_id": file.pk,
    }
    result = post(pm, BASE, {**payload, "idempotency_key": "setup-v2"})
    assert result.status_code == 200, result.content
    return pmo, pm, project, result.json(), payload


def action(client, row, name, **fields):
    return post(
        client, f"{BASE}/{row['acceptance_id']}/{name}", {"version": row["version"], **fields}
    )


def invoice_file(actor, project, settings, tmp_path):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    from modules.integration import services as file_services

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    return file_services.upload_file(
        actor,
        project.pk,
        "INVOICE",
        SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
    ).pk


def test_legacy_acceptance_and_project_status_require_finance_authorization():
    from tests.test_project_review import _actor

    finance, pm, project, row, _ = setup_v2()
    pmo = _actor(
        "STATUS-PMO",
        permissions=(
            "annotation.view_project",
            "annotation.change_project",
            "annotation.manage_all_projects",
        ),
    )
    acceptance_id = row["acceptance_id"]
    for client in (pm, pmo):
        detail = client.get(f"{BASE}/{acceptance_id}")
        assert detail.status_code == 200, detail.content
        assert detail.json()["invoice_status"] == "HIDDEN"
        assert detail.json()["receipt_status"] == "HIDDEN"
        assert detail.json()["billing_request_status"] is None
        listing = client.get(BASE, {"project_id": project.pk})
        assert listing.status_code == 200, listing.content
        assert listing.json()["items"][0]["invoice_status"] == "HIDDEN"
        assert listing.json()["items"][0]["receipt_status"] == "HIDDEN"
        project_detail = client.get(f"/api/v1/annotation-projects/projects/{project.pk}")
        assert project_detail.status_code == 200, project_detail.content
        assert project_detail.json()["invoice_status"] == "HIDDEN"
        assert project_detail.json()["receipt_status"] == "HIDDEN"

    detail = finance.get(f"{BASE}/{acceptance_id}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["invoice_status"] == "NOT_APPLICABLE"
    assert detail.json()["receipt_status"] == "NOT_APPLICABLE"
    project_detail = finance.get(f"/api/v1/annotation-projects/projects/{project.pk}")
    assert project_detail.status_code == 200, project_detail.content
    assert project_detail.json()["invoice_status"] == "NOT_APPLICABLE"
    assert project_detail.json()["receipt_status"] == "NOT_APPLICABLE"


@pytest.mark.parametrize("workflow_version", [1, 2])
def test_acceptance_project_options_match_create_status_and_keep_history(workflow_version):
    _, pm, project, _, _ = setup_v2()
    project.commercial_workflow_version = workflow_version
    project.save(update_fields=["commercial_workflow_version"])
    payload = {
        "project_id": project.pk,
        "title": "状态校验",
        "idempotency_key": "status-test",
        "delivery_scope": "交付",
        "amount": "1",
        "is_final": False,
    }
    for status in [
        "OPERATING",
        "PAUSED",
        "ENDED",
        "CLOSED",
        "DELIVERY_COMPLETED",
        "VOIDED",
        "CANCELLED",
        "TRIAL",
        "WAITING_QUOTE",
        "QUOTING",
        "ESTABLISHED",
        "ACCEPTING",
        "SETTLING",
    ]:
        Project.objects.filter(pk=project.pk).update(status=status)
        allowed = status in {"OPERATING", "PAUSED"}
        options = pm.get(BASE + "/project-options", {"search": project.project_code})
        assert options.status_code == 200, options.content
        assert options.json()["count"] == int(allowed)
        assert [item["id"] for item in options.json()["items"]] == ([project.pk] if allowed else [])
        if not allowed:
            before = AcceptanceBatch.objects.count()
            assert post(pm, BASE, payload).status_code == 409
            assert AcceptanceBatch.objects.count() == before
    # Ended projects stay available for historical acceptance queries.
    assert pm.get(BASE, {"project_id": project.pk}).json()["count"] == 1


def test_acceptance_options_require_edit_access_and_support_paging():
    from django.test import Client
    from tests.test_project_review import _actor

    _, pm, project, _, _ = setup_v2()
    url = BASE + "/project-options"
    assert Client().get(url).status_code == 401
    reader = _actor("ACCEPTANCE-READER", permissions=("annotation.view_project",))
    assert reader.get(url).status_code == 403
    outsider = _actor(
        "ACCEPTANCE-OTHER", permissions=("annotation.view_project", "annotation.change_project")
    )
    assert outsider.get(url).json()["items"] == []
    assert pm.get(url, {"search": "not-a-project"}).json()["count"] == 0
    assert pm.get(url, {"offset": 1, "limit": 1}).json() == {"count": 1, "items": []}
    assert pm.get(url, {"search": project.project_code}).json()["items"] == [
        {"id": project.pk, "label": f"{project.project_code} · {project.project_name}"}
    ]


def test_compact_form_generates_title_and_preserves_hidden_history():
    _, pm, project, original, payload = setup_v2(amount="0")
    compact = {k: v for k, v in payload.items() if k not in {"title", "delivery_scope"}}
    response = post(pm, BASE, {**compact, "idempotency_key": "compact-create"})
    assert response.status_code == 200, response.content
    created = response.json()
    assert created["title"] == "第 2 批验收"
    assert created["delivery_scope"] == ""
    replayed = post(pm, BASE, {**compact, "idempotency_key": "compact-create"})
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["acceptance_id"] == created["acceptance_id"]
    assert AcceptanceBatch.objects.filter(project=project).count() == 2
    assert action(pm, created, "submit").status_code == 200

    old = AcceptanceBatch.objects.get(pk=original["acceptance_id"])
    old.material_url = "https://example.com/historical-delivery"
    old.save(update_fields=["material_url"])
    compact.pop("project_id")
    result = pm.patch(
        f"{BASE}/{old.pk}",
        {**compact, "version": original["version"], "remarks": "新表单更新"},
        content_type="application/json",
    )
    assert result.status_code == 200, result.content
    old.refresh_from_db()
    assert old.title == "第一期"
    assert old.delivery_scope == "样本交付"
    assert old.material_url == "https://example.com/historical-delivery"
    assert old.remarks == "新表单更新"

    project.commercial_workflow_version = 1
    project.save(update_fields=["commercial_workflow_version"])
    assert post(pm, BASE, {**compact, "project_id": project.pk, "amount": "1"}).status_code == 422


def test_v2_number_stable_after_return_and_handoff_snapshot():
    pmo, pm, project, row, _ = setup_v2()
    first = action(pm, row, "submit")
    assert first.status_code == 200, first.content
    submitted = first.json()
    assert submitted["acceptance_no"].startswith(timezone.localdate().strftime("%y%m"))
    assert len(submitted["acceptance_no"]) == 10
    assert action(pm, submitted, "review", approve=True).status_code == 403
    returned = action(pmo, submitted, "review", approve=False, reason="周期需确认")
    assert returned.status_code == 200, returned.content
    resubmitted = action(pm, returned.json(), "submit")
    assert resubmitted.status_code == 200, resubmitted.content
    assert resubmitted.json()["acceptance_no"] == submitted["acceptance_no"]
    approved = action(pmo, resubmitted.json(), "review", approve=True, period_end="2026-10-07")
    assert approved.status_code == 200, approved.content
    accepted = approved.json()
    assert accepted["status"] == "ACCEPTED"
    assert accepted["period_end"] == "2026-10-07"
    request = AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"])
    assert request.amount == Decimal("100.00")
    assert request.period_end.isoformat() == "2026-10-07"
    assert request.status == "PENDING"
    assert pm.get("/api/v1/annotation-projects/billing-requests").status_code == 403
    listed = pmo.get("/api/v1/annotation-projects/billing-requests")
    assert listed.status_code == 200, listed.content
    assert listed.json()["items"][0]["acceptance_no"] == accepted["acceptance_no"]
    assert (
        AcceptanceNumberSequence.objects.get(month_key=timezone.localdate().strftime("%Y%m")).value
        == 1
    )
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_v2_zero_amount_waits_for_pmo_and_retired_zero_endpoint_cannot_complete():
    pmo, pm, _, row, _ = setup_v2(amount="0.00")
    submitted = action(pm, row, "submit").json()
    accepted = action(pmo, submitted, "review", approve=True)
    assert accepted.status_code == 200, accepted.content
    request = AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"])
    response = post(
        pmo,
        f"/api/v1/annotation-projects/billing-requests/{request.pk}/complete-zero",
        {"reason": "Requires PMO application"},
    )
    assert response.status_code == 409, response.content
    request.refresh_from_db()
    assert request.status == "PENDING"
    from modules.annotation.models import ProjectWorkItem
    from modules.annotation.models.settlement import SettlementInvoice

    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()
    assert not SettlementInvoice.objects.exists()


def test_billing_readonly_finance_can_read_historical_zero_request_but_old_write_is_retired():
    pmo, pm, project, row, _ = setup_v2(amount="0.00")
    submitted = action(pm, row, "submit").json()
    assert action(pmo, submitted, "review", approve=True).status_code == 200
    request = AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"])
    viewer = get_user_model().objects.create_user(username="billing-readonly", password="test")
    for code in ("view_project", "manage_all_projects", "view_settlement"):
        viewer.user_permissions.add(
            Permission.objects.get(codename=code, content_type__app_label="annotation")
        )
    assert billing_requests(viewer, project_id=project.pk)["count"] == 1
    with pytest.raises(HttpError) as caught:
        complete_zero_request(viewer, request.pk, {"reason": "Requires PMO application"})
    assert caught.value.status_code == 409
    request.refresh_from_db()
    assert request.status == "PENDING"


def test_v2_withdraw_reuses_number_and_rejects_cross_project_file():
    _, pm, project, row, payload = setup_v2()
    submitted = action(pm, row, "submit").json()
    withdrawn = action(pm, submitted, "withdraw")
    assert withdrawn.status_code == 200, withdrawn.content
    assert withdrawn.json()["status"] == "WITHDRAWN"
    foreign_project = Project.objects.get(pk=project.pk)
    foreign_project.pk = None
    foreign_project.project_code = "FOREIGN-ACCEPTANCE-TEST"
    foreign_project.project_name = "跨项目验收附件测试项目"
    foreign_project.save()
    foreign_file = FileObject.objects.create(
        project=foreign_project,
        uploader_id=pm.session["_auth_user_id"],
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/foreign.png",
        original_name="foreign.png",
        content_type="image/png",
        size=1,
        checksum="1" * 64,
    ).pk
    changed = pm.patch(
        f"{BASE}/{row['acceptance_id']}",
        {
            **{key: value for key, value in payload.items() if key != "project_id"},
            "version": withdrawn.json()["version"],
            "evidence_file_id": foreign_file,
        },
        content_type="application/json",
    )
    assert changed.status_code == 422
    resubmitted = action(pm, withdrawn.json(), "submit")
    assert resubmitted.status_code == 200, resubmitted.content
    assert resubmitted.json()["acceptance_no"] == submitted["acceptance_no"]


def test_historical_v2_invoice_request_reopens_on_reversal(settings, tmp_path):
    from modules.annotation.models.settlement import (
        ReceiptAllocation,
        SettlementInvoice,
        SettlementReceipt,
    )

    pmo, pm, project, row, _ = setup_v2()
    submitted = action(pm, row, "submit").json()
    accepted = action(pmo, submitted, "review", approve=True)
    assert accepted.status_code == 200, accepted.content
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    file_id = invoice_file(actor, project, settings, tmp_path)
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    request = AcceptanceBillingRequest.objects.get(batch=batch)

    def invoice(number, amount):
        return seed_invoice(
            actor,
            {
                "project_id": project.pk,
                "invoice_no": number,
                "issued_on": timezone.localdate(),
                "amount": amount,
                "invoice_file_id": file_id,
                "evidence_url": "https://example.com/invoice",
                "idempotency_key": number,
                "allocations": [
                    {"batch_id": batch.pk, "amount": amount, "due_date": timezone.localdate()}
                ],
            },
        )

    request.refresh_from_db()
    assert request.status == "PENDING"
    first = invoice("INV-V2-1", "100.00")
    request.refresh_from_db()
    assert request.status == "COMPLETED"
    assert SettlementInvoice.objects.count() == 1
    assert not SettlementReceipt.objects.exists()
    assert not ReceiptAllocation.objects.exists()
    settlement_reverse_invoice(
        actor,
        first["id"],
        {"version": 1, "reason": "更正", "evidence_url": "https://example.com/reversal"},
    )
    request.refresh_from_db()
    assert request.status == "PENDING"
    invoice("INV-V2-2", "100.00")
    request.refresh_from_db()
    assert request.status == "COMPLETED"
    assert SettlementInvoice.objects.filter(status="ISSUED").count() == 1


def test_final_v2_can_complete_with_existing_phase_still_pending():
    pmo, pm, project, phase, _ = setup_v2()
    final_payload = {
        "idempotency_key": "final-create",
        "project_id": project.pk,
        "title": "最终验收",
        "delivery_scope": "最终交付",
        "amount": "0.00",
        "is_final": True,
        "period_start": "2026-10-01",
        "period_end": "2026-10-08",
        "quantity_description": "100",
        "tax_basis": "EXCLUSIVE",
        "evidence_file_id": AcceptanceBatch.objects.get(pk=phase["acceptance_id"]).evidence_file_id,
    }
    final_response = post(pm, BASE, final_payload)
    assert final_response.status_code == 200, final_response.content
    phase_submitted = action(pm, phase, "submit")
    assert phase_submitted.status_code == 200
    submitted = action(pm, final_response.json(), "submit").json()
    approved = action(pmo, submitted, "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["status"] == "ACCEPTED"
    project.refresh_from_db()
    assert project.status == "CLOSED"
    assert project.ended_on == timezone.localdate()
    replayed = post(pm, BASE, final_payload)
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["acceptance_id"] == final_response.json()["acceptance_id"]
    assert post(pm, BASE, {**final_payload, "idempotency_key": "another-final"}).status_code == 409
    phase_accepted = action(pmo, phase_submitted.json(), "review", approve=True)
    assert phase_accepted.status_code == 200, phase_accepted.content
    project.refresh_from_db()
    assert project.status == "CLOSED"


def test_paused_v2_project_exposes_acceptance_creation_and_source():
    _, pm, project, row, _ = setup_v2()
    project.status = "PAUSED"
    project.save(update_fields=["status"])
    summary = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/settlement-summary")
    assert summary.status_code == 200, summary.content
    assert summary.json()["can_create_acceptance"] is True
    assert summary.json()["acceptance_source"]["project_code"] == project.project_code
    detail = pm.get(f"{BASE}/{row['acceptance_id']}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["source"]["customer_name"] == project.customer.customer_name


def test_acceptance_todo_approval_saves_snapshot_without_legacy_handoff():
    from modules.annotation.models import ProjectWorkItem

    pmo, pm, project, row, _ = setup_v2()
    submitted = action(pm, row, "submit").json()
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_ACCEPTANCE")
    pending = pmo.get("/api/v1/approvals/todos")
    assert pending.status_code == 200, pending.content
    assert any(item["acceptance_id"] == row["acceptance_id"] for item in pending.json()["items"])
    with patch(
        "modules.annotation.use_cases.acceptance_billing.handoff_batch",
        side_effect=AssertionError("retired handoff invoked"),
    ):
        reviewed = post(
            pmo,
            f"/api/v1/approvals/todos/{task.pk}/review",
            {"version": submitted["version"], "decision": "APPROVE"},
        )
    assert reviewed.status_code == 200, reviewed.content
    assert reviewed.json()["status"] == "ACCEPTED"
    assert reviewed.json()["billing_error_code"] == ""
    assert AcceptanceBillingRequest.objects.count() == 1
    project.project_name = "Later edited project name"
    project.save(update_fields=["project_name"])
    assert AcceptanceBillingRequest.objects.get().project_name != project.project_name
    assert ApprovalTask.objects.get(pk=task.pk).status == "APPROVE"
    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()


def test_v2_status_projection_shows_paid_without_exposing_amounts_to_pm(settings, tmp_path):
    pmo, pm, project, row, _ = setup_v2()
    submitted = action(pm, row, "submit").json()
    assert action(pmo, submitted, "review", approve=True).status_code == 200
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    invoice = seed_invoice(
        actor,
        {
            "project_id": project.pk,
            "invoice_no": "INV-V2-PAID",
            "issued_on": timezone.localdate(),
            "amount": "100.00",
            "invoice_file_id": invoice_file(actor, project, settings, tmp_path),
            "evidence_url": "https://example.com/invoice",
            "idempotency_key": "paid-invoice",
            "allocations": [
                {
                    "batch_id": row["acceptance_id"],
                    "amount": "100.00",
                    "due_date": timezone.localdate(),
                }
            ],
        },
    )
    receivable_id = invoice["allocations"][0]["receivable_id"]
    seed_receipt(
        actor,
        {
            "project_id": project.pk,
            "received_on": timezone.localdate(),
            "amount": "40.00",
            "reference": "BANK-V2-1",
            "evidence_url": "https://example.com/bank",
            "idempotency_key": "paid-receipt-1",
            "allocations": [{"receivable_id": receivable_id, "amount": "40.00"}],
        },
    )

    def projection(expected, paid):
        detail = pm.get(f"{BASE}/{row['acceptance_id']}").json()
        listing = pm.get(BASE, {"project_id": project.pk}).json()["items"][0]
        summary = pm.get(
            f"/api/v1/annotation-projects/projects/{project.pk}/settlement-summary"
        ).json()
        project_detail = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}").json()
        for item in (detail, listing, summary["batches"][0]):
            assert item["invoice_status"] == "HIDDEN"
            assert item["receipt_status"] == "HIDDEN"
        assert summary["receipt_status"] == "HIDDEN"
        assert project_detail["receipt_status"] == "HIDDEN"
        assert project_detail["can_view_finance"] is False
        assert summary["invoiced_amount"] is None
        assert summary["received_amount"] is None
        assert summary["batches"][0]["invoiced_amount"] is None
        assert summary["batches"][0]["received_amount"] is None

        finance_detail = pmo.get(f"{BASE}/{row['acceptance_id']}").json()
        finance_listing = pmo.get(BASE, {"project_id": project.pk}).json()["items"][0]
        finance_summary = pmo.get(
            f"/api/v1/annotation-projects/projects/{project.pk}/settlement-summary"
        ).json()
        finance_project = pmo.get(f"/api/v1/annotation-projects/projects/{project.pk}").json()
        for item in (finance_detail, finance_listing, finance_summary["batches"][0]):
            assert item["invoice_status"] == "COMPLETED"
            assert item["receipt_status"] == expected
        assert finance_summary["receipt_status"] == expected
        assert finance_project["receipt_status"] == expected
        assert Decimal(str(finance_summary["received_amount"])) == Decimal(paid)
        assert Decimal(str(finance_summary["batches"][0]["received_amount"])) == Decimal(paid)

    projection("PARTIAL", "40.00")
    seed_receipt(
        actor,
        {
            "project_id": project.pk,
            "received_on": timezone.localdate(),
            "amount": "60.00",
            "reference": "BANK-V2-2",
            "evidence_url": "https://example.com/bank",
            "idempotency_key": "paid-receipt-2",
            "allocations": [{"receivable_id": receivable_id, "amount": "60.00"}],
        },
    )
    projection("PAID", "100.00")


def test_v2_submission_requires_quantity_and_image_evidence():
    _, pm, project, row, payload = setup_v2()
    missing = pm.patch(
        f"{BASE}/{row['acceptance_id']}",
        {
            **{key: value for key, value in payload.items() if key != "project_id"},
            "version": row["version"],
            "quantity_description": "   ",
        },
        content_type="application/json",
    )
    assert missing.status_code == 200, missing.content
    assert action(pm, missing.json(), "submit").status_code == 422
    non_image = FileObject.objects.create(
        project=project,
        uploader_id=pm.session["_auth_user_id"],
        purpose="EVIDENCE",
        status="READY",
        storage_key="test/not-image.pdf",
        original_name="not-image.pdf",
        content_type="application/pdf",
        size=1,
        checksum="2" * 64,
    )
    assert (
        post(
            pm,
            BASE,
            {**payload, "evidence_file_id": non_image.pk, "idempotency_key": "non-image"},
        ).status_code
        == 422
    )


def test_v2_preinvoice_before_acceptance_is_rejected(settings, tmp_path):
    from modules.annotation.models.settlement import SettlementInvoice, SettlementReceipt

    pmo, pm, project, row, _ = setup_v2()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    with pytest.raises(HttpError) as error:
        settlement_create_invoice(
            actor,
            {
                "project_id": project.pk,
                "invoice_no": "INV-V2-PRE",
                "issued_on": timezone.localdate(),
                "amount": "100.00",
                "invoice_file_id": invoice_file(actor, project, settings, tmp_path),
                "idempotency_key": "preinvoice-1",
                "allocations": [{"batch_id": row["acceptance_id"], "amount": "100.00"}],
            },
        )
    assert error.value.status_code == 409
    assert not SettlementInvoice.objects.exists()
    assert not SettlementReceipt.objects.exists()
    assert AcceptanceBillingRequest.objects.count() == 0
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200, submitted.content
    accepted = action(pmo, submitted.json(), "review", approve=True)
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["status"] == "ACCEPTED"
    assert accepted.json()["billing_request_status"] == "PENDING"
    request = AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"])
    assert request.status == "PENDING"
    assert request.amount == Decimal("100.00")


@pytest.mark.parametrize(
    "quantity", ["-1", "0", "0.00", "-0.1", "100条", "一千", "NaN", "Infinity", "1e3"]
)
def test_v2_rejects_nonpositive_or_nonnumeric_quantity_on_create_and_edit(quantity):
    _, pm, project, row, payload = setup_v2()
    count = AcceptanceBatch.objects.count()
    created = post(
        pm, BASE, {**payload, "quantity_description": quantity, "idempotency_key": "bad-quantity"}
    )
    assert created.status_code == 422, created.content
    assert created.json()["detail"] == "验收数据量必须是大于 0 的数字"
    assert AcceptanceBatch.objects.count() == count
    updated = pm.patch(
        f"{BASE}/{row['acceptance_id']}",
        {
            **{k: v for k, v in payload.items() if k != "project_id"},
            "version": row["version"],
            "quantity_description": quantity,
        },
        content_type="application/json",
    )
    assert updated.status_code == 422, updated.content
    saved = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    assert saved.quantity_description == "100"
    assert saved.version == row["version"]


@pytest.mark.parametrize("quantity", ["-10", "0", "100 条"])
def test_v2_legacy_invalid_quantity_cannot_be_submitted_without_correction(quantity):
    _, pm, _, row, _ = setup_v2()
    AcceptanceBatch.objects.filter(pk=row["acceptance_id"]).update(quantity_description=quantity)
    tasks = ApprovalTask.objects.count()
    response = action(pm, row, "submit")
    assert response.status_code == 422
    saved = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    assert saved.status == "DRAFT"
    assert saved.quantity_description == quantity
    assert saved.version == row["version"]
    assert ApprovalTask.objects.count() == tasks


@pytest.mark.parametrize("quantity", ["0.5", ".5", "0.00000000000001", "2000.50"])
def test_v2_accepts_positive_decimal_quantity(quantity):
    _, pm, _, row, payload = setup_v2()
    result = pm.patch(
        f"{BASE}/{row['acceptance_id']}",
        {
            **{k: v for k, v in payload.items() if k != "project_id"},
            "version": row["version"],
            "quantity_description": quantity,
        },
        content_type="application/json",
    )
    assert result.status_code == 200, result.content
    assert result.json()["quantity_description"] == quantity
    assert action(pm, result.json(), "submit").status_code == 200


def test_acceptance_creation_same_tax_same_identity():
    _, pm, _, _, payload = setup_v2()
    intent = dict(payload, idempotency_key="tax-retry", tax_basis="INCLUSIVE", tax_amount="6")
    first = post(pm, BASE, intent)
    assert first.status_code == 200
    exact = post(pm, BASE, intent)
    assert (
        exact.status_code == 200 and exact.json()["acceptance_id"] == first.json()["acceptance_id"]
    )
    difference = post(pm, BASE, dict(intent, tax_amount="6.01"))
    assert difference.status_code == 409
    same = post(pm, BASE, dict(intent, tax_amount="6.00"))
    assert (
        same.status_code == 200 and same.json()["acceptance_id"] == first.json()["acceptance_id"]
    ), (same.status_code, same.json().get("detail"))


def test_tax_correction_same_tax_same_identity():
    pmo, pm, _, draft, _ = setup_v2()
    submitted = action(pm, draft, "submit").json()
    accepted = action(pmo, submitted, "review", approve=True).json()
    correction = dict(
        tax_basis="INCLUSIVE", tax_amount="6", reason="confirmed", idempotency_key="tax-replay"
    )
    first = action(pmo, accepted, "tax-corrections", **correction)
    assert first.status_code == 200
    assert action(pmo, accepted, "tax-corrections", **correction).status_code == 200
    assert (
        action(pmo, accepted, "tax-corrections", **dict(correction, tax_amount="6.01")).status_code
        == 409
    )
    result = action(pmo, accepted, "tax-corrections", **dict(correction, tax_amount="6.00"))
    assert result.status_code == 200 and result.json()["version"] == first.json()["version"], (
        result.status_code,
        result.json().get("detail"),
    )


def test_requires_effective_price_on_both_creating_and_submitting():
    _, pm, project, row, body = setup_v2()
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.requires_trial = False
    project.save(update_fields=["quotation_timing", "requires_trial"])
    for response in (
        post(pm, BASE, {**body, "idempotency_key": "second-batch"}),
        action(pm, row, "submit"),
    ):
        assert response.status_code == 409, response.content
        assert "QUOTATION_REQUIRED_BEFORE_ACCEPTANCE" in response.json()["detail"]
    assert pm.get(f"{BASE}/{row['acceptance_id']}").json()["status"] == "DRAFT"
