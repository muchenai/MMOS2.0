from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from tests.test_acceptance_v2 import setup_v2
from tests.test_controlled_files import PNG
from tests.test_quotations import post

from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, Project
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
)
from modules.annotation.models.project_flow import ProjectWorkItem
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable

pytestmark = pytest.mark.django_db
URL = "/api/v1/annotation-projects/settlement/invoices/from-group"


@pytest.fixture(autouse=True)
def configure(settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def approved_group(*, second_amount="50.00"):
    """Trusted immutable group fixture; group approval itself is covered in T08."""
    pmo, pm, first, initial, _ = setup_v2()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    first.flow_revision = 7
    first.status = "CLOSED"
    first.save()
    second = Project.objects.create(
        project_name="同客户第二项目",
        project_code="GROUP-SECOND",
        customer=first.customer,
        company=first.company,
        project_type="SUBPROJECT",
        parent=first,
        pm=first.pm,
        flow_revision=7,
        commercial_workflow_version=2,
        status="PAUSED",
        is_legacy=False,
    )
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    batches_snapshot = basic_company_snapshot(first.company)
    batches = [
        AcceptanceBatch.objects.get(pk=initial["acceptance_id"]),
        AcceptanceBatch.objects.create(
            project=second,
            company=first.company,
            company_snapshot=batches_snapshot,
            sequence=1,
            title="第二项目阶段",
            amount=Decimal(second_amount),
            workflow_version=2,
            recorded_by=actor,
            delivery_scope="样本",
        ),
    ]
    at = timezone.now()
    group = AcceptanceApprovalGroup.objects.create(
        customer=first.customer,
        company=first.company,
        company_snapshot=batches_snapshot,
        total_amount=sum((b.amount for b in batches), Decimal(0)),
        approved_by=actor,
        approved_at=at,
        idempotency_key=str(uuid4()),
        request_hash="f" * 64,
    )
    for batch in batches:
        batch.status = "ACCEPTED"
        batch.approved_at = batch.effective_at = at
        batch.approved_by = actor
        batch.acceptance_no = f"G{batch.pk:09d}"
        batch.period_start = date(2026, 10, 1)
        batch.period_end = date(2026, 10, 8)
        batch.save()
        snapshot = dict(
            project_id=batch.project_id,
            customer_id=group.customer_id,
            pm_id=batch.project.pm_id,
            project_code=batch.project.project_code,
            project_name=batch.project.project_name,
            customer_name=group.customer.customer_name,
            pm_name=batch.project.pm.name,
            acceptance_no=batch.acceptance_no,
            amount=str(batch.amount),
            is_final=batch.is_final,
            period_start="2026-10-01",
            period_end="2026-10-08",
            approved_at=at.isoformat(),
            evidence_file_id=batch.evidence_file_id,
        )
        event = AcceptanceEvent.objects.create(
            batch=batch, action="APPROVE", after={"billing_snapshot": snapshot}, recorded_by=actor
        )
        AcceptanceApprovalMember.objects.create(
            group=group, batch=batch, amount=batch.amount, snapshot=snapshot, source_event=event
        )
        AcceptanceBillingRequest.objects.create(
            batch=batch,
            company=first.company,
            company_snapshot=batches_snapshot,
            project=batch.project,
            customer=group.customer,
            pm=batch.project.pm,
            project_code=batch.project.project_code,
            project_name=batch.project.project_name,
            customer_name=group.customer.customer_name,
            customer_full_name=first.company.full_name,
            taxpayer_id=first.company.taxpayer_id,
            invoice_project_name=first.company.invoice_project_name,
            tax_classification_code=first.company.tax_classification_code,
            pm_name=batch.project.pm.name,
            acceptance_no=batch.acceptance_no,
            amount=batch.amount,
            approved_at=at,
            source_event=event,
            created_by=actor,
        )
    work = ProjectWorkItem.objects.create(
        project=first,
        kind="ACCEPTANCE_GROUP_FINANCE",
        audience="FINANCE",
        source_key=f"acceptance-group:{group.pk}:finance",
        title="合并开票",
    )
    AcceptanceGroupHandoff.objects.create(group=group, status="READY", finance_work_item=work)
    uploaded = pmo.post(
        "/api/v1/integrations/files",
        {
            "project_id": first.pk,
            "purpose": "INVOICE",
            "file": SimpleUploadedFile("invoice.png", PNG),
        },
    )
    assert uploaded.status_code == 200, uploaded.content
    body = dict(
        group_id=group.pk,
        invoice_no="GROUP-INV-1",
        issued_on="2026-10-20",
        amount=str(group.total_amount),
        invoice_file_id=uploaded.json()["file_id"],
        evidence_url="https://example.com/invoice",
        idempotency_key="invoice-group",
        allocations=[
            dict(batch_id=b.pk, amount=str(b.amount), due_date="2026-11-20")
            for b in batches
            if b.amount > 0
        ],
    )
    return pmo, pm, first, second, group, batches, body


@pytest.mark.parametrize("change", ["none", "file", "revoke"])
def test_group_invoice_storage_probe_is_outside_business_lock(monkeypatch, change):
    from django.db import connection

    from modules.integration.models import FileObject
    from modules.integration.use_cases import controlled_files

    pmo, _, _, _, _, _, body = approved_group()
    depth = len(connection.atomic_blocks)
    observed = []
    storage = controlled_files.get_file_storage(FileObject.objects.get(pk=body["invoice_file_id"]))
    original = storage.exists

    def exists(key):
        observed.append(len(connection.atomic_blocks))
        if change == "file":
            FileObject.objects.filter(pk=body["invoice_file_id"]).update(checksum="f" * 64)
        if change == "revoke":
            get_user_model().objects.filter(pk=pmo.session["_auth_user_id"]).update(is_active=False)
        return original(key)

    monkeypatch.setattr(controlled_files, "get_file_storage", lambda row: storage)
    monkeypatch.setattr(storage, "exists", exists)
    response = post(pmo, URL, body)
    assert response.status_code == {"none": 200, "file": 409, "revoke": 403}[change], (
        response.content
    )
    assert SettlementInvoice.objects.exists() == (change == "none")
    assert observed == [depth]


def test_group_invoice_replay_does_not_require_new_storage_probe(monkeypatch):
    from modules.integration.use_cases import controlled_files

    pmo, _, _, _, _, _, body = approved_group()
    first = post(pmo, URL, body)
    assert first.status_code == 200, first.content
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *a: pytest.fail("replay probed storage")
    )
    repeated = post(pmo, URL, body)
    assert repeated.status_code == 200, repeated.content
    assert repeated.json()["id"] == first.json()["id"]


def test_one_invoice_multiple_projects_allocates_exactly_once_and_reverses_without_reopening():
    from modules.annotation.use_cases.settlements import settlement_project_totals

    pmo, _, first, second, group, batches, body = approved_group()
    response = post(pmo, URL, body)
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["group_id"] == group.pk and row["project_id"] is None
    assert post(pmo, URL, body).json()["id"] == row["id"]
    assert SettlementInvoice.objects.filter(group=group).count() == 1
    ledger = pmo.get("/api/v1/annotation-projects/settlement/invoices").json()
    assert ledger["count"] == 1 and ledger["items"][0]["amount"] == "150.00"
    assert (
        pmo.get(
            "/api/v1/annotation-projects/settlement/invoices", {"project_id": second.pk}
        ).json()["count"]
        == 1
    )
    assert SettlementReceivable.objects.filter(batch__in=batches).count() == 2
    assert settlement_project_totals(first)["invoiced_amount"] == Decimal("100.00")
    assert settlement_project_totals(second)["invoiced_amount"] == Decimal("50.00")
    assert (
        post(
            pmo, URL, {**body, "invoice_no": "DUPLICATE", "idempotency_key": "another"}
        ).status_code
        == 409
    )
    reverse = post(
        pmo,
        f"/api/v1/annotation-projects/settlement/invoices/{row['id']}/reverse",
        {
            "version": row["version"],
            "reason": "票据更正",
            "evidence_url": "https://example.com/reverse",
        },
    )
    assert reverse.status_code == 200, reverse.content
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == "CLOSED" and second.status == "PAUSED"
    assert settlement_project_totals(first)["invoiced_amount"] == 0
    group.handoff.finance_work_item.refresh_from_db()
    assert group.handoff.finance_work_item.status == "OPEN"


@pytest.mark.parametrize("fault", ["total", "missing", "duplicate", "line_amount"])
def test_group_invoice_rejects_partial_or_wrong_amount_without_writes(fault):
    pmo, _, _, _, group, _, body = approved_group()
    if fault == "total":
        body["amount"] = "100.00"
    elif fault == "missing":
        body["allocations"].pop()
    elif fault == "duplicate":
        body["allocations"].append(body["allocations"][0])
    else:
        body["allocations"][0]["amount"] = "150.00"
    assert post(pmo, URL, body).status_code in {409, 422}
    assert not SettlementInvoice.objects.filter(group=group).exists()


def test_mixed_zero_member_is_linked_without_fake_receivable():
    pmo, _, _, _, group, batches, body = approved_group(second_amount="0.00")
    response = post(pmo, URL, body)
    assert response.status_code == 200, response.content
    assert group.members.count() == 2
    assert SettlementReceivable.objects.filter(batch__in=batches).count() == 1
    assert AcceptanceBillingRequest.objects.get(batch=batches[1]).status == "COMPLETED"


def test_partial_project_scope_hides_whole_invoice_but_keeps_own_receivable():
    from django.contrib.auth.models import Permission

    from modules.hr.models import Person

    pmo, pm, first, second, _, _, body = approved_group()
    row = post(pmo, URL, body).json()
    other = Person.objects.create(employee_no="OTHER-GROUP-PM", name="另一PM")
    Project.objects.filter(pk=second.pk).update(pm=other)
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    for code in ("view_settlement", "manage_settlement"):
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename=code)
        )
    listing = pm.get("/api/v1/annotation-projects/settlement/invoices")
    assert listing.status_code == 200, listing.content
    assert listing.json()["count"] == 0
    # A file attached to the group is subject to the same all-project scope as the invoice.
    download = f"/api/v1/integrations/files/{body['invoice_file_id']}/download"
    assert pm.get(download).status_code in {403, 404}
    from modules.integration.services import download_file

    allowed_actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    allowed_download = download_file(allowed_actor, body["invoice_file_id"])
    assert allowed_download.status_code == 200
    allowed_download.file_to_stream.close()
    assert (
        pm.get("/api/v1/annotation-projects/settlement/invoices", {"project_id": first.pk}).json()[
            "count"
        ]
        == 0
    )
    owned = pm.get("/api/v1/annotation-projects/settlement/receivables").json()
    assert owned["count"] == 1 and owned["items"][0]["amount"] == "100.00"
    denied = post(
        pm,
        f"/api/v1/annotation-projects/settlement/invoices/{row['id']}/reverse",
        {
            "version": row["version"],
            "reason": "越权更正",
            "evidence_url": "https://example.com/reverse",
        },
    )
    assert denied.status_code in {403, 404}
    assert SettlementInvoice.objects.get(pk=row["id"]).status == "ISSUED"


def test_invoice_preserves_buyer_snapshot_after_reversal_and_customer_changes():
    from modules.annotation.models import CompanyFinanceSync, CustomerCompany
    from modules.annotation.use_cases.company_finance_sync import (
        process_company_finance_sync,
        schedule_company_finance_sync,
    )

    pmo, _, first, _, group, batches, body = approved_group()
    customer = CustomerCompany.objects.get(pk=first.company_id)
    customer.full_name = "确认时购买方"
    customer.taxpayer_id = "TAX-ORIGINAL"
    customer.invoice_project_name = "原开票项目"
    customer.tax_classification_code = "TAX-CODE-OLD"
    customer.save()
    customer.version += 1
    customer.save()
    schedule_company_finance_sync(group.approved_by, customer, recalculate_dates=False)
    for job in CompanyFinanceSync.objects.filter(company=customer):
        assert process_company_finance_sync(job.pk)
    response = post(pmo, URL, body)
    assert response.status_code == 200, response.content
    invoice_id = response.json()["id"]
    expected = {
        "customer_full_name": "确认时购买方",
        "taxpayer_id": "TAX-ORIGINAL",
        "invoice_project_name": "原开票项目",
        "tax_classification_code": "TAX-CODE-OLD",
    }
    assert all(response.json()["allocations"][0][key] == value for key, value in expected.items())
    reverse = post(
        pmo,
        f"/api/v1/annotation-projects/settlement/invoices/{invoice_id}/reverse",
        {"version": 1, "reason": "更正", "evidence_url": "https://example.com/reverse"},
    )
    assert reverse.status_code == 200, reverse.content
    customer.full_name = "修改后的购买方"
    customer.taxpayer_id = "TAX-NEW"
    customer.invoice_project_name = "新开票项目"
    customer.tax_classification_code = "TAX-CODE-NEW"
    customer.save()
    customer.version += 1
    customer.save()
    schedule_company_finance_sync(group.approved_by, customer, recalculate_dates=False)
    for job in CompanyFinanceSync.objects.filter(company=customer):
        assert process_company_finance_sync(job.pk)
    assert AcceptanceBillingRequest.objects.get(batch=batches[0]).taxpayer_id == "TAX-NEW"
    invoices = pmo.get("/api/v1/annotation-projects/settlement/invoices").json()["items"]
    historical = next(item for item in invoices if item["id"] == invoice_id)
    assert historical["status"] == "REVERSED"
    assert all(historical["allocations"][0][key] == value for key, value in expected.items())


def test_new_project_cannot_bypass_group_with_old_invoice_entry():
    pmo, _, first, _, _, batches, group_body = approved_group()
    response = post(
        pmo,
        "/api/v1/annotation-projects/settlement/invoices",
        dict(
            project_id=first.pk,
            invoice_no="BYPASS",
            amount="100.00",
            issued_on="2026-10-20",
            evidence_url="https://example.com/invoice",
            invoice_file_id=group_body["invoice_file_id"],
            idempotency_key="bypass",
            allocations=[dict(batch_id=batches[0].pk, amount="100.00", due_date="2026-11-20")],
        ),
    )
    assert response.status_code == 409
    assert not SettlementInvoice.objects.exists()


def test_group_invoice_failure_rolls_back_every_allocation_and_completion():
    from unittest.mock import patch

    from django.db import DatabaseError

    pmo, _, _, _, group, batches, body = approved_group()
    create = SettlementReceivable.objects.create
    count = 0

    def fail_second(**fields):
        nonlocal count
        count += 1
        if count == 2:
            raise DatabaseError("synthetic receivable failure")
        return create(**fields)

    with (
        patch(
            "modules.annotation.use_cases.group_invoices.SettlementReceivable.objects.create",
            side_effect=fail_second,
        ),
        pytest.raises(DatabaseError),
    ):
        post(pmo, URL, body)
    assert not SettlementInvoice.objects.filter(group=group).exists()
    assert not SettlementReceivable.objects.filter(batch__in=batches).exists()
    assert not AcceptanceBillingRequest.objects.filter(
        batch__in=batches, status="COMPLETED"
    ).exists()


def test_preflight_reads_allocated_group_invoice_without_inventing_single_project():
    from modules.annotation.project_flow_preflight import project_flow_rev7_preflight

    pmo, _, _, _, group, _, body = approved_group()
    assert post(pmo, URL, body).status_code == 200
    report = project_flow_rev7_preflight()
    assert report["categories"]["unallocated_issued_invoices"]["count"] == 0
    assert SettlementInvoice.objects.get(group=group).project_id is None


def test_group_invoice_retains_scoped_project_audit_identity(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.annotation.use_cases.project_read_authorization import ProjectReadAuthorization
    from modules.annotation.use_cases.projects import _protected_history
    from modules.audit.models import BusinessOperation

    pmo, _, project, _, _, _, body = approved_group()
    invoice = post(pmo, URL, body).json()
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="invoice-audit")
    grant_operation(person, "annotation.view_project", "all")
    grant_operation(person, "annotation.view_settlement_invoice", "all")
    records = list(
        BusinessOperation.objects.filter(
            object_type="project", object_id=str(project.pk), action="settlement.invoice_created"
        )
    )
    result = _protected_history(
        actor, project, records, [], authorization=ProjectReadAuthorization(actor)
    )
    assert len(result) == 1 and result[0].after["record_id"] == invoice["id"]
    assert set(result[0].after) <= {"record_type", "record_id", "status", "version"}


@pytest.mark.parametrize("target", ["0.00", "200.00"])
def test_current_target_reconciliation_reopens_same_group_finance_work(target):
    from modules.annotation.use_cases.acceptance_billing import sync_billing_completion

    pmo, _, _, _, group, batches, body = approved_group()
    assert post(pmo, URL, body).status_code == 200
    work = group.handoff.finance_work_item
    work.refresh_from_db()
    assert work.status == "DONE"
    AcceptanceBatch.objects.filter(pk=batches[0].pk).update(amount=Decimal(target))
    AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(
        current_target_amount=Decimal(target), status="PENDING"
    )
    sync_billing_completion(batches[0])
    work.refresh_from_db()
    group.refresh_from_db()
    assert work.status == "OPEN" and work.completed_at is None
    assert group.total_amount == Decimal("150.00")
