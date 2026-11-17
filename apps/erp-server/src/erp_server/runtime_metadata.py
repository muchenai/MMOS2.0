"""Process-start release metadata. Requests never invoke source-control commands."""

import os
import re
import subprocess
from pathlib import Path


def safe_identifier(value):
    if not isinstance(value, str) or value.lower() in {"unknown", "none", "null"}:
        return None
    return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value) else None


def release_revision(base_dir):
    explicit = os.getenv("MMOS_RELEASE_REVISION")
    if explicit is not None:
        return safe_identifier(explicit)
    revision_file = Path(base_dir) / "REVISION"
    try:
        if revision_file.is_file():
            return safe_identifier(revision_file.read_text(encoding="utf-8").strip())
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=base_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=base_dir,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
        return safe_identifier(revision + ("-dirty" if dirty else ""))
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None
