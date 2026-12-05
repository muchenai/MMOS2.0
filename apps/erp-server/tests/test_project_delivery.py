from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.utils import timezone
from tests.test_quotations import create, review, setup_quote
from tests.test_staged_acceptance import action, seed_legacy_v1_batch, setup_batch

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
        {
            "version": project.version,
            "action": command,
            "reason": "测试业务证据",
            "idempotency_key": f"delivery-{project.pk}-{command}-{project.version}",
            **extra,
        },
        content_type="application/json",
    )


@pytest.mark.parametrize("status", ["QUOTING", "ESTABLISHED", "ACCEPTING", "SETTLING"])
def test_retired_v1_statuses_expose_no_lifecycle_actions(status):
    pmo, pm, project, _ = seed_legacy_v1_batch()
    project.status = status
    project.save(update_fields=["status"])
    for client in (pm, pmo):
        response = client.get(f"{ROOT}/projects/{project.pk}")
        assert response.status_code == 200, response.content
        assert response.json()["lifecycle_actions"] == []


@pytest.mark.parametrize(
    "command",
    [
        "ESTABLISH",
        "START",
        "FINAL_REVIEW",
        "REOPEN",
        "SETTLE",
        "CLOSE",
        "UPDATE_PLAN",
        "STAGE_DELIVER",
        "FINAL_DELIVER",
    ],
)
def test_retired_v1_delivery_actions_return_422(command):
    pmo, pm, project, _ = seed_legacy_v1_batch()
    assert delivery(pm, project, command).status_code == 422
    assert delivery(pmo, project, command).status_code == 422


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
    from tests.legacy_invoice_helpers import seed_client_invoice

    return seed_client_invoice(
        client,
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
    )


def test_stage_acceptance_and_finance_filters_do_not_change_overall_status_or_leak_amounts():
    pmo, pm, project, row, _ = setup_batch()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    pending = action(pm, row, "submit").json()
    summary = project_settlement_summary(actor, project.pk)
    assert summary["project_status"] == "OPERATING"
    assert summary["accepted_amount"] == 0
    accepted = action(pmo, pending, "review", approve=True)
    assert accepted.status_code == 200, accepted.content
    # Receivable due dates follow the billing company's terms, not the customer row.
    project.company.payment_terms_days = 0
    project.company.save(update_fields=["payment_terms_days"])
    bill = invoice(pmo, project, row)
    summary = project_settlement_summary(actor, project.pk)
    assert summary["project_status"] == "OPERATING"
    assert summary["accepted_amount"] == 1000
    assert summary["invoiced_amount"] == 1000
    assert summary["overdue_amount"] == 1000
    assert summary["invoice_status"] == "COMPLETED"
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


def test_v2_pause_and_resume_preserve_history_version_and_reason_guards():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    assert review(pmo, row).status_code == 200
    project.refresh_from_db()
    assert project.status == "OPERATING"
    blank_pause = pm.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {"version": project.version, "action": "PAUSE", "idempotency_key": "blank-pause"},
        content_type="application/json",
    )
    assert blank_pause.status_code == 422
    paused = pm.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {
            "version": project.version,
            "action": "PAUSE",
            "reason": "等待客户确认",
            "idempotency_key": "pause-1",
        },
        content_type="application/json",
    )
    assert paused.status_code == 200, paused.content
    assert paused.json()["project_status"] == "PAUSED"
    stale = pm.post(
        f"{ROOT}/projects/{project.pk}/delivery-action",
        {
            "version": project.version,
            "action": "RESUME",
            "reason": "继续",
            "idempotency_key": "stale-resume",
        },
        content_type="application/json",
    )
    assert stale.status_code == 409
    assert delivery(pm, project, "PAUSE", reason="重复").status_code == 409
    resumed = delivery(pm, project, "RESUME", reason="")
    assert resumed.status_code == 200, resumed.content
    assert resumed.json()["project_status"] == "OPERATING"
    assert list(project.status_history.order_by("pk").values_list("reason", flat=True))[-2:] == [
        "等待客户确认",
        "项目恢复",
    ]
    assert list(project.status_history.order_by("pk").values_list("to_status", flat=True))[-2:] == [
        "PAUSED",
        "OPERATING",
    ]


def test_flow_revision1_active_project_supports_unified_pause_and_resume():
    _, pm, project, _ = seed_legacy_v1_batch()
    assert project.flow_revision == 1
    assert project.status == "OPERATING"
    detail = pm.get(f"{ROOT}/projects/{project.pk}")
    assert detail.status_code == 200
    assert detail.json()["lifecycle_actions"] == ["PAUSE"]
    paused = delivery(pm, project, "PAUSE", reason="客户暂停")
    assert paused.status_code == 200, paused.content
    assert paused.json()["project_status"] == "PAUSED"
    assert paused.json()["lifecycle_actions"] == ["RESUME"]
    resumed = delivery(pm, project, "RESUME", reason="客户恢复")
    assert resumed.status_code == 200, resumed.content
    assert resumed.json()["project_status"] == "OPERATING"
    assert resumed.json()["lifecycle_actions"] == ["PAUSE"]
