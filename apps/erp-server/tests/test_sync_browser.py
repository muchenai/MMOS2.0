"""专用真实 HTTP/browser 验收；只在明确启用且 Pytest 拥有的 PostgreSQL 执行。"""

import importlib.util
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from django.conf import settings as django_settings

from granular_helpers import grant_operation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.models import FeishuPersonMapping, IntegrationSyncBatch
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping
from test_sync_queries import sync_roster as query_roster  # noqa: F401

ROOT = Path(__file__).resolve().parents[3]
pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.getenv("ORG_SYNC_BROWSER_E2E") != "1", reason="需显式运行同步中心浏览器验收"
    ),
]


def runner_helpers():
    # 复用既有端口选择和私有凭证写入，未新增生产测试登录接口。
    spec = importlib.util.spec_from_file_location(
        "owned_e2e_helpers", ROOT / "tests/e2e/run-project-e2e.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_http_boundary(r, monkeypatch):
    identity = FeishuIdentity.objects.get(user=r.actor)
    people = [
        dict(
            open_id=identity.open_id,
            employee_no=r.person.employee_no,
            name=r.person.name,
            user_id="",
            union_id="",
        ),
        dict(
            open_id="ou_browser_new",
            employee_no="BROWSER-NEW",
            name="浏览器验收人员",
            user_id="u_browser_new",
            union_id="on_browser_new",
        ),
    ]
    for person in people:
        person.update(
            department_ids=["od-visible"],
            job_title=r.person.position.position_name,
            status=dict(
                is_activated=True,
                is_exited=False,
                is_resigned=False,
                is_frozen=False,
                is_unjoin=False,
            ),
        )

    def handle(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json=dict(code=0, tenant_access_token="synthetic-token"))
        if path.endswith("/scopes"):
            data = dict(
                department_ids=["D1"], user_ids=[identity.open_id], group_ids=[], has_more=False
            )
        elif path.endswith("/children"):
            data = dict(items=[], has_more=False)
        elif path.endswith("/find_by_department"):
            data = dict(items=people, has_more=False)
        elif path.endswith("/users/batch"):
            wanted = set(request.url.params.get_list("user_ids"))
            data = dict(items=[p for p in people if p["open_id"] in wanted])
        elif "/departments/" in path:
            data = dict(
                department=dict(
                    open_department_id="od-visible",
                    name=r.person.organization.organization_name,
                    parent_department_id="0",
                )
            )
        else:
            raise AssertionError("Unexpected synthetic Feishu endpoint")
        return httpx.Response(200, json=dict(code=0, data=data))

    original = FeishuContactClient.__init__
    monkeypatch.setattr(
        FeishuContactClient,
        "__init__",
        lambda self, transport=None: original(self, transport=httpx.MockTransport(handle)),
    )


def test_sync_center_real_http_browser(request, settings, monkeypatch, live_server, tmp_path):
    r = request.getfixturevalue("query_roster")
    database = django_settings.DATABASES["default"]["NAME"]
    if not str(database).startswith("test_mmos_granular_") or os.getenv("E2E_BASE_URL"):
        raise RuntimeError("Browser acceptance requires this Pytest-owned database")
    settings.FEISHU_DIRECTORY_IMPORT_ENABLED = True
    settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED = True
    settings.FEISHU_CLIENT_SECRET = "synthetic-browser-secret"
    settings.FEISHU_REDIRECT_URI = "https://example.invalid/api/v1/iam/feishu/callback"
    settings.SESSION_COOKIE_SECURE = False
    settings.CSRF_COOKIE_SECURE = False
    # Cache/queue are process-local test dependencies; the production Redis/Broker is not exercised.
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    from erp_server.celery import app

    old = (app.conf.task_always_eager, app.conf.broker_url, app.conf.result_backend)
    app.conf.update(
        task_always_eager=True, broker_url="memory://", result_backend="cache+memory://"
    )
    for code in (
        "integration.view_sync",
        "integration.preview_sync",
        "integration.manage_mapping",
        "integration.confirm_import",
        "iam.provision_directory_accounts",
        "hr.view_people",
        "hr.create_person",
        "hr.edit_person",
        "hr.change_primary_assignment",
        "organization.view_departments",
        "organization.view_positions",
    ):
        grant_operation(r.person, code, "all")
    r.config.read_enabled = True
    r.config.save()
    identity = FeishuIdentity.objects.get(user=r.actor)
    FeishuDepartmentMapping.objects.create(
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        external_id="od-visible",
        organization=r.person.organization,
    )
    FeishuPositionMapping.objects.create(
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        external_value=r.person.position.position_name,
        external_value_type="JOB_TITLE",
        position=r.person.position,
    )
    FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.person,
        open_id=identity.open_id,
        employee_no_snapshot=r.person.employee_no,
    )
    install_http_boundary(r, monkeypatch)
    helpers = runner_helpers()
    port, _ = helpers.local_ports()
    origin = f"http://127.0.0.1:{port}"
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    assert pnpm, "pnpm is required for real browser acceptance"
    fixtures = tmp_path / "sync-session.json"
    helpers.write_private_json(
        fixtures,
        {
            "storage": {
                "cookies": [
                    dict(
                        name=settings.SESSION_COOKIE_NAME,
                        value=r.client.session.session_key,
                        domain="127.0.0.1",
                        path="/",
                        expires=-1,
                        httpOnly=True,
                        secure=False,
                        sameSite="Lax",
                    )
                ],
                "origins": [],
            }
        },
    )
    environment = {
        **os.environ,
        "ERP_API_PROXY": live_server.url.replace("localhost", "127.0.0.1"),
        "ORG_SYNC_E2E_ORIGIN": origin,
        "ORG_SYNC_E2E_DATABASE": database,
        "ORG_SYNC_E2E_FIXTURES": str(fixtures),
    }
    frontend = None
    output = tmp_path / "vite.log"
    try:
        with output.open("w", encoding="utf-8") as log:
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
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if frontend.poll() is not None:
                    raise RuntimeError("Isolated Vite process exited")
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
                    "playwright.sync.config.ts",
                ],
                cwd=ROOT,
                env=environment,
                timeout=180,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            print(
                (result.stdout + result.stderr).replace(
                    r.client.session.session_key, "[session redacted]"
                )
            )
            assert result.returncode == 0, "Real HTTP/browser synchronization acceptance failed"
        assert Person.objects.filter(employee_no="BROWSER-NEW").count() == 1
        assert LoginGrant.objects.filter(employee_no="BROWSER-NEW").count() == 1
        assert UserPersonLink.objects.filter(person__employee_no="BROWSER-NEW").count() == 1
        assert (
            IntegrationSyncBatch.objects.filter(schema_version=2, status="SUCCEEDED").count() == 1
        )
        r.config.refresh_from_db()
        assert r.config.authority_mode == "ERP"
    finally:
        fixtures.unlink(missing_ok=True)
        app.conf.update(task_always_eager=old[0], broker_url=old[1], result_backend=old[2])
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
