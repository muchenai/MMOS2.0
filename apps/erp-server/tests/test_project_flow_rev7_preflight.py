"""Revision7 inventory must preserve evidence and never mutate business facts."""

import json
from datetime import date
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceEvent,
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectRequirement,
    ProjectStatusHistory,
    ProjectTrial,
)
from modules.annotation.models.settlement import InvoiceAllocation, SettlementInvoice
from modules.hr.models import Person
from modules.iam.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def report():
    output = StringIO()
    call_command("project_flow_rev7_preflight", stdout=output)
    return json.loads(output.getvalue()), output.getvalue()


def project(code, **fields):
    customer, _ = Customer.objects.get_or_create(customer_name="PRIVATE_CUSTOMER")
    return Project.objects.create(customer=customer, project_code=code, project_name=code, **fields)


def test_preflight_classifies_requirements_drafts_trials_and_missing_links():
    claiming = ProjectRequirement.objects.create(status="CLAIMING", source_text="PRIVATE_SOURCE")
    withdrawn = ProjectRequirement.objects.create(status="AVAILABLE")
    ProjectInitiationRequest.objects.create(status="WITHDRAWN", requirement=withdrawn)
    draft = ProjectInitiationRequest.objects.create(status="EDITING", details={"secret": "PRIVATE"})
    actor = User.objects.create(username="preflight")
    pm = Person.objects.create(name="PRIVATE_PERSON")
    parent = project("PRIVATE_PARENT", status="OPERATING")
    child = ProjectInitiationRequest.objects.create(
        status="SUBMITTED",
        project_type="SUBPROJECT",
        parent=parent,
        parent_version=1,
        responsible_pm=pm,
        actor=actor,
    )
    quote = ProjectQuote.objects.create(project=parent, status="SUBMITTED")
    ended = project("PRIVATE_ENDED", status="ENDED")
    ProjectTrial.objects.create(project=ended, status="FAILED", result="FAILURE")
    project("PRIVATE_LINKED", status="OPERATING", management_document_url="https://private.example")
    data, raw = report()
    categories = data["categories"]
    for category, ids in {
        "claiming_requirements": [claiming.pk],
        "requirements_with_withdrawn_applications": [withdrawn.pk],
        "ordinary_drafts": [draft.pk],
        "pending_subprojects": [child.pk],
        "pending_quotes": [quote.pk],
        "failed_trial_ended_projects": [ended.pk],
        "running_projects_missing_link": [parent.pk],
    }.items():
        assert categories[category]["ids"] == ids
        assert categories[category]["count"] == len(ids)
    assert "PRIVATE" not in raw
    assert data["automatic_migration_authorized"] is False


def test_terminal_inventory_keeps_dates_history_approval_and_handover_separate():
    actor = User.objects.create(username="terminal")
    pm = Person.objects.create(name="PRIVATE_PM")
    delivered = project("delivered", status="DELIVERY_COMPLETED", ended_on=date(2026, 10, 1))
    closed = project("closed", status="CLOSED")
    history = ProjectStatusHistory.objects.create(
        project=delivered,
        from_status="OPERATING",
        to_status="DELIVERY_COMPLETED",
        reason="PRIVATE_REASON",
    )
    batch = AcceptanceBatch.objects.create(
        project=delivered,
        sequence=1,
        title="PRIVATE_TITLE",
        delivery_scope="PRIVATE_SCOPE",
        amount=0,
        workflow_version=2,
        is_final=True,
        status="ACCEPTED",
        recorded_by=actor,
        approved_at=timezone.now(),
    )
    event = AcceptanceEvent.objects.create(batch=batch, action="APPROVE", recorded_by=actor)
    billing = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=delivered,
        customer=delivered.customer,
        pm=pm,
        amount=0,
        approved_at=batch.approved_at,
        source_event=event,
        created_by=actor,
    )
    data, raw = report()
    rows = {row["project_id"]: row for row in data["terminal_projects"]}
    assert rows[delivered.pk]["ended_on"] == "2026-10-01"
    assert rows[closed.pk]["ended_on"] is None
    assert rows[delivered.pk]["history"][0]["history_id"] == history.pk
    assert rows[delivered.pk]["history"][0]["from_status"] == "OPERATING"
    assert rows[closed.pk]["history_source"] == "MISSING"
    final = rows[delivered.pk]["final_acceptances"][0]
    assert final["approval_event_ids"] == [event.pk]
    assert final["approved_at_present"] is True
    assert final["billing_request_id"] == billing.pk
    assert final["billing_source_event_id"] == event.pk
    assert data["categories"]["zero_amount_billing_requests"]["ids"] == [billing.pk]
    assert "PRIVATE" not in raw
    assert 'amount":' not in raw


def test_finance_inventory_uses_active_allocations_without_running_completion():
    actor = User.objects.create(username="finance")
    row = project("finance", status="OPERATING")
    batch = AcceptanceBatch.objects.create(
        project=row,
        sequence=1,
        title="PRIVATE",
        delivery_scope="PRIVATE",
        amount=100,
        workflow_version=2,
        status="PROCESSING",
        recorded_by=actor,
    )
    invoice = SettlementInvoice.objects.create(
        project=row,
        actor=actor,
        amount=40,
        invoice_no="PRIVATE_INVOICE",
        issued_on=date(2026, 10, 1),
        idempotency_key="one",
    )
    InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=40)
    unused = SettlementInvoice.objects.create(
        project=row,
        actor=actor,
        amount=20,
        invoice_no="PRIVATE_PREINVOICE",
        issued_on=date(2026, 10, 1),
        idempotency_key="two",
    )
    with CaptureQueriesContext(connection) as queries:
        first, raw = report()
        second, _ = report()
    assert first == second
    categories = first["categories"]
    assert categories["processing_acceptances"]["ids"] == [batch.pk]
    assert categories["partially_invoiced_acceptances"]["ids"] == [batch.pk]
    assert categories["invoiced_without_handover_acceptances"]["ids"] == [batch.pk]
    assert categories["unallocated_issued_invoices"]["ids"] == [unused.pk]
    assert "PRIVATE" not in raw
    assert not any(
        query["sql"]
        .lstrip()
        .upper()
        .startswith(("INSERT", "UPDATE", "DELETE", "ALTER", "CREATE", "DROP"))
        for query in queries
    )
    assert any("REPEATABLE READ, READ ONLY" in query["sql"] for query in queries)
    batch.refresh_from_db()
    assert batch.status == "PROCESSING"
    assert not AcceptanceBillingRequest.objects.exists()


def test_empty_inventory_reports_absence_not_migration_authority():
    data, _ = report()
    assert data["automatic_migration_authorized"] is False
    assert data["terminal_projects"] == []
    assert all(value["count"] == 0 and value["ids"] == [] for value in data["categories"].values())


def test_acceptance_inventory_preserves_its_own_workflow_version():
    actor = User.objects.create(username="versions")
    row = project("versions", commercial_workflow_version=1)
    batch = AcceptanceBatch.objects.create(
        project=row,
        sequence=1,
        title="x",
        delivery_scope="x",
        amount=1,
        workflow_version=2,
        status="PROCESSING",
        recorded_by=actor,
    )
    data, _ = report()
    group = data["categories"]["processing_acceptances"]["by_workflow"][0]
    assert group["commercial_workflow_version"] == 1
    assert group["acceptance_workflow_version"] == 2
    assert group["ids"] == [batch.pk]


def test_inventory_does_not_confuse_flow_revision_with_commercial_version():
    old = project("old", status="OPERATING", flow_revision=1, commercial_workflow_version=2)
    new = project("new", status="OPERATING", flow_revision=7, commercial_workflow_version=1)
    data, _ = report()
    groups = data["categories"]["running_projects_missing_link"]["by_workflow"]
    assert {
        (row["flow_revision"], row["commercial_workflow_version"], tuple(row["ids"]))
        for row in groups
    } == {(1, 2, (old.pk,)), (7, 1, (new.pk,))}


def test_finance_inventory_uses_revised_target_and_excludes_reversed_invoices():
    actor = User.objects.create(username="target")
    pm = Person.objects.create(name="pm")
    row = project("target")
    batch = AcceptanceBatch.objects.create(
        project=row,
        sequence=1,
        title="x",
        delivery_scope="x",
        amount=100,
        workflow_version=2,
        status="ACCEPTED",
        recorded_by=actor,
    )
    event = AcceptanceEvent.objects.create(batch=batch, action="APPROVE", recorded_by=actor)
    request = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=row,
        customer=row.customer,
        pm=pm,
        amount=100,
        current_target_amount=40,
        approved_at=timezone.now(),
        source_event=event,
        created_by=actor,
    )
    invoice = SettlementInvoice.objects.create(
        project=row,
        actor=actor,
        amount=40,
        invoice_no="target",
        issued_on=date(2026, 10, 1),
        idempotency_key="target",
    )
    InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=40)
    data, _ = report()
    assert data["categories"]["partially_invoiced_acceptances"]["ids"] == []
    assert data["categories"]["invoiced_without_handover_acceptances"]["ids"] == []
    request.current_target_amount = 0
    request.save(update_fields=["current_target_amount"])
    invoice.status = "REVERSED"
    invoice.save(update_fields=["status"])
    data, _ = report()
    assert data["categories"]["zero_amount_billing_requests"]["ids"] == [request.pk]
    assert data["categories"]["partially_invoiced_acceptances"]["ids"] == []
    assert data["categories"]["unallocated_issued_invoices"]["ids"] == []
    request.refresh_from_db()
    assert request.status == "PENDING"


def test_terminal_counts_keep_status_and_end_date_independent():
    delivered = project(
        "finished-delivery", status="DELIVERY_COMPLETED", ended_on=date(2026, 10, 1)
    )
    closed = project("closed-no-date", status="CLOSED")
    data, _ = report()
    categories = data["categories"]
    assert categories["delivery_completed_with_end_date"]["ids"] == [delivered.pk]
    assert categories["delivery_completed_without_end_date"]["count"] == 0
    assert categories["closed_with_end_date"]["count"] == 0
    assert categories["closed_without_end_date"]["ids"] == [closed.pk]
