"""Regression tests for NUL-byte guard, production DEBUG=False, and absolute plan URLs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from tests.test_cli_auth import pair, post
from tests.test_cli_plans import make_plan

from modules.assistant.plans import projection
from modules.assistant.registry import all_command_specs

pytest_plugins = ["tests.test_cli_auth", "tests.test_cli_writes", "tests.test_cli_plans"]
pytestmark = pytest.mark.django_db

PNG_WITH_NUL = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
)


def test_direct_rest_query_nul_byte_returns_400_json_without_traceback(client, employee):
    _, browser = employee
    response = browser.get("/api/v1/annotation-projects/projects?search=abc%00def&limit=2")
    assert response.status_code == 400
    assert response["Content-Type"].startswith("application/json")
    assert response["Cache-Control"] == "no-store"
    assert response["X-Request-ID"]
    payload = response.json()
    assert payload == {"detail": "请求参数不能包含空字符（NUL）"}
    assert "Traceback" not in response.content.decode("utf-8")

    key_nul = browser.get("/api/v1/annotation-projects/projects?se%00arch=abc")
    assert key_nul.status_code == 400
    assert key_nul.json() == {"detail": "请求参数不能包含空字符（NUL）"}


def test_cli_json_nul_byte_returns_400_cli_envelope(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser, scopes=["project:read"])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}
    response = client.post(
        "/api/v1/assistant/commands/project.list/invoke",
        data=json.dumps(
            {"params": {"search": "abc\u0000def", "limit": 2}, "operation_revision": "1"}
        ),
        content_type="application/json",
        **headers,
    )
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "INVALID_PARAMS"
    assert body["error"]["type"] == "request_error"
    assert body["meta"]["contract_version"] == "1"
    assert body["meta"]["request_id"] == response["X-Request-ID"]


def test_raw_nul_and_nested_nul_rejected_while_literal_escaped_sequence_allowed(client, employee):
    _, browser = employee
    _, tokens = pair(client, browser, scopes=["project:read"])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}

    raw_nul = client.post(
        "/api/v1/assistant/commands/project.list/invoke",
        data=b'{"params":{"search":"abc\x00def"},"operation_revision":"1"}',
        content_type="application/json",
        **headers,
    )
    assert raw_nul.status_code == 400
    assert raw_nul.json()["error"]["code"] == "INVALID_PARAMS"

    urlencoded_nul = browser.post(
        "/api/v1/iam/session",
        data="search=abc%00def",
        content_type="application/x-www-form-urlencoded",
    )
    assert urlencoded_nul.status_code == 400
    assert urlencoded_nul.json() == {"detail": "请求参数不能包含空字符（NUL）"}

    # Literal six characters "\u0000" (escaped backslash in JSON) is valid text, not U+0000.
    literal = client.post(
        "/api/v1/assistant/commands/project.list/invoke",
        data=json.dumps({"params": {"search": r"\u0000", "limit": 2}, "operation_revision": "1"}),
        content_type="application/json",
        **headers,
    )
    assert literal.status_code != 400


def test_multipart_binary_upload_with_nul_bytes_succeeds_while_params_json_nul_is_rejected(
    client, employee
):
    _, browser = employee
    scope = all_command_specs()["payroll.position-cost.import.upload"].scope
    _, tokens = pair(client, browser, scopes=[scope])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}
    fake_receipt = {
        "archive_id": str(uuid4()),
        "original_file_id": 77,
        "original_name": "binary-payload.png",
        "field_access": {},
    }

    with (
        patch(
            "modules.payroll.services.upload_position_cost_import_file",
            return_value=fake_receipt,
        ),
        patch("modules.payroll.services.position_cost_import_receipt", return_value=fake_receipt),
    ):
        binary_file = SimpleUploadedFile(
            "binary-payload.png", PNG_WITH_NUL, content_type="application/octet-stream"
        )
        ok_resp = client.post(
            "/api/v1/assistant/commands/payroll.position-cost.import.upload/upload",
            {
                "params_json": "{}",
                "idempotency_key": "binary-nul-upload-ok",
                "operation_revision": "1",
                "file": binary_file,
            },
            **headers,
        )
        assert ok_resp.status_code == 200, ok_resp.content

        nul_params_file = SimpleUploadedFile(
            "binary-payload.png", PNG_WITH_NUL, content_type="application/octet-stream"
        )
        bad_params = client.post(
            "/api/v1/assistant/commands/payroll.position-cost.import.upload/upload",
            {
                "params_json": json.dumps({"note": "bad\u0000text"}),
                "idempotency_key": "binary-nul-params-bad",
                "operation_revision": "1",
                "file": nul_params_file,
            },
            **headers,
        )
        assert bad_params.status_code == 422
        assert bad_params.json()["error"]["code"] == "INVALID_PARAMS"


def test_production_settings_force_debug_false_and_unhandled_error_hides_traceback(
    settings, employee
):
    # Verify erp_server.settings.production forces DEBUG=False even if DJANGO_DEBUG=true.
    src_dir = Path(__file__).resolve().parents[1] / "src"
    env = {
        **os.environ,
        "PYTHONPATH": str(src_dir),
        "DJANGO_DEBUG": "true",
        "DJANGO_SECRET_KEY": "test-production-secret-key-not-default",
    }
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "from erp_server.settings import production; print(production.DEBUG)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert probe.stdout.strip() == "False"

    settings.DEBUG = False
    _, browser = employee
    safe_client = Client(raise_request_exception=False)
    safe_client.cookies = browser.cookies
    # Trigger an unhandled exception through an existing API endpoint with DEBUG=False.
    with patch("modules.iam.api.session_info", side_effect=RuntimeError("internal-boom")):
        response = safe_client.get("/api/v1/iam/session")
    assert response.status_code == 500
    body_text = response.content.decode("utf-8", errors="replace")
    assert "Traceback" not in body_text
    assert ".venv" not in body_text
    assert "/app/" not in body_text
    assert "internal-boom" not in body_text


def test_plan_confirmation_url_uses_public_base_url_or_https_proxy_origin(
    client, planned, settings
):
    _, browser, _, headers, payload = planned
    settings.ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1", "mmostest.muchenai.com"]

    # 1. Explicit MMOS_PUBLIC_BASE_URL takes priority across plan create/get/confirmation endpoints.
    settings.MMOS_PUBLIC_BASE_URL = "https://mmostest.muchenai.com/"
    plan = make_plan(client, planned)
    expected = f"https://mmostest.muchenai.com/cli/plans/{plan['id']}"
    assert plan["confirmation_url"] == expected

    fetched = client.get(f"/api/v1/assistant/plans/{plan['id']}", **headers)
    assert fetched.status_code == 200
    assert fetched.json()["data"]["confirmation_url"] == expected

    confirm_view = browser.get(f"/api/v1/assistant/plans/{plan['id']}/confirmation")
    assert confirm_view.status_code == 200
    assert confirm_view.json()["data"]["confirmation_url"] == expected

    confirmed = post(browser, f"/api/v1/assistant/plans/{plan['id']}/confirmation", {})
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["confirmation_url"] == expected

    # 2. Without MMOS_PUBLIC_BASE_URL, honors Host + X-Forwarded-Proto=https reverse proxy headers.
    settings.MMOS_PUBLIC_BASE_URL = ""
    proxied = post(
        client,
        "/api/v1/assistant/plans",
        payload,
        HTTP_HOST="mmostest.muchenai.com",
        HTTP_X_FORWARDED_PROTO="https",
        **headers,
    )
    assert proxied.status_code == 200, proxied.content
    proxied_plan = proxied.json()["data"]
    assert (
        proxied_plan["confirmation_url"]
        == f"https://mmostest.muchenai.com/cli/plans/{proxied_plan['id']}"
    )

    # 3. Also honors RFC 7239 Forwarded: proto=https.
    rfc_proxied = post(
        client,
        "/api/v1/assistant/plans",
        payload,
        HTTP_HOST="mmostest.muchenai.com",
        HTTP_FORWARDED="for=203.0.113.10;proto=https",
        **headers,
    )
    assert rfc_proxied.status_code == 200, rfc_proxied.content
    rfc_plan = rfc_proxied.json()["data"]
    assert (
        rfc_plan["confirmation_url"] == f"https://mmostest.muchenai.com/cli/plans/{rfc_plan['id']}"
    )

    # 4. Calling projection(plan) directly without request remains backwards compatible.
    fake_plan = MagicMock()
    fake_plan.pk = uuid4()
    fake_plan.command_id = "requirement.unpublish"
    fake_plan.operation_revision = "1"
    fake_plan.canonical_params = {}
    fake_plan.params_digest = "d"
    fake_plan.bindings = {}
    fake_plan.bindings_digest = "b"
    fake_plan.impact = {}
    fake_plan.confirmed_at = None
    fake_plan.consumed_at = None
    fake_plan.expires_at = MagicMock(
        isoformat=lambda: "2099-01-01T00:00:00+00:00",
        __le__=lambda self, other: False,
    )
    assert projection(fake_plan)["confirmation_url"] == f"/cli/plans/{fake_plan.pk}"
