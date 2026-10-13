"""HR display acceptance against Pytest-owned PostgreSQL and random local HTTP ports."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if os.getenv("E2E_BASE_URL") or os.getenv("POSTGRES_HOST", "127.0.0.1") not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        parser.error("HR acceptance requires local owned PostgreSQL, never an external URL")
    uv = shutil.which("uv")
    if not uv:
        parser.error("uv is required")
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
            parser.error("PostgreSQL 18 is required")
    environment = {
        **os.environ,
        "HR_BROWSER_E2E": "1",
        "POSTGRES_DB": f"mmos_granular_hr_browser_{uuid4().hex}",
    }
    return subprocess.run(
        [
            uv,
            "run",
            "pytest",
            "tests/test_hr_browser.py",
            "-q",
            "-x",
            "-s",
            "--create-db",
            "--junitxml=../../scratch/hr-display/real-http-browser.xml",
        ],
        cwd=root / "apps/erp-server",
        env=environment,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
