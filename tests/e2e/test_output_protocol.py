"""Protocol guard regression; no Django database, sessions or external calls."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

spec = importlib.util.spec_from_file_location(
    "output_protocol", Path(__file__).parent / "project-settings" / "output_protocol.py"
)
protocol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(protocol)


class OutputProtocolTests(unittest.TestCase):
    def test_attendance_sheet_selected_grid_and_revision_are_read_only(self):
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + "b" * 32
            directory = Path(parent) / database
            directory.mkdir()
            file = directory / "attendance-protocol.json"
            file.write_text(
                json.dumps(
                    {
                        "resource": [
                            "syntheticAttendanceApp",
                            "syntheticAttendanceTable",
                            "syntheticAttendanceView",
                        ],
                        "sheet": {
                            "document": "syntheticAttendanceSheet",
                            "id": "sheet",
                            "revision": "42",
                            "values": [["员工编号", "项目编号"], ["SYN1", "P1"]],
                        },
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.dict(
                    os.environ, POSTGRES_DB=database, PROJECT_E2E_ATTENDANCE_PROTOCOL=str(file)
                ),
                patch.object(
                    sys, "path", [str(Path(__file__).parent / "project-settings"), *sys.path]
                ),
            ):
                endpoint = "https://open.feishu.cn/open-apis/sheets/v3/spreadsheets/syntheticAttendanceSheet/sheets/query"
                try:
                    response = protocol.respond(httpx.Request("GET", endpoint))
                except (RuntimeError, KeyError):
                    response = None
                self.assertIsNotNone(response, "Owned attendance Sheets protocol is missing")
                self.assertEqual(
                    response.json()["data"]["sheets"][0]["grid_properties"],
                    {"row_count": 2, "column_count": 2},
                )
                span = "sheet!A2:B2"
                response = protocol.respond(
                    httpx.Request(
                        "GET",
                        "https://open.feishu.cn/open-apis/sheets/v2/spreadsheets/syntheticAttendanceSheet/values/"
                        + span,
                        params={"valueRenderOption": "ToString"},
                    )
                )
                self.assertEqual(
                    response.json()["data"]["valueRange"],
                    {"range": span, "revision": "42", "values": [["SYN1", "P1"]]},
                )
                for method, url in [
                    ("POST", endpoint),
                    ("GET", endpoint.replace("syntheticAttendanceSheet", "realBusiness")),
                    ("GET", endpoint.replace("open.feishu.cn", "unsafe.example")),
                ]:
                    with self.assertRaises((RuntimeError, KeyError)):
                        protocol.respond(httpx.Request(method, url))

    def test_exact_owned_path_and_resource_guards(self):
        with tempfile.TemporaryDirectory() as parent:
            file = Path(parent) / "output-protocol.json"
            with (
                patch.dict(
                    os.environ,
                    POSTGRES_DB="real_business",
                    PROJECT_E2E_OUTPUT_PROTOCOL=str(file),
                ),
                self.assertRaises(RuntimeError),
            ):
                protocol.fixture_path()
            with (
                patch.dict(
                    os.environ,
                    POSTGRES_DB="erp_e2e_" + "a" * 32,
                    PROJECT_E2E_OUTPUT_PROTOCOL=str(file),
                ),
                self.assertRaises(RuntimeError),
            ):
                protocol.fixture_path()

    def test_hidden_view_and_batch_evidence_distinguish_present_absent_and_forbidden(
        self,
    ):
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + "a" * 32
            directory = Path(parent) / database
            directory.mkdir()
            file = directory / "output-protocol.json"
            file.write_text(
                json.dumps(
                    {
                        "resource": [protocol.DOCUMENT, protocol.TABLE, protocol.VIEW],
                        "headers": ["日期"],
                        "records": [
                            {
                                "record_id": "syntheticHidden",
                                "fields": {"日期": "2026-10-14"},
                            },
                            {
                                "record_id": "syntheticForbidden",
                                "fields": {"日期": "2026-10-14"},
                            },
                        ],
                        "hidden": ["syntheticHidden", "syntheticForbidden"],
                        "forbidden": ["syntheticForbidden"],
                    }
                ),
                encoding="utf-8",
            )
            endpoint = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{protocol.DOCUMENT}/tables/{protocol.TABLE}/records"
            with (
                patch.dict(
                    os.environ,
                    POSTGRES_DB=database,
                    PROJECT_E2E_OUTPUT_PROTOCOL=str(file),
                ),
                httpx.Client(transport=httpx.MockTransport(protocol.respond)) as client,
            ):
                self.assertEqual(
                    client.get(endpoint, params={"view_id": protocol.VIEW}).json()["data"]["items"],
                    [],
                )
                self.assertEqual(len(client.get(endpoint).json()["data"]["items"]), 2)
                evidence = client.post(
                    endpoint + "/batch_get",
                    json={
                        "record_ids": [
                            "syntheticHidden",
                            "syntheticForbidden",
                            "syntheticAbsent",
                        ]
                    },
                ).json()["data"]
                self.assertEqual(evidence["records"][0]["record_id"], "syntheticHidden")
                self.assertEqual(evidence["forbidden_record_ids"], ["syntheticForbidden"])
                self.assertEqual(evidence["absent_record_ids"], ["syntheticAbsent"])
                with self.assertRaises(RuntimeError):
                    client.get(
                        "https://open.feishu.cn/open-apis/bitable/v1/apps/actualTenant/tables"
                    )
                with self.assertRaises(RuntimeError):
                    client.delete(endpoint)


if __name__ == "__main__":
    unittest.main()
