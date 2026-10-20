"""CLI boundary: collect only, plan, validate; never execute a shard or a shell."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .planner import check_plan, make_plan, parse_collection, read_history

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
        description="Plan pytest file shards; never run backend tests."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="Save sanitized pytest --collect-only output")
    plan = commands.add_parser("plan", help="Build an immutable estimate-only plan")
    check = commands.add_parser(
        "check", help="Reject HEAD, collection or schema drift; print pytest args"
    )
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
