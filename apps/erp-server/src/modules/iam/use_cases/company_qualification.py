"""统一公司任职资格，供全局授权、预览和只读服务使用；未知归属拒绝授权。"""

from collections.abc import Iterable, Mapping

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import Organization, Position


def assignment_context(now):
    from .lifecycle_access import access_ended_person_ids

    assignments = {}
    today = timezone.localdate(now)
    for row in (
        EmploymentAssignment.objects.filter(
            is_primary=True, status="ACTIVE", effective_from__lte=today
        )
        .filter(Q(effective_to=None) | Q(effective_to__gt=today))
        .order_by("pk")
    ):
        assignments.setdefault(row.person_id, []).append(row)
    return dict(
        departments={row.pk: row for row in Organization.objects.order_by("pk")},
        positions={row.pk: row for row in Position.objects.order_by("pk")},
        people={row.pk: row for row in Person.objects.order_by("pk")},
        assignments=assignments,
        access_ended=set(access_ended_person_ids(now)),
    )


def employee_valid(person):
    return bool(
        person
        and person.status == "ACTIVE"
        and person.person_type == "INTERNAL"
        and person.employment_status in {None, "EMPLOYED"}
    )


def department_valid(department_id, company_id, context):
    """新业务选择：部门及上级仍必须启用，不因保留任职而放开。"""
    return _department_structure_valid(department_id, company_id, context, existing=False)


def existing_department_valid(department_id, company_id, context):
    """已有任职：允许已确认沿用的停用资料，旧停用待核对资料仍拒绝。"""
    return _department_structure_valid(department_id, company_id, context, existing=True)


def _resource_valid(row, *, existing):
    if not row or getattr(row, "deleted_at", None) is not None:
        return False
    if row.status == "ACTIVE":
        return True
    return bool(
        existing and row.status == "INACTIVE" and getattr(row, "assignment_access_preserved", False)
    )


def _department_structure_valid(department_id, company_id, context, *, existing):
    companies = [
        row for row in context["departments"].values() if row.organization_type == "COMPANY"
    ]
    if len(companies) != 1:
        return False
    company = companies[0]
    if (
        company.pk != company_id
        or company.status != "ACTIVE"
        or company.parent_id is not None
        or company.company_id is not None
    ):
        return False
    visited = {company_id}
    while department_id:
        if department_id in visited:
            return False
        visited.add(department_id)
        row = context["departments"].get(department_id)
        if (
            not _resource_valid(row, existing=existing)
            or row.organization_type != "DEPARTMENT"
            or row.company_id != company_id
        ):
            return False
        if row.parent_id == company_id:
            return True
        department_id = row.parent_id
    return False


def manager_valid(manager_id, person, context):
    visited = {person.pk}
    while manager_id:
        if manager_id in visited:
            return False
        visited.add(manager_id)
        manager = context["people"].get(manager_id)
        if not employee_valid(manager) or manager.company_id != person.company_id:
            return False
        manager_id = manager.manager_id
    return True


def qualify(person, context):
    if not employee_valid(person):
        return "PERSON_INELIGIBLE", None
    if person.pk in context.get("access_ended", set()):
        return "PERSON_INELIGIBLE", None
    if person.company_id is None:
        return "COMPANY_UNCONFIRMED", None
    rows = context["assignments"].get(person.pk, [])
    if len(rows) != 1:
        return ("NO_CURRENT_ASSIGNMENT" if not rows else "ASSIGNMENT_CONFLICT"), None
    row = rows[0]
    fields = [
        "company_id",
        "organization_id",
        "position_id",
        "manager_id",
        "employment_type",
        "job_level",
    ]
    if any(getattr(row, field) != getattr(person, field) for field in fields):
        return "PROJECTION_CONFLICT", None
    position = context["positions"].get(row.position_id)
    if (
        not existing_department_valid(row.organization_id, row.company_id, context)
        or row.position_id is not None
        and (not _resource_valid(position, existing=True) or position.company_id != row.company_id)
        or not manager_valid(row.manager_id, person, context)
    ):
        return "STRUCTURE_INVALID", None
    return "VALID", row


def company_assignment_qualification(person_id):
    """内部只读资格服务，不返回人员信息；业务查询仍由调用域检查访问范围。"""
    return company_assignment_qualifications([person_id])[person_id]


def company_assignment_qualifications(
    person_ids: Iterable[int], *, expected_versions: Mapping[int, int] | None = None
) -> dict[int, str]:
    """一次查询上下文评估已授权的人员集合；不跨请求缓存，不返回其他人员。"""
    ids = set(person_ids)
    if not ids:
        return {}
    context = assignment_context(timezone.now())
    result = {}
    for person_id in ids:
        person = context["people"].get(person_id)
        if expected_versions is not None and (
            person is None or person.assignment_version != expected_versions.get(person_id)
        ):
            # 只读响应的时效提示，不是任职生命周期状态或持久化异常结论。
            result[person_id] = "READ_CHANGED"
        else:
            result[person_id] = qualify(person, context)[0]
    return result


def company_assignment_options_context(person, search, limit, now, *, scope):
    """供 HR 已授权选项查询使用，只返回可选资源的必要标识。"""
    from ninja.errors import HttpError

    context = assignment_context(now)
    company = context["departments"].get(person.company_id)
    if not employee_valid(person) or not company:
        raise HttpError(409, "人员公司归属未确认或人员无效")
    companies = [
        row for row in context["departments"].values() if row.organization_type == "COMPANY"
    ]
    if (
        len(companies) != 1
        or company.organization_type != "COMPANY"
        or company.status != "ACTIVE"
        or company.parent_id is not None
        or company.company_id is not None
    ):
        raise HttpError(409, "公司结构异常，请先核实")

    def matched(*values):
        return any(search.casefold() in str(value or "").casefold() for value in values)

    visible_managers = set(
        Person.objects.filter(scope.people_filter()).values_list("pk", flat=True)
    )
    return dict(
        company_id=company.pk,
        company_name=company.organization_name,
        departments=[
            dict(
                id=row.pk,
                name=row.organization_name,
                code=row.organization_code,
                version=row.version,
            )
            for row in context["departments"].values()
            if department_valid(row.pk, company.pk, context)
            and scope.assignment_department_allowed(person, row.pk)
            and matched(row.organization_name, row.organization_code)
        ][:limit],
        positions=[
            dict(id=row.pk, name=row.position_name, code=row.position_code, version=row.version)
            for row in context["positions"].values()
            if row.company_id == company.pk
            and row.status == "ACTIVE"
            and row.deleted_at is None
            and (row.department_id is None or _new_position_selectable(row, now))
            and matched(row.position_name, row.position_code)
        ][:limit],
        managers=[
            dict(id=row.pk, name=row.name, employee_no=row.employee_no)
            for row in context["people"].values()
            if row.pk != person.pk
            and row.pk in visible_managers
            and employee_valid(row)
            and row.company_id == company.pk
            and manager_valid(row.pk, person, context)
            and matched(row.name, row.employee_no)
        ][:limit],
    )


def _new_position_selectable(row, now):
    from zoneinfo import ZoneInfo

    from modules.organization.services import position_is_selectable

    return position_is_selectable(row, now.astimezone(ZoneInfo("Asia/Shanghai")).date())
