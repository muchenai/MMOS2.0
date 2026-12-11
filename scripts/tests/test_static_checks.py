"""The static gate must fail closed and preserve all three source scopes."""

import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "static_checks", Path(__file__).parents[1] / "static_checks.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class StaticChecksTests(unittest.TestCase):
    def test_covers_backend_tools_and_nested_e2e_without_shell_globs(self):
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0)

        with patch.object(MODULE.subprocess, "run", side_effect=run):
            self.assertEqual(MODULE.main(), 0)
        self.assertEqual(len(calls), 6)
        self.assertEqual(calls[0][1]["cwd"], MODULE.ROOT / "apps/erp-server")
        self.assertEqual(calls[0][0][-1], ".")
        self.assertIn("scripts/tests", calls[2][0])
        self.assertIn("scripts/static_checks.py", calls[2][0])
        self.assertIn("scripts/test-backend.py", calls[2][0])
        self.assertIn("deploy/project-jobs", calls[2][0])
        self.assertEqual(calls[4][0][-1], "tests/e2e")
        for command, kwargs in calls:
            self.assertNotIn("*", " ".join(command))
            self.assertFalse(kwargs.get("shell", False))
            self.assertEqual(command[:3], [MODULE.sys.executable, "-m", "ruff"])
        self.assertIn("--check", calls[1][0])
        self.assertNotIn("--fix", calls[0][0])

    def test_lint_failure_stops_gate_and_preserves_exit_code(self):
        with patch.object(
            MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 2)
        ) as run:
            self.assertEqual(MODULE.main(), 2)
        self.assertEqual(run.call_count, 1)

    def test_format_failure_is_not_swallowed(self):
        with patch.object(
            MODULE.subprocess,
            "run",
            side_effect=[subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)],
        ) as run:
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 2)

    def test_service_boundary_violations_fail_static_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_dst = root / "apps/erp-server/tests/architecture/boundary_scan.py"
            scanner_dst.parent.mkdir(parents=True)
            shutil.copy2(
                MODULE.ROOT / "apps/erp-server/tests/architecture/boundary_scan.py", scanner_dst
            )
            bad = root / "apps/erp-server/src/modules/integration/use_cases/bad.py"
            bad.parent.mkdir(parents=True)
            bad.write_text(
                "from modules.hr.use_cases.onboarding_access import permits_material_review\n",
                encoding="utf-8",
            )
            good = root / "apps/erp-server/src/modules/integration/use_cases/good.py"
            good.write_text(
                "from modules.hr.services import require_onboarding_offer_sync_access\n",
                encoding="utf-8",
            )
            errors = MODULE.check_service_boundaries(root)
            self.assertEqual(len(errors), 1)
            self.assertIn("integration/use_cases/bad.py:1:", errors[0])

        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(
                MODULE,
                "check_service_boundaries",
                return_value=["integration/use_cases/bad.py:1: 禁止依赖其他模块内部实现"],
            ),
        ):
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 6)
