"""GitHub Actions helpers: changed-path scopes and backend JUnit timing summaries.

Pure functions only. The workflow runs git and pytest; nothing here executes tests or shells.
"""

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .planner import LEGACY_JUNIT_PREFIX, _case_node, _seconds

SCOPES = ("frontend", "backend", "e2e", "docker")
NIGHTLY_EVENTS = frozenset({"schedule", "workflow_dispatch"})
TIMINGS_SCHEMA_VERSION = 1
BACKEND_ROUNDS = ("non-transactional", "transactional")
SUMMARY_LIMIT = 20

# Markdown is documentation everywhere. Other files under docs/ or diagrams/ are documentation
# unless a rule below claims them, because some tests read data files kept beside design notes.
_MARKDOWN = re.compile(r"\.md$")
_DOC_TREES = re.compile(r"^(docs|diagrams)/")
_WORKFLOWS = r"^\.github/"
_SCRIPTS = r"^scripts/"
_JS_ROOT = r"^(package\.json|pnpm-lock\.yaml|pnpm-workspace\.yaml|\.node-version|\.npmrc)$"
_RULES = {
    "frontend": (
        r"^apps/web-admin/",
        r"^packages/",
        r"^contracts/",
        r"^patches/",
        # apps/web-admin/preview imports tests/e2e/fixtures and its Vitest suites run here.
        r"^tests/e2e/",
        # Read by apps/web-admin/preview/demoAccess.ts.
        r"^docs/permissions/[^/]+/catalog\.json$",
        _JS_ROOT,
        _SCRIPTS,
        _WORKFLOWS,
    ),
    "backend": (
        r"^apps/erp-server/",
        r"^contracts/",
        r"^packages/api-client/",
        r"^deploy/",
        r"^(pnpm-lock\.yaml|\.python-version)$",
        # Read by tests/test_position_cost_history_manifest.py.
        r"^docs/superpowers/specs/[^/]+\.csv$",
        _SCRIPTS,
        _WORKFLOWS,
    ),
    "e2e": (
        r"^apps/",
        r"^packages/",
        r"^contracts/",
        r"^tests/e2e/",
        r"^patches/",
        _JS_ROOT,
        r"^\.python-version$",
        _SCRIPTS,
        _WORKFLOWS,
    ),
    # Image builds only add Dockerfiles, compose, lockfiles and manifests to what other jobs
    # verify; application sources reach them through the same pnpm build:web and uv sync.
    "docker": (
        r"^deploy/",
        r"(^|/)Dockerfile[^/]*$",
        r"(^|/)\.dockerignore$",
        r"^patches/",
        _JS_ROOT,
        r"^\.python-version$",
        r"^(apps/web-admin|packages/[^/]+|tests/e2e)/package\.json$",
        r"^apps/erp-server/(pyproject\.toml|uv\.lock)$",
        _WORKFLOWS,
    ),
}
_COMPILED = {scope: tuple(re.compile(rule) for rule in rules) for scope, rules in _RULES.items()}


def _everything():
    return {"any": True, **dict.fromkeys(SCOPES, True)}


def path_scopes(path):
    """Scopes one changed path affects: () for documentation, None for an unrecognized path."""
    if _MARKDOWN.search(path):
        return ()
    matched = tuple(scope for scope in SCOPES if any(r.search(path) for r in _COMPILED[scope]))
    if matched or _DOC_TREES.match(path):
        return matched
    return None


def classify_changes(paths):
    """Map changed repository paths to CI scopes; an unrecognized path enables every scope."""
    scopes = dict.fromkeys(SCOPES, False)
    code = False
    for path in paths:
        matched = path_scopes(path)
        if matched is None:
            return _everything()
        if matched:
            code = True
            scopes.update(dict.fromkeys(matched, True))
    return {"any": code, **scopes}


def ci_scope_outputs(event, paths=None):
    """Pull requests are path-filtered; pushes skip only docs; scheduled/manual runs do everything.

    ``paths=None`` means the changed files are unknown (no usable base), which runs everything.
    """
    nightly = event in NIGHTLY_EVENTS
    if paths is None or nightly:
        scopes = _everything()
    else:
        scopes = classify_changes(paths)
        if event != "pull_request" and scopes["any"]:
            scopes = _everything()
    return {**scopes, "nightly": nightly}


def parse_changed_files(data):
    """Parse NUL-separated ``git diff --name-only -z`` output (no quoting of non-ASCII names)."""
    return [path for path in data.split("\0") if path]


def backend_test_files(backend):
    """Test modules a backend JUnit classname can name, relative to the pytest rootdir."""
    root = Path(backend)
    return {
        path.relative_to(root).as_posix()
        for top in ("tests", "src")
        for pattern in ("test_*.py", "*_test.py")
        for path in (root / top).rglob(pattern)
    }


def _suite_totals(root, problems):
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    totals = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
    wall = 0.0
    for suite in suites:
        for key in totals:
            value = int(suite.get(key, "0"))
            if value < 0:
                raise ValueError(f"Invalid JUnit {key} count")
            totals[key] += value
        if int(suite.get("tests", "0")) != len(suite.findall("testcase")):
            problems.add("test count mismatch")
        wall += _seconds(suite.get("time", "0"))
    totals["wall_seconds"] = wall
    totals["collection_errors"] = sum(
        error.get("message", "").lower().startswith(("collection failure", "collection error"))
        for error in root.iter("error")
    )
    if (
        totals["errors"]
        or totals["failures"]
        or root.find(".//error") is not None
        or root.find(".//failure") is not None
    ):
        problems.add("test errors or failures")
    return totals


def summarize_junit(report, files):
    """Totals, per-file seconds and the slowest tests from one pytest JUnit report."""
    try:
        root = ET.fromstring(Path(report).read_bytes())
    except ET.ParseError as exc:
        raise ValueError(f"Bad JUnit XML: {report}") from exc
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"Not a JUnit testsuite: {report}")
    problems = set()
    totals = _suite_totals(root, problems)
    # A file depends only on classname and file attributes; resolve each pair once.
    owners = {}
    per_file = defaultdict(float)
    unknown = set()
    cases = set()
    timed = []
    unmapped = 0.0
    for index, case in enumerate(root.iter("testcase")):
        if not case.get("name") or not case.get("time"):
            problems.add("missing test name or duration")
        seconds = _seconds(case.get("time", "0"))
        key = (case.get("classname", ""), case.get("file", ""))
        if key not in owners:
            if key[0].startswith(LEGACY_JUNIT_PREFIX):
                # Useful for diagnostics and offline planning, but the CI root has drifted.
                problems.add("legacy pytest root")
            probe = {"classname": key[0], "file": key[1], "name": "-"}
            owners[key] = _case_node(probe, files).split("::", 1)[0]
        cases.add((owners[key], key[0], case.get("name")))
        if owners[key] in files:
            per_file[owners[key]] += seconds
        else:
            unknown.add(key[1] or key[0] or case.get("name"))
            unmapped += seconds
        timed.append((seconds, index, case))
    if totals["skipped"] >= len(timed) or all(
        case.find("skipped") is not None for _, _, case in timed
    ):
        problems.add("no executed tests")
    if len(timed) != totals["tests"] or len(cases) != len(timed):
        problems.add("incomplete or duplicate tests")
    if unknown:
        problems.add("unmapped test files")
    if not any(round(value, 3) > 0 for value in per_file.values()):
        problems.add("no usable file weights")
    timed.sort(key=lambda row: (-row[0], row[1]))
    return {
        **totals,
        "case_seconds": sum(row[0] for row in timed),
        "mapped_seconds": sum(per_file.values()),
        "unmapped_seconds": unmapped,
        "unmapped_files": len(unknown),
        "cases": cases,
        "problems": sorted(problems),
        "files": dict(per_file),
        "slowest": [
            (seconds, _case_node(case, files) if case.get("name") else "(unnamed)")
            for seconds, _, case in timed[:SUMMARY_LIMIT]
        ],
    }


def timing_history_problems(rounds):
    """Only complete, disjoint pytest rounds can supply the next run's weights."""
    problems = [f"{name}: {p}" for name, item in rounds.items() for p in item["problems"]]
    if set(rounds) != set(BACKEND_ROUNDS):
        problems.append("both backend rounds are required")
    elif not rounds["non-transactional"]["cases"].isdisjoint(rounds["transactional"]["cases"]):
        problems.append("overlapping backend rounds")
    return problems


def timings_document(rounds):
    """Compact ``file -> seconds`` history per round, for a later scheduling or sharding step."""
    return {
        "schema_version": TIMINGS_SCHEMA_VERSION,
        "rounds": {
            name: {path: round(seconds, 3) for path, seconds in sorted(summary["files"].items())}
            for name, summary in rounds.items()
        },
    }


def _clock(seconds):
    total = round(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h{minutes:02d}m{secs:02d}s" if hours else f"{minutes}m{secs:02d}s"


def _cell(text):
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "'")


def _coverage(mapped, total, fmt):
    ratio = f"{mapped / total:.2%}" if total else "n/a"
    return f"{mapped:{fmt}}/{total:{fmt}} ({ratio})"


def _ranking(title, rows, label):
    lines = [
        f"<details><summary>{title}</summary>",
        "",
        f"| Seconds | {label} |",
        "| ---: | --- |",
    ]
    lines += [f"| {seconds:.1f} | `{_cell(name)}` |" for seconds, name in rows]
    return [*lines, "", "</details>", ""]


def render_timings_summary(names, rounds, problems):
    """Markdown for ``$GITHUB_STEP_SUMMARY``; ``names`` fixes the round order."""
    lines = [
        "## Backend test timings",
        "",
        "| Round | Tests | Failures | Errors | Skipped | Wall time | Sum of test times | "
        "Collection errors | Mapped files | Mapped seconds |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name in names:
        if name in rounds:
            item = rounds[name]
            mapped = len(item["files"])
            files = _coverage(mapped, mapped + item["unmapped_files"], "d")
            seconds = _coverage(item["mapped_seconds"], item["case_seconds"], ".3f")
            lines.append(
                f"| {name} | {item['tests']:,} | {item['failures']} | {item['errors']} | "
                f"{item['skipped']} | {_clock(item['wall_seconds'])} | "
                f"{_clock(item['case_seconds'])} | {item['collection_errors']} | "
                f"{files} | {seconds} |"
            )
        else:
            lines.append(f"| {name} | report unavailable | | | | | | | | |")
    lines += [
        "",
        "Per-test seconds are JUnit setup + call + teardown. The first test on each xdist "
        "worker also includes that worker's database setup.",
        "",
    ]
    for problem in problems:
        lines += [f"> **Timing report problem:** {_cell(problem)}", ""]
    for name in names:
        if name not in rounds:
            continue
        item = rounds[name]
        files = sorted(((s, p) for p, s in item["files"].items()), key=lambda r: (-r[0], r[1]))
        lines += _ranking(f"{name}: {SUMMARY_LIMIT} slowest files", files[:SUMMARY_LIMIT], "File")
        lines += _ranking(f"{name}: {SUMMARY_LIMIT} slowest tests", item["slowest"], "Test")
        if item["unmapped_seconds"]:
            lines += [
                f"{_clock(item['unmapped_seconds'])} of test time could not be mapped to a file.",
                "",
            ]
    return "\n".join(lines)
