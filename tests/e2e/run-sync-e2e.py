"""独立同步中心验收入口：仅 Pytest-owned PostgreSQL 和随机本地端口。"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=root / ".env")
    args = parser.parse_args()
    if os.getenv("E2E_BASE_URL"):
        parser.error("不能以外部地址运行拥有测试数据库的验收")
    uv = shutil.which("uv")
    if not uv:
        parser.error("需要 uv")
    command = [uv, "run"]
    backend = root / "apps/erp-server"
    if args.env_file.exists():
        command.extend(
            [
                "--env-file",
                Path(os.path.relpath(args.env_file.resolve(), backend)).as_posix(),
            ]
        )
    command.extend(
        [
            "pytest",
            "tests/test_sync_browser.py",
            "-q",
            "-x",
            "-s",
            "--junitxml=../../scratch/organization-sync/step3-real-http-browser.xml",
        ]
    )
    environment = {
        **os.environ,
        "ORG_SYNC_BROWSER_E2E": "1",
        "POSTGRES_DB": f"mmos_granular_browser_{uuid4().hex}",
    }
    return subprocess.run(command, cwd=backend, env=environment).returncode


if __name__ == "__main__":
    raise SystemExit(main())
