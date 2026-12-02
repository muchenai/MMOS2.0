"""统一公司任职资格，供全局授权、预览和只读服务使用；未知归属拒绝授权。"""

from collections.abc import Iterable, Mapping
from itertools import islice

from django.db.models import Q
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import Organization, Position


def assignment_context(now, *, person_ids):
    from .lifecycle_access import access_ended_person_ids, resignation_pending_person_ids

    assignments = {}
    today = timezone.localdate(now)
    rows = list(
        EmploymentAssignment.objects.filter(
            person_id__in=person_ids, is_primary=True, status="ACTIVE", effective_from__lte=today
        )
        .filter(Q(effective_to=None) | Q(effective_to__gt=today))
        .order_by("pk")
    )
    people = {}
    pending = set(person_ids)
    # Projected in the same person reads (managers included), never an extra query.
    resigning = Q(pk__in=resignation_pending_person_ids(now))
    while pending:
        loaded = list(
            Person.objects.filter(pk__in=pending)
            .annotate(resignation_pending=resigning)
            .order_by("pk")
        )
        people.update((row.pk, row) for row in loaded)
        pending = {row.manager_id for row in loaded if row.manager_id} - people.keys()
    departments = {
        row.pk: row
        for row in Organization.objects.filter(organization_type="COMPANY").order_by("pk")
    }
    pending = {row.organization_id for row in rows if row.organization_id} - departments.keys()
    while pending:
        loaded = list(Organization.objects.filter(pk__in=pending).order_by("pk"))
        departments.update((row.pk, row) for row in loaded)
        pending = {row.parent_id for row in loaded if row.parent_id} - departments.keys()
    positions = {
        row.pk: row
        for row in Position.objects.filter(pk__in={row.position_id for row in rows}).order_by("pk")
    }
    ended = access_ended_person_ids(now).filter(person_id__in=person_ids)
    for row in rows:
        assignments.setdefault(row.person_id, []).append(row)
    return dict(
        departments=departments,
        companies=[row for row in departments.values() if row.organization_type == "COMPANY"],
        positions=positions,
        people=people,
        assignments=assignments,
        access_ended=set(ended),
        resignation_pending={pk for pk, row in people.items() if row.resignation_pending},
    )


def employee_valid(person, *, resigning=frozenset()):
    """在职内部人员。

    离职中（LEAVING）只在 ``resigning`` 列出的人员上仍算有效：已核验、尚未到访问截止的
    离职计划内，现有权限保留到最后工作日。新业务选择不传 ``resigning``，仍只认在职。
    """
    return bool(
        person
        and person.status == "ACTIVE"
        and person.person_type == "INTERNAL"
        and (
            person.employment_status in {None, "EMPLOYED"}
            or person.employment_status == "LEAVING"
            and person.pk in resigning
        )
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
    companies = context.get("companies")
    if companies is None:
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


def manager_valid(manager_id, person, context, *, resigning=frozenset()):
    visited = {person.pk}
    while manager_id:
        if manager_id in visited:
            return False
        visited.add(manager_id)
        manager = context["people"].get(manager_id)
        if (
            not employee_valid(manager, resigning=resigning)
            or manager.company_id != person.company_id
        ):
            return False
        manager_id = manager.manager_id
    return True


def qualify(person, context, *, allow_leaving=False):
    """现有权限、目录开户和账号就绪均可使用 ``allow_leaving``。

    仅已核验且未取消的离职计划可在截止前保留任职资格。新任职、新主管等选择默认排除离职中人员。

    访问截止仍以 ``access_ended`` 为准，定时任务未运行也不会在截止后保留权限。
    """
    resigning = context.get("resignation_pending", frozenset()) if allow_leaving else frozenset()
    if not employee_valid(person, resigning=resigning):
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
        or not manager_valid(row.manager_id, person, context, resigning=resigning)
    ):
        return "STRUCTURE_INVALID", None
    return "VALID", row


def company_assignment_qualification(person_id, *, allow_leaving=False):
    """内部只读资格服务，不返回人员信息；业务查询仍由调用域检查访问范围。"""
    return company_assignment_qualifications([person_id], allow_leaving=allow_leaving)[person_id]


def company_assignment_qualifications(
    person_ids: Iterable[int],
    *,
    expected_versions: Mapping[int, int] | None = None,
    allow_leaving=False,
) -> dict[int, str]:
    """一次查询上下文评估已授权的人员集合；不跨请求缓存，不返回其他人员。"""
    ids = set(person_ids)
    if not ids:
        return {}
    context = assignment_context(timezone.now(), person_ids=ids)
    result = {}
    for person_id in ids:
        person = context["people"].get(person_id)
        if expected_versions is not None and (
            person is None or person.assignment_version != expected_versions.get(person_id)
        ):
            # 只读响应的时效提示，不是任职生命周期状态或持久化异常结论。
            result[person_id] = "READ_CHANGED"
        else:
            result[person_id] = qualify(person, context, allow_leaving=allow_leaving)[0]
    return result


def company_assignment_options_context(person, search, limit, now, *, scope):
    """供 HR 已授权选项查询使用，只返回可选资源的必要标识。"""
    from ninja.errors import HttpError

    departments = {
        row.pk: row
        for row in Organization.objects.filter(
            Q(organization_type="COMPANY") | Q(company_id=person.company_id)
        ).order_by("pk")
    }
    context = dict(
        departments=departments,
        companies=[row for row in departments.values() if row.organization_type == "COMPANY"],
        positions={
            row.pk: row
            for row in Position.objects.filter(company_id=person.company_id).order_by("pk")
        },
        people={
            row.pk: row
            for row in Person.objects.filter(company_id=person.company_id).order_by("pk")
        },
    )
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
        Person.objects.filter(scope.people_filter(), company_id=company.pk).values_list(
            "pk", flat=True
        )
    )
    position_rows = (
        row
        for row in context["positions"].values()
        if row.company_id == company.pk
        and row.status == "ACTIVE"
        and row.deleted_at is None
        and matched(row.position_name, row.position_code)
        and (row.department_id is None or _new_position_selectable(row, now, context=context))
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
            for row in islice(position_rows, limit)
        ],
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


def _new_position_selectable(row, now, *, context=None):
    from zoneinfo import ZoneInfo

    from modules.organization.services import position_is_selectable

    return position_is_selectable(
        row, now.astimezone(ZoneInfo("Asia/Shanghai")).date(), context=context
    )
