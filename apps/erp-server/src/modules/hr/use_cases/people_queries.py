"""人员目录的只读投影；任职资格经 IAM 公开服务统一计算。"""

from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from ninja.errors import HttpError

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


def _filter_resource_options(rows, relation, name, code):
    values = (
        rows.exclude(**{relation: None})
        .values_list(relation, name, code)
        .order_by(name, relation)
        .distinct()
    )
    return [{"id": pk, "name": label, "code": key} for pk, label, key in values]


def _people_filter_options(rows):
    # 选项来自当前账号可见的全部人员，避免泄露其他部门，也避免翻页后选项消失。
    return {
        "departments": _filter_resource_options(
            rows,
            "organization_id",
            "organization__organization_name",
            "organization__organization_code",
        ),
        "positions": _filter_resource_options(
            rows, "position_id", "position__position_name", "position__position_code"
        ),
        "work_locations": _filter_resource_options(
            rows, "work_location_ref_id", "work_location_ref__name", "work_location_ref__code"
        ),
        "employment_types": list(
            rows.exclude(employment_type="")
            .values_list("employment_type", flat=True)
            .order_by("employment_type")
            .distinct()
        ),
    }


def people_page(
    actor,
    *,
    search="",
    offset=0,
    limit=50,
    employment_status=None,
    probation_status=None,
    department_id=None,
    position_id=None,
    work_location_id=None,
    employment_type=None,
    include_filter_options=False,
    hire_from=None,
    hire_to=None,
):
    from modules.iam.services import (
        business_permissions_enabled,
        business_read_scope,
    )

    # 必须先检查权限，再读取任何人员或任职数据；授权上下文不复用为写准入。
    rows = Person.objects.all()
    if business_permissions_enabled():
        rows = rows.filter(business_read_scope(actor, "hr.view_people").people_filter())
    else:
        require_people_admin(actor)
    if hire_from and hire_to and hire_from > hire_to:
        raise HttpError(422, "入职日期起点不能晚于终点")
    # 先按权限限定可见人员，再筛选和计数，分页总数才与列表一致。
    scoped_rows = rows
    rows = rows.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
    filters = {
        "organization_id": department_id,
        "position_id": position_id,
        "work_location_ref_id": work_location_id,
        "employment_type": employment_type,
        "employment_status": employment_status,
        "probation_status": probation_status,
        "hire_date__gte": hire_from,
        "hire_date__lte": hire_to,
    }
    rows = rows.filter(**{field: value for field, value in filters.items() if value is not None})
    count = rows.count()
    page = list(
        rows.select_related(
            "company", "organization", "position", "work_location_ref", "manager"
        ).order_by("person_id")[offset : offset + limit]
    )
    result = {"count": count, "items": directory_entries(page)}
    if include_filter_options:
        result["filter_options"] = _people_filter_options(scoped_rows)
    return result


def historical_person_check(actor, employee_no):
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    if not business_permissions_enabled():
        raise PermissionDenied
    authorization = business_authorization_summary(actor, granular=True)
    scope = authorization["read_scopes"].get("hr.view_people")
    # 只能由有全量人员读取和新增权限的账号查重，避免泄露其他部门的工号。
    if authorization["scopes"]["hr.create_person"] != "all" or not (
        scope
        and scope.allow_all
        and not (scope.deny_all or scope.deny_departments or scope.deny_people)
    ):
        raise PermissionDenied
    from .historical_person import historical_person_source_ready

    return {
        "already_recorded": Person.objects.filter(employee_no__iexact=employee_no).exists(),
        "source_ready": historical_person_source_ready(),
    }


def people_projection(actor, person_ids):
    """Bounded directory projection for scoped cross-module read consumers."""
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
        list(
            rows.select_related(
                "company", "organization", "position", "work_location_ref", "manager"
            ).order_by("person_id")
        )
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
            # 试用和转正已有结构化结果。实习、返聘要等独立的人员阶段来源。
            "personnel_stage": (
                person.probation_status
                if person.probation_status
                in (Person.ProbationStatus.PROBATION, Person.ProbationStatus.REGULAR)
                else None
            ),
            # 只有本次有效入职办理的真实签署结果才能填入此处。
            "onboarding_contract_status": None,
            "conversion_date": conversions.get(person.pk),
            "organization_id": person.organization_id,
            "position_id": person.position_id,
            "position_name": person.position.position_name if person.position else None,
            "manager_id": person.manager_id,
            # 列表使用现有人员资料与直属经理引用。
            "hire_date": person.hire_date,
            "employment_type": person.employment_type,
            "current_manager": (
                {"id": manager.pk, "name": manager.name}
                if (manager := person.manager) is not None
                else None
            ),
            "current_company": _resource(person.company, "organization"),
            "current_department": _resource(person.organization, "organization"),
            "current_position": _resource(person.position, "position"),
            # 只展示已确认的地点引用，旧文字仍保留供核对。
            "current_work_location": (
                {"id": location.pk, "name": location.name, "code": location.code}
                if (location := person.work_location_ref) is not None
                else None
            ),
            "assignment_version": person.assignment_version,
            "assignment_status": statuses[person.pk],
            "assignment_issue": ASSIGNMENT_ISSUES[statuses[person.pk]],
        }
        for person in page
    ]
