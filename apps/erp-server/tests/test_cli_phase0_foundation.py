"""Phase 0 multi-domain CLI foundation tests."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import StreamingHttpResponse
from ninja import Schema
from tests.test_cli_auth import BASE, pair, post

from erp_server.business import PositiveId, StrictSchema
from erp_server.command_contracts import OperationSpec, SensitivePreview

pytest_plugins = ["tests.test_cli_auth", "tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db


def test_registry_integrity_and_unified_scope_catalog(client, employee):
    from modules.assistant.services import (
        command_manifest,
        registered_scopes,
        scope_catalog,
        scope_presets,
        validate_registry_integrity,
    )
    from modules.iam.services import CLI_SCOPES

    validate_registry_integrity()
    assert set(CLI_SCOPES) == set(registered_scopes())
    assert len(CLI_SCOPES) == len(registered_scopes())

    manifest = command_manifest()
    assert manifest["contract_version"] == "1"
    assert {item["domain"] for item in manifest["domains"]} == {
        "annotation",
        "approval",
        "organization",
        "payroll",
        "hr",
        "integration",
        "iam",
        "audit",
    }
    catalog_scopes = {item["scope"] for item in scope_catalog()}
    assert catalog_scopes == set(registered_scopes())
    assert all(
        item["label"] and item["group_label"] and item["domain_label"]
        for item in manifest["scopes"]
    )

    allowed_purposes = {"ACCEPTANCE", "EVIDENCE", "INVOICE", "PROFIT", "SIGNING"}
    by_id = {command["command_id"]: command for command in manifest["commands"]}
    for command_id, key in (
        ("file.download", "id"),
        ("file.preview", "file_id"),
        ("file.info", "file_id"),
    ):
        file_id_schema = by_id[command_id]["input_schema"]["properties"][key]
        assert set(file_id_schema["x-allowed-file-purposes"]) == allowed_purposes
    assert set(
        by_id["file.upload"]["input_schema"]["properties"]["purpose"]["enum"]
    ) == allowed_purposes | {"REQUIREMENT_ATTACHMENT"}
    assert "submission_round" in by_id["file.download"]["input_schema"]["properties"]
    assert "submission_round" in by_id["application.get"]["input_schema"]["properties"]

    preset_map = {item["name"]: item for item in scope_presets()}
    assert "all:read" in preset_map
    assert "project:read-all" in preset_map
    assert "project:read" in preset_map["project:read-all"]["scopes"]

    _, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    filtered = client.get("/api/v1/assistant/commands?domain=approval", **headers)
    assert filtered.status_code == 200
    commands = filtered.json()["data"]["commands"]
    assert commands
    assert all(row["domain"] == "approval" for row in commands)


def test_consent_and_grants_expose_structured_scope_details(client, employee):
    _, browser = employee
    created = post(
        client,
        BASE + "/device-requests",
        {"device_name": "Work PC", "scopes": ["project:read", "approval:application:approve"]},
    )
    assert created.status_code == 200
    device = created.json()["data"]
    details = {item["scope"]: item for item in device["scope_details"]}
    assert set(details) == {"project:read", "approval:application:approve"}
    assert details["project:read"]["risk"] == "read"
    assert details["project:read"]["group"] == "project"
    assert details["approval:application:approve"]["confirmation_mode"] == "session"
    assert details["approval:application:approve"]["domain"] == "approval"

    consent_get = browser.get(f"{BASE}/device-requests/{device['id']}/consent")
    assert consent_get.status_code == 200
    assert len(consent_get.json()["data"]["scope_details"]) == 2

    approved = post(
        browser,
        f"{BASE}/device-requests/{device['id']}/consent",
        {"approved": True, "scopes": ["project:read", "approval:application:approve"]},
    )
    assert approved.status_code == 200

    grants = browser.get(BASE + "/grants")
    assert grants.status_code == 200
    grant_details = grants.json()["data"]["items"][0]["scope_details"]
    assert {item["scope"] for item in grant_details} == {
        "project:read",
        "approval:application:approve",
    }


def test_generic_command_download_and_upload_endpoints(client, employee, mocker):
    _, browser = employee
    _, tokens = pair(client, browser, scopes=["file:read", "file:write", "project:read"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    mocker.patch(
        "modules.integration.services.download_file",
        return_value=StreamingHttpResponse(
            iter([b"hello-phase0"]), content_type="application/octet-stream"
        ),
    )
    downloaded = post(
        client,
        "/api/v1/assistant/commands/file.download/download",
        {"params": {"id": 42}, "operation_revision": "1"},
        **headers,
    )
    assert downloaded.status_code == 200
    assert b"".join(downloaded.streaming_content) == b"hello-phase0"
    assert downloaded["Cache-Control"] == "private, no-store"

    for ref in ({"application_id": 1}, {"requirement_id": 1}):
        denied = post(
            client,
            "/api/v1/assistant/commands/file.download/download",
            {"params": {"id": 42, **ref}, "operation_revision": "1"},
            **headers,
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "SCOPE_DENIED"

    # Non-download command rejected by generic download endpoint
    wrong_download = post(
        client,
        "/api/v1/assistant/commands/project.get/download",
        {"params": {"id": 1}, "operation_revision": "1"},
        **headers,
    )
    assert wrong_download.status_code == 422

    # Generic multipart upload routes through domain adapter
    upload_mock = mocker.patch(
        "modules.integration.services.cli_upload_command",
        return_value={
            "file_id": 99,
            "project_id": 7,
            "original_name": "demo.txt",
            "content_type": "text/plain",
            "size": 5,
            "purpose": "EVIDENCE",
        },
    )
    uploaded = client.post(
        "/api/v1/assistant/commands/file.upload/upload",
        data={
            "params_json": json.dumps({"project_id": 7, "purpose": "EVIDENCE"}),
            "idempotency_key": "generic-upload-1",
            "operation_revision": "1",
            "file": SimpleUploadedFile("demo.txt", b"hello", content_type="text/plain"),
        },
        **headers,
    )
    assert uploaded.status_code == 200, uploaded.content
    assert uploaded.json()["data"]["file_id"] == 99
    upload_mock.assert_called_once()


def test_multi_domain_dispatch_routes_write_and_sensitive_plan_without_assistant_hardcoding(
    client, employee, monkeypatch
):
    from modules.assistant import registry

    class DummyInput(StrictSchema):
        item_id: PositiveId

    class DummyOut(Schema):
        item_id: int
        status: str

    write_spec = OperationSpec(
        "org.dummy.update",
        ("org", "dummy", "update"),
        "org:dummy:write",
        DummyInput,
        DummyOut,
        "POST /api/v1/organization/dummy",
        domain="organization",
        group="organization",
        title_zh="更新组织测试项",
        risk="write",
        idempotency_mode="required",
    )
    plan_spec = OperationSpec(
        "org.dummy.archive",
        ("org", "dummy", "archive"),
        "org:dummy:archive",
        DummyInput,
        DummyOut,
        "POST /api/v1/organization/dummy/archive",
        domain="organization",
        group="organization",
        title_zh="归档组织测试项",
        risk="write",
        idempotency_mode="required",
        confirmation_mode="session",
    )

    class FakeOrgService:
        def cli_operations(self):
            return (write_spec, plan_spec)

        def cli_write(self, actor, command_id, params):
            return {"item_id": params["item_id"]}, {
                "item_id": params["item_id"],
                "status": "UPDATED",
            }

        def cli_write_result(self, actor, command_id, reference):
            return {"item_id": reference["item_id"], "status": "UPDATED"}

        def cli_sensitive_preview(self, actor, command_id, params, *, lock=False):
            return SensitivePreview(
                canonical_params=params,
                bindings={
                    "item_id": params["item_id"],
                    "result_reference": {"item_id": params["item_id"]},
                },
                impact={"action": command_id, "item_id": params["item_id"]},
            )

        def cli_sensitive_authorize_plan(
            self, actor, command_id, canonical_params, bindings, impact
        ):
            return None

        def cli_sensitive_prepare(self, actor, command_id, params):
            return None

        def cli_sensitive_execute(self, actor, command_id, params, *, key, prepared):
            return {"item_id": params["item_id"]}, {
                "item_id": params["item_id"],
                "status": "ARCHIVED",
            }

        def cli_sensitive_result(self, actor, command_id, reference):
            return {"item_id": reference["item_id"], "status": "ARCHIVED"}

    fake_org = FakeOrgService()
    real_domain_services = registry.domain_services
    real_get_domain = registry.get_domain_service
    monkeypatch.setattr(
        registry,
        "domain_services",
        lambda: {**real_domain_services(), "organization": fake_org},
    )
    monkeypatch.setattr(
        registry,
        "get_domain_service",
        lambda domain: fake_org if domain == "organization" else real_get_domain(domain),
    )

    _, browser = employee
    _, tokens = pair(client, browser, scopes=["org:dummy:write", "org:dummy:archive"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}

    # Multi-domain ordinary write + receipt replay
    write_resp = post(
        client,
        "/api/v1/assistant/commands/org.dummy.update/invoke",
        {"params": {"item_id": 12}, "operation_revision": "1", "idempotency_key": "org-w-1"},
        **headers,
    )
    assert write_resp.status_code == 200, write_resp.content
    assert write_resp.json()["data"] == {"item_id": 12, "status": "UPDATED"}

    # Multi-domain sensitive plan -> Session confirm -> execute
    created = post(
        client,
        "/api/v1/assistant/plans",
        {"command_id": "org.dummy.archive", "operation_revision": "1", "params": {"item_id": 12}},
        **headers,
    )
    assert created.status_code == 200, created.content
    plan_id = created.json()["data"]["id"]

    fetched = client.get(f"/api/v1/assistant/plans/{plan_id}", **headers)
    assert fetched.status_code == 200

    confirmed = post(browser, f"/api/v1/assistant/plans/{plan_id}/confirmation", {})
    assert confirmed.status_code == 200

    executed = post(
        client,
        f"/api/v1/assistant/plans/{plan_id}/execute",
        {"idempotency_key": "org-p-1"},
        **headers,
    )
    assert executed.status_code == 200, executed.content
    assert executed.json()["data"] == {"item_id": 12, "status": "ARCHIVED"}
