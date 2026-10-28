"""Opt-in isolated executor. The original test-gate CLI remains planning-only."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from hashlib import sha256
from pathlib import Path

from .backend import (
    ConfigurationError,
    check_sdk_import,
    parallel_groups,
    shard_environment,
    validate_results,
)
from .cli import _collect, _git, _head
from .planner import check_plan, make_plan, read_history


def docker(*args):
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, encoding="utf-8", timeout=60, check=False
    )
    if result.returncode:
        raise RuntimeError(f"Docker {args[0]} failed; check Docker availability and local images")
    return result.stdout.strip()


def ensure_local_docker():
    # Docker gives DOCKER_CONTEXT precedence over DOCKER_HOST.
    context = os.environ.get("DOCKER_CONTEXT")
    host = (None if context else os.environ.get("DOCKER_HOST")) or docker(
        "context",
        "inspect",
        *([context] if context else []),
        "--format",
        "{{.Endpoints.docker.Host}}",
    )
    if not host.startswith(("unix://", "npipe://")):
        raise ValueError("Use a local Docker engine; remote contexts are not supported")


class OwnedServices:
    """Only ephemeral, loopback-bound containers owned by this invocation are removed."""

    def __init__(self, run_id):
        self.run_id = run_id
        self.password = secrets.token_hex(24)
        self.containers = []

    def start(self):
        for image, port, options in (
            (
                "postgres:18-alpine",
                5432,
                [
                    "-e",
                    "POSTGRES_USER=mmos_gate",
                    "-e",
                    f"POSTGRES_PASSWORD={self.password}",
                    "-e",
                    "POSTGRES_DB=mmos_gate",
                ],
            ),
            ("redis:8-alpine", 6379, []),
        ):
            cid = docker(
                "run",
                "--pull=never",
                "-d",
                "--rm",
                "--label",
                f"mmos.test-gate={self.run_id}",
                "-p",
                f"127.0.0.1::{port}",
                *options,
                image,
            )
            if not re.fullmatch(r"[0-9a-f]{64}", cid):
                raise RuntimeError("Docker did not return a full container ID")
            self.containers.append(cid)
        ports = []
        for cid, port in zip(self.containers, (5432, 6379), strict=True):
            binding = docker("port", cid, str(port))
            match = re.fullmatch(r"127\.0\.0\.1:(\d+)", binding)
            if not match:
                raise RuntimeError("Test service is not bound exclusively to loopback")
            ports.append(int(match[1]))
        return ports

    def prepare_database(self, name):
        # Bounded startup readiness, no unbounded Celery reconnect loop.
        deadline = time.monotonic() + 30
        while True:
            try:
                docker(
                    "exec",
                    self.containers[0],
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "mmos_gate",
                    "-d",
                    "mmos_gate",
                )
                break
            except RuntimeError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)
        docker("exec", self.containers[0], "createdb", "-U", "mmos_gate", name)

    def close(self):
        ok = True
        for cid in reversed(self.containers):
            try:
                label = docker(
                    "inspect", "--format", '{{index .Config.Labels "mmos.test-gate"}}', cid
                )
                if label != self.run_id:
                    ok = False
                    continue
                docker("rm", "-f", "-v", cid)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                ok = False
        return ok


def select_nodes(nodes, files):
    if not files:
        return nodes
    available = {node.split("::", 1)[0] for node in nodes}
    if len(files) != len(set(files)) or not set(files).issubset(available):
        raise ValueError("Select exact collected file paths, without duplicates or pytest options")
    return [node for node in nodes if node.split("::", 1)[0] in files]


def pytest_command(interpreter, files, report):
    return [
        str(interpreter),
        "-m",
        "pytest",
        "-p",
        "pytest_django.plugin",
        "-p",
        "pytest_mock",
        "-p",
        "test_gate.timings",
        "--create-db",
        "--durations=30",
        "--durations-min=1",
        "--tb=short",
        "-ra",
        f"--junitxml={report}",
        *files,
    ]


def run(args):
    started = time.monotonic()
    check_sdk_import()
    repo = Path(__file__).resolve().parents[2]
    interpreter = Path(sys.executable)
    head = _head(repo)
    tool_paths = sorted((repo / "scripts/test_gate").glob("*.py")) + [
        repo / "scripts/test-backend.py"
    ]
    tool_hash = sha256(b"".join(path.read_bytes() for path in tool_paths)).hexdigest()
    all_nodes, _ = _collect(repo, interpreter)
    nodes = select_nodes(all_nodes, args.file)
    count = min(args.jobs, len({node.split("::", 1)[0] for node in nodes}))
    plan = make_plan(head, nodes, read_history(args.junit_history, nodes), count, count)
    groups = check_plan(plan, _head(repo), nodes)
    ensure_local_docker()
    run_id = uuid.uuid4().hex[:12]
    output = repo / "scratch" / "test-results" / f"backend-{run_id}"
    output.mkdir(parents=True, exist_ok=False)
    (output / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    services = OwnedServices(run_id)
    summary = {
        "head": head,
        "tool_sha256": tool_hash,
        "tools_uncommitted": bool(
            _git(
                repo,
                "status",
                "--porcelain",
                "--untracked-files=all",
                "--",
                "scripts/test_gate",
                "scripts/test-backend.py",
            )
        ),
        "scope": "selected" if args.file else "full",
        "selected_tests": len(nodes),
        "total_tests": len(all_nodes),
        "jobs": count,
        "passed": False,
    }
    summary["phase_seconds"] = {"collection_and_plan": round(time.monotonic() - started, 2)}
    phase_start = time.monotonic()
    stage = "services_and_preflight"
    print(
        f"Backend gate: {len(nodes)}/{len(all_nodes)} tests, {count} workers; {output}", flush=True
    )
    try:
        pg_port, redis_port = services.start()
        environments = []
        for index in range(count):
            env = shard_environment(
                os.environ, run_id, index, pg_port, redis_port, services.password, repo
            )
            env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
            env["MMOS_TEST_TIMINGS"] = str(output / f"shard-{index + 1}-phases.json")
            services.prepare_database(env["POSTGRES_DB"])
            # All shards must pass preflight before any pytest process is started.
            subprocess.run(
                [str(interpreter), "-m", "test_gate.backend"],
                cwd=repo / "apps/erp-server",
                env=env,
                check=True,
                timeout=30,
            )
            environments.append(env)
        summary["phase_seconds"][stage] = round(time.monotonic() - phase_start, 2)
        stage = "django_and_migrations"
        phase_start = time.monotonic()
        for command in (
            ["check"],
            ["makemigrations", "--check", "--dry-run"],
            ["migrate", "--noinput"],
        ):
            subprocess.run(
                [str(interpreter), "manage.py", *command],
                cwd=repo / "apps/erp-server",
                env=environments[0],
                check=True,
                timeout=600,
            )

        summary["phase_seconds"][stage] = round(time.monotonic() - phase_start, 2)
        stage = "pytest"
        phase_start = time.monotonic()

        def worker(index):
            begin = time.monotonic()
            print(f"Shard {index + 1} started ({len(groups[index])} files)", flush=True)
            report = output / f"shard-{index + 1}.xml"
            with (output / f"shard-{index + 1}.log").open("w", encoding="utf-8") as log:
                try:
                    result = subprocess.run(
                        pytest_command(interpreter, groups[index], report),
                        cwd=repo / "apps/erp-server",
                        env=environments[index],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=7200,
                        check=False,
                    )
                    code = result.returncode
                except subprocess.TimeoutExpired:
                    code = 124
            duration = round(time.monotonic() - begin, 2)
            print(f"Shard {index + 1} finished: exit={code}, {duration}s", flush=True)
            return {"index": index + 1, "exit_code": code, "seconds": duration}

        summary["shards"] = parallel_groups(list(range(count)), worker, count)
        summary["phase_seconds"][stage] = round(time.monotonic() - phase_start, 2)
        stage = "result_coverage"
        reports = [output / f"shard-{index + 1}.xml" for index in range(count)]
        validate_results(nodes, reports, [item["exit_code"] for item in summary["shards"]])
        if _head(repo) != head:
            raise ValueError("Repository changed during verification")
        if sha256(b"".join(path.read_bytes() for path in tool_paths)).hexdigest() != tool_hash:
            raise ValueError("Test tools changed during verification")
        summary["passed"] = True
    except BaseException as exc:
        summary["failed_stage"] = stage
        summary["error_type"] = type(exc).__name__
        raise
    finally:
        cleanup_start = time.monotonic()
        summary["cleanup_complete"] = services.close()
        summary["phase_seconds"]["cleanup"] = round(time.monotonic() - cleanup_start, 2)
        summary["seconds"] = round(time.monotonic() - started, 2)
        (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary), flush=True)
    return 0 if summary["passed"] and summary["cleanup_complete"] else 1


def main():
    parser = argparse.ArgumentParser(description="Run backend tests using owned ephemeral services")
    parser.add_argument("--jobs", type=int, choices=range(1, 5), default=2)
    parser.add_argument(
        "--file", action="append", default=[], help="Exact test file; marks run partial"
    )
    parser.add_argument(
        "--junit-history",
        action="append",
        type=Path,
        default=[],
        help="Disjoint historical XML for balancing only, never pass evidence",
    )
    args = parser.parse_args()
    try:
        return run(args)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        detail = str(exc) if isinstance(exc, ConfigurationError) else type(exc).__name__
        print(
            f"Backend gate failed ({detail}); inspect this run's reports if created",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
