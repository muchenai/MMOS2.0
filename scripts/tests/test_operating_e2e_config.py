"""The new live acceptance remains exact-file opt-in and keeps runner guards."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OperatingE2EConfigTests(unittest.TestCase):
    def collect(self, selector, revision="1"):
        pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
        self.assertIsNotNone(pnpm)
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "sessions.json"
            fixture.write_text("{}", encoding="utf-8")
            environment = {
                **os.environ,
                "E2E_BASE_URL": "",
                "POSTGRES_DB": "erp_e2e_" + uuid.uuid4().hex,
                "PROJECT_E2E_FIXTURES": str(fixture),
                "PROJECT_E2E_MODE": "GRANULAR",
                "PROJECT_E2E_FRONTEND_PORT": "62000",
                "PROJECT_E2E_BACKEND_PORT": "62001",
                "PROJECT_E2E_FLOW_REVISION": revision,
                "PROJECT_E2E_BROWSER_PARTITION": "",
            }
            return subprocess.run(
                [
                    pnpm,
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.project.config.ts",
                    selector,
                    "--list",
                    "--reporter=json",
                ],
                cwd=ROOT / "tests/e2e",
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

    def test_exact_operating_file_collects_one_real_session_flow(self):
        result = self.collect("operating-live.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["suites"][0]["file"], "operating-live.spec.ts")
        self.assertEqual(len(payload["suites"][0]["specs"]), 1)

    def test_existing_selector_does_not_load_the_new_flow(self):
        result = self.collect("position-costs.spec.ts")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["suites"])
        self.assertNotIn("operating-live.spec.ts", [suite["file"] for suite in payload["suites"]])

    def test_revision_seven_cannot_mix_the_revision_one_fixture_flow(self):
        result = self.collect("operating-live.spec.ts", revision="7")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("revision 1 fixture partition", result.stderr + result.stdout)
