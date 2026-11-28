"""Finance 10.29: one real invoice, immutable sources and scoped detail facts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, connections
from django.utils import timezone
from ninja.errors import HttpError
from tests.legacy_invoice_helpers import seed_client_invoice
from tests.test_controlled_files import PNG
from tests.test_quotations import post
from tests.test_rev7_group_invoices import URL, approved_group
from tests.test_rev7_group_invoices import configure as configure

from modules.annotation.models import AcceptanceBatch, AcceptanceBillingRequest, Project
from modules.annotation.models.acceptance import AcceptanceEvent
from modules.annotation.models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
)
from modules.annotation.models.cash_journal import CashJournalEntry
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceipt

pytestmark = pytest.mark.django_db


def test_invoice_inbox_filters_before_pagination_without_exposing_finance_to_pm():
    from modules.annotation.models.project_flow import ProjectWorkItem

    finance, pm, project, _, group, batches, body = approved_group()
    work_id = group.handoff.finance_work_item_id
    # Newer unrelated work cannot push the invoice out of a page of size one.
    for index in range(3):
        ProjectWorkItem.objects.create(
            project=project,
            kind="STARTUP_MANAGEMENT",
            audience="PMO",
            title=f"项目资料 {index}",
            source_key=f"finance-inbox-test:{index}",
        )
    url = "/api/v1/annotation-projects/project-work-items"
    query = {"category": "INVOICE_PENDING", "limit": 1}
    response = finance.get(url, query)
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["id"] == work_id
    assert finance.get(url, {**query, "offset": 1}).json()["items"] == []
    assert pm.get(url, query).json() == {"count": 0, "items": []}
    project_items = finance.get(url, {"category": "PROJECT"}).json()["items"]
    assert all(not item["acceptance_task"] for item in project_items)
    assert finance.get(url, {**query, "search": batches[1].acceptance_no}).json()["count"] == 1
    assert finance.get(url, {**query, "search": "unmatched-customer"}).json()["count"] == 0
    seed_client_invoice(finance, body)
    assert finance.get(url, query).json() == {"count": 0, "items": []}
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def test_processing_details_retain_invoice_facts_without_exposing_them_to_acceptance_readers():
    finance, pm, _, _, group, batches, body = approved_group()
    finance_url = f"/api/v1/annotation-projects/finance-groups/{group.pk}"
    details = finance.get(finance_url).json()
    assert len(details["invoice_facts"]) == 2
    assert details["invoice_facts"][0]["invoice_serial_number"] == ""
    assert pm.get(finance_url).status_code == 403
    acceptance = finance.get(f"/api/v1/annotation-projects/acceptance-groups/{group.pk}").json()
    assert acceptance["invoice_facts"] is None
    request = AcceptanceBillingRequest.objects.get(batch=batches[0])
    single_url = "/api/v1/annotation-projects/billing-requests"
    # Group members must still be handled through the group, never the legacy entry.
    assert finance.get(single_url, {"billing_request_id": request.pk}).json()["items"] == []
    body.update(invoice_serial_number="DETAIL-SERIAL", tax_rate="0")
    seed_client_invoice(finance, body)
    confirmed = finance.get(finance_url).json()["invoice_facts"]
    assert confirmed[0]["invoice_serial_number"] == "DETAIL-SERIAL"
    assert confirmed[0]["tax_rate"] == "0.00"
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def another_group(client, project, *, invoice_no="OTHER-GROUP-INVOICE", reuse_project=False):
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    if not reuse_project:
        project = Project.objects.create(
            project_code=f"F1029-{uuid4().hex[:10]}",
            project_name="另一独立开票项目",
            customer=project.customer,
            company=project.company,
            pm=project.pm,
            flow_revision=7,
            project_type="SUBPROJECT",
            parent=project,
            commercial_workflow_version=2,
            status="PAUSED",
            is_legacy=False,
        )
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    subject = basic_company_snapshot(project.company)
    at = timezone.now()
    batch = AcceptanceBatch.objects.create(
        project=project,
        company=project.company,
        company_snapshot=subject,
        sequence=project.acceptance_batches.count() + 1,
        title="另一独立验收",
        amount=Decimal("30.00"),
        workflow_version=2,
        recorded_by=actor,
        delivery_scope="测试范围",
        status="ACCEPTED",
        approved_at=at,
        effective_at=at,
        approved_by=actor,
        acceptance_no=f"X{project.pk:09d}",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 2),
    )
    snapshot = {
        "project_id": project.pk,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_id": project.customer_id,
        "customer_name": project.customer.customer_name,
        "pm_name": project.pm.name,
        "acceptance_no": batch.acceptance_no,
        "amount": "30.00",
        "is_final": False,
        "period_start": "2026-10-01",
        "period_end": "2026-10-02",
    }
    event = AcceptanceEvent.objects.create(
        batch=batch,
        action="APPROVE",
        after={"billing_snapshot": snapshot},
        recorded_by=actor,
    )
    group = AcceptanceApprovalGroup.objects.create(
        customer=project.customer,
        company=project.company,
        company_snapshot=subject,
        total_amount=Decimal("30.00"),
        approved_by=actor,
        approved_at=at,
        idempotency_key=str(uuid4()),
        request_hash="f" * 64,
    )
    AcceptanceApprovalMember.objects.create(
        group=group,
        batch=batch,
        amount=batch.amount,
        snapshot=snapshot,
        source_event=event,
    )
    AcceptanceBillingRequest.objects.create(
        batch=batch,
        company=project.company,
        company_snapshot=subject,
        project=project,
        customer=project.customer,
        pm=project.pm,
        project_code=project.project_code,
        project_name=project.project_name,
        customer_name=project.customer.customer_name,
        pm_name=project.pm.name,
        customer_full_name=project.company.full_name,
        taxpayer_id=project.company.taxpayer_id,
        invoice_project_name=project.company.invoice_project_name,
        tax_classification_code=project.company.tax_classification_code,
        acceptance_no=batch.acceptance_no,
        amount=batch.amount,
        approved_at=at,
        source_event=event,
        created_by=actor,
    )
    AcceptanceGroupHandoff.objects.create(group=group, status="READY")
    uploaded = client.post(
        "/api/v1/integrations/files",
        {
            "project_id": project.pk,
            "purpose": "INVOICE",
            "file": SimpleUploadedFile("invoice.png", PNG),
        },
    )
    assert uploaded.status_code == 200, uploaded.content
    return {
        "group_id": group.pk,
        "invoice_no": invoice_no,
        "issued_on": "2026-10-20",
        "amount": "30.00",
        "invoice_file_id": uploaded.json()["file_id"],
        "idempotency_key": f"other-{group.pk}",
        "allocations": [{"batch_id": batch.pk, "amount": "30.00"}],
    }


def test_retired_group_entry_cannot_override_buyer_or_create_invoice():
    client, _, _, _, group, batches, body = approved_group()
    snapshots = list(group.members.values_list("snapshot", flat=True))
    before = list(
        AcceptanceBillingRequest.objects.filter(batch__in=batches).values(
            "id", "customer_full_name", "taxpayer_id", "invoice_project_name"
        )
    )
    for line in body["allocations"]:
        line.update(customer_full_name="Override buyer", taxpayer_id="OVERRIDE-TAX")
    response = post(client, URL, body)
    assert response.status_code == 409, response.content
    assert list(group.members.values_list("snapshot", flat=True)) == snapshots
    assert (
        list(
            AcceptanceBillingRequest.objects.filter(batch__in=batches).values(
                "id", "customer_full_name", "taxpayer_id", "invoice_project_name"
            )
        )
        == before
    )
    assert not SettlementInvoice.objects.exists()
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("customer_full_name", "另一个购买方"),
        ("taxpayer_id", "OTHER-TAX"),
        ("customer_full_name", " "),
        ("taxpayer_id", " "),
    ],
)
def test_merged_invoice_rejects_inconsistent_or_empty_buyer_without_writes(field, value):
    client, _, _, _, group, _, body = approved_group()
    for line in body["allocations"]:
        line.update(customer_full_name="同一购买方", taxpayer_id="SAME-TAX")
    body["allocations"][1][field] = value
    response = post(client, URL, body)
    assert response.status_code == 409, response.content
    assert not SettlementInvoice.objects.exists()
    assert not AcceptanceBillingRequest.objects.filter(
        batch__approval_group_member__group=group,
        status="COMPLETED",
    ).exists()


def test_independent_group_rejects_existing_invoice_number_and_file():
    client, _, project, _, _, _, first = approved_group()
    second = another_group(client, project, invoice_no=first["invoice_no"], reuse_project=True)
    first = application_invoice_payload(client, first)
    second = application_invoice_payload(client, second)
    new_url = "/api/v1/annotation-projects/settlement/invoices/from-billing-application"
    assert post(client, new_url, first).status_code == 200
    response = post(client, new_url, second)
    assert response.status_code == 409 and "发票号码" in response.json()["detail"]
    second.update(invoice_no="NEW-NUMBER", invoice_file_id=first["invoice_file_id"])
    response = post(client, new_url, second)
    assert response.status_code == 409 and "发票文件" in response.json()["detail"]
    assert SettlementInvoice.objects.count() == 1
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def test_invoice_read_projection_preserves_source_project_and_responsibility_facts():
    client, _, first, _, group, batches, body = approved_group()
    seed_client_invoice(client, body)
    original_name = first.project_name
    Project.objects.filter(pk=first.pk).update(project_name="后续项目改名")
    result = client.get("/api/v1/annotation-projects/settlement/invoices").json()["items"][0]
    line = next(row for row in result["allocations"] if row["batch_id"] == batches[0].pk)
    assert line["project_name"] == original_name
    assert line["project_code"] == first.project_code
    assert line["acceptance_no"] == batches[0].acceptance_no
    assert line["pm_name"] == first.pm.name
    assert line["ocr_remark"] == "" and line["previous_pm_name"] == ""
    assert result["received_amount"] == "0.00"
    assert result["outstanding_amount"] == "150.00"
    assert result["receipt_status"] == "UNPAID"
    assert result["can_view_receipts"] is True
    assert result["confirmed_by_name"]
    assert line["received_amount"] == "0.00" and line["outstanding_amount"] == "100.00"


def test_invoice_only_reader_does_not_receive_receivable_amounts(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.annotation import services

    client, _, _, _, _, _, body = approved_group()
    seed_client_invoice(client, body)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="invoice-detail-scope")
    from finance_test_helpers import grant_finance

    grant_finance(person, "invoice")
    grant_operation(person, "annotation.view_project", "all")
    grant_operation(person, "annotation.view_settlement_invoice", "all")
    row = services.settlement_invoices(actor)["items"][0]
    assert row["can_view_receipts"] is False
    assert row["received_amount"] is None and row["outstanding_amount"] is None
    assert row["receipt_status"] is None
    assert all(line["received_amount"] is None for line in row["allocations"])


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("conflict", ["same_group", "invoice_number", "invoice_file"])
def test_concurrent_invoice_confirmation_has_one_winner(conflict):
    from modules.annotation import services

    client, _, project, _, _, _, first = approved_group()
    if conflict == "same_group":
        second = {**first, "invoice_no": "COMPETING", "idempotency_key": "competing"}
    elif conflict == "invoice_number":
        second = another_group(client, project, invoice_no=first["invoice_no"])
    else:
        second = another_group(client, project, reuse_project=True)
        second["invoice_file_id"] = first["invoice_file_id"]
    first = application_invoice_payload(client, first)
    second = (
        {**first, "invoice_no": "COMPETING", "idempotency_key": "competing"}
        if conflict == "same_group"
        else application_invoice_payload(client, second)
    )
    actor_id = int(client.session["_auth_user_id"])
    barrier = Barrier(2)

    def confirm(payload):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            actor = get_user_model().objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            try:
                services.create_billing_application_invoice(actor, payload)
                return 200
            except HttpError as error:
                return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(confirm, [first, second]))
    assert sorted(results) == [200, 409]
    assert SettlementInvoice.objects.count() == 1
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def test_old_todo_evidence_refreshes_saved_invoice_facts_without_read_side_writes():
    from modules.annotation.models.project_flow import ProjectWorkItem

    client, _, _, _, group, batches, body = approved_group()
    body.update(invoice_serial_number="SAVED-SERIAL", invoice_type="真实发票类型", tax_rate="0")
    seed_client_invoice(client, body)
    work = group.handoff.finance_work_item
    work.refresh_from_db()
    extra_fields = {
        "invoice_serial_number",
        "invoice_type",
        "is_tax_inclusive",
        "ocr_remark",
        "quantity",
        "unit_price",
        "tax_rate",
    }
    old_evidence = {
        key: value for key, value in work.evidence.items() if key != "current_target_total_amount"
    }
    old_evidence["members"] = [
        {key: value for key, value in member.items() if key not in extra_fields}
        for member in old_evidence["members"]
    ]
    ProjectWorkItem.objects.filter(pk=work.pk).update(evidence=old_evidence)
    AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(current_target_amount="120.00")
    response = client.get("/api/v1/annotation-projects/project-work-items")
    assert response.status_code == 200, response.content
    todo = next(row for row in response.json()["items"] if row["id"] == work.pk)
    assert todo["total_amount"] == "150.00"
    assert todo["current_target_total_amount"] == "170.00"
    assert todo["members"][0]["invoice_serial_number"] == "SAVED-SERIAL"
    assert todo["members"][0]["tax_rate"] == "0.00"
    work.refresh_from_db()
    assert work.evidence == old_evidence
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def test_invoice_detail_counts_only_effective_receipt_allocations_once():
    from modules.annotation.models.settlement import ReceiptAllocation, SettlementReceivable

    client, _, project, _, group, batches, body = approved_group()
    seed_client_invoice(client, body)
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    receipt = SettlementReceipt.objects.create(
        project=project,
        actor=actor,
        reference="EXISTING-RECEIPT",
        amount="60.00",
        received_on=date(2026, 10, 21),
        idempotency_key="existing-receipt",
        request_hash="fixture",
    )
    for batch, amount in zip(batches, ["20.00", "10.00"], strict=True):
        receivable = SettlementReceivable.objects.get(batch=batch)
        ReceiptAllocation.objects.create(
            receipt=receipt, receivable=receivable, amount=amount, actor=actor
        )
    ReceiptAllocation.objects.create(
        receipt=receipt,
        receivable=SettlementReceivable.objects.get(batch=batches[0]),
        amount="30.00",
        actor=actor,
        status="REVERSED",
    )
    result = client.get("/api/v1/annotation-projects/settlement/invoices").json()["items"][0]
    assert result["received_amount"] == "30.00"
    assert result["outstanding_amount"] == "120.00"
    assert result["receipt_status"] == "PARTIAL"
    assert [row["received_amount"] for row in result["allocations"]] == ["20.00", "10.00"]
    assert SettlementReceipt.objects.count() == 1 and not CashJournalEntry.objects.exists()


def test_pending_todo_keeps_missing_invoice_values_distinct_from_zero():
    from modules.annotation.use_cases.acceptance_group_handoff import group_work_evidence

    _, _, _, _, group, _, _ = approved_group()
    evidence = group_work_evidence(group)
    assert evidence["current_target_total_amount"] == "150.00"
    for row in evidence["members"]:
        assert row["invoice_serial_number"] == row["invoice_type"] == row["ocr_remark"] == ""
        assert row["is_tax_inclusive"] is None
        assert row["quantity"] is None and row["unit_price"] is None and row["tax_rate"] is None


def test_reversed_invoice_has_no_current_outstanding_but_keeps_read_authority():
    client, _, _, _, _, _, body = approved_group()
    invoice = seed_client_invoice(client, body)
    reversed_result = post(
        client,
        f"/api/v1/annotation-projects/settlement/invoices/{invoice['id']}/reverse",
        {
            "version": invoice["version"],
            "reason": "真实票据更正",
            "evidence_url": "https://example.com/reverse",
        },
    )
    assert reversed_result.status_code == 200, reversed_result.content
    row = client.get("/api/v1/annotation-projects/settlement/invoices").json()["items"][0]
    assert row["status"] == "REVERSED" and row["receipt_status"] is None
    assert row["can_view_receipts"] is True
    assert row["received_amount"] == "0.00" and row["outstanding_amount"] is None
    assert all(line["received_amount"] == "0.00" for line in row["allocations"])
    assert all(line["outstanding_amount"] is None for line in row["allocations"])
    receivables = client.get("/api/v1/annotation-projects/settlement/receivables").json()
    assert receivables["count"] == 0
    assert not SettlementReceipt.objects.exists()
    assert not CashJournalEntry.objects.exists()


def test_finance_group_mentor_reads_project_source_without_changing_acceptance_snapshot():
    from modules.hr.models import Person

    client, _, first, second, group, _, _ = approved_group()
    frozen = list(group.members.order_by("batch_id").values_list("snapshot", flat=True))
    mentor = Person.objects.create(employee_no="FIN1029-MENTOR", name="项目带教人员")
    Project.objects.filter(pk=first.pk).update(mentor_pm=mentor)
    Project.objects.filter(pk=second.pk).update(mentor_pm=None)
    response = client.get(f"/api/v1/annotation-projects/finance-groups/{group.pk}")
    assert response.status_code == 200, response.content
    members = {row["project_id"]: row for row in response.json()["members"]}
    assert members[first.pk]["mentor_pm_name"] == mentor.name
    assert members[second.pk]["mentor_pm_name"] == ""
    assert list(group.members.order_by("batch_id").values_list("snapshot", flat=True)) == frozen
    public = client.get(f"/api/v1/annotation-projects/acceptance-groups/{group.pk}")
    assert public.status_code == 200, public.content
    assert all(row["mentor_pm_name"] is None for row in public.json()["members"])


def test_finance_group_mentor_associations_do_not_add_per_project_queries():
    from django.test.utils import CaptureQueriesContext

    from modules.hr.models import Person

    client, _, first, second, group, _, _ = approved_group()
    Project.objects.filter(pk__in=[first.pk, second.pk]).update(mentor_pm=None)
    url = f"/api/v1/annotation-projects/finance-groups/{group.pk}"
    with CaptureQueriesContext(connection) as before:
        initial = client.get(url)
    assert initial.status_code == 200, initial.content
    first_mentor = Person.objects.create(employee_no="FIN1029-MENTOR-A", name="甲项目带教")
    second_mentor = Person.objects.create(employee_no="FIN1029-MENTOR-B", name="乙项目带教")
    Project.objects.filter(pk=first.pk).update(mentor_pm=first_mentor)
    Project.objects.filter(pk=second.pk).update(mentor_pm=second_mentor)
    with CaptureQueriesContext(connection) as after:
        response = client.get(url)
    assert response.status_code == 200, response.content
    assert {row["mentor_pm_name"] for row in response.json()["members"]} == {
        first_mentor.name,
        second_mentor.name,
    }
    assert len(after) <= len(before)


def application_invoice_payload(client, legacy_payload):
    """Arrange through the real PMO service before exercising the new finance write."""
    from django.contrib.auth.models import Permission

    from modules.annotation import services
    from modules.annotation.models import CustomerCompany

    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_billing_applications"
        )
    )
    group = AcceptanceApprovalGroup.objects.get(pk=legacy_payload["group_id"])
    CustomerCompany.objects.filter(pk=group.company_id).update(
        full_name="Synthetic Buyer Ltd", taxpayer_id="SYNTHETIC-BUYER-TAX"
    )
    application = services.billing_application_create(
        actor,
        {
            "items": [
                {"acceptance_id": member.batch_id, "version": member.batch.version}
                for member in group.members.select_related("batch")
            ],
            "idempotency_key": f"test-application-{group.pk}",
            "reason": "PMO arranged",
        },
    )
    # Finance confirms the buyer company before invoicing (9345e480).
    application = services.billing_application_confirm_company(
        actor,
        application["id"],
        {
            "company_id": group.company_id,
            "version": application["version"],
            "idempotency_key": f"test-confirm-{group.pk}",
        },
    )
    return {
        key: value
        for key, value in legacy_payload.items()
        if key not in {"group_id", "amount", "allocations", "evidence_url"}
    } | {"application_id": application["id"], "version": application["version"]}
