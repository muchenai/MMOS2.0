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
