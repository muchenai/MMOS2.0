"""Phase 2 verification: Finance, Billing Applications, Cash, Banking & Customer CRM."""

import io
import json
import re
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import FileResponse
from tests.granular_helpers import activate_granular_permissions, grant_operation, link_ready_person
from tests.test_cli_auth import BASE, pair, post

from modules.annotation.models import Customer, CustomerCompany

pytest_plugins = ["tests.test_cli_auth"]
pytestmark = pytest.mark.django_db
ASSISTANT = "/api/v1/assistant/commands"
PLANS = "/api/v1/assistant/plans"
LOOKUP = "/api/v1/assistant/executions/lookup"


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "Phase2-PC", "scopes": scopes}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    consent = post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def test_phase2_registry_coverage_and_security_invariants():
    from erp_server.command_contracts import SCOPE_LABELS
    from modules.annotation import cli_customers, cli_finance_extra
    from modules.assistant.services import command_manifest, validate_registry_integrity

    validate_registry_integrity()
    manifest = command_manifest()
    cmds = manifest["commands"]
    by_id = {cmd["command_id"]: cmd for cmd in cmds}

    # Exact Phase 2 adapter counts: 86 finance + 29 customer.
    assert len(cli_finance_extra.operations()) == 86
    assert len(cli_customers.operations()) == 29
    assert by_id["customer-visit.list"]["scope"] == "customer-visit:read"
    assert by_id["customer-visit.contact-options"]["scope"] == "customer-visit:read"
    assert len(cmds) >= 375

    # Every registered scope has an explicit Chinese label
    for scope_entry in manifest["scopes"]:
        assert scope_entry["scope"] in SCOPE_LABELS, scope_entry["scope"]
        assert scope_entry["label"] == SCOPE_LABELS[scope_entry["scope"]]

    # All 26 high-risk Phase 2 mutations enforce ERP Session confirmation
    for sensitive_id in (
        "finance.billing-application.return",
        "finance.billing-application.complete-zero",
        "finance.billing-application.confirm-company",
        "billing-application.invoice.create",
        "bank-account.update",
        "bank-account.opening",
        "bank-account.reconciliations.create",
        "cash-journal.bank-account.assign",
        "bank-transfer.create",
        "bank-transfer.cancel",
        "bank-transfer.intent.create",
        "bank-transfer.intent.cancel",
        "bank-import.confirm",
        "bank-import.cancel",
        "cash-journal.create",
        "cash-journal.allocations.append",
        "cash-journal.allocation.change",
        "cash-journal.allocation.unlink",
        "cash-journal.refund",
        "cash-journal.correct",
        "cash-journal.review.confirm",
        "expense-loan-offset.create",
        "expense-loan-offset.reverse",
        "customer.delete",
        "customer-company.update",
        "customer-company.delete",
    ):
        assert by_id[sensitive_id]["confirmation_mode"] == "session", sensitive_id

    # All 5 retired legacy cash commands are marked not_enabled with explicit replacement guidance
    for retired_id in (
        "cash-balance.opening.preview",
        "cash-balance.opening.confirm",
        "cash-balance.reconciliations.create",
        "cash-journal.update",
        "cash-journal.void",
    ):
        assert by_id[retired_id]["availability"] == "not_enabled", retired_id
        assert by_id[retired_id]["reason_code"], retired_id
        assert by_id[retired_id]["reason"], retired_id

    # Multipart upload & binary download transport contracts
    assert by_id["bank-import.preview"]["transport"] == "multipart"
    assert by_id["bank-import.source.download"]["transport"] == "download"

    # Zero uncovered Phase 2 OpenAPI routes under /api/v1/annotation-projects/
    openapi_path = Path(__file__).parents[3] / "contracts/openapi/schema.json"
    schema = json.loads(openapi_path.read_text(encoding="utf-8"))

    def norm(ref: str) -> str:
        return re.sub(r"\{[^}]+\}", "{_}", ref)

    # The 4 legacy receipt ops are already registered in cli_finance.legacy_operations()
    # as not_enabled with http_reference="".
    legacy_receipt_refs = {
        norm("POST /api/v1/annotation-projects/settlement/receipts"),
        norm("POST /api/v1/annotation-projects/settlement/receipts/{receipt_id}/allocate"),
        norm("POST /api/v1/annotation-projects/settlement/receipts/{receipt_id}/reverse"),
        norm("POST /api/v1/annotation-projects/settlement/allocations/{allocation_id}/reverse"),
    }
    covered = {norm(cmd["http_reference"]) for cmd in cmds if cmd["http_reference"]}
    covered |= legacy_receipt_refs

    uncovered = []
    for path, methods in schema["paths"].items():
        if not path.startswith("/api/v1/annotation-projects/"):
            continue
        rel = path[len("/api/v1/annotation-projects/") :]
        is_cust = any(
            rel.startswith(p)
            for p in (
                "customers",
                "customer-companies",
                "customer-company-options",
                "customer-contacts",
                "customer-contact-options",
                "customer-projects",
                "customer-visits",
                "customer-visit-contact-options",
            )
        )
        is_fin = any(
            rel.startswith(p)
            for p in (
                "banks",
                "bank-",
                "cash-",
                "billing-applications",
                "finance/",
                "finance-groups",
                "expense-loan-offsets",
                "settlement/",
            )
        ) or any(
            s in rel
            for s in (
                "/settlement/",
                "/invoice-matters",
                "/billing-applications/",
                "/billing-requests",
                "/finance-groups",
            )
        )
        if not (is_cust or is_fin):
            continue
        for method in methods:
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            ref = f"{method.upper()} {path}"
            if norm(ref) not in covered:
                uncovered.append(ref)
    assert uncovered == []


def test_phase2_reads_and_customer_summary_scope_isolation(client, employee):
    user, browser = employee
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    # Grant only customer:summary:read + customer-contact:read (not customer:read)
    headers = _pair_with_scopes(client, browser, ["customer:summary:read", "customer-contact:read"])

    summary_resp = post(
        client, f"{ASSISTANT}/customer.summary-fields/invoke", {"params": {}}, **headers
    )
    assert summary_resp.status_code == 200, summary_resp.content
    assert summary_resp["Cache-Control"] == "private, no-store"
    assert "items" in summary_resp.json()["data"]
    assert "has_more" in summary_resp.json()["data"]

    cap_resp = post(
        client, f"{ASSISTANT}/customer-contact.capabilities/invoke", {"params": {}}, **headers
    )
    assert cap_resp.status_code == 200, cap_resp.content
    assert "can_manage" in cap_resp.json()["data"]

    # Full customer list is denied without customer:read
    denied = post(client, f"{ASSISTANT}/customer.list/invoke", {"params": {}}, **headers)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "SCOPE_DENIED"


def test_phase2_bank_import_multipart_upload_lookup_and_download(client, employee, mocker):
    user, browser = employee
    headers = _pair_with_scopes(
        client, browser, ["bank-import:write", "bank-import:source:read", "bank-import:read"]
    )

    sample_batch = {
        "id": 77,
        "version": 1,
        "status": "PREVIEW",
        "account_id": 12,
        "opening_confirmed": True,
        "can_open": False,
        "bank_name": "招商银行",
        "original_name": "statement.xlsx",
        "format": "CMB",
        "source_count": 1,
        "income": "100.00",
        "expense": "0.00",
        "warnings": [],
        "completeness_pending": False,
        "created_at": "2026-12-01T00:00:00Z",
        "confirmed_at": None,
        "cancelled_at": None,
        "rows": [],
        "field_access": {},
        "capabilities": {
            "can_confirm": True,
            "can_post": True,
            "can_match": True,
            "can_cancel": True,
            "can_download": True,
        },
    }
    preview_mock = mocker.patch(
        "modules.annotation.services.bank_import_preview", return_value=sample_batch
    )

    # Calling /invoke on multipart command must fail closed with 422 MULTIPART_REQUIRED
    bad_invoke = post(
        client,
        f"{ASSISTANT}/bank-import.preview/invoke",
        {
            "params": {"account_id": 12, "file": "statement.xlsx"},
            "operation_revision": "1",
            "idempotency_key": "p2-bi-1",
        },
        **headers,
    )
    assert bad_invoke.status_code == 422
    assert bad_invoke.json()["error"]["code"] == "MULTIPART_REQUIRED"

    # Generic multipart upload endpoint succeeds and sets Cache-Control: private, no-store
    uploaded = SimpleUploadedFile(
        "statement.xlsx",
        b"PK\x03\x04fake-xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    resp = client.post(
        f"{ASSISTANT}/bank-import.preview/upload",
        data={
            "params_json": json.dumps({"account_id": 12}),
            "idempotency_key": "p2-bi-1",
            "operation_revision": "1",
            "file": uploaded,
        },
        **headers,
    )
    assert resp.status_code == 200, resp.content
    assert resp["Cache-Control"] == "private, no-store"
    assert resp.json()["data"]["id"] == 77
    preview_mock.assert_called_once()

    # Invalid idempotency key fails closed with 422 INVALID_IDEMPOTENCY_KEY
    bad_key = client.post(
        f"{ASSISTANT}/bank-import.preview/upload",
        data={
            "params_json": json.dumps({"account_id": 12}),
            "idempotency_key": "bad key with spaces!",
            "operation_revision": "1",
            "file": SimpleUploadedFile("statement.xlsx", b"PK\x03\x04"),
        },
        **headers,
    )
    assert bad_key.status_code == 422
    assert bad_key.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

    # Execution lookup on multipart command delegates to cli_upload_command_result
    mocker.patch("modules.annotation.services.require_bank_action", return_value=None)
    lookup_resp = post(
        client,
        LOOKUP,
        {"command_id": "bank-import.preview", "idempotency_key": "p2-bi-unknown"},
        **headers,
    )
    assert lookup_resp.status_code == 200, lookup_resp.content
    assert lookup_resp.json()["data"] == {"status": "NOT_OBSERVED"}

    # Binary source download via generic download endpoint
    src_mock = mocker.patch(
        "modules.annotation.services.bank_import_source",
        return_value=FileResponse(
            io.BytesIO(b"PK\x03\x04source-bytes"),
            as_attachment=True,
            filename="statement.xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    )
    dl = post(
        client,
        f"{ASSISTANT}/bank-import.source.download/download",
        {"params": {"batch_id": 77}},
        **headers,
    )
    assert dl.status_code == 200
    assert b"".join(dl.streaming_content) == b"PK\x03\x04source-bytes"
    assert dl["Cache-Control"] == "private, no-store"
    src_mock.assert_called_once_with(user, 77)


def test_phase2_retired_cash_commands_and_strict_money_rejection(client, employee):
    _, browser = employee
    headers = _pair_with_scopes(client, browser, ["cash:legacy:write", "cash:write"])

    # Retired cash commands return 409 COMMAND_NOT_ENABLED with guidance
    retired = post(
        client,
        f"{ASSISTANT}/cash-balance.opening.preview/invoke",
        {"params": {}, "operation_revision": "1", "idempotency_key": "p2-ret-1"},
        **headers,
    )
    assert retired.status_code == 409
    assert retired.json()["error"]["code"] == "COMMAND_NOT_ENABLED"

    # Float money in cash-journal.create plan is rejected with 422 INVALID_PARAMS
    float_plan = post(
        client,
        PLANS,
        {
            "command_id": "cash-journal.create",
            "operation_revision": "1",
            "params": {
                "business_date": "2026-12-01",
                "payer": "Test",
                "summary": "Float test",
                "income": 12.34,
                "expense": "0.00",
                "purpose": "INTEREST_INCOME",
                "evidence_reference": "bank slip",
            },
        },
        **headers,
    )
    assert float_plan.status_code == 422
    assert float_plan.json()["error"]["code"] == "INVALID_PARAMS"


def test_phase2_customer_ordinary_write_and_sensitive_delete_plan_lifecycle(client, employee):
    user, browser = employee
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])

    headers = _pair_with_scopes(
        client,
        browser,
        ["customer:read", "customer:write", "customer:delete"],
    )

    # Ordinary write: customer.create + idempotent replay
    create_payload = {
        "customer_name": "CLI Phase2 Test Customer",
        "project_prefix": "P2CLI",
    }
    created = post(
        client,
        f"{ASSISTANT}/customer.create/invoke",
        {"params": create_payload, "operation_revision": "1", "idempotency_key": "p2-cust-1"},
        **headers,
    )
    assert created.status_code == 200, created.content
    customer_id = created.json()["data"]["customer_id"]
    version = created.json()["data"]["version"]

    replayed = post(
        client,
        f"{ASSISTANT}/customer.create/invoke",
        {"params": create_payload, "operation_revision": "1", "idempotency_key": "p2-cust-1"},
        **headers,
    )
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["data"]["customer_id"] == customer_id

    # High-risk customer.delete: direct /invoke fails closed with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/customer.delete/invoke",
        {
            "params": {"customer_id": customer_id, "version": version},
            "operation_revision": "1",
            "idempotency_key": "p2-cust-del-direct",
        },
        **headers,
    )
    assert direct.status_code == 409
    assert direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    # Plan -> ERP Session Confirm -> Execute -> Idempotent Replay
    planned = post(
        client,
        PLANS,
        {
            "command_id": "customer.delete",
            "operation_revision": "1",
            "params": {"customer_id": customer_id, "version": version},
        },
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan_id = planned.json()["data"]["id"]
    assert planned.json()["data"]["status"] == "CONFIRMED"
    assert planned.json()["data"]["confirmed_via_grant"] is True

    confirmed = post(browser, f"{PLANS}/{plan_id}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content
    assert confirmed.json()["data"]["status"] == "CONFIRMED"

    executed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p2-cust-del-1"}, **headers
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"] == {"customer_id": customer_id, "deleted": True}

    replay_del = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p2-cust-del-1"}, **headers
    )
    assert replay_del.status_code == 200, replay_del.content
    assert replay_del.json()["data"] == {"customer_id": customer_id, "deleted": True}


@pytest.fixture
def customer_operator(client, employee):
    user, browser = employee
    activate_granular_permissions()
    person = link_ready_person(
        user, suffix="cli-customer", tenant_key="tenant-test", app_id="test-app"
    )
    for code in ("view_customers", "edit_customer", "delete_customer"):
        grant_operation(person, f"annotation.{code}")
    customer = Customer.objects.create(
        customer_name="独立客户", customer_code="CLIAUTH", project_prefix="CLIAUTH"
    )
    headers = _pair_with_scopes(
        client, browser, ["customer:delete", "customer-company:delete", "customer-company:update"]
    )
    return person, customer, headers


def _customer_company(customer):
    return CustomerCompany.objects.create(
        customer=customer,
        company_code="CO1",
        short_name="主体",
        full_name="主体公司",
        taxpayer_id="CLITAX",
    )


@pytest.mark.parametrize("command", ["customer.delete", "customer-company.delete"])
def test_cli_customer_deletion_without_finance_rechecks_name_on_confirmation(
    client, employee, customer_operator, command
):
    person, customer, headers = customer_operator
    _, browser = employee
    if command == "customer.delete":
        target = {"customer_id": customer.pk}
    else:
        target = {"company_id": _customer_company(customer).pk}
    body = {"command_id": command, "operation_revision": "1", "params": {**target, "version": 1}}
    name = grant_operation(person, "iam.fin_customer_customer_name_view")
    visible = post(client, PLANS, body, **headers).json()["data"]
    assert visible["impact"]["name"]
    name.delete()
    url = f"{PLANS}/{visible['id']}"
    assert client.get(url, **headers).status_code == 403
    assert post(browser, url + "/confirmation", {}).status_code == 409

    hidden = post(client, PLANS, body, **headers).json()["data"]
    assert hidden["impact"]["name"] is None
    url = f"{PLANS}/{hidden['id']}"
    assert client.get(url, **headers).status_code == 200
    for _ in range(2):
        response = post(client, url + "/execute", {"idempotency_key": "cust-delete"}, **headers)
        assert response.json()["data"] == {**target, "deleted": True}


def test_cli_company_update_without_finance_requires_editable_fields(client, customer_operator):
    person, customer, headers = customer_operator
    grant_operation(person, "iam.fin_customer_customer_name_view")
    grant_operation(person, "iam.fin_customer_customer_name_edit")
    company = _customer_company(customer)
    params = {"company_id": company.pk, "version": company.version, "short_name": "新简称"}
    body = {"command_id": "customer-company.update", "operation_revision": "1", "params": params}
    forbidden = {**body, "params": {**params, "taxpayer_id": "NOTALLOWED"}}
    assert post(client, PLANS, forbidden, **headers).status_code == 403
    plan = post(client, PLANS, body, **headers).json()["data"]
    assert plan["impact"]["from_status"] is None
    url = f"{PLANS}/{plan['id']}"
    assert client.get(url, **headers).status_code == 200
    result = post(client, url + "/execute", {"idempotency_key": "cust-update"}, **headers)
    assert result.json()["data"]["short_name"] == "新简称"
    assert result.json()["data"]["taxpayer_id"] is None
    assert result.json()["data"]["status"] is None


def test_phase2_domain_filter_supports_settlement_and_customer(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    for group, minimum in (("settlement", 90), ("customer", 27)):
        resp = client.get(f"{ASSISTANT}?domain={group}", **headers)
        assert resp.status_code == 200, (group, resp.content)
        items = resp.json()["data"]["commands"]
        assert len(items) >= minimum, (group, len(items))
        assert all(item["group"] == group for item in items)
