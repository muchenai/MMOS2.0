"""Run real HTTP/browser acceptance against an exact, owned PostgreSQL database.

No production login endpoint is introduced. Only offline synthetic sessions are seeded.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "apps" / "erp-server"


def create_private_directory(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)


def write_private_json(path, payload):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as stream:
        json.dump(payload, stream)


def seed(fixtures):
    from django.conf import settings
    from django.contrib.auth.models import Group
    from django.test import Client
    from modules.hr.models import Person
    from modules.hr.services import change_primary_assignment
    from modules.iam.models import FeishuIdentity, RoleProfile, User
    from modules.iam.services import (
        initialize_pmo_policy,
        link_person,
        provision_access,
    )
    from modules.organization.services import save_organization, save_position

    roles = {
        "admin": ("合成管理员", "ERP Project Administrator"),
        "pmo": ("合成PMO", "ERP Project PMO"),
        "pm1": ("合成PM一", "ERP Project PM"),
        "pm2": ("合成PM二", "ERP Project PM"),
        "outsider": ("合成非项目人员", None),
        "permission_admin": ("合成权限管理员", None),
    }
    output = {}
    administrator = None
    for role, (name, group) in roles.items():
        number = f"SYNTH-{role.upper()}"
        grant = provision_access(
            tenant_key="synthetic-project-tenant", employee_no=number, display_name=name
        )
        if group:
            grant.user.groups.add(Group.objects.get(name=group))
        assert not grant.user.is_superuser
        # Only this runner's disposable database receives a synthetic superuser.
        if role == "permission_admin":
            grant.user.is_superuser = True
            grant.user.save(update_fields=["is_superuser"])
        if role == "admin":
            administrator = grant.user
        identity = FeishuIdentity.objects.create(
            user=grant.user,
            app_id=settings.FEISHU_CLIENT_ID,
            tenant_key="synthetic-project-tenant",
            open_id=f"synthetic-open-{role}",
            employee_no=number,
        )
        person = Person.objects.create(employee_no=number, name=name)
        link_person(administrator, user_id=grant.user.pk, person_id=person.pk)
        client = Client()
        client.force_login(grant.user)
        session = client.session
        session["iam_identity_id"] = identity.pk
        session["iam_auth_version"] = grant.user.auth_version
        session.save()
        output[role] = {
            "person_id": person.pk,
            "user_id": grant.user.pk,
            "storage": {
                "cookies": [
                    {
                        "name": settings.SESSION_COOKIE_NAME,
                        "value": session.session_key,
                        "domain": "127.0.0.1",
                        "path": "/",
                        "expires": -1,
                        "httpOnly": True,
                        "secure": False,
                        "sameSite": "Lax",
                    }
                ],
                "origins": [],
            },
        }
    policy_admin = User.objects.get(pk=output["permission_admin"]["user_id"])
    department = save_organization(
        policy_admin,
        {
            "organization_name": "合成PMO经营治理办公室",
            "parent_id": None,
            "status": "ACTIVE",
        },
    )
    position = save_position(
        policy_admin,
        {
            "position_name": "合成治理专员",
            "organization_id": department.pk,
            "status": "ACTIVE",
        },
    )
    change_primary_assignment(
        policy_admin,
        output["pmo"]["person_id"],
        department.pk,
        position.pk,
        None,
        "隔离验收数据库中的PMO任职",
    )
    pmo_role = RoleProfile.objects.create(
        group=Group.objects.create(name="合成PMO角色")
    )
    initialize_pmo_policy(
        department_id=department.pk, role_id=pmo_role.pk, actor=policy_admin
    )
    output["pmo"]["role_id"] = pmo_role.pk
    output["pmo"]["department_id"] = department.pk
    # Historical V1 must be exercised without downgrading a newly created V2 project.
    # Role selection fixtures exist only in the runner-owned disposable database.
    Person.objects.create(
        employee_no="ROLE-E2E", name="合成角色人员", employment_status="EMPLOYED"
    )
    # This fixture exists only in the runner-owned disposable database.
    from django.utils import timezone
    from modules.annotation.models import (
        Customer,
        Project,
        ProjectInitiationRequest,
        ProjectRequirement,
    )

    legacy_customer = Customer.objects.create(
        customer_code="SYNTH-V1",
        customer_name="合成旧流程客户",
        project_prefix="SYNTHV1",
    )
    legacy_requirement = ProjectRequirement.objects.create(
        name="合成旧流程需求",
        customer=legacy_customer,
        status="AVAILABLE",
        is_legacy=False,
    )
    legacy_project = Project.objects.create(
        project_code="SYNTH-V1-SETTLEMENT",
        project_name="合成旧流程分期结算",
        customer=legacy_customer,
        requirement=legacy_requirement,
        pm_id=output["pm1"]["person_id"],
        status="OPERATING",
        is_legacy=False,
        commercial_workflow_version=1,
        started_on=timezone.localdate(),
    )
    ProjectInitiationRequest.objects.create(
        project=legacy_project,
        requirement=legacy_requirement,
        responsible_pm_id=output["pm1"]["person_id"],
        actor_id=output["pm1"]["user_id"],
        status="APPROVED",
        snapshot={"project_name": legacy_project.project_name},
    )
    output["legacy_settlement_project"] = {
        "id": legacy_project.pk,
        "name": legacy_project.project_name,
    }
    # Credentials stay only in ignored temporary files, never stdout or test traces.
    write_private_json(fixtures, output)


def main():
    if os.environ.get("E2E_BASE_URL"):
        raise SystemExit(
            "Project E2E is local-only; unset E2E_BASE_URL. Use test:e2e for deployed smoke."
        )
    if os.environ.get("POSTGRES_HOST", "127.0.0.1") not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise SystemExit("Project E2E accepts a local PostgreSQL server only")
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        raise SystemExit("pnpm is required")

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    dbname = "erp_e2e_" + uuid.uuid4().hex
    parameters = {
        "dbname": "postgres",
        "user": os.environ.get("POSTGRES_USER", "enterprise_erp"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change-me"),
        "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "port": os.environ.get("POSTGRES_PORT", "5432"),
        "connect_timeout": 5,
    }
    directory = ROOT / ".tmp" / dbname
    create_private_directory(directory)
    fixtures = directory / "sessions.json"
    marker = directory / "owner.json"
    marker.write_text(
        json.dumps({"database": dbname, "runner_pid": os.getpid()}), encoding="utf-8"
    )
    owned = False
    child = None
    try:
        with psycopg.connect(**parameters, autocommit=True) as connection:
            if connection.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
            ).fetchone():
                raise RuntimeError("Refusing an existing database")
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname))
            )
            owned = True
        print(f"Created isolated database: {dbname}", flush=True)
        os.environ.update(
            {
                "POSTGRES_DB": dbname,
                "POSTGRES_HOST": parameters["host"],
                "DJANGO_SETTINGS_MODULE": "project_e2e_settings",
                "DJANGO_SECRET_KEY": uuid.uuid4().hex + uuid.uuid4().hex,
                "TOS_ENABLED": "false",
                "PROJECT_E2E_FIXTURES": str(fixtures),
                "PYTHONPATH": os.pathsep.join(
                    [
                        str(ROOT / "tests" / "e2e" / "project-settings"),
                        str(BACKEND / "src"),
                    ]
                ),
            }
        )
        os.environ.pop("NO_COLOR", None)
        sys.path[:0] = os.environ["PYTHONPATH"].split(os.pathsep)
        import django

        django.setup()
        from django.core.management import call_command
        from django.db import connections

        call_command("migrate", interactive=False, verbosity=0)
        call_command("initialize_project_roles", verbosity=0)
        sys.stdout.flush()
        seed(fixtures)
        connections.close_all()
        child = subprocess.Popen(
            [
                pnpm,
                "--filter",
                "@mmos/e2e",
                "exec",
                "playwright",
                "test",
                "--config",
                "playwright.project.config.ts",
                *sys.argv[1:],
            ],
            cwd=ROOT,
            start_new_session=os.name != "nt",
        )
        marker.write_text(
            json.dumps(
                {"database": dbname, "runner_pid": os.getpid(), "child_pid": child.pid}
            ),
            encoding="utf-8",
        )
        return child.wait()
    finally:
        # Erase credentials even if process or database cleanup subsequently fails.
        fixtures.unlink(missing_ok=True)
        if child and child.poll() is None:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                os.killpg(child.pid, signal.SIGTERM)
            child.wait(timeout=20)
        if "django.db" in sys.modules:
            from django.db import connections

            connections.close_all()
        if owned:
            with psycopg.connect(**parameters, autocommit=True) as connection:
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(dbname)
                    )
                )
                assert not connection.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                ).fetchone()
            print(f"Removed owned database: {dbname} (verified absent)", flush=True)
        marker.unlink(missing_ok=True)
        directory.rmdir()


if __name__ == "__main__":
    sys.exit(main())
