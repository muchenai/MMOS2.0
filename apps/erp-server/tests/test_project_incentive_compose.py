"""The standard Compose file must pass project incentive settings to every ERP process."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PROCESSES = ("erp-server", "celery-worker", "celery-beat")
CONFIGURED = {
    "PROJECT_INCENTIVE_APPROVAL_CODE": "synthetic-approval",
    "PROJECT_INCENTIVE_SYNC_ENABLED": "true",
    "PROJECT_INCENTIVE_LIVE_VERIFIED": "true",
    "PROJECT_INCENTIVE_ATTACHMENT_HOSTS": "internal-api-drive-stream.feishu.cn,files.feishu.cn",
    "PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES": "2048",
    "PROJECT_INCENTIVE_MAX_FILES_PER_GROUP": "7",
    "PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS": "15",
}
# Same fallbacks as settings/base.py, so an unset key keeps sync disabled and limits valid.
DEFAULTS = {
    "PROJECT_INCENTIVE_APPROVAL_CODE": "3F3054C4-7F77-4C43-BA19-7D9C83726514",
    "PROJECT_INCENTIVE_SYNC_ENABLED": "false",
    "PROJECT_INCENTIVE_LIVE_VERIFIED": "false",
    "PROJECT_INCENTIVE_ATTACHMENT_HOSTS": "internal-api-drive-stream.feishu.cn",
    "PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES": "104857600",
    "PROJECT_INCENTIVE_MAX_FILES_PER_GROUP": "100",
    "PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS": "60",
}


def compose_services(values):
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker Compose CLI is required to compile deployment configuration")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("FEISHU_", "POSTGRES_", "DJANGO_", "TOS_", "COMPOSE_", "PROJECT_"))
    }
    env.update(values)
    # An empty env file keeps a private .env from supplying or hiding these keys.
    with tempfile.TemporaryDirectory(prefix="project-incentive-compose-test-") as directory:
        env_file = Path(directory) / "empty.env"
        env_file.write_text("", encoding="utf-8")
        result = subprocess.run(
            [
                docker,
                "compose",
                "--env-file",
                str(env_file),
                "-f",
                str(ROOT / "deploy/compose/compose.yaml"),
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    return json.loads(result.stdout)["services"]


@pytest.mark.parametrize(("values", "expected"), [(CONFIGURED, CONFIGURED), ({}, DEFAULTS)])
def test_every_erp_process_receives_project_incentive_configuration(values, expected):
    services = compose_services(values)
    for name in PROCESSES:
        environment = services[name]["environment"]
        for key, value in expected.items():
            assert environment.get(key) == value, (name, key)
