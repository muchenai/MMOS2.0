"""Behavior checks for CI scope detection and backend timing summaries; never run tests."""

import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRY = ROOT / "scripts" / "test-gate.py"
sys.path.insert(0, str(ROOT / "scripts"))
ci = importlib.import_module("test_gate.ci")

NOTHING = {"any": False, "frontend": False, "backend": False, "e2e": False, "docker": False}
EVERYTHING = dict.fromkeys(NOTHING, True)


def enabled(result):
    return {scope for scope in ci.SCOPES if result[scope]}


class ScopeTests(unittest.TestCase):
    def test_each_area_enables_only_the_jobs_that_read_it(self):
        cases = {
            "apps/web-admin/src/App.tsx": {"frontend", "e2e"},
            "packages/ui/src/Button.tsx": {"frontend", "e2e"},
            "packages/api-client/src/index.ts": {"frontend", "backend", "e2e"},
            "apps/erp-server/src/modules/hr/services.py": {"backend", "e2e"},
            "apps/erp-server/uv.lock": {"backend", "e2e", "docker"},
            "apps/erp-server/Dockerfile": {"backend", "e2e", "docker"},
            "contracts/openapi/openapi.json": {"frontend", "backend", "e2e"},
            "tests/e2e/specs/login.spec.ts": {"frontend", "e2e"},
            "tests/e2e/package.json": {"frontend", "e2e", "docker"},
            "deploy/compose/compose.yaml": {"backend", "docker"},
            ".dockerignore": {"docker"},
            "scripts/test-backend.py": {"frontend", "backend", "e2e"},
            ".github/workflows/baseline.yml": set(ci.SCOPES),
            "pnpm-lock.yaml": set(ci.SCOPES),
            "package.json": {"frontend", "e2e", "docker"},
            ".python-version": {"backend", "e2e", "docker"},
            "patches/antd.patch": {"frontend", "e2e", "docker"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(set(ci.path_scopes(path)), expected)
                result = ci.classify_changes([path])
                self.assertTrue(result["any"])
                self.assertEqual(enabled(result), expected)

    def test_changes_combine_their_jobs(self):
        result = ci.classify_changes(["apps/web-admin/src/App.tsx", "deploy/compose/compose.yaml"])
        self.assertEqual(result, {**EVERYTHING})

    def test_documentation_enables_nothing(self):
        for path in (
            "README.md",
            "apps/erp-server/README.md",
            ".superpowers/sdd/task-1-report.md",
            "docs/runbooks/ci-pipeline.md",
            "docs/database/erd/hr.mmd",
            "docs/adr/operating-dashboard-data-mapping.csv",
            "docs/superpowers/specs/2026-10-15-mmos-cli/api-inventory.csv",
            "diagrams/2026-09-03T103957/diagram.png",
        ):
            with self.subTest(path=path):
                self.assertEqual(ci.path_scopes(path), ())
        self.assertEqual(ci.classify_changes(["README.md", "docs/a.png"]), NOTHING)
        self.assertEqual(ci.classify_changes([]), NOTHING)

    def test_documentation_data_read_by_tests_enables_those_tests(self):
        self.assertEqual(
            ci.path_scopes("docs/superpowers/specs/2026-10-26-operating-position-cost-history.csv"),
            ("backend",),
        )
        self.assertEqual(
            ci.path_scopes("docs/permissions/2026-11-13-phase1/catalog.json"), ("frontend",)
        )

    def test_unrecognized_paths_enable_every_job(self):
        for path in ("Taskfile.yml", ".gitignore", ".env.example", "draft/draft.xml", "x/y.py"):
            with self.subTest(path=path):
                self.assertIsNone(ci.path_scopes(path))
                result = ci.classify_changes(["docs/a.md", path, "apps/web-admin/x.ts"])
                self.assertEqual(result, EVERYTHING)

    def test_change_lists_are_nul_separated_and_keep_non_ascii_names(self):
        data = "docs/证据.json\0apps/web-admin/src/页面.tsx\0"
        self.assertEqual(
            ci.parse_changed_files(data), ["docs/证据.json", "apps/web-admin/src/页面.tsx"]
        )
        self.assertEqual(ci.parse_changed_files(""), [])


class EventTests(unittest.TestCase):
    def test_pull_requests_run_only_affected_jobs(self):
        outputs = ci.ci_scope_outputs("pull_request", ["apps/web-admin/src/App.tsx"])
        expected = {**NOTHING, "any": True, "frontend": True, "e2e": True, "nightly": False}
        self.assertEqual(outputs, expected)
        self.assertEqual(ci.ci_scope_outputs("pull_request", ["docs/a.md"])["any"], False)

    def test_pushes_run_every_job_unless_only_documentation_changed(self):
        self.assertEqual(
            ci.ci_scope_outputs("push", ["apps/web-admin/src/App.tsx"]),
            {**EVERYTHING, "nightly": False},
        )
        self.assertEqual(ci.ci_scope_outputs("push", ["docs/a.md"]), {**NOTHING, "nightly": False})

    def test_unknown_change_lists_run_every_job(self):
        for event in ("pull_request", "push"):
            with self.subTest(event=event):
                self.assertEqual(ci.ci_scope_outputs(event), {**EVERYTHING, "nightly": False})

    def test_scheduled_and_manual_runs_are_nightly_and_run_every_job(self):
        for event in ("schedule", "workflow_dispatch"):
            for paths in (None, [], ["docs/a.md"]):
                with self.subTest(event=event, paths=paths):
                    self.assertEqual(
                        ci.ci_scope_outputs(event, paths), {**EVERYTHING, "nightly": True}
                    )


class DocumentationReferenceTests(unittest.TestCase):
    # Quoted paths such as "docs/x.csv" or '../../docs/x.json' in code under these roots.
    LITERAL = re.compile(r"""["'`](?:\.\./)*(docs/[^"'`\s]+)["'`]""")
    SUFFIXES = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".mts"}

    def test_literal_pattern_finds_quoted_documentation_paths(self):
        # Without this check a broken pattern would let the scan below pass by matching nothing.
        text = (
            "readFileSync(resolve(__dirname, '../../../docs/x/catalog.json'));\n"
            'ROOT / "docs/a.csv"\n'
            "`docs/b.json` but not docs/unquoted.csv"
        )
        self.assertEqual(
            self.LITERAL.findall(text), ["docs/x/catalog.json", "docs/a.csv", "docs/b.json"]
        )

    def test_code_never_reads_documentation_that_ci_would_skip(self):
        listed = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "-z",
                "--",
                "apps",
                "packages",
                "scripts",
                "tests",
            ],
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8")
        this_file = Path(__file__).resolve()
        sources = [
            ROOT / name
            for name in listed.split("\0")
            if Path(name).suffix in self.SUFFIXES and (ROOT / name).is_file()
        ]
        sources = [path for path in sources if path != this_file]
        self.assertTrue(sources)
        skipped = {}
        for path in sources:
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in self.LITERAL.finditer(text):
                if ci.path_scopes(match.group(1)) == ():
                    skipped[match.group(1)] = path.relative_to(ROOT).as_posix()
        self.assertEqual(
            skipped, {}, "Add a scripts/test_gate/ci.py rule for documentation that code reads"
        )


class TimingTests(unittest.TestCase):
    FILES = {"tests/test_a.py", "src/modules/hr/tests/test_b.py"}

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.directory = Path(self.scratch.name)

    def report(self, body, name="report.xml"):
        path = self.directory / name
        path.write_text(body, encoding="utf-8")
        return path

    def test_summary_totals_files_and_slowest_tests(self):
        path = self.report(
            '<testsuites><testsuite tests="4" failures="1" errors="0" skipped="1" time="12.5">'
            '<testcase classname="tests.test_a" name="test_x" time="1.5"/>'
            '<testcase classname="tests.test_a.TestThing" name="test_y[a.b]" time="2.5"/>'
            '<testcase classname="src.modules.hr.tests.test_b" name="test_z" time="4"/>'
            '<testcase classname="conftest" name="test_gone" time="0.5"/>'
            "</testsuite></testsuites>"
        )
        summary = ci.summarize_junit(path, self.FILES)
        totals = {key: summary[key] for key in ("tests", "failures", "errors", "skipped")}
        self.assertEqual(totals, {"tests": 4, "failures": 1, "errors": 0, "skipped": 1})
        self.assertEqual(summary["wall_seconds"], 12.5)
        self.assertEqual(summary["case_seconds"], 8.5)
        self.assertEqual(summary["unmapped_seconds"], 0.5)
        self.assertEqual(
            summary["files"], {"tests/test_a.py": 4.0, "src/modules/hr/tests/test_b.py": 4.0}
        )
        self.assertEqual(
            summary["slowest"],
            [
                (4.0, "src/modules/hr/tests/test_b.py::test_z"),
                (2.5, "tests/test_a.py::TestThing::test_y[a.b]"),
                (1.5, "tests/test_a.py::test_x"),
                (0.5, "conftest::test_gone"),
            ],
        )

    def test_summary_keeps_only_the_slowest_tests_in_report_order_for_ties(self):
        cases = "".join(
            f'<testcase classname="tests.test_a" name="test_{index}" time="{index % 3}"/>'
            for index in range(30)
        )
        summary = ci.summarize_junit(self.report(f'<testsuite tests="30">{cases}</testsuite>'), [])
        self.assertEqual(len(summary["slowest"]), ci.SUMMARY_LIMIT)
        self.assertEqual(summary["slowest"][0], (2.0, "tests.test_a::test_2"))
        self.assertEqual(summary["slowest"][1], (2.0, "tests.test_a::test_5"))
        self.assertEqual(summary["unmapped_seconds"], summary["case_seconds"])

    def test_summary_rejects_unreadable_reports(self):
        for body in (
            "<testsuites>",
            "<html/>",
            '<testsuite><testcase name="t" time="-1"/></testsuite>',
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                ci.summarize_junit(self.report(body), self.FILES)

    def test_backend_test_files_lists_pytest_modules_only(self):
        backend = self.directory / "backend"
        for relative in (
            "tests/test_a.py",
            "tests/helpers.py",
            "src/modules/hr/tests/test_b.py",
            "src/modules/hr/services.py",
            "src/modules/x/check_test.py",
            "other/test_c.py",
        ):
            target = backend / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        self.assertEqual(
            ci.backend_test_files(backend),
            {"tests/test_a.py", "src/modules/hr/tests/test_b.py", "src/modules/x/check_test.py"},
        )

    def test_rendered_summary_escapes_cells_and_reports_missing_rounds(self):
        rounds = {
            "non-transactional": {
                "tests": 12345,
                "failures": 1,
                "errors": 0,
                "skipped": 2,
                "wall_seconds": 3725.0,
                "case_seconds": 59.4,
                "unmapped_seconds": 3.0,
                "files": {"tests/test_a.py": 30.0},
                "slowest": [(20.0, "tests/test_a.py::test_x[a|b]")],
            }
        }
        text = ci.render_timings_summary(
            ["non-transactional", "transactional"], rounds, ["transactional: bad x|y"]
        )
        self.assertIn("| non-transactional | 12,345 | 1 | 0 | 2 | 1h02m05s | 0m59s |", text)
        self.assertIn("| transactional | report unavailable |", text)
        self.assertIn("> **Timing report problem:** transactional: bad x\\|y", text)
        self.assertIn("| 30.0 | `tests/test_a.py` |", text)
        self.assertIn("| 20.0 | `tests/test_a.py::test_x[a\\|b]` |", text)
        self.assertIn("0m03s of test time could not be mapped to a file.", text)

    def test_history_document_keeps_rounded_seconds_per_round(self):
        rounds = {"transactional": {"files": {"tests/test_b.py": 2.00049, "tests/test_a.py": 1.0}}}
        self.assertEqual(
            ci.timings_document(rounds),
            {
                "schema_version": ci.TIMINGS_SCHEMA_VERSION,
                "rounds": {"transactional": {"tests/test_a.py": 1.0, "tests/test_b.py": 2.0}},
            },
        )


class CliTests(unittest.TestCase):
    ALL_TRUE = [f"{key}=true" for key in ("any", *ci.SCOPES)]

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.directory = Path(self.scratch.name)
        self.backend = self.directory / "backend"
        (self.backend / "tests").mkdir(parents=True)
        (self.backend / "tests" / "test_a.py").write_text("", encoding="utf-8")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ENTRY), *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def test_help_lists_ci_commands(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ci-scopes", result.stdout)
        self.assertIn("ci-timings", result.stdout)

    def test_scopes_print_job_outputs_and_explain_each_path(self):
        changed = self.directory / "changed"
        changed.write_bytes("apps/web-admin/src/页面.tsx\0docs/a.md\0".encode())
        result = self.run_cli("ci-scopes", "--event", "pull_request", "--changed-files", changed)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "any=true",
                "frontend=true",
                "backend=false",
                "e2e=true",
                "docker=false",
                "nightly=false",
            ],
        )
        self.assertIn("apps/web-admin/src/页面.tsx: frontend, e2e", result.stderr)
        self.assertIn("docs/a.md: documentation", result.stderr)

        changed.write_bytes(b"Taskfile.yml\0")
        result = self.run_cli("ci-scopes", "--event", "pull_request", "--changed-files", changed)
        self.assertEqual(result.stdout.splitlines(), [*self.ALL_TRUE, "nightly=false"])
        self.assertIn("Taskfile.yml: unrecognized, runs every scope", result.stderr)

    def test_scopes_without_a_readable_change_list_run_every_job(self):
        invalid = self.directory / "invalid"
        invalid.write_bytes(b"\xff\xfe")
        for extra in (
            [],
            ["--changed-files", self.directory / "missing"],
            ["--changed-files", invalid],
        ):
            with self.subTest(extra=extra):
                result = self.run_cli("ci-scopes", "--event", "pull_request", *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), [*self.ALL_TRUE, "nightly=false"])
                self.assertIn("every scope runs", result.stderr)
        result = self.run_cli("ci-scopes", "--event", "schedule")
        self.assertEqual(result.stdout.splitlines(), [*self.ALL_TRUE, "nightly=true"])

    def test_timings_append_summary_and_never_overwrite_history(self):
        report = self.directory / "a.xml"
        report.write_text(
            '<testsuite tests="1" time="3">'
            '<testcase classname="tests.test_a" name="test_x" time="2.5"/></testsuite>',
            encoding="utf-8",
        )
        summary = self.directory / "summary.md"
        summary.write_text("existing\n", encoding="utf-8")
        history = self.directory / "out" / "timings.json"
        args = [
            "ci-timings",
            "--backend",
            self.backend,
            "--report",
            f"non-transactional={report}",
            "--json-output",
            history,
            "--summary-output",
            summary,
        ]
        result = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = summary.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("existing\n## Backend test timings\n"), text)
        self.assertIn("`tests/test_a.py::test_x`", text)
        self.assertEqual(
            json.loads(history.read_text(encoding="utf-8")),
            {"schema_version": 1, "rounds": {"non-transactional": {"tests/test_a.py": 2.5}}},
        )
        again = self.run_cli(*args)
        self.assertEqual(again.returncode, 2)
        self.assertIn("test-gate:", again.stderr)

    def test_timings_without_every_round_report_skip_history(self):
        report = self.directory / "a.xml"
        report.write_text('<testsuite tests="0"/>', encoding="utf-8")
        history = self.directory / "timings.json"
        result = self.run_cli(
            "ci-timings",
            "--backend",
            self.backend,
            "--report",
            f"non-transactional={report}",
            "--report",
            f"transactional={self.directory / 'missing.xml'}",
            "--json-output",
            history,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| transactional | report unavailable |", result.stdout)
        self.assertIn("Timing report problem", result.stdout)
        self.assertIn("timing history not written", result.stderr)
        self.assertFalse(history.exists())

    def test_timings_reject_bad_round_names_and_missing_test_modules(self):
        for reports in (["Bad=x.xml"], ["=x.xml"], ["name"], ["name="], ["a=x.xml", "a=y.xml"]):
            with self.subTest(reports=reports):
                flags = [item for value in reports for item in ("--report", value)]
                result = self.run_cli("ci-timings", "--backend", self.backend, *flags)
                self.assertEqual(result.returncode, 2)
                self.assertIn("test-gate:", result.stderr)
        empty = self.directory / "empty"
        empty.mkdir()
        result = self.run_cli("ci-timings", "--backend", empty, "--report", "a=x.xml")
        self.assertEqual(result.returncode, 2)
        self.assertIn("No backend test modules", result.stderr)


if __name__ == "__main__":
    unittest.main()
