"""Run real HTTP/browser acceptance against an exact, owned PostgreSQL database.

No production login endpoint is introduced. Only offline synthetic sessions are seeded.
"""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "apps" / "erp-server"


def local_ports():
    # Keep both reservations open until distinct free ports have been selected.
    with socket.socket() as frontend, socket.socket() as backend:
        frontend.bind(("127.0.0.1", 0))
        backend.bind(("127.0.0.1", 0))
        ports = frontend.getsockname()[1], backend.getsockname()[1]
        if {4175, 8080} & set(ports):
            raise RuntimeError("Refusing the user's frontend port")
        return ports


def require_postgresql18(connection):
    version = int(connection.execute("SHOW server_version_num").fetchone()[0])
    if not 180000 <= version < 190000:
        raise RuntimeError("Project E2E requires PostgreSQL 18")


def create_private_directory(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    set_current_owner(directory)


def set_current_owner(path):
    # Windows elevated tokens default to Administrators as owner even for 0700/
    # 0600 paths. Preserve the restricted DACL, but assign the actual user before
    # any session material is written. Failure must abort credential generation.
    if os.name == "nt":
        pwsh = shutil.which("pwsh")
        # Persist only the modified owner section. The Set-Acl provider also
        # requests audit permissions unavailable to ordinary local test runs.
        persist_owner = (
            "[System.IO.FileSystemAclExtensions]::SetAccessControl($item,$acl)"
            if pwsh
            else "$item.SetAccessControl($acl)"
        )
        subprocess.run(
            [
                pwsh or "powershell",
                "-NoProfile",
                "-Command",
                (
                    "$ErrorActionPreference='Stop'; "
                    "$item=Get-Item -LiteralPath $env:PROJECT_E2E_PRIVATE_PATH; "
                    "$acl=Get-Acl -LiteralPath $env:PROJECT_E2E_PRIVATE_PATH; "
                    "$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User; "
                    "$sidType=[System.Security.Principal.SecurityIdentifier]; "
                    "if($acl.GetOwner($sidType).Value -ne $sid.Value){"
                    "$acl.SetOwner($sid); "
                    "$full=[System.Security.AccessControl.FileSystemRights]::FullControl; "
                    "$rules=@($acl.GetAccessRules($true,$true,$sidType) | Where-Object {"
                    "$_.IdentityReference.Value -eq $sid.Value -and "
                    "$_.AccessControlType -eq 'Allow' -and "
                    "($_.FileSystemRights -band $full) -eq $full}); "
                    "if(-not $rules){"
                    "$inherit=if($item.PSIsContainer){'ContainerInherit,ObjectInherit'}"
                    "else{'None'}; "
                    "$rule=[System.Security.AccessControl.FileSystemAccessRule]::new("
                    "$sid,$full,$inherit,'None','Allow'); $acl.AddAccessRule($rule)}; "
                    f"{persist_owner}"
                    "}"
                ),
            ],
            env={
                **os.environ,
                "PROJECT_E2E_PRIVATE_PATH": str(path.resolve(strict=True)),
            },
            capture_output=True,
            text=True,
            check=True,
        )


def write_private_json(path, payload):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as stream:
        set_current_owner(path)
        json.dump(payload, stream)


def interrupted(signum, frame):
    raise KeyboardInterrupt


def seed(fixtures):
    from django.conf import settings
    from django.contrib.auth.models import Group, Permission
    from django.test import Client
    from django.utils import timezone
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import (
        AuthorizationBinding,
        FeishuIdentity,
        PermissionScope,
        RoleProfile,
        User,
    )
    from modules.iam.services import (
        initialize_pmo_policy,
        link_person,
        provision_access,
    )
    from modules.organization.models import Organization, Position

    database = settings.DATABASES["default"]["NAME"]
    if not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database) or fixtures.parent.name != database:
        raise RuntimeError("Seeding requires this runner's exact owned database")

    # Owned database fixture, not a production bootstrap or an authorization bypass.
    company = Organization.objects.create(
        organization_code="SYNTH-COMPANY",
        organization_name="合成公司",
        organization_type="COMPANY",
    )
    department = Organization.objects.create(
        organization_code="SYNTH-PMO",
        organization_name="合成PMO经营治理办公室",
        company=company,
        parent=company,
    )
    staff_department = Organization.objects.create(
        organization_code="SYNTH-STAFF",
        organization_name="合成业务部门",
        company=company,
        parent=company,
    )
    position = Position.objects.create(
        position_code="SYNTH-POSITION",
        position_name="合成治理专员",
        company=company,
    )

    for number, name in enumerate(
        ("合成成本岗位A", "合成缺失岗位", "合成零值岗位", "合成成本岗位A辅助"), 1
    ):
        Position.objects.create(
            position_code=f"SYNTH-COST-{number}", position_name=name, company=company
        )

    def ready_person(number, name, *, pmo=False):
        row = Person.objects.create(
            employee_no=number,
            name=name,
            company=company,
            organization=department if pmo else staff_department,
            position=position,
            employment_status="EMPLOYED",
            assignment_version=1,
        )
        EmploymentAssignment.objects.create(
            person=row,
            company=company,
            organization=row.organization,
            position=position,
            employment_type=row.employment_type,
            job_level=row.job_level,
            effective_from=timezone.localdate(),
            change_reason="隔离验收库中的明确任职",
        )
        return row

    roles = {
        "admin": ("合成管理员", "ERP Project Administrator"),
        "pmo": ("合成PMO", "ERP Project PMO"),
        "quotation_reviewer": ("合成独立报价PMO", "ERP Project PMO"),
        "historical_quote_pm": ("合成历史报价例外PM", "ERP Project PM"),
        "pm1": ("合成PM一", "ERP Project PM"),
        "pm2": ("合成PM二", "ERP Project PM"),
        "subproject_pm": ("合成子项目PM", "ERP Project PM"),
        "subproject_revoked": ("合成撤权子项目PM", "ERP Project PM"),
        "outsider": ("合成非项目人员", None),
        "permission_admin": ("合成权限管理员", None),
        "cost_summary_reader": ("合成岗位成本摘要读者", None),
        "recipient": ("合成细权接收人", None),
        "retained_recipient": ("合成账号审计接收人", None),
        "assignment_only": ("合成任职维护员", None),
        "organization_only": ("合成组织维护员", None),
        "financial_operator": ("合成独立财务人员", None),
        "validation_operator": ("合成延迟校验财务人员", None),
        "legacy_financial_source": ("合成旧财务来源人员", None),
        "return_operator": ("合成独立退回人员", None),
        "customer_return_operator": ("合成客户退回人员", None),
        "lifecycle_operator": ("合成阶段操作人员", None),
        "ledger_operator": ("合成独立台账人员", None),
        "output_pa": ("合成产出PA", "ERP Project PM"),
        "output_reviewer": ("合成独立补采审核员", None),
        "output_developer": ("合成直接补采人员", None),
        "output_source_only": ("合成来源配置员", None),
        "output_fact_only": ("合成产出读者", None),
        "group_config": ("合成建群配置员", None),
        "routing_config": ("合成审批配置员", None),
        "routing_reassign": ("合成独立改派员", None),
        "routing_reviewer": ("合成任务审核甲", None),
        "routing_replacement": ("合成任务审核乙", None),
        "group_revoked": ("合成撤权建群配置员", None),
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
        if role == "historical_quote_pm":
            # Named historical exception only. Default PM actors remain read-only.
            grant.user.user_permissions.add(
                Permission.objects.get(
                    content_type__app_label="annotation", codename="change_quotation"
                )
            )
        for app, codename in {
            "assignment_only": [("hr", "manage_assignment")],
            "organization_only": [("organization", "manage_structure")],
        }.get(role, []):
            grant.user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=codename)
            )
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
        person = ready_person(number, name, pmo=role in {"pmo", "quotation_reviewer"})
        link_person(administrator, user_id=grant.user.pk, person_id=person.pk)
        # Model an existing historical role, not a person's permission snapshot.
        # The ordinary GRANULAR UI recipient has no overlapping converted source.
        if role == "legacy_financial_source" or (
            role == "financial_operator" and os.environ["PROJECT_E2E_MODE"] == "LEGACY"
        ):
            finance_permissions = list(
                Permission.objects.filter(
                    content_type__app_label="annotation",
                    codename__in=(
                        "view_project",
                        # This synthetic historical source already had profit-file read.
                        # Quote read explicitly preserves it; no quote write is synthesized.
                        "view_quotation",
                        "view_settlement",
                        "manage_settlement",
                        "record_receipt",
                    ),
                )
            )
            assert len(finance_permissions) == 5
            historical_role = RoleProfile.objects.create(
                group=Group.objects.create(name=f"合成旧财务来源-{role}")
            )
            historical_role.permissions.set(finance_permissions)
            historical_binding = AuthorizationBinding.objects.create(
                role=historical_role,
                target_type="person",
                person=person,
                reason="既有明确财务来源合成夹具",
            )
            for permission in finance_permissions:
                PermissionScope.objects.create(
                    binding=historical_binding,
                    permission=permission,
                    scope="all",
                    reason="既有财务逐项全量范围",
                )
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
    pmo_role = RoleProfile.objects.create(group=Group.objects.create(name="合成PMO角色"))
    initialize_pmo_policy(department_id=department.pk, role_id=pmo_role.pk, actor=policy_admin)
    output["pmo"]["role_id"] = pmo_role.pk
    output["pmo"]["department_id"] = department.pk
    # Historical V1 must be exercised without downgrading a newly created V2 project.
    # Role selection fixtures exist only in the runner-owned disposable database.
    ready_person("ROLE-E2E", "合成角色人员")
    # This fixture exists only in the runner-owned disposable database.
    from modules.annotation.models import (
        Customer,
        Project,
        ProjectInitiationRequest,
        ProjectRequirement,
    )

    legacy_customer = Customer.objects.create(
        customer_code="SYNTH-V1",
        customer_name="合成旧流程客户",
        customer_full_name="合成旧流程客户有限公司",
        taxpayer_id="SYNTHETIC-V1-TAX",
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
    output_requirement = ProjectRequirement.objects.create(
        name="合成产出来源需求",
        customer=legacy_customer,
        status="AVAILABLE",
        is_legacy=False,
    )
    output_project = Project.objects.create(
        project_code="SYNTH-OUTPUT-SOURCE",
        project_name="合成产出来源项目",
        customer=legacy_customer,
        requirement=output_requirement,
        pm_id=output["pm1"]["person_id"],
        status="OPERATING",
        is_legacy=False,
        commercial_workflow_version=2,
        started_on=timezone.localdate(),
    )
    output_project.role_assignments.create(role="PA", person_id=output["output_pa"]["person_id"])
    ProjectInitiationRequest.objects.create(
        project=output_project,
        requirement=output_requirement,
        responsible_pm_id=output["pm1"]["person_id"],
        actor_id=output["pm1"]["user_id"],
        status="APPROVED",
        snapshot={"project_name": output_project.project_name},
    )
    output["output_source_project"] = {
        "id": output_project.pk,
        "name": output_project.project_name,
        "code": output_project.project_code,
    }
    # Historical V1 scenarios keep their original domain flow. They never
    # downgrade a project created by today's V2 approval/quotation workflow.
    output["legacy_granular_projects"] = []
    for index, status in enumerate(("OPERATING", "OPERATING", "QUOTING", "QUOTING")):
        requirement = ProjectRequirement.objects.create(
            name=f"合成历史细权需求-{index}",
            customer=legacy_customer,
            status="AVAILABLE",
            is_legacy=False,
        )
        project = Project.objects.create(
            project_code=f"SYNTH-V1-GRANULAR-{index}",
            project_name=f"合成历史细权项目-{index}",
            customer=legacy_customer,
            requirement=requirement,
            pm_id=output["pm1"]["person_id"],
            status=status,
            is_legacy=False,
            commercial_workflow_version=1,
            started_on=timezone.localdate() if status == "OPERATING" else None,
        )
        ProjectInitiationRequest.objects.create(
            project=project,
            requirement=requirement,
            responsible_pm_id=output["pm1"]["person_id"],
            actor_id=output["pm1"]["user_id"],
            status="APPROVED",
            snapshot={"project_name": project.project_name},
        )
        output["legacy_granular_projects"].append(project.pk)
    from modules.audit.models import AuditEvent

    AuditEvent.objects.create(action="logout", actor_id=output["retained_recipient"]["user_id"])
    AuditEvent.objects.create(
        action="logout",
        actor_id=output["pm2"]["user_id"],
        target_user_id=output["retained_recipient"]["user_id"],
    )
    if os.environ["PROJECT_E2E_MODE"] == "GRANULAR":
        from modules.iam.services import (
            apply_permission_conversion,
            preview_permission_conversion,
        )

        preview = preview_permission_conversion(policy_admin)
        assert not preview["blocked_reasons"], preview["blocked_reasons"]
        # 仅未映射的独立新动作仍待接入；公开转换服务继续自行阻止未接入映射目标。
        assert set(preview["pending_integrations"]) == {
            "integration.confirm_writeback",
            "integration.retry_sync",
        }
        converted = apply_permission_conversion(
            policy_admin,
            preview_token=preview["preview_token"],
            reason="隔离合成验收切换",
        )
        assert converted["mode"] == "GRANULAR"
        print("Signed public conversion completed on owned synthetic database", flush=True)
        summary_permission = Permission.objects.get(
            content_type__app_label="payroll", codename="view_current_position_costs"
        )
        summary_role = RoleProfile.objects.create(
            group=Group.objects.create(name="合成成本摘要角色")
        )
        summary_role.permissions.add(summary_permission)
        summary_binding = AuthorizationBinding.objects.create(
            role=summary_role,
            target_type="person",
            person_id=output["cost_summary_reader"]["person_id"],
            reason="隔离成本摘要验收",
        )
        PermissionScope.objects.create(
            binding=summary_binding,
            permission=summary_permission,
            scope="all",
            reason="隔离成本摘要验收",
        )
    from datetime import timedelta

    from modules.integration.dto.project_tables import OUTPUT_COLUMNS

    collection_requirement = ProjectRequirement.objects.create(
        name="合成产出采集需求",
        customer=legacy_customer,
        status="AVAILABLE",
        is_legacy=False,
    )
    collection_project = Project.objects.create(
        project_code="SYNTH-OUTPUT-COLLECTION",
        project_name="合成产出采集与补采项目",
        customer=legacy_customer,
        requirement=collection_requirement,
        pm_id=output["pm1"]["person_id"],
        status="OPERATING",
        is_legacy=False,
        commercial_workflow_version=2,
        started_on=timezone.localdate(),
    )
    collection_project.role_assignments.create(
        role="PA", person_id=output["output_pa"]["person_id"]
    )
    ProjectInitiationRequest.objects.create(
        project=collection_project,
        requirement=collection_requirement,
        responsible_pm_id=output["pm1"]["person_id"],
        actor_id=output["pm1"]["user_id"],
        status="APPROVED",
        snapshot={"project_name": collection_project.project_name},
    )
    today = timezone.localdate()
    old = today - timedelta(days=30)

    def record(key, day, name, quantity, *, employee="", person_type="外部", work="标注"):
        return {
            "record_id": key,
            "fields": {
                "工号": employee,
                "姓名": name,
                "人员类型": person_type,
                "项目标识": collection_project.project_code,
                "日期": day.isoformat(),
                "工作类型": work,
                "产出量": quantity,
                "有效产出量": quantity,
                "确认状态": "待确认",
            },
        }

    protocol = {
        "resource": [
            "syntheticOutputApp",
            "syntheticOutputTable",
            "syntheticOutputView",
        ],
        "headers": list(OUTPUT_COLUMNS),
        "records": [
            record(
                "syntheticInternal",
                today,
                "合成PM一",
                "5",
                employee="SYNTH-PM1",
                person_type="内部",
            ),
            record("syntheticExternal", today, "合成外部人员", "7"),
            record("syntheticDelete", today, "合成待删除人员", "2"),
            record("syntheticForbidden", today, "合成受限人员", "3"),
            record("syntheticSummary", today, "", "17", person_type="项目汇总", work=""),
            record("syntheticInvalid", today, "合成异常人员", "invalid"),
            record("syntheticOld", old, "合成外部人员", "11"),
        ],
        "record_reads": 0,
    }
    protocol_path = fixtures.parent / "output-protocol.json"
    write_private_json(protocol_path, protocol)
    output["output_collection_project"] = {
        "id": collection_project.pk,
        "code": collection_project.project_code,
        "today": today.isoformat(),
        "old": old.isoformat(),
        "protocol_path": str(protocol_path),
        "table_url": "https://synthetic.feishu.cn/base/syntheticOutputApp?table=syntheticOutputTable&view=syntheticOutputView",
    }
    workspace_requirement = ProjectRequirement.objects.create(
        name="合成作业页面需求",
        customer=legacy_customer,
        status="AVAILABLE",
        is_legacy=False,
    )
    workspace_project = Project.objects.create(
        project_code="SYNTH-OUTPUT-WORKSPACE",
        project_name="合成产出出勤作业项目",
        customer=legacy_customer,
        requirement=workspace_requirement,
        pm_id=output["pm1"]["person_id"],
        status="OPERATING",
        is_legacy=False,
        commercial_workflow_version=2,
        started_on=timezone.localdate(),
    )
    workspace_project.role_assignments.create(role="PA", person_id=output["output_pa"]["person_id"])
    output["output_workspace_project"] = {
        **output["output_collection_project"],
        "id": workspace_project.pk,
        "code": workspace_project.project_code,
    }
    # Credentials stay only in ignored temporary files, never stdout or test traces.
    write_private_json(fixtures, output)


def require_local_environment():
    if os.environ.get("PROJECT_E2E_FLOW_REVISION", "1") not in {"1", "7"}:
        raise SystemExit("PROJECT_E2E_FLOW_REVISION must be 1 or 7")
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


def main(mode, arguments, *, partition=None):
    require_local_environment()
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not pnpm:
        raise SystemExit("pnpm is required")

    signal.signal(signal.SIGTERM, interrupted)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, interrupted)
    dbname = "erp_e2e_" + uuid.uuid4().hex
    frontend_port, backend_port = local_ports()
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
    media = directory / "media"
    ownership = {
        "database": dbname,
        "runner_pid": os.getpid(),
        "frontend_port": frontend_port,
        "backend_port": backend_port,
        "browser_partition": partition,
    }
    marker.write_text(json.dumps(ownership), encoding="utf-8")
    owned = False
    child = None
    try:
        create_private_directory(media)
        with psycopg.connect(**parameters, autocommit=True) as connection:
            require_postgresql18(connection)
            print(
                "Verified local PostgreSQL 18 before owned database creation",
                flush=True,
            )
            if connection.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
            ).fetchone():
                raise RuntimeError("Refusing an existing database")
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
            owned = True
        print(f"Created isolated database: {dbname}", flush=True)
        os.environ.update(
            {
                "POSTGRES_DB": dbname,
                "POSTGRES_HOST": parameters["host"],
                "DJANGO_SETTINGS_MODULE": "project_e2e_settings",
                "DJANGO_SECRET_KEY": uuid.uuid4().hex + uuid.uuid4().hex,
                "TOS_ENABLED": "false",
                "TOS_CONFIG_FILE": "",
                "PROJECT_E2E_FIXTURES": str(fixtures),
                "PROJECT_E2E_ARCHIVE_MEDIA_ROOT": str(media),
                "PROJECT_E2E_RUNNER_PID": str(os.getpid()),
                "PROJECT_E2E_GROUP_PROTOCOL": str(directory / "group-protocol.json"),
                "PROJECT_E2E_OUTPUT_PROTOCOL": str(directory / "output-protocol.json"),
                "PROJECT_E2E_ATTENDANCE_PROTOCOL": str(directory / "attendance-protocol.json"),
                "PROJECT_E2E_ATTENDANCE_CLOCK": str(directory / "attendance-clock.json"),
                "PROJECT_E2E_FRONTEND_PORT": str(frontend_port),
                "PROJECT_E2E_BACKEND_PORT": str(backend_port),
                "PROJECT_E2E_MODE": mode,
                "PYTHONPATH": os.pathsep.join(
                    [
                        str(ROOT / "tests" / "e2e" / "project-settings"),
                        str(BACKEND / "src"),
                    ]
                ),
            }
        )
        if any(
            Path(argument.replace("\\", "/")).name
            in {"finance-approvals.spec.ts", "finance-cash.spec.ts"}
            for argument in arguments
        ):
            os.environ["PROJECT_E2E_FINANCE_APPROVALS"] = "1"
        else:
            os.environ.pop("PROJECT_E2E_FINANCE_APPROVALS", None)
        os.environ.pop("NO_COLOR", None)
        write_private_json(directory / "attendance-clock.json", {})
        sys.path[:0] = os.environ["PYTHONPATH"].split(os.pathsep)
        import django

        django.setup()
        from django.core.management import call_command
        from django.db import connections

        call_command("migrate", interactive=False, verbosity=0)
        from django.contrib.auth.models import Group, Permission
        from modules.iam.models import (
            AuthorizationBinding,
            BusinessPermissionCutover,
            PermissionScope,
            RoleProfile,
        )
        from modules.iam.permission_catalog import BUSINESS_CATALOG
        from modules.iam.use_cases.permission_conversion import converter_coverage

        assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
        assert len(BUSINESS_CATALOG) == 156
        coverage = converter_coverage()
        assert not coverage["missing_operations"], coverage["missing_operations"]
        assert len(coverage["implemented_operations"]) == 92
        assert len(coverage["manual_only_operations"]) == 64
        assert coverage["version"] == "attendance-month-manual-grants.v16"
        assert {
            "annotation.request_quotation_amendment",
            "annotation.review_quotation_amendment",
            "annotation.apply_quotation_amendment",
            "annotation.adjust_quotation_history",
            "annotation.resolve_quotation_adjustment",
        } <= set(coverage["implemented_operations"])
        # 查询已经接入，仍必须显式授权，不能加入历史权限自动转换。
        assert "integration.view_approval_events" in coverage["manual_only_operations"]
        assert set(coverage["manual_only_operations"]) == {
            "annotation.view_project_incentive_plans",
            "annotation.view_project_incentive_sensitive_attachments",
            "annotation.link_project_incentive_plans",
            "integration.manage_project_incentive_sync",
            "integration.retry_project_incentive_sync",
            "annotation.configure_output_person_types",
            "annotation.view_customer_contacts",
            "annotation.manage_customer_contacts",
            "annotation.view_customer_visits",
            "annotation.manage_customer_visits",
            "annotation.manage_project_customers",
            "payroll.view_position_costs",
            "payroll.view_current_position_costs",
            "payroll.create_position_costs",
            "payroll.change_position_costs",
            "payroll.delete_position_costs",
            "payroll.import_position_costs",
            "payroll.retry_position_cost_recalculation",
            "annotation.view_contracts",
            "integration.configure_contract_sources",
            "integration.sync_contracts",
            "integration.retry_contract_sync",
            "integration.view_contract_sync",
            "integration.view_finance_approval",
            "integration.read_finance_approval",
            "annotation.view_project_signing",
            "annotation.manage_project_signing",
            "approval.configure_project_approval",
            "approval.reassign_project_approval",
            "annotation.bypass_quotation_review",
            "annotation.assign_application_pm",
            "integration.configure_project_groups",
            "integration.configure_hr_approvals",
            "annotation.create_subproject",
            "annotation.view_monthly_attendance",
            "annotation.submit_monthly_attendance",
            "annotation.review_monthly_attendance",
            "annotation.manage_attendance_scope",
            "annotation.view_attendance_month_summary",
            "annotation.reconcile_attendance_duplicates",
            "annotation.view_project_output_configuration",
            "annotation.view_project_output",
            "annotation.sync_project_output",
            "annotation.review_project_output_backfill",
            "annotation.bypass_project_output_backfill",
            "organization.view_companies",
            "organization.create_company",
            "organization.edit_company",
            "organization.set_company_status",
            "integration.view_sync",
            "integration.manage_mapping",
            "integration.preview_sync",
            "integration.confirm_import",
            "integration.confirm_writeback",
            "integration.retry_sync",
            "integration.view_approval_events",
            "iam.provision_directory_accounts",
            "annotation.view_operating_reports",
            "annotation.submit_operating_reports",
            "annotation.comment_operating_reports",
            "annotation.view_operating_finance",
            "annotation.manage_operating_sources",
            "annotation.view_cash_journal",
            "annotation.manage_cash_journal",
        }
        assert set(coverage["implemented_operations"]) | set(
            coverage["manual_only_operations"]
        ) == set(BUSINESS_CATALOG)
        pending = {
            "integration.confirm_writeback",
            "integration.retry_sync",
        }
        assert all(
            row.integration_status == ("pending" if code in pending else "integrated")
            for code, row in BUSINESS_CATALOG.items()
        )
        assert all(
            Permission.objects.filter(
                content_type__app_label=code.split(".")[0], codename=code.split(".")[1]
            ).count()
            == 1
            for code in BUSINESS_CATALOG
        )
        assert (
            AuthorizationBinding.objects.count()
            == PermissionScope.objects.count()
            == RoleProfile.objects.count()
            == Group.objects.count()
            == 0
        )
        print(
            f"Fresh migrated origin: default LEGACY, exact catalog {len(BUSINESS_CATALOG)} "
            f"({len(coverage['manual_only_operations'])} manual-only, {len(pending)} pending), "
            "no generated roles/bindings/scopes",
            flush=True,
        )
        call_command("check")
        call_command("makemigrations", check=True, dry_run=True, verbosity=1)
        call_command("initialize_project_roles", verbosity=0)
        sys.stdout.flush()
        from django.test import override_settings

        # Historical fixtures preserve their original contract in both runtime modes.
        with override_settings(PROJECT_FLOW_REVISION=1):
            seed(fixtures)
            from attendance_fixture import seed as seed_attendance

            seed_attendance(fixtures, write_private_json)
            from subproject_fixture import seed as seed_subprojects

            seed_subprojects(fixtures)
            from group_fixture import seed as seed_groups

            seed_groups(fixtures, write_private_json)
            from routing_fixture import seed as seed_routing

            seed_routing(fixtures)
            if any(
                Path(argument.replace("\\", "/")).name == "seven-confirmed-bugs.spec.ts"
                for argument in arguments
            ):
                from seven_bugs_fixture import seed as seed_seven_bugs

                seed_seven_bugs(fixtures)
            if any(
                Path(argument.replace("\\", "/")).name == "contracts.spec.ts"
                for argument in arguments
            ):
                from contract_fixture import seed as seed_contracts

                seed_contracts(fixtures)
            if os.environ.get("PROJECT_E2E_FINANCE_APPROVALS") == "1":
                from finance_approval_fixture import seed as seed_finance_approvals

                seed_finance_approvals(fixtures)
            if any(
                Path(argument.replace("\\", "/")).name == "finance-cash.spec.ts"
                for argument in arguments
            ):
                from finance_cash_fixture import seed as seed_finance_cash

                seed_finance_cash(fixtures)
        connections.close_all()
        command = [
            pnpm,
            "--filter",
            "@mmos/e2e",
            "exec",
            "playwright",
            "test",
            "--config",
            "playwright.project.config.ts",
            *arguments,
        ]
        if partition and partition_needs_collection(arguments):
            # Collection runs only after the normal owned DB/fixture/PID guards.
            environment = os.environ.copy()
            for key in (
                "PLAYWRIGHT_JSON_OUTPUT_DIR",
                "PLAYWRIGHT_JSON_OUTPUT_NAME",
                "PLAYWRIGHT_JSON_OUTPUT_FILE",
            ):
                environment.pop(key, None)
            discovery = subprocess.run(
                [*command, "--list", "--reporter=json", "--pass-with-no-tests"],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if discovery.returncode:
                print(discovery.stdout, discovery.stderr, flush=True)
                return discovery.returncode
            if not collected_tests(json.loads(discovery.stdout).get("suites", [])):
                print(f"No selected tests in owned {partition} partition", flush=True)
                return 5  # Private sentinel; a failed test is never treated as empty.
        child = subprocess.Popen(
            command,
            cwd=ROOT,
            start_new_session=os.name != "nt",
        )
        marker.write_text(
            json.dumps({**ownership, "child_pid": child.pid}),
            encoding="utf-8",
        )
        return child.wait()
    finally:
        # Erase credentials even if process or database cleanup subsequently fails.
        fixtures.unlink(missing_ok=True)
        (directory / "output-protocol.json").unlink(missing_ok=True)
        (directory / "group-protocol.json").unlink(missing_ok=True)
        (directory / "attendance-protocol.json").unlink(missing_ok=True)
        (directory / "attendance-clock.json").unlink(missing_ok=True)
        (directory / "seven-empty.xlsx").unlink(missing_ok=True)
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
                assert re.fullmatch(r"erp_e2e_[0-9a-f]{32}", dbname)
                assert directory.name == dbname
                assert connection.execute(
                    "SELECT pg_get_userbyid(datdba) = current_user "
                    "FROM pg_database WHERE datname = %s",
                    [dbname],
                ).fetchone() == (True,)
                connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(dbname))
                )
                assert not connection.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s", [dbname]
                ).fetchone()
            print(f"Removed owned database: {dbname} (verified absent)", flush=True)
        marker.unlink(missing_ok=True)
        if media.exists():
            if media.is_symlink() or media.resolve().parent != directory.resolve():
                raise RuntimeError("Refusing media cleanup outside the owned E2E directory")
            shutil.rmtree(media)
        directory.rmdir()


def browser_partitions(mode, arguments):
    """Exact selectors avoid extra work; broader selectors split conservatively."""
    if os.environ.get("PROJECT_E2E_FLOW_REVISION", "1") == "7":
        return (None,)
    files = {Path(argument.replace("\\", "/")).name for argument in arguments}
    policy = "pmo-quotation-policy.spec.ts"
    if not arguments or partition_needs_collection(arguments):
        return ("quotation-policy", *_compatibility_partitions(mode, arguments))
    if policy in files:
        remaining = [
            argument for argument in arguments if Path(argument.replace("\\", "/")).name != policy
        ]
        if not remaining:
            return ("quotation-policy",)
        partitions = _compatibility_partitions(mode, remaining)
        return (
            "quotation-policy",
            *("remaining" if item is None else item for item in partitions),
        )
    return _compatibility_partitions(mode, arguments)


def _compatibility_partitions(mode, arguments):
    if mode == "GRANULAR":
        # Published singleton routing policies must not reach compatibility specs.
        if not arguments or partition_needs_collection(arguments):
            return ("routing", "remaining")
        files = {Path(argument.replace("\\", "/")).name for argument in arguments}
        if "approval-routing.spec.ts" not in files:
            return (None,)
        return ("routing",) if files == {"approval-routing.spec.ts"} else ("routing", "remaining")
    if mode != "LEGACY":
        return (None,)
    if partition_needs_collection(arguments):
        return ("workflow", "remaining")
    files = {Path(argument.replace("\\", "/")).name for argument in arguments}
    if files and not {"project-groups.spec.ts", "project-workflow.spec.ts"} <= files:
        return (None,)
    return ("workflow", "remaining")


def partition_needs_collection(arguments):
    # Preserve arbitrary filters without reimplementing the Playwright CLI parser.
    return any(not re.fullmatch(r"(?:.*[/\\])?[\w-]+\.spec\.ts", arg) for arg in arguments)


def collected_tests(suites):
    return sum(
        len(suite.get("specs", [])) + collected_tests(suite.get("suites", [])) for suite in suites
    )


def wait_runner(mode, arguments, *, environment=None):
    signal.signal(signal.SIGTERM, interrupted)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, interrupted)
    child = subprocess.Popen(
        [sys.executable, __file__, "--mode", mode, *arguments],
        env=environment,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    try:
        return child.wait()
    finally:
        if child.poll() is None:
            # Ask this exact child runner to enter its credential/database finally block.
            child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
            child.wait(timeout=30)


def run_mode(mode, arguments):
    require_local_environment()
    partition = os.environ.get("PROJECT_E2E_BROWSER_PARTITION")
    if partition:
        permitted = {
            "LEGACY": {"quotation-policy", "workflow", "remaining"},
            "GRANULAR": {"quotation-policy", "routing", "remaining"},
        }
        if partition not in permitted.get(mode, set()):
            raise SystemExit("Invalid private browser partition")
        # main still performs every ownership/database/fixture/runtime guard.
        return main(mode, arguments, partition=partition)
    partitions = browser_partitions(mode, arguments)
    if partitions == (None,):
        return main(mode, arguments)
    results = []
    for partition in partitions:
        environment = os.environ.copy()
        environment["PROJECT_E2E_BROWSER_PARTITION"] = partition
        print(f"Running {mode} {partition} partition in its own database", flush=True)
        results.append(wait_runner(mode, arguments, environment=environment))
    nonempty = [result for result in results if result != 5]
    if not nonempty:
        return 0 if "--pass-with-no-tests" in arguments else 1
    return next((result for result in nonempty if result), 0)


def run_modes(arguments):
    results = [wait_runner(mode, arguments) for mode in ("LEGACY", "GRANULAR")]
    return next((result for result in results if result), 0)


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if "--mode" in arguments:
        index = arguments.index("--mode")
        mode = arguments[index + 1].upper()
        if mode not in {"LEGACY", "GRANULAR"}:
            raise SystemExit("--mode must be LEGACY or GRANULAR")
        del arguments[index : index + 2]
        sys.exit(run_mode(mode, arguments))
    # Separate processes preserve independent Django settings and full migration graphs.
    sys.exit(run_modes(arguments))
