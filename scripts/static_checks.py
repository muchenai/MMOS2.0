"""Shared read-only Python lint/format gate for local development and CI."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
