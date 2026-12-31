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

STORAGE_MANIFEST = {
    "storage_backend": "LOCAL",
    "storage_config_version": "",
    "storage_profile_fingerprint": "synthetic-local-profile",
}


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

    def test_run_refuses_invalid_iam_before_running_command_or_infrastructure_checks(self):
        for tenants, client_id, field in (
            ([], "synthetic-login-app", "FEISHU_ALLOWED_TENANT_KEYS"),
            (["synthetic-tenant"], "", "FEISHU_CLIENT_ID"),
        ):
            with self.subTest(field=field):
                result = self.run_tenant_check(
                    tenants,
                    "run",
                    "--role",
                    "worker",
                    "--node",
                    "synthetic@worker",
                    "--queues",
                    "synthetic-project",
                    "--",
                    sys._base_executable,
                    "-c",
                    "print('consumer-started')",
                    client_id=client_id,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stderr.strip(), f"runtime_check_failed:{field}_invalid")
                self.assertNotIn("consumer-started", result.stdout)

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is not installed")
    def test_runtime_overlay_supervises_existing_services_with_one_shared_config(self):
        compose = self.helper_path().parents[1] / "compose"
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder, "project-settings.json")
            config.write_text("{}", encoding="utf-8")
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "-f",
                    str(compose / "compose.yaml"),
                    "-f",
                    str(compose / "compose.runtime.yaml"),
                    "config",
                    "--format",
                    "json",
                ],
                env={
                    **os.environ,
                    "PROJECT_JOBS_SETTINGS_DIR": folder,
                    "PROJECT_JOBS_QUEUES": "celery,other",
                    "PROJECT_JOBS_WORKER_NODE": "celery@runtime-test",
                    "PROJECT_JOBS_BEAT_SCHEDULE": "/state/retained-schedule",
                },
                text=True,
                capture_output=True,
                check=True,
            )
        spec = json.loads(result.stdout)
        services = spec["services"]
        self.assertFalse({"project-worker", "project-beat"} & services.keys())
        for name in ("erp-server", "celery-worker", "celery-beat"):
            service = services[name]
            path = service["environment"]["FEISHU_PROJECT_APP_CONFIG_FILE"]
            mounts = {item["target"]: item["source"] for item in service["configs"]}
            self.assertEqual(mounts[path], "project_app_settings")
            media = [v for v in service.get("volumes", []) if v["target"] == "/app/media"]
            self.assertEqual(len(media), 1, name)
            self.assertEqual(media[0]["source"], "django-media")
            self.assertFalse(media[0].get("read_only", False))
            if name == "erp-server":
                continue
            role = name.removeprefix("celery-")
            cmd = service["command"]
            self.assertEqual(mounts[cmd[1]], "project_runtime_checks")
            self.assertEqual(cmd[2:5], ["run", "--role", role])
            self.assertEqual(cmd[cmd.index("--queues") + 1], "celery,other")
            child = cmd[cmd.index("--") + 1 :]
            self.assertIn(role, child)
            if role == "worker":
                self.assertEqual(child[child.index("-n") + 1], cmd[cmd.index("--node") + 1])
                self.assertEqual(child[child.index("-Q") + 1], "celery,other")
                self.assertIn("--concurrency=2", child)
            else:
                self.assertIn("--schedule=/state/retained-schedule", child)
                self.assertEqual(
                    service["depends_on"]["celery-worker"]["condition"],
                    "service_healthy",
                )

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
            services = json.loads(result.stdout)["services"]
            monitor = services["project-reminder-monitor"]
            self.assertFalse(monitor.get("depends_on"))
            self.assertEqual(
                monitor["command"],
                ["python", "manage.py", "monitor_reminders", "--interval", "60"],
            )
            self.assertEqual(monitor["environment"]["FEISHU_PROJECT_APP_CONFIG_FILE"], "")
            self.assertEqual(monitor["environment"]["FEISHU_PROJECT_APP_ID"], "")
            self.assertEqual(monitor["environment"]["FEISHU_PROJECT_APP_SECRET"], "")
            self.assertEqual(
                monitor["environment"]["REMINDER_PROJECT_APP_CONFIG_FILE"],
                "/runtime/project-settings.json",
            )
            self.assertEqual(monitor["environment"]["POSTGRES_HOST"], "synthetic-db")
            for name in ("project-worker", "project-beat"):
                service = services[name]
                self.assertEqual(
                    service["environment"]["FEISHU_ALLOWED_TENANT_KEYS"], "synthetic-tenant"
                )
                self.assertEqual(service["environment"]["FEISHU_CLIENT_ID"], "synthetic-login-app")
                self.assertFalse(service.get("entrypoint"))
                command = service["command"]
                self.assertEqual(command[:3], ["python", "/ops/runtime_checks.py", "run"])
                self.assertEqual(command.count("/ops/runtime_checks.py"), 1)
                self.assertEqual(command[command.index("--") + 1 :][:3], ["python", "-m", "celery"])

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

    def test_preflight_rejects_missing_credentials_task_and_wrong_queue(self):
        from types import SimpleNamespace

        helper = self.helper()
        task = "modules.annotation.tasks.execute_output_sync_task"
        settings = SimpleNamespace(
            FEISHU_PROJECT_APP_ID="app",
            FEISHU_PROJECT_APP_SECRET="secret",
            FEISHU_PROJECT_APP_CONFIG_FILE="private.json",
            FEISHU_PROJECT_APP_CONFIG_VERSION="v1",
        )
        helper.validate_essentials(settings, {task}, "project", ["project"])
        for field in (
            "FEISHU_PROJECT_APP_ID",
            "FEISHU_PROJECT_APP_SECRET",
            "FEISHU_PROJECT_APP_CONFIG_FILE",
            "FEISHU_PROJECT_APP_CONFIG_VERSION",
        ):
            previous = getattr(settings, field)
            setattr(settings, field, "")
            with self.assertRaises(RuntimeError):
                helper.validate_essentials(settings, {task}, "project", ["project"])
            setattr(settings, field, previous)
        with self.assertRaises(RuntimeError):
            helper.validate_essentials(settings, set(), "project", ["project"])
        with self.assertRaises(RuntimeError):
            helper.validate_essentials(settings, {task}, "project", ["attendance"])

    def test_combined_preflight_requires_iam_and_project_config_before_manifest(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        helper = self.helper()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "REVISION").write_text("synthetic-reviewed-revision")
            settings = SimpleNamespace(
                FEISHU_ALLOWED_TENANT_KEYS=["synthetic-tenant"],
                FEISHU_CLIENT_ID="synthetic-login-app",
                FEISHU_PROJECT_APP_ID="synthetic-project-app",
                FEISHU_PROJECT_APP_SECRET="synthetic-project-secret",
                FEISHU_PROJECT_APP_CONFIG_FILE="synthetic-private.json",
                FEISHU_PROJECT_APP_CONFIG_VERSION="v1",
                CELERY_BROKER_URL="redis://synthetic-broker/0",
                CELERY_RESULT_BACKEND="redis://synthetic-backend/1",
                BASE_DIR=folder,
            )
            app = MagicMock()
            app.amqp.router.route.return_value = {"queue": "project"}
            app.tasks = {helper.OUTPUT_TASK}
            connection = MagicMock()
            connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)
            cache = MagicMock()
            cache.get.return_value = True
            redis = MagicMock()
            with patch.dict(
                sys.modules,
                {
                    "django": SimpleNamespace(setup=lambda: None),
                    "django.conf": SimpleNamespace(settings=settings),
                    "django.core.cache": SimpleNamespace(cache=cache),
                    "django.db": SimpleNamespace(connection=connection),
                    "erp_server.celery": SimpleNamespace(app=app),
                    "redis": SimpleNamespace(Redis=redis),
                    "modules.integration.storage_profiles": SimpleNamespace(
                        storage_profile_manifest=lambda: STORAGE_MANIFEST,
                        check_storage_runtime=lambda: STORAGE_MANIFEST,
                    ),
                },
            ):
                for field, empty, reason in (
                    ("FEISHU_ALLOWED_TENANT_KEYS", [], "FEISHU_ALLOWED_TENANT_KEYS_invalid"),
                    ("FEISHU_CLIENT_ID", "", "FEISHU_CLIENT_ID_invalid"),
                    ("FEISHU_PROJECT_APP_CONFIG_VERSION", "", "project_app_configuration_missing"),
                ):
                    previous = getattr(settings, field)
                    setattr(settings, field, empty)
                    with self.assertRaisesRegex(RuntimeError, reason):
                        helper.preflight(["project"])
                    setattr(settings, field, previous)
                connection.cursor.assert_not_called()
                cache.set.assert_not_called()
                self.assertEqual(
                    helper.preflight(["project"]),
                    {
                        "revision": "synthetic-reviewed-revision",
                        "config_version": "v1",
                        "credential_presence": True,
                        **STORAGE_MANIFEST,
                    },
                )

    def test_audit_comparison_fails_unknown_revision_or_mismatch(self):
        helper = self.helper()
        manifest = {
            "revision": "abc",
            "config_version": "v1",
            "credential_presence": True,
            **STORAGE_MANIFEST,
        }
        self.assertTrue(helper.compare_manifests([manifest, dict(manifest)]))
        for changed in (
            {**manifest, "revision": "unknown"},
            {**manifest, "config_version": "v2"},
            {**manifest, "credential_presence": False},
        ):
            self.assertFalse(helper.compare_manifests([manifest, changed]))

    def test_manifest_and_worker_readiness_reject_storage_drift(self):
        helper = self.helper()
        manifest = {
            "revision": "abc",
            "config_version": "v1",
            "credential_presence": True,
            "storage_backend": "TOS",
            "storage_config_version": "tos-v1",
            "storage_profile_fingerprint": "first-profile",
        }
        changed = {**manifest, "storage_profile_fingerprint": "different-profile"}
        self.assertFalse(helper.compare_manifests([manifest, changed]))
        self.assertFalse(
            helper.ready_matches(
                {"nonce": "nonce", "node": "node", **changed}, "nonce", "node", manifest
            )
        )

    def test_storage_cli_reports_safe_reason_without_provider_details(self):
        import io
        from contextlib import redirect_stderr
        from unittest.mock import patch

        helper = self.helper()
        for message, expected in (
            ("file_storage_legacy_unresolved", "file_storage_legacy_unresolved"),
            ("provider-secret-value", "ValueError"),
        ):
            output = io.StringIO()
            with (
                patch.object(sys, "argv", ["runtime_checks", "check-storage"]),
                patch.object(helper, "check_storage", side_effect=ValueError(message)),
                redirect_stderr(output),
            ):
                self.assertEqual(helper.main(), 1)
            self.assertEqual(output.getvalue().strip(), f"runtime_check_failed:{expected}")

    def test_supervisor_refreshes_heartbeat_while_child_busy_and_preserves_exit(self):
        import subprocess
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        helper = self.helper()
        cache = MagicMock()
        cache.get.return_value = {"node": "worker@node"}
        child = MagicMock()
        child.poll.side_effect = [None, None, 7]
        child.wait.side_effect = [subprocess.TimeoutExpired("celery", 30), 7]
        with (
            patch.object(helper, "preflight", return_value={"revision": "abc"}),
            patch.object(helper, "wait_worker_ready"),
            patch.object(helper.subprocess, "Popen", return_value=child),
            patch.object(helper.signal, "signal"),
            patch.dict(sys.modules, {"django.core.cache": SimpleNamespace(cache=cache)}),
        ):
            self.assertEqual(
                helper.supervise("worker", "worker@node", ["project"], ["celery", "worker"]), 7
            )
        self.assertEqual(cache.set.call_count, 2)
        self.assertEqual(cache.set.call_args.kwargs["timeout"], 120)
        self.assertEqual(cache.set.call_args.args[1]["queues"], ["project"])
        self.assertEqual(cache.delete.call_args.args, ("project-jobs:heartbeat:worker",))

    def test_actual_revision_does_not_trust_environment_claim(self):
        from unittest.mock import patch

        helper = self.helper()
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "REVISION").write_text("baked-revision")
            with patch.dict("os.environ", {"PROJECT_RUNTIME_REVISION": "fake"}):
                self.assertEqual(helper.actual_revision(folder), "baked-revision")

    def test_readiness_rejects_old_nonce_and_reports_dead_child(self):
        from unittest.mock import MagicMock

        helper = self.helper()
        cache = MagicMock()
        cache.get.return_value = {
            "nonce": "old",
            "node": "node",
            "revision": "rev",
            "config_version": "v1",
        }
        child = MagicMock()
        child.poll.return_value = 2
        with self.assertRaisesRegex(RuntimeError, "worker_exited_before_ready"):
            helper.wait_worker_ready(
                child,
                cache,
                "new",
                "node",
                {"revision": "rev", "config_version": "v1", **STORAGE_MANIFEST},
            )

    def test_readiness_requires_matching_node_revision_and_version(self):
        helper = self.helper()
        manifest = {"revision": "rev", "config_version": "v1", **STORAGE_MANIFEST}
        ready = {"nonce": "nonce", "node": "node", **manifest}
        self.assertTrue(helper.ready_matches(ready, "nonce", "node", manifest))
        for field in ("nonce", "node", "revision", "config_version", *STORAGE_MANIFEST):
            self.assertFalse(
                helper.ready_matches({**ready, field: "old"}, "nonce", "node", manifest)
            )

    def test_readiness_times_out_for_stale_generation(self):
        from unittest.mock import MagicMock, patch

        helper = self.helper()
        cache = MagicMock()
        cache.get.return_value = {"nonce": "old"}
        child = MagicMock()
        child.poll.return_value = None
        with (
            patch.object(helper.time, "monotonic", side_effect=[0, 0, 61]),
            patch.object(helper.time, "sleep"),
            self.assertRaisesRegex(RuntimeError, "worker_ready_timeout"),
        ):
            helper.wait_worker_ready(
                child,
                cache,
                "new",
                "node",
                {"revision": "rev", "config_version": "v1", **STORAGE_MANIFEST},
            )
        cache.delete.assert_not_called()

    def test_supervisor_never_publishes_healthy_when_startup_fails(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        helper = self.helper()
        cache = MagicMock()
        cache.get.return_value = None
        child = MagicMock()
        child.poll.return_value = None
        with (
            patch.object(helper, "preflight", return_value={"revision": "abc"}),
            patch.object(
                helper, "wait_worker_ready", side_effect=RuntimeError("worker_ready_timeout")
            ),
            patch.object(helper.subprocess, "Popen", return_value=child),
            patch.object(helper.signal, "signal"),
            patch.dict(sys.modules, {"django.core.cache": SimpleNamespace(cache=cache)}),
            self.assertRaisesRegex(RuntimeError, "worker_ready_timeout"),
        ):
            helper.supervise("worker", "worker@node", ["project"], ["celery", "worker"])
        cache.set.assert_not_called()
        child.terminate.assert_called_once()
