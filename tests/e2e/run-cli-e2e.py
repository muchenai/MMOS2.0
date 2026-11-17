"""Run CLI/browser read and write acceptance against an isolated local PostgreSQL test database."""

import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4


def main():
    root = Path(__file__).resolve().parents[2]
    if os.getenv("E2E_BASE_URL") or os.getenv("POSTGRES_HOST", "127.0.0.1") not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise RuntimeError(
            "CLI acceptance requires local isolated services, not an external target"
        )
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is required")
    environment = {
        **os.environ,
        "MMOS_CLI_BROWSER_E2E": "1",
        "POSTGRES_DB": f"mmos_cli_browser_{uuid4().hex}",
    }
    return subprocess.run(
        [
            uv,
            "run",
            "--locked",
            "--project",
            "apps/erp-server",
            "pytest",
            "apps/erp-server/tests/test_cli_browser.py",
            "-q",
            "-s",
        ],
        cwd=root,
        env=environment,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
