"""Phase 1 verification: Project Center full CLI integration."""

import io
import json
import re
from pathlib import Path

import pytest
from django.http import FileResponse
from tests.test_cli_auth import BASE, pair, post

pytest_plugins = ["tests.test_cli_auth", "tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db
ASSISTANT = "/api/v1/assistant/commands"
PLANS = "/api/v1/assistant/plans"


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "Phase1-PC", "scopes": scopes}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    consent = post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def test_phase1_registry_coverage_and_security_invariants():
    from erp_server.command_contracts import SCOPE_LABELS
    from modules.annotation import (
        cli_execution,
        cli_operating,
        cli_output_attendance,
        cli_project_extra,
    )
    from modules.assistant.services import command_manifest, validate_registry_integrity

    validate_registry_integrity()
    manifest = command_manifest()
    cmds = manifest["commands"]
    by_id = {cmd["command_id"]: cmd for cmd in cmds}

    # Phase 1 no longer exposes the retired external trial approval.
    assert len(cli_project_extra.operations()) == 55
    for command in (
        "project.manual-close",
        "acceptance.batch-approve.preview",
        "acceptance.batch-approve",
    ):
        assert by_id[command]["availability"] == "not_enabled"
        assert by_id[command]["reason_code"] == "WEB_ONLY"
        assert command not in cli_project_extra.WRITE_IDS | cli_project_extra.SENSITIVE_IDS

    assert by_id["trial.resources"]["scope"] == "trial:read"
    assert "trial.failure-decision" not in by_id
    assert "trial:failure-decision" not in SCOPE_LABELS
    assert "trial.result" in by_id and "trial.correction" in by_id
    assert len(cli_execution.operations()) == 57
    assert by_id["application.new-people-options"]["scope"] == "application:read"
    assert by_id["application.unified"]["scope"] == "application:unified"
    assert len(cli_output_attendance.operations()) == 66
    assert by_id["attendance.project.member"]["scope"] == "attendance:read"
    assert len(cli_operating.operations()) == 24
    assert len(cmds) >= 262

    # Every registered scope has an explicit Chinese label
    for scope_entry in manifest["scopes"]:
        assert scope_entry["scope"] in SCOPE_LABELS, scope_entry["scope"]
        assert scope_entry["label"] == SCOPE_LABELS[scope_entry["scope"]]

    # Restricted PII identity reveal scope is excluded from auto-generated read presets
    presets_by_name = {
        preset["name"]: set(preset["scopes"]) for preset in manifest["scope_presets"]
    }
    assert "part-time-settlement:identity:read" not in presets_by_name["all:read"]
    assert "part-time-settlement:identity:read" not in presets_by_name["attendance:read-all"]

    # Dev/test-only attendance test-clock is excluded
    for cmd in cmds:
        assert "attendance/test-clock" not in cmd["http_reference"]

    # High-risk Phase 1 mutations require ERP Session confirmation
    for sensitive_id in (
        "project.create",
        "project.member-permissions.update",
        "project.company.change",
        "project.signing.update",
        "quotation.amendment.submit",
        "quotation.adjustment.resolve",
        "acceptance.group.approve",
        "subproject.application.save",
        "subproject.application.submit",
        "subproject.application.withdraw",
        "scheduling.action",
        "external-person.verify",
        "incentive-plan.associate",
        "output.sync-request.create",
        "output.person-types.reclassification.confirm",
        "attendance.month-change.confirm",
        "attendance.months.fill",
        "attendance.month-effective.edit",
        "attendance.months.duplicates.reconcile",
        "part-time-settlement.line.link",
        "operating.sources.rate.save",
        "operating.sources.monthly-days.save",
    ):
        assert by_id[sensitive_id]["confirmation_mode"] == "session", sensitive_id

    # Async background job command declares async_mode="job"
    assert by_id["part-time-settlement.refresh"]["async_mode"] == "job"

    # Binary attachment download commands declare transport="download"
    assert by_id["project.contract.attachment.download"]["transport"] == "download"
    education = by_id["project.personnel.education-attachment.download"]
    assert education["transport"] == "download"
    assert education["scope"] == "project:personnel:education-attachment:read"
    assert all(education["scope"] not in scopes for scopes in presets_by_name.values())
    assert {
        by_id[cmd]["scope"] for cmd in ("project.personnel.list", "project.personnel.profile")
    } == {"project:personnel:read"}
    assert by_id["part-time-settlement.attachment.download"]["transport"] == "download"

    # Verify zero uncovered Phase 1 OpenAPI routes under /api/v1/annotation-projects/
    openapi_path = Path(__file__).parents[3] / "contracts/openapi/schema.json"
    schema = json.loads(openapi_path.read_text(encoding="utf-8"))

    def norm(ref: str) -> str:
        return re.sub(r"\{[^}]+\}", "{_}", ref)

    covered = {norm(cmd["http_reference"]) for cmd in cmds}
    from modules.assistant.registry import EQUIVALENT_FILE_ENDPOINTS

    for path, command in EQUIVALENT_FILE_ENDPOINTS.items():
        assert by_id[command]["availability"] == "available"
        covered.add(path)
    uncovered = []
    for path, methods in schema["paths"].items():
        if not path.startswith("/api/v1/annotation-projects/"):
            continue
        rel = path[len("/api/v1/annotation-projects/") :]
        if rel.startswith("attendance/test-clock"):
            continue
        if any(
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
                "customers",
                "customer-companies",
                "customer-company-options",
                "customer-contacts",
                "customer-contact-options",
                "customer-projects",
                "customer-visits",
                "customer-visit-contact-options",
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
        ):
            continue
        if rel.endswith("/review") and any(
            rel.startswith(p)
            for p in (
                "applications/",
                "quotations/",
                "acceptances/",
                "subprojects/applications/",
                "output-sync-requests/",
                "attendance/month-changes/",
                "quotation-amendments/",
            )
        ):
            continue
        for method in methods:
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            ref = f"{method.upper()} {path}"
            if norm(ref) not in covered:
                uncovered.append(ref)
    assert uncovered == []


def test_phase1_reads_cache_control_and_restricted_identity_scope(client, employee, mocker):
    user, browser = employee
    headers = _pair_with_scopes(
        client,
        browser,
        [
            "project:read",
            "scheduling:read",
            "notification:read",
            "reminder:read",
            "output:read",
            "attendance:read",
            "part-time-settlement:read",
            "operating:read",
        ],
    )

    # Normal Phase 1 reads across all 4 adapters execute live domain services & set no-store
    cap_resp = post(client, f"{ASSISTANT}/project.capabilities/invoke", {"params": {}}, **headers)
    assert cap_resp.status_code == 200, cap_resp.content
    assert cap_resp["Cache-Control"] == "private, no-store"

    notif_resp = post(
        client, f"{ASSISTANT}/notification.unread-count/invoke", {"params": {}}, **headers
    )
    assert notif_resp.status_code == 200, notif_resp.content
    assert "unread_count" in notif_resp.json()["data"]

    rem_resp = post(client, f"{ASSISTANT}/reminder.unread-count/invoke", {"params": {}}, **headers)
    assert rem_resp.status_code == 200, rem_resp.content
    assert "unread_count" in rem_resp.json()["data"]

    att_cap = post(
        client,
        f"{ASSISTANT}/attendance.months.capabilities/invoke",
        {"params": {}},
        **headers,
    )
    assert att_cap.status_code == 200, att_cap.content
    assert "can_read" in att_cap.json()["data"]

    op_cap = post(client, f"{ASSISTANT}/operating.capabilities/invoke", {"params": {}}, **headers)
    assert op_cap.status_code == 200, op_cap.content
    assert "can_view" in op_cap.json()["data"]

    # Sensitive PII identity reveal is denied without explicit identity scope
    denied = post(
        client,
        f"{ASSISTANT}/part-time-settlement.line.identity/invoke",
        {"params": {"line_id": 1}},
        **headers,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "SCOPE_DENIED"

    # Explicitly authorizing part-time-settlement:identity:read invokes the live service
    id_headers = _pair_with_scopes(client, browser, ["part-time-settlement:identity:read"])
    reveal = mocker.patch(
        "modules.annotation.services.reveal_part_time_identity",
        return_value={"id": 1, "identity_number": "110101199001011234"},
    )
    allowed = post(
        client,
        f"{ASSISTANT}/part-time-settlement.line.identity/invoke",
        {"params": {"line_id": 1}},
        **id_headers,
    )
    assert allowed.status_code == 200, allowed.content
    assert allowed["Cache-Control"] == "private, no-store"
    assert allowed.json()["data"]["id"] == 1
    reveal.assert_called_once_with(user, 1)


def test_phase1_binary_downloads_route_via_generic_download_endpoint(client, employee, mocker):
    user, browser = employee
    headers = _pair_with_scopes(
        client, browser, ["project:contract:read", "part-time-settlement:read"]
    )

    contract_dl = mocker.patch(
        "modules.integration.services.download_contract_attachment",
        return_value=FileResponse(
            io.BytesIO(b"%PDF-1.4 contract"),
            as_attachment=True,
            filename="contract.pdf",
            content_type="application/pdf",
        ),
    )
    resp = post(
        client,
        f"{ASSISTANT}/project.contract.attachment.download/download",
        {"params": {"contract_id": 12, "attachment_id": 34}},
        **headers,
    )
    assert resp.status_code == 200
    assert b"".join(resp.streaming_content) == b"%PDF-1.4 contract"
    assert resp["Cache-Control"] == "private, no-store"
    contract_dl.assert_called_once_with(user, 12, 34, preview=False)

    pt_dl = mocker.patch(
        "modules.integration.services.part_time_settlement_attachment",
        return_value=FileResponse(
            io.BytesIO(b"xlsx-bytes"),
            as_attachment=True,
            filename="settlement.xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    )
    resp2 = post(
        client,
        f"{ASSISTANT}/part-time-settlement.attachment.download/download",
        {"params": {"record_id": 5, "attachment_index": 0}},
        **headers,
    )
    assert resp2.status_code == 200
    assert b"".join(resp2.streaming_content) == b"xlsx-bytes"
    pt_dl.assert_called_once_with(user, 5, 0)

    # Calling /invoke on a download command fails closed with 422 STREAM_REQUIRED
    bad = post(
        client,
        f"{ASSISTANT}/project.contract.attachment.download/invoke",
        {"params": {"contract_id": 12, "attachment_id": 34}},
        **headers,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "STREAM_REQUIRED"


def test_phase1_ordinary_write_and_idempotent_replay(client, employee):
    _, browser = employee
    headers = _pair_with_scopes(client, browser, ["notification:read", "notification:write"])

    first = post(
        client,
        f"{ASSISTANT}/notification.read-all/invoke",
        {"params": {}, "operation_revision": "1", "idempotency_key": "p1-notif-1"},
        **headers,
    )
    assert first.status_code == 200, first.content
    assert first.json()["data"] == {"ok": True}

    replay = post(
        client,
        f"{ASSISTANT}/notification.read-all/invoke",
        {"params": {}, "operation_revision": "1", "idempotency_key": "p1-notif-1"},
        **headers,
    )
    assert replay.status_code == 200, replay.content
    assert replay.json()["data"] == {"ok": True}


def test_phase1_sensitive_plan_lifecycle_and_stale_rejection(client, ctx, settings):
    from django.test import Client

    from granular_helpers import grant_operation
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.MMOS_CLI_INSTANCE_ID = "phase1-sensitive-test"
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()

    grant_operation(ctx.person, "annotation.view_project", "self")

    headers = _pair_with_scopes(
        client, browser, ["project:read", "project:member-permissions:write"]
    )
    current = post(
        client,
        f"{ASSISTANT}/project.member-permissions.get/invoke",
        {"params": {"project_id": ctx.project.pk}},
        **headers,
    )
    assert current.status_code == 200, current.content
    perm_data = current.json()["data"]
    pa_defaults = list(perm_data["defaults"]["PA"])
    new_pa = ["project_read"] if len(pa_defaults) > 1 else pa_defaults
    if new_pa == pa_defaults:
        extra_key = next(
            action["key"]
            for action in perm_data["actions"]
            if action["delegable"] and action["key"] not in pa_defaults
        )
        new_pa = [*pa_defaults, extra_key]

    payload = {
        "project_id": ctx.project.pk,
        "version": perm_data["version"],
        "defaults": {"PA": new_pa, "QA": perm_data["defaults"]["QA"]},
        "members": [],
    }

    # Direct invoke must fail closed with 409 CONFIRMATION_REQUIRED
    direct = post(
        client,
        f"{ASSISTANT}/project.member-permissions.update/invoke",
        {"params": payload, "operation_revision": "1", "idempotency_key": "direct-reject"},
        **headers,
    )
    assert direct.status_code == 409
    assert direct.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    retired = post(
        client,
        PLANS,
        {
            "command_id": "project.member-permissions.update",
            "operation_revision": "1",
            "params": {**payload, "defaults": {"PA": ["trial_pass"], "QA": []}},
        },
        **headers,
    )
    assert retired.status_code == 422, retired.content

    # Plan -> ERP Session Confirm -> Execute -> Idempotent Replay
    planned = post(
        client,
        PLANS,
        {
            "command_id": "project.member-permissions.update",
            "operation_revision": "1",
            "params": payload,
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
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p1-perm-exec-1"}, **headers
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"]["version"] == perm_data["version"] + 1

    # Replay with same idempotency_key returns live current result
    replayed = post(
        client, f"{PLANS}/{plan_id}/execute", {"idempotency_key": "p1-perm-exec-1"}, **headers
    )
    assert replayed.status_code == 200, replayed.content
    assert replayed.json()["data"]["version"] == perm_data["version"] + 1

    # Stale version in a new plan fails with 409 STATE_CONFLICT
    stale = post(
        client,
        PLANS,
        {
            "command_id": "project.member-permissions.update",
            "operation_revision": "1",
            "params": payload,
        },
        **headers,
    )
    assert stale.status_code == 409


def test_phase1_domain_filter_supports_all_project_center_groups(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    for group in ("project", "execution", "output", "attendance", "operating"):
        resp = client.get(f"{ASSISTANT}?domain={group}", **headers)
        assert resp.status_code == 200, (group, resp.content)
        items = resp.json()["data"]["commands"]
        assert len(items) > 0, group
        assert all(item["group"] == group for item in items)
