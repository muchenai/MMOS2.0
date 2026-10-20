"""Real ERP HTTP/Session acceptance; only the external Feishu protocol is synthetic."""

import json
import os
import shutil
import subprocess
import time
from datetime import timedelta

import httpx
import pytest
from django.conf import settings as django_settings
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from granular_helpers import attach_company_fixture, create_ready_actor, grant_operation
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.models import FeishuIdentity, LoginGrant, User, UserPersonLink
from modules.integration import services
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.models import (
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
    FeishuPersonMapping,
)
from modules.organization.models import Organization, Position
from test_hr_browser import session_cookies
from test_hr_display import event
from test_sync_browser import ROOT, runner_helpers
from test_sync_queries import sync_roster as execution_roster  # noqa: F401

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        os.getenv("HR_EXECUTION_BROWSER_E2E") != "1",
        reason="Explicit isolated HR execution browser runner required",
    ),
]


def authenticated_client(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.set_expiry(3 * 24 * 60 * 60)
    session.save()
    return client


def test_hr_execution_real_http_browser(request, settings, live_server, tmp_path, monkeypatch):
    database = django_settings.DATABASES["default"]["NAME"]
    if not str(database).startswith("test_mmos_granular_") or os.getenv("E2E_BASE_URL"):
        raise RuntimeError("HR execution browser acceptance requires a Pytest-owned database")
    r = request.getfixturevalue("execution_roster")
    settings.SESSION_COOKIE_SECURE = False
    settings.CSRF_COOKIE_SECURE = False
    settings.FEISHU_CLIENT_SECRET = "synthetic-browser-secret"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr-secret"
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_APPROVAL_PROCESSING_ENABLED = True
    settings.FEISHU_APPROVAL_EXECUTION_ENABLED = True
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    r.config.read_enabled = True
    r.config.save(update_fields=["read_enabled"])
    for code in (
        "hr.view_people",
        "hr.view_assignment_history",
        "integration.view_approval_events",
        "integration.view_sync",
        "integration.configure_hr_approvals",
        "integration.manage_mapping",
        "organization.view_departments",
        "organization.view_positions",
        "organization.edit_department",
        "organization.edit_position",
    ):
        grant_operation(r.person, code)
    scoped_actor, scoped_person = create_ready_actor(settings, suffix="execution-scoped")
    attach_company_fixture(scoped_person)
    for code in (
        "hr.view_people",
        "hr.view_assignment_history",
        "integration.view_approval_events",
    ):
        grant_operation(scoped_person, code, "department")
    grant_operation(scoped_person, "integration.configure_hr_approvals")
    denied_actor, _ = create_ready_actor(settings, suffix="execution-denied")
    clients = [authenticated_client(actor) for actor in (r.actor, scoped_actor, denied_actor)]
    target_department = Organization.objects.create(
        organization_code="browser-execution-target",
        organization_name="验收调岗目标部门",
        company=r.company,
        parent=r.company,
    )
    target_position = Position.objects.create(
        position_code="browser-execution-target",
        position_name="验收调岗目标职位",
        company=r.company,
    )
    people, assignments, identities = {}, {}, {}
    for kind, title in (
        ("PROBATION_CONVERSION", "合成转正人员"),
        ("POSITION_TRANSFER", "合成调岗人员"),
        ("RESIGNATION", "合成离职人员"),
    ):
        person = Person.objects.create(
            employee_no=f"E2E-{kind}",
            name=title,
            company=r.company,
            organization=r.person.organization,
            position=r.person.position,
            assignment_version=1,
            employment_status="EMPLOYED",
            probation_status="PROBATION",
        )
        assignments[kind] = EmploymentAssignment.objects.create(
            person=person,
            company=r.company,
            organization=person.organization,
            position=person.position,
            effective_from=timezone.localdate() - timedelta(days=90),
        )
        open_id, user_id = f"ou_e2e_{kind.lower()}", f"user_e2e_{kind.lower()}"
        FeishuPersonMapping.objects.create(
            app_id=r.config.app_id,
            tenant=r.tenant,
            person=person,
            open_id=open_id,
            user_id=user_id,
            employee_no_snapshot=person.employee_no,
        )
        people[kind] = person
        identities[open_id] = dict(open_id=open_id, user_id=user_id, employee_no=person.employee_no)
    resignation_user = User.objects.create(username="browser-execution-resigning")
    resignation_person = people["RESIGNATION"]
    UserPersonLink.objects.create(
        user=resignation_user,
        person=resignation_person,
        created_by=r.actor,
    )
    LoginGrant.objects.create(
        user=resignation_user,
        tenant_key=r.tenant.tenant_key,
        employee_no=resignation_person.employee_no,
        display_name=resignation_person.name,
    )
    FeishuIdentity.objects.create(
        user=resignation_user,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key=r.tenant.tenant_key,
        open_id="ou_e2e_resignation",
        employee_no=resignation_person.employee_no,
    )
    resigning_client = authenticated_client(resignation_user)
    clients.append(resigning_client)
    today = timezone.localdate()
    remote, external_reads = {}, []

    def protocol(req):
        # A transport-bound assertion prevents this fixture from making any real Feishu call.
        assert req.url.host == "open.feishu.cn"
        if req.url.path.endswith("tenant_access_token/internal"):
            assert req.method == "POST"
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        assert req.method == "GET"
        assert req.headers["authorization"] == "Bearer synthetic-token"
        external_reads.append(req.url.path)
        if "/contact/v3/users/" in req.url.path:
            return httpx.Response(
                200, json={"code": 0, "data": {"user": identities[req.url.path.rsplit("/", 1)[-1]]}}
            )
        assert "/approval/v4/instances/" in req.url.path
        detail = remote[req.url.path.rsplit("/", 1)[-1]]
        return httpx.Response(200, json={"code": 0, "data": detail})

    transport = httpx.MockTransport(protocol)
    approval_init, contact_init = FeishuApprovalClient.__init__, FeishuContactClient.__init__

    def approval_transport(self, *args, **kwargs):
        kwargs.pop("transport", None)
        approval_init(self, transport, **kwargs)

    def contact_transport(self, *args, **kwargs):
        kwargs.pop("transport", None)
        contact_init(self, transport, **kwargs)

    monkeypatch.setattr(FeishuApprovalClient, "__init__", approval_transport)
    monkeypatch.setattr(FeishuContactClient, "__init__", contact_transport)
    # Test delivery is deterministic; all job/lease/evidence/HR logic runs unchanged.
    monkeypatch.setattr(
        "modules.integration.tasks.execute_approval_execution_job_task.delay", lambda *a: None
    )

    def source(kind, instance, created):
        mapping = MAPPINGS[kind]
        person = people[kind]
        identity = identities[f"ou_e2e_{kind.lower()}"]
        date_field = {
            "PROBATION_CONVERSION": "conversion_date",
            "POSITION_TRANSFER": "effective_date",
            "RESIGNATION": "last_workday",
        }[kind]
        controls = [
            {"id": mapping.fields[date_field], "type": "date", "value": f"{today}T00:00:00+08:00"},
        ]
        if mapping.subject_widget_id:
            controls.append(
                {
                    "id": mapping.subject_widget_id,
                    "type": "contact",
                    "open_ids": [identity["open_id"]],
                    "value": [identity["user_id"]],
                }
            )
        if kind == "POSITION_TRANSFER":
            controls.extend(
                [
                    {"id": mapping.fields["application_type"], "type": "radioV2", "value": "调岗"},
                    {
                        "id": mapping.fields["department"],
                        "type": "radioV2",
                        "value": "验收部门选项",
                    },
                    {"id": mapping.fields["position"], "type": "radioV2", "value": "验收职位选项"},
                ]
            )
        remote[instance] = dict(
            instance_code=instance,
            approval_code=mapping.approval_code,
            status="APPROVED",
            reverted=False,
            open_id=identity["open_id"],
            serial_number=instance,
            start_time=str(int(created.timestamp() * 1000)),
            form=json.dumps(controls),
            comment_list=[{"comment": "PRIVATE-SYNTHETIC-HR-BODY"}],
        )
        row = event(r, instance=instance, approval_code=mapping.approval_code)
        services.enrich_approval_display(row.pk)
        assert person.employment_status == "EMPLOYED"
        return row

    old = source("PROBATION_CONVERSION", "HR-EXEC-OLD", timezone.now() - timedelta(days=2))
    old_snapshot = (old.status, old.transport, old.attempt_count, old.payload_hash)
    helpers = runner_helpers()
    port, _ = helpers.local_ports()
    origin = f"http://127.0.0.1:{port}"
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    assert pnpm, "pnpm is required"
    fixtures = tmp_path / "hr-execution-session.json"
    helpers.write_private_json(
        fixtures,
        dict(
            cookies=session_cookies(clients[0], settings),
            scopedCookies=session_cookies(clients[1], settings),
            deniedCookies=session_cookies(clients[2], settings),
            resignationCookies=session_cookies(clients[3], settings),
            configId=r.config.pk,
            personIds={key: person.pk for key, person in people.items()},
            departmentId=target_department.pk,
            positionId=target_position.pk,
            expiry=(timezone.now() + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M"),
        ),
    )
    environment = {
        **os.environ,
        "ERP_API_PROXY": live_server.url.replace("localhost", "127.0.0.1"),
        "HR_E2E_ORIGIN": origin,
        "HR_E2E_DATABASE": database,
        "HR_E2E_FIXTURES": str(fixtures),
    }

    def browser(phase):
        print(f"HR execution acceptance phase: {phase}", flush=True)
        result = subprocess.run(
            [
                pnpm,
                "--filter",
                "@mmos/e2e",
                "exec",
                "playwright",
                "test",
                "--config",
                "playwright.hr-execution.config.ts",
            ],
            cwd=ROOT,
            env={**environment, "HR_EXECUTION_E2E_PHASE": phase},
            timeout=150,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        output = result.stdout + result.stderr
        for client in clients:
            output = output.replace(client.session.session_key or "[none]", "[session redacted]")
        print(output)
        assert result.returncode == 0, f"Real HTTP HR execution browser phase {phase} failed"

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
            browser("configure")
            policy = ApprovalExecutionPolicy.objects.get(config=r.config)
            assert (
                policy.enabled
                and policy.started_at
                and policy.principal.has_usable_password() is False
            )
            assert policy.started_at > old.created_at
            assert services.queue_approval_execution_observation(old.pk) is None
            for kind in people:
                row = source(kind, f"HR-EXEC-{kind}", timezone.now() - timedelta(milliseconds=1))
                job = services.queue_approval_execution_observation(row.pk)
                assert job is not None
                services.execute_approval_execution_job(job.pk)
                job.refresh_from_db()
                assert job.state == ("WAITING" if kind == "RESIGNATION" else "APPLIED"), (
                    job.error_code
                )
                assert job.confirmed_event.transport == "API_CONFIRMED"
                duplicate = services.queue_approval_execution_observation(row.pk)
                assert duplicate.pk == job.pk
                services.execute_approval_execution_job(job.pk)
                row.refresh_from_db()
                assert row.status == "OBSERVED" and row.attempt_count == 0
            people["PROBATION_CONVERSION"].refresh_from_db()
            assert people["PROBATION_CONVERSION"].probation_status == "REGULAR"
            people["POSITION_TRANSFER"].refresh_from_db()
            assert people["POSITION_TRANSFER"].organization_id == target_department.pk
            assert people["POSITION_TRANSFER"].position_id == target_position.pk
            assignments["POSITION_TRANSFER"].refresh_from_db()
            assert assignments["POSITION_TRANSFER"].status == "CLOSED"
            browser("waiting")
            waiting = PersonnelChange.objects.get(person=people["RESIGNATION"])
            assert waiting.status == "WAITING" and waiting.access_cutoff_at == waiting.effective_at
            reads_before_due = len(external_reads)
            # Advance only this disposable test's clock to the accepted next-midnight plan.
            with monkeypatch.context() as clock:
                clock.setattr(timezone, "now", lambda: waiting.effective_at + timedelta(seconds=1))
                services.recover_approval_execution_jobs()
                resignation_job = ApprovalExecutionJob.objects.get(
                    policy=policy, instance_code="HR-EXEC-RESIGNATION"
                )
                services.execute_approval_execution_job(resignation_job.pk)
            waiting.refresh_from_db()
            resignation_user.refresh_from_db()
            assignments["RESIGNATION"].refresh_from_db()
            assert waiting.status == "APPLIED" and not resignation_user.is_active
            assert assignments["RESIGNATION"].status == "CLOSED"
            assert len(external_reads) > reads_before_due, (
                "Due execution must reread official Feishu detail"
            )
            browser("applied")
            old.refresh_from_db()
            assert (old.status, old.transport, old.attempt_count, old.payload_hash) == old_snapshot
            assert not ApprovalExecutionJob.objects.filter(instance_code=old.instance_code).exists()
            assert PersonnelChange.objects.count() == 3
            r.config.refresh_from_db()
            assert not r.config.approval_enabled and r.config.authority_mode == "INITIALIZING"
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
