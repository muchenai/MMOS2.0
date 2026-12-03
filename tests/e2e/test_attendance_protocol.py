"""Exact-owned attendance protocol and scoped clock; never call external services."""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx


def module(name):
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).parent / "project-settings" / (name + ".py")
    )
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


sys.path.insert(0, str(Path(__file__).parent / "project-settings"))
protocol = module("attendance_protocol")
clock = module("attendance_clock")


class AttendanceProtocolTests(unittest.TestCase):
    def test_owned_attendance_records_do_not_modify_the_independent_clock(self):
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + "b" * 32
            directory = Path(parent) / database
            directory.mkdir()
            path = directory / "attendance-protocol.json"
            clock_path = directory / "attendance-clock.json"
            snapshot = {"now": "2026-10-03T23:59:59+08:00"}
            clock_path.write_text(json.dumps(snapshot), encoding="utf-8")
            path.write_text(
                json.dumps(
                    {
                        "resource": [
                            "syntheticAttendanceApp",
                            "syntheticAttendanceTable",
                            "syntheticAttendanceView",
                        ],
                        "headers": ["员工编号"],
                        "records": [
                            {
                                "record_id": "syntheticAttendanceOne",
                                "fields": {"员工编号": "SYNTH-ONE"},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                POSTGRES_DB=database,
                PROJECT_E2E_ATTENDANCE_PROTOCOL=str(path),
                PROJECT_E2E_ATTENDANCE_CLOCK=str(clock_path),
            ):
                try:
                    response = protocol.respond(
                        httpx.Request(
                            "GET",
                            "https://open.feishu.cn/open-apis/bitable/v1/apps/syntheticAttendanceApp/tables/syntheticAttendanceTable/records?view_id=syntheticAttendanceView",
                        )
                    )
                except RuntimeError:
                    self.fail("Exact owned attendance read should be accepted")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json()["data"]["items"][0]["record_id"],
                    "syntheticAttendanceOne",
                )
                self.assertEqual(json.loads(clock_path.read_text()), snapshot)
                with self.assertRaises(RuntimeError):
                    protocol.respond(
                        httpx.Request(
                            "GET",
                            "https://open.feishu.cn/open-apis/bitable/v1/apps/syntheticAttendanceApp/tables/syntheticAttendanceTable/records?view_id=realView",
                        )
                    )
                with self.assertRaises(RuntimeError):
                    protocol.respond(
                        httpx.Request(
                            "GET",
                            "https://actual.example/open-apis/bitable/v1/apps/syntheticAttendanceApp/tables",
                        )
                    )
                with self.assertRaises(RuntimeError):
                    protocol.respond(
                        httpx.Request(
                            "DELETE",
                            "https://open.feishu.cn/open-apis/bitable/v1/apps/syntheticAttendanceApp/tables/syntheticAttendanceTable/records",
                        )
                    )

    def test_clock_only_changes_attendance_now_and_delegates_other_timezone_behavior(
        self,
    ):
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + "c" * 32
            directory = Path(parent) / database
            directory.mkdir()
            path = directory / "attendance-clock.json"
            path.write_text(json.dumps({"now": "2026-10-03T23:59:59+08:00"}))
            original = SimpleNamespace(
                now=lambda: datetime(2026, 10, 14, tzinfo=UTC),
                localdate=lambda: "real-date",
            )
            with patch.dict(
                os.environ, POSTGRES_DB=database, PROJECT_E2E_ATTENDANCE_CLOCK=str(path)
            ):
                attendance = clock.AttendanceClock(original)
                observed = datetime(2026, 10, 12, tzinfo=UTC)
                self.assertEqual(
                    attendance.now().isoformat(), "2026-10-03T23:59:59+08:00"
                )
                self.assertEqual(attendance.now(real_now=observed), attendance.now())
                self.assertEqual(
                    original.now().isoformat(), "2026-10-14T00:00:00+00:00"
                )
                self.assertEqual(attendance.localdate(), "real-date")
                path.write_text("{}")
                self.assertEqual(attendance.now(), original.now())
                self.assertEqual(attendance.now(real_now=observed), observed)
            with (
                patch.dict(
                    os.environ,
                    POSTGRES_DB="real_business",
                    PROJECT_E2E_ATTENDANCE_CLOCK=str(path),
                ),
                self.assertRaises(RuntimeError),
            ):
                clock.AttendanceClock(original).now()


if __name__ == "__main__":
    unittest.main()
