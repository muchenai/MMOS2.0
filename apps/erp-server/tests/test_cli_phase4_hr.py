"""Phase 4 verification: HR full lifecycle CLI integration & PII scope isolation."""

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

EXCLUDED_HR_ENDPOINTS = frozenset(
    {
        # 6 unauthenticated public trainee checkout OAuth/session routes
        "GET /api/v1/hr/training-checkout/session",
        "GET /api/v1/hr/training-checkout/oauth/start",
        "GET /api/v1/hr/training-checkout/oauth/callback",
        "POST /api/v1/hr/training-checkout",
        "PUT /api/v1/hr/training-checkout",
        "POST /api/v1/hr/training-checkout/reset",
        # 3 explicit local simulation stubs
        "POST /api/v1/hr/onboarding-samples/{_}/simulate",
        "POST /api/v1/hr/onboarding-samples/{_}/contract-launch",
        "POST /api/v1/hr/onboarding-samples/{_}/contract-receipt",
    }
)


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "Phase4-PC", "scopes": scopes}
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


def test_phase4_hr_registry_coverage_and_security_invariants():
    from erp_server.command_contracts import SCOPE_LABELS
    from modules.assistant.services import command_manifest, validate_registry_integrity
    from modules.hr import services as hr_services

    validate_registry_integrity()
    manifest = command_manifest()
    cmds = manifest["commands"]
    by_id = {cmd["command_id"]: cmd for cmd in cmds}

    assert len(hr_services.cli_operations()) == 201
    assert len(cmds) >= 575

    for scope_entry in manifest["scopes"]:
        assert scope_entry["scope"] in SCOPE_LABELS, scope_entry["scope"]
        assert scope_entry["label"] == SCOPE_LABELS[scope_entry["scope"]]

    # Sensitive PII read scopes MUST NOT be auto-included in any preset
    restricted_hr_scopes = {
        "hr:bank-account:read",
        "hr:onboarding-material:sensitive:read",
        "hr:candidate:attachment:read",
        "hr:person:attachment:read",
        "hr:contract-batch:read",
        "hr:contract-scenario:read",
        "hr:certificate-template:read",
        "hr:certificate-dispatch:read",
        "hr:school-document:read",
    }
    presets = {preset["name"]: set(preset["scopes"]) for preset in manifest["scope_presets"]}
    for preset_name, preset_scopes in presets.items():
        assert preset_scopes.isdisjoint(restricted_hr_scopes), (
            preset_name,
            preset_scopes & restricted_hr_scopes,
        )

    # High-risk HR mutations must enforce ERP Session confirmation
    for sensitive_id in (
        "hr.recruitment-request.review",
        "hr.candidate.training.history-correction",
        "hr.onboarding.register",
        "hr.onboarding.exit",
        "hr.onboarding.registration.retry",
        "hr.onboarding.work-location.apply",
        "hr.onboarding-contract.recover-task",
        "hr.onboarding-contract.verify-retry",
        "hr.onboarding-contract.relaunch",
        "hr.onboarding-contract.termination",
        "hr.onboarding-contract.terms",
        "hr.historical-contract.delete",
        "hr.historical-contract.restore",
        "hr.renewal.signing",
        "hr.renewal.transfer-to-hr",
        "hr.renewal.employee-decision",
        "hr.renewal.pm-decision",
        "hr.renewal.restart",
        "hr.renewal.manual-result",
        "hr.renewal.manual-complete",
        "hr.person.create",
        "hr.person.update",
        "hr.historical-person.apply",
        "hr.person.assignments.submit",
        "hr.person.historical-assignments.save",
        "hr.person.monthly-cost-label.save",
        "hr.person.feishu-source.sync",
        "hr.person.feishu-source.attachments.backfill",
        "hr.person.feishu-employment.sync",
        "hr.work-experience.backfill",
        "hr.personnel-change.release",
    ):
        assert by_id[sensitive_id]["confirmation_mode"] == "session", sensitive_id

    # Async job & binary transports
    assert by_id["hr.onboarding.company-account.request"]["async_mode"] == "job"
    assert by_id["hr.onboarding-material.attachment-corrections.create"]["transport"] == "multipart"
    assert not by_id["hr.onboarding-material.attachment-corrections.create"]["binary_spec"].get(
        "file_optional"
    )
    for opt_upload in ("hr.historical-contract.create", "hr.historical-contract.update"):
        assert by_id[opt_upload]["transport"] == "multipart"
        assert by_id[opt_upload]["binary_spec"].get("file_optional") is True
    for dl_id in (
        "hr.candidate.attachment.download",
        "hr.person.feishu-source.attachment.download",
        "hr.onboarding-contract.pdf",
        "hr.historical-contract.pdf",
        "hr.renewal.pdf",
    ):
        assert by_id[dl_id]["transport"] == "download"
    for exp_id in ("hr.onboarding-contract.export", "hr.historical-contract.export"):
        assert by_id[exp_id]["transport"] == "export"

    # Zero uncovered real business endpoints under /api/v1/hr/
    openapi_path = Path(__file__).parents[3] / "contracts/openapi/schema.json"
    schema = json.loads(openapi_path.read_text(encoding="utf-8"))

    def norm(ref: str) -> str:
        return re.sub(r"\{[^}]+\}", "{_}", ref)

    covered = {norm(cmd["http_reference"]) for cmd in cmds if cmd["http_reference"]}
    uncovered = []
    for path, methods in schema["paths"].items():
        if not path.startswith("/api/v1/hr/"):
            continue
        for method in methods:
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            ref = norm(f"{method.upper()} {path}")
            if ref in EXCLUDED_HR_ENDPOINTS:
                assert ref not in covered, f"Excluded HR endpoint should not be registered: {ref}"
                continue
            if ref not in covered:
                uncovered.append(f"{method.upper()} {path}")
    assert uncovered == []


def test_phase4_hr_reads_scope_isolation_and_domain_filter(client, employee, settings):
    settings.HR_ONBOARDING_ENABLED = True
    user, browser = employee

    # Without granular permission grant, hr.person.list fails closed (403 FORBIDDEN)
    unpriv_headers = _pair_with_scopes(client, browser, ["hr:person:read"])
    denied = post(client, f"{ASSISTANT}/hr.person.list/invoke", {"params": {}}, **unpriv_headers)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    person = _enable_granular_superuser(user)

    # Normal hr:person:read works, while restricted PII scopes stay isolated (403 SCOPE_DENIED)
    headers = _pair_with_scopes(
        client,
        browser,
        [
            "hr:person:read",
            "hr:recruitment:read",
            "hr:candidate:read",
            "hr:training:read",
            "hr:onboarding:read",
            "hr:contract:read",
            "hr:renewal:read",
        ],
    )

    for cmd_id, params in (
        ("hr.person.list", {}),
        ("hr.people-dashboard.get", {}),
        ("hr.recruitment-request.list", {}),
        ("hr.training-policy.list", {}),
        ("hr.historical-contract.list", {}),
        ("hr.renewal.list", {}),
        ("hr.personnel-change.list", {}),
    ):
        resp = post(client, f"{ASSISTANT}/{cmd_id}/invoke", {"params": params}, **headers)
        assert resp.status_code == 200, (cmd_id, resp.content)
        assert resp["Cache-Control"] == "private, no-store"

    # Restricted PII endpoints MUST be rejected when only standard read scopes are granted
    bank_denied = post(
        client,
        f"{ASSISTANT}/hr.person.bank-accounts/invoke",
        {"params": {"person_id": person.pk}},
        **headers,
    )
    assert bank_denied.status_code == 403
    assert bank_denied.json()["error"]["code"] == "SCOPE_DENIED"

    mat_denied = post(
        client,
        f"{ASSISTANT}/hr.onboarding-material.submissions.list/invoke",
        {"params": {}},
        **headers,
    )
    assert mat_denied.status_code == 403
    assert mat_denied.json()["error"]["code"] == "SCOPE_DENIED"

    # Domain filter reports exact 200 HR commands
    _, tokens = pair(client, browser)
    read_headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    resp = client.get(f"{ASSISTANT}?domain=hr", **read_headers)
    assert resp.status_code == 200
    items = resp.json()["data"]["commands"]
    assert len(items) == 200
    assert all(item["domain"] == "hr" for item in items)


def test_phase4_hr_optional_file_upload_and_sensitive_plan_lifecycle(client, employee, mocker):
    user, browser = employee
    person = _enable_granular_superuser(user)

    headers = _pair_with_scopes(
        client,
        browser,
        [
            "hr:contract:write",
            "hr:onboarding-material:write",
            "hr:onboarding:register",
            "hr:person:sync",
        ],
    )

    # 1. Optional-file multipart upload succeeds WITHOUT file (metadata-only) and WITH PDF file
    add_mock = mocker.patch(
        "modules.hr.services.add_historical_contract",
        return_value={"id": 88},
    )
    payload_json = json.dumps(
        {
            "person_id": person.pk,
            "request_key": str(uuid.uuid4()),
            "contract_type": "FULL_TIME",
            "reason": "历史纸质合同补录",
        }
    )
    no_file_resp = client.post(
        f"{ASSISTANT}/hr.historical-contract.create/upload",
        data={
            "params_json": payload_json,
            "idempotency_key": "p4-hc-nofile-1",
            "operation_revision": "1",
        },
        **headers,
    )
    assert no_file_resp.status_code == 200, no_file_resp.content
    assert no_file_resp.json()["data"] == {"id": 88}
    assert add_mock.call_args.args[2] is None

    with_file_resp = client.post(
        f"{ASSISTANT}/hr.historical-contract.create/upload",
        data={
            "params_json": payload_json,
            "idempotency_key": "p4-hc-withfile-1",
            "operation_revision": "1",
            "file": SimpleUploadedFile("contract.pdf", b"%PDF-1.4\n%%EOF\n"),
        },
        **headers,
    )
    assert with_file_resp.status_code == 200, with_file_resp.content
    assert add_mock.call_args.args[2] is not None

    # 2. Required-file multipart upload fails closed (422) when file is omitted
    missing_file = client.post(
        f"{ASSISTANT}/hr.onboarding-material.attachment-corrections.create/upload",
        data={
            "params_json": json.dumps(
                {
                    "intake_id": 1,
                    "field": "identity_file",
                    "expected_version": 1,
                    "reason": "重传清晰件",
                    "request_id": str(uuid.uuid4()),
                }
            ),
            "idempotency_key": "p4-att-missing-file",
            "operation_revision": "1",
        },
        **headers,
    )
    assert missing_file.status_code == 422
    assert missing_file.json()["error"]["code"] == "INVALID_PARAMS"

    # 3. Direct /invoke on sensitive HR command rejected with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/hr.person.feishu-source.sync/invoke",
        {"params": {}, "operation_revision": "1", "idempotency_key": "p4-sync-direct"},
        **headers,
    )
    assert direct.status_code == 409
    assert direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    # 4. Plan -> ERP Session Confirm -> Execute -> Idempotent Replay
    sync_mock = mocker.patch(
        "modules.hr.services.sync_all_personnel_sources",
        return_value={
            "state": "completed",
            "total_people": 1,
            "source_records": 1,
            "synced": 1,
            "unmatched": 0,
            "ambiguous": 0,
            "synced_at": "2026-12-10T04:00:05Z",
        },
    )
    planned = post(
        client,
        PLANS,
        {
            "command_id": "hr.person.feishu-source.sync",
            "operation_revision": "1",
            "params": {},
        },
        **headers,
    )
    assert planned.status_code == 200, planned.content
    plan_id = planned.json()["data"]["id"]

    confirmed = post(browser, f"{PLANS}/{plan_id}/confirmation", {})
    assert confirmed.status_code == 200, confirmed.content

    executed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p4-sync-exec-1"}, **headers
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"]["synced"] == 1
    sync_mock.assert_called_once()

    replayed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p4-sync-exec-1"}, **headers
    )
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["data"]["synced"] == 1
    sync_mock.assert_called_once()
