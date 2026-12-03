"""Regression coverage for environment mistakes, shard isolation and false greens."""

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.test_gate import backend


class BackendGateTests(unittest.TestCase):
    def test_sdk_import_failure_has_short_environment_guidance_without_private_details(self):
        with (
            patch("importlib.import_module", side_effect=ModuleNotFoundError("private-detail")),
            self.assertRaises(backend.ConfigurationError) as raised,
        ):
            backend.check_sdk_import()
        self.assertIn("UV_PROJECT_ENVIRONMENT", str(raised.exception))
        self.assertNotIn("private-detail", str(raised.exception))

    def test_installed_sdk_is_importable_without_network_or_credentials(self):
        backend.check_sdk_import()

    def environment(self, index=0):
        return backend.shard_environment(
            {"PATH": "keep", "FEISHU_APP_SECRET": "must-not-leak", "CELERY_BROKER_URL": "bad"},
            "a123456789ab",
            index,
            55444,
            55445,
            "test-only",
            Path("/repo"),
        )

    def snapshot(self, env):
        return {
            "settings": "erp_server.settings.test",
            "database": env["POSTGRES_DB"],
            "host": "127.0.0.1",
            "port": "55444",
            "test_database": backend.test_database_name(env["POSTGRES_DB"]),
            "cache": env["REDIS_URL"],
            "broker": env["CELERY_BROKER_URL"],
            "result": env["CELERY_RESULT_BACKEND"],
        }

    def test_all_shards_have_disjoint_databases_and_all_three_redis_stores(self):
        envs = [self.environment(i) for i in range(4)]
        self.assertEqual(len({e["POSTGRES_DB"] for e in envs}), 4)
        self.assertEqual(len({backend.test_database_name(e["POSTGRES_DB"]) for e in envs}), 4)
        self.assertEqual(len({e[k] for e in envs for k in backend.REDIS_KEYS}), 12)
        self.assertEqual(envs[1]["REDIS_URL"], "redis://127.0.0.1:55445/3")
        self.assertEqual(envs[1]["CELERY_BROKER_URL"], "redis://127.0.0.1:55445/4")
        self.assertEqual(envs[1]["CELERY_RESULT_BACKEND"], "redis://127.0.0.1:55445/5")
        self.assertNotIn("FEISHU_APP_SECRET", envs[0])
        self.assertEqual(envs[0]["PATH"], "keep")

    def test_missing_celery_environment_is_rejected_before_connection(self):
        env = self.environment()
        snapshot = self.snapshot(env)
        del env["CELERY_RESULT_BACKEND"]
        with self.assertRaisesRegex(ValueError, "CELERY_RESULT_BACKEND"):
            backend.validate_config(env, snapshot)

    def test_real_preflight_reports_missing_key_without_connecting_or_leaking_secret(self):
        repo = Path(__file__).resolve().parents[2]
        env = backend.shard_environment(
            os.environ, "a123456789ab", 0, 9, 9, "must-not-appear", repo
        )
        del env["CELERY_RESULT_BACKEND"]
        result = subprocess.run(
            [sys.executable, str(repo / "scripts/test-backend.py"), "preflight"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("CELERY_RESULT_BACKEND", result.stdout)
        self.assertNotIn("must-not-appear", result.stdout + result.stderr)

    def test_resolved_defaults_or_different_test_database_are_rejected(self):
        env = self.environment()
        for key, value in (
            ("broker", "redis://localhost:6379/1"),
            ("test_database", "enterprise_erp"),
            ("settings", "erp_server.settings.production"),
        ):
            with self.subTest(key=key):
                snapshot = self.snapshot(env)
                snapshot[key] = value
                with self.assertRaises(ValueError):
                    backend.validate_config(env, snapshot)

    def test_same_redis_db_with_different_hostname_spelling_is_rejected(self):
        env = self.environment()
        env["CELERY_BROKER_URL"] = "redis://localhost:55445/0"
        with self.assertRaises(ValueError):
            backend.validate_config(env, self.snapshot(env))

    def test_matching_resolved_settings_are_accepted(self):
        env = self.environment()
        backend.validate_config(env, self.snapshot(env))

    def test_invalid_shard_and_run_identity_fail_closed(self):
        for index in (-1, 4, True):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.environment(index)

    def test_worker_test_database_names_require_protected_prefix_and_valid_count(self):
        protected = backend.test_database_name("enterprise_erp")
        self.assertEqual(
            backend.worker_test_database_names(protected, 3),
            [f"{protected}_gw0", f"{protected}_gw1", f"{protected}_gw2"],
        )
        with self.assertRaises(backend.ConfigurationError):
            backend.worker_test_database_names("enterprise_erp", 2)
        for bad in (0, 9, True):
            with self.subTest(workers=bad), self.assertRaises(backend.ConfigurationError):
                backend.worker_test_database_names(protected, bad)

    def test_two_workers_really_overlap_without_reordering_results(self):
        barrier = threading.Barrier(2)

        def worker(index):
            barrier.wait(timeout=5)
            return index

        self.assertEqual(backend.parallel_groups([0, 1], worker, 2), [0, 1])

    def test_worker_failure_is_not_swallowed(self):
        def worker(index):
            raise ValueError("failed shard")

        with self.assertRaisesRegex(ValueError, "failed shard"):
            backend.parallel_groups([0], worker, 1)

    def test_result_requires_exact_coverage_exit_success_and_no_xml_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "result.xml"
            nodes = ["tests/test_example.py::test_ok"]
            report.write_text(
                '<testsuite><testcase classname="tests.test_example" '
                'name="test_ok" time="1"/></testsuite>'
            )
            backend.validate_results(nodes, [report], [0])
            with self.assertRaises(ValueError):
                backend.validate_results(nodes, [report], [1])
            with self.assertRaises(ValueError):
                backend.validate_results(
                    nodes + ["tests/test_example.py::test_missing"], [report], [0]
                )
            report.write_text(
                '<testsuite><testcase classname="tests.test_example" '
                'name="test_ok" time="1"><failure/></testcase></testsuite>'
            )
            with self.assertRaises(ValueError):
                backend.validate_results(nodes, [report], [0])


if __name__ == "__main__":
    unittest.main()
