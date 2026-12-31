"""Shared read-only Python lint/format/boundary gate for local development and CI."""

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LEGACY_BASELINE = "scripts/legacy_retirement_baseline.json"
AGENTS_FILE = "AGENTS.md"
AGENTS_MAX_BYTES = 16384
ALLOWED_LOCKFILE_PATHS = frozenset({"pnpm-lock.yaml", "apps/erp-server/uv.lock"})
KNOWN_LOCKFILE_NAMES = frozenset(
    {
        "pnpm-lock.yaml",
        "uv.lock",
        "package-lock.json",
        "yarn.lock",
        "npm-shrinkwrap.json",
        "bun.lock",
        "bun.lockb",
        "poetry.lock",
        "Pipfile.lock",
        "pdm.lock",
    }
)
LOCKFILE_SCAN_IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
    }
)
SCHEME_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
MD_REF_DEF_RE = re.compile(r"(?m)^[ ]{0,3}\[([^\]\r\n]+)\]:[ \t]*(?:<([^>\r\n]+)>|([^\s\r\n]+))")
MD_REF_USE_RE = re.compile(r"\[([^\]\r\n]+)\]\[([^\]\r\n]*)\]")
INLINE_CODE_RE = re.compile(r"`([^`\r\n]+)`")
BARE_URL_RE = re.compile(r"https?://[^\s<>\"'`\u3000-\u303f\uff00-\uffef]+")
AGENTS_DOCS_LINK_RE = re.compile(
    r"(?<![\w:/\\.-])(?:\./)?(docs/[^\s`\"'<>()\[\]*,;，。；：、（）【】《》]+\.md)(?![\w-]|\.\w)"
)
DJANGO_PERMISSION_CALLS = frozenset(
    {
        "has_perm",
        "has_perms",
        "get_all_permissions",
        "get_group_permissions",
        "get_user_permissions",
    }
)
LEGACY_COUNTS = (
    "business_permissions_enabled_calls",
    "django_permission_api_calls",
    "frontend_permissions_mode_references",
)


def check_service_boundaries(root: Path | None = None) -> list[str]:
    """Scan runtime Django modules for cross-module internal imports or model writes."""
    base = root or ROOT
    scanner_path = base / "apps/erp-server/tests/architecture/boundary_scan.py"
    spec = importlib.util.spec_from_file_location("mmos_boundary_scan", scanner_path)
    if spec is None or spec.loader is None:
        return [f"Missing service-boundary scanner: {scanner_path}"]
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    modules_root = base / "apps/erp-server/src/modules"
    found: list[str] = []
    for file in sorted(modules_root.rglob("*.py")):
        rel = file.relative_to(modules_root)
        if "migrations" in rel.parts or "tests" in rel.parts:
            continue
        found.extend(
            f"{rel.as_posix()}:{message}"
            for message in module.violations(
                file.read_text(encoding="utf-8"),
                module=rel.parts[0],
                filename=file.name,
                package="modules." + ".".join(rel.parts[:-1]),
            )
        )
    return found


def _runtime_module_files(base: Path):
    modules_root = base / "apps/erp-server/src/modules"
    for file in sorted(modules_root.rglob("*.py")):
        rel = file.relative_to(modules_root)
        if "migrations" in rel.parts or "tests" in rel.parts:
            continue
        yield file


def legacy_retirement_counts(root: Path | None = None) -> dict[str, int]:
    """Count LEGACY permission-mode residue that may only shrink during retirement.

    Backend counts use the AST, so comments and strings never count. Frontend counts
    are plain references in production sources (tests and src/test fixtures excluded).
    """
    base = root or ROOT
    counts = dict.fromkeys(LEGACY_COUNTS, 0)
    for file in _runtime_module_files(base):
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "business_permissions_enabled":
                counts["business_permissions_enabled_calls"] += 1
            elif isinstance(func, ast.Attribute):
                if func.attr == "business_permissions_enabled":
                    counts["business_permissions_enabled_calls"] += 1
                elif func.attr in DJANGO_PERMISSION_CALLS:
                    counts["django_permission_api_calls"] += 1
    frontend = base / "apps/web-admin/src"
    for file in sorted(frontend.rglob("*")):
        if not file.is_file() or file.suffix not in {".ts", ".tsx"}:
            continue
        if file.relative_to(frontend).parts[0] == "test" or ".test." in file.name:
            continue
        counts["frontend_permissions_mode_references"] += file.read_text(encoding="utf-8").count(
            "permissions_mode"
        )
    return counts


def check_legacy_retirement_ratchet(root: Path | None = None) -> tuple[list[str], list[str]]:
    """Fail when LEGACY residue grows; report (not fail) when the baseline can be lowered."""
    base = root or ROOT
    try:
        baseline = json.loads((base / LEGACY_BASELINE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [f"Missing or invalid LEGACY retirement baseline: {LEGACY_BASELINE}"], []
    counts = legacy_retirement_counts(base)
    errors, notes = [], []
    for key in LEGACY_COUNTS:
        limit = baseline.get(key) if isinstance(baseline, dict) else None
        value = counts[key]
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            errors.append(f"{LEGACY_BASELINE}: {key} 缺少非负整数基线")
        elif value > limit:
            errors.append(
                f"LEGACY 退役计数上升：{key} = {value}，基线 {limit}。"
                "新代码请直接使用 GRANULAR 判断，不要新增模式分支或 Django 权限判断。"
            )
        elif value < limit:
            notes.append(f"{key} = {value}，低于基线 {limit}，可在 {LEGACY_BASELINE} 中下调")
    return errors, notes


def _is_lockfile_name(filename: str) -> bool:
    return filename in KNOWN_LOCKFILE_NAMES or filename.endswith(".lock")


def check_competing_lockfiles(root: Path | None = None) -> list[str]:
    """Fail when unexpected lockfiles appear in the tree or git index, or scanning fails."""
    base = root or ROOT
    errors: list[str] = []
    seen_bad: set[str] = set()

    def record_if_disallowed(rel: str) -> None:
        if rel not in ALLOWED_LOCKFILE_PATHS and rel not in seen_bad:
            seen_bad.add(rel)
            errors.append(
                f"禁止提交竞争或非白名单锁文件：{rel}"
                "（本仓仅允许 pnpm-lock.yaml 与 apps/erp-server/uv.lock）"
            )

    def on_walk_error(exc: OSError) -> None:
        target = exc.filename or str(base)
        errors.append(f"锁文件扫描失败（fail-closed）：无法读取 {target}（{exc.strerror or exc}）")

    for dirpath, dirnames, filenames in os.walk(base, onerror=on_walk_error):
        dirnames[:] = sorted(d for d in dirnames if d not in LOCKFILE_SCAN_IGNORED_DIRS)
        for filename in sorted(filenames):
            if _is_lockfile_name(filename):
                rel = (Path(dirpath) / filename).relative_to(base).as_posix()
                record_if_disallowed(rel)

    if (base / ".git").exists():
        try:
            listed = subprocess.run(
                ["git", "-C", str(base), "ls-files", "-z"],
                capture_output=True,
                check=False,
            )
        except OSError as exc:
            errors.append(f"锁文件扫描失败（fail-closed）：无法执行 git ls-files（{exc}）")
        else:
            if listed.returncode != 0:
                detail = listed.stderr.decode("utf-8", errors="replace").strip()
                errors.append(
                    f"锁文件扫描失败（fail-closed）：git ls-files 返回 {listed.returncode} {detail}"
                )
            else:
                for rel in sorted(
                    item for item in listed.stdout.decode("utf-8").split("\0") if item
                ):
                    if _is_lockfile_name(Path(rel).name):
                        record_if_disallowed(rel)

    return errors


def _mask_span(chars: list[str], start: int, end: int) -> None:
    for offset in range(start, end):
        if chars[offset] not in "\r\n":
            chars[offset] = " "


def _normalize_repo_doc_ref(raw_target: str) -> str | None:
    target = raw_target.strip()
    if not target or target.startswith("//") or SCHEME_PREFIX_RE.match(target):
        return None
    path_part = target.split("#", 1)[0].split("?", 1)[0]
    decoded = unquote(path_part)
    while decoded.startswith("./"):
        decoded = decoded[2:]
    if decoded.startswith("docs/") and decoded.endswith(".md"):
        return decoded
    return None


def _find_link_label_start(text: str, close_bracket: int) -> int | None:
    depth = 0
    pos = close_bracket - 1
    while pos >= 0:
        ch = text[pos]
        if ch in "\r\n":
            return None
        if ch == "]":
            depth += 1
        elif ch == "[":
            if depth == 0:
                return pos
            depth -= 1
        pos -= 1
    return None


def _scan_markdown_links(text: str) -> tuple[list[str], str]:
    """Extract raw Markdown link destinations and mask links (including labels) from text."""
    targets: list[str] = []
    masked = list(text)
    pos = 0
    length = len(text)
    while True:
        idx = text.find("](", pos)
        if idx == -1:
            break
        cur = idx + 2
        while cur < length and text[cur] in " \t":
            cur += 1
        if cur >= length:
            break
        dest_start = cur
        if text[cur] == "<":
            end_angle = text.find(">", cur + 1)
            newline = text.find("\n", cur + 1)
            if end_angle == -1 or (newline != -1 and newline < end_angle):
                pos = idx + 2
                continue
            raw_target = text[cur + 1 : end_angle].strip()
            close_paren = text.find(")", end_angle + 1)
            span_end = close_paren + 1 if close_paren != -1 else end_angle + 1
        else:
            depth = 0
            dest_end = cur
            while dest_end < length:
                ch = text[dest_end]
                if ch in "\r\n":
                    break
                if ch == "\\" and dest_end + 1 < length:
                    dest_end += 2
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    if depth == 0:
                        break
                    depth -= 1
                elif ch in " \t" and depth == 0:
                    break
                dest_end += 1
            raw_target = text[dest_start:dest_end].strip()
            span_end = dest_end
            while span_end < length and text[span_end] not in ")\r\n":
                span_end += 1
            if span_end < length and text[span_end] == ")":
                span_end += 1
        targets.append(raw_target)
        label_start = _find_link_label_start(text, idx)
        mask_start = label_start if label_start is not None else idx + 2
        _mask_span(masked, mask_start, span_end)
        pos = max(span_end, idx + 2)
    return targets, "".join(masked)


def _extract_agents_docs_refs(text: str) -> list[str]:
    """Extract in-repo docs/*.md references from Markdown links, ref-defs, code, and plain text."""
    refs: list[str] = []
    masked = list(text)
    ref_defs: dict[str, str] = {}
    for match in MD_REF_DEF_RE.finditer(text):
        label = match.group(1).strip().lower()
        raw_target = (match.group(2) or match.group(3) or "").strip()
        ref_defs[label] = raw_target
        normalized = _normalize_repo_doc_ref(raw_target)
        if normalized is not None:
            refs.append(normalized)
        _mask_span(masked, match.start(), match.end())

    md_targets, after_inline = _scan_markdown_links("".join(masked))
    for raw_target in md_targets:
        normalized = _normalize_repo_doc_ref(raw_target)
        if normalized is not None:
            refs.append(normalized)

    masked_after_inline = list(after_inline)
    for match in MD_REF_USE_RE.finditer(after_inline):
        ref_key = (match.group(2) or match.group(1)).strip().lower()
        if ref_key in ref_defs:
            _mask_span(masked_after_inline, match.start(), match.end())

    remaining = BARE_URL_RE.sub(
        lambda match: " " * len(match.group(0)), "".join(masked_after_inline)
    )
    masked_after_code = list(remaining)
    for match in INLINE_CODE_RE.finditer(remaining):
        snippet = match.group(1).strip()
        if not any(ch in snippet for ch in "*<>"):
            normalized = _normalize_repo_doc_ref(snippet)
            if normalized is not None:
                refs.append(normalized)
                _mask_span(masked_after_code, match.start(), match.end())

    for match in AGENTS_DOCS_LINK_RE.findall("".join(masked_after_code)):
        normalized = _normalize_repo_doc_ref(match)
        if normalized is not None:
            refs.append(normalized)
    return list(dict.fromkeys(refs))


def check_agents_doc(root: Path | None = None) -> list[str]:
    """Enforce root AGENTS.md <=16384 B and validate single-line in-repo docs/*.md pointers."""
    base = root or ROOT
    agents_path = base / AGENTS_FILE
    if not agents_path.is_file():
        return [f"缺少根目录规则文件：{AGENTS_FILE}"]
    raw = agents_path.read_bytes()
    errors: list[str] = []
    if len(raw) > AGENTS_MAX_BYTES:
        errors.append(
            f"{AGENTS_FILE} 体积超限：{len(raw)} B > {AGENTS_MAX_BYTES} B（16 KB 硬红线）"
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        errors.append(f"{AGENTS_FILE} 不是有效的 UTF-8 文本")
        return errors
    docs_root = (base / "docs").resolve()
    for ref in _extract_agents_docs_refs(text):
        rel_path = Path(ref)
        if ".." in rel_path.parts or "\\" in ref or rel_path.is_absolute():
            errors.append(f"{AGENTS_FILE} 引用了越界文档路径：{ref}")
            continue
        target = (base / rel_path).resolve()
        if not target.is_relative_to(docs_root) or not target.is_file():
            errors.append(f"{AGENTS_FILE} 引用了不存在的仓内文档：{ref}")
    return errors


def check_migration_history(root: Path | None = None, baseline: str | None = None) -> list[str]:
    """Check both staged and final content against a fixed Git tree, including renamed files."""
    base = root or ROOT
    ref = baseline if baseline is not None else os.environ.get("MMOS_MIGRATION_BASE", "HEAD")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_/^~-]*(?:\.[A-Za-z0-9_/-]+)*", ref):
        return [f"无效的迁移对照版本：{ref!r}"]
    changed = set()
    for options in (["--cached"], []):
        result = subprocess.run(
            [
                "git",
                "diff",
                *options,
                "--no-renames",
                # Unlike --name-only, --numstat compares content with the whitespace flag.
                "--numstat",
                "--ignore-cr-at-eol",
                "-z",
                "--diff-filter=MDTU",
                ref,
                "--",
                ":(glob)apps/erp-server/src/modules/*/migrations/**/*.py",
            ],
            cwd=base,
            capture_output=True,
            check=False,
        )
        if result.returncode:
            return [f"无法比对迁移历史，请确认 Git 对照版本 {ref} 可用"]
        for entry in result.stdout.decode("utf-8").split("\0"):
            if entry:
                # Keep 0/0 entries too, e.g. deletion of an empty __init__.py.
                changed.add(entry.split("\t", 2)[2])
    return [
        f"禁止修改、删除或改名已有迁移（{ref}）：{name}。请新增迁移。" for name in sorted(changed)
    ]


# Capture blockquote markers and list indentation separately from the fence itself.
FENCE_OPEN = re.compile(
    r"^((?:[ \t]*>)*)([ \t]*(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)?)(`{3,}|~{3,})(.*)$"
)


def _markdown_prose(file: Path, root: Path, errors: list[str] | None = None) -> str:
    """Exclude fenced text from headings and links. Check examples only in standards."""
    lines = file.read_text(encoding="utf-8").splitlines()
    prose = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        opening = FENCE_OPEN.match(line)
        if not opening:
            prose.append(line)
            continue
        first = i
        quote, indent, fence, info = opening.groups()
        # The space after ">" is optional, even when the opening marker had none.
        width = max(len(indent), 1 if quote else 0)
        prefix = re.compile(rf"^(?:[ \t]*>){{{quote.count('>')}}}[ \t]{{0,{width}}}")
        closing = re.compile(rf" {{0,3}}{fence[0]}{{{len(fence)},}}[ \t]*")
        code = []
        closed = False
        while i < len(lines):
            match = prefix.match(lines[i])
            if not match:
                break  # Revisit the first line outside the quote as Markdown.
            body = lines[i][match.end() :]
            i += 1
            if closing.fullmatch(body):
                closed = True
                break
            code.append(body)
        if not closed:
            if errors is not None:
                errors.append(f"{file.relative_to(root).as_posix()}:{first}: 示例代码块未关闭")
            continue
        fields = info.split(maxsplit=1)
        if errors is not None and fields and fields[0].lower() in {"py", "python"}:
            rel = file.relative_to(root).as_posix()
            try:
                compile("\n".join(code), rel, "exec")
            except SyntaxError as exc:
                errors.append(f"{rel}:{first + (exc.lineno or 0)}: {exc.msg}")
    return "\n".join(prose)


def _heading_ids(markdown: str) -> set[str]:
    ids = set()
    for title in re.findall(r"^ {0,3}#{1,6}[ \t]+(.+)$", markdown, re.MULTILINE):
        slug = re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")
        candidate = slug
        suffix = 1
        while candidate in ids:
            candidate = f"{slug}-{suffix}"
            suffix += 1
        ids.add(candidate)
    return ids


def check_standards(root: Path | None = None) -> list[str]:
    """Validate the local Markdown conventions used in standards without running embedded code."""
    base = (root or ROOT).resolve()
    folder = base / "docs" / "standards"
    if not (folder / "README.md").is_file():
        return ["缺少开发规范索引 docs/standards/README.md"]
    errors = []
    prose = {}
    for file in sorted(folder.rglob("*.md")):
        rel = file.relative_to(base).as_posix()
        if not file.resolve().is_relative_to(folder):
            errors.append(f"规范文件越界：{rel}")
            continue
        prose[file] = _markdown_prose(file, base, errors)

    # Inline code contributes visible text to headings, but its contents are not links.
    headings = {file: _heading_ids(text) for file, text in prose.items()}
    for file, text in prose.items():
        text = INLINE_CODE_RE.sub("", text)
        targets, _ = _scan_markdown_links(text)
        targets.extend(match[2] or match[3] for match in MD_REF_DEF_RE.finditer(text))
        for url in targets:
            if url.startswith(("https://", "http://", "mailto:")):
                continue
            path, _, anchor = url.partition("#")
            target = (file.parent / unquote(path.split("?")[0])).resolve() if path else file
            label = f"{file.relative_to(base).as_posix()} → {url}"
            if not target.is_relative_to(base) or not target.is_file():
                errors.append(f"规范链接越界或不存在：{label}")
            elif anchor and target.suffix == ".md":
                if target not in headings:
                    headings[target] = _heading_ids(_markdown_prose(target, base))
                if unquote(anchor) not in headings[target]:
                    errors.append(f"规范章节不存在：{label}")
            elif target.suffix == ".svg":
                try:
                    if ET.parse(target).getroot().tag != "{http://www.w3.org/2000/svg}svg":
                        errors.append(f"非 SVG 图例：{label}")
                except ET.ParseError as exc:
                    errors.append(f"图例解析失败：{label} ({exc})")
    return errors


def check_repo_hygiene(root: Path | None = None) -> int:
    """Run dependency-free repository checks for CI and local development."""
    print("Competing lockfile check: repo", flush=True)
    lockfile_errors = check_competing_lockfiles(root)
    if lockfile_errors:
        for error in lockfile_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    print(f"AGENTS.md size and docs pointer check: {AGENTS_FILE}", flush=True)
    agents_errors = check_agents_doc(root)
    if agents_errors:
        for error in agents_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    print("Standards links, figures and Python snippets", flush=True)
    errors = check_standards(root)
    for ref in dict.fromkeys(("HEAD", os.environ.get("MMOS_MIGRATION_BASE", "HEAD"))):
        print("Migration baseline:", ref, flush=True)
        errors.extend(check_migration_history(root, ref))
    if errors:
        for error in errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    return 0


def main(argv: list[str] | None = None):
    args = list(argv or ())
    if args == ["--repo-hygiene-only"]:
        return check_repo_hygiene()
    if args:
        print(f"Unknown arguments: {' '.join(args)}", file=sys.stderr, flush=True)
        return 2
    backend = ROOT / "apps/erp-server"
    scopes = [
        (backend, ["."]),
        (
            ROOT,
            [
                "scripts/static_checks.py",
                "scripts/test-gate.py",
                "scripts/test-backend.py",
                "scripts/test_gate",
                "scripts/tests",
                "deploy/project-jobs",
            ],
        ),
        (ROOT, ["tests/e2e"]),
    ]
    for cwd, paths in scopes:
        # Preserve backend-relative src/ignore resolution, including historical migrations.
        config = ["--config", str(backend / "pyproject.toml")]
        for action in (["check"], ["format", "--check"]):
            command = [sys.executable, "-m", "ruff", *action, *config, *paths]
            print(f"Ruff {' '.join(action)}: {', '.join(paths)}", flush=True)
            result = subprocess.run(command, cwd=cwd, check=False)
            if result.returncode:
                return result.returncode
    print("Service boundary AST check: apps/erp-server/src/modules", flush=True)
    boundary_errors = check_service_boundaries()
    if boundary_errors:
        for error in boundary_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    print("LEGACY retirement ratchet: " + LEGACY_BASELINE, flush=True)
    ratchet_errors, ratchet_notes = check_legacy_retirement_ratchet()
    for note in ratchet_notes:
        print(note, flush=True)
    if ratchet_errors:
        for error in ratchet_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    return check_repo_hygiene()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
