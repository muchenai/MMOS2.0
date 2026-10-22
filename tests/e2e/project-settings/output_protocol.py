"""Synthetic Feishu HTTP protocol; only explicit runner-owned resources are allowed."""

import json
import os
import re
from pathlib import Path

import httpx

DOCUMENT = "syntheticOutputApp"
TABLE = "syntheticOutputTable"
VIEW = "syntheticOutputView"


def fixture_path():
    database = os.environ.get("POSTGRES_DB", "")
    path = Path(os.environ["PROJECT_E2E_OUTPUT_PROTOCOL"]).resolve()
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or path.parent.name != database
        or path.name != "output-protocol.json"
    ):
        raise RuntimeError("Synthetic output protocol requires exact owned fixture")
    return path


def respond(request):
    if "/apps/syntheticAttendanceApp/" in request.url.path or re.fullmatch(
        r"/open-apis/sheets/v[23]/spreadsheets/syntheticAttendanceSheet/(?:sheets/query|values/[^/]+)",
        request.url.path,
    ):
        from attendance_protocol import respond as attendance_response

        return attendance_response(request)
    path = fixture_path()
    body = json.loads(path.read_text(encoding="utf-8"))
    if body.get("resource") != [DOCUMENT, TABLE, VIEW] or request.url.host != "open.feishu.cn":
        raise RuntimeError("Non-whitelisted synthetic output resource")
    endpoint = request.url.path
    prefix = f"/open-apis/bitable/v1/apps/{DOCUMENT}/tables"
    if endpoint == "/open-apis/auth/v3/tenant_access_token/internal" and request.method == "POST":
        if json.loads(request.content) != {
            "app_id": "synthetic-project-e2e",
            "app_secret": "synthetic-not-a-real-secret",
        }:
            raise RuntimeError("Non-synthetic project table credentials")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "tenant_access_token": "synthetic-offline-token",
                "expire": 7200,
            },
        )
    if not (endpoint == prefix or endpoint.startswith(prefix + f"/{TABLE}/")):
        raise RuntimeError("Non-whitelisted synthetic output endpoint")
    if body.get("fail") and endpoint.endswith("/records"):
        return httpx.Response(200, json={"code": 99991672, "msg": "synthetic access denied"})
    if endpoint == prefix and request.method == "GET":
        data = {"items": [{"table_id": TABLE}], "has_more": False}
    elif endpoint == prefix + f"/{TABLE}/views" and request.method == "GET":
        data = {"items": [{"view_id": VIEW}], "has_more": False}
    elif endpoint == prefix + f"/{TABLE}/fields" and request.method == "GET":
        data = {
            "items": [{"field_name": field} for field in body["headers"]],
            "has_more": False,
        }
    elif endpoint == prefix + f"/{TABLE}/records" and request.method == "GET":
        # This synthetic view deliberately hides specified records; batch_get sees original table.
        if request.url.params.get("view_id") not in (None, VIEW):
            raise RuntimeError("Non-whitelisted synthetic view")
        hidden = body.get("hidden", []) if request.url.params.get("view_id") == VIEW else []
        records = [row for row in body["records"] if row["record_id"] not in hidden]
        data = {"items": records, "has_more": False}
        body["record_reads"] = body.get("record_reads", 0) + 1
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    elif endpoint == prefix + f"/{TABLE}/records/batch_get" and request.method == "POST":
        requested = json.loads(request.content)["record_ids"]
        if any(
            not isinstance(key, str) or not re.fullmatch(r"synthetic[A-Za-z0-9]+", key)
            for key in requested
        ):
            raise RuntimeError("Non-whitelisted synthetic record")
        forbidden = [key for key in requested if key in body.get("forbidden", [])]
        by_id = {row["record_id"]: row for row in body["records"]}
        data = {
            "records": [by_id[key] for key in requested if key in by_id and key not in forbidden],
            "forbidden_record_ids": forbidden,
            "absent_record_ids": [
                key for key in requested if key not in by_id and key not in forbidden
            ],
        }
    else:
        raise RuntimeError("Non-whitelisted synthetic protocol operation")
    return httpx.Response(200, json={"code": 0, "data": data})


def install():
    fixture_path()
    from modules.integration.feishu.table_client import FeishuTableClient

    original = FeishuTableClient.__init__

    def synthetic_client(self, transport=None):
        original(self, transport=httpx.MockTransport(respond))

    FeishuTableClient.__init__ = synthetic_client
