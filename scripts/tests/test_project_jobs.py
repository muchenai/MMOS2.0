"""Deployment helpers must retain WAL-backed schedule data and refuse overwrite."""

import importlib.util
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class ProjectJobsTests(unittest.TestCase):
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

    def test_audit_comparison_fails_unknown_revision_or_mismatch(self):
        helper = self.helper()
        manifest = {"revision": "abc", "config_version": "v1", "credential_presence": True}
        self.assertTrue(helper.compare_manifests([manifest, dict(manifest)]))
        for changed in (
            {**manifest, "revision": "unknown"},
            {**manifest, "config_version": "v2"},
            {**manifest, "credential_presence": False},
        ):
            self.assertFalse(helper.compare_manifests([manifest, changed]))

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
                child, cache, "new", "node", {"revision": "rev", "config_version": "v1"}
            )

    def test_readiness_requires_matching_node_revision_and_version(self):
        helper = self.helper()
        manifest = {"revision": "rev", "config_version": "v1"}
        ready = {"nonce": "nonce", "node": "node", **manifest}
        self.assertTrue(helper.ready_matches(ready, "nonce", "node", manifest))
        for field in ("nonce", "node", "revision", "config_version"):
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
                child, cache, "new", "node", {"revision": "rev", "config_version": "v1"}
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
