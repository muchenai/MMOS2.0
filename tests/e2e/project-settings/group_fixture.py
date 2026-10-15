"""Synthetic group audience and explicit isolated manual configuration grants."""

import json
import os


def seed(fixtures, write_private_json):
    from django.conf import settings
    from django.contrib.auth.models import Permission
    from modules.annotation.models import Customer, ProjectRequirement
    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import PermissionScope
    from modules.integration.models import (
        FeishuPersonMapping,
        FeishuSyncConfig,
        FeishuTenant,
    )
    from subproject_fixture import validate_fixture

    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    output = json.loads(fixtures.read_text(encoding="utf-8"))
    pm = Person.objects.get(pk=output["pm1"]["person_id"])
    tenant = FeishuTenant.objects.create(
        tenant_key="synthetic-project-tenant", name="合成验收租户"
    )
    sync = FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_CLIENT_ID, tenant=tenant, company=pm.company
    )
    staff = Person.objects.create(
        employee_no="SYNTH-GROUP-NO-LOGIN",
        name="合成无登录PMO成员",
        company=pm.company,
        organization_id=output["pmo"]["department_id"],
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=staff,
        company=staff.company,
        organization=staff.organization,
        effective_from="2026-01-01",
        change_reason="隔离建群验收任职",
    )
    people = list(Person.objects.filter(company=pm.company, person_type="INTERNAL"))
    for person in people:
        FeishuPersonMapping.objects.create(
            app_id=sync.app_id,
            tenant=tenant,
            person=person,
            employee_no_snapshot=person.employee_no,
            open_id=f"ou_synthetic_{person.pk}",
        )
    permission = Permission.objects.get(
        content_type__app_label="integration", codename="configure_project_groups"
    )
    assert (
        not permission.user_set.exists()
        and not permission.group_set.exists()
        and not PermissionScope.objects.filter(permission=permission).exists()
    )
    for role in ["group_config", "group_revoked"]:
        scope = PermissionScope.objects.create(
            permission=permission,
            person_id=output[role]["person_id"],
            scope="all",
            effect="allow",
            reason="隔离建群配置显式授权",
        )
        output[role]["group_scope_id"] = scope.pk
    output["project_groups"] = {
        "sync_config_id": sync.pk,
        "ceo_person_id": output["admin"]["person_id"],
        "pmo_department_id": output["pmo"]["department_id"],
        "staff_person_id": staff.pk,
    }
    customer = Customer.objects.get(customer_code="SYNTH-V1")
    output["project_groups"]["requirements"] = {
        kind: ProjectRequirement.objects.create(
            name=f"合成建群验收-{kind}",
            customer=customer,
            business_type="文本",
            status="AVAILABLE",
            resource_start_date="2026-10-01",
            is_legacy=False,
        ).pk
        for kind in ["success", "unknown", "reject", "direct"]
    }
    fixtures.write_text(json.dumps(output), encoding="utf-8")
    write_private_json(
        fixtures.parent / "group-protocol.json",
        {
            "app_id": settings.FEISHU_CLIENT_ID,
            "allowed_members": [f"ou_synthetic_{person.pk}" for person in people],
            "creates": [],
            "reads": [],
        },
    )
    assert int(os.environ["PROJECT_E2E_RUNNER_PID"]) == os.getpid()
