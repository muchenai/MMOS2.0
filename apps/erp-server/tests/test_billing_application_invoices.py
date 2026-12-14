import pytest
from pydantic import ValidationError


@pytest.fixture
def billing_scenario(db, settings, tmp_path, request):
    from django.contrib.auth import get_user_model
    from tests.test_acceptance_v2 import BASE, action, invoice_file, post
    from tests.test_billing_applications import accepted_pair, application_payload
    from tests.test_project_review import _actor

    from modules.annotation.models import Project
    from modules.integration.models import FileObject

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    pmo, pm, project, _, rows = accepted_pair()
    third = Project.objects.get(pk=project.pk)
    third.pk = None
    third.project_code += "-THIRD"
    third.project_name += "第三项目"
    third.save(force_insert=True)
    evidence = FileObject.objects.filter(project=project, purpose="EVIDENCE").first()
    evidence.pk = None
    evidence.project = third
    evidence.storage_key += "-third"
    evidence.save(force_insert=True)
    created = post(
        pm,
        BASE,
        {
            "project_id": third.pk,
            "title": "第三项目第一批",
            "delivery_scope": "样本交付",
            "amount": "0.00" if getattr(request, "param", None) == "zero" else "25.00",
            "is_final": False,
            "period_start": "2026-10-01",
            "period_end": "2026-10-08",
            "quantity_description": "100",
            "tax_basis": "EXCLUSIVE",
            "evidence_file_id": evidence.pk,
            "idempotency_key": "third-batch",
        },
    )
    assert created.status_code == 200, created.content
    submitted = action(pm, created.json(), "submit")
    assert submitted.status_code == 200, submitted.content
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200, approved.content
    rows.append(approved.json())
    response = post(
        pmo, "/api/v1/annotation-projects/billing-applications", application_payload(rows)
    )
    assert response.status_code == 200, response.content
    finance = _actor(
        "APPLICATION-FINANCE",
        permissions=(
            "annotation.view_project",
            "annotation.manage_all_projects",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    actor = get_user_model().objects.get(pk=finance.session["_auth_user_id"])
    from modules.annotation import services

    confirmed = services.billing_application_confirm_company(
        actor,
        response.json()["id"],
        {
            "company_id": project.company_id,
            "version": response.json()["version"],
            "idempotency_key": "scenario-confirm",
        },
    )
    file_id = invoice_file(actor, project, settings, tmp_path)
    return (
        pmo,
        finance,
        confirmed,
        {
            "application_id": response.json()["id"],
            "version": confirmed["version"],
            "invoice_no": "APP-INVOICE-1",
            "issued_on": "2026-10-20",
            "invoice_file_id": file_id,
            "idempotency_key": "application-invoice",
        },
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"allocations": []},
        {"amount": "1"},
        {"project_id": 7},
        {"customer_full_name": "另一个买方"},
        {"company_id": 7},
        {"company_snapshot": {"taxpayer_id": "OVERRIDE"}},
    ],
)
def test_invoice_contract_does_not_accept_finance_selection_or_amount(extra):
    from modules.annotation.settlement_schemas import BillingApplicationInvoiceCreate

    with pytest.raises(ValidationError):
        BillingApplicationInvoiceCreate.model_validate(
            {
                "application_id": 1,
                "version": 1,
                "invoice_no": "TEST-ONE",
                "issued_on": "2026-11-10",
                "invoice_file_id": 1,
                "idempotency_key": "test-one",
                **extra,
            }
        )


def test_three_projects_become_one_invoice_and_three_receivables(billing_scenario):
    from decimal import Decimal

    from tests.test_acceptance_v2 import post

    from modules.annotation.models import BillingApplication, ProjectWorkItem
    from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable

    _, finance, app, payload = billing_scenario
    url = "/api/v1/annotation-projects/settlement/invoices/from-billing-application"
    response = post(finance, url, payload)
    assert response.status_code == 200, response.content
    invoice = SettlementInvoice.objects.get()
    assert invoice.billing_application_id == app["id"]
    assert invoice.project_id is None and invoice.group_id is None
    assert invoice.amount == Decimal("175.35")
    assert list(invoice.allocations.order_by("batch_id").values_list("amount", flat=True)) == [
        Decimal("100.25"),
        Decimal("50.10"),
        Decimal("25.00"),
    ]
    assert SettlementReceivable.objects.count() == 3
    assert BillingApplication.objects.get(pk=app["id"]).status == "INVOICED"
    assert ProjectWorkItem.objects.get(kind="BILLING_APPLICATION_FINANCE").status == "DONE"
    repeated = post(finance, url, payload)
    assert repeated.status_code == 200 and repeated.json()["id"] == invoice.pk
    assert SettlementInvoice.objects.count() == 1
    for line in invoice.allocations.select_related("batch"):
        result = finance.get(
            "/api/v1/annotation-projects/settlement/invoices", {"project_id": line.batch.project_id}
        )
        assert result.status_code == 200, result.content
        assert result.json()["count"] == 1


def test_finance_cannot_arrange_or_supply_another_combination(billing_scenario):
    from tests.test_acceptance_v2 import post

    _, finance, app, payload = billing_scenario
    assert (
        post(
            finance,
            "/api/v1/annotation-projects/billing-applications",
            {
                "items": [
                    {"acceptance_id": row["batch_id"], "version": row["version"]}
                    for row in app["members"]
                ],
                "idempotency_key": "finance-cannot-group",
            },
        ).status_code
        == 403
    )
    for extra in (
        {"amount": "1.00"},
        {"allocations": [{"batch_id": app["members"][0]["batch_id"], "amount": "1.00"}]},
    ):
        result = post(
            finance,
            "/api/v1/annotation-projects/settlement/invoices/from-billing-application",
            {**payload, **extra},
        )
        assert result.status_code == 422, result.content


def test_changed_target_blocks_invoice_until_pmo_reconfirms(billing_scenario):
    from decimal import Decimal

    from tests.test_acceptance_v2 import post

    from modules.annotation.models import AcceptanceBillingRequest
    from modules.annotation.models.settlement import SettlementInvoice

    _, finance, app, payload = billing_scenario
    AcceptanceBillingRequest.objects.filter(batch_id=app["members"][0]["batch_id"]).update(
        current_target_amount=Decimal("101.00")
    )
    result = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert result.status_code == 409, result.content
    assert not SettlementInvoice.objects.exists()
    returned = post(
        finance,
        f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/return",
        {"version": app["version"], "reason": "金额已变化", "idempotency_key": "return-changed"},
    )
    assert returned.status_code == 200, returned.content
    assert returned.json()["status"] == "RETURNED"


def test_reversal_retains_original_composition_and_returns_to_pmo(billing_scenario):
    from tests.test_acceptance_v2 import post

    from modules.annotation.models import BillingApplication, BillingApplicationMember

    _, finance, app, payload = billing_scenario
    created = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    invoice = created.json()
    result = post(
        finance,
        f"/api/v1/annotation-projects/settlement/invoices/{invoice['id']}/reverse",
        {
            "version": invoice["version"],
            "reason": "整票冲销",
            "evidence_url": "https://example.com/reversal",
        },
    )
    assert result.status_code == 200, result.content
    assert BillingApplication.objects.get(pk=app["id"]).status == "RETURNED"
    assert (
        BillingApplicationMember.objects.filter(application_id=app["id"], active=False).count() == 3
    )


def finance_plan_actor(settings):
    from tests.finance_test_helpers import grant_finance
    from tests.granular_helpers import grant_operation
    from tests.granular_settlement_helpers import create_settlement_context

    ctx = create_settlement_context(settings, suffix="finance-plan-fields")
    grant_finance(ctx.person, "invoice")
    for operation in ("annotation.view_settlement_invoice", "annotation.create_settlement_invoice"):
        grant_operation(ctx.person, operation)
    return ctx


def test_existing_buyer_plan_requires_current_taxpayer_field_access(billing_scenario, settings):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.iam.finance_field_catalog import FINANCE_FIELDS
    from modules.iam.models import PermissionScope

    _, _, app, _ = billing_scenario
    ctx = finance_plan_actor(settings)
    command = "finance.billing-application.confirm-company"
    params = {
        "application_id": app["id"],
        "version": app["version"],
        "company_id": app["company_id"],
    }
    preview = services.cli_sensitive_preview(ctx.actor, command, params)
    assert preview.impact["buyer"]["taxpayer_id"]
    code = FINANCE_FIELDS["invoice"]["taxpayer_id"].code("view").split(".", 1)[1]
    PermissionScope.objects.get(person=ctx.person, permission__codename=code).delete()
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_authorize_plan(
            ctx.actor, command, params, preview.bindings, preview.impact
        )
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(ctx.actor, command, params)


def test_invoice_requires_readable_amount_even_if_other_invoice_fields_editable(
    billing_scenario, settings
):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.annotation.models.settlement import SettlementInvoice
    from modules.iam.finance_field_catalog import FINANCE_FIELDS
    from modules.iam.models import PermissionScope

    _, _, _, payload = billing_scenario
    ctx = finance_plan_actor(settings)
    command = "billing-application.invoice.create"
    params = {key: value for key, value in payload.items() if key != "idempotency_key"}
    preview = services.cli_sensitive_preview(ctx.actor, command, params)
    code = FINANCE_FIELDS["invoice"]["amount"].code("view").split(".", 1)[1]
    PermissionScope.objects.filter(person=ctx.person, permission__codename=code).delete()
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(ctx.actor, command, params)
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_authorize_plan(
            ctx.actor, command, params, preview.bindings, preview.impact
        )
    with pytest.raises(PermissionDenied):
        services.create_billing_application_invoice(ctx.actor, payload)
    assert not SettlementInvoice.objects.exists()


@pytest.mark.parametrize("billing_scenario", ["zero"], indirect=True)
def test_zero_member_participates_in_invoice_header_field_permissions(billing_scenario, settings):
    from tests.finance_test_helpers import grant_finance
    from tests.granular_helpers import grant_operation
    from tests.granular_settlement_helpers import create_settlement_context
    from tests.test_acceptance_v2 import post

    from modules.annotation import services
    from modules.annotation.models import BillingApplicationMember, Project
    from modules.iam.finance_field_catalog import FINANCE_FIELDS
    from modules.iam.models import PermissionScope

    _, finance, app, payload = billing_scenario
    created = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    ctx = create_settlement_context(settings, suffix="zero-member-owner")
    grant_finance(ctx.person, "invoice")
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    positive_projects = BillingApplicationMember.objects.filter(
        application_id=app["id"], target_amount__gt=0
    ).values_list("batch__project_id", flat=True)
    Project.objects.filter(pk__in=positive_projects).update(pm=ctx.person)
    code = FINANCE_FIELDS["invoice"]["invoice_no"].code("view").split(".", 1)[1]
    PermissionScope.objects.filter(person=ctx.person, permission__codename=code).update(
        scope="self"
    )
    detail = services.settlement_invoice_detail(ctx.actor, created.json()["id"])
    assert detail["invoice_no"] is None
    assert detail["field_access"]["invoice_no"]["read"] == "hidden"


def test_paid_application_does_not_reserve_later_approved_balance(billing_scenario):
    from decimal import Decimal

    from tests.test_acceptance_v2 import post

    from modules.annotation.models import (
        AcceptanceBatch,
        AcceptanceBillingRequest,
        BillingApplicationMember,
    )

    pmo, finance, app, payload = billing_scenario
    created = post(
        finance, "/api/v1/annotation-projects/settlement/invoices/from-billing-application", payload
    )
    assert created.status_code == 200, created.content
    assert not BillingApplicationMember.objects.filter(
        application_id=app["id"], active=True
    ).exists()
    batch_id = app["members"][0]["batch_id"]
    AcceptanceBillingRequest.objects.filter(batch_id=batch_id).update(
        current_target_amount=Decimal("120.25"), status="PENDING"
    )
    batch = AcceptanceBatch.objects.get(pk=batch_id)
    response = post(
        pmo,
        "/api/v1/annotation-projects/billing-applications",
        {
            "items": [{"acceptance_id": batch_id, "version": batch.version}],
            "idempotency_key": "remainder-after-amendment",
        },
    )
    assert response.status_code == 200, response.content
    assert Decimal(response.json()["total_amount"]) == Decimal("20.00")


@pytest.mark.parametrize("field", ["quantity", "unit_price"])
@pytest.mark.parametrize("bad_value", ["0", "0.0000", "-1", "001", "100000000000000", "1.12345"])
def test_invoice_schema_rejects_non_positive_or_oversized_measure(field, bad_value):
    from modules.annotation.settlement_schemas import BillingApplicationInvoiceCreate

    with pytest.raises(ValidationError):
        BillingApplicationInvoiceCreate.model_validate(
            {
                "application_id": 1,
                "version": 1,
                "invoice_no": "TEST-MEASURE",
                "issued_on": "2026-11-10",
                "invoice_file_id": 1,
                "idempotency_key": "test-measure",
                field: bad_value,
            }
        )


def test_invoice_schema_accepts_positive_trimmed_measure():
    from decimal import Decimal

    from modules.annotation.settlement_schemas import BillingApplicationInvoiceCreate

    parsed = BillingApplicationInvoiceCreate.model_validate(
        {
            "application_id": 1,
            "version": 1,
            "invoice_no": "TEST-MEASURE-OK",
            "issued_on": "2026-11-10",
            "invoice_file_id": 1,
            "idempotency_key": "test-measure-ok",
            "quantity": " 10.2500 ",
            "unit_price": "99999999999999.9999",
        }
    )
    assert parsed.quantity == Decimal("10.2500")
    assert parsed.unit_price == Decimal("99999999999999.9999")
