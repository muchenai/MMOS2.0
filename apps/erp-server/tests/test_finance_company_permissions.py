"""Whole-application finance subject scope, redaction and historical preservation."""

import pytest
from django.core.exceptions import PermissionDenied
from tests.finance_test_helpers import grant_finance
from tests.granular_helpers import grant_operation
from tests.granular_settlement_helpers import create_settlement_context
from tests.test_acceptance_v2 import post
from tests.test_billing_application_invoices import billing_scenario as billing_scenario

from modules.annotation import services
from modules.annotation.models import BillingApplication, Project
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.iam.models import PermissionScope

pytestmark = pytest.mark.django_db


def scoped_finance(settings, application, suffix):
    ctx = create_settlement_context(settings, suffix=suffix)
    grant_finance(ctx.person, "invoice")
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    grant_operation(ctx.person, "annotation.create_settlement_invoice")
    Project.objects.filter(
        pk__in=application.members.filter(target_amount__gt=0).values("batch__project_id")
    ).update(pm=ctx.person)
    return ctx


@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
@pytest.mark.parametrize("restriction", ["operation", "field"])
def test_zero_member_cannot_be_ignored_for_company_options_or_confirmation(
    billing_scenario, settings, restriction
):
    _, _, application, _ = billing_scenario
    app = BillingApplication.objects.get(pk=application["id"])
    ctx = scoped_finance(settings, app, "company-zero-" + restriction)
    code = (
        "create_settlement_invoice"
        if restriction == "operation"
        else FINANCE_FIELDS["invoice"]["taxpayer_id"].code("view").split(".", 1)[1]
    )
    PermissionScope.objects.filter(person=ctx.person, permission__codename=code).update(
        scope="self"
    )
    before = (app.version, app.company_id, app.company_confirmed_by_id, app.company_snapshot)
    with pytest.raises(PermissionDenied):
        services.billing_application_companies(ctx.actor, app.pk)
    with pytest.raises(PermissionDenied):
        services.billing_application_confirm_company(
            ctx.actor,
            app.pk,
            {"company_id": app.company_id, "version": app.version, "idempotency_key": "zero-deny"},
        )
    app.refresh_from_db()
    assert (
        app.version,
        app.company_id,
        app.company_confirmed_by_id,
        app.company_snapshot,
    ) == before
    detail = services.billing_application_detail(ctx.actor, app.pk, finance=True)
    assert detail["can_confirm_company"] is False
    if restriction == "field":
        assert detail["field_access"]["taxpayer_id"]["read"] != "full"
        assert detail["taxpayer_id"] != app.company_snapshot["taxpayer_id"]


def test_hiding_confirmation_audit_time_does_not_revoke_confirmed_business_state(
    billing_scenario, settings
):
    _, _, application, _ = billing_scenario
    app = BillingApplication.objects.get(pk=application["id"])
    ctx = scoped_finance(settings, app, "company-hidden-time")
    for key in ("confirmed_at", "confirmed_by_name"):
        code = FINANCE_FIELDS["invoice"][key].code("view").split(".", 1)[1]
        PermissionScope.objects.filter(person=ctx.person, permission__codename=code).delete()
    detail = services.billing_application_detail(ctx.actor, app.pk, finance=True)
    assert detail["company_confirmed_at"] is None
    assert detail["company_confirmed_by_name"] is None
    assert detail["company_confirmed"] is True
    assert detail["can_create_invoice"] is True


def test_historical_billed_application_retains_buyer_without_new_confirmation(billing_scenario):
    _, finance, application, payload = billing_scenario
    response = post(
        finance,
        "/api/v1/annotation-projects/settlement/invoices/from-billing-application",
        payload,
    )
    assert response.status_code == 200, response.content
    app = BillingApplication.objects.get(pk=application["id"])
    invoice_before = app.invoices.values("company_id", "company_snapshot", "invoice_no").get()
    source_before = list(app.members.order_by("pk").values_list("snapshot", flat=True))
    # Pre-migration billed records have no new audit metadata; no invented confirmation.
    BillingApplication.objects.filter(pk=app.pk).update(
        company_confirmed_at=None, company_confirmed_by=None
    )
    detail = finance.get(f"/api/v1/annotation-projects/finance/billing-applications/{app.pk}")
    assert detail.status_code == 200, detail.content
    value = detail.json()
    assert value["customer_full_name"] == app.company_snapshot["full_name"]
    assert value["taxpayer_id"] == app.company_snapshot["taxpayer_id"]
    assert value["can_confirm_company"] is False
    assert value["can_create_invoice"] is False
    assert (
        app.invoices.values("company_id", "company_snapshot", "invoice_no").get() == invoice_before
    )
    assert list(app.members.order_by("pk").values_list("snapshot", flat=True)) == source_before
