"""Opt-in CLI/browser acceptance using only a Pytest-owned PostgreSQL database."""

import importlib.util
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from django.conf import settings as django_settings
from django.test import Client

from granular_helpers import grant_operation
from modules.iam.models import FeishuIdentity

ROOT = Path(__file__).resolve().parents[3]
pytest_plugins = ["tests.test_granular_project_operations"]
pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.getenv("MMOS_CLI_BROWSER_E2E") != "1", reason="Explicit CLI browser run only"
    ),
]


def test_cli_pair_query_revoke_browser(ctx, settings, live_server, tmp_path):
    database = str(django_settings.DATABASES["default"]["NAME"])
    if not database.startswith("test_mmos_granular_") or os.getenv("E2E_BASE_URL"):
        raise RuntimeError("CLI acceptance requires a Pytest-owned database")
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_SECRET = "synthetic-browser-secret"
    settings.FEISHU_REDIRECT_URI = "https://example.invalid/api/v1/iam/feishu/callback"
    settings.MMOS_CLI_INSTANCE_ID = "cli-browser-test"
    settings.SESSION_COOKIE_SECURE = False
    settings.CSRF_COOKIE_SECURE = False
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    for code in ("annotation.view_project", "annotation.view_quotation", "annotation.view_trial"):
        grant_operation(ctx.person, code, "self")
    for code in (
        "annotation.create_requirement",
        "annotation.edit_requirement",
        "annotation.view_all_requirements",
    ):
        grant_operation(ctx.person, code, "all")
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    spec = importlib.util.spec_from_file_location(
        "cli_e2e_helpers", ROOT / "tests/e2e/run-project-e2e.py"
    )
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    port, _ = helpers.local_ports()
    origin = f"http://127.0.0.1:{port}"
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    assert pnpm, "pnpm is required"
    fixtures = tmp_path / "cli-session.json"
    helpers.write_private_json(
        fixtures,
        {
            "project_id": ctx.project.pk,
            "storage": {
                "cookies": [
                    dict(
                        name=settings.SESSION_COOKIE_NAME,
                        value=session.session_key,
                        domain="127.0.0.1",
                        path="/",
                        expires=-1,
                        httpOnly=True,
                        secure=False,
                        sameSite="Lax",
                    )
                ]
            },
        },
    )
    environment = {
        **os.environ,
        "ERP_API_PROXY": live_server.url.replace("localhost", "127.0.0.1"),
        "MMOS_CLI_E2E_ORIGIN": origin,
        "MMOS_CLI_E2E_DATABASE": database,
        "MMOS_CLI_E2E_FIXTURES": str(fixtures),
        "MMOS_CLI_HOME": str(tmp_path / "cli-home"),
    }
    frontend = None
    try:
        with (tmp_path / "vite.log").open("w", encoding="utf-8") as log:
            frontend = subprocess.Popen(
                [
                    pnpm,
                    "--filter",
                    "@mmos/web-admin",
                    "dev",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if frontend.poll() is not None:
                    raise RuntimeError("Isolated Vite exited")
                try:
                    if httpx.get(origin, timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Isolated Vite startup timed out")
            result = subprocess.run(
                [
                    pnpm,
                    "--filter",
                    "@mmos/e2e",
                    "exec",
                    "playwright",
                    "test",
                    "--config",
                    "playwright.cli.config.ts",
                ],
                cwd=ROOT,
                env=environment,
                timeout=240,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            print((result.stdout + result.stderr).replace(session.session_key, "[redacted]"))
            assert result.returncode == 0, "CLI browser acceptance failed"
    finally:
        fixtures.unlink(missing_ok=True)
        if frontend and frontend.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(frontend.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                frontend.terminate()
            frontend.wait(timeout=20)
