"""The LEGACY-mode allowlist may only shrink while LEGACY permissions are retired."""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ALLOWLIST = BACKEND / "tests" / "legacy_mode_allowlist.txt"
# Raising this number needs an explicit review decision; lower it with every removal.
# 222 files failed in the 2026-12-22 flip experiment (main dca7d77c, default GRANULAR).
# 2A-1 removed 7 whose GRANULAR failures were exactly their pre-existing LEGACY failures.
# 2A-2 removed 27 after the shared output fixture got its GRANULAR grants.
MAX_ENTRIES = 188
# Single tests marked ``legacy_permissions`` cover LEGACY-only behaviour and are deleted with
# the LEGACY code. Same rule: lower the cap whenever a marked test goes; never raise it.
MAX_LEGACY_MARKED = 3
MARKER = "legacy_permissions"


def entries():
    lines = ALLOWLIST.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def backend_test_files():
    roots = (BACKEND / "tests", BACKEND / "src" / "modules")
    return sorted(path for root in roots for path in root.rglob("test_*.py"))


def legacy_marks(path):
    """Count marker uses; marking a class or a whole module would bypass the per-test cap."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    uses = sum(isinstance(n, ast.Attribute) and n.attr == MARKER for n in ast.walk(tree))
    broad = [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(MARKER in ast.unparse(decorator) for decorator in node.decorator_list)
    ]
    broad += [
        "pytestmark"
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(target, "id", None) == "pytestmark" for target in node.targets)
        and MARKER in ast.unparse(node.value)
    ]
    return uses, broad


def test_allowlist_only_names_existing_test_files_once_in_order():
    listed = entries()
    assert listed == sorted(set(listed))
    for path in listed:
        assert (BACKEND / path).is_file(), path
        assert Path(path).name.startswith("test_") and path.endswith(".py"), path


def test_allowlist_never_grows():
    assert len(entries()) <= MAX_ENTRIES


def test_legacy_marked_tests_never_grow_and_stay_per_test():
    total = 0
    for path in backend_test_files():
        if path.name == Path(__file__).name:
            continue
        uses, broad = legacy_marks(path)
        assert not broad, f"{path}: mark single tests, not {broad}"
        total += uses
    assert total <= MAX_LEGACY_MARKED
