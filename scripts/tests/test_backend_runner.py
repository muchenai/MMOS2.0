"""Exercise safe service ownership and selection without touching Docker."""

import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from scripts.test_gate import runner
from scripts.test_gate.backend import ConfigurationError


class RunnerTests(unittest.TestCase):
    def test_sdk_failure_stops_before_collection_and_reports_actionable_guidance(self):
        output = io.StringIO()
        with (
            patch.object(runner.sys, "argv", ["test-backend"]),
            patch.object(
                runner,
                "check_sdk_import",
                side_effect=ConfigurationError("Use short UV_PROJECT_ENVIRONMENT"),
            ),
            patch.object(runner, "_collect", side_effect=AssertionError("must not collect")),
            redirect_stderr(output),
        ):
            self.assertEqual(runner.main(), 2)
        self.assertIn("UV_PROJECT_ENVIRONMENT", output.getvalue())

    def test_explicit_remote_context_cannot_hide_behind_local_host_environment(self):
        with (
            patch.dict(
                runner.os.environ,
                {"DOCKER_HOST": "unix:///var/run/docker.sock", "DOCKER_CONTEXT": "remote"},
            ),
            patch.object(runner, "docker", return_value="tcp://remote:2375"),
            self.assertRaises(ValueError),
        ):
            runner.ensure_local_docker()

    def test_remote_docker_is_rejected_before_creating_services(self):
        with (
            patch.dict(runner.os.environ, {"DOCKER_HOST": "tcp://remote:2375"}),
            self.assertRaises(ValueError),
        ):
            runner.ensure_local_docker()

    def test_readiness_uses_tcp_not_the_temporary_init_socket(self):
        calls = []

        def docker(*args):
            calls.append(args)
            if "pg_isready" in args and "-h" not in args:
                raise RuntimeError("temporary init server is not a ready test service")
            return ""

        services = runner.OwnedServices("a123456789ab")
        services.containers = ["a" * 64]
        with (
            patch.object(runner, "docker", side_effect=docker),
            patch.object(runner.time, "monotonic", side_effect=[0, 31]),
        ):
            services.prepare_database("mmos_gate_a123456789ab_0")
        self.assertIn("127.0.0.1", calls[0])
        self.assertIn("createdb", calls[-1])

    def test_selection_is_explicit_and_never_silently_drops_unknown_files(self):
        nodes = ["tests/test_a.py::test_a", "tests/test_b.py::test_b"]
        self.assertEqual(runner.select_nodes(nodes, []), nodes)
        self.assertEqual(runner.select_nodes(nodes, ["tests/test_b.py"]), [nodes[1]])
        for files in (["tests/missing.py"], ["-k"], ["tests/test_a.py", "tests/test_a.py"]):
            with self.subTest(files=files), self.assertRaises(ValueError):
                runner.select_nodes(nodes, files)

    def test_cleanup_refuses_container_with_different_ownership_label(self):
        calls = []

        def docker(*args):
            calls.append(args)
            return "different-owner"

        services = runner.OwnedServices("a123456789ab")
        services.containers = ["a" * 64]
        with patch.object(runner, "docker", side_effect=docker):
            self.assertFalse(services.close())
        self.assertFalse(any(call[0] == "rm" for call in calls))

    def test_cleanup_targets_only_full_owned_ids_not_names_or_other_containers(self):
        calls = []

        def docker(*args):
            calls.append(args)
            return "a123456789ab" if args[0] == "inspect" else ""

        services = runner.OwnedServices("a123456789ab")
        services.containers = ["a" * 64]
        with patch.object(runner, "docker", side_effect=docker):
            self.assertTrue(services.close())
        self.assertEqual(calls[-1], ("rm", "-f", "-v", "a" * 64))

    def test_service_start_records_first_container_when_second_start_fails(self):
        services = runner.OwnedServices("a123456789ab")
        with (
            patch.object(runner, "docker", side_effect=["a" * 64, RuntimeError("unavailable")]),
            self.assertRaises(RuntimeError),
        ):
            services.start()
        self.assertEqual(services.containers, ["a" * 64])

    def test_pytest_command_keeps_migrations_and_enables_phase_timings(self):
        command = runner.pytest_command("python", ["tests/test_a.py"], "/report.xml")
        self.assertIn("--create-db", command)
        self.assertNotIn("--no-migrations", command)
        self.assertIn("test_gate.timings", command)
        self.assertIn("--durations=30", command)
        self.assertEqual(command[-1], "tests/test_a.py")
