"""CLI contracts retain current finance rules after integration."""

import pytest
from tests.test_billing_application_invoices import billing_scenario as billing_scenario

from modules.annotation import cli_finance, cli_sensitive


def test_retired_invoice_entrypoints_are_discoverable_but_disabled():
    retired = {
        "settlement.invoice.create",
        "settlement.group-invoice.create",
        "settlement.group.complete-zero",
        "settlement.billing-request.complete-zero",
    }
    specs = {
        spec.command_id: spec for spec in (*cli_finance.operations(), *cli_sensitive.operations())
    }
    assert all(specs[key].availability == "not_enabled" for key in retired)


def test_income_contract_accepts_bank_and_transaction_reference():
    fields = cli_finance.INPUTS["settlement.income.create"].model_fields
    assert {"bank_account_id", "transaction_reference", "reference_scope"} <= fields.keys()
    assert (
        "bank_account_id" in cli_finance.INPUTS["settlement.invoice.register-receipt"].model_fields
    )


@pytest.mark.parametrize(
    "name", ["CliSettlementInvoiceOut", "CliSettlementReceiptOut", "CliSettlementReceivableOut"]
)
def test_financial_contracts_accept_hidden_values(name):
    from modules.annotation import cli_schemas

    schema = getattr(cli_schemas, name)
    for key in ("amount", "status"):
        field = schema.model_fields.get(key)
        if field is not None:
            assert field.default is None, (name, key)


def test_application_update_accepts_explicit_company():
    from modules.annotation.cli_writes import ApplicationUpdateInput

    assert (
        ApplicationUpdateInput.model_validate({"id": 1, "version": 1, "company_id": 3}).company_id
        == 3
    )


@pytest.mark.django_db
def test_income_receipt_rechecks_field_visibility(settings):
    from django.utils import timezone
    from tests.test_finance_1030_cash import default_cash_account

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant_cash

    ctx = create_settlement_context(settings)
    _, debt, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    reference, _ = services.cli_finance_execute_prepared(
        ctx.actor,
        "settlement.income.create",
        {
            "bank_account_id": default_cash_account().pk,
            "business_date": str(timezone.localdate()),
            "payer": "synthetic",
            "summary": "synthetic",
            "income": "1.00",
            "allocations": [{"receivable_id": debt.pk, "amount": "1.00"}],
        },
        key="visibility",
        prepared=None,
    )
    grant_operation(ctx.person, "iam.fin_cash_income_view", effect="deny")
    output = cli_finance.result(ctx.actor, "settlement.income.create", reference)
    assert output["income"] is None


@pytest.mark.django_db
def test_preview_rejects_hidden_income_edit_before_balance_checks(settings):
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone
    from tests.test_finance_1030_cash import default_cash_account

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant_cash

    ctx = create_settlement_context(settings)
    _, debt, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    grant_operation(ctx.person, "iam.fin_cash_income_edit", effect="deny")
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(
            ctx.actor,
            "settlement.income.create",
            {
                "bank_account_id": default_cash_account().pk,
                "business_date": str(timezone.localdate()),
                "payer": "synthetic",
                "summary": "synthetic",
                "income": "999999.00",
                "allocations": [{"receivable_id": debt.pk, "amount": "999999.00"}],
            },
        )


@pytest.mark.django_db
def test_cumulative_preview_requires_income_edit_before_amount_validation(settings):
    from django.core.exceptions import PermissionDenied
    from django.utils import timezone
    from tests.test_finance_1030_cash import default_cash_account

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant_cash

    ctx = create_settlement_context(settings)
    invoice, debt, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    grant_operation(ctx.person, "iam.fin_cash_income_edit", effect="deny")
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(
            ctx.actor,
            "settlement.invoice.register-receipt",
            {
                "invoice_id": invoice.pk,
                "version": invoice.version,
                "bank_account_id": default_cash_account().pk,
                "received_on": str(timezone.localdate()),
                "payer": "synthetic",
                "summary": "synthetic",
                "cumulative_amount": "999999.00",
                "allocations": [{"receivable_id": debt.pk, "amount": "999999.00"}],
            },
        )


@pytest.fixture
def reverse_context(settings):
    from granular_settlement_helpers import create_settlement_context
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant

    ctx = create_settlement_context(settings)
    ctx.invoice, ctx.debt, _, ctx.receipt_allocation = facts(ctx)
    grant(ctx, "view_settlement_invoice", "reverse_settlement_invoice")
    finance_grants(ctx, "invoice")
    return ctx


def _reverse_params(invoice):
    return {
        "invoice_id": invoice.pk,
        "version": invoice.version,
        "reason": "合成测试冲销",
        "evidence_url": "https://example.com/reversal",
    }


def _invoice_shape(ctx, shape):
    from django.utils import timezone

    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceApprovalMember,
        AcceptanceBillingRequest,
        AcceptanceEvent,
        AcceptanceGroupHandoff,
        BillingApplication,
        BillingApplicationMember,
    )

    if shape == "group":
        group = AcceptanceApprovalGroup.objects.create(
            customer=ctx.project.customer,
            total_amount=ctx.invoice.amount,
            approved_by=ctx.actor,
            approved_at=timezone.now(),
            idempotency_key="compat-group",
            request_hash="seed",
        )
        event = AcceptanceEvent.objects.create(
            batch=ctx.batch, action="APPROVE", recorded_by=ctx.actor
        )
        AcceptanceApprovalMember.objects.create(
            group=group,
            batch=ctx.batch,
            amount=ctx.invoice.amount,
            snapshot={},
            source_event=event,
        )
        AcceptanceGroupHandoff.objects.create(group=group, status="READY")
        ctx.invoice.group = group
        ctx.invoice.project = None
    elif shape == "application":
        application = BillingApplication.objects.create(
            customer=ctx.project.customer,
            total_amount=ctx.invoice.amount,
            submitted_by=ctx.actor,
            status="INVOICED",
            idempotency_key="compat-app",
            request_hash="seed",
        )
        request = AcceptanceBillingRequest.objects.create(
            project=ctx.project,
            batch=ctx.batch,
            customer=ctx.project.customer,
            pm=ctx.person,
            amount=ctx.invoice.amount,
            approved_at=timezone.now(),
            created_by=ctx.actor,
            source_event=AcceptanceEvent.objects.create(
                batch=ctx.batch, action="APPROVE", recorded_by=ctx.actor
            ),
        )
        BillingApplicationMember.objects.create(
            application=application,
            batch=ctx.batch,
            billing_request=request,
            target_amount=ctx.invoice.amount,
            snapshot={},
        )
        ctx.invoice.billing_application = application
        ctx.invoice.project = None
    ctx.invoice.save()


@pytest.mark.django_db
@pytest.mark.parametrize("shape", ["project", "group", "application"])
@pytest.mark.parametrize("field", ["reason", "reversal_evidence_url"])
def test_reverse_preview_checks_fields_before_paid_status(reverse_context, shape, field):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import grant_operation
    from modules.annotation import services

    ctx = reverse_context
    _invoice_shape(ctx, shape)
    grant_operation(ctx.person, f"iam.fin_invoice_{field}_edit", effect="deny")
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(
            ctx.actor, "settlement.invoice.reverse", _reverse_params(ctx.invoice)
        )


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["application", "member"])
def test_application_reverse_preview_binds_application_and_members(reverse_context, change):
    from modules.annotation import services

    ctx = reverse_context
    ctx.receipt_allocation.status = "REVERSED"
    ctx.receipt_allocation.save()
    _invoice_shape(ctx, "application")
    before = services.cli_sensitive_preview(
        ctx.actor, "settlement.invoice.reverse", _reverse_params(ctx.invoice)
    )
    if change == "application":
        application = ctx.invoice.billing_application
        application.version += 1
        application.save()
    else:
        ctx.invoice.billing_application.members.update(active=False)
    after = services.cli_sensitive_preview(
        ctx.actor, "settlement.invoice.reverse", _reverse_params(ctx.invoice)
    )
    assert before.bindings != after.bindings
    assert after.impact["project_ids"] == [ctx.project.pk]


@pytest.mark.django_db
def test_income_result_deducts_returned_unallocated_cash(settings):
    from django.utils import timezone
    from tests.test_finance_1030_cash import default_cash_account

    from granular_helpers import grant_operation
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.annotation.models.cash_journal import CashJournalEntry
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant_cash

    ctx = create_settlement_context(settings)
    _, debt, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "bank", "invoice", "receipt", "receivable")
    reference, _ = services.cli_finance_execute_prepared(
        ctx.actor,
        "settlement.income.create",
        {
            "bank_account_id": default_cash_account().pk,
            "business_date": str(timezone.localdate()),
            "payer": "synthetic",
            "summary": "synthetic",
            "income": "100.00",
            "allocations": [{"receivable_id": debt.pk, "amount": "60.00"}],
        },
        key="return-balance",
        prepared=None,
    )
    CashJournalEntry.objects.create(
        original_entry_id=reference["cash_entry_id"],
        business_date=timezone.localdate(),
        summary="退回未分配收入",
        expense="40.00",
        created_by=ctx.actor,
        idempotency_key="return-unallocated",
        request_hash="seed",
        source_kind="MANUAL",
        inclusion_state="POSTED",
    )
    result = cli_finance.result(ctx.actor, "settlement.income.create", reference)
    assert result["unallocated"] == "0.00"
    grant_operation(ctx.person, "iam.fin_cash_unallocated_amount_view", effect="deny")
    assert (
        cli_finance.result(ctx.actor, "settlement.income.create", reference)["unallocated"] is None
    )


@pytest.mark.django_db
def test_income_append_preview_rejects_return_entries(settings):
    from django.utils import timezone
    from ninja.errors import HttpError

    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.annotation.models.cash_journal import CashJournalEntry
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import facts, grant_cash

    ctx = create_settlement_context(settings)
    _, debt, *_ = facts(ctx)
    grant_cash(ctx)
    finance_grants(ctx, "cash", "invoice", "receipt", "receivable")
    original = CashJournalEntry.objects.create(
        business_date=timezone.localdate(),
        summary="original",
        expense="10.00",
        created_by=ctx.actor,
        idempotency_key="original",
        request_hash="seed",
        source_kind="MANUAL",
        inclusion_state="POSTED",
    )
    returned = CashJournalEntry.objects.create(
        original_entry=original,
        business_date=timezone.localdate(),
        summary="returned",
        income="10.00",
        created_by=ctx.actor,
        idempotency_key="returned",
        request_hash="seed",
        source_kind="MANUAL",
        inclusion_state="POSTED",
    )
    with pytest.raises(HttpError, match="仅支持已核对的有效实际收入"):
        services.cli_sensitive_preview(
            ctx.actor,
            "settlement.income.allocate",
            {
                "cash_entry_id": returned.pk,
                "version": returned.version,
                "allocations": [{"receivable_id": debt.pk, "amount": "1.00"}],
            },
        )


@pytest.mark.django_db
@pytest.mark.parametrize("billing_scenario", [None, "zero"], indirect=True)
def test_pmo_invoice_plan_executes_and_replays(client, billing_scenario, settings):
    from django.contrib.auth import get_user_model
    from tests.test_cli_auth import pair, post

    from modules.annotation.models import BillingApplication, SettlementInvoice

    settings.MMOS_CLI_INSTANCE_ID = "compat-instance"
    _, finance, application, payload = billing_scenario
    created = post(
        finance,
        "/api/v1/annotation-projects/settlement/invoices/from-billing-application",
        payload,
    )
    assert created.status_code == 200, created.content
    invoice = SettlementInvoice.objects.get(pk=created.json()["id"])
    assert invoice.project_id is None and invoice.group_id is None
    _, tokens = pair(client, finance, ["settlement:invoice:reverse"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    root = "/api/v1/assistant/plans"
    response = post(
        client,
        root,
        {
            "command_id": "settlement.invoice.reverse",
            "operation_revision": "1",
            "params": _reverse_params(invoice),
        },
        **headers,
    )
    assert response.status_code == 200, response.content
    plan = response.json()["data"]
    actor = get_user_model().objects.get(pk=finance.session["_auth_user_id"])
    from modules.annotation import services

    preview = services.cli_sensitive_preview(
        actor, "settlement.invoice.reverse", _reverse_params(invoice)
    )
    assert len(preview.impact["project_ids"]) == 3
    assert post(finance, root + f"/{plan['id']}/confirmation", {}).status_code == 200
    executed = post(
        client,
        root + f"/{plan['id']}/execute",
        {
            "idempotency_key": "pmo-reverse",
        },
        **headers,
    )
    assert executed.status_code == 200, executed.content
    replay = post(
        client,
        root + f"/{plan['id']}/execute",
        {
            "idempotency_key": "pmo-reverse",
        },
        **headers,
    )
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == executed.json()["data"]
    invoice.refresh_from_db()
    assert invoice.status == "REVERSED" and invoice.version == 2
    assert BillingApplication.objects.get(pk=application["id"]).status == "RETURNED"
    assert not invoice.billing_application.members.filter(active=True).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
@pytest.mark.parametrize("permission", ["fin_invoice_reason_edit", "reverse_settlement_invoice"])
@pytest.mark.parametrize("lock", [False, True])
def test_pmo_reverse_requires_zero_member_permissions(billing_scenario, settings, permission, lock):
    from django.core.exceptions import PermissionDenied
    from tests.test_cli_auth import post

    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.annotation.models import BillingApplicationMember, Project, SettlementInvoice
    from modules.iam.models import PermissionScope
    from test_finance_annotation_fields import finance_grants
    from test_granular_settlement import grant

    _, finance, application, payload = billing_scenario
    created = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    invoice = SettlementInvoice.objects.get(pk=created.json()["id"])
    ctx = create_settlement_context(settings, suffix="reverse-zero")
    finance_grants(ctx, "invoice")
    grant(ctx, "view_settlement_invoice", "reverse_settlement_invoice")
    positives = BillingApplicationMember.objects.filter(
        application_id=application["id"], target_amount__gt=0
    ).values_list("batch__project_id", flat=True)
    Project.objects.filter(pk__in=positives).update(pm=ctx.person)
    PermissionScope.objects.filter(person=ctx.person, permission__codename=permission).update(
        scope="self"
    )
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(
            ctx.actor, "settlement.invoice.reverse", _reverse_params(invoice), lock=lock
        )


@pytest.mark.django_db
@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
def test_pmo_reverse_binds_zero_member_financial_state(billing_scenario):
    from django.contrib.auth import get_user_model
    from tests.test_cli_auth import post

    from modules.annotation import services
    from modules.annotation.models import AcceptanceBillingRequest, SettlementInvoice

    _, finance, _, payload = billing_scenario
    created = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    invoice = SettlementInvoice.objects.get(pk=created.json()["id"])
    actor = get_user_model().objects.get(pk=finance.session["_auth_user_id"])
    first = services.cli_sensitive_preview(
        actor, "settlement.invoice.reverse", _reverse_params(invoice)
    )
    zero = invoice.billing_application.members.get(target_amount=0)
    AcceptanceBillingRequest.objects.filter(pk=zero.billing_request_id).update(
        current_target_amount=1
    )
    second = services.cli_sensitive_preview(
        actor, "settlement.invoice.reverse", _reverse_params(invoice)
    )
    assert first.bindings != second.bindings
