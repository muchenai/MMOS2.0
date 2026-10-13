"""HR display acceptance against Pytest-owned PostgreSQL and random local HTTP ports."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg


def main(argv=None):
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="Private dedicated test environment file")
    args = parser.parse_args(argv)
    uv = shutil.which("uv")
    if not uv:
        parser.error("uv is required")
    if args.env_file:
        env_file = args.env_file.resolve()
        if not env_file.is_file():
            parser.error("The dedicated environment file must exist")
        try:
            env_argument = Path(os.path.relpath(env_file, root / "apps/erp-server")).as_posix()
        except ValueError:
            # A Windows private file may be on another volume.
            env_argument = env_file.as_posix()
        # uv loads dotenv values before the re-entered runner validates host/version.
        # No file content or credentials are printed, and no extra dependency is needed.
        return subprocess.run(
            [
                uv,
                "run",
                "--env-file",
                env_argument,
                "python",
                "../../tests/e2e/run-hr-e2e.py",
            ],
            cwd=root / "apps/erp-server",
            check=False,
        ).returncode
    if os.getenv("E2E_BASE_URL") or os.getenv("POSTGRES_HOST", "127.0.0.1") not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        parser.error("HR acceptance requires local owned PostgreSQL, never an external URL")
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
