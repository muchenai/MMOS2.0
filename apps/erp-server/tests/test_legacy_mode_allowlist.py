"""The LEGACY-mode allowlist may only shrink while LEGACY permissions are retired."""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ALLOWLIST = BACKEND / "tests" / "legacy_mode_allowlist.txt"
# Raising this number needs an explicit review decision; lower it with every removal.
# 222 files failed in the 2026-12-22 flip experiment (main dca7d77c, default GRANULAR).
# 2A-1 removed 7 whose GRANULAR failures were exactly their pre-existing LEGACY failures.
MAX_ENTRIES = 215


def entries():
    lines = ALLOWLIST.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_allowlist_only_names_existing_test_files_once_in_order():
    listed = entries()
    assert listed == sorted(set(listed))
    for path in listed:
        assert (BACKEND / path).is_file(), path
        assert Path(path).name.startswith("test_") and path.endswith(".py"), path


def test_allowlist_never_grows():
    assert len(entries()) <= MAX_ENTRIES
