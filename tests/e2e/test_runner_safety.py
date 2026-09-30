"""Safety checks for the local-only runner, including an existing real database."""

import importlib.util
import os
import stat
import tempfile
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
    def test_smoke_runner_normalizes_color_environment_and_forwards_result(self):
        smoke_path = Path(__file__).with_name("run-smoke-e2e.py")
        self.assertTrue(smoke_path.exists(), "smoke runner must normalize its child environment")
        smoke_spec = importlib.util.spec_from_file_location("smoke_runner", smoke_path)
        smoke_runner = importlib.util.module_from_spec(smoke_spec)
        smoke_spec.loader.exec_module(smoke_runner)
        completed = unittest.mock.Mock(returncode=23)
        with (
            patch.dict(os.environ, {"NO_COLOR": "1", "FORCE_COLOR": "1"}),
            patch.object(smoke_runner.shutil, "which", return_value="pnpm.cmd"),
            patch.object(smoke_runner.subprocess, "run", return_value=completed) as run,
        ):
            result = smoke_runner.main(["--grep", "shell"])

        self.assertEqual(result, 23)
        run.assert_called_once()
        call = run.call_args
        self.assertEqual(
            call.args[0], ["pnpm.cmd", "exec", "playwright", "test", "--grep", "shell"]
        )
        self.assertEqual(call.kwargs["cwd"], smoke_path.parent)
        self.assertNotIn("NO_COLOR", call.kwargs["env"])
        self.assertEqual(call.kwargs["env"]["FORCE_COLOR"], "1")
        self.assertEqual(os.environ["NO_COLOR"], "1")

    def test_private_directory_is_created_with_restrictive_initial_mode(self):
        creator = getattr(runner, "create_private_directory", None)
        self.assertIsNotNone(creator, "runner must expose private directory creation")
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / "owned"
            with patch.object(Path, "mkdir", autospec=True, wraps=Path.mkdir) as mkdir:
                creator(directory)
            mkdir.assert_called_once_with(
                directory,
                mode=0o700,
                parents=True,
                exist_ok=False,
            )
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_session_fixture_is_exclusively_created_private_before_write(self):
        writer = getattr(runner, "write_private_json", None)
        self.assertIsNotNone(writer, "runner must expose private JSON creation")
        with tempfile.TemporaryDirectory() as parent:
            fixture = Path(parent) / "sessions.json"
            real_os_open = os.open
            with patch.object(runner.os, "open", wraps=real_os_open) as open_file:
                writer(fixture, {"synthetic": True})
            called_path, called_flags, called_mode = open_file.call_args.args
            self.assertEqual(Path(called_path), fixture)
            self.assertEqual(called_mode, 0o600)
            self.assertTrue(called_flags & os.O_CREAT)
            self.assertTrue(called_flags & os.O_EXCL)
            self.assertTrue(called_flags & os.O_WRONLY)
            self.assertEqual(fixture.read_text(encoding="utf-8"), '{"synthetic": true}')
            with self.assertRaises(FileExistsError):
                writer(fixture, {"replacement": True})
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(fixture.stat().st_mode), 0o600)

    def test_rejects_deployed_mode_before_creating_any_resources(self):
        with (
            patch.dict(os.environ, {"E2E_BASE_URL": "https://example.invalid"}),
            self.assertRaisesRegex(SystemExit, "local-only"),
        ):
            runner.main("LEGACY", [])

    def test_rejects_remote_database_before_creating_any_resources(self):
        with (
            patch.dict(os.environ, {"E2E_BASE_URL": "", "POSTGRES_HOST": "example.invalid"}),
            self.assertRaisesRegex(SystemExit, "local PostgreSQL"),
        ):
            runner.main("LEGACY", [])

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
                    runner.main("LEGACY", [])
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
