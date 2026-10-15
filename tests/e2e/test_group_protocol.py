"""Owned protocol guards; no database or outbound requests."""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "group_protocol", Path(__file__).parent / "project-settings" / "group_protocol.py"
)
protocol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(protocol)


class GroupProtocolTests(unittest.TestCase):
    def test_requires_database_owner_pid_and_exact_sessions_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = "erp_e2e_" + "a" * 32
            folder = Path(temporary) / database
            folder.mkdir()
            fixture = folder / "group-protocol.json"
            fixture.write_text("{}", encoding="utf-8")
            (folder / "sessions.json").write_text("{}", encoding="utf-8")
            marker = folder / "owner.json"
            marker.write_text(
                json.dumps({"database": database, "runner_pid": os.getpid()}),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                POSTGRES_DB=database,
                PROJECT_E2E_GROUP_PROTOCOL=str(fixture),
                PROJECT_E2E_FIXTURES=str(folder / "sessions.json"),
                PROJECT_E2E_RUNNER_PID=str(os.getpid()),
            ):
                self.assertEqual(protocol.fixture_path(), fixture.resolve())
                with (
                    patch.dict(os.environ, POSTGRES_DB="production"),
                    self.assertRaises(RuntimeError),
                ):
                    protocol.fixture_path()
                with (
                    patch.dict(os.environ, PROJECT_E2E_RUNNER_PID="0"),
                    self.assertRaises(RuntimeError),
                ):
                    protocol.fixture_path()
                with (
                    patch.dict(
                        os.environ, PROJECT_E2E_FIXTURES=str(folder / "other.json")
                    ),
                    self.assertRaises(RuntimeError),
                ):
                    protocol.fixture_path()
