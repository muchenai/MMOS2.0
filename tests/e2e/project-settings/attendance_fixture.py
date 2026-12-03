"""People, responsibility and a read-only Feishu sheet for the isolated PM-month suite."""

import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from attendance_clock import owned_path
from django.apps import AppConfig

# Pin the external contract independently of the production parser. Row 3 has ten
# exact labels (including newlines); the source has no wage-days column.
SOURCE_HEADERS = [
    "员工编号*",
    "成员*",
    "员工类型\n（线上/线下）*",
    "出勤总天数*",
    "提成/绩效\n（特殊项目，非人事核算）",
    "项目负责人*",
    "项目编号*",
    "所在项目*",
    "其他额外发放金额\n（如有，请在I列备注）",
    "备注",
]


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
        AttendanceResponsibility,
        Customer,
        Project,
        ProjectMember,
        ProjectRequirement,
    )
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import FeishuIdentity, User
    from modules.iam.services import (
        authorization_preview,
        authorization_save,
        link_person,
        provision_access,
    )

    database = settings.DATABASES["default"]["NAME"]
    clock = owned_path("PROJECT_E2E_ATTENDANCE_CLOCK", "attendance-clock.json")
    protocol = owned_path("PROJECT_E2E_ATTENDANCE_PROTOCOL", "attendance-protocol.json")
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or fixtures.resolve().parent.name != database
        or fixtures.resolve() != clock.parent / "sessions.json"
        or protocol.parent != clock.parent
    ):
        raise RuntimeError("Attendance seed requires exact owned fixture files")
    output = json.loads(fixtures.read_text(encoding="utf-8"))
    pm = Person.objects.get(pk=output["pm1"]["person_id"])
    pa = Person.objects.get(pk=output["output_pa"]["person_id"])
    admin = User.objects.get(pk=output["permission_admin"]["user_id"])
    start = date(2026, 1, 1)

    def staff(number, name):
        person = Person.objects.create(
            employee_no=number,
            name=name,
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
            effective_from=start,
            change_reason="隔离月表合成任职",
        )
        return person

    member = staff("SYNTH-ATTENDANCE-MEMBER", "合成月表成员")
    hr = staff("SYNTH-ATTENDANCE-HR", "合成出勤HR")
    grant = provision_access(
        tenant_key="synthetic-project-tenant",
        employee_no=hr.employee_no,
        display_name=hr.name,
    )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key="synthetic-project-tenant",
        open_id="synthetic-attendance-hr",
        employee_no=hr.employee_no,
    )
    link_person(admin, user_id=grant.user.pk, person_id=hr.pk)
    submit_codes = ("view_monthly_attendance", "submit_monthly_attendance")
    for person, codes, scope in (
        (pm, submit_codes, "self"),
        (pa, submit_codes, "self"),
        (hr, ("review_monthly_attendance",), "all"),
    ):
        for code in codes:
            change = {
                "kind": "exception",
                "person_id": person.pk,
                "scopes": [{"permission_code": f"annotation.{code}", "scope": scope}],
                "reason": "隔离月表验收授权",
            }
            preview = authorization_preview(admin, change)
            authorization_save(
                admin, {**change, "preview_token": preview["preview_token"]}
            )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    output["attendance_hr"] = {
        "person_id": hr.pk,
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
    requirement = ProjectRequirement.objects.create(
        name="合成月表项目需求", customer=customer, status="AVAILABLE", is_legacy=False
    )
    project = Project.objects.create(
        project_code="SYNTH-ATTENDANCE",
        project_name="合成月表项目",
        pm=pm,
        customer=customer,
        requirement=requirement,
        status="OPERATING",
        is_legacy=False,
        commercial_workflow_version=2,
        started_on=start,
    )
    project.role_assignments.create(role="PA", person=pa)
    for person, role in [(pm, "PM"), (pa, "PA"), (member, "ANNOTATOR")]:
        ProjectMember.objects.create(
            project=project,
            member_type="INTERNAL",
            person=person,
            project_role=role,
            work_type="ANNOTATION",
            status="ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
            joined_at=datetime(2026, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
        )
    # PA can fill the project, but not the PM's separate department responsibility.
    dept = pm.organization
    AttendanceResponsibility.objects.create(
        owner_pm=pm, department=dept, from_month=start
    )
    write_private_json(
        protocol,
        {
            "resource": [
                "syntheticAttendanceApp",
                "syntheticAttendanceTable",
                "syntheticAttendanceView",
            ],
            "headers": ["员工编号", "成员"],
            "records": [
                {
                    "record_id": "syntheticAttendanceOne",
                    "fields": {"员工编号": member.employee_no, "成员": member.name},
                }
            ],
            "sheet": {
                "document": "syntheticAttendanceSheet",
                "id": "sheet",
                "revision": "42",
                "values": [
                    ["合成月表说明"],
                    [],
                    SOURCE_HEADERS,
                    [
                        member.employee_no,
                        member.name,
                        "线上",
                        "12",
                        "",
                        pm.name,
                        project.project_code,
                        project.project_name,
                        "",
                        "",
                    ],
                    [
                        member.employee_no,
                        member.name,
                        "线上",
                        "5",
                        "",
                        pm.name,
                        "",
                        dept.organization_name,
                        "",
                        "合成交付支持",
                    ],
                    [
                        pa.employee_no,
                        pa.name,
                        "线下",
                        "3",
                        "",
                        pm.name,
                        project.project_code,
                        project.project_name,
                        "",
                        "",
                    ],
                ],
            },
        },
    )
    output["attendance_month"] = {
        "project": {
            "id": project.pk,
            "code": project.project_code,
            "name": project.project_name,
        },
        "department": {"id": dept.pk, "name": dept.organization_name},
        "member": {"id": member.pk, "name": member.name},
        "pm_name": pm.name,
        "table_url": "https://synthetic.feishu.cn/sheets/syntheticAttendanceSheet?sheet=sheet",
    }
    # Preserve the restricted ACL on the runner's original sessions file.
    fixtures.write_text(json.dumps(output), encoding="utf-8")
