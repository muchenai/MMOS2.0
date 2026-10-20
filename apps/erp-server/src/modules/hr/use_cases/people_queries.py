"""人员目录的只读投影；任职资格经 IAM 公开服务统一计算。"""

from django.db.models import F, Q

from ..models import Person, ProbationConversion
from .people import require_people_admin

ASSIGNMENT_ISSUES = {
    "VALID": None,
    "PERSON_INELIGIBLE": "人员状态不符合有效内部人员要求",
    "COMPANY_UNCONFIRMED": "公司归属未确认",
    "NO_CURRENT_ASSIGNMENT": "没有当前有效主任职",
    "ASSIGNMENT_CONFLICT": "存在多个当前有效主任职",
    "PROJECTION_CONFLICT": "当前任职与人员资料不一致",
    "STRUCTURE_INVALID": "公司、部门、职位或主管关系无效",
    "READ_CHANGED": "读取期间任职资料发生变化，请重新查询",
}


def _resource(row, prefix):
    if row is None:
        return None
    return {
        "id": row.pk,
        "name": getattr(row, prefix + "_name"),
        "code": getattr(row, prefix + "_code"),
    }


def people_page(actor, *, search="", offset=0, limit=50):
    from modules.iam.services import (
        business_permissions_enabled,
        business_read_scope,
    )

    # 必须先检查权限，再读取任何人员或任职数据；授权上下文不复用为写准入。
    rows = Person.objects.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
    if business_permissions_enabled():
        rows = rows.filter(business_read_scope(actor, "hr.view_people").people_filter())
    else:
        require_people_admin(actor)
    count = rows.count()
    page = list(
        rows.select_related("company", "organization", "position").order_by("person_id")[
            offset : offset + limit
        ]
    )
    return {"count": count, "items": directory_entries(page)}


def people_projection(actor, person_ids):
    """Bounded directory projection for scoped cross-module read consumers."""
    from ninja.errors import HttpError

    from modules.iam.services import business_permissions_enabled, business_read_scope

    if (
        not isinstance(person_ids, (list, tuple))
        or len(person_ids) > 100
        or any(type(value) is not int or value <= 0 for value in person_ids)
        or len(set(person_ids)) != len(person_ids)
    ):
        raise HttpError(422, "人员投影范围不合法")
    rows = Person.objects.filter(pk__in=person_ids)
    if business_permissions_enabled():
        rows = rows.filter(business_read_scope(actor, "hr.view_people").people_filter())
    else:
        require_people_admin(actor)
    return directory_entries(
        list(rows.select_related("company", "organization", "position").order_by("person_id"))
    )


def directory_entries(page):
    from modules.iam.services import company_assignment_qualifications

    statuses = company_assignment_qualifications(
        (person.pk for person in page),
        expected_versions={person.pk: person.assignment_version for person in page},
    )
    # Legacy JSON and unapplied plans do not establish a conversion date.
    conversions = {}
    for person_id, conversion_date in (
        ProbationConversion.objects.filter(
            person_id__in=[person.pk for person in page],
            person_id=F("change__person_id"),
            change__change_type="PROBATION_CONVERSION",
            change__status__in=["APPLIED", "COMPENSATION_REQUIRED"],
            change__applied_at__isnull=False,
            status="APPLIED",
            conversion_date__isnull=False,
        )
        .order_by("person_id", "-change__applied_at", "-pk")
        .values_list("person_id", "conversion_date")
    ):
        conversions.setdefault(person_id, conversion_date)
    return [
        {
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "name": person.name,
            "person_type": person.person_type,
            "status": person.status,
            "employment_status": person.employment_status,
            "probation_status": person.probation_status,
            "conversion_date": conversions.get(person.pk),
            "organization_id": person.organization_id,
            "position_id": person.position_id,
            "position_name": person.position.position_name if person.position else None,
            "manager_id": person.manager_id,
            "current_company": _resource(person.company, "organization"),
            "current_department": _resource(person.organization, "organization"),
            "current_position": _resource(person.position, "position"),
            "assignment_version": person.assignment_version,
            "assignment_status": statuses[person.pk],
            "assignment_issue": ASSIGNMENT_ISSUES[statuses[person.pk]],
        }
        for person in page
    ]
