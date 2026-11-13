"""Finance plans bind current related facts and emit only authorized receipts."""

import pytest
from django.contrib.auth import get_user_model
from tests.test_finance_1030_cash import debts as debts
from tests.test_finance_1030_cash import finance as finance
from tests.test_finance_1030_cash import invoice_payload, payload
from tests.test_rev7_group_invoices import approved_group
from tests.test_rev7_group_invoices import configure as configure

from modules.annotation import services
from modules.annotation.models import AcceptanceBillingRequest
from modules.annotation.models.cash_journal import CashJournalEntry

pytestmark = pytest.mark.django_db


def income_params(debt):
    data = payload(debt)
    data.pop("expense")
    data.pop("idempotency_key")
    return data


def test_income_preview_is_pure_and_binds_balances(finance, debts):
    preview = services.cli_sensitive_preview(
        finance, "settlement.income.create", income_params(debts[0])
    )
    assert preview.bindings
    assert not CashJournalEntry.objects.exists()
    services.cash_create_entry(finance, payload(debts[0]))
    from ninja.errors import HttpError

    with pytest.raises(HttpError):
        services.cli_sensitive_preview(finance, "settlement.income.create", income_params(debts[0]))


def test_income_execute_safe_projection_and_append(finance, debts):
    command = "settlement.income.create"
    reference, result = services.cli_finance_execute_prepared(
        finance, command, income_params(debts[0]), key="same", prepared=None
    )
    assert set(reference) == {"cash_entry_id"}
    assert set(result) == {
        "cash_entry_id",
        "version",
        "status",
        "business_date",
        "income",
        "allocated",
        "unallocated",
        "allocations",
    }
    params = {
        "cash_entry_id": reference["cash_entry_id"],
        "version": 1,
        "allocations": [{"receivable_id": debts[1].pk, "amount": "1.00"}],
    }
    services.cli_sensitive_preview(finance, "settlement.income.allocate", params)
    _, updated = services.cli_finance_execute_prepared(
        finance, "settlement.income.allocate", params, key="same", prepared=None
    )
    assert updated["version"] == 2


def test_group_preview_binds_customer_and_zero_members_without_writes():
    client, _, project, _, group, batches, body = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    body.pop("idempotency_key")
    before = list(AcceptanceBillingRequest.objects.values())
    first = services.cli_sensitive_preview(actor, "settlement.group-invoice.create", body)
    project.customer.payment_terms_days = 88
    project.customer.save()
    second = services.cli_sensitive_preview(actor, "settlement.group-invoice.create", body)
    assert first.bindings != second.bindings
    assert list(AcceptanceBillingRequest.objects.values()) == before


def test_cumulative_preview_and_execute(finance, debts):
    data = invoice_payload(debts[0], "100", summary="实际到账")
    data.pop("idempotency_key")
    data["invoice_id"] = debts[0].invoice_allocation.invoice_id
    services.cli_sensitive_preview(finance, "settlement.invoice.register-receipt", data)
    ref, result = services.cli_finance_execute_prepared(
        finance, "settlement.invoice.register-receipt", data, key="cumulative", prepared=None
    )
    assert ref == {"invoice_id": data["invoice_id"]}
    assert result["received_amount"] == "100.00"


def test_group_invoice_prepared_and_reverse():
    client, _, _, _, group, batches, body = approved_group()
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    body.pop("idempotency_key")
    prepared = services.cli_finance_prepare(actor, "settlement.group-invoice.create", body)
    ref, result = services.cli_finance_execute_prepared(
        actor, "settlement.group-invoice.create", body, key="group", prepared=prepared
    )
    assert "invoice_id" in ref
    data = {
        "invoice_id": ref["invoice_id"],
        "version": result["version"],
        "reason": "核对",
        "evidence_url": "https://example.com/reverse",
    }
    services.cli_sensitive_preview(actor, "settlement.invoice.reverse", data)
    _, reversed_invoice = services.cli_finance_execute_prepared(
        actor, "settlement.invoice.reverse", data, key="reverse", prepared=None
    )
    assert reversed_invoice["status"] == "REVERSED"


def test_zero_group_preview_and_execute():
    client, _, _, _, group, batches, _ = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    AcceptanceBillingRequest.objects.filter(batch__in=batches).update(current_target_amount=0)
    params = {"group_id": group.pk, "reason": "无需开票"}
    services.cli_sensitive_preview(actor, "settlement.group.complete-zero", params)
    ref, result = services.cli_finance_execute_prepared(
        actor, "settlement.group.complete-zero", params, key="zero", prepared=None
    )
    assert result == {"group_id": group.pk, "status": "COMPLETED"}


@pytest.mark.parametrize(
    "changes",
    [
        {"source_kind": "LEGACY"},
        {"expense": "1", "income": "0"},
        {"is_opening": True},
        {"status": "VOIDED"},
    ],
)
def test_income_allocate_rejects_actual_entry_kind(finance, debts, changes):
    from ninja.errors import HttpError

    created = services.cash_create_entry(finance, payload(debts[0]))
    CashJournalEntry.objects.filter(pk=created["id"]).update(**changes)
    with pytest.raises(HttpError):
        services.cli_sensitive_preview(
            finance,
            "settlement.income.allocate",
            {
                "cash_entry_id": created["id"],
                "version": 1,
                "allocations": [{"receivable_id": debts[1].pk, "amount": "1"}],
            },
        )


def test_income_result_refuses_any_hidden_saved_association(finance, debts, monkeypatch):
    from django.core.exceptions import PermissionDenied

    from modules.annotation.use_cases import cli_finance_preview

    created = services.cash_create_entry(finance, payload(debts[0]))
    original = cli_finance_preview.require_operation

    def authorize(actor, project, permission):
        if (
            project.pk == debts[0].project_id
            and permission == "annotation.view_settlement_receivable"
        ):
            raise PermissionDenied
        return original(actor, project, permission)

    monkeypatch.setattr(cli_finance_preview, "require_operation", authorize)
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_result(
            finance, "settlement.income.create", {"cash_entry_id": created["id"]}
        )


def test_legacy_invoice_preview_prepared_execute(finance, debts):
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    from modules.annotation.models.settlement import SettlementInvoice
    from modules.integration.models import FileObject

    project = debts[0].project
    project.customer.taxpayer_id = "TEST-TAX"
    project.customer.save()
    SettlementInvoice.objects.filter(pk=debts[0].invoice_allocation.invoice_id).update(
        status="REVERSED"
    )
    key = default_storage.save("controlled-files/legacy-invoice.png", ContentFile(b"invoice"))
    file = FileObject.objects.create(
        owner_kind="PROJECT",
        project=project,
        purpose="INVOICE",
        status="READY",
        storage_key=key,
        original_name="invoice.png",
        content_type="image/png",
        size=7,
        uploader=finance,
        checksum="a" * 64,
        storage_backend="LOCAL",
    )
    params = {
        "project_id": project.pk,
        "invoice_no": "CLI-LEGACY",
        "issued_on": "2026-01-01",
        "invoice_file_id": file.pk,
        "amount": "6000.00",
        "allocations": [{"batch_id": debts[0].batch_id, "amount": "6000.00"}],
    }
    services.cli_sensitive_preview(finance, "settlement.invoice.create", params)
    proof = services.cli_finance_prepare(finance, "settlement.invoice.create", params)
    ref, result = services.cli_finance_execute_prepared(
        finance, "settlement.invoice.create", params, key="legacy", prepared=proof
    )
    assert ref == {"invoice_id": result["id"]}


def test_zero_group_internal_fix_keeps_public_single_guard():
    from ninja.errors import HttpError

    client, _, _, _, group, batches, _ = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    row = AcceptanceBillingRequest.objects.get(batch=batches[1])
    with pytest.raises(HttpError, match="合并组"):
        services.complete_zero_request(actor, row.pk, {"reason": "无需开票"})


def test_income_preview_binds_zero_member_of_related_group():
    client, _, project, _, group, batches, body = approved_group(second_amount="0")
    actor = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    invoice = services.create_group_invoice(actor, body)
    debt_id = invoice["allocations"][0]["receivable_id"]
    params = {
        "business_date": "2026-01-01",
        "payer": "客户",
        "summary": "到账",
        "income": "1",
        "allocations": [{"receivable_id": debt_id, "amount": "1"}],
    }
    first = services.cli_sensitive_preview(actor, "settlement.income.create", params)
    AcceptanceBillingRequest.objects.filter(batch=batches[1]).update(current_target_amount=1)
    second = services.cli_sensitive_preview(actor, "settlement.income.create", params)
    assert first.bindings != second.bindings


def test_finance_registry_exports_all_seven_operations():
    from modules.annotation.cli_finance import INPUTS
    from modules.assistant.services import command_specs

    assert set(INPUTS).issubset(command_specs())


def test_group_plan_execute_replay_skips_missing_storage(client, monkeypatch, settings):
    settings.MMOS_CLI_INSTANCE_ID = "finance-test"
    from tests.test_cli_auth import pair, post

    from modules.assistant.services import command_specs
    from modules.integration.use_cases import controlled_files

    browser, _, _, _, _, _, params = approved_group()
    params.pop("idempotency_key")
    command = "settlement.group-invoice.create"
    _, tokens = pair(client, browser, [command.replace(".", ":")])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    plan_response = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": command,
            "operation_revision": command_specs()[command].operation_revision,
            "params": params,
        },
        **headers,
    )
    assert plan_response.status_code == 200, plan_response.content
    plan = plan_response.json()["data"]
    path = f"/api/v1/assistant/plans/{plan['id']}"
    fetched = client.get(path, **headers)
    assert fetched.status_code == 200, fetched.content
    assert fetched.json()["data"] == plan
    confirmation = browser.get(path + "/confirmation")
    assert confirmation.json()["data"] == plan
    confirmed = post(browser, path + "/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content
    executed = post(client, path + "/execute", {"idempotency_key": "e2e"}, **headers)
    assert executed.status_code == 200, executed.content
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *_: pytest.fail("replay storage IO")
    )
    replay = post(client, path + "/execute", {"idempotency_key": "e2e"}, **headers)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == executed.json()["data"]


@pytest.mark.parametrize(
    "command",
    [
        "settlement.group-invoice.create",
        "settlement.group.complete-zero",
        "settlement.invoice.reverse",
        "settlement.income.create",
        "settlement.invoice.register-receipt",
    ],
)
def test_financial_permission_cannot_replace_related_project_visibility(settings, command):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from ninja.errors import HttpError

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation

    browser, _, project, _, group, batches, body = approved_group()
    owner = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    invoice = None
    if command not in {"settlement.group-invoice.create", "settlement.group.complete-zero"}:
        invoice = services.create_group_invoice(owner, body)
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="finance-hidden")
    project.pm = person
    project.save(update_fields=["pm"])
    grant_operation(person, "annotation.view_project", "self")
    for code in (
        "view_cash_journal",
        "manage_cash_journal",
        "view_settlement_invoice",
        "view_settlement_receivable",
        "view_settlement_receipt",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
        "create_settlement_invoice",
        "reverse_settlement_invoice",
    ):
        grant_operation(person, "annotation." + code, "all")
    if command == "settlement.group-invoice.create":
        params = {key: value for key, value in body.items() if key != "idempotency_key"}
    elif command == "settlement.group.complete-zero":
        params = {"group_id": group.pk, "reason": "无需开票"}
    elif command == "settlement.invoice.reverse":
        params = {
            "invoice_id": invoice["id"],
            "version": 1,
            "reason": "核对",
            "evidence_url": "https://example.com/evidence",
        }
    elif command == "settlement.invoice.register-receipt":
        params = {
            "invoice_id": invoice["id"],
            "version": 1,
            "cumulative_amount": "1",
            "received_on": "2026-01-01",
            "payer": "客户",
            "summary": "到账",
            "allocations": [
                {"receivable_id": invoice["allocations"][0]["receivable_id"], "amount": "1"}
            ],
        }
    else:
        params = {
            "business_date": "2026-01-01",
            "payer": "客户",
            "summary": "到账",
            "income": "1",
            "allocations": [
                {"receivable_id": invoice["allocations"][0]["receivable_id"], "amount": "1"}
            ],
        }
    with pytest.raises((PermissionDenied, Http404, HttpError)):
        services.cli_sensitive_preview(actor, command, params)
    with pytest.raises((PermissionDenied, Http404, HttpError)):
        services.cli_sensitive_authorize_plan(actor, command, params, {}, {"project_ids": []})
    assert not CashJournalEntry.objects.exists()


def test_prepared_file_fingerprint_change_rejects_invoice():
    from ninja.errors import HttpError

    from modules.annotation.models.settlement import SettlementInvoice
    from modules.integration.models import FileObject

    browser, _, _, _, _, _, body = approved_group()
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    body.pop("idempotency_key")
    proof = services.cli_finance_prepare(actor, "settlement.group-invoice.create", body)
    FileObject.objects.filter(pk=body["invoice_file_id"]).update(checksum="c" * 64)
    with pytest.raises(HttpError):
        services.cli_finance_execute_prepared(
            actor, "settlement.group-invoice.create", body, key="proof", prepared=proof
        )
    assert not SettlementInvoice.objects.exists()


def test_zero_group_preview_rejects_existing_invoice_allocation():
    from ninja.errors import HttpError

    browser, _, _, _, group, batches, body = approved_group()
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    services.create_group_invoice(actor, body)
    AcceptanceBillingRequest.objects.filter(batch__in=batches).update(
        current_target_amount=0, status="PENDING"
    )
    with pytest.raises(HttpError):
        services.cli_sensitive_preview(
            actor, "settlement.group.complete-zero", {"group_id": group.pk, "reason": "无需开票"}
        )


def test_confirmed_group_target_change_returns_plan_stale(client, settings):
    from tests.test_cli_auth import pair, post

    from modules.assistant.services import command_specs

    settings.MMOS_CLI_INSTANCE_ID = "finance-stale-test"
    browser, _, _, _, _, batches, params = approved_group()
    params.pop("idempotency_key")
    command = "settlement.group-invoice.create"
    _, tokens = pair(client, browser, [command.replace(".", ":")])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": command,
            "operation_revision": command_specs()[command].operation_revision,
            "params": params,
        },
        **headers,
    )
    assert response.status_code == 200, response.content
    path = f"/api/v1/assistant/plans/{response.json()['data']['id']}"
    assert post(browser, path + "/confirmation", {}).status_code == 200
    AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(current_target_amount=1)
    response = post(client, path + "/execute", {"idempotency_key": "stale"}, **headers)
    assert response.json()["error"]["code"] == "PLAN_STALE", response.content


def test_public_finance_execute_rolls_back_when_result_authorization_fails(
    finance, debts, monkeypatch
):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import cli_finance

    def denied(*args):
        raise PermissionDenied

    monkeypatch.setattr(cli_finance, "result", denied)
    with pytest.raises(PermissionDenied):
        services.cli_finance_execute_prepared(
            finance,
            "settlement.income.create",
            income_params(debts[0]),
            key="denied-result",
            prepared=None,
        )
    assert not CashJournalEntry.objects.exists()


def test_confirmed_file_purpose_change_returns_plan_stale(client, settings):
    from tests.test_cli_auth import pair, post

    from modules.assistant.services import command_specs
    from modules.integration.models import FileObject

    settings.MMOS_CLI_INSTANCE_ID = "finance-file-stale"
    browser, _, _, _, _, _, params = approved_group()
    params.pop("idempotency_key")
    command = "settlement.group-invoice.create"
    _, tokens = pair(client, browser, [command.replace(".", ":")])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    response = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": command,
            "operation_revision": command_specs()[command].operation_revision,
            "params": params,
        },
        **headers,
    )
    assert response.status_code == 200, response.content
    path = f"/api/v1/assistant/plans/{response.json()['data']['id']}"
    assert post(browser, path + "/confirmation", {}).status_code == 200
    FileObject.objects.filter(pk=params["invoice_file_id"]).update(purpose="ACCEPTANCE")
    response = post(client, path + "/execute", {"idempotency_key": "file-stale"}, **headers)
    assert response.json()["error"]["code"] == "PLAN_STALE", response.content


@pytest.mark.parametrize(
    "command",
    [
        "settlement.invoice.create",
        "settlement.group-invoice.create",
        "settlement.invoice.reverse",
        "settlement.invoice.register-receipt",
        "settlement.income.create",
        "settlement.income.allocate",
        "settlement.group.complete-zero",
    ],
)
def test_finance_plan_get_confirmation_and_expiry(client, settings, finance, debts, command):
    from datetime import timedelta

    from django.core.cache import cache
    from django.utils import timezone
    from tests.test_cli_auth import pair, post

    from modules.annotation.models.settlement import SettlementInvoice
    from modules.assistant.models import CommandPlan
    from modules.assistant.services import command_specs
    from modules.integration.models import FileObject

    cache.clear()
    settings.MMOS_CLI_INSTANCE_ID = "finance-get"
    browser, _, _, _, group, batches, body = approved_group()
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    body.pop("idempotency_key")
    if command == "settlement.group-invoice.create":
        params = body
    elif command == "settlement.group.complete-zero":
        AcceptanceBillingRequest.objects.filter(batch__in=batches).update(current_target_amount=0)
        params = {"group_id": group.pk, "reason": "zero"}
    elif command == "settlement.invoice.create":
        project = debts[0].project
        project.customer.taxpayer_id = "TEST-TAX"
        project.customer.save()
        SettlementInvoice.objects.filter(pk=debts[0].invoice_allocation.invoice_id).update(
            status="REVERSED"
        )
        FileObject.objects.filter(pk=body["invoice_file_id"]).update(project=project)
        params = {
            "project_id": project.pk,
            "invoice_no": "CLI-GET",
            "issued_on": "2026-01-01",
            "invoice_file_id": body["invoice_file_id"],
            "amount": "6000.00",
            "allocations": [{"batch_id": debts[0].batch_id, "amount": "6000.00"}],
        }
    elif command == "settlement.invoice.reverse":
        params = {
            "invoice_id": debts[0].invoice_allocation.invoice_id,
            "version": 1,
            "reason": "reverse",
            "evidence_url": "https://example.com/evidence",
        }
    elif command == "settlement.invoice.register-receipt":
        params = invoice_payload(debts[0], "1", summary="receipt")
        params.pop("idempotency_key")
        params["invoice_id"] = debts[0].invoice_allocation.invoice_id
    elif command == "settlement.income.allocate":
        entry = services.cash_create_entry(actor, payload(debts[0]))
        params = {
            "cash_entry_id": entry["id"],
            "version": 1,
            "allocations": [{"receivable_id": debts[1].pk, "amount": "1"}],
        }
    else:
        params = income_params(debts[0])
    _, tokens = pair(client, browser, [command.replace(".", ":")])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    created = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": command,
            "operation_revision": command_specs()[command].operation_revision,
            "params": params,
        },
        **headers,
    )
    assert created.status_code == 200, created.content
    plan = created.json()["data"]
    assert set(plan["bindings"]) <= {"facts_digest", "file"}
    path = f"/api/v1/assistant/plans/{plan['id']}"
    fetched = client.get(path, **headers)
    assert fetched.status_code == 200, fetched.content
    assert fetched.json()["data"] == plan
    confirmation = browser.get(path + "/confirmation")
    assert confirmation.status_code == 200, confirmation.content
    assert confirmation.json()["data"] == plan
    assert post(browser, path + "/confirmation", {}).status_code == 200
    CommandPlan.objects.filter(pk=plan["id"]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert client.get(path, **headers).json()["data"]["status"] == "EXPIRED"
    assert browser.get(path + "/confirmation").json()["error"]["code"] == "PLAN_EXPIRED"
    CommandPlan.objects.filter(pk=plan["id"]).update(
        expires_at=timezone.now() + timedelta(minutes=5)
    )
    executed = post(client, path + "/execute", {"idempotency_key": "get-seven"}, **headers)
    assert executed.status_code == 200, executed.content
    CommandPlan.objects.filter(pk=plan["id"]).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert client.get(path, **headers).json()["data"]["status"] == "CONSUMED"
    replay = post(client, path + "/execute", {"idempotency_key": "get-seven"}, **headers)
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == executed.json()["data"]
    lookup = post(
        client,
        "/api/v1/assistant/executions/lookup",
        {"command_id": command, "idempotency_key": "get-seven"},
        **headers,
    )
    assert lookup.json()["data"]["status"] == "SUCCEEDED"
    from granular_helpers import activate_granular_permissions

    activate_granular_permissions()
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    assert client.get(path, **headers).status_code in {403, 404}
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    assert client.get(path, **headers).status_code == 401


def test_receipt_plan_read_checks_unselected_invoice_receivables(monkeypatch):
    from django.http import Http404

    from modules.annotation.use_cases import settlement_access

    browser, _, _, _, _, _, body = approved_group()
    actor = get_user_model().objects.get(pk=browser.session["_auth_user_id"])
    invoice = services.create_group_invoice(actor, body)
    selected, hidden = [line["receivable_id"] for line in invoice["allocations"]]
    original = settlement_access.operation_rows

    def rows(actor, query, permission, *args, **kwargs):
        result = original(actor, query, permission, *args, **kwargs)
        if permission == "annotation.view_settlement_receivable":
            return result.exclude(pk=hidden)
        return result

    monkeypatch.setattr(settlement_access, "operation_rows", rows)
    with pytest.raises(Http404):
        services.cli_sensitive_authorize_plan(
            actor,
            "settlement.invoice.register-receipt",
            {"invoice_id": invoice["id"], "allocations": [{"receivable_id": selected}]},
            {},
            {"project_ids": []},
        )
