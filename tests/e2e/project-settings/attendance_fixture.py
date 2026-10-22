"""Synthetic roster seed and module clock hooks restricted to exact runner-owned DB."""

import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from attendance_clock import owned_path
from django.apps import AppConfig


class AttendanceE2EConfig(AppConfig):
    name = "attendance_fixture"
    label = "attendance_e2e_fixture"

    def ready(self):
        from attendance_clock import install

        install()


def seed(fixtures, write_private_json):
    from django.conf import settings
    from django.test import Client
    from modules.annotation.models import (
        Customer,
        ExternalWorkSubject,
        Project,
        ProjectMember,
        ProjectRequirement,
    )
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import FeishuIdentity, User
    from modules.iam.services import link_person, provision_access

    database = settings.DATABASES["default"]["NAME"]
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or fixtures.resolve().parent.name != database
        or fixtures.name != "sessions.json"
    ):
        raise RuntimeError("Attendance seed requires exact owned sessions fixture")
    owned_path("PROJECT_E2E_ATTENDANCE_CLOCK", "attendance-clock.json")
    output = json.loads(fixtures.read_text(encoding="utf-8"))
    pm = Person.objects.get(pk=output["pm1"]["person_id"])
    pa = Person.objects.get(pk=output["output_pa"]["person_id"])
    admin = User.objects.get(pk=output["permission_admin"]["user_id"])
    grant = provision_access(
        tenant_key="synthetic-project-tenant",
        employee_no="SYNTH-ATTENDANCE-HR",
        display_name="合成出勤HR",
    )
    person = Person.objects.create(
        employee_no="SYNTH-ATTENDANCE-HR",
        name="合成出勤HR",
        company=pm.company,
        organization=pm.organization,
        position=pm.position,
        employment_status="EMPLOYED",
        assignment_version=1,
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=person.company,
        organization=person.organization,
        position=person.position,
        effective_from=date(2026, 1, 1),
        change_reason="隔离合成出勤任职",
    )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key="synthetic-project-tenant",
        open_id="synthetic-attendance-hr",
        employee_no=person.employee_no,
    )
    link_person(admin, user_id=grant.user.pk, person_id=person.pk)
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    output["attendance_hr"] = {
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
    customer = Customer.objects.get(customer_code="SYNTH-V1")

    def attendance_project(code, name):
        requirement = ProjectRequirement.objects.create(
            name=name + "需求", customer=customer, status="AVAILABLE", is_legacy=False
        )
        result = Project.objects.create(
            project_code=code,
            project_name=name,
            customer=customer,
            requirement=requirement,
            pm=pm,
            status="OPERATING",
            is_legacy=False,
            commercial_workflow_version=2,
            started_on=date(2026, 1, 1),
        )
        result.role_assignments.create(role="PA", person=pa)
        for member, role in ((pm, "PM"), (pa, "PA")):
            ProjectMember.objects.create(
                project=result,
                member_type="INTERNAL",
                person=member,
                project_role=role,
                work_type="ANNOTATION",
                status="ACTIVE",
                name_snapshot=member.name,
                employee_no_snapshot=member.employee_no,
                joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
            )
        return result

    project = attendance_project("SYNTH-ATTENDANCE", "合成月度出勤项目")
    workspace_project = attendance_project("SYNTH-ATTENDANCE-WORKSPACE", "合成出勤作业项目")
    batch_a = attendance_project("SYNTH-BATCH-A", "合成整表项目甲")
    batch_b = attendance_project("SYNTH-BATCH-B", "合成整表项目乙")
    external = ExternalWorkSubject.objects.create(
        subject_code="SYNTH-ATTENDANCE-TEMP",
        subject_type="PART_TIME_PERSON",
        display_name="合成出勤兼职",
        identity_status="VERIFIED",
    )
    ProjectMember.objects.create(
        project=project,
        member_type="EXTERNAL",
        external_subject=external,
        project_role="ANNOTATOR",
        work_type="ANNOTATION",
        status="ACTIVE",
        name_snapshot=external.display_name,
        joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    # Sparse online source deliberately omits optional columns; no invented zero values.
    headers = [
        "员工编号",
        "成员",
        "员工类型（线上/线下）",
        "工资天数",
        "出勤总天数",
        "项目负责人",
        "项目编号",
        "所在项目",
    ]
    records = [
        {
            "record_id": f"syntheticAttendance{index}",
            "fields": dict(
                zip(
                    headers,
                    [
                        member.employee_no,
                        member.name,
                        "线上",
                        "20",
                        "19",
                        pm.name,
                        project.project_code,
                        project.project_name,
                    ],
                    strict=True,
                )
            ),
        }
        for index, member in enumerate((pm, pa))
    ]
    protocol_path = owned_path("PROJECT_E2E_ATTENDANCE_PROTOCOL", "attendance-protocol.json")
    write_private_json(
        protocol_path,
        {
            "resource": [
                "syntheticAttendanceApp",
                "syntheticAttendanceTable",
                "syntheticAttendanceView",
            ],
            "headers": headers,
            "records": records,
            "sheet": {
                "document": "syntheticAttendanceSheet",
                "id": "sheet",
                "revision": "42",
                "values": [
                    ["合成整表出勤说明"],
                    [],
                    [
                        "员工编号",
                        "成员",
                        "员工类型（线上/线下）",
                        "工资天数",
                        "出勤总天数",
                        "提成/绩效（特殊项目，非人事核算）",
                        "项目负责人",
                        "项目编号",
                        "所在项目",
                        "其他额外发放金额（如有，请在列备注）",
                        "备注",
                    ],
                    [
                        pm.employee_no,
                        pm.name,
                        "线上",
                        "20",
                        "19",
                        "",
                        pm.name,
                        batch_a.project_code,
                        batch_a.project_name,
                        "",
                        "",
                    ],
                    [],
                    [
                        pm.employee_no,
                        pm.name,
                        "线上",
                        "21",
                        "18",
                        "",
                        pm.name,
                        batch_b.project_code,
                        batch_b.project_name,
                        "",
                        "",
                    ],
                    [
                        pa.employee_no,
                        pa.name,
                        "线上",
                        "22",
                        "17",
                        "",
                        pm.name,
                        batch_a.project_code,
                        batch_a.project_name,
                        "",
                        "",
                    ],
                ],
            },
        },
    )
    output["attendance_project"] = {
        "id": project.pk,
        "code": project.project_code,
        "name": project.project_name,
        "pm_name": pm.name,
        "pa_name": pa.name,
        "table_url": "https://synthetic.feishu.cn/base/syntheticAttendanceApp?table=syntheticAttendanceTable&view=syntheticAttendanceView",
        "protocol_path": str(protocol_path),
        "clock_path": str(owned_path("PROJECT_E2E_ATTENDANCE_CLOCK", "attendance-clock.json")),
    }
    output["attendance_workspace_project"] = {
        **output["attendance_project"],
        "id": workspace_project.pk,
        "code": workspace_project.project_code,
        "name": workspace_project.project_name,
    }
    output["attendance_batch"] = {
        "projects": [
            {"id": item.pk, "code": item.project_code, "name": item.project_name}
            for item in (batch_a, batch_b)
        ],
        "table_url": "https://synthetic.feishu.cn/sheets/syntheticAttendanceSheet?sheet=sheet",
        "protocol_path": str(protocol_path),
        "clock_path": output["attendance_project"]["clock_path"],
    }
    # Replacing this exact already-private file preserves its ACL; never stdout credentials.
    fixtures.write_text(json.dumps(output), encoding="utf-8")
