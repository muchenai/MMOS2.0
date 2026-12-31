"""The static gate must fail closed and preserve all three source scopes."""

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "static_checks", Path(__file__).parents[1] / "static_checks.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class StaticChecksTests(unittest.TestCase):
    def test_covers_backend_tools_and_nested_e2e_without_shell_globs(self):
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

        with (
            patch.dict(MODULE.os.environ, MMOS_MIGRATION_BASE="HEAD"),
            patch.object(MODULE.subprocess, "run", side_effect=run),
        ):
            self.assertEqual(MODULE.main(), 0)
        ruff_calls = [
            item for item in calls if item[0][:3] == [MODULE.sys.executable, "-m", "ruff"]
        ]
        git_calls = [item for item in calls if item[0][:1] == ["git"]]
        self.assertEqual(len(ruff_calls), 6)
        self.assertEqual(len(git_calls), 3)
        self.assertEqual(len(calls), 9)
        self.assertIn("ls-files", git_calls[0][0])
        self.assertIn("--cached", git_calls[1][0])
        self.assertNotIn("--cached", git_calls[2][0])
        self.assertEqual(ruff_calls[0][1]["cwd"], MODULE.ROOT / "apps/erp-server")
        self.assertEqual(ruff_calls[0][0][-1], ".")
        self.assertIn("scripts/tests", ruff_calls[2][0])
        self.assertIn("scripts/static_checks.py", ruff_calls[2][0])
        self.assertIn("scripts/test-backend.py", ruff_calls[2][0])
        self.assertIn("deploy/project-jobs", ruff_calls[2][0])
        self.assertEqual(ruff_calls[4][0][-1], "tests/e2e")
        for command, kwargs in ruff_calls:
            self.assertNotIn("*", " ".join(command))
            self.assertFalse(kwargs.get("shell", False))
            self.assertEqual(command[:3], [MODULE.sys.executable, "-m", "ruff"])
        self.assertIn("--check", ruff_calls[1][0])
        self.assertNotIn("--fix", ruff_calls[0][0])

    def test_lint_failure_stops_gate_and_preserves_exit_code(self):
        with patch.object(
            MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 2)
        ) as run:
            self.assertEqual(MODULE.main(), 2)
        self.assertEqual(run.call_count, 1)

    def test_format_failure_is_not_swallowed(self):
        with patch.object(
            MODULE.subprocess,
            "run",
            side_effect=[subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)],
        ) as run:
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 2)

    def test_service_boundary_violations_fail_static_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scanner_dst = root / "apps/erp-server/tests/architecture/boundary_scan.py"
            scanner_dst.parent.mkdir(parents=True)
            shutil.copy2(
                MODULE.ROOT / "apps/erp-server/tests/architecture/boundary_scan.py", scanner_dst
            )
            bad = root / "apps/erp-server/src/modules/integration/use_cases/bad.py"
            bad.parent.mkdir(parents=True)
            bad.write_text(
                "from modules.hr.use_cases.onboarding_access import permits_material_review\n",
                encoding="utf-8",
            )
            good = root / "apps/erp-server/src/modules/integration/use_cases/good.py"
            good.write_text(
                "from modules.hr.services import require_onboarding_offer_sync_access\n",
                encoding="utf-8",
            )
            errors = MODULE.check_service_boundaries(root)
            self.assertEqual(len(errors), 1)
            self.assertIn("integration/use_cases/bad.py:1:", errors[0])

        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(
                MODULE,
                "check_service_boundaries",
                return_value=["integration/use_cases/bad.py:1: 禁止依赖其他模块内部实现"],
            ),
        ):
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 6)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class MigrationHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "apps/erp-server/src/modules/hr/migrations/0099_existing.py"
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "true")
        write(self.file, "value = 1\n")
        self.git("add", ".")
        self.base = self.git("write-tree")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout.strip()

    def check(self):
        return MODULE.check_migration_history(self.root, self.base)

    def test_allows_new_files_and_normal_checkout_line_endings(self):
        self.file.write_bytes(b"value = 1\r\n")
        write(self.file.with_name("0100_new.py"), "new = True\n")
        self.git("add", ".")
        self.assertEqual(self.check(), [])

    def test_only_line_endings_are_ignored_without_git_conversion(self):
        self.git("config", "core.autocrlf", "false")
        self.file.write_bytes(b"value = 1\r\n")
        self.assertEqual(self.check(), [])
        self.git("add", ".")
        self.assertEqual(self.check(), [])
        self.file.write_bytes(b"value = 2\r\n")
        self.assertIn(self.file.name, str(self.check()))

    def test_includes_migration_helpers_and_deleted_empty_files(self):
        helper = self.file.with_name("_backfill.py")
        init = self.file.with_name("__init__.py")
        write(helper, "flag = True\n")
        write(init, "")
        self.git("add", ".")
        self.base = self.git("write-tree")
        write(helper, "flag = False\n")
        init.unlink()
        errors = self.check()
        self.assertIn(helper.name, str(errors))
        self.assertIn(init.name, str(errors))

    def test_detects_unstaged_edit_and_staged_change_hidden_by_worktree(self):
        write(self.file, "value = 2\n")
        self.assertIn(self.file.name, str(self.check()))
        self.git("add", ".")
        write(self.file, "value = 1\n")
        self.assertIn(self.file.name, str(self.check()))

    def test_delete_or_rename_is_not_an_addition(self):
        self.file.rename(self.file.with_name("0100_renamed.py"))
        self.assertIn(self.file.name, str(self.check()))
        self.git("add", "-A")
        self.assertIn(self.file.name, str(self.check()))

    def test_unknown_base_fails_closed(self):
        self.assertTrue(MODULE.check_migration_history(self.root, "missing-base"))

    def test_release_baseline_does_not_replace_head(self):
        with (
            patch.dict(MODULE.os.environ, MMOS_MIGRATION_BASE=self.base),
            patch.object(MODULE, "check_migration_history", return_value=[]) as check,
        ):
            self.assertEqual(MODULE.check_repo_hygiene(), 0)
        self.assertEqual([call.args[1] for call in check.call_args_list], ["HEAD", self.base])


class StandardsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.docs = self.root / "docs" / "standards"
        self.index = self.docs / "README.md"
        write(self.index, "[规范](frontend/ui.md#1-日期金额)\n")
        write(self.docs / "frontend/ui.md", "## 1 日期、金额\n")

    def test_links_headings_svgs_and_code(self):
        write(self.docs / "ok.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        content = self.index.read_text(encoding="utf-8")
        write(self.index, content + "![例](ok.svg)\n```python\ns = '[x](not-a-link)'\n```\n")
        self.assertEqual(MODULE.check_standards(self.root), [])
        write(self.docs / "frontend/ui.md", "## 改名\n")
        self.assertIn("#1-日期金额", str(MODULE.check_standards(self.root)))

    def test_rejects_missing_file_invalid_image_and_path_outside_repo(self):
        write(self.docs / "bad.svg", "<svg")
        write(self.index, "![例](bad.svg)\n[B](missing.md)\n[C](../../../not-in-repo.md)\n")
        errors = MODULE.check_standards(self.root)
        for target in ("bad.svg", "missing.md", "not-in-repo.md"):
            self.assertIn(target, str(errors))

    def test_bad_python_and_open_fence_fail(self):
        for example in ("def broken(:\n```", "x = 1"):
            write(self.index, "```python\n" + example)
            self.assertTrue(MODULE.check_standards(self.root))

    def test_heading_text_is_preserved_but_code_is_not_scanned_for_links(self):
        content = "## 执行 `pnpm verify`\n\n`[示例](missing.md)`\n"
        write(self.docs / "frontend/ui.md", content)
        write(
            self.index,
            content + "[本页](#执行-pnpm-verify)\n[指南](frontend/ui.md#执行-pnpm-verify)",
        )
        self.assertEqual(MODULE.check_standards(self.root), [])
        write(self.index, content + "[错链](#执行)")
        self.assertIn("#执行", str(MODULE.check_standards(self.root)))

    def test_external_headings_skip_fenced_comments_and_preserve_inline_code(self):
        write(
            self.docs.parent / "guide.md",
            "~~~python\n# phantom\n# 执行 pnpm verify\n~~~\n## 执行 `pnpm verify`\n",
        )
        write(self.index, "[运行](../guide.md#执行-pnpm-verify)\n[错误](../guide.md#phantom)")
        errors = MODULE.check_standards(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn("#phantom", errors[0])

    def test_python_info_and_nested_examples_preserve_line_numbers(self):
        for info, prefix in [
            ("Python", ""),
            ("python title=example.py", ""),
            ("PY title=quote.py", "> "),
            ("py", "    "),
        ]:
            with self.subTest(info=info, prefix=prefix):
                write(
                    self.index,
                    f"1. 示例\n\n{prefix}~~~{info}\n{prefix}value = 1\n{prefix}if x\n{prefix}~~~\n",
                )
                errors = MODULE.check_standards(self.root)
                self.assertEqual(len(errors), 1)
                self.assertIn("README.md:5:", errors[0])

    def test_nested_examples_keep_relative_indentation_and_ignore_literal_fences(self):
        write(
            self.index,
            "> ```Python\n> if True:\n>     value = 1\n> ```\n"
            "1. Example\n\n    ~~~py\n    if True:\n        value = 1\n    ~~~\n"
            "````md\n> ```python\n> if x\n> ```\n````\n",
        )
        self.assertEqual(MODULE.check_standards(self.root), [])

    def test_quote_end_cannot_hide_later_headings_or_examples(self):
        text = "> ~~~md\n> text\n\n## Next\n\n~~~python\nif x\n~~~\n"
        write(self.docs.parent / "guide.md", text)
        write(self.index, text + "[标题](../guide.md#next)\n[本页](#next)\n")
        errors = MODULE.check_standards(self.root)
        self.assertEqual(len(errors), 2)
        self.assertIn("README.md:1: 示例代码块未关闭", errors[0])
        self.assertIn("README.md:7:", errors[1])

    def test_quote_marker_can_have_an_optional_space(self):
        write(self.index, ">~~~Python\n> value = 1\n> ~~~\n")
        self.assertEqual(MODULE.check_standards(self.root), [])

    def test_repository_standards_pass(self):
        self.assertEqual(MODULE.check_standards(), [])


class LegacyRetirementRatchetTests(unittest.TestCase):
    def tree(self, root: Path, baseline=None):
        modules = root / "apps/erp-server/src/modules"
        write(
            modules / "hr/use_cases/access.py",
            "from modules.iam import services as iam\n"
            "# business_permissions_enabled() in a comment never counts\n"
            "TEXT = 'user.has_perm(x) in a string never counts'\n"
            "def allowed(actor):\n"
            "    if iam.business_permissions_enabled():\n"
            "        return True\n"
            "    return actor.has_perm('hr.view_people') or actor.get_all_permissions()\n",
        )
        write(
            modules / "iam/use_cases/business_authorization.py",
            "def business_permissions_enabled():\n"
            "    return True\n"
            "def caller():\n"
            "    return business_permissions_enabled()\n",
        )
        # Tests and migrations are outside the runtime scope.
        write(
            modules / "hr/tests/test_access.py", "business_permissions_enabled()\nu.has_perm(1)\n"
        )
        write(modules / "hr/migrations/0001_x.py", "business_permissions_enabled()\n")
        web = root / "apps/web-admin/src"
        write(web / "app/Routes.tsx", 'if (c.permissions_mode === "LEGACY") {}\n')
        write(web / "app/Routes.test.tsx", 'c.permissions_mode = "LEGACY";\n')
        write(web / "test/fixtures.ts", 'permissions_mode: "LEGACY"\n')
        if baseline is not None:
            write(root / MODULE.LEGACY_BASELINE, json.dumps(baseline))

    def test_counts_only_runtime_calls_and_production_frontend_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(root)
            self.assertEqual(
                MODULE.legacy_retirement_counts(root),
                {
                    "business_permissions_enabled_calls": 2,
                    "django_permission_api_calls": 2,
                    "frontend_permissions_mode_references": 1,
                },
            )

    def test_growth_fails_and_shrink_only_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(
                root,
                {
                    "_comment": "ignored",
                    "business_permissions_enabled_calls": 1,
                    "django_permission_api_calls": 5,
                    "frontend_permissions_mode_references": 1,
                },
            )
            errors, notes = MODULE.check_legacy_retirement_ratchet(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("business_permissions_enabled_calls = 2", errors[0])
        self.assertEqual(len(notes), 1)
        self.assertIn("django_permission_api_calls = 2", notes[0])

    def test_missing_or_invalid_baseline_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.tree(root)
            errors, _ = MODULE.check_legacy_retirement_ratchet(root)
            self.assertEqual(len(errors), 1)
            write(root / MODULE.LEGACY_BASELINE, json.dumps({"django_permission_api_calls": True}))
            errors, _ = MODULE.check_legacy_retirement_ratchet(root)
        self.assertEqual(len(errors), len(MODULE.LEGACY_COUNTS))

    def test_repository_is_within_committed_baseline(self):
        errors, _ = MODULE.check_legacy_retirement_ratchet()
        self.assertEqual(errors, [])

    def test_ratchet_failure_fails_static_gate_after_other_checks(self):
        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(MODULE, "check_service_boundaries", return_value=[]),
            patch.object(MODULE, "check_legacy_retirement_ratchet", return_value=(["grew"], [])),
        ):
            self.assertEqual(MODULE.main(), 1)
        self.assertEqual(run.call_count, 6)


class CompetingLockfileTests(unittest.TestCase):
    DOCS = "docs"

    def test_allows_canonical_pnpm_and_uv_lockfiles_and_ignores_vendor_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
            write(root / "apps/erp-server/uv.lock", "version = 1\n")
            write(root / "node_modules/pkg/package-lock.json", "{}\n")
            write(root / "apps/erp-server/.venv/yarn.lock", "# ignored\n")
            self.assertEqual(MODULE.check_competing_lockfiles(root), [])

    def test_rejects_competing_and_non_allowlisted_lockfiles_everywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
            write(root / "apps/erp-server/uv.lock", "version = 1\n")
            write(root / "package-lock.json", "{}\n")
            write(root / "apps/web-admin/yarn.lock", "# yarn lockfile v1\n")
            write(root / "uv.lock", "version = 1\n")
            write(root / "packages/ui/pnpm-lock.yaml", "lockfileVersion: '9.0'\n")
            write(root / "packages/ui/pdm.lock", "[metadata]\n")
            write(root / self.DOCS / "yarn.lock", "# yarn under docs\n")
            write(root / self.DOCS / "venv" / "yarn.lock", "# yarn under commitable venv\n")
            errors = MODULE.check_competing_lockfiles(root)
        joined = "\n".join(errors)
        self.assertEqual(len(errors), 7)
        for bad in (
            "package-lock.json",
            "apps/web-admin/yarn.lock",
            "uv.lock",
            "packages/ui/pnpm-lock.yaml",
            "packages/ui/pdm.lock",
            f"{self.DOCS}/yarn.lock",
            f"{self.DOCS}/venv/yarn.lock",
        ):
            self.assertIn(bad, joined)

    def test_git_tracked_lockfile_inside_ignored_dir_is_still_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            fake_ls = subprocess.CompletedProcess(
                ["git"], 0, stdout=b"pnpm-lock.yaml\0node_modules/evil/yarn.lock\0", stderr=b""
            )
            with patch.object(MODULE.subprocess, "run", return_value=fake_ls):
                errors = MODULE.check_competing_lockfiles(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("node_modules/evil/yarn.lock", errors[0])

    def test_walk_permission_error_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def fake_walk(top, onerror=None, **kwargs):
                if onerror is not None:
                    onerror(PermissionError(13, "Permission denied", str(root / "secret")))
                return iter(())

            with patch.object(MODULE.os, "walk", side_effect=fake_walk):
                errors = MODULE.check_competing_lockfiles(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("fail-closed", errors[0])

    def test_repository_has_no_competing_lockfiles(self):
        self.assertEqual(MODULE.check_competing_lockfiles(), [])

    def test_competing_lockfile_failure_fails_static_gate(self):
        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(MODULE, "check_service_boundaries", return_value=[]),
            patch.object(MODULE, "check_legacy_retirement_ratchet", return_value=([], [])),
            patch.object(
                MODULE, "check_competing_lockfiles", return_value=["禁止提交竞争锁文件：yarn.lock"]
            ),
        ):
            self.assertEqual(MODULE.main([]), 1)
        self.assertEqual(run.call_count, 6)


class AgentsDocGateTests(unittest.TestCase):
    DOCS = "docs"

    def test_accepts_agents_within_limit_and_existing_docs_pointers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / self.DOCS / "principles-and-goals.md", "# Principles\n")
            write(root / self.DOCS / "runbooks" / "ci-pipeline.md", "# CI\n")
            write(
                root / "AGENTS.md",
                "# Rules\n"
                f"- [原则]({self.DOCS}/principles-and-goals.md)\n"
                f"- [CI](./{self.DOCS}/runbooks/ci-pipeline.md#sec)\n"
                f"- [{self.DOCS}/missing.md](https://example.com/{self.DOCS}/missing.md)\n"
                f"- [{self.DOCS}/missing.md][ext]\n"
                f"- 通配符描述 `{self.DOCS}/*.md` 不应误报\n"
                f"- 外链 [query](https://example.org/?path={self.DOCS}/missing.md) 不误报\n"
                f"- 含括号裸外链 https://example.com/v(1)/?path={self.DOCS}/missing.md 不误报\n"
                f"- 历史路径 C:/MMOS2.0/{self.DOCS}/missing.md 不误报\n"
                f"\n[ext]: https://example.com/{self.DOCS}/missing.md\n",
            )
            self.assertEqual(MODULE.check_agents_doc(root), [])

    def test_rejects_agents_exceeding_16kb_hard_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "AGENTS.md", "a" * (MODULE.AGENTS_MAX_BYTES + 1))
            errors = MODULE.check_agents_doc(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("16385 B > 16384 B", errors[0])

    def test_accepts_agents_at_exact_16kb_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "AGENTS.md", "a" * MODULE.AGENTS_MAX_BYTES)
            self.assertEqual(MODULE.check_agents_doc(root), [])

    def test_rejects_broken_docs_pointers_across_markdown_and_inline_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / self.DOCS / "existing.md", "# ok\n")
            missing = f"{self.DOCS}/missing-guide.md"
            deleted = f"{self.DOCS}/runbooks/deleted.md"
            unicode_md = f"{self.DOCS}/不存在.md"
            unicode_inline = f"{self.DOCS}/行内缺失.md"
            unicode_ref = f"{self.DOCS}/引用缺失.md"
            unicode_plain = f"{self.DOCS}/纯文本缺失.md"
            encoded_space = f"{self.DOCS}/broken%20link.md"
            parens_missing = f"{self.DOCS}/not-there(v2).md"
            write(
                root / "AGENTS.md",
                f"- [ok]({self.DOCS}/existing.md)\n"
                f"- [broken]({missing})\n"
                f"- `{deleted}`\n"
                f"- [a]({unicode_md})\n"
                f"- `{unicode_inline}`\n"
                "- [指南][g]\n"
                f"- 详见 {unicode_plain}。\n"
                f"- [b]({encoded_space})\n"
                f"- [d]({parens_missing})\n"
                f"\n[g]: {unicode_ref}\n",
            )
            errors = MODULE.check_agents_doc(root)
        joined = "\n".join(errors)
        self.assertEqual(len(errors), 8)
        for expected in (
            missing,
            deleted,
            unicode_md,
            unicode_inline,
            unicode_ref,
            unicode_plain,
            f"{self.DOCS}/broken link.md",
            parens_missing,
        ):
            self.assertIn(expected, joined)

    def test_rejects_plaintext_and_encoded_path_traversal_independently(self):
        for label, snippet in (
            ("plaintext", f"- [escape]({self.DOCS}/../README.md)\n"),
            ("percent_encoded", f"- [escape]({self.DOCS}/%2e%2e/README.md)\n"),
            ("ref_encoded", f"- [escape][e]\n\n[e]: {self.DOCS}/%2e%2e/README.md\n"),
        ):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write(root / "README.md", "# readme\n")
                write(root / "AGENTS.md", snippet)
                errors = MODULE.check_agents_doc(root)
                self.assertEqual(len(errors), 1)
                self.assertIn("越界文档路径", errors[0])

    def test_deleting_referenced_doc_triggers_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / self.DOCS / "local-dev-db.md"
            write(target, "# DB\n")
            write(root / "AGENTS.md", f"- [DB]({self.DOCS}/local-dev-db.md)\n")
            self.assertEqual(MODULE.check_agents_doc(root), [])
            target.unlink()
            errors = MODULE.check_agents_doc(root)
        self.assertEqual(len(errors), 1)
        self.assertIn("local-dev-db.md", errors[0])

    def test_missing_agents_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors = MODULE.check_agents_doc(Path(tmp))
        self.assertEqual(len(errors), 1)
        self.assertIn("AGENTS.md", errors[0])

    def test_repository_agents_doc_passes_gate(self):
        self.assertEqual(MODULE.check_agents_doc(), [])

    def test_repo_hygiene_cli_runs_without_ruff_and_is_wired_into_changes_job(self):
        real_run = subprocess.run
        commands = []

        def spy_run(command, *args, **kwargs):
            commands.append(command)
            return real_run(command, *args, **kwargs)

        with patch.object(MODULE.subprocess, "run", side_effect=spy_run):
            self.assertEqual(MODULE.main(["--repo-hygiene-only"]), 0)
        self.assertFalse(any("ruff" in cmd for cmd in commands))
        workflow = (MODULE.ROOT / ".github/workflows/baseline.yml").read_text(encoding="utf-8")
        changes_section = workflow.split("frontend-static:", 1)[0]
        self.assertIn("scripts/static_checks.py --repo-hygiene-only", changes_section)
        self.assertIn('echo "MMOS_MIGRATION_BASE=HEAD^1" >> "$GITHUB_ENV"', changes_section)
        self.assertIn('echo "MMOS_MIGRATION_BASE=$BEFORE" >> "$GITHUB_ENV"', changes_section)

    def test_agents_doc_failure_fails_static_gate(self):
        missing = f"{self.DOCS}/missing.md"
        with (
            patch.object(
                MODULE.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as run,
            patch.object(MODULE, "check_service_boundaries", return_value=[]),
            patch.object(MODULE, "check_legacy_retirement_ratchet", return_value=([], [])),
            patch.object(MODULE, "check_competing_lockfiles", return_value=[]),
            patch.object(
                MODULE,
                "check_agents_doc",
                return_value=[f"AGENTS.md 引用了不存在的仓内文档：{missing}"],
            ),
        ):
            self.assertEqual(MODULE.main([]), 1)
        self.assertEqual(run.call_count, 6)
