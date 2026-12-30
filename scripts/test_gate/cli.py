"""CLI boundary: shard planning plus CI scope and timing helpers; never runs tests or a shell."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .ci import (
    SCOPES,
    backend_test_files,
    ci_scope_outputs,
    parse_changed_files,
    path_scopes,
    render_timings_summary,
    summarize_junit,
    timing_history_problems,
    timings_document,
)
from .planner import check_plan, make_plan, parse_collection, read_history

ROUND_NAME = re.compile(r"[a-z0-9-]+")
CHANGE_LOG_LIMIT = 200

COLLECT_ARGS = [
    "-m",
    "pytest",
    "-o",
    "addopts=",
    "--collect-only",
    "-q",
    "--color=no",
    "-p",
    "no:warnings",
    "-p",
    "pytest_django.plugin",
]


def _git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode:
        raise ValueError("Git inspection failed; use a checked-out repository")
    return result.stdout.strip()


def _head(repo):
    head = _git(repo, "rev-parse", "HEAD")
    if _git(repo, "status", "--porcelain", "--untracked-files=all", "--", "apps/erp-server"):
        raise ValueError("Backend has uncommitted changes; commit or isolate before planning")
    return head


def _collect(repo, interpreter):
    # Collection imports tests, but runs no fixtures. Block accidental inherited service access.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("FEISHU_", "POSTGRES_", "PYTEST_", "TOS_"))
    }
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "erp_server.settings.test",
            "TOS_ENABLED": "false",
            "POSTGRES_DB": "test_gate_collection_only",
            "POSTGRES_USER": "collection_only",
            "POSTGRES_PASSWORD": "unused",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "9",
            "REDIS_URL": "redis://127.0.0.1:9/0",
            "CELERY_BROKER_URL": "redis://127.0.0.1:9/1",
            "CELERY_RESULT_BACKEND": "redis://127.0.0.1:9/2",
            "PYTEST_ADDOPTS": "",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    result = subprocess.run(
        [str(interpreter), *COLLECT_ARGS],
        cwd=repo / "apps" / "erp-server",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode:
        # Do not echo arbitrary import output that might contain application secrets.
        raise ValueError(
            f"pytest collection failed (exit {result.returncode}); no plan written. "
            "Inspect collection in a sanitized environment"
        )
    nodes = parse_collection(result.stdout)
    return nodes, result.stdout


def _collection(args, repo):
    if args.collection:
        return parse_collection(args.collection.read_text(encoding="utf-8-sig")), "offline snapshot"
    nodes, _ = _collect(repo, args.python)
    return nodes, "live collect-only"


def _write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(value)


def _tolerate_unencodable_output():
    # Paths and test ids may hold characters the console encoding lacks; never abort on them.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def _describe_scopes(path):
    scopes = path_scopes(path)
    if scopes is None:
        return "unrecognized, runs every scope"
    return ", ".join(scopes) or "documentation"


def _ci_scopes(args):
    paths = None
    if args.changed_files is None:
        print("test-gate: no changed-file list; every scope runs", file=sys.stderr)
    else:
        try:
            paths = parse_changed_files(args.changed_files.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            print(f"test-gate: changed files unreadable ({exc}); every scope runs", file=sys.stderr)
    if paths is not None:
        print(f"test-gate: {len(paths)} changed path(s)", file=sys.stderr)
        for path in paths[:CHANGE_LOG_LIMIT]:
            print(f"  {path}: {_describe_scopes(path)}", file=sys.stderr)
        if len(paths) > CHANGE_LOG_LIMIT:
            print(f"  ... and {len(paths) - CHANGE_LOG_LIMIT} more", file=sys.stderr)
    outputs = ci_scope_outputs(args.event, paths)
    for key in ("any", *SCOPES, "nightly"):
        print(f"{key}={'true' if outputs[key] else 'false'}")
    return 0


def _round_reports(values):
    reports = {}
    for value in values:
        name, separator, path = value.partition("=")
        if not separator or not path or not ROUND_NAME.fullmatch(name):
            raise ValueError(f"--report needs NAME=PATH with NAME in [a-z0-9-]+: {value!r}")
        if name in reports:
            raise ValueError(f"Duplicate --report name: {name}")
        reports[name] = Path(path)
    return reports


def _ci_timings(args, backend):
    reports = _round_reports(args.report)
    files = backend_test_files(backend)
    if not files:
        raise ValueError(f"No backend test modules under {backend}")
    rounds, problems = {}, []
    for name, path in reports.items():
        try:
            rounds[name] = summarize_junit(path, files)
        except (OSError, ValueError, TypeError) as exc:
            problems.append(f"{name}: {exc}")
    problems.extend(timing_history_problems(rounds))
    markdown = render_timings_summary(list(reports), rounds, problems) + "\n"
    if args.summary_output:
        with args.summary_output.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(markdown)
    else:
        sys.stdout.write(markdown)
    if args.json_output:
        if problems:
            # A partial history would make missing rounds look fast to a later scheduler.
            print("test-gate: timing history not written: " + "; ".join(problems), file=sys.stderr)
            if args.github_output:
                print("::warning::Untrusted backend timings. See the test timing summary.")
        else:
            document = json.dumps(
                timings_document(rounds), ensure_ascii=True, sort_keys=True, separators=(",", ":")
            )
            _write_new(args.json_output, document + "\n")
            if args.github_output:
                with args.github_output.open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write("trusted=true\n")
    return 0


def _summary(plan, source):
    return {
        "head": plan["head"],
        "collection_source": source,
        "coverage": plan["coverage"],
        "missing_nodeids": plan["missing_nodeids"],
        "fallback_seconds_per_test": plan["fallback_seconds_per_test"],
        "unknown_history": plan["unknown_history"],
        "comparison": plan["comparison"],
        "shards": [
            {"index": index, "estimated_seconds": group["seconds"], "pytest_args": group["files"]}
            for index, group in enumerate(plan["shards"], 1)
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Plan pytest file shards and summarize CI runs; never run backend tests."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="Save sanitized pytest --collect-only output")
    plan = commands.add_parser("plan", help="Build an immutable estimate-only plan")
    check = commands.add_parser(
        "check", help="Reject HEAD, collection or schema drift; print pytest args"
    )
    scopes = commands.add_parser(
        "ci-scopes", help="Print GitHub Actions job scopes for an event and its changed paths"
    )
    scopes.add_argument("--event", required=True, help="github.event_name of the run")
    scopes.add_argument(
        "--changed-files",
        type=Path,
        help="NUL-separated git diff --name-only -z output; omitting runs every scope",
    )
    timings = commands.add_parser(
        "ci-timings", help="Summarize backend JUnit timings for the step summary and history"
    )
    timings.add_argument(
        "--report",
        action="append",
        required=True,
        help="NAME=PATH of one round's JUnit report; repeat in summary order",
    )
    timings.add_argument("--backend", type=Path, help="pytest rootdir; default: apps/erp-server")
    timings.add_argument("--json-output", type=Path, help="New file -> seconds history JSON")
    timings.add_argument(
        "--github-output", type=Path, help="Signal a successful history write to GitHub Actions"
    )
    timings.add_argument("--summary-output", type=Path, help="Markdown file to append to")
    default_repo = Path(__file__).resolve().parents[2]
    default_python = (
        default_repo
        / "apps"
        / "erp-server"
        / ".venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    for command in (collect, plan, check):
        command.add_argument("--repo", type=Path, default=default_repo, help="Repository root")
        command.add_argument(
            "--python",
            type=Path,
            default=default_python,
            help="Backend virtualenv interpreter, used only for collection",
        )
    for command in (plan, check):
        command.add_argument(
            "--collection",
            type=Path,
            help="Replay controlled collection output; omitting collects live",
        )
    collect.add_argument("--output", type=Path, required=True, help="New collection output file")
    plan.add_argument(
        "--output", type=Path, required=True, help="New plan JSON; existing files rejected"
    )
    plan.add_argument(
        "--junit",
        type=Path,
        action="append",
        default=[],
        help="Explicit final disjoint report; repeat this flag; no glob expansion",
    )
    plan.add_argument(
        "--shards", type=int, default=4, help="File groups (1..collected files); default: 4"
    )
    plan.add_argument(
        "--concurrency",
        type=int,
        default=2,
        help="Simulated concurrent workers (1..shards); default: 2",
    )
    check.add_argument("plan", type=Path, help="Plan JSON to validate")
    args = parser.parse_args(argv)
    try:
        if args.command == "ci-scopes":
            _tolerate_unencodable_output()
            return _ci_scopes(args)
        if args.command == "ci-timings":
            _tolerate_unencodable_output()
            return _ci_timings(args, args.backend or default_repo / "apps" / "erp-server")
        repo = args.repo.resolve()
        head = _head(repo)
        if args.command == "collect":
            nodes, output = _collect(repo, args.python)
            if _head(repo) != head:
                raise ValueError("HEAD changed during collection")
            _write_new(args.output, output)
            print(
                json.dumps(
                    {
                        "head": head,
                        "tests": len(nodes),
                        "files": len({node.split("::", 1)[0] for node in nodes}),
                        "collection_source": "live collect-only",
                    }
                )
            )
            return 0
        nodes, source = _collection(args, repo)
        if _head(repo) != head:
            raise ValueError("HEAD changed during collection")
        if args.command == "plan":
            result = make_plan(
                head, nodes, read_history(args.junit, nodes), args.shards, args.concurrency
            )
            check_plan(result, head, nodes)
            _write_new(args.output, json.dumps(result, ensure_ascii=True, indent=2) + "\n")
        else:
            result = json.loads(args.plan.read_text(encoding="utf-8-sig"))
            check_plan(result, head, nodes)
        print(json.dumps(_summary(result, source), ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"test-gate: {exc}", file=sys.stderr)
        return 2
