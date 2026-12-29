"""Financial entries and retained project reads use different, fixed boundaries."""

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from ninja.errors import HttpError

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models.cash_journal import CashJournalEntry, CashJournalRevision
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import FeishuIdentity
from test_granular_settlement import cash_data, facts, grant

pytestmark = pytest.mark.django_db


def finance_grants(ctx, *resources):
    grant_operation(ctx.person, "iam.access_finance")
    for resource in resources:
        for field in FINANCE_FIELDS[resource].values():
            for action in field.actions:
                grant_operation(ctx.person, field.code(action))


@pytest.mark.parametrize("entry", ["customers", "cash_entries", "settlement_invoices"])
def test_old_finance_read_does_not_grant_workspace(settings, entry):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_customers", "view_cash_journal", "view_settlement_invoice")
    with pytest.raises(PermissionDenied):
        getattr(services, entry)(ctx.actor)


def test_fixed_project_reads_survive_workspace_denial_and_check_detail_membership(settings, client):
    ctx = create_settlement_context(settings)
    invoice, _, receipt, _ = facts(ctx)
    grant(ctx, "view_settlement_invoice", "view_settlement_receipt", "view_settlement_receivable")
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    base = f"/api/v1/annotation-projects/projects/{ctx.project.pk}/settlement"
    response = client.get(base + "/invoices")
    assert response.status_code == 200
    assert response.json()["items"][0]["amount"] == "80.00"
    assert response.json()["items"][0].get("invoice_file_id") is None
    detail = client.get(base + f"/invoices/{invoice.pk}")
    assert detail.status_code == 200
    assert detail.json()["allocations"][0].get("taxpayer_id") is None
    assert client.get(base + f"/receipts/{receipt.pk}").status_code == 200
    assert client.get(base + "/receivables").status_code == 200
    assert client.get(base + "/invoices", {"project_id": 999999}).status_code == 422
    with pytest.raises(Http404):
        services.project_settlement_invoice_detail(ctx.actor, ctx.project.pk + 100, invoice.pk)


def test_hidden_invoice_amount_is_hidden_in_allocations_and_fields_are_nullable(settings, client):
    ctx = create_settlement_context(settings)
    invoice, *_ = facts(ctx)
    grant(ctx, "view_settlement_invoice")
    finance_grants(ctx, "invoice")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    response = client.get(f"/api/v1/annotation-projects/settlement/invoices/{invoice.pk}")
    assert response.status_code == 200
    row = response.json()
    assert row["amount"] is None
    assert row["allocations"][0]["amount"] is None
    assert row["field_access"]["amount"]["read"] == "hidden"


def test_customer_tax_search_and_hidden_patch_cannot_leak_or_write(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_customers", "edit_customer")
    finance_grants(ctx, "customer")
    grant_operation(ctx.person, "iam.fin_customer_taxpayer_id_view", effect="deny")
    customer = ctx.project.customer
    assert services.customers(ctx.actor, search=customer.taxpayer_id)["count"] == 0
    before = (customer.taxpayer_id, customer.customer_name, customer.version)
    with pytest.raises(PermissionDenied):
        services.save_customer(
            ctx.actor,
            {"version": 1, "customer_name": "changed", "taxpayer_id": "bad"},
            customer_id=customer.pk,
        )
    customer.refresh_from_db()
    assert (customer.taxpayer_id, customer.customer_name, customer.version) == before
    assert services.customer_summary(ctx.actor)["items"][0]["customer_name"] == before[1]


def test_cash_history_reuses_amount_permissions_and_nested_write_is_atomic(settings):
    from tests.test_finance_1030_cash import default_cash_account

    ctx = create_settlement_context(settings)
    _, due, *_ = facts(ctx)
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    )
    finance_grants(ctx, "cash", "bank", "receivable", "receipt", "invoice")
    params = cash_data(due, bank_account_id=default_cash_account().pk)
    row = services.cash_create_entry(ctx.actor, params)
    grant_operation(ctx.person, "iam.fin_cash_allocation_amount_view", effect="deny")
    output = services.cash_entry(ctx.actor, row["id"])
    assert output["allocations"][0]["amount"] is None
    assert output["history"][0]["snapshot"]["allocations"][0]["amount"] is None
    assert output["summary"] is None
    before = (CashJournalEntry.objects.count(), CashJournalRevision.objects.count())
    with pytest.raises(PermissionDenied):
        services.cash_create_entry(ctx.actor, {**params, "idempotency_key": "hidden-write"})
    assert (CashJournalEntry.objects.count(), CashJournalRevision.objects.count()) == before


def test_cash_candidate_amount_intersects_receivable_source(settings):
    ctx = create_settlement_context(settings)
    facts(ctx)
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    )
    finance_grants(ctx, "cash", "invoice", "receivable")
    grant_operation(ctx.person, "iam.fin_receivable_amount_view", effect="deny")
    result = services.cash_targets(ctx.actor, direction="income")
    assert result["items"][0]["available_amount"] is None
    assert result["items"][0]["field_access"]["available_amount"]["read"] == "hidden"


def billing_fact(ctx):
    from django.utils import timezone

    from modules.annotation.models import AcceptanceBillingRequest
    from modules.annotation.models.acceptance import AcceptanceEvent

    event = AcceptanceEvent.objects.create(batch=ctx.batch, action="APPROVE", recorded_by=ctx.actor)
    customer = ctx.project.customer
    row = AcceptanceBillingRequest.objects.create(
        batch=ctx.batch,
        project=ctx.project,
        customer=customer,
        pm=ctx.person,
        project_code=ctx.project.project_code,
        project_name=ctx.project.project_name,
        customer_name=customer.customer_name,
        customer_full_name=customer.customer_full_name,
        taxpayer_id=customer.taxpayer_id,
        pm_name=ctx.person.name,
        acceptance_no=f"B{ctx.batch.pk:09d}",
        amount="100.00",
        approved_at=timezone.now(),
        source_event=event,
        created_by=ctx.actor,
    )
    return row


def application_fact(ctx):
    """Only a submitted PMO billing application opens the finance invoice to-do."""
    from modules.annotation.models import (
        BillingApplication,
        BillingApplicationMember,
        ProjectWorkItem,
    )
    from modules.annotation.use_cases.billing_applications import application_work_evidence

    request = billing_fact(ctx)
    application = BillingApplication.objects.create(
        customer=ctx.project.customer,
        total_amount=request.amount,
        submitted_by=ctx.actor,
        reason="安排本期开票",
        idempotency_key="field-application",
        request_hash="test",
    )
    BillingApplicationMember.objects.create(
        application=application,
        batch=ctx.batch,
        billing_request=request,
        target_amount=request.amount,
        snapshot={
            "project_id": ctx.project.pk,
            "project_code": request.project_code,
            "project_name": request.project_name,
            "acceptance_no": request.acceptance_no,
            "customer_name": request.customer_name,
            "customer_full_name": request.customer_full_name,
            "taxpayer_id": request.taxpayer_id,
            "amount": str(request.amount),
            "current_target_amount": str(request.amount),
        },
    )
    work = ProjectWorkItem.objects.create(
        project=ctx.project,
        kind="BILLING_APPLICATION_FINANCE",
        source_key=f"billing-application:{application.pk}:finance",
        audience="FINANCE",
        title=f"开票申请 · {application.pk}",
        evidence=application_work_evidence(application),
    )
    application.finance_work_item = work
    application.save(update_fields=["finance_work_item"])
    return application


def test_finance_work_items_are_removed_before_count_and_project_billing_survives(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    request = billing_fact(ctx)
    with pytest.raises(PermissionDenied):
        services.billing_requests(ctx.actor)
    assert services.project_work_items(ctx.actor, category="INVOICE_PENDING")["count"] == 0
    row = services.project_billing_request_detail(ctx.actor, ctx.project.pk, request.pk)
    assert str(row["amount"]) == "100.00"
    assert row.get("taxpayer_id") is None


def test_finance_work_items_project_nested_values_and_hide_tax_originals(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    application = application_fact(ctx)
    finance_grants(ctx, "invoice")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    result = services.project_work_items(ctx.actor, category="INVOICE_PENDING")
    assert result["count"] == 1
    row = result["items"][0]
    assert row["id"] == application.finance_work_item_id
    assert row["total_amount"] is None
    assert row["members"][0]["current_target_amount"] is None
    assert row["members"][0]["field_access"]["amount"]["read"] == "hidden"


def test_invoice_todo_list_and_keyword_search_require_different_fields(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    application = application_fact(ctx)
    grant_operation(ctx.person, "iam.access_finance")

    def inbox(**filters):
        return services.project_work_items(ctx.actor, category="INVOICE_PENDING", **filters)

    with pytest.raises(PermissionDenied):
        inbox()
    grant_operation(ctx.person, "iam.fin_invoice_status_view")
    assert [row["id"] for row in inbox()["items"]] == [application.finance_work_item_id]
    with pytest.raises(PermissionDenied):
        inbox(search=ctx.project.project_code)
    for field in ("project_code", "project_name", "customer_name", "acceptance_no"):
        grant_operation(ctx.person, f"iam.fin_invoice_{field}_view")
    rows = inbox(search=ctx.project.project_code)["items"]
    assert [row["id"] for row in rows] == [application.finance_work_item_id]
    assert rows[0]["current_target_total_amount"] is None


def test_customer_create_only_uses_capability_field_metadata_without_list_access(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "create_customer")
    finance_grants(ctx, "customer")
    capabilities = services.capabilities(ctx.actor)
    assert capabilities["finance_access"] is True
    assert capabilities["finance_fields"]["customer"]["customer_name"]["editable"] is True
    # Full name and tax data now belong to company subjects, never customer create.
    with pytest.raises(HttpError) as legacy:
        services.save_customer(
            ctx.actor,
            {
                "customer_name": "legacy synthetic",
                "project_prefix": "LEGACY",
                "taxpayer_id": "NEW-FAKE-TAX",
            },
        )
    assert legacy.value.status_code == 422
    assert legacy.value.message == "公司全称、税号及开票资料请在公司主体中维护"
    # Project prefixes are entered manually on create (73b8da44).
    row = services.save_customer(
        ctx.actor, {"customer_name": "new synthetic", "project_prefix": "NEWSYN"}
    )
    assert row["customer_name"] == "new synthetic"
    with pytest.raises(PermissionDenied):
        services.customers(ctx.actor)


def test_invoice_options_metadata_uses_selected_project_owner_even_when_empty(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice", "create_settlement_invoice")
    grant_operation(ctx.person, "iam.access_finance")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", "self")
    result = services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)
    assert result["items"] == []
    assert result["field_access"]["amount"]["read"] == "full"
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert (
        services.settlement_invoice_options(ctx.actor, project_id=ctx.project.pk)["field_access"][
            "amount"
        ]["read"]
        == "hidden"
    )


def test_cash_history_actor_has_registered_permission(settings):
    from django.contrib.auth.models import Permission
    from tests.test_finance_1030_cash import default_cash_account

    assert "history_actor" in FINANCE_FIELDS["cash"]
    assert Permission.objects.filter(
        content_type__app_label="iam", codename="fin_cash_history_actor_view"
    ).exists()
    ctx = create_settlement_context(settings)
    _, due, *_ = facts(ctx)
    grant(
        ctx,
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
    )
    # Allocated income also writes receipt facts and must name a bank account.
    finance_grants(ctx, "cash", "bank", "receivable", "receipt", "invoice")
    row = services.cash_create_entry(
        ctx.actor, cash_data(due, bank_account_id=default_cash_account().pk)
    )
    assert row["history"][0]["actor_id"] == ctx.actor.pk
    grant_operation(ctx.person, "iam.fin_cash_history_actor_view", effect="deny")
    assert services.cash_entry(ctx.actor, row["id"])["history"][0]["actor_id"] is None


def test_operating_board_finance_permission_does_not_require_workspace(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_operating_finance", "view_operating_value")
    result = services.operating_capabilities(ctx.actor)
    assert result["finance_access"] is False
    assert result["is_finance"] is True
    assert result["can_view"] is True
    assert result["can_view_cash"] is False


def test_invoice_create_capability_requires_field_rights_in_same_project_scope(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice", "create_settlement_invoice", scope="self")
    grant_operation(ctx.person, "iam.access_finance")
    assert (
        services.capabilities(ctx.actor)["operations"]["annotation.create_settlement_invoice"]
        is False
    )


def test_financial_billing_http_keeps_nullable_nested_dto(settings, client):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_invoice")
    row = billing_fact(ctx)
    finance_grants(ctx, "invoice")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    result = client.get(
        "/api/v1/annotation-projects/billing-requests", {"billing_request_id": row.pk}
    )
    assert result.status_code == 200, result.content
    assert result.json()["field_access"]["amount"]["read"] == "hidden"
    assert result.json()["items"][0]["invoice_facts"]["amount"] is None
    assert result.json()["items"][0]["invoice_status"] is None


def test_group_totals_intersect_all_field_owners_but_project_amounts_are_retained(settings):
    from decimal import Decimal
    from types import SimpleNamespace

    from django.utils import timezone

    from modules.annotation.models import AcceptanceBatch, Project, ProjectWorkItem
    from modules.annotation.models.acceptance_groups import (
        AcceptanceApprovalGroup,
        AcceptanceApprovalMember,
        AcceptanceGroupHandoff,
    )
    from modules.annotation.models.settlement import (
        InvoiceAllocation,
        SettlementInvoice,
        SettlementReceivable,
    )

    ctx = create_settlement_context(settings)
    other = Project.objects.create(
        project_code="OTHER-FIELD-PROJECT",
        project_name="其他项目",
        customer=ctx.project.customer,
        requirement=ctx.project.requirement,
        pm=ctx.other_person,
        status="OPERATING",
        is_legacy=False,
    )
    other_batch = AcceptanceBatch.objects.create(
        project=other, sequence=1, title="他人验收", amount="80.00", recorded_by=ctx.actor
    )
    first_request = billing_fact(ctx)
    # Existing single work must no longer qualify after the batch joins a group.
    second_request = billing_fact(
        SimpleNamespace(project=other, batch=other_batch, actor=ctx.actor, person=ctx.other_person)
    )
    group = AcceptanceApprovalGroup.objects.create(
        customer=ctx.project.customer,
        total_amount="180.00",
        approved_by=ctx.actor,
        approved_at=timezone.now(),
        idempotency_key="field-group",
        request_hash="test",
    )
    for batch, request in ((ctx.batch, first_request), (other_batch, second_request)):
        AcceptanceApprovalMember.objects.create(
            group=group,
            batch=batch,
            amount=batch.amount,
            source_event=request.source_event,
            snapshot={
                "project_id": batch.project_id,
                "project_name": batch.project.project_name,
                "project_code": batch.project.project_code,
                "customer_name": ctx.project.customer.customer_name,
                "acceptance_no": request.acceptance_no,
            },
        )
    work = ProjectWorkItem.objects.create(
        project=ctx.project,
        kind="ACCEPTANCE_GROUP_FINANCE",
        audience="FINANCE",
        source_key=f"field-group:{group.pk}",
        title="Group test",
    )
    AcceptanceGroupHandoff.objects.create(group=group, status="READY", finance_work_item=work)
    invoice = SettlementInvoice.objects.create(
        group=group,
        actor=ctx.actor,
        invoice_no="FIELD-GROUP-INV",
        amount="180.00",
        issued_on=timezone.localdate(),
        idempotency_key="field-invoice",
        request_hash="test",
    )
    for batch in (ctx.batch, other_batch):
        line = InvoiceAllocation.objects.create(invoice=invoice, batch=batch, amount=batch.amount)
        SettlementReceivable.objects.create(
            project=batch.project, batch=batch, invoice_allocation=line, amount=batch.amount
        )
    grant(ctx, "view_settlement_invoice", "view_settlement_receivable")
    grant_operation(ctx.person, "iam.access_finance")
    for key, field in FINANCE_FIELDS["invoice"].items():
        if key != "amount":
            for action in field.actions:
                grant_operation(ctx.person, field.code(action))
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", "self")
    detail = services.settlement_invoice_detail(ctx.actor, invoice.pk)
    assert detail["amount"] is None
    assert detail["allocations"][0]["amount"] == "100.00"
    assert detail["allocations"][1]["amount"] is None
    assert (
        services.project_work_items(ctx.actor, category="INVOICE_PENDING")["items"][0][
            "total_amount"
        ]
        is None
    )
    project_detail = services.project_settlement_invoice_detail(
        ctx.actor, ctx.project.pk, invoice.pk
    )
    assert Decimal(project_detail["amount"]) == Decimal("180.00")
    assert services.project_finance_group_detail(ctx.actor, ctx.project.pk, group.pk)[
        "total_amount"
    ] == Decimal("180.00")
    # A merged invoice needs every member inside the invoice ledger scope; since FIN-019 that
    # scope no longer comes from 查看项目, which only opens the project page itself.
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "self", effect="deny")
    with pytest.raises(Http404):
        services.project_settlement_invoice_detail(ctx.actor, other.pk, invoice.pk)
    assert (
        services.project_settlement_receivables(ctx.actor, other.pk)["items"][0]["amount"]
        == "80.00"
    )


def test_project_summary_operation_remains_available_without_finance_workspace(settings):
    ctx = create_settlement_context(settings)
    grant(ctx, "view_settlement_summary")
    result = services.capabilities(ctx.actor)
    assert result["finance_access"] is False
    assert result["operations"]["annotation.view_settlement_summary"] is True
    assert services.project_settlement_summary(ctx.actor, ctx.project.pk)["invoiced_amount"] == 0
