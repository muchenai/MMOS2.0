"""The static gate must fail closed and preserve all three source scopes."""

import importlib.util
import json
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


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class LegacyRetirementRatchetTests(unittest.TestCase):
    def tree(self, root: Path, baseline=None):
        modules = root / "apps/erp-server/src/modules"
        write(
            modules / "hr/use_cases/access.py",
            "from modules.iam import services as iam\n"
            "# business_permissions_enabled() in a comment never counts\n"
            "TEXT = 'user.has_perm(x) in a string never counts'\n"
            "def allowed(actor):\n"
            "    if iam.business_permissions_enabled():\n"
            "        return True\n"
            "    return actor.has_perm('hr.view_people') or actor.get_all_permissions()\n",
        )
        write(
            modules / "iam/use_cases/business_authorization.py",
            "def business_permissions_enabled():\n"
            "    return True\n"
            "def caller():\n"
            "    return business_permissions_enabled()\n",
        )
        # Tests and migrations are outside the runtime scope.
        write(
            modules / "hr/tests/test_access.py", "business_permissions_enabled()\nu.has_perm(1)\n"
        )
        write(modules / "hr/migrations/0001_x.py", "business_permissions_enabled()\n")
        web = root / "apps/web-admin/src"
        write(web / "app/Routes.tsx", 'if (c.permissions_mode === "LEGACY") {}\n')
        write(web / "app/Routes.test.tsx", 'c.permissions_mode = "LEGACY";\n')
        write(web / "test/fixtures.ts", 'permissions_mode: "LEGACY"\n')
        if baseline is not None:
            write(root / MODULE.LEGACY_BASELINE, json.dumps(baseline))

    def test_counts_only_runtime_calls_and_production_frontend_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(root)
            self.assertEqual(
                MODULE.legacy_retirement_counts(root),
                {
                    "business_permissions_enabled_calls": 2,
                    "django_permission_api_calls": 2,
                    "frontend_permissions_mode_references": 1,
                },
            )

    def test_growth_fails_and_shrink_only_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(
                root,
                {
                    "_comment": "ignored",
                    "business_permissions_enabled_calls": 1,
                    "django_permission_api_calls": 5,
                    "frontend_permissions_mode_references": 1,
                },
            )
            errors, notes = MODULE.check_legacy_retirement_ratchet(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("business_permissions_enabled_calls = 2", errors[0])
        self.assertEqual(len(notes), 1)
        self.assertIn("django_permission_api_calls = 2", notes[0])

    def test_missing_or_invalid_baseline_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(root)
            errors, _ = MODULE.check_legacy_retirement_ratchet(root)
            self.assertEqual(len(errors), 1)
            write(root / MODULE.LEGACY_BASELINE, json.dumps({"django_permission_api_calls": True}))
            errors, _ = MODULE.check_legacy_retirement_ratchet(root)
        self.assertEqual(len(errors), len(MODULE.LEGACY_COUNTS))

    def test_repository_is_within_committed_baseline(self):
        errors, _ = MODULE.check_legacy_retirement_ratchet()
        self.assertEqual(errors, [])

    def test_ratchet_failure_fails_static_gate_after_other_checks(self):
        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(MODULE, "check_service_boundaries", return_value=[]),
            patch.object(MODULE, "check_legacy_retirement_ratchet", return_value=(["grew"], [])),
        ):
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 6)
