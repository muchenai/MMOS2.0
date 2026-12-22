"""公司任职的关系及投影检查。调用方须先持有结构/人员事务锁。"""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.organization.models import Organization, Position

from ..models import EmploymentAssignment, Person


def valid_employee(person, *, allow_leaving=False):
    """在职内部人员：记录启用 + 内部人员 + 生命周期在职（可选含离职中）。

    status 与 employment_status 各自独立（审批离职只写 employment_status=LEFT），
    判断“是否在职”必须两个字段都看。查询集请用 ``current_employee_q``。
    """
    allowed_statuses = {None, "EMPLOYED"}
    if allow_leaving:
        allowed_statuses.add("LEAVING")
    return (
        person.status == "ACTIVE"
        and person.person_type == "INTERNAL"
        and person.employment_status in allowed_statuses
    )


def current_employee_q(*, allow_leaving=False, prefix=""):
    """与 ``valid_employee`` 同一口径的查询条件；prefix 用于关联查询（如 ``"person__"``）。"""
    statuses = ["EMPLOYED", "LEAVING"] if allow_leaving else ["EMPLOYED"]
    return Q(**{f"{prefix}status": "ACTIVE", f"{prefix}person_type": "INTERNAL"}) & (
        Q(**{f"{prefix}employment_status__isnull": True})
        | Q(**{f"{prefix}employment_status__in": statuses})
    )


def assignment_ids(assignment):
    return {
        "company_id": assignment.company_id,
        "organization_id": assignment.organization_id,
        "position_id": assignment.position_id,
        "manager_id": assignment.manager_id,
    }


def check_projection(person, current, today, *, allow_leaving=False):
    if not valid_employee(person, allow_leaving=allow_leaving) or person.company_id is None:
        raise HttpError(409, "人员必须为有效内部员工且公司归属已确认")
    if current is None:
        if any([person.organization_id, person.position_id, person.manager_id]):
            raise HttpError(409, "任职事实与人员投影冲突，请先核实")
        return
    projected = {key: getattr(person, key) for key in assignment_ids(current)}
    if (
        assignment_ids(current) != projected
        or current.employment_type != person.employment_type
        or current.job_level != person.job_level
        or current.status != "ACTIVE"
        or current.effective_from > today
    ):
        raise HttpError(409, "当前任职事实、日期或人员投影冲突，请先核实")


def _require_no_same_name_position_in_department(department, position):
    """同部门不接受同名但编号不同的岗位，否则任职记录无法区分在用岗位。"""
    if position is None:
        return
    name = (position.position_name or "").strip()
    if not name:
        return
    rows = (
        EmploymentAssignment.objects.filter(
            organization=department,
            status="ACTIVE",
            effective_to__isnull=True,
            position__isnull=False,
        )
        .exclude(position_id=position.pk)
        .select_related("position")
    )
    for row in rows:
        if (row.position.position_name or "").strip() == name:
            raise HttpError(422, "同部门已有人使用同名岗位，请先合并岗位后再分配")


def target_resources(person, data, *, business_day=None):
    company = get_object_or_404(Organization.objects.select_for_update(), pk=data["company_id"])
    if company.organization_type != "COMPANY" or company.status != "ACTIVE":
        raise HttpError(422, "请选择启用的公司")
    if (
        company.parent_id is not None
        or company.company_id is not None
        or Organization.objects.filter(organization_type="COMPANY").count() != 1
    ):
        raise HttpError(409, "公司结构异常，请先核实")
    if person.company_id != company.pk:
        raise HttpError(422, "不允许改变人员的公司归属")
    department = get_object_or_404(
        Organization.objects.select_for_update(), pk=data["department_id"]
    )
    seen, node = set(), department
    while node.pk != company.pk:
        if node.pk in seen:
            raise HttpError(409, "部门层级存在循环")
        seen.add(node.pk)
        if (
            node.organization_type != "DEPARTMENT"
            or node.company_id != company.pk
            or node.status != "ACTIVE"
        ):
            raise HttpError(422, "部门或上级部门未启用或不属于本公司")
        if node.parent_id is None:
            raise HttpError(409, "部门未连接公司根，请先核实")
        node = get_object_or_404(Organization, pk=node.parent_id)
    if department.pk == company.pk:
        raise HttpError(422, "任职部门不能是公司节点")
    position = (
        get_object_or_404(Position.objects.select_for_update(), pk=data["position_id"])
        if data["position_id"] is not None
        else None
    )
    if position and (position.status != "ACTIVE" or position.company_id != company.pk):
        raise HttpError(422, "职位未启用或不属于本公司")
    _require_no_same_name_position_in_department(department, position)
    if position and position.department_id is not None:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from modules.organization.services import position_is_selectable

        # 已确认新岗位必须匹配任职部门且在业务日期可选。
        # 旧岗位仍保留原数据和原读取，不能把已确认岗位套回旧规则绕过检查。
        if position.department_id != department.pk or not position_is_selectable(
            position, business_day or datetime.now(ZoneInfo("Asia/Shanghai")).date()
        ):
            raise HttpError(422, "岗位与部门不匹配，或岗位尚未生效/已停用")
    manager = (
        get_object_or_404(Person.objects.select_for_update(), pk=data["manager_id"])
        if data["manager_id"] is not None
        else None
    )
    seen, node = {person.pk}, manager
    while node:
        if node.pk in seen:
            raise HttpError(422, "主管不能是本人、下属或形成汇报循环")
        seen.add(node.pk)
        if not valid_employee(node) or node.company_id != company.pk:
            raise HttpError(422, "主管链必须为本公司有效内部人员")
        node = get_object_or_404(Person, pk=node.manager_id) if node.manager_id else None
    return company, department, position, manager
