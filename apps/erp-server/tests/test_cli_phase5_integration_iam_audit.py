"""Phase 5 verification: Integration, Feishu, IAM, Audit + Global OpenAPI Coverage Gate."""

import json
from pathlib import Path

import pytest
from tests.test_cli_auth import BASE, pair, post

pytest_plugins = ["tests.test_cli_auth"]
pytestmark = pytest.mark.django_db
ASSISTANT = "/api/v1/assistant/commands"
PLANS = "/api/v1/assistant/plans"


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "Phase5-PC", "scopes": scopes}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    consent = post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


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


def test_phase5_global_zero_uncovered_business_endpoint_coverage_and_invariants():
    from erp_server.command_contracts import SCOPE_LABELS
    from modules.assistant.registry import RESTRICTED_READ_SCOPES
    from modules.assistant.services import (
        command_manifest,
        find_uncovered_business_endpoints,
        validate_registry_integrity,
    )

    validate_registry_integrity()
    manifest = command_manifest()
    cmds = manifest["commands"]
    by_id = {cmd["command_id"]: cmd for cmd in cmds}

    # Exact full-system domain counts across all 8 MMOS runtime business domains
    by_domain = {d["domain"]: d["command_count"] for d in manifest["domains"]}
    assert by_domain == {
        "annotation": 370,
        "approval": 37,
        "organization": 32,
        "payroll": 185,
        "hr": 200,
        "integration": 95,
        "iam": 15,
        "audit": 3,
    }
    assert len(cmds) == 937
    assert by_id["requirement.attachment.ocr-extract"]["scope"] == "requirement:ocr"
    approval_link = by_id["payroll.closing.approval-link"]
    assert approval_link["http_reference"] == "POST /api/v1/payroll/closing/approval-link"
    assert approval_link["risk"] == "write"
    assert approval_link["availability"] == "available"

    # Every registered scope has an explicit Chinese label
    for scope_entry in manifest["scopes"]:
        assert scope_entry["scope"] in SCOPE_LABELS, scope_entry["scope"]
        assert scope_entry["label"] == SCOPE_LABELS[scope_entry["scope"]]

    # All 5 restricted PII read scopes stay excluded from every auto preset
    presets = {preset["name"]: set(preset["scopes"]) for preset in manifest["scope_presets"]}
    for preset_name, preset_scopes in presets.items():
        assert preset_scopes.isdisjoint(RESTRICTED_READ_SCOPES), (
            preset_name,
            preset_scopes & RESTRICTED_READ_SCOPES,
        )

    # Phase 5 high-risk writes enforce ERP Session confirmation
    for sensitive_id in (
        "iam.authorization.save",
        "iam.authorization.delete",
        "iam.person-link.create",
        "integration.contract-source.create",
        "integration.contract-source.update",
        "integration.contract-source.delete",
        "integration.project-group.configs.update",
        "integration.project-incentive.sources.create",
        "integration.project-incentive.sources.update",
        "integration.project-incentive.backfill.confirm",
        "integration.feishu.mappings.person.save",
        "integration.feishu.mappings.department.save",
        "integration.feishu.mappings.position.save",
        "integration.feishu.approval-mappings.save",
        "integration.feishu.directory.batches.confirm",
        "integration.feishu.directory.accounts.confirm",
        "integration.feishu.person-links.preview.confirm",
        "integration.feishu.approvals.attendance-backfill",
        "integration.feishu.approval-execution.configs.save",
        "integration.feishu.outing-approvals.requests.submit",
    ):
        assert by_id[sensitive_id]["confirmation_mode"] == "session", sensitive_id

    # Deprecated protocol explicitly marked not_enabled
    legacy = by_id["integration.feishu.directory.items.legacy-resolve"]
    assert legacy["availability"] == "not_enabled"
    assert legacy["reason_code"] == "DEPRECATED_PROTOCOL"

    # GLOBAL OpenAPI coverage gate across the ENTIRE MMOS backend!
    openapi_path = Path(__file__).parents[3] / "contracts/openapi/schema.json"
    schema = json.loads(openapi_path.read_text(encoding="utf-8"))
    uncovered = find_uncovered_business_endpoints(schema)
    assert uncovered == [], f"Uncovered business endpoints remain: {uncovered}"
    synthetic = {
        "paths": {
            "/api/v1/health": {"get": {}},
            "/api/v1/assistant/commands": {"get": {}},
            "/api/v1/iam/avatar/{version}": {"get": {}, "post": {}},
            "/api/v1/annotation-projects/unregistered-probe/{item_id}": {"post": {}},
        }
    }
    assert find_uncovered_business_endpoints(synthetic) == [
        "POST /api/v1/annotation-projects/unregistered-probe/{item_id}",
        "POST /api/v1/iam/avatar/{version}",
    ]


def test_phase5_integration_iam_audit_reads_and_domain_filtering(client, employee):
    user, browser = employee

    # Unauthorized non-superuser cannot read IAM authorization state
    unpriv = _pair_with_scopes(client, browser, ["iam:authorization:read"])
    denied = post(client, f"{ASSISTANT}/iam.authorization.state/invoke", {"params": {}}, **unpriv)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    _enable_granular_superuser(user)

    headers = _pair_with_scopes(
        client,
        browser,
        [
            "audit:security-events:read",
            "iam:authorization:read",
            "iam:person-link:read",
            "integration:runtime-status:read",
            "integration:contract-source:read",
            "integration:candidate-sync:read",
            "integration:finance-approval:read",
            "integration:project-group:read",
            "integration:project-incentive:read",
            "integration:feishu:read",
            "integration:feishu:directory:read",
            "integration:feishu:approval:read",
            "integration:feishu:outing:read",
        ],
    )

    for cmd_id, params in (
        ("audit.security-events", {}),
        ("iam.authorization.state", {}),
        ("iam.user.options", {}),
        ("iam.person-link.options", {}),
        ("integration.runtime-status", {}),
        ("integration.contract-source.capabilities", {}),
        ("integration.candidate-sync.list", {}),
        ("integration.finance-approval.list", {}),
        ("integration.project-group.configs.list", {}),
        ("integration.project-incentive.sources.list", {}),
        ("integration.feishu.configs.list", {}),
        ("integration.feishu.directory.batches.list", {}),
        ("integration.feishu.approvals.list", {}),
        ("integration.feishu.outing-approvals.list", {}),
    ):
        resp = post(client, f"{ASSISTANT}/{cmd_id}/invoke", {"params": params}, **headers)
        assert resp.status_code == 200, (cmd_id, resp.content)
        assert resp["Cache-Control"] == "private, no-store"

    # Domain filter returns exact counts for integration, iam, audit
    _, tokens = pair(client, browser)
    read_headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    avatar = "/api/v1/iam/avatar/" + "a" * 64
    assert client.get(avatar, **read_headers).status_code == 401
    assert client.get(avatar, {"person_id": 1}, **read_headers).status_code == 401
    for domain, expected in (("integration", 95), ("iam", 15), ("audit", 3)):
        resp = client.get(f"{ASSISTANT}?domain={domain}", **read_headers)
        assert resp.status_code == 200
        items = resp.json()["data"]["commands"]
        assert len(items) == expected, (domain, len(items))
        assert all(item["domain"] == domain for item in items)


def test_phase5_iam_sensitive_plan_lifecycle_and_deprecated_integration_rejection(client, employee):
    from modules.hr.models import Person
    from modules.iam.models import FeishuIdentity, UserPersonLink
    from modules.iam.services import provision_access

    user, browser = employee
    _enable_granular_superuser(user)

    target_login = provision_access(
        tenant_key="tenant-test", employee_no="E99", display_name="Target User"
    )
    FeishuIdentity.objects.create(
        user=target_login.user,
        app_id="test-app",
        tenant_key="tenant-test",
        open_id="open-e99",
        employee_no="E99",
    )
    target_person = Person.objects.create(
        employee_no="E99",
        name="Target User",
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status="EMPLOYED",
    )

    headers = _pair_with_scopes(
        client,
        browser,
        [
            "iam:person-link:write",
            "integration:feishu:directory:write",
            "integration:feishu:directory:confirm",
        ],
    )

    # 1. Deprecated protocol fails closed with 409 COMMAND_NOT_ENABLED
    disabled = post(
        client,
        f"{ASSISTANT}/integration.feishu.directory.items.legacy-resolve/invoke",
        {
            "params": {"batch_id": 1, "open_id": "ou_old", "action": "skip"},
            "operation_revision": "1",
            "idempotency_key": "p5-legacy-1",
        },
        **headers,
    )
    assert disabled.status_code == 409
    assert disabled.json()["error"]["code"] == "COMMAND_NOT_ENABLED"

    # 2. Direct /invoke on iam.person-link.create rejected with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/iam.person-link.create/invoke",
        {
            "params": {"user_id": target_login.user_id, "person_id": target_person.pk},
            "operation_revision": "1",
            "idempotency_key": "p5-link-direct",
        },
        **headers,
    )
    assert direct.status_code == 409
    assert direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    # 3. Full Plan -> ERP Session Confirm -> Execute -> Idempotent Replay for iam.person-link.create
    planned = post(
        client,
        PLANS,
        {
            "command_id": "iam.person-link.create",
            "operation_revision": "1",
            "params": {"user_id": target_login.user_id, "person_id": target_person.pk},
        },
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan_id = planned.json()["data"]["id"]

    confirmed = post(browser, f"{PLANS}/{plan_id}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content

    executed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p5-link-exec-1"}, **headers
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"] == {
        "user_id": target_login.user_id,
        "person_id": target_person.pk,
    }
    assert UserPersonLink.objects.filter(
        user_id=target_login.user_id, person_id=target_person.pk
    ).exists()

    replayed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p5-link-exec-1"}, **headers
    )
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["data"] == {
        "user_id": target_login.user_id,
        "person_id": target_person.pk,
    }
