"""Shared read-only Python lint/format/boundary gate for local development and CI."""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    print("Service boundary AST check: apps/erp-server/src/modules", flush=True)
    boundary_errors = check_service_boundaries()
    if boundary_errors:
        for error in boundary_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
