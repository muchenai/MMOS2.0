"""Compile the deployable finance runtime without starting containers or reading private env."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FINANCE_KEYS = {
    "FEISHU_FINANCE_APP_ID": "synthetic-finance-app",
    "FEISHU_FINANCE_APP_SECRET": "SYNTHETIC_NOT_A_REAL_SECRET",
    "FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED": "false",
    "FEISHU_FINANCE_APPROVAL_TENANT_KEY": "synthetic-finance-tenant",
    "FEISHU_FINANCE_APPROVAL_DEFINITIONS": json.dumps({"LOAN_REQUEST": "synthetic-loan"}),
    "FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS": json.dumps(
        {"LOAN_REQUEST": {"approval_code": "synthetic-loan", "constant_currency": "CNY"}}
    ),
}


def compose(
    *,
    development=False,
    configured=False,
    services=False,
    profile=False,
    blank_json=False,
    switches=None,
):
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker Compose CLI is required to compile deployment configuration")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("FEISHU_", "POSTGRES_", "DJANGO_", "TOS_", "COMPOSE_", "HOLIDAY_"))
    }
    if switches:
        env.update(switches)
    if configured:
        env.update(FINANCE_KEYS)
    if blank_json:
        env.update(
            FEISHU_FINANCE_APPROVAL_DEFINITIONS="",
            FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS="",
        )
    # Existing private files may predate finance keys. Do not let .env.example
    # provide those values and hide broken unset-variable defaults.
    with tempfile.TemporaryDirectory(prefix="finance-compose-test-") as directory:
        env_file = Path(directory) / "empty.env"
        env_file.write_text("", encoding="utf-8")
        command = [
            docker,
            "compose",
            "--env-file",
            str(env_file),
            "-f",
            str(ROOT / "deploy/compose/compose.yaml"),
        ]
        if development:
            command.extend(["-f", str(ROOT / "deploy/compose/compose.dev.yaml")])
        if profile or not services:
            command.extend(["--profile", "finance-events"])
        if not services:
            command.extend(["--profile", "feishu-events"])
        command.extend(["config", "--services"] if services else ["config", "--format", "json"])
        result = subprocess.run(
            command, cwd=ROOT, env=env, check=True, capture_output=True, text=True, timeout=30
        )
    return set(result.stdout.splitlines()) if services else json.loads(result.stdout)["services"]


@pytest.mark.parametrize("enabled", [False, True])
def test_shared_runtime_receives_explicit_calendar_and_hr_switches(enabled):
    calendar = "HOLIDAY_CALENDAR_REFRESH_ENABLED"
    execution = "FEISHU_APPROVAL_EXECUTION_ENABLED"
    services = compose(switches={calendar: "true", execution: "true"} if enabled else {})
    for name in ("erp-server", "celery-worker", "celery-beat"):
        for key in (calendar, execution):
            assert services[name]["environment"][key] == str(enabled).lower()
    assert services["feishu-finance-approval-listener"]["environment"][execution] == "false"


def test_finance_listener_is_explicit_and_disabled_until_configured():
    runtime = compose()["feishu-finance-approval-listener"]
    assert runtime["profiles"] == ["finance-events"]
    assert runtime["environment"]["FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED"] == "false"
    assert runtime["environment"]["FEISHU_FINANCE_APPROVAL_TENANT_KEY"] == ""
    assert "feishu-finance-approval-listener" not in compose(services=True)
    assert "feishu-finance-approval-listener" in compose(services=True, profile=True)


def test_all_finance_processes_receive_one_explicit_source_configuration():
    services = compose(configured=True)
    for name in ("erp-server", "feishu-finance-approval-listener", "celery-worker", "celery-beat"):
        environment = services[name]["environment"]
        for key, expected in FINANCE_KEYS.items():
            assert environment[key] == expected, (name, key)


def test_finance_listener_has_no_inbound_port_migration_or_hr_execution():
    services = compose()
    listener = services["feishu-finance-approval-listener"]
    assert listener["command"] == ["python", "manage.py", "listen_feishu_finance_approvals"]
    assert listener["user"] == "65534:65534"
    assert not listener.get("ports")
    assert listener["restart"] == "on-failure:3"
    assert listener["depends_on"]["erp-server"]["condition"] == "service_healthy"
    assert listener["depends_on"]["redis"]["condition"] == "service_healthy"
    for key in (
        "FEISHU_APPROVAL_WEBSOCKET_ENABLED",
        "FEISHU_APPROVAL_PROCESSING_ENABLED",
        "FEISHU_APPROVAL_EXECUTION_ENABLED",
    ):
        assert listener["environment"][key] == "false"
    assert services["feishu-approval-listener"]["command"][-1] == "listen_feishu_approvals"
    assert [name for name in services if "beat" in name or "scheduler" in name] == ["celery-beat"]


def test_development_listener_reads_current_source_without_writable_mounts():
    services = compose(development=True, configured=True)
    listener = services["feishu-finance-approval-listener"]
    assert listener["environment"]["DJANGO_SETTINGS_MODULE"] == "erp_server.settings.local"
    source = [volume for volume in listener["volumes"] if volume["target"] == "/app/src"]
    assert len(source) == 1
    assert source[0]["read_only"] is True
    assert source[0]["source"] == str(ROOT / "apps/erp-server/src")
    for key, expected in FINANCE_KEYS.items():
        assert listener["environment"][key] == expected


@pytest.mark.parametrize("blank_json", [False, True], ids=["missing", "blank"])
def test_missing_or_blank_finance_json_does_not_break_existing_runtime(blank_json):
    services = compose(blank_json=blank_json)
    for name in ("erp-server", "feishu-finance-approval-listener", "celery-worker", "celery-beat"):
        environment = services[name]["environment"]
        for key in (
            "FEISHU_FINANCE_APPROVAL_DEFINITIONS",
            "FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS",
        ):
            assert json.loads(environment[key]) == {}, (name, key)
        assert environment["FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED"] == "false"
