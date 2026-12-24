"""Phase 3 verification: Approval Governance, Organization & Payroll CLI integration."""

import json
import re
import uuid
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from tests.test_cli_auth import BASE, pair, post

pytest_plugins = ["tests.test_cli_auth"]
pytestmark = pytest.mark.django_db
ASSISTANT = "/api/v1/assistant/commands"
PLANS = "/api/v1/assistant/plans"


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "Phase3-PC", "scopes": scopes}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    consent = post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def test_phase3_registry_coverage_and_security_invariants():
    from erp_server.command_contracts import SCOPE_LABELS
    from modules.approval import services as approval_services
    from modules.assistant.services import command_manifest, validate_registry_integrity
    from modules.organization import services as org_services
    from modules.payroll import services as payroll_services

    validate_registry_integrity()
    manifest = command_manifest()
    cmds = manifest["commands"]
    by_id = {cmd["command_id"]: cmd for cmd in cmds}

    # 原有目录与单独受限的二期试算读命令均必须被注册。
    assert len(approval_services.cli_operations()) == 37
    assert len(org_services.cli_operations()) == 32
    assert len(payroll_services.cli_operations()) == 194
    assert by_id["payroll.arrears.import"]["transport"] == "multipart"
    for closing_action in ("lock", "reopen", "tax-waiver"):
        assert by_id["payroll.closing." + closing_action]["confirmation_mode"] == "session"
    assert by_id["payroll.statutory.confirm"]["confirmation_mode"] == "session"
    assert by_id["payroll.tax-filings.confirm"]["confirmation_mode"] == "session"
    assert by_id["payroll.tax-filings.download"]["transport"] == "download"
    assert "payroll.monthly-trial.list" in by_id
    assert len(cmds) >= 445

    # Every registered scope has an explicit Chinese label
    for scope_entry in manifest["scopes"]:
        assert scope_entry["scope"] in SCOPE_LABELS, scope_entry["scope"]
        assert scope_entry["label"] == SCOPE_LABELS[scope_entry["scope"]]

    # All Phase 3 high-risk mutations require ERP Session confirmation
    for sensitive_id in (
        "approval.routing.save",
        "approval.reassignment.save",
        "approval.quotation-policy.save",
        "approval.subproject.approve",
        "approval.subproject.return",
        "approval.output-backfill.approve",
        "approval.output-backfill.return",
        "approval.attendance-month.approve",
        "approval.attendance-month.return",
        "approval.quotation-amendment.approve",
        "approval.quotation-amendment.return",
        "approval.contract-renewal.approve",
        "approval.contract-renewal.return",
        "approval.recruitment-request.approve",
        "approval.recruitment-request.return",
        "org.structure.department.delete",
        "org.structure.position.delete",
        "org.structure.department-initialization",
        "org.work-location.delete",
        "org.calendar.annual.apply",
        "org.calendar.sync-policy.save",
        "payroll.cost-grade-rates.update",
        "payroll.position-cost.create",
        "payroll.position-cost.batch.apply",
        "payroll.position-cost.import",
    ):
        assert by_id[sensitive_id]["confirmation_mode"] == "session", sensitive_id

    # Payroll import file upload declares multipart transport
    assert by_id["payroll.position-cost.import.upload"]["transport"] == "multipart"

    # Zero uncovered endpoints under /api/v1/approvals/, /api/v1/organization/, /api/v1/payroll/
    openapi_path = Path(__file__).parents[3] / "contracts/openapi/schema.json"
    schema = json.loads(openapi_path.read_text(encoding="utf-8"))

    def norm(ref: str) -> str:
        return re.sub(r"\{[^}]+\}", "{_}", ref)

    covered = {norm(cmd["http_reference"]) for cmd in cmds if cmd["http_reference"]}
    uncovered = []
    for path, methods in schema["paths"].items():
        if not path.startswith(("/api/v1/approvals/", "/api/v1/organization/", "/api/v1/payroll/")):
            continue
        for method in methods:
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            ref = f"{method.upper()} {path}"
            if norm(ref) not in covered:
                uncovered.append(ref)
    assert uncovered == []


def _enable_granular_superuser(user):
    from modules.hr.models import Person
    from modules.iam.models import BusinessPermissionCutover, UserPersonLink

    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    person, _ = Person.objects.get_or_create(
        employee_no="E1",
        defaults={
            "name": "Employee",
            "person_type": "INTERNAL",
            "status": "ACTIVE",
            "employment_status": "EMPLOYED",
        },
    )
    UserPersonLink.objects.update_or_create(
        user=user, defaults={"person": person, "created_by": user}
    )
    return person


def test_phase3_reads_and_domain_filtering(client, employee):
    user, browser = employee

    # Without granular permission grant, org.company.list fails closed (403 FORBIDDEN)
    denied_headers = _pair_with_scopes(client, browser, ["organization:read"])
    denied = post(client, f"{ASSISTANT}/org.company.list/invoke", {"params": {}}, **denied_headers)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    _enable_granular_superuser(user)

    headers = _pair_with_scopes(
        client,
        browser,
        [
            "approval:read",
            "approval:routing:read",
            "approval:quotation-policy:read",
            "organization:read",
            "payroll:cost-rate:read",
            "payroll:position-cost:read",
        ],
    )

    for cmd_id, params in (
        ("approval.pending-inbox", {}),
        ("approval.count-summary", {}),
        ("approval.routing.list", {}),
        ("approval.quotation-policy.list", {}),
        ("org.company.list", {}),
        ("org.department.list", {}),
        ("org.position.list", {}),
        ("org.work-location.list", {}),
        ("payroll.cost-grade-rates.list", {}),
        ("payroll.position-cost.list", {}),
        ("payroll.position-cost.summary", {}),
        ("payroll.position-cost.changes", {}),
    ):
        resp = post(client, f"{ASSISTANT}/{cmd_id}/invoke", {"params": params}, **headers)
        assert resp.status_code == 200, (cmd_id, resp.content)
        assert resp["Cache-Control"] == "private, no-store"

    # Domain filtering for approval, organization, payroll
    _, tokens = pair(client, browser)
    read_headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    for domain, expected in (("approval", 37), ("organization", 32), ("payroll", 194)):
        resp = client.get(f"{ASSISTANT}?domain={domain}", **read_headers)
        assert resp.status_code == 200, (domain, resp.content)
        items = resp.json()["data"]["commands"]
        assert len(items) == expected, (domain, len(items))
        assert all(item["domain"] == domain for item in items)
        if domain == "approval":
            assert "approval.progress" in {item["command_id"] for item in items}


def test_phase3_organization_write_and_sensitive_delete_plan_lifecycle(client, employee):
    user, browser = employee
    _enable_granular_superuser(user)

    headers = _pair_with_scopes(
        client, browser, ["organization:read", "organization:write", "organization:delete"]
    )

    # Ordinary write: org.work-location.create (UUID idempotency_key) + idempotent replay
    loc_key = str(uuid.uuid4())
    create_params = {
        "name": "Phase3 Test Site",
        "address": "Beijing",
        "status": "IN_USE",
        "validity_mode": "ALWAYS_ENABLED",
        "idempotency_key": loc_key,
    }
    created = post(
        client,
        f"{ASSISTANT}/org.work-location.create/invoke",
        {"params": create_params, "operation_revision": "1", "idempotency_key": loc_key},
        **headers,
    )
    assert created.status_code == 200, created.content
    loc_id = created.json()["data"]["id"]
    version = created.json()["data"]["version"]

    replayed = post(
        client,
        f"{ASSISTANT}/org.work-location.create/invoke",
        {"params": create_params, "operation_revision": "1", "idempotency_key": loc_key},
        **headers,
    )
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["data"]["id"] == loc_id

    # Sensitive delete: direct /invoke rejected with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/org.work-location.delete/invoke",
        {
            "params": {"location_id": loc_id, "expected_version": version},
            "operation_revision": "1",
            "idempotency_key": "p3-loc-del-direct",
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
            "command_id": "org.work-location.delete",
            "operation_revision": "1",
            "params": {"location_id": loc_id, "expected_version": version},
        },
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan_id = planned.json()["data"]["id"]

    confirmed = post(browser, f"{PLANS}/{plan_id}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content

    executed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p3-loc-del-1"}, **headers
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"] == {"deleted": True}

    replay_del = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p3-loc-del-1"}, **headers
    )
    assert replay_del.status_code == 200, replay_del.content
    assert replay_del.json()["data"] == {"deleted": True}


def test_phase3_payroll_multipart_upload_and_sensitive_cost_rate_plan(client, employee, mocker):
    user, browser = employee
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])

    headers = _pair_with_scopes(
        client,
        browser,
        ["payroll:position-cost:write", "payroll:cost-rate:read", "payroll:cost-rate:write"],
    )

    archive_uuid = str(uuid.uuid4())
    upload_mock = mocker.patch(
        "modules.payroll.services.upload_position_cost_import_file",
        return_value={
            "field_access": {},
            "archive_id": archive_uuid,
            "original_file_id": 15,
            "original_name": "costs.csv",
        },
    )
    resp = client.post(
        f"{ASSISTANT}/payroll.position-cost.import.upload/upload",
        data={
            "params_json": "{}",
            "idempotency_key": "p3-payroll-up-1",
            "operation_revision": "1",
            "file": SimpleUploadedFile("costs.csv", b"position,cost\nA,100.00\n"),
        },
        **headers,
    )
    assert resp.status_code == 200, resp.content
    assert resp["Cache-Control"] == "private, no-store"
    assert resp.json()["data"]["archive_id"] == archive_uuid
    upload_mock.assert_called_once()

    # Direct invoke on payroll.cost-grade-rates.update fails closed with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/payroll.cost-grade-rates.update/invoke",
        {
            "params": {
                "label": "G1",
                "month": "2026-12",
                "daily_rate": "200.00",
                "expected_version": "1",
            },
            "operation_revision": "1",
            "idempotency_key": "p3-rate-direct",
        },
        **headers,
    )
    assert direct.status_code == 409
    assert direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"
