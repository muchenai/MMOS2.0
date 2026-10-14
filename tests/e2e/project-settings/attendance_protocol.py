"""Whitelisted offline Feishu protocol; no domain API or approval result substitutes."""

import json

import httpx
from attendance_clock import owned_path

DOCUMENT = "syntheticAttendanceApp"
TABLE = "syntheticAttendanceTable"
VIEW = "syntheticAttendanceView"


def respond(request):
    path = owned_path("PROJECT_E2E_ATTENDANCE_PROTOCOL", "attendance-protocol.json")
    body = json.loads(path.read_text(encoding="utf-8"))
    if request.url.host != "open.feishu.cn" or body.get("resource") != [
        DOCUMENT,
        TABLE,
        VIEW,
    ]:
        raise RuntimeError("Non-whitelisted attendance protocol resource")
    prefix = f"/open-apis/bitable/v1/apps/{DOCUMENT}/tables"
    endpoint = request.url.path
    if request.method != "GET" or not (
        endpoint == prefix or endpoint.startswith(prefix + f"/{TABLE}/")
    ):
        raise RuntimeError("Non-whitelisted attendance protocol operation")
    if endpoint == prefix:
        data = {"items": [{"table_id": TABLE}], "has_more": False}
    elif endpoint == prefix + f"/{TABLE}/views":
        data = {"items": [{"view_id": VIEW}], "has_more": False}
    elif endpoint == prefix + f"/{TABLE}/fields":
        data = {
            "items": [{"field_name": field} for field in body["headers"]],
            "has_more": False,
        }
    elif endpoint == prefix + f"/{TABLE}/records":
        if request.url.params.get("view_id") not in (None, VIEW):
            raise RuntimeError("Non-whitelisted attendance view")
        data = {"items": body["records"], "has_more": False}
    else:
        raise RuntimeError("Non-whitelisted attendance protocol endpoint")
    return httpx.Response(200, json={"code": 0, "data": data})
