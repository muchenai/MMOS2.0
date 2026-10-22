"""既有 HR 工号的只读补充对账；不保存身份绑定，不创建人员或登录授权。"""

from collections import defaultdict

from modules.hr.models import Person

from ..models import FeishuPersonMapping


def pending_people(config, mappings):
    return list(
        Person.objects.filter(person_type="INTERNAL", company_id=config.company_id)
        .exclude(pk__in=[m.person_id for m in mappings])
        .order_by("person_id")
    )


def people_fingerprint(people):
    return [
        (p.pk, p.company_id, p.employee_no, p.status, p.employment_status, p.updated_at.isoformat())
        for p in people
    ]


def supplemental_candidates(config, people, client):
    if not people:
        return []
    by_number = defaultdict(list)
    for row in client.list_directory_users():
        if row["employee_no"]:
            by_number[row["employee_no"]].append(row["open_id"])
    claimed = set(
        FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant_id=config.tenant_id
        ).values_list("open_id", flat=True)
    )
    result = []
    for person in people:
        candidates = by_number.get(person.employee_no, [])
        open_id = candidates[0] if len(candidates) == 1 and candidates[0] not in claimed else None
        if open_id:
            claimed.add(open_id)
        result.append((person, open_id))
    return result
