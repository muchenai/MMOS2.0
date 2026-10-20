"""Behavior checks for the offline test planner; never execute backend tests."""

import copy
import importlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRY = ROOT / "scripts" / "test-gate.py"
sys.path.insert(0, str(ROOT / "scripts"))
HEAD = "a" * 40


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("test_gate"), "planner package is missing")
        self.gate = importlib.import_module("test_gate")
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.directory = Path(self.scratch.name)

    def call(self, name, *args):
        self.assertTrue(hasattr(self.gate, name), f"planner behavior {name} is missing")
        return getattr(self.gate, name)(*args)

    def report(self, name, cases):
        path = self.directory / name
        path.write_text(
            f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8"
        )
        return path

    def test_collection_preserves_parameterized_ids_and_normalizes_windows_paths(self):
        actual = self.call(
            "parse_collection",
            "tests\\test_a.py::TestThing::test_x[windows.path::value]\n"
            "tests\\test_a.py::test_y\n\n2 tests collected in 0.20s\n",
        )
        self.assertEqual(
            actual,
            [
                "tests/test_a.py::TestThing::test_x[windows.path::value]",
                "tests/test_a.py::test_y",
            ],
        )

    def test_collection_rejects_incomplete_zero_duplicate_and_unparsed_output(self):
        for data in (
            "",
            "no tests collected in 0.1s",
            "tests/test_a.py::test_a\n2 tests collected in 1s",
            "tests/test_a.py::test_a\ntests/test_a.py::test_a\n2 tests collected in 1s",
            "tests/test_a.py::test_a\ntests\\test_a.py::test_b\n2 tests collected in 1s",
            "tests/test_a.py: 1\n1 test collected in 1s",
            "tests/./test_a.py::test_x\n1 test collected in 1s",
            "tests//test_a.py::test_x\n1 test collected in 1s",
            "../test_a.py::test_a\n1 test collected in 1s",
            "-evil.py::test_a\n1 test collected in 1s",
            "tests/test_a.py::test_a\nWARNING unexpected\n1 test collected in 1s",
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.call("parse_collection", data)

    def test_history_maps_classname_classes_and_parameterized_names(self):
        path = self.report(
            "one.xml",
            '<testcase classname="tests.test_a.TestThing" name="test_x[a.b]" time="2.5"/>',
        )
        history = self.call("read_history", [path], ["tests/test_a.py::TestThing::test_x[a.b]"])
        self.assertEqual(history["durations"], {"tests/test_a.py::TestThing::test_x[a.b]": 2.5})
        self.assertEqual(len(history["reports"][0]["sha256"]), 64)

    def test_history_maps_windows_file_paths_and_reports_stale_cases(self):
        path = self.report(
            "windows.xml",
            '<testcase file="C:\\repo\\tests\\test_a.py" '
            'classname="tests.test_a" name="test_x" time="3"/>'
            '<testcase classname="tests.test_removed" name="test_old" time="9"/>',
        )
        history = self.call("read_history", [path], ["tests/test_a.py::test_x"])
        self.assertEqual(history["durations"], {"tests/test_a.py::test_x": 3.0})
        self.assertEqual(history["unknown_history"], ["tests.test_removed::test_old"])

    def test_history_rejects_bad_xml_invalid_times_and_conflicting_file_mapping(self):
        invalid = self.directory / "bad.xml"
        invalid.write_text("<broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.call("read_history", [invalid], ["tests/test_a.py::test_x"])
        for value in ("-1", "NaN", "Infinity", "oops", ""):
            with self.subTest(time=value), self.assertRaises(ValueError):
                path = self.report(
                    "time.xml", f'<testcase classname="tests.test_a" name="test_x" time="{value}"/>'
                )
                self.call("read_history", [path], ["tests/test_a.py::test_x"])
        path = self.report(
            "conflict.xml",
            '<testcase file="tests/test_a.py" classname="tests.test_b" name="test_x" time="1"/>',
        )
        with self.assertRaises(ValueError):
            self.call(
                "read_history", [path], ["tests/test_a.py::test_x", "tests/test_b.py::test_x"]
            )

    def test_history_rejects_duplicate_sources_and_overlapping_cases(self):
        one = self.report("one.xml", '<testcase classname="tests.test_a" name="test_x" time="1"/>')
        two = self.report("two.xml", '<testcase classname="tests.test_a" name="test_x" time="2"/>')
        for reports in ([one, one], [one, two]):
            with self.subTest(reports=reports), self.assertRaises(ValueError):
                self.call("read_history", reports, ["tests/test_a.py::test_x"])

    def test_missing_and_new_tests_receive_conservative_estimates(self):
        nodes = [
            "tests/test_a.py::test_x",
            "tests/test_a.py::test_new",
            "tests/test_new.py::test_x",
        ]
        path = self.report("one.xml", '<testcase classname="tests.test_a" name="test_x" time="3"/>')
        history = self.call("read_history", [path], nodes)
        plan = self.call("make_plan", HEAD, nodes, history, 2)
        self.assertEqual(plan["fallback_seconds_per_test"], 3.0)
        self.assertEqual(plan["missing_nodeids"], [nodes[1], nodes[2]])
        self.assertEqual(
            plan["coverage"],
            {"known_tests": 1, "total_tests": 3, "known_files": 1, "total_files": 2},
        )
        self.assertEqual(
            plan["estimates"],
            [
                {"file": "tests/test_a.py", "seconds": 6.0},
                {"file": "tests/test_new.py", "seconds": 3.0},
            ],
        )

    def test_no_history_still_plans_all_files_at_one_second_per_test(self):
        nodes = ["tests/test_a.py::test_x", "tests/test_b.py::test_x"]
        history = self.call("read_history", [], nodes)
        plan = self.call("make_plan", HEAD, nodes, history, 2)
        self.assertEqual(plan["coverage"]["known_tests"], 0)
        self.assertEqual(plan["fallback_seconds_per_test"], 1.0)
        self.assertEqual(plan["missing_nodeids"], nodes)

    def test_lpt_is_deterministic_with_hand_calculated_weights_and_file_closure(self):
        nodes = [f"tests/test_{name}.py::test_x" for name in "abcde"]
        path = self.report(
            "all.xml",
            "".join(
                f'<testcase classname="tests.test_{name}" name="test_x" time="{seconds}"/>'
                for name, seconds in zip("abcde", [8, 7, 6, 5, 4], strict=True)
            ),
        )
        history = self.call("read_history", [path], nodes)
        plan = self.call("make_plan", HEAD, nodes, history, 2)
        # 8 -> shard 0, 7+6 -> shard 1, 5+4 -> shard 0: 17 vs 13.
        self.assertEqual(
            plan["shards"],
            [
                {
                    "files": ["tests/test_a.py", "tests/test_d.py", "tests/test_e.py"],
                    "seconds": 17.0,
                },
                {"files": ["tests/test_b.py", "tests/test_c.py"], "seconds": 13.0},
            ],
        )
        self.assertEqual(plan, self.call("make_plan", HEAD, list(reversed(nodes)), history, 2))
        self.assertEqual(plan["comparison"]["lpt_makespan_seconds"], 17.0)
        self.assertTrue(plan["comparison"]["estimate_only"])
        self.assertEqual(
            self.call("check_plan", plan, HEAD, nodes),
            [
                ["tests/test_a.py", "tests/test_d.py", "tests/test_e.py"],
                ["tests/test_b.py", "tests/test_c.py"],
            ],
        )

    def test_legacy_comparison_uses_count_plus_migration_400_on_same_files(self):
        nodes = [
            "tests/test_a.py::test_x",
            "tests/test_b.py::test_x",
            "tests/test_migration.py::test_x",
        ]
        path = self.report(
            "legacy.xml",
            '<testcase classname="tests.test_a" name="test_x" time="8"/>'
            '<testcase classname="tests.test_b" name="test_x" time="7"/>'
            '<testcase classname="tests.test_migration" name="test_x" time="1"/>',
        )
        plan = self.call("make_plan", HEAD, nodes, self.call("read_history", [path], nodes), 2)
        # Legacy migration first, then a+b together: actual-duration estimate 1 vs 15.
        self.assertEqual(plan["comparison"]["legacy_makespan_seconds"], 15.0)
        self.assertEqual(plan["comparison"]["lpt_makespan_seconds"], 8.0)
        migration_groups = [s for s in plan["shards"] if "tests/test_migration.py" in s["files"]]
        self.assertEqual(len(migration_groups), 1)

    def test_check_rejects_head_collection_tampering_and_command_fields(self):
        nodes = ["tests/test_a.py::test_x", "tests/test_b.py::test_x"]
        plan = self.call("make_plan", HEAD, nodes, self.call("read_history", [], nodes), 2)
        for head, collection in (
            ("b" * 40, nodes),
            (HEAD, nodes[:1]),
            (HEAD, [nodes[0], "tests/test_b.py::test_renamed"]),
        ):
            with self.subTest(head=head, nodes=collection), self.assertRaises(ValueError):
                self.call("check_plan", plan, head, collection)
        for change in (
            lambda p: p.update(command="echo unsafe"),
            lambda p: p["shards"][0].update(command="echo unsafe"),
            lambda p: p["shards"][0]["files"].append("tests/test_b.py"),
            lambda p: p["shards"][0].update(seconds=float("nan")),
            lambda p: p.update(collection_sha256="0" * 64),
            lambda p: p.update(schema_version=2),
            lambda p: p.update(reports={}),
        ):
            changed = copy.deepcopy(plan)
            change(changed)
            with self.subTest(plan=changed), self.assertRaises(ValueError):
                self.call("check_plan", changed, HEAD, nodes)

    def test_empty_or_excess_shards_and_duplicate_nodes_fail(self):
        nodes = ["tests/test_a.py::test_x"]
        for collection, shards in ((nodes, 0), (nodes, 2), ([], 1), (nodes * 2, 1)):
            with self.subTest(collection=collection, shards=shards), self.assertRaises(ValueError):
                self.call(
                    "make_plan", HEAD, collection, self.call("read_history", [], nodes), shards
                )

    def test_zero_durations_do_not_create_empty_shards_that_would_run_full_pytest(self):
        nodes = ["tests/test_a.py::test_x", "tests/test_b.py::test_x"]
        path = self.report(
            "zero.xml",
            '<testcase classname="tests.test_a" name="test_x" time="0"/>'
            '<testcase classname="tests.test_b" name="test_x" time="0"/>',
        )
        plan = self.call("make_plan", HEAD, nodes, self.call("read_history", [path], nodes), 2)
        self.assertEqual(
            [group["files"] for group in plan["shards"]],
            [
                ["tests/test_a.py"],
                ["tests/test_b.py"],
            ],
        )
        self.assertEqual(
            self.call("check_plan", plan, HEAD, nodes),
            [
                ["tests/test_a.py"],
                ["tests/test_b.py"],
            ],
        )

    def test_parameterized_classname_dots_do_not_split_parameter_values(self):
        node = "tests/test_a.py::TestThing[a.b]::test_x"
        path = self.report(
            "class.xml",
            '<testcase classname="tests.test_a.TestThing[a.b]" name="test_x" time="1"/>',
        )
        self.assertEqual(self.call("read_history", [path], [node])["durations"], {node: 1.0})

    def test_queue_simulation_uses_requested_concurrency_and_group_order(self):
        # Worker0: 8+9=17; worker1: 7+6=13, dispatched by group index.
        self.assertEqual(self.call("simulate_makespan", [8, 7, 6, 9], 2), 17.0)
        self.assertEqual(self.call("simulate_makespan", [8, 7, 6, 9], 1), 30.0)
        self.assertEqual(self.call("simulate_makespan", [8, 7, 6, 9], 4), 9.0)
        for concurrency in (0, 5, True):
            with self.subTest(concurrency=concurrency), self.assertRaises(ValueError):
                self.call("simulate_makespan", [8, 7, 6, 9], concurrency)


class CliTests(unittest.TestCase):
    def run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(ENTRY), *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def test_help_exposes_planning_and_drift_check_without_running_tests(self):
        result = subprocess.run(
            [sys.executable, str(ENTRY), "--help"], capture_output=True, text=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plan", result.stdout)
        self.assertIn("check", result.stdout)

    def test_offline_plan_check_rejects_drift_dirty_backend_and_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            backend = root / "apps" / "erp-server"
            backend.mkdir(parents=True)
            source = backend / "sentinel.py"
            source.write_text("# backend source\n", encoding="utf-8")
            for args in (
                ["init", "-q"],
                ["add", "."],
                [
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-qm",
                    "fixture",
                ],
            ):
                subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
            collection = root / "collection.txt"
            collection.write_text(
                "tests/test_a.py::test_x\ntests/test_b.py::test_x\n2 tests collected in 0.1s\n",
                encoding="utf-8",
            )
            plan = root / "plan.json"
            result = self.run_cli(
                "plan",
                "--repo",
                root,
                "--collection",
                collection,
                "--shards",
                2,
                "--concurrency",
                1,
                "--output",
                plan,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["comparison"]["concurrency"], 1)
            self.assertEqual(json.loads(result.stdout)["comparison"]["lpt_makespan_seconds"], 2.0)
            checked = self.run_cli("check", plan, "--repo", root, "--collection", collection)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertEqual(json.loads(checked.stdout)["collection_source"], "offline snapshot")
            self.assertEqual(
                json.loads(checked.stdout)["shards"][0]["pytest_args"], ["tests/test_a.py"]
            )
            overwrite = self.run_cli(
                "plan", "--repo", root, "--collection", collection, "--shards", 2, "--output", plan
            )
            self.assertNotEqual(overwrite.returncode, 0)
            source.write_text("# edited backend\n", encoding="utf-8")
            dirty = self.run_cli("check", plan, "--repo", root, "--collection", collection)
            self.assertNotEqual(dirty.returncode, 0)
            self.assertIn("uncommitted", dirty.stderr)
            source.write_text("# backend source\n", encoding="utf-8")
            collection.write_text(
                "tests/test_a.py::test_renamed\ntests/test_b.py::test_x\n"
                "2 tests collected in 0.1s\n",
                encoding="utf-8",
            )
            drift = self.run_cli("check", plan, "--repo", root, "--collection", collection)
            self.assertNotEqual(drift.returncode, 0)
            self.assertIn("Collection changed", drift.stderr)

    def test_collect_uses_only_collect_flag_and_sanitizes_inherited_env(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            backend = root / "apps" / "erp-server"
            backend.mkdir(parents=True)
            # A real child process observes the collection boundary, without importing Django.
            (backend / "pytest.py").write_text(
                "import os, sys\n"
                "assert '--collect-only' in sys.argv\n"
                "assert not any(k.startswith('FEISHU_') for k in os.environ)\n"
                "assert os.environ['TOS_ENABLED'] == 'false'\n"
                "assert {k for k in os.environ if k.startswith('TOS_')} == {'TOS_ENABLED'}\n"
                "assert os.environ['DJANGO_SETTINGS_MODULE'] == 'erp_server.settings.test'\n"
                "assert os.environ['POSTGRES_PORT'] == '9'\n"
                "assert os.environ['PYTEST_ADDOPTS'] == ''\n"
                "print('tests/test_a.py::test_x')\n"
                "print('1 test collected in 0.1s')\n",
                encoding="utf-8",
            )
            for args in (
                ["init", "-q"],
                ["add", "."],
                [
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-qm",
                    "fixture",
                ],
            ):
                subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
            output = root / "collection.txt"
            env = {
                **os.environ,
                "FEISHU_APP_SECRET": "do-not-inherit",
                "PYTEST_ADDOPTS": "--reuse-db",
                "TOS_ENABLED": "true",
                "TOS_SECRET_KEY": "synthetic-do-not-inherit",
                "TOS_SECURITY_TOKEN": "synthetic-do-not-inherit",
                "TOS_BUCKET_NAME": "synthetic-remote-bucket",
                "TOS_ENDPOINT": "https://synthetic-storage.invalid",
                "TOS_SIGNED_URL_EXPIRE_SECONDS": "invalid-inherited-setting",
            }
            result = self.run_cli(
                "collect", "--repo", root, "--python", sys.executable, "--output", output, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 test collected", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
