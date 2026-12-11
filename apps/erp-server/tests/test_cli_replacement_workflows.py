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

from modules.annotation.models import AcceptanceBillingRequest, BillingApplication, ProjectSigning
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable
from modules.assistant.models import CommandExecution
from modules.assistant.services import command_specs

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


def execute_and_replay(client, browser, headers, command, params, *, result_id="id"):
    body = {
        "command_id": command,
        "operation_revision": command_specs()[command].operation_revision,
        "params": params,
    }
    plan = data(post(client, f"{ROOT}/plans", body, **headers))
    assert data(confirm(browser, plan))["status"] == "CONFIRMED"
    key = "verify-once"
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
