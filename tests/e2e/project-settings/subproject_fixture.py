"""Explicit child grants and synthetic roots restricted to the exact owned E2E DB."""

import json
import os
import re


def validate_fixture(database, fixtures):
    if (
        not re.fullmatch(r"erp_e2e_[0-9a-f]{32}", database)
        or fixtures.resolve().parent.name != database
        or fixtures.name != "sessions.json"
    ):
        raise RuntimeError("Subproject seed requires exact owned sessions fixture")
    marker = json.loads((fixtures.parent / "owner.json").read_text(encoding="utf-8"))
    if marker.get("database") != database or marker.get("runner_pid") != os.getpid():
        raise RuntimeError("Subproject seed requires this exact runner owner")


def seed(fixtures):
    from django.conf import settings
    from django.utils import timezone

    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    from django.contrib.auth.models import Permission
    from modules.annotation.models import (
        Customer,
        Project,
        ProjectInitiationRequest,
        ProjectRequirement,
    )
    from modules.iam.models import PermissionScope

    output = json.loads(fixtures.read_text(encoding="utf-8"))
    create = Permission.objects.get(
        content_type__app_label="annotation", codename="create_subproject"
    )
    assert not PermissionScope.objects.filter(permission=create).exists()
    assert not create.user_set.exists()
    assert not create.group_set.exists()
    for role in ("subproject_pm", "subproject_revoked"):
        scope = PermissionScope.objects.create(
            permission=create,
            person_id=output[role]["person_id"],
            scope="self",
            effect="allow",
        )
        output[role]["creation_scope_id"] = scope.pk
    customer = Customer.objects.get(customer_code="SYNTH-V1")
    roots = {}
    for name, role in (("other", "pm2"), ("own", "subproject_pm")):
        requirement = ProjectRequirement.objects.create(
            name=f"合成子项目主需求-{name}",
            customer=customer,
            status="CLAIMED",
            is_legacy=False,
        )
        parent = Project.objects.create(
            project_code=f"SYNTH-SUBPROJECT-{name.upper()}",
            project_name=f"合成子项目主项目-{name}",
            customer=customer,
            requirement=requirement,
            pm_id=output[role]["person_id"],
            status="OPERATING",
            business_type="标注",
            started_on=timezone.localdate(),
            confidentiality_level="L2",
            terminal="合成继承终端",
            remarks="合成继承备注",
            commercial_workflow_version=2,
            is_legacy=False,
        )
        parent.role_assignments.create(role="PA", person_id=output["output_pa"]["person_id"])
        ProjectInitiationRequest.objects.create(
            project=parent,
            requirement=requirement,
            responsible_pm_id=output[role]["person_id"],
            actor_id=output[role]["user_id"],
            status="APPROVED",
            snapshot={"project_name": parent.project_name, "pm_name": "合成主项目PM"},
        )
        roots[name] = {
            "id": parent.pk,
            "name": parent.project_name,
            "code": parent.project_code,
        }
    output["subproject_parents"] = roots
    child_customer = Customer.objects.create(
        customer_code="SYNTH-CHILD", customer_name="合成子项目独立客户", project_prefix="CHD"
    )
    output["subproject_customer"] = {"id": child_customer.pk, "prefix": "CHD"}
    fixtures.write_text(json.dumps(output), encoding="utf-8")
