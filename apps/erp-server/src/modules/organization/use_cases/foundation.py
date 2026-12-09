"""部门、岗位完整表单服务；仅写组织自己的表，不替HR改员工任职。"""

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import Trim
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.hr.models import Person
from modules.iam.models import UserPersonLink

from ..foundation_schemas import DepartmentProfileInput, PositionProfileInput, StructureDeleteInput
from ..models import Organization, Position
from ..types import DepartmentCommand, PositionCommand
from .department_authorization import department_guard, visible_department
from .resource_references import first_reference_label
from .resource_validation import (
    active_company,
    check_version,
    operation_guard,
    structure_read_snapshot,
)
from .resource_validity import ValidityMode, resource_is_selectable


def _lock():
    from ..services import lock_structure_mutation

    lock_structure_mutation()


def _valid_manager(person_id, company_id):
    # 按稳定人员ID核验，不允许只填姓名，更不自动创建账号。
    person = Person.objects.filter(pk=person_id).first()
    if person is None:
        raise HttpError(422, "请选择有效的经理人员")
    if (
        person.company_id != company_id
        or person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or person.employment_status not in (None, "EMPLOYED")
    ):
        raise HttpError(422, "请选择本公司有效内部人员")
    return person


def _manager_user(user_id, company_id):
    if user_id is None:
        return
    link = UserPersonLink.objects.select_related("user").filter(user_id=user_id).first()
    if link is None:
        raise HttpError(422, "请选择已关联人员的有效经理账号")
    _valid_manager(link.person_id, company_id)
    if not link.user.is_active:
        raise HttpError(422, "部门经理账号已停用")


def _replay(model, actor, data, fields):
    key = data.get("idempotency_key")
    if not key:
        raise HttpError(422, "新增必须提供请求编号")
    row = model.objects.filter(creation_key=key).first()
    if row and (
        row.deleted_at
        or row.creation_actor_id != actor.pk
        or any(getattr(row, field) != data[source] for field, source in fields.items())
    ):
        raise HttpError(409, "请求编号已使用，请重新核对")
    return row


def _record(actor, kind, row, before, after):
    # 留痕与业务修改处于同一事务；失败会把整次表单操作撤回。
    audit.record_business_operation(
        actor=actor,
        action=f"{kind}.updated",
        object_type=kind,
        object_id=row.pk,
        before={k: str(v) if v is not None else None for k, v in before.items()},
        after={k: str(v) if v is not None else None for k, v in after.items()},
    )


@transaction.atomic
def save_department_profile(actor, payload, *, department_id=None):
    from ..services import save_department

    _lock()
    data = validated(DepartmentProfileInput, payload)
    guard = department_guard(actor)
    scope, require, _ = guard
    scope("view_departments")
    row = visible_department(scope, department_id) if department_id is not None else None
    if row is None:
        scope("create_department")
    else:
        check_version(row, data["expected_version"])
    starting_version = row.version if row else None
    company = active_company(data["company_id"])
    fields = {
        "organization_name": "name",
        "company_id": "company_id",
        "parent_id": "parent_id",
        "status": "status",
        "sort_order": "sort_order",
        "remarks": "remarks",
        "manager_user_id": "manager_user_id",
    }
    if row is None:
        replay = _replay(Organization, actor, data, fields)
        if replay:
            # 即使请求是重试，也重新检查当前对象的读取范围。
            return visible_department(scope, replay.pk)
    if row is None or row.manager_user_id != data["manager_user_id"]:
        _manager_user(data["manager_user_id"], company.pk)
    extra = {k: data[k] for k in ("sort_order", "remarks", "manager_user_id")}
    before = {k: getattr(row, k) for k in extra} if row else {}
    if row and extra != before:
        require("edit_department", [row.pk])
    row = save_department(
        actor,
        DepartmentCommand(
            data["name"], company.pk, data["parent_id"], data["status"], data["expected_version"]
        ),
        department_id,
    )
    if before != extra:
        for key, value in extra.items():
            setattr(row, key, value)
        # 基础保存已递增时不重复加；一次完整修改只产生一个新版本。
        if starting_version is None or row.version == starting_version:
            row.version += 1
        row.save(update_fields=[*extra, "version", "updated_at"])
        from modules.iam.services import advance_authorization_revision

        advance_authorization_revision()
        _record(actor, "department", row, before, extra)
    if department_id is None:
        row.creation_key, row.creation_actor = data["idempotency_key"], actor
        row.save(update_fields=["creation_key", "creation_actor"])
    return row


def _department(company, department_id, *, existing=False):
    from modules.iam.services import company_department_valid, company_existing_department_valid

    row = Organization.objects.filter(pk=department_id, deleted_at__isnull=True).first()
    if row is None:
        raise HttpError(422, "请选择有效部门")
    context = {"departments": {r.pk: r for r in Organization.objects.all()}}
    valid = company_existing_department_valid if existing else company_department_valid
    if row.company_id != company.pk or not valid(row.pk, company.pk, context):
        raise HttpError(422, "请选择本公司已启用的部门，其上级也必须有效")
    return row


@transaction.atomic
def save_position_profile(actor, payload, *, position_id=None):
    from ..services import save_position

    _lock()
    require = operation_guard(actor)
    require("view_positions")
    require("create_position" if position_id is None else "edit_position")
    data = validated(PositionProfileInput, payload)
    company = active_company(data["company_id"])
    row = (
        get_object_or_404(
            Position.objects.select_for_update(), pk=position_id, deleted_at__isnull=True
        )
        if position_id is not None
        else None
    )
    starting_version = row.version if row else None
    source_options = position_configuration_options(actor, company_id=company.pk)
    for field in ("key_position_type", "bonus_level"):
        value = data[field]
        if value is None:
            data[field] = getattr(row, field) if row else ""
        else:
            value = value.strip()
            if (
                value
                and value not in source_options[field]
                and (row is None or value != getattr(row, field))
            ):
                raise HttpError(422, "请选择已确认的岗位来源选项")
            data[field] = value
    # 原归属不变时允许维护沿用的停用部门；新建和移入仍要求启用。
    department = _department(
        company,
        data["department_id"],
        existing=row is not None and row.department_id == data["department_id"],
    )
    fields = {
        "position_name": "name",
        "company_id": "company_id",
        "status": "status",
        "department_id": "department_id",
        "default_manager_id": "default_manager_id",
        "validity_mode": "validity_mode",
        "valid_from": "valid_from",
        "valid_until": "valid_until",
        "key_position_type": "key_position_type",
        "bonus_level": "bonus_level",
    }
    if row is None:
        replay = _replay(Position, actor, data, fields)
        if replay:
            return replay
    else:
        check_version(row, data["expected_version"])
        # 有人员或授权的旧岗位不可直接改归属；不借编辑配置替员工调岗。
        if (
            row.department_id is not None
            and row.department_id != department.pk
            and first_reference_label(row)
        ):
            raise HttpError(409, "岗位已有人员或其他引用，请先核对归属，不能直接移动")
    if data["default_manager_id"] is not None and (
        row is None or row.default_manager_id != data["default_manager_id"]
    ):
        _valid_manager(data["default_manager_id"], company.pk)
    if (
        Position.objects.annotate(normalized_name=Trim("position_name"))
        .filter(department=department, normalized_name=data["name"], deleted_at__isnull=True)
        .exclude(pk=position_id)
        .exists()
    ):
        raise HttpError(409, "同部门已有同名岗位")
    extra = {
        key: data[key]
        for key in (
            "department_id",
            "default_manager_id",
            "validity_mode",
            "valid_from",
            "valid_until",
            "key_position_type",
            "bonus_level",
        )
    }
    before = {key: getattr(row, key) for key in extra} if row else {}
    row = save_position(
        actor,
        PositionCommand(data["name"], company.pk, data["status"], data["expected_version"]),
        position_id,
    )
    if before != extra:
        for key, value in extra.items():
            setattr(row, key, value)
        # 基础保存已递增时不重复加；一次完整修改只产生一个新版本。
        if starting_version is None or row.version == starting_version:
            row.version += 1
        row.save(update_fields=[*extra, "version", "updated_at"])
        _record(actor, "position", row, before, extra)
    if position_id is None:
        row.creation_key, row.creation_actor = data["idempotency_key"], actor
        row.save(update_fields=["creation_key", "creation_actor"])
    return row


def position_configuration_options(actor, *, company_id):
    require = operation_guard(actor)
    require("view_positions")
    active_company(company_id, lock=False)
    configured = getattr(settings, "HR_POSITION_SOURCE_OPTIONS", {})
    result = {}
    for field in ("key_position_type", "bonus_level"):
        source = configured.get(field, []) if isinstance(configured, dict) else []
        verified = (
            [value.strip() for value in source if isinstance(value, str) and value.strip()]
            if isinstance(source, list)
            else []
        )
        existing = (
            Position.objects.filter(company_id=company_id, deleted_at__isnull=True)
            .exclude(**{field: ""})
            .values_list(field, flat=True)
        )
        result[field] = sorted(set(verified) | set(existing))
    return result


@transaction.atomic
def delete_structure_resource(actor, payload, *, kind, object_id):
    from modules.iam.services import advance_authorization_revision

    _lock()
    data = validated(StructureDeleteInput, payload)
    if kind == "department":
        scope, require, _ = department_guard(actor)
        row = visible_department(scope, object_id)
        require("delete_department", [row.pk])
    elif kind == "position":
        require = operation_guard(actor)
        require("view_positions")
        require("delete_position")
        row = get_object_or_404(Position.objects.select_for_update(), pk=object_id)
    else:
        raise HttpError(422, "不支持的组织资源")
    if row.deleted_at:
        if data["expected_version"] != row.version - 1:
            raise HttpError(409, "删除版本不匹配")
        return {"deleted": True}
    check_version(row, data["expected_version"])
    # 历史引用也保护，不能只因关联停用/软删除就把它当成无引用。
    reference = first_reference_label(row)
    if reference:
        raise HttpError(409, f"仍有下级、人员或其他关联（{reference}），请先处理引用")
    before_status = row.status
    row.deleted_at, row.status = timezone.now(), "INACTIVE"
    row.version += 1
    row.save(update_fields=["deleted_at", "status", "version", "updated_at"])
    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action=f"{kind}.deleted",
        object_type=kind,
        object_id=row.pk,
        before={"status": before_status},
        after={"status": "INACTIVE"},
    )
    return {"deleted": True}


@structure_read_snapshot()
def manager_options(
    actor,
    *,
    company_id,
    department_id=None,
    search="",
    selected_user_id=None,
    selected_person_id=None,
):
    # 只返回配置经理所需的少量资料，不开放员工花名册或敏感字段。
    if department_id is not None:
        scope, require, _ = department_guard(actor)
        department = visible_department(scope, department_id, lock=False)
        require("edit_department", [department.pk])
        if department.company_id != company_id:
            raise HttpError(422, "部门公司不匹配")
    else:
        require = operation_guard(actor)
        require("view_positions")
        from django.core.exceptions import PermissionDenied

        try:
            require("edit_position")
        except PermissionDenied:
            require("create_position")
    active_company(company_id, lock=False)
    base_people = Person.objects.filter(
        company_id=company_id, status="ACTIVE", person_type="INTERNAL"
    ).exclude(employment_status__in=["LEFT", "LEAVING"])
    if department_id is not None:
        # 部门经理必须具备有效 MMOS 登录账号，先过滤再切片避免无账号人员挤占名额。
        base_people = base_people.filter(
            Exists(UserPersonLink.objects.filter(person_id=OuterRef("pk"), user__is_active=True))
        )
    keyword = search.strip()
    filtered = base_people
    if keyword:
        filtered = filtered.filter(Q(name__icontains=keyword) | Q(employee_no__icontains=keyword))
    people = list(filtered.order_by("pk")[:50])
    included_ids = {person.pk for person in people}
    pinned = []
    if selected_user_id is not None:
        selected_by_user = base_people.filter(
            Exists(
                UserPersonLink.objects.filter(
                    person_id=OuterRef("pk"), user_id=selected_user_id, user__is_active=True
                )
            )
        ).first()
        if selected_by_user and selected_by_user.pk not in included_ids:
            pinned.append(selected_by_user)
            included_ids.add(selected_by_user.pk)
    if selected_person_id is not None:
        selected_by_person = base_people.filter(pk=selected_person_id).first()
        if selected_by_person and selected_by_person.pk not in included_ids:
            pinned.append(selected_by_person)
            included_ids.add(selected_by_person.pk)
    if pinned:
        people = pinned + people
    links = {
        r.person_id: r.user_id
        for r in UserPersonLink.objects.filter(person__in=people, user__is_active=True)
    }
    return [
        dict(person_id=p.pk, employee_no=p.employee_no, name=p.name, user_id=links.get(p.pk))
        for p in people
    ]


def position_is_selectable(row, business_day, *, context=None):
    """供其他模块调用的判断；没有确认部门/有效期的旧岗位不供新选择。"""
    if (
        row.deleted_at
        or not row.department_id
        or row.validity_mode not in ValidityMode._value2member_map_
    ):
        return False
    from modules.iam.services import company_department_valid

    if context is None:
        context = {"departments": {r.pk: r for r in Organization.objects.all()}}
    return company_department_valid(
        row.department_id, row.company_id, context
    ) and resource_is_selectable(
        business_enabled=row.status == "ACTIVE",
        mode=ValidityMode(row.validity_mode),
        business_day=business_day,
        valid_from=row.valid_from,
        valid_until=row.valid_until,
    )


def is_department_manager(actor, department_id, *, context=None):
    """只确认当前经理对应关系；调用方仍须检查培训操作权限和资料范围。

    批量调用方可传入一次加载的组织字典，避免每个部门都重复全表加载。
    """
    if not actor or not actor.is_active:
        return False
    if context is not None:
        row = context["departments"].get(department_id)
    else:
        row = Organization.objects.filter(
            pk=department_id, deleted_at__isnull=True, organization_type="DEPARTMENT"
        ).first()
    if not row or row.manager_user_id != actor.pk:
        return False
    from modules.iam.services import company_existing_department_valid

    if context is None:
        context = {"departments": {r.pk: r for r in Organization.objects.all()}}
    if not company_existing_department_valid(row.pk, row.company_id, context):
        return False
    try:
        _manager_user(actor.pk, row.company_id)
    except (HttpError, Http404):
        return False
    return True
