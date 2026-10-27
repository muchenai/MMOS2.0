from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.utils import timezone
from tests.test_quotations import create, review, setup_quote
from tests.test_staged_acceptance import action, setup_batch

from modules.annotation.models import ProjectStatusHistory
from modules.annotation.services import project_settlement_summary, projects

pytestmark = pytest.mark.django_db
ROOT = "/api/v1/annotation-projects"


@pytest.fixture(autouse=True)
def settings_override(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def delivery(client, project, command, **extra):
    project.refresh_from_db()
    return client.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {"version": project.version, "action": command, "reason": "测试业务证据", **extra},
        content_type="application/json",
    )


@pytest.mark.parametrize(
    ("status", "pm_actions", "pmo_actions"),
    [("ACCEPTING", ["REOPEN"], ["REOPEN", "SETTLE"]), ("SETTLING", [], ["CLOSE"])],
)
def test_legacy_lifecycle_projection_requires_manager_for_settle_and_close(
    status, pm_actions, pmo_actions
):
    pmo, pm, project, _, _ = setup_batch()
    project.status = status
    project.save(update_fields=["status"])
    for client, expected in [(pm, pm_actions), (pmo, pmo_actions)]:
        response = client.get(f"{ROOT}/projects/{project.pk}")
        assert response.status_code == 200, response.content
        assert response.json()["lifecycle_actions"] == expected


def approve(pmo, pm, row):
    row = action(pm, row, "submit").json()
    row = action(pmo, row, "review", approve=True).json()
    response = action(
        pmo,
        row,
        "confirm",
        accepted=True,
        evidence_url="https://example.com/acceptance",
        confirmed_on=str(timezone.localdate()),
    )
    assert response.status_code == 200, response.content
    return response.json()


def invoice(client, project, row):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG

    uploaded = client.post(
        "/api/v1/integrations/files",
        {
            "project_id": project.pk,
            "purpose": "INVOICE",
            "file": SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
        },
    )
    assert uploaded.status_code == 200, uploaded.content
    response = client.post(
        f"{ROOT}/settlement/invoices",
        {
            "project_id": project.pk,
            "invoice_no": "INV-DELIVERY",
            "issued_on": str(timezone.localdate() - timedelta(days=1)),
            "amount": "1000.00",
            "invoice_file_id": uploaded.json()["file_id"],
            "evidence_url": "https://example.com/invoice",
            "idempotency_key": "invoice-delivery",
            "allocations": [
                {
                    "batch_id": row["acceptance_id"],
                    "amount": "1000.00",
                    "due_date": str(timezone.localdate() - timedelta(days=1)),
                }
            ],
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def test_final_delivery_requires_full_scope_customer_acceptance_finance_and_archive():
    pmo, pm, project, row, data = setup_batch()
    updated = pm.patch(
        f"{ROOT}/acceptances/{row['acceptance_id']}",
        {
            k: v
            for k, v in (data | {"is_final": True, "version": row["version"]}).items()
            if k != "project_id"
        },
        content_type="application/json",
    )
    assert updated.status_code == 200, updated.content
    row = action(pm, updated.json(), "submit").json()
    assert delivery(pm, project, "FINAL_REVIEW").status_code == 422
    assert delivery(pm, project, "FINAL_REVIEW", scope_complete=True).status_code == 200
    project.refresh_from_db()
    assert project.status == "ACCEPTING"
    assert delivery(pm, project, "SETTLE").status_code == 403
    assert delivery(pmo, project, "SETTLE").status_code == 409
    row = action(pmo, row, "review", approve=True).json()
    row = action(
        pmo,
        row,
        "confirm",
        accepted=True,
        evidence_url="https://example.com/acceptance",
        confirmed_on=str(timezone.localdate()),
    ).json()
    assert delivery(pmo, project, "SETTLE").status_code == 200
    assert (
        delivery(pmo, project, "CLOSE", archive_url="https://example.com/archive").status_code
        == 409
    )
    bill = invoice(pmo, project, row)
    assert (
        delivery(pmo, project, "CLOSE", archive_url="https://example.com/archive").status_code
        == 409
    )
    receipt = pmo.post(
        f"{ROOT}/settlement/receipts",
        {
            "project_id": project.pk,
            "received_on": str(timezone.localdate()),
            "amount": "1000.00",
            "reference": "BANK-DELIVERY",
            "evidence_url": "https://example.com/bank",
            "idempotency_key": "receipt-delivery",
            "allocations": [
                {"receivable_id": bill["allocations"][0]["receivable_id"], "amount": "1000.00"}
            ],
        },
        content_type="application/json",
    )
    assert receipt.status_code == 200, receipt.content
    assert delivery(pmo, project, "CLOSE").status_code == 422
    closed = delivery(pmo, project, "CLOSE", archive_url="https://example.com/archive")
    assert closed.status_code == 200, closed.content
    assert closed.json()["project_status"] == "CLOSED"
    # LEGACY retains main's summary response; GRANULAR has its separate minimal contract.
    assert closed.json()["outstanding_amount"] == "0.00"
    summary = pmo.get(f"{ROOT}/projects/{project.pk}/settlement-summary")
    assert summary.status_code == 200, summary.content
    assert summary.json()["outstanding_amount"] == "0.00"
    assert (
        delivery(pmo, project, "CLOSE", archive_url="https://example.com/archive").status_code
        == 409
    )
    assert ProjectStatusHistory.objects.filter(project=project, to_status="CLOSED").count() == 1


def test_stage_acceptance_and_finance_filters_do_not_change_overall_status_or_leak_amounts():
    pmo, pm, project, row, _ = setup_batch()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    pending = action(pm, row, "submit").json()
    summary = project_settlement_summary(actor, project.pk)
    assert summary["project_status"] == "OPERATING"
    assert "第1期待内部审核" in summary["acceptance_summary"]
    assert summary["accepted_amount"] == 0
    approved = action(pmo, pending, "review", approve=True).json()
    accepted = action(
        pmo,
        approved,
        "confirm",
        accepted=True,
        evidence_url="https://example.com/acceptance",
        confirmed_on=str(timezone.localdate()),
    )
    assert accepted.status_code == 200, accepted.content
    project.customer.payment_terms_days = 0
    project.customer.save(update_fields=["payment_terms_days"])
    bill = invoice(pmo, project, row)
    summary = project_settlement_summary(actor, project.pk)
    assert summary["project_status"] == "OPERATING"
    assert summary["accepted_amount"] == 1000
    assert summary["invoiced_amount"] == 1000
    assert summary["overdue_amount"] == 1000
    assert summary["invoice_status"] == "INVOICED"
    assert (
        projects(
            actor,
            invoice_status="INVOICED",
            receipt_status="UNPAID",
            overdue_only=True,
        )["count"]
        == 1
    )
    pm_actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    hidden = project_settlement_summary(pm_actor, project.pk)
    assert hidden["invoiced_amount"] is None
    assert hidden["batches"][0]["invoiced_amount"] is None
    assert hidden["invoice_status"] == "HIDDEN"
    assert projects(pm_actor, overdue_only=True)["count"] == 0
    pm_actor.user_permissions.add(
        Permission.objects.get(codename="view_settlement", content_type__app_label="annotation")
    )
    visible = project_settlement_summary(pm_actor, project.pk)
    assert visible["invoiced_amount"] == 1000
    assert visible["batches"][0]["invoiced_amount"] == 1000
    assert pending["submission_number"] == 1
    assert bill["allocations"][0]["batch_id"] == row["acceptance_id"]


def test_quotation_confirmation_needs_pmo_evidence_and_versions():
    pmo, pm, project, _, _ = setup_batch()
    project.status = "QUOTING"
    project.save(update_fields=["status"])
    assert delivery(pm, project, "ESTABLISH").status_code == 403
    assert delivery(pmo, project, "ESTABLISH").status_code == 422
    response = delivery(
        pmo,
        project,
        "ESTABLISH",
        internal_approval_url="https://example.com/internal",
        customer_confirmation_url="https://example.com/customer",
    )
    assert response.status_code == 200, response.content
    stale = pmo.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {"version": project.version, "action": "START", "reason": "旧版本"},
        content_type="application/json",
    )
    assert stale.status_code == 409
    assert delivery(pm, project, "START").status_code == 200
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_no_automatic_completion_of_all_current_batches_without_final_marker():
    pmo, pm, project, row, _ = setup_batch()
    approve(pmo, pm, row)
    assert delivery(pm, project, "FINAL_REVIEW", scope_complete=True).status_code == 409
    project.refresh_from_db()
    assert project.status == "OPERATING"


def test_v2_plan_can_change_before_start_without_changing_approved_quote():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, {**payload, "project_plan": "初始计划"})
    assert review(pmo, row).status_code == 200
    project.refresh_from_db()
    assert project.status == "ESTABLISHED"
    changed = delivery(pm, project, "UPDATE_PLAN", project_plan="调整后的执行计划")
    assert changed.status_code == 200, changed.content
    assert changed.json()["execution_plan"] == "调整后的执行计划"
    # A PM without finance permission must not receive financial statuses.
    assert changed.json()["invoice_status"] == "HIDDEN"
    assert changed.json()["receipt_status"] == "HIDDEN"
    project.refresh_from_db()
    assert project.execution_plan == "调整后的执行计划"
    from modules.annotation.models import ProjectQuote

    assert ProjectQuote.objects.get(pk=row["quote_id"]).project_plan == "初始计划"
    assert delivery(pm, project, "START").status_code == 200
    assert delivery(pm, project, "UPDATE_PLAN", project_plan="迟到计划").status_code == 409


def test_v2_pause_resume_without_reason_preserve_history_and_version():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    assert review(pmo, row).status_code == 200
    project.refresh_from_db()
    assert project.status == "OPERATING"
    paused = pm.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {"version": project.version, "action": "PAUSE"},
        content_type="application/json",
    )
    assert paused.status_code == 200, paused.content
    assert paused.json()["project_status"] == "PAUSED"
    stale = pm.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {"version": project.version, "action": "RESUME", "reason": "继续"},
        content_type="application/json",
    )
    assert stale.status_code == 409
    assert delivery(pm, project, "PAUSE", reason="重复").status_code == 409
    resumed = delivery(pm, project, "RESUME", reason="")
    assert resumed.status_code == 200, resumed.content
    assert resumed.json()["project_status"] == "OPERATING"
    assert list(project.status_history.order_by("pk").values_list("reason", flat=True))[-2:] == [
        "项目暂停",
        "项目恢复",
    ]
    assert list(project.status_history.order_by("pk").values_list("to_status", flat=True))[-2:] == [
        "PAUSED",
        "OPERATING",
    ]
