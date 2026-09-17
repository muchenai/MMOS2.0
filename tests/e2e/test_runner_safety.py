"""Safety checks for the local-only runner, including an existing real database."""

import importlib.util
import os
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg import sql

spec = importlib.util.spec_from_file_location(
    "project_runner", Path(__file__).with_name("run-project-e2e.py")
)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerSafetyTests(unittest.TestCase):
    def test_rejects_deployed_mode_before_creating_any_resources(self):
        with (
            patch.dict(os.environ, {"E2E_BASE_URL": "https://example.invalid"}),
            self.assertRaisesRegex(SystemExit, "local-only"),
        ):
            runner.main()

    def test_rejects_remote_database_before_creating_any_resources(self):
        with (
            patch.dict(os.environ, {"E2E_BASE_URL": "", "POSTGRES_HOST": "example.invalid"}),
            self.assertRaisesRegex(SystemExit, "local PostgreSQL"),
        ):
            runner.main()

    def test_existing_database_is_refused_and_never_removed(self):
        if os.environ.get("POSTGRES_HOST", "127.0.0.1") not in {"127.0.0.1", "localhost", "::1"}:
            self.fail("Safety integration check accepts a local PostgreSQL server only")
        run_id = uuid.uuid4()
        dbname = "erp_e2e_" + run_id.hex
        parameters = {
            "dbname": "postgres",
            "user": os.environ.get("POSTGRES_USER", "enterprise_erp"),
            "password": os.environ.get("POSTGRES_PASSWORD", "change-me"),
            "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            "port": os.environ.get("POSTGRES_PORT", "5432"),
            "connect_timeout": 5,
        }
        owned = False
        with psycopg.connect(**parameters, autocommit=True) as connection:
            try:
                self.assertIsNone(
                    connection.execute(
                        "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                    ).fetchone()
                )
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
                owned = True
                with (
                    patch.dict(os.environ, {"E2E_BASE_URL": ""}),
                    patch.object(runner.uuid, "uuid4", return_value=run_id),
                    self.assertRaisesRegex(RuntimeError, "Refusing an existing database"),
                ):
                    runner.main()
                self.assertEqual(
                    connection.execute(
                        "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                    ).fetchone(),
                    (1,),
                )
                self.assertFalse((runner.ROOT / ".tmp" / dbname).exists())
            finally:
                if owned:
                    connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dbname)))
                    self.assertIsNone(
                        connection.execute(
                            "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                        ).fetchone()
                    )


if __name__ == "__main__":
    unittest.main()
