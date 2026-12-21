"""从旧命令推荐的正式入口办理，核对业务记录、文件、重放和回执。"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from tests.test_acceptance_v2 import action, invoice_file, setup_v2
from tests.test_billing_application_invoices import billing_scenario as billing_scenario
from tests.test_billing_applications import accepted_pair, application_payload
from tests.test_cli_auth import pair, post
from tests.test_cli_plans import confirm, execute
from tests.test_project_review import _actor
from tests.test_quotation_signing import local_files as local_files
from tests.test_quotation_signing import signing_quote, upload_signing
from tests.test_quotations import setup_quote
from tests.test_rev7_group_invoices import approved_group

from modules.annotation import services
from modules.annotation.models import AcceptanceBillingRequest, BillingApplication, ProjectSigning
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceivable
from modules.assistant.models import CommandExecution, CommandPlan
from modules.assistant.services import command_specs
from modules.hr.models import Person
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


def grant(client, browser, *commands, confirm_high_risk=True):
    specs = command_specs()
    _, tokens = pair(
        client,
        browser,
        sorted({specs[command].scope for command in commands}),
        confirm_high_risk=confirm_high_risk,
    )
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
    headers = grant(client, finance, command, confirm_high_risk=False)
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
    before = CommandPlan.objects.filter(command_id=update).count()
    correction = {
        **params,
        "version": signing.version,
        "signing_file_id": file_id,
        "signing_confirmed_at": "2026-10-28T10:00:00+08:00",
        "remarks": "修改已确认资料",
    }
    assert request_plan(client, headers, update, correction).status_code == 422
    assert CommandPlan.objects.filter(command_id=update).count() == before
    corrected = execute_and_replay(
        client,
        pmo,
        headers,
        update,
        {**correction, "reason": "核对补录"},
        result_id="project_id",
        key="correct-signing",
    )
    assert corrected["version"] == signing.version + 1 and signing.revisions.count() == 2


def test_not_required_signing_cannot_start_a_confirmation(client):
    browser, _, project, _, _ = setup_quote()
    update = "project.signing.update"
    headers = grant(client, browser, update, "project.signing.get")
    params = {"project_id": project.pk}
    status = data(
        post(client, f"{ROOT}/commands/project.signing.get/invoke", {"params": params}, **headers)
    )
    assert status["required"] is False
    file_id = upload_signing(browser, project.pk).json()["file_id"]
    response = request_plan(
        client,
        headers,
        update,
        {
            **params,
            "version": status["version"],
            "signing_confirmed_at": "2026-10-28T10:00:00+08:00",
            "signing_file_id": file_id,
        },
    )
    assert (
        response.status_code == 422 and not CommandPlan.objects.filter(command_id=update).exists()
    )


@pytest.mark.parametrize("conflict", ["future_date", "used_number", "used_file"])
def test_invoice_plan_checks_date_number_and_file(client, billing_scenario, conflict):
    _, browser, app, raw = billing_scenario
    command = "billing-application.invoice.create"
    headers = grant(client, browser, command)
    params = {key: value for key, value in raw.items() if key != "idempotency_key"}
    valid = data(request_plan(client, headers, command, params))
    if conflict == "future_date":
        params["issued_on"] = (timezone.localdate() + timedelta(days=1)).isoformat()
        expected = 422
    else:
        file = FileObject.objects.get(pk=params["invoice_file_id"])
        SettlementInvoice.objects.create(
            project_id=file.project_id,
            actor_id=browser.session["_auth_user_id"],
            amount="1.00",
            invoice_no=params["invoice_no"] if conflict == "used_number" else "OTHER-INVOICE",
            issued_on=params["issued_on"],
            invoice_file=file if conflict == "used_file" else None,
            idempotency_key="earlier-invoice",
            request_hash="e" * 64,
        )
        stale = confirm(browser, valid)
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "PLAN_STALE"
        expected = 409
    response = request_plan(client, headers, command, params)
    assert response.status_code == expected
    assert CommandPlan.objects.filter(command_id=command).count() == 1
    assert not CommandExecution.objects.filter(command_id=command).exists()
    assert BillingApplication.objects.get(pk=app["id"]).status == "SUBMITTED"


def test_historical_group_receipt_requires_current_access_to_every_member(client):
    _, browser, first, second, group, batches, _ = approved_group(reviewed_by_pm=True)
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    assert group.approved_by_id == actor.pk and not actor.is_superuser
    url = f"/api/v1/annotation-projects/acceptance-groups/{group.pk}"
    assert browser.get(url).status_code == 200
    command = "acceptance.group.approve"
    key = "historical-approval"
    _, tokens = pair(client, browser, [command_specs()[command].scope])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    receipt = CommandExecution.objects.create(
        actor=actor,
        command_id=command,
        idempotency_key=key,
        grant_id=tokens["grant_id"],
        operation_revision="historic",
        digest="d" * 64,
        result_reference={"id": group.pk},
    )
    plan = CommandPlan.objects.create(
        actor=actor,
        grant_id=tokens["grant_id"],
        command_id=command,
        operation_revision="historic",
        canonical_params={
            "items": [{"acceptance_id": batch.pk, "version": batch.version} for batch in batches]
        },
        params_digest=receipt.digest,
        bindings={},
        bindings_digest="c" * 64,
        impact={},
        expires_at=timezone.now() - timedelta(days=1),
        consumed_at=timezone.now(),
        consumed_by_execution=receipt,
    )
    lookup = {"command_id": command, "idempotency_key": key}
    ref = {"id": str(plan.pk)}
    observed = data(post(client, f"{ROOT}/executions/lookup", lookup, **headers))
    assert observed["execution_id"] == str(receipt.pk) and observed["status"] == "SUCCEEDED"
    for result in (observed["result"], data(execute(client, headers, ref, key))):
        assert result["id"] == group.pk
        assert {m["batch_id"] for m in result["members"]} == {batch.pk for batch in batches}
    changed_key = execute(client, headers, ref, "new-approval")
    assert (
        changed_key.status_code == 409
        and changed_key.json()["error"]["code"] == "COMMAND_NOT_ENABLED"
    )
    assert first.pm_id == second.pm_id
    second.pm = Person.objects.create(
        employee_no="CLI-GROUP-PM", name="接任负责人", employment_status="EMPLOYED"
    )
    second.save(update_fields=["pm"])
    assert browser.get(url).status_code == 403
    assert post(client, f"{ROOT}/executions/lookup", lookup, **headers).status_code == 403
    assert execute(client, headers, ref, key).status_code == 403
    assert CommandExecution.objects.filter(command_id=command).count() == 1
    assert group.members.count() == 2


@pytest.mark.parametrize("change", ["file-unavailable", "file-changed", "storage-missing"])
def test_signing_plan_rechecks_file_before_confirm_and_execute(client, change):
    browser, _, project, _ = signing_quote()
    command = "project.signing.update"
    headers = grant(client, browser, command, "project.signing.get", confirm_high_risk=False)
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
    if change == "file-unavailable":
        FileObject.objects.filter(pk=file_id).delete()
        assert confirm(browser, plan).status_code == 404
        assert CommandPlan.objects.get(pk=plan["id"]).confirmed_at is None
    else:
        if change == "storage-missing":
            from django.core.files.storage import default_storage

            row = FileObject.objects.get(pk=file_id)
            assert row.status == "READY" and default_storage.exists(row.storage_key)
            default_storage.delete(row.storage_key)
        data(confirm(browser, plan))
        if change == "file-changed":
            FileObject.objects.filter(pk=file_id).update(original_name="修订签单.pdf")
        response = execute(client, headers, plan, "changed-signing-file")
        assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"
    signing = ProjectSigning.objects.get(project=project)
    assert signing.state == "PENDING" and signing.version == current["version"]
    assert (
        not signing.revisions.exists()
        and not CommandExecution.objects.filter(command_id=command).exists()
    )
