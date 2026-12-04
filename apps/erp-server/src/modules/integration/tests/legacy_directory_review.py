"""历史通讯录 JSON 分类器测试辅助，仅用于退役协议证据回归。"""

from collections import Counter

from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import FeishuDepartmentMapping, Organization


def _review_rows(snapshot, tenant_key):
    departments = snapshot["departments"]
    users = snapshot["users"]
    by_external = {row["external_id"]: row for row in departments}
    if len(by_external) != len(departments):
        raise ValueError("department_duplicate")
    mappings = {
        row.external_id: row.organization
        for row in FeishuDepartmentMapping.objects.filter(
            tenant_key=tenant_key, app_id__isnull=True
        ).select_related("organization")
    }
    existing_names = set(Organization.objects.values_list("organization_name", flat=True))
    department_rows = []
    for row in departments:
        external_id, name = row["external_id"], row["name"]
        mapped = mappings.get(external_id)
        parent_external_id = row["parent_external_id"]
        expected_parent = mappings.get(parent_external_id) if parent_external_id != "0" else None
        if mapped:
            classification = (
                "MAPPED"
                if mapped.organization_name == name
                and mapped.parent_id == (expected_parent.pk if expected_parent else None)
                and mapped.status == "ACTIVE"
                else "DIFF"
            )
        else:
            classification = "CONFLICT" if name in existing_names else "NEW"
        department_rows.append(
            {
                **row,
                "classification": classification,
                "organization_id": mapped.pk if mapped else None,
                "decision": "KEEP"
                if mapped
                else "REVIEW"
                if classification == "CONFLICT"
                else "CREATE",
            }
        )
    employees = [row["employee_no"] for row in users if row["employee_no"]]
    duplicates = {key for key, count in Counter(employees).items() if count > 1}
    people = {
        row.employee_no: row
        for row in Person.objects.filter(employee_no__in=employees).select_related(
            "organization", "position"
        )
    }
    active = {
        row.person_id: row
        for row in EmploymentAssignment.objects.filter(
            person__employee_no__in=employees,
            is_primary=True,
            status="ACTIVE",
            effective_to__isnull=True,
        ).select_related("position")
    }
    items = []
    for user in users:
        dept_ids = user["department_ids"]
        person = people.get(user["employee_no"])
        current = active.get(person.pk) if person else None
        if user["status"] != "ACTIVE" or (person and person.status != "ACTIVE"):
            classification = "INACTIVE"
        elif not user["employee_no"] or not user["name"] or not user["job_title"] or not dept_ids:
            classification = "MISSING"
        elif (
            user["employee_no"] in duplicates
            or len(dept_ids) != 1
            or dept_ids[0] not in by_external
        ):
            classification = "CONFLICT"
        elif current or (person and (person.organization_id or person.position_id)):
            mapped = mappings.get(dept_ids[0])
            matches = (
                mapped is not None
                and person is not None
                and person.organization_id == mapped.pk
                and person.position is not None
                and person.position.position_name == user["job_title"]
                and person.name == user["name"]
                and person.status == user["status"]
            )
            classification = "MATCH" if matches else "DIFF"
        else:
            classification = "NEW" if person is None else "UNASSIGNED"
        items.append(
            {
                **user,
                "classification": classification,
                "person_id": person.pk if person else None,
                "decision": (
                    "IMPORT"
                    if classification in {"NEW", "UNASSIGNED"}
                    else "REVIEW"
                    if classification in {"MISSING", "CONFLICT"}
                    else "SKIP"
                ),
                "chosen_department_id": None,
                "chosen_position_id": None,
                "chosen_position_name": None,
            }
        )
    return department_rows, items
