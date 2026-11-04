"""Additional synthetic data for the explicitly selected seven-bug acceptance."""

import json


def seed(fixtures):
    from django.conf import settings
    from django.utils import timezone
    from openpyxl import Workbook
    from subproject_fixture import validate_fixture

    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    from modules.annotation.models import Customer, Project, ProjectRequirement

    identities = json.loads(fixtures.read_text(encoding="utf-8"))
    customer = Customer.objects.get(customer_code="SYNTH-V1")
    parents = []
    for number in range(1, 72):
        requirement = ProjectRequirement.objects.create(
            name=f"七项验收分页需求-{number:02}",
            customer=customer,
            status="CLAIMED",
            is_legacy=False,
        )
        parent = Project.objects.create(
            project_code=f"SYNTH-SEVEN-{number:02}",
            project_name=f"七项验收分页主项目-{number:02}",
            customer=customer,
            requirement=requirement,
            pm_id=identities["pm1"]["person_id"],
            status="OPERATING",
            commercial_workflow_version=2,
            is_legacy=False,
            started_on=timezone.localdate(),
        )
        parents.append({"id": parent.pk, "name": parent.project_name})
    children = []
    for number, role in enumerate(("pm1", "pm2"), 1):
        child = Project.objects.create(
            project_code=f"SYNTH-SEVEN-CHILD-{number}",
            project_name=f"七项验收关联子项目-{number}",
            customer=customer,
            parent_id=parents[0]["id"],
            project_type="SUBPROJECT",
            pm_id=identities[role]["person_id"],
            status="OPERATING",
            commercial_workflow_version=2,
            is_legacy=False,
            started_on=timezone.localdate(),
        )
        children.append({"id": child.pk, "name": child.project_name})
    empty_file = fixtures.parent / "seven-empty.xlsx"
    workbook = Workbook()
    workbook.save(empty_file)
    workbook.close()
    identities["seven_bugs"] = {
        "parents": parents,
        "children": children,
        "empty_file": str(empty_file),
        "today": timezone.localdate().isoformat(),
    }
    fixtures.write_text(json.dumps(identities), encoding="utf-8")
