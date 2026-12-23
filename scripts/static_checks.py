"""Shared read-only Python lint/format/boundary gate for local development and CI."""

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_BASELINE = "scripts/legacy_retirement_baseline.json"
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
    print("LEGACY retirement ratchet: " + LEGACY_BASELINE, flush=True)
    ratchet_errors, ratchet_notes = check_legacy_retirement_ratchet()
    for note in ratchet_notes:
        print(note, flush=True)
    if ratchet_errors:
        for error in ratchet_errors:
            print(error, file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
