"""Deployment helpers must retain WAL-backed schedule data and refuse overwrite."""

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class ProjectJobsTests(unittest.TestCase):
    def run_tenant_check(self, settings_value, *command, client_id="synthetic-login-app"):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "guard_settings.py").write_text(
                "SECRET_KEY = 'synthetic-test-only'\n"
                f"FEISHU_ALLOWED_TENANT_KEYS = {settings_value!r}\n"
                f"FEISHU_CLIENT_ID = {client_id!r}\n",
                encoding="utf-8",
            )
            environment = {
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "guard_settings",
                "PYTHONPATH": folder,
                # An environment value must not mask an empty effective setting.
                "FEISHU_ALLOWED_TENANT_KEYS": "env-tenant-must-not-mask-settings",
                "FEISHU_CLIENT_ID": "env-login-app-must-not-mask-settings",
            }
            return subprocess.run(
                [sys.executable, str(self.helper_path()), *command],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

    def helper_path(self):
        return Path(__file__).parents[2] / "deploy/project-jobs/runtime_checks.py"

    def test_tenant_check_rejects_empty_effective_settings(self):
        for value in ([], None, ["", " "], "tenant-string-is-not-a-list"):
            with self.subTest(value=value):
                result = self.run_tenant_check(value, "check-identity")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("FEISHU_ALLOWED_TENANT_KEYS", result.stderr)
                self.assertNotIn("env-tenant-must-not-mask-settings", result.stderr)

    def test_tenant_check_reports_only_canonical_count_and_fingerprint(self):
        first = self.run_tenant_check(
            ["synthetic-b", "synthetic-a", "synthetic-a"], "check-identity"
        )
        second = self.run_tenant_check(["synthetic-a", "synthetic-b"], "check-identity")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        summary = json.loads(first.stdout)
        self.assertEqual(summary, json.loads(second.stdout))
        self.assertEqual(summary["allowed_tenant_count"], 2)
        self.assertRegex(summary["allowed_tenant_fingerprint"], r"^[0-9a-f]{64}$")
        self.assertNotIn("synthetic-a", first.stdout)
        self.assertNotIn("synthetic-b", first.stdout)
        self.assertNotIn("synthetic-login-app", first.stdout)
        self.assertRegex(summary["iam_configuration_fingerprint"], r"^[0-9a-f]{64}$")
        other = self.run_tenant_check(
            ["synthetic-a", "synthetic-b"], "check-identity", client_id="other-login-app"
        )
        self.assertNotEqual(
            summary["iam_configuration_fingerprint"],
            json.loads(other.stdout)["iam_configuration_fingerprint"],
        )

    def test_identity_check_rejects_missing_login_app_id(self):
        for client_id in ("", " ", None):
            with self.subTest(client_id=client_id):
                result = self.run_tenant_check(
                    ["synthetic-tenant"], "check-identity", client_id=client_id
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("FEISHU_CLIENT_ID", result.stderr)
                self.assertNotIn("env-login-app-must-not-mask-settings", result.stderr)

    def test_start_refuses_empty_settings_before_running_command(self):
        result = self.run_tenant_check(
            [], "start", sys._base_executable, "-c", "print('consumer-started')"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FEISHU_ALLOWED_TENANT_KEYS", result.stderr)
        self.assertNotIn("consumer-started", result.stdout)

    def test_start_runs_command_after_validating_effective_settings(self):
        result = self.run_tenant_check(
            ["synthetic-tenant"], "start", sys._base_executable, "-c", "print('consumer-started')"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("consumer-started", result.stdout)
        self.assertNotIn("synthetic-tenant", result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is not installed")
    def test_compose_delivers_app_env_and_guards_both_services(self):
        with tempfile.TemporaryDirectory() as folder:
            app_env = Path(folder, "app.env")
            app_env.write_text(
                "FEISHU_ALLOWED_TENANT_KEYS=synthetic-tenant\nFEISHU_CLIENT_ID=synthetic-login-app\n",
                encoding="utf-8",
            )
            deployment_env = Path(folder, "deployment.env")
            deployment_env.write_text("", encoding="utf-8")
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith(("PROJECT_JOBS_", "FEISHU_"))
            }
            environment.update(
                {
                    f"PROJECT_JOBS_{name}": value
                    for name, value in {
                        "COMPOSE_PROJECT": "tenant-guard-test",
                        "IMAGE": "synthetic-image:never-run",
                        "APP_ENV_FILE": str(app_env),
                        "SETTINGS_MODULE": "guard_settings",
                        "SETTINGS_DIR": folder,
                        "MEDIA_DIR": folder,
                        "STATE_DIR": folder,
                        "NETWORK": "synthetic-network",
                        "DB_HOST": "synthetic-db",
                        "REDIS_URL": "redis://synthetic-redis:6379/0",
                        "BROKER_URL": "redis://synthetic-redis:6379/1",
                        "RESULT_URL": "redis://synthetic-redis:6379/2",
                        "QUEUES": "synthetic-project,synthetic-attendance",
                        "WORKER_NODE": "synthetic@worker",
                    }.items()
                }
            )
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    str(deployment_env),
                    "-f",
                    str(self.helper_path().with_name("compose.yaml")),
                    "config",
                    "--format",
                    "json",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for service in json.loads(result.stdout)["services"].values():
                self.assertEqual(
                    service["environment"]["FEISHU_ALLOWED_TENANT_KEYS"], "synthetic-tenant"
                )
                self.assertEqual(service["environment"]["FEISHU_CLIENT_ID"], "synthetic-login-app")
                self.assertEqual(
                    service.get("entrypoint"), ["python", "/ops/runtime_checks.py", "start"]
                )

    def helper(self):
        path = Path(__file__).parents[2] / "deploy/project-jobs/runtime_checks.py"
        self.assertTrue(path.exists(), "portable runtime helper is missing")
        spec = importlib.util.spec_from_file_location("project_jobs_runtime", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_snapshot_contains_uncheckpointed_wal_and_keeps_source(self):
        helper = self.helper()
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "schedule", Path(folder) / "snapshot"
            with closing(sqlite3.connect(source)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE Dict (key BLOB PRIMARY KEY, value BLOB)")
                db.execute("INSERT INTO Dict VALUES (?, ?)", (b"entries", b"trusted-payload"))
                db.commit()
                helper.snapshot_schedule(source, target)
                with closing(sqlite3.connect(target.as_uri() + "?immutable=1", uri=True)) as copied:
                    self.assertEqual(
                        copied.execute("SELECT value FROM Dict").fetchone()[0], b"trusted-payload"
                    )
                self.assertEqual(db.execute("SELECT count(*) FROM Dict").fetchone()[0], 1)

    def test_snapshot_refuses_existing_target_and_missing_source(self):
        helper = self.helper()
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "missing", Path(folder) / "preserved"
            target.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                helper.snapshot_schedule(source, target)
            self.assertEqual(target.read_bytes(), b"keep")
            with self.assertRaises(FileNotFoundError):
                helper.snapshot_schedule(source, Path(folder) / "new")
            self.assertFalse((Path(folder) / "new").exists())

    def test_snapshot_rejects_non_schedule_database(self):
        helper = self.helper()
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "other", Path(folder) / "snapshot"
            with closing(sqlite3.connect(source)) as db:
                db.execute("CREATE TABLE unrelated (value TEXT)")
            with self.assertRaises(ValueError):
                helper.snapshot_schedule(source, target)
            self.assertFalse(target.exists())
