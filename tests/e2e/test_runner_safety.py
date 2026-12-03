"""Safety checks for the local-only runner, including an existing real database."""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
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
    def test_month_attendance_fixtures_only_grant_in_suites_that_select_them(self):
        with patch.dict(os.environ, {"PROJECT_E2E_FLOW_REVISION": "1"}):
            for args, partition, expected in (
                (["project-specs/monthly-attendance.spec.ts"], None, True),
                ([], "remaining", True),
                (["--grep", "PA selects"], "remaining", True),
                (["output-attendance-workspace.spec.ts"], None, False),
                ([], "routing", False),
                ([], "workflow", False),
                ([], "quotation-policy", False),
            ):
                with self.subTest(args=args, partition=partition):
                    self.assertEqual(
                        runner.needs_attendance_fixture(args, partition=partition),
                        expected,
                    )
        with patch.dict(os.environ, {"PROJECT_E2E_FLOW_REVISION": "7"}):
            self.assertFalse(runner.needs_attendance_fixture([], partition=None))

    def test_revision_seven_is_explicit_and_uses_one_owned_partition(self):
        with patch.dict(os.environ, {"PROJECT_E2E_FLOW_REVISION": "7"}):
            for mode in ("LEGACY", "GRANULAR"):
                self.assertEqual(runner.browser_partitions(mode, []), (None,))
                self.assertEqual(
                    runner.browser_partitions(
                        mode, ["revision7-flow.spec.ts", "--grep", "startup"]
                    ),
                    (None,),
                )
        for invalid in ("0", "8", "7.0", ""):
            with (
                self.subTest(revision=invalid),
                patch.dict(os.environ, {"PROJECT_E2E_FLOW_REVISION": invalid}),
                self.assertRaises(SystemExit),
            ):
                runner.require_local_environment()

    def test_revision_seven_native_collection_cannot_mix_historical_partitions(self):
        pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + uuid.uuid4().hex
            directory = Path(parent) / database
            directory.mkdir()
            fixture = directory / "sessions.json"
            runner.write_private_json(fixture, {})
            environment = {
                **os.environ,
                "E2E_BASE_URL": "",
                "POSTGRES_DB": database,
                "PROJECT_E2E_FIXTURES": str(fixture),
                "PROJECT_E2E_MODE": "GRANULAR",
                "PROJECT_E2E_FRONTEND_PORT": "62000",
                "PROJECT_E2E_BACKEND_PORT": "62001",
            }
            for revision, partition, count in (
                ("7", "", 7),
                ("1", "", 0),
                ("7", "routing", None),
            ):
                environment["PROJECT_E2E_FLOW_REVISION"] = revision
                environment["PROJECT_E2E_BROWSER_PARTITION"] = partition
                result = subprocess.run(
                    [
                        pnpm,
                        "exec",
                        "playwright",
                        "test",
                        "--config",
                        "playwright.project.config.ts",
                        "revision7-flow.spec.ts",
                        "--list",
                        "--reporter=json",
                        "--pass-with-no-tests",
                    ],
                    cwd=Path(__file__).parent,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                    check=False,
                )
                if count is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("cannot reuse", result.stdout + result.stderr)
                else:
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    report = json.loads(result.stdout)
                    self.assertEqual(runner.collected_tests(report["suites"]), count)

    def test_quotation_policy_partition_is_isolated_for_both_authorization_modes(self):
        for mode in ("LEGACY", "GRANULAR"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    runner.browser_partitions(mode, ["pmo-quotation-policy.spec.ts"]),
                    ("quotation-policy",),
                )
                self.assertEqual(
                    runner.browser_partitions(
                        mode, ["pmo-quotation-policy.spec.ts", "pmo-todos.spec.ts"]
                    ),
                    ("quotation-policy", "remaining"),
                )
                self.assertIn("quotation-policy", runner.browser_partitions(mode, []))

    def test_legacy_browser_partition_planner_preserves_default_and_exact_selections(
        self,
    ):
        cases = [
            ("LEGACY", [], ("quotation-policy", "workflow", "remaining")),
            (
                "LEGACY",
                ["project-groups.spec.ts", "project-workflow.spec.ts", "--headed"],
                ("quotation-policy", "workflow", "remaining"),
            ),
            ("LEGACY", ["project-workflow.spec.ts"], (None,)),
            ("LEGACY", ["project-groups.spec.ts"], (None,)),
            ("LEGACY", ["subproject-initiation.spec.ts"], (None,)),
            ("LEGACY", ["project-.*"], ("quotation-policy", "workflow", "remaining")),
            (
                "LEGACY",
                ["subproject-initiation.spec.ts", "project-.*"],
                ("quotation-policy", "workflow", "remaining"),
            ),
            (
                "LEGACY",
                ["subproject-initiation.spec.ts", "--headed", "project-.*"],
                ("quotation-policy", "workflow", "remaining"),
            ),
            (
                "LEGACY",
                ["project-workflow.spec.ts", "--grep", "personnel"],
                ("quotation-policy", "workflow", "remaining"),
            ),
            (
                "LEGACY",
                ["subproject-initiation.spec.ts", "--headed"],
                ("quotation-policy", "workflow", "remaining"),
            ),
            ("GRANULAR", [], ("quotation-policy", "routing", "remaining")),
            (
                "GRANULAR",
                ["project-groups.spec.ts", "project-workflow.spec.ts"],
                (None,),
            ),
        ]
        for mode, arguments, expected in cases:
            with self.subTest(mode=mode, arguments=arguments):
                original = arguments.copy()
                self.assertEqual(runner.browser_partitions(mode, arguments), expected)
                self.assertEqual(arguments, original)

    def test_granular_routing_partition_planner_isolates_singleton_mutations(self):
        cases = [
            ([], ("quotation-policy", "routing", "remaining")),
            (["approval-routing.spec.ts"], ("routing",)),
            (
                ["approval-routing.spec.ts", "pmo-todos.spec.ts"],
                ("routing", "remaining"),
            ),
            (
                ["project-specs/approval-routing.spec.ts", "pmo-todos.spec.ts"],
                ("routing", "remaining"),
            ),
            (["pmo-todos.spec.ts"], (None,)),
            (["project-groups.spec.ts", "project-workflow.spec.ts"], (None,)),
            (
                ["approval-routing.spec.ts", "--grep", "published"],
                ("quotation-policy", "routing", "remaining"),
            ),
            (["approval-.*"], ("quotation-policy", "routing", "remaining")),
        ]
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    runner.browser_partitions("GRANULAR", arguments), expected
                )

    def test_granular_partitions_keep_filters_and_failure_results(self):
        arguments = ["approval-routing.spec.ts", "pmo-todos.spec.ts"]
        for results, expected in [([0, 0], 0), ([1, 0], 1), ([0, 2], 2)]:
            with (
                self.subTest(results=results),
                patch.dict(
                    os.environ,
                    {
                        "E2E_BASE_URL": "",
                        "POSTGRES_HOST": "127.0.0.1",
                        "PROJECT_E2E_BROWSER_PARTITION": "",
                    },
                ),
                patch.object(runner, "wait_runner", side_effect=results) as wait,
                patch.object(runner, "main", return_value=37) as direct,
            ):
                self.assertEqual(runner.run_mode("GRANULAR", arguments), expected)
                self.assertEqual(wait.call_count, 2)
                direct.assert_not_called()
                for call, partition in zip(
                    wait.call_args_list, ("routing", "remaining"), strict=True
                ):
                    self.assertEqual(call.args, ("GRANULAR", arguments))
                    self.assertEqual(
                        call.kwargs["environment"]["PROJECT_E2E_BROWSER_PARTITION"],
                        partition,
                    )

    def test_private_granular_partition_worker_rejects_other_mode_partitions(self):
        for mode, partition, valid in [
            ("GRANULAR", "routing", True),
            ("GRANULAR", "remaining", True),
            ("GRANULAR", "workflow", False),
            ("LEGACY", "routing", False),
        ]:
            with (
                self.subTest(mode=mode, partition=partition),
                patch.dict(
                    os.environ,
                    {
                        "E2E_BASE_URL": "",
                        "POSTGRES_HOST": "127.0.0.1",
                        "PROJECT_E2E_BROWSER_PARTITION": partition,
                    },
                ),
                patch.object(runner, "main", return_value=23) as main,
                patch.object(runner, "wait_runner") as wait,
            ):
                if valid:
                    self.assertEqual(runner.run_mode(mode, []), 23)
                    main.assert_called_once_with(mode, [], partition=partition)
                else:
                    with self.assertRaisesRegex(SystemExit, "Invalid private"):
                        runner.run_mode(mode, [])
                    main.assert_not_called()
                wait.assert_not_called()

    def test_granular_partition_collection_requires_matching_owner_and_mode(self):
        pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + uuid.uuid4().hex
            directory = Path(parent) / database
            directory.mkdir()
            fixture = directory / "sessions.json"
            runner.write_private_json(fixture, {})
            marker = directory / "owner.json"
            environment = {
                **os.environ,
                "E2E_BASE_URL": "",
                "POSTGRES_DB": database,
                "PROJECT_E2E_FIXTURES": str(fixture),
                "PROJECT_E2E_MODE": "GRANULAR",
                "PROJECT_E2E_FRONTEND_PORT": "62000",
                "PROJECT_E2E_BACKEND_PORT": "62001",
                "PROJECT_E2E_RUNNER_PID": str(os.getpid()),
            }
            for key in (
                "PLAYWRIGHT_JSON_OUTPUT_DIR",
                "PLAYWRIGHT_JSON_OUTPUT_NAME",
                "PLAYWRIGHT_JSON_OUTPUT_FILE",
            ):
                environment.pop(key, None)
            for partition, mode, marker_pid, expected in [
                ("routing", "GRANULAR", os.getpid(), 1),
                ("remaining", "GRANULAR", os.getpid(), 2),
                ("routing", "GRANULAR", -1, None),
                ("routing", "LEGACY", os.getpid(), None),
                ("workflow", "GRANULAR", os.getpid(), None),
                ("", "GRANULAR", os.getpid(), 2),
            ]:
                with self.subTest(
                    partition=partition, mode=mode, marker_pid=marker_pid
                ):
                    environment["PROJECT_E2E_BROWSER_PARTITION"] = partition
                    environment["PROJECT_E2E_MODE"] = mode
                    marker.write_text(
                        json.dumps(
                            {
                                "database": database,
                                "runner_pid": marker_pid,
                                "browser_partition": partition,
                            }
                        )
                    )
                    result = subprocess.run(
                        [
                            pnpm,
                            "exec",
                            "playwright",
                            "test",
                            "--config",
                            "playwright.project.config.ts",
                            "approval-routing.spec.ts",
                            "pmo-todos.spec.ts",
                            "--list",
                            "--reporter=json",
                            "--pass-with-no-tests",
                        ],
                        cwd=Path(__file__).parent,
                        env=environment,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=60,
                        check=False,
                    )
                    if expected is None:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(
                            "exact owned database and fixture",
                            result.stdout + result.stderr,
                        )
                    else:
                        self.assertEqual(
                            result.returncode, 0, result.stdout + result.stderr
                        )
                        report = json.loads(result.stdout)
                        self.assertEqual(report.get("errors"), [])
                        self.assertEqual(
                            runner.collected_tests(report["suites"]), expected
                        )

    def test_partition_collection_is_reserved_for_potentially_empty_filters(self):
        for arguments, expected in [
            ([], False),
            (["project-groups.spec.ts", "project-workflow.spec.ts"], False),
            (["--grep", "one title"], True),
            (["--grep-invert=one title"], True),
            (["--test-list", "selected.txt"], True),
            (["project-.*"], True),
            (["project-workflow.spec.ts:520"], True),
        ]:
            with self.subTest(arguments=arguments):
                self.assertEqual(runner.partition_needs_collection(arguments), expected)

    def test_windows_controller_forwards_break_to_its_exact_worker_and_waits_for_cleanup(
        self,
    ):
        handlers = {}
        child = unittest.mock.Mock()
        child.poll.return_value = None

        def wait(*, timeout=None):
            if timeout is None:
                self.assertIn(runner.signal.SIGBREAK, handlers)
                handlers[runner.signal.SIGBREAK](runner.signal.SIGBREAK, None)
            return 130

        child.wait.side_effect = wait
        with (
            patch.object(runner.os, "name", "nt"),
            patch.object(runner.signal, "SIGBREAK", 21, create=True),
            patch.object(runner.signal, "CTRL_BREAK_EVENT", 1, create=True),
            patch.object(
                runner.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True
            ),
            patch.object(
                runner.signal,
                "signal",
                side_effect=lambda event, handler: handlers.update({event: handler}),
            ),
            patch.object(runner.subprocess, "Popen", return_value=child) as popen,
            self.assertRaises(KeyboardInterrupt),
        ):
            try:
                runner.wait_runner("LEGACY", ["project-workflow.spec.ts"])
            finally:
                self.assertEqual(
                    handlers.get(runner.signal.SIGBREAK), runner.interrupted
                )
                child.send_signal.assert_called_once_with(
                    runner.signal.CTRL_BREAK_EVENT
                )
                self.assertEqual(
                    child.wait.call_args_list[-1], unittest.mock.call(timeout=30)
                )
                self.assertEqual(popen.call_count, 1)

    def test_partition_workers_forward_mode_filters_and_aggregate_empty_results(self):
        arguments = [
            "project-groups.spec.ts",
            "project-workflow.spec.ts",
            "--grep",
            "selected title",
        ]
        for results, expected in [
            ([5, 5, 0], 0),
            ([5, 0, 5], 0),
            ([5, 5, 5], 1),
            ([5, 1, 0], 1),
            ([1, 0, 0], 1),
        ]:
            children = [
                unittest.mock.Mock(
                    wait=unittest.mock.Mock(return_value=code),
                    poll=unittest.mock.Mock(return_value=code),
                )
                for code in results
            ]
            with (
                self.subTest(results=results),
                patch.dict(
                    os.environ, {"E2E_BASE_URL": "", "POSTGRES_HOST": "127.0.0.1"}
                ),
                patch.object(runner.subprocess, "Popen", side_effect=children) as popen,
            ):
                self.assertEqual(runner.run_mode("LEGACY", arguments), expected)
                self.assertEqual(popen.call_count, 3)
                for call, partition in zip(
                    popen.call_args_list,
                    ("quotation-policy", "workflow", "remaining"),
                    strict=True,
                ):
                    self.assertEqual(
                        call.args[0],
                        [
                            runner.sys.executable,
                            runner.__file__,
                            "--mode",
                            "LEGACY",
                            *arguments,
                        ],
                    )
                    self.assertEqual(
                        call.kwargs["env"]["PROJECT_E2E_BROWSER_PARTITION"], partition
                    )

    def test_private_partition_worker_never_bypasses_local_guards_or_recurses(self):
        for host in ("example.invalid", "127.0.0.1"):
            with (
                self.subTest(host=host),
                patch.dict(
                    os.environ,
                    {
                        "E2E_BASE_URL": "",
                        "POSTGRES_HOST": host,
                        "PROJECT_E2E_BROWSER_PARTITION": "workflow",
                    },
                ),
                patch.object(runner, "main", return_value=0) as main,
                patch.object(runner.subprocess, "Popen") as popen,
            ):
                if host == "example.invalid":
                    with self.assertRaisesRegex(SystemExit, "local PostgreSQL"):
                        runner.run_mode("LEGACY", [])
                    main.assert_not_called()
                else:
                    self.assertEqual(runner.run_mode("LEGACY", []), 0)
                    main.assert_called_once_with("LEGACY", [], partition="workflow")
                popen.assert_not_called()

    def test_partition_native_collection_retains_filters_and_rejects_wrong_owner(self):
        pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
        self.assertIsNotNone(pnpm)
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + uuid.uuid4().hex
            directory = Path(parent) / database
            directory.mkdir()
            fixture = directory / "sessions.json"
            runner.write_private_json(fixture, {})
            marker = directory / "owner.json"
            environment = os.environ.copy()
            for key in (
                "PLAYWRIGHT_JSON_OUTPUT_DIR",
                "PLAYWRIGHT_JSON_OUTPUT_NAME",
                "PLAYWRIGHT_JSON_OUTPUT_FILE",
            ):
                environment.pop(key, None)
            environment.update(
                {
                    "E2E_BASE_URL": "",
                    "POSTGRES_DB": database,
                    "PROJECT_E2E_FIXTURES": str(fixture),
                    "PROJECT_E2E_MODE": "LEGACY",
                    "PROJECT_E2E_FRONTEND_PORT": "62000",
                    "PROJECT_E2E_BACKEND_PORT": "62001",
                    "PROJECT_E2E_RUNNER_PID": str(os.getpid()),
                }
            )
            for partition, expected in (
                ("workflow", 1),
                ("remaining", 0),
                ("wrong-owner", None),
            ):
                environment["PROJECT_E2E_BROWSER_PARTITION"] = (
                    "remaining" if expected is None else partition
                )
                marker.write_text(
                    json.dumps(
                        {
                            "database": database,
                            "runner_pid": os.getpid(),
                            "browser_partition": partition,
                        }
                    )
                )
                result = subprocess.run(
                    [
                        pnpm,
                        "exec",
                        "playwright",
                        "test",
                        "--config",
                        "playwright.project.config.ts",
                        "project-groups.spec.ts",
                        "project-workflow.spec.ts",
                        "--grep",
                        "personnel administrator",
                        "--list",
                        "--reporter=json",
                        "--pass-with-no-tests",
                    ],
                    cwd=Path(__file__).parent,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                    check=False,
                )
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(
                        "exact owned database and fixture",
                        result.stdout + result.stderr,
                    )
                else:
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    report = json.loads(result.stdout)
                    self.assertEqual(report.get("errors"), [])
                    self.assertEqual(runner.collected_tests(report["suites"]), expected)

    def test_subproject_fixture_requires_exact_database_path_and_live_runner_owner(
        self,
    ):
        fixture_spec = importlib.util.spec_from_file_location(
            "subproject_fixture",
            Path(__file__).parent / "project-settings" / "subproject_fixture.py",
        )
        fixture_module = importlib.util.module_from_spec(fixture_spec)
        fixture_spec.loader.exec_module(fixture_module)
        with tempfile.TemporaryDirectory() as parent:
            database = "erp_e2e_" + uuid.uuid4().hex
            directory = Path(parent) / database
            directory.mkdir()
            fixture = directory / "sessions.json"
            marker = directory / "owner.json"
            marker.write_text(
                json.dumps({"database": database, "runner_pid": os.getpid()})
            )
            fixture_module.validate_fixture(database, fixture)
            for wrong_database, wrong_fixture in (
                ("enterprise_erp", fixture),
                (database, directory / "other.json"),
                ("erp_e2e_" + uuid.uuid4().hex, fixture),
            ):
                with self.assertRaises(RuntimeError):
                    fixture_module.validate_fixture(wrong_database, wrong_fixture)
            marker.write_text(json.dumps({"database": database, "runner_pid": -1}))
            with self.assertRaisesRegex(RuntimeError, "exact runner owner"):
                fixture_module.validate_fixture(database, fixture)

    def test_hr_runner_loads_explicit_environment_before_database_guard(self):
        hr_path = Path(__file__).with_name("run-hr-e2e.py")
        hr_spec = importlib.util.spec_from_file_location("hr_runner", hr_path)
        hr_runner = importlib.util.module_from_spec(hr_spec)
        hr_spec.loader.exec_module(hr_runner)
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / "dedicated.env"
            env_file.touch()
            with (
                patch.object(hr_runner.shutil, "which", return_value="uv"),
                patch.object(hr_runner.psycopg, "connect") as connect,
                patch.object(
                    hr_runner.subprocess,
                    "run",
                    return_value=unittest.mock.Mock(returncode=23),
                ) as run,
            ):
                self.assertEqual(hr_runner.main(["--env-file", str(env_file)]), 23)
                connect.assert_not_called()
                resolved_env = env_file.resolve()
                try:
                    expected_env = Path(
                        os.path.relpath(
                            resolved_env, hr_path.parents[2] / "apps/erp-server"
                        )
                    ).as_posix()
                except ValueError:
                    expected_env = resolved_env.as_posix()
                self.assertEqual(
                    run.call_args.args[0],
                    [
                        "uv",
                        "run",
                        "--env-file",
                        expected_env,
                        "python",
                        "../../tests/e2e/run-hr-e2e.py",
                    ],
                )

    def test_postgresql_major_guard_rejects_an_incompatible_server(self):
        guard = getattr(runner, "require_postgresql18", None)
        self.assertIsNotNone(
            guard, "runner must reject incompatible database major versions"
        )
        connection = unittest.mock.Mock()
        connection.execute.return_value.fetchone.return_value = ("170006",)
        with self.assertRaisesRegex(RuntimeError, "PostgreSQL 18"):
            guard(connection)
        connection.execute.return_value.fetchone.return_value = ("180006",)
        guard(connection)

    def test_owned_directory_and_synthetic_file_have_restrictive_actual_acl(self):
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / "owned-acl"
            runner.create_private_directory(directory)
            fixture = directory / "synthetic.json"
            runner.write_private_json(fixture, {"synthetic": True})
            if os.name == "nt":
                result = subprocess.run(
                    [
                        shutil.which("pwsh") or "powershell",
                        "-NoProfile",
                        "-Command",
                        (
                            "$ErrorActionPreference='Stop'; "
                            "$paths=@($env:TASK7_ACL_DIRECTORY,$env:TASK7_ACL_FILE); "
                            "$sidType=[System.Security.Principal.SecurityIdentifier]; "
                            "$items=foreach($path in $paths){$acl=Get-Acl -LiteralPath $path; "
                            "@{owner=$acl.Owner; owner_sid=$acl.GetOwner($sidType).Value; "
                            "protected=$acl.AreAccessRulesProtected; "
                            "rules=@($acl.Access | ForEach-Object {@{"
                            "sid=$_.IdentityReference.Translate($sidType).Value; "
                            "type=$_.AccessControlType.ToString(); "
                            "inherited=$_.IsInherited; "
                            "inheritance_flags=$_.InheritanceFlags.ToString(); "
                            "rights=$_.FileSystemRights.ToString()}})}}; "
                            "$currentSid=[System.Security.Principal.WindowsIdentity]::"
                            "GetCurrent().User.Value; "
                            "ConvertTo-Json -Depth 5 -InputObject "
                            "@{current_sid=$currentSid; items=@($items)}"
                        ),
                    ],
                    env={
                        **os.environ,
                        "TASK7_ACL_DIRECTORY": str(directory),
                        "TASK7_ACL_FILE": str(fixture),
                    },
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                metadata = json.loads(result.stdout)
                print(json.dumps(metadata, ensure_ascii=True, sort_keys=True))
                broad_sids = {"S-1-1-0", "S-1-5-11", "S-1-5-32-545"}
                self.assertTrue(metadata["items"][0]["protected"])
                for item in metadata["items"]:
                    self.assertEqual(item["owner_sid"], metadata["current_sid"])
                    self.assertTrue(item["rules"])
                    self.assertFalse(
                        any(
                            rule["type"] == "Allow" and rule["sid"] in broad_sids
                            for rule in item["rules"]
                        )
                    )
                    self.assertTrue(
                        all(
                            rule["sid"]
                            in {
                                metadata["current_sid"],
                                "S-1-3-4",
                                "S-1-5-18",
                                "S-1-5-32-544",
                            }
                            for rule in item["rules"]
                            if rule["type"] == "Allow"
                        )
                    )
                self.assertTrue(
                    all(rule["inherited"] for rule in metadata["items"][1]["rules"])
                )
                print(
                    "Synthetic directory/file ACL: "
                    "no Everyone/AuthenticatedUsers/ordinary Users allow rule"
                )
            else:
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(fixture.stat().st_mode), 0o600)

    def test_project_discovery_preserves_both_baselines_in_their_modes(self):
        pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
        self.assertIsNotNone(pnpm, "pnpm is required for the real discovery check")
        required = {
            "LEGACY": {
                "subproject-initiation.spec.ts",
                "project-workflow.spec.ts",
                "project-detail-layout.spec.ts",
                "staged-settlement.spec.ts",
                "quotation-workflow.spec.ts",
            },
            "GRANULAR": {
                "subproject-initiation.spec.ts",
                "project-detail-layout.spec.ts",
                "pmo-todos.spec.ts",
                "permission-management.spec.ts",
                "granular-permissions.spec.ts",
                "staged-settlement.spec.ts",
                "granular-settlement.spec.ts",
                "retained-permissions.spec.ts",
                "acceptance-v2.spec.ts",
                "quotation-workflow.spec.ts",
            },
        }

        for baseline in required.values():
            baseline.update(
                {"monthly-attendance.spec.ts", "output-attendance-workspace.spec.ts"}
            )

        def discovered_files(suites):
            files = set()
            for suite in suites:
                files.update(Path(spec["file"]).name for spec in suite.get("specs", []))
                files.update(discovered_files(suite.get("suites", [])))
            return files

        with tempfile.TemporaryDirectory() as parent:
            fixture = Path(parent) / "discovery.json"
            # Collection only parses this file; no sessions, servers or browsers are used.
            runner.write_private_json(fixture, {})
            environment = os.environ.copy()
            for name in (
                "PLAYWRIGHT_JSON_OUTPUT_DIR",
                "PLAYWRIGHT_JSON_OUTPUT_NAME",
                "PLAYWRIGHT_JSON_OUTPUT_FILE",
            ):
                environment.pop(name, None)
            environment.update(
                {
                    "E2E_BASE_URL": "",
                    "PROJECT_E2E_FIXTURES": str(fixture),
                    "POSTGRES_DB": "erp_e2e_" + uuid.uuid4().hex,
                    "PROJECT_E2E_FRONTEND_PORT": "62000",
                    "PROJECT_E2E_BACKEND_PORT": "62001",
                }
            )
            for mode, baseline_files in required.items():
                with self.subTest(mode=mode):
                    environment["PROJECT_E2E_MODE"] = mode
                    result = subprocess.run(
                        [
                            pnpm,
                            "exec",
                            "playwright",
                            "test",
                            "--config",
                            "playwright.project.config.ts",
                            "--list",
                            "--reporter=json",
                        ],
                        cwd=Path(__file__).parent,
                        env=environment,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    files = discovered_files(json.loads(result.stdout)["suites"])
                    print(
                        f"{mode} discovered baseline files: {', '.join(sorted(files))}"
                    )
                    self.assertTrue(
                        baseline_files <= files,
                        f"{mode} omitted baseline specs: {sorted(baseline_files - files)}",
                    )

    def test_smoke_runner_normalizes_color_environment_and_forwards_result(self):
        smoke_path = Path(__file__).with_name("run-smoke-e2e.py")
        self.assertTrue(
            smoke_path.exists(), "smoke runner must normalize its child environment"
        )
        smoke_spec = importlib.util.spec_from_file_location("smoke_runner", smoke_path)
        smoke_runner = importlib.util.module_from_spec(smoke_spec)
        smoke_spec.loader.exec_module(smoke_runner)
        completed = unittest.mock.Mock(returncode=23)
        with (
            patch.dict(
                os.environ, {"NO_COLOR": "1", "FORCE_COLOR": "1", "E2E_BASE_URL": ""}
            ),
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
        frontend = int(call.kwargs["env"]["SMOKE_FRONTEND_PORT"])
        backend = int(call.kwargs["env"]["SMOKE_BACKEND_PORT"])
        self.assertTrue(0 < frontend <= 65535 and 0 < backend <= 65535)
        self.assertNotEqual(frontend, backend)
        self.assertNotIn("NO_COLOR", call.kwargs["env"])
        self.assertEqual(call.kwargs["env"]["FORCE_COLOR"], "1")
        self.assertEqual(os.environ["NO_COLOR"], "1")

    def test_private_directory_is_created_with_restrictive_initial_mode(self):
        creator = getattr(runner, "create_private_directory", None)
        self.assertIsNotNone(creator, "runner must expose private directory creation")
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / "owned"
            real_mkdir = Path.mkdir
            with patch.object(
                Path, "mkdir", autospec=True, side_effect=real_mkdir
            ) as mkdir:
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
            patch.dict(
                os.environ, {"E2E_BASE_URL": "", "POSTGRES_HOST": "example.invalid"}
            ),
            self.assertRaisesRegex(SystemExit, "local PostgreSQL"),
        ):
            runner.main("LEGACY", [])

    def test_existing_database_is_refused_and_never_removed(self):
        if os.environ.get("POSTGRES_HOST", "127.0.0.1") not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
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
                connection.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname))
                )
                owned = True
                with (
                    patch.dict(os.environ, {"E2E_BASE_URL": ""}),
                    patch.object(runner.uuid, "uuid4", return_value=run_id),
                    self.assertRaisesRegex(
                        RuntimeError, "Refusing an existing database"
                    ),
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
                    connection.execute(
                        sql.SQL("DROP DATABASE {}").format(sql.Identifier(dbname))
                    )
                    self.assertIsNone(
                        connection.execute(
                            "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                        ).fetchone()
                    )


if __name__ == "__main__":
    unittest.main()
