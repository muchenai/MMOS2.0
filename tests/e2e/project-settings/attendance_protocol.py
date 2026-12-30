"""Whitelisted offline Feishu protocol; no domain API or approval result substitutes."""

import json
import re
from urllib.parse import unquote

import httpx
from attendance_clock import owned_path

DOCUMENT = "syntheticAttendanceApp"
TABLE = "syntheticAttendanceTable"
VIEW = "syntheticAttendanceView"
SHEET_DOCUMENT = "syntheticAttendanceSheet"
SHEET = "sheet"


def respond(request):
    path = owned_path("PROJECT_E2E_ATTENDANCE_PROTOCOL", "attendance-protocol.json")
    body = json.loads(path.read_text(encoding="utf-8"))
    if request.url.host != "open.feishu.cn" or body.get("resource") != [
        DOCUMENT,
        TABLE,
        VIEW,
    ]:
        raise RuntimeError("Non-whitelisted attendance protocol resource")
    endpoint = request.url.path
    if endpoint.startswith("/open-apis/sheets/"):
        sheet = body.get("sheet", {})
        if (
            request.method != "GET"
            or sheet.get("document") != SHEET_DOCUMENT
            or sheet.get("id") != SHEET
        ):
            raise RuntimeError("Non-whitelisted attendance sheet operation")
        values = sheet["values"]
        if endpoint == f"/open-apis/sheets/v3/spreadsheets/{SHEET_DOCUMENT}/sheets/query":
            data = {
                "sheets": [
                    {
                        "sheet_id": SHEET,
                        "grid_properties": {
                            "row_count": len(values),
                            "column_count": max(map(len, values)),
                        },
                    }
                ]
            }
        else:
            prefix = f"/open-apis/sheets/v2/spreadsheets/{SHEET_DOCUMENT}/values/"
            if not endpoint.startswith(prefix):
                raise RuntimeError("Non-whitelisted attendance sheet endpoint")
            span = unquote(endpoint[len(prefix) :])
            match = re.fullmatch(r"sheet!A([1-9][0-9]*):([A-Z]+)([1-9][0-9]*)", span)
            if not match or request.url.params.get("valueRenderOption") != "UnformattedValue":
                raise RuntimeError("Non-whitelisted attendance sheet range")
            start, _, stop = match.groups()
            if not 1 <= int(start) <= int(stop) <= len(values):
                raise RuntimeError("Non-whitelisted attendance sheet bounds")
            data = {
                "valueRange": {
                    "range": span,
                    "revision": sheet["revision"],
                    "values": values[int(start) - 1 : int(stop)],
                }
            }
        return httpx.Response(200, json={"code": 0, "data": data})
    prefix = f"/open-apis/bitable/v1/apps/{DOCUMENT}/tables"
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
