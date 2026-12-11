"""从旧命令推荐的正式入口办理，核对业务记录、文件、重放和回执。"""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from tests.test_acceptance_v2 import action, invoice_file, setup_v2
from tests.test_billing_applications import accepted_pair, application_payload
from tests.test_cli_auth import pair, post
from tests.test_cli_plans import confirm, execute
from tests.test_project_review import _actor
from tests.test_quotation_signing import local_files as local_files
from tests.test_quotation_signing import signing_quote, upload_signing

from modules.annotation import services
from modules.annotation.models import AcceptanceBillingRequest, BillingApplication, ProjectSigning
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable
from modules.assistant.models import CommandExecution, CommandPlan
from modules.assistant.services import command_specs
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
ROOT = "/api/v1/assistant"


@pytest.fixture(autouse=True)
def cli_instance(settings):
    settings.MMOS_CLI_INSTANCE_ID = "replacement-workflows"
    cache.clear()


def data(response):
    assert response.status_code == 200, response.content
    return response.json()["data"]


def grant(client, browser, *commands):
    specs = command_specs()
    _, tokens = pair(client, browser, sorted({specs[command].scope for command in commands}))
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def submit_application(client, pmo, rows):
    command = "billing-application.create"
    headers = grant(client, pmo, command)
    params = application_payload(rows)
    body = {
        "operation_revision": command_specs()[command].operation_revision,
        "params": params,
        "idempotency_key": params["idempotency_key"],
    }
    url = f"{ROOT}/commands/{command}/invoke"
    application = data(post(client, url, body, **headers))
    assert data(post(client, url, body, **headers))["id"] == application["id"]
    assert BillingApplication.objects.count() == 1
    return application


def request_plan(client, headers, command, params):
    body = {
        "command_id": command,
        "operation_revision": command_specs()[command].operation_revision,
        "params": params,
    }
    return post(client, f"{ROOT}/plans", body, **headers)


def execute_and_replay(
    client,
    browser,
    headers,
    command,
    params,
    *,
    result_id="id",
    key="verify-once",
    expected_impact=None,
):
    plan = data(request_plan(client, headers, command, params))
    confirmed = data(confirm(browser, plan))
    assert confirmed["status"] == "CONFIRMED"
    for field, expected in (expected_impact or {}).items():
        assert confirmed["impact"][field] == expected
    first = data(execute(client, headers, plan, key))
    replay = data(execute(client, headers, plan, key))
    lookup = {"command_id": command, "idempotency_key": key}
    receipt = data(post(client, f"{ROOT}/executions/lookup", lookup, **headers))
    assert receipt["status"] == "SUCCEEDED"
    assert receipt["execution_id"] == str(CommandExecution.objects.get(**lookup).pk)
    assert replay[result_id] == first[result_id] == receipt["result"][result_id]
    return first


def test_confirm_buyer_then_invoice_accepted_batches(client, settings, tmp_path):
    pmo, _, project, _, rows = accepted_pair()
    application = submit_application(client, pmo, rows)
    assert application["company_confirmed"] is False
    finance = _actor(
        "CLI-INVOICE-FINANCE",
        permissions=(
            "annotation.view_project",
            "annotation.manage_all_projects",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    actor = get_user_model().objects.get(pk=finance.session["_auth_user_id"])
    confirm_company = "finance.billing-application.confirm-company"
    create_invoice = "billing-application.invoice.create"
    headers = grant(client, finance, confirm_company, create_invoice)
    confirmed = execute_and_replay(
        client,
        finance,
        headers,
        confirm_company,
        {
            "application_id": application["id"],
            "version": application["version"],
            "company_id": project.company_id,
        },
    )
    assert confirmed["company_confirmed"] and confirmed["version"] == application["version"] + 1
    app = BillingApplication.objects.get(pk=application["id"])
    assert app.company_confirmed_by_id == actor.pk and app.company_confirmed_at is not None
    assert app.history.filter(action="COMPANY_CONFIRMED").count() == 1
    file_id = invoice_file(actor, project, settings, tmp_path)
    result = execute_and_replay(
        client,
        finance,
        headers,
        create_invoice,
        {
            "application_id": app.pk,
            "version": confirmed["version"],
            "invoice_no": "CLI-APPLICATION-1",
            "issued_on": "2026-10-20",
            "invoice_file_id": file_id,
        },
    )
    invoice = SettlementInvoice.objects.get(billing_application=app)
    assert invoice.pk == result["id"] and invoice.invoice_file_id == file_id
    assert invoice.amount == Decimal("150.35") and invoice.company_id == project.company_id
    assert SettlementReceivable.objects.filter(invoice_allocation__invoice=invoice).count() == 2
    app.refresh_from_db()
    assert app.status == "INVOICED"


@pytest.mark.parametrize(
    "already_confirmed", [False, True], ids=["before-confirm", "before-execute"]
)
def test_changed_buyer_requires_a_new_plan(client, already_confirmed):
    finance, _, project, _, rows = accepted_pair()
    application = submit_application(client, finance, rows)
    app = BillingApplication.objects.get(pk=application["id"])
    original_snapshot = app.company_snapshot
    command = "finance.billing-application.confirm-company"
    headers = grant(client, finance, command)
    company = project.company
    params = {"application_id": app.pk, "version": app.version, "company_id": company.pk}
    plan = data(request_plan(client, headers, command, params))
    buyer = plan["impact"]["buyer"]
    assert buyer["payment_terms_days"] == company.payment_terms_days
    assert buyer["customer_full_name"] == company.full_name
    assert buyer["taxpayer_id"] == company.taxpayer_id
    if already_confirmed:
        assert data(confirm(finance, plan))["impact"]["buyer"] == buyer

    editor = _actor("CLI-COMPANY-EDITOR", admin=True)
    actor = get_user_model().objects.get(pk=editor.session["_auth_user_id"])
    new_terms = 45 if company.payment_terms_days != 45 else 30
    services.save_customer_company(
        actor, {"version": company.version, "payment_terms_days": new_terms}, company_id=company.pk
    )
    response = (
        execute(client, headers, plan, "stale-buyer")
        if already_confirmed
        else confirm(finance, plan)
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"
    assert bool(CommandPlan.objects.get(pk=plan["id"]).confirmed_at) is already_confirmed
    app.refresh_from_db()
    assert app.version == application["version"] and app.company_snapshot == original_snapshot
    assert not app.company_confirmed and not app.history.filter(action="COMPANY_CONFIRMED").exists()
    assert not CommandExecution.objects.filter(command_id=command).exists()
    fresh = data(request_plan(client, headers, command, params))
    assert fresh["impact"]["buyer"]["payment_terms_days"] == new_terms


@pytest.mark.parametrize(
    "command", ["finance.billing-application.complete-zero", "billing-application.invoice.create"]
)
def test_positive_application_needs_buyer_before_invoicing_and_cannot_close_as_zero(
    client, settings, tmp_path, command
):
    finance, _, project, _, rows = accepted_pair()
    app = submit_application(client, finance, rows)
    params = {"application_id": app["id"], "version": app["version"]}
    if command == "finance.billing-application.complete-zero":
        params["reason"] = "核对是否需要开票"
    else:
        actor = get_user_model().objects.get(pk=finance.session["_auth_user_id"])
        params.update(
            invoice_no="PENDING-BUYER",
            issued_on="2026-10-20",
            invoice_file_id=invoice_file(actor, project, settings, tmp_path),
        )
    response = request_plan(client, grant(client, finance, command), command, params)
    assert response.status_code == 409, response.content
    assert not CommandPlan.objects.filter(command_id=command).exists()
    assert not SettlementInvoice.objects.exists()


def test_complete_all_zero_application_without_an_invoice(client):
    pmo, pm, _, row, _ = setup_v2(amount="0.00")
    submitted = action(pm, row, "submit")
    assert submitted.status_code == 200
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200
    application = submit_application(client, pmo, [approved.json()])
    command = "finance.billing-application.complete-zero"
    result = execute_and_replay(
        client,
        pmo,
        grant(client, pmo, command),
        command,
        {
            "application_id": application["id"],
            "version": application["version"],
            "reason": "全零办结",
        },
    )
    app = BillingApplication.objects.get(pk=application["id"])
    assert app.status == result["status"] == "COMPLETED_ZERO"
    assert app.history.filter(action="COMPLETED_ZERO").count() == 1
    assert AcceptanceBillingRequest.objects.get(batch_id=row["acceptance_id"]).status == "COMPLETED"
    assert not SettlementInvoice.objects.exists()
    assert not SettlementReceivable.objects.exists()


def test_project_signing_binds_proof_and_records_one_revision(client):
    pmo, _, project, _ = signing_quote()
    read, update = "project.signing.get", "project.signing.update"
    headers = grant(client, pmo, read, update)
    params = {"project_id": project.pk}
    current = data(post(client, f"{ROOT}/commands/{read}/invoke", {"params": params}, **headers))
    assert current["state"] == "PENDING" and current["can_manage"]
    proof = upload_signing(pmo, project.pk)
    assert proof.status_code == 200
    file_id = proof.json()["file_id"]
    saved = execute_and_replay(
        client,
        pmo,
        headers,
        update,
        {
            **params,
            "version": current["version"],
            "signing_file_id": file_id,
            "signing_confirmed_at": "2026-10-28T10:00:00+08:00",
        },
        result_id="project_id",
    )
    signing = ProjectSigning.objects.get(project=project)
    assert signing.state == saved["state"] == "CONFIRMED"
    assert signing.signing_file_id == file_id and signing.version == current["version"] + 1
    assert signing.revisions.count() == 1


@pytest.mark.parametrize(
    "already_confirmed", [False, True], ids=["file-unavailable", "file-changed"]
)
def test_signing_plan_rechecks_file_before_confirm_and_execute(client, already_confirmed):
    browser, _, project, _ = signing_quote()
    command = "project.signing.update"
    headers = grant(client, browser, command, "project.signing.get")
    current = data(
        post(
            client,
            f"{ROOT}/commands/project.signing.get/invoke",
            {"params": {"project_id": project.pk}},
            **headers,
        )
    )
    file_id = upload_signing(browser, project.pk).json()["file_id"]
    plan = data(
        request_plan(
            client,
            headers,
            command,
            {
                "project_id": project.pk,
                "version": current["version"],
                "signing_file_id": file_id,
                "signing_confirmed_at": "2026-10-28T10:00:00+08:00",
            },
        )
    )
    if already_confirmed:
        data(confirm(browser, plan))
        FileObject.objects.filter(pk=file_id).update(original_name="修订签单.pdf")
        response = execute(client, headers, plan, "changed-signing-file")
        assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"
    else:
        FileObject.objects.filter(pk=file_id).delete()
        assert confirm(browser, plan).status_code == 404
        assert CommandPlan.objects.get(pk=plan["id"]).confirmed_at is None
    signing = ProjectSigning.objects.get(project=project)
    assert signing.state == "PENDING" and signing.version == current["version"]
    assert (
        not signing.revisions.exists()
        and not CommandExecution.objects.filter(command_id=command).exists()
    )
