"""Run HR execution acceptance only against a fresh Pytest-owned local PostgreSQL 18 DB.

Run with the same dedicated private environment loader used by backend verification:
python scratch/hr-approval-execution/run.py ../../tests/e2e/run-hr-execution-e2e.py
"""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg


def main():
    root = Path(__file__).resolve().parents[2]
    if os.getenv("E2E_BASE_URL") or os.getenv("POSTGRES_HOST", "127.0.0.1") not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise SystemExit("HR execution acceptance requires local owned PostgreSQL")
    with psycopg.connect(
        dbname="postgres",
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    ) as connection:
        version = int(connection.execute("SHOW server_version_num").fetchone()[0])
        if not 180000 <= version < 190000:
            raise SystemExit("PostgreSQL 18 is required")
    environment = {
        **os.environ,
        "HR_EXECUTION_BROWSER_E2E": "1",
        "POSTGRES_DB": f"mmos_granular_hr_execution_browser_{uuid4().hex}",
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_hr_execution_browser.py",
            "-q",
            "-x",
            "-s",
            "--create-db",
            "--junitxml=../../scratch/hr-approval-execution/real-http-browser.xml",
        ],
        cwd=root / "apps/erp-server",
        env=environment,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
