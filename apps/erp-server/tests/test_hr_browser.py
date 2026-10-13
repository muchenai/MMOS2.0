"""Explicit synthetic HR fixtures; browser reads real ERP HTTP without a login backdoor."""

import json
import os
import shutil
import subprocess
import time
from datetime import timedelta

import httpx
import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from granular_helpers import create_ready_actor, grant_operation
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity
from modules.integration import services
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.models import ApprovalEvidence
from test_hr_display import event, map_person
from test_sync_browser import ROOT, runner_helpers
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.getenv("HR_BROWSER_E2E") != "1", reason="Explicit HR browser runner required"
    ),
]


def session_cookies(client, settings):
    return [
        dict(
            name=settings.SESSION_COOKIE_NAME,
            value=client.session.session_key,
            domain="127.0.0.1",
            path="/",
            expires=-1,
            httpOnly=True,
            secure=False,
            sameSite="Lax",
        )
    ]


@pytest.mark.parametrize("mode", ["GRANULAR", "LEGACY"])
def test_hr_display_real_http_browser(request, settings, live_server, tmp_path, mode):
    database = django_settings.DATABASES["default"]["NAME"]
    if not str(database).startswith("test_mmos_granular_") or os.getenv("E2E_BASE_URL"):
        raise RuntimeError("HR browser acceptance requires the Pytest-owned database")
    r = request.getfixturevalue("query_roster")
    settings.SESSION_COOKIE_SECURE = False
    settings.CSRF_COOKIE_SECURE = False
    settings.FEISHU_CLIENT_SECRET = "synthetic-browser-secret"
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    for code in (
        "hr.view_people",
        "hr.view_assignment_history",
        "integration.view_approval_events",
        "integration.view_sync",
    ):
        grant_operation(r.person, code, "department")
    r.config.read_enabled = True
    r.config.save()
    # Synthetic current and historical records existed before display reads.
    r.person.name = "合成人事验收人员"
    r.person.save(update_fields=["name"])
    current = r.person.assignments.get()
    current.effective_from = timezone.localdate() - timedelta(days=10)
    current.company_name_snapshot = "合成公司"
    current.department_name_snapshot = "合成当前部门"
    current.position_name_snapshot = "合成当前职位"
    current.save()
    EmploymentAssignment.objects.create(
        person=r.person,
        company=r.company,
        organization=r.person.organization,
        effective_from=timezone.localdate() - timedelta(days=30),
        effective_to=timezone.localdate() - timedelta(days=11),
        status="ENDED",
    )
    visible_change = PersonnelChange.objects.create(
        person=r.person,
        assignment=current,
        status="APPLIED",
        result_version=1,
        applied_at=timezone.now(),
        details={"before": {"name": "PRIVATE-HR-BODY"}},
    )
    hidden_change = PersonnelChange.objects.create(
        person=r.outsider,
        change_type="POSITION_TRANSFER",
        status="WAITING",
    )
    second_person = Person.objects.create(
        employee_no="HR-SAME-DEPT",
        name="同部门关联隔离人员",
        company=r.company,
        organization=r.person.organization,
    )
    second_assignment = EmploymentAssignment.objects.create(
        person=second_person,
        company=r.company,
        organization=r.person.organization,
        effective_from=timezone.localdate(),
    )
    second_change = PersonnelChange.objects.create(
        person=second_person, assignment=second_assignment, result_version=1, status="APPLIED"
    )
    map_person(r, open_id="ou_visible")
    map_person(r, person=r.outsider, open_id="ou_hidden")
    map_person(r, person=second_person, open_id="ou_same_department")
    before_metadata = {
        "people": list(Person.objects.values()),
        "assignments": list(EmploymentAssignment.objects.values()),
        "changes": list(PersonnelChange.objects.values()),
    }
    for instance, state in (
        ("synthetic-instance", "APPROVED"),
        ("synthetic-pending", "PENDING"),
        ("synthetic-hidden", "APPROVED"),
        ("synthetic-same-department", "PENDING"),
    ):
        row = event(r, instance=instance, state=state)

        def respond(req, instance=instance, state=state, approval_code=row.approval_code):
            if req.method == "POST":
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "synthetic-token"}
                )
            assert req.method == "GET"
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": dict(
                        instance_code=instance,
                        approval_code=approval_code,
                        status=state,
                        reverted=False,
                        open_id={
                            "synthetic-hidden": "ou_hidden",
                            "synthetic-same-department": "ou_same_department",
                        }.get(instance, "ou_visible"),
                        serial_number={
                            "synthetic-instance": "HR-SYNTH-001",
                            "synthetic-pending": "HR-SYNTH-002",
                            "synthetic-hidden": "HR-HIDDEN",
                            "synthetic-same-department": "HR-SAME-DEPT-APPROVAL",
                        }[instance],
                        form=json.dumps(
                            [
                                {
                                    "id": "widget16510500485890001",
                                    "type": "input",
                                    "value": "PRIVATE-HR-BODY",
                                }
                            ]
                        ),
                        comment_list=[{"comment": "PRIVATE-HR-BODY"}],
                    ),
                },
            )

        services.enrich_approval_display(
            row.pk, client=FeishuApprovalClient(httpx.MockTransport(respond))
        )
    assert before_metadata == {
        "people": list(Person.objects.values()),
        "assignments": list(EmploymentAssignment.objects.values()),
        "changes": list(PersonnelChange.objects.values()),
    }
    denied_actor, _ = create_ready_actor(settings, suffix="hr-browser-denied")
    denied_client = Client()
    denied_client.force_login(denied_actor)
    session = denied_client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=denied_actor).pk
    session["iam_auth_version"] = denied_actor.auth_version
    session.save()
    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
        r.actor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="hr", codename__in=["manage_people", "manage_assignment"]
            )
        )
        cache.clear()
    baseline = {
        "people": list(Person.objects.values()),
        "assignments": list(EmploymentAssignment.objects.values()),
        "changes": list(PersonnelChange.objects.values()),
    }
    helpers = runner_helpers()
    port, _ = helpers.local_ports()
    origin = f"http://127.0.0.1:{port}"
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    assert pnpm, "pnpm is required"
    fixtures = tmp_path / "hr-session.json"
    helpers.write_private_json(
        fixtures,
        dict(
            cookies=session_cookies(r.client, settings),
            deniedCookies=session_cookies(denied_client, settings),
            personId=r.person.pk,
            hiddenPersonId=r.outsider.pk,
            changeId=visible_change.pk,
            hiddenChangeId=hidden_change.pk,
            secondPersonId=second_person.pk,
            secondChangeId=second_change.pk,
        ),
    )
    environment = {
        **os.environ,
        "ERP_API_PROXY": live_server.url.replace("localhost", "127.0.0.1"),
        "HR_E2E_ORIGIN": origin,
        "HR_E2E_DATABASE": database,
        "HR_E2E_FIXTURES": str(fixtures),
        "HR_E2E_MODE": mode,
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
                    "playwright.hr.config.ts",
                ],
                cwd=ROOT,
                env=environment,
                timeout=180,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            output = result.stdout + result.stderr
            for client in (r.client, denied_client):
                output = output.replace(client.session.session_key, "[session redacted]")
            print(output)
            assert result.returncode == 0, "Real HTTP/browser HR acceptance failed"
        assert baseline == {
            "people": list(Person.objects.values()),
            "assignments": list(EmploymentAssignment.objects.values()),
            "changes": list(PersonnelChange.objects.values()),
        }
        assert not ApprovalEvidence.objects.exists()
    finally:
        cache.clear()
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
