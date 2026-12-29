"""开票、回款台账与「查看项目」解绑（FIN-019，2026-12-28 产品口径）。

财务菜单的开票、回款台账、详情、登记、冲销和分配只按结算权限自身的范围判断；
项目详情里的财务页签、项目财务汇总和开票申请仍以项目可见为前提。
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404

from finance_test_helpers import grant_finance
from granular_settlement_helpers import create_settlement_context
from modules.annotation import cli_finance_extra, services
from modules.annotation.use_cases.access import capabilities
from modules.assistant import services as assistant
from modules.iam.models import PermissionScope
from test_granular_settlement import facts, grant, reverse_data

pytestmark = pytest.mark.django_db

LEDGER_READS = ("view_settlement_invoice", "view_settlement_receipt", "view_settlement_receivable")


def finance_without_project_read(settings):
    ctx = create_settlement_context(settings, suffix="no-project-read")
    PermissionScope.objects.filter(person=ctx.person, permission__codename="view_project").delete()
    grant_finance(ctx.person, "cash", "invoice", "receipt", "receivable")
    return ctx


def test_ledgers_and_details_load_without_project_read(settings):
    ctx = finance_without_project_read(settings)
    invoice, due, receipt, _ = facts(ctx)
    grant(ctx, *LEDGER_READS)
    assert services.settlement_invoices(ctx.actor)["count"] == 1
    assert services.settlement_invoices(ctx.actor, project_id=ctx.project.pk)["count"] == 1
    assert (
        services.settlement_invoice_detail(ctx.actor, invoice.pk)["invoice_no"]
        == invoice.invoice_no
    )
    assert services.settlement_receipts(ctx.actor)["count"] == 1
    assert (
        services.settlement_receipt_detail(ctx.actor, receipt.pk)["reference"] == receipt.reference
    )
    assert services.settlement_receivables(ctx.actor)["items"][0]["id"] == due.pk


def test_project_pages_still_require_project_read(settings):
    ctx = finance_without_project_read(settings)
    facts(ctx)
    grant(ctx, *LEDGER_READS, "view_settlement_summary")
    with pytest.raises((PermissionDenied, Http404)):
        services.project_settlement_invoices(ctx.actor, ctx.project.pk)
    with pytest.raises((PermissionDenied, Http404)):
        services.project_settlement_summary(ctx.actor, ctx.project.pk)


def test_cli_reads_intersect_project_and_ledger_scopes(settings):
    ctx = finance_without_project_read(settings)
    invoice, _, receipt, _ = facts(ctx)
    grant(ctx, *LEDGER_READS, "create_settlement_invoice", "allocate_settlement_receipt")
    request = SimpleNamespace(
        request_id=str(uuid4()),
        auth=SimpleNamespace(scopes=["settlement:read"], pk=uuid4(), actor=ctx.actor),
    )
    params = {"invoice_id": invoice.pk}
    with pytest.raises(PermissionDenied):
        assistant.invoke(request, "settlement.invoices.get", params, None)
    with pytest.raises(PermissionDenied):
        cli_finance_extra.cli_read(ctx.actor, "settlement.invoices.get", params)
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_result(ctx.actor, "billing-application.invoice.create", params)
    with pytest.raises(PermissionDenied):
        services.cli_read(ctx.actor, "settlement.receipts.get", {"receipt_id": receipt.pk})
    for command in ("settlement.invoice-options", "settlement.allocation-options"):
        with pytest.raises(PermissionDenied):
            services.cli_read(ctx.actor, command, {"project_id": ctx.project.pk})
    for command in (
        "settlement.invoices.summary",
        "settlement.receipts.summary",
        "settlement.receivables.summary",
        "settlement.receivables.aging",
        "settlement.billing-trend",
    ):
        with pytest.raises(PermissionDenied):
            services.cli_read(ctx.actor, command, {})
    assert services.settlement_invoice_detail(ctx.actor, invoice.pk)["id"] == invoice.pk

    (project_read,) = grant(ctx, "view_project", scope="self")
    commands = ("settlement.invoices", "settlement.receipts", "settlement.receivables")
    for command in commands:
        assert services.cli_read(ctx.actor, command, {})["count"] == 1
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    for command in commands:
        assert services.cli_read(ctx.actor, command, {})["count"] == 0
    with pytest.raises(Http404):
        assistant.invoke(request, "settlement.invoices.get", params, None)
    project_read.scope = "all"
    project_read.save(update_fields=["scope"])
    assert assistant.invoke(request, "settlement.invoices.get", params, None)["id"] == invoice.pk


def test_settlement_scope_alone_limits_the_ledger(settings):
    ctx = finance_without_project_read(settings)
    invoice = facts(ctx)[0]
    grant(ctx, "view_settlement_invoice", scope="self")
    assert services.settlement_invoices(ctx.actor)["count"] == 1
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert services.settlement_invoices(ctx.actor)["count"] == 0
    with pytest.raises(Http404):
        services.settlement_invoice_detail(ctx.actor, invoice.pk)
    with pytest.raises(Http404):
        services.settlement_invoices(ctx.actor, project_id=ctx.project.pk)


def test_no_settlement_read_still_denies_the_ledger(settings):
    ctx = finance_without_project_read(settings)
    facts(ctx)
    with pytest.raises(PermissionDenied):
        services.settlement_invoices(ctx.actor)


def test_invoice_summary_withholds_pending_billing_without_project_read(settings):
    ctx = finance_without_project_read(settings)
    facts(ctx)
    grant(ctx, "view_settlement_invoice")
    summary = services.settlement_invoice_summary(ctx.actor)
    assert summary["pending_amount"] is None
    assert summary["month_issued_amount"] is not None


def test_invoice_reversal_works_without_project_read(settings):
    ctx = finance_without_project_read(settings)
    invoice, _, _, allocation = facts(ctx)
    allocation.status = "REVERSED"
    allocation.save(update_fields=["status"])
    grant(ctx, "view_settlement_invoice", "reverse_settlement_invoice")
    reference = {"invoice_id": invoice.pk}
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_result(ctx.actor, "settlement.invoice.reverse", reference)
    with pytest.raises(PermissionDenied):
        services.cli_finance_execute_prepared(
            ctx.actor,
            "settlement.invoice.reverse",
            reference | reverse_data(),
            key="reverse",
            prepared=None,
        )
    invoice.refresh_from_db()
    assert invoice.status == "ISSUED"
    assert services.settlement_invoices(ctx.actor)["items"][0]["can_reverse"] is True
    services.settlement_reverse_invoice(ctx.actor, invoice.pk, reverse_data())
    invoice.refresh_from_db()
    assert invoice.status == "REVERSED"


def test_capabilities_offer_the_ledgers_without_project_read(settings):
    ctx = finance_without_project_read(settings)
    grant(ctx, *LEDGER_READS)
    operations = capabilities(ctx.actor)["operations"]
    assert operations["annotation.view_project"] is False
    for code in LEDGER_READS:
        assert operations["annotation." + code] is True
