"""维护工作地点清单，历史地点文本须经核对后关联。"""

from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation

from ..location_schemas import WorkLocationCreate, WorkLocationDelete, WorkLocationUpdate
from ..models import WorkLocation
from .resource_validation import check_version, operation_guard
from .resource_validity import ValidityMode, resource_is_selectable

# 入职办理通过地点服务校验选项，旧地点文本须经核对后关联。
FIELDS = ("name", "address", "status", "validity_mode", "valid_from", "valid_until")


def _day():
    return timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))


def _entry(row, day):
    return {key: getattr(row, key) for key in FIELDS} | dict(
        id=row.pk,
        code=row.code,
        version=row.version,
        source_code=row.source_code,
        source_changed_location=row.source_changed_location,
        selectable=resource_is_selectable(
            business_enabled=row.status == WorkLocation.Status.IN_USE,
            mode=ValidityMode(row.validity_mode),
            business_day=day,
            valid_from=row.valid_from,
            valid_until=row.valid_until,
        ),
    )


def list_work_locations(actor):
    # 每次查询重新鉴权；页面隐藏按钮不能代替服务端权限。
    operation_guard(actor)("view_work_locations")
    day = _day()
    return dict(
        items=[
            _entry(row, day)
            for row in WorkLocation.objects.filter(deleted_at__isnull=True).order_by("name", "pk")
        ],
        business_day=day,
    )


@transaction.atomic
def save_work_location(actor, payload, *, location_id=None):
    from ..services import lock_structure_mutation

    # 与现有组织维护共用事务锁，避免并发重名及防重检查之间发生竞争。
    lock_structure_mutation()
    require = operation_guard(actor)
    require("create_work_location" if location_id is None else "edit_work_location")
    require("view_work_locations")
    data = validated(WorkLocationCreate if location_id is None else WorkLocationUpdate, payload)
    values = {key: data[key] for key in FIELDS}
    if location_id is None:
        # 新增重试只复用同一操作者、同一内容的请求，不凭名称覆盖已有地点。
        existing = WorkLocation.objects.filter(creation_key=data["idempotency_key"]).first()
        if existing:
            # 已删除请求不重新建档；同名新地点须使用新的请求编号。
            if existing.deleted_at is not None:
                raise HttpError(409, "原请求创建的地点已删除，请重新新增")
            if existing.created_by_id != actor.pk or any(
                getattr(existing, key) != value for key, value in values.items()
            ):
                raise HttpError(409, "请求编号已使用，请重新加载核对")
            return _entry(existing, _day())
        row = None
    else:
        row = get_object_or_404(
            WorkLocation.objects.select_for_update().filter(deleted_at__isnull=True), pk=location_id
        )
        # 修改必须基于已读取的版本；冲突交用户核对，不自动覆盖其他人的改动。
        check_version(row, data["expected_version"])
    before = {key: getattr(row, key) for key in FIELDS} if row else {}
    if row and before == values:
        return _entry(row, _day())
    try:
        with transaction.atomic():
            if row is None:
                row = WorkLocation.objects.create(
                    **values,
                    code="LOC-" + uuid4().hex[:16].upper(),
                    creation_key=data["idempotency_key"],
                    created_by=actor,
                )
            else:
                for key, value in values.items():
                    setattr(row, key, value)
                row.version += 1
                row.save(update_fields=[*FIELDS, "version", "updated_at"])
    except IntegrityError:
        raise HttpError(409, "工作地点名称或请求编号已存在") from None
    # 审计和业务写入同一事务：审计失败时，地点修改也必须回滚。
    record_business_operation(
        actor=actor,
        action="work_location.updated" if before else "work_location.created",
        object_type="work_location",
        object_id=row.pk,
        before={key: str(value) if value is not None else None for key, value in before.items()},
        after={key: str(value) if value is not None else None for key, value in values.items()},
    )
    return _entry(row, _day())


@transaction.atomic
def delete_work_location(actor, payload, *, location_id):
    """2.8.0第4.2节：无引用才可删除，有引用应使用弃用或停用。"""
    from ..services import lock_structure_mutation

    # 所有组织写操作共用锁，检查和删除在同一个事务中完成。
    lock_structure_mutation()
    require = operation_guard(actor)
    require("view_work_locations")
    require("delete_work_location")
    data = validated(WorkLocationDelete, payload)
    row = get_object_or_404(WorkLocation.objects.select_for_update(), pk=location_id)
    # 重复请求返回已完成结果，既不复活地点，也不重复记录删除审计。
    if row.deleted_at is not None:
        if data["expected_version"] != row.version - 1:
            raise HttpError(409, "地点已删除，版本不匹配")
        return {"deleted": True}
    check_version(row, data["expected_version"])
    # 不级联清理引用。以后其他表关联地点时，这里同样拒绝删除。
    for relation in row._meta.related_objects:
        field = relation.field
        if relation.related_model._base_manager.filter(**{field.name: row.pk}).exists():
            raise HttpError(409, "地点已有业务引用，请使用弃用或永久停用")
    # 旧人员表仍用文字保存地点。名字相同只表示可能关联，不能直接判定无引用。
    # 也核对本地点曾用名，防止先改名再删除绕过保护；这里只读，不自动关联人员。
    from django.db.models.functions import Trim

    from modules.audit.models import BusinessOperation
    from modules.hr.models import Person

    possible_names = {row.name}
    snapshots = BusinessOperation.objects.filter(
        object_type="work_location", object_id=row.pk
    ).values_list("before", "after")
    for before, after in snapshots:
        for snapshot in (before, after):
            if isinstance(snapshot.get("name"), str):
                possible_names.add(snapshot["name"])
    if (
        Person.objects.annotate(legacy_location=Trim("work_location"))
        .filter(legacy_location__in=possible_names)
        .exists()
    ):
        raise HttpError(409, "存在同名或曾用名的旧人员地点，请先核验关联，或使用弃用/停用")
    # 来源映射未核验时，不能声称已经查清源端引用，先保留导入记录。
    if row.source_code or row.source_changed_location:
        raise HttpError(409, "来源地点引用尚待核验，请使用弃用或永久停用")
    row.deleted_at = timezone.now()
    row.version += 1
    row.save(update_fields=["deleted_at", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="work_location.deleted",
        object_type="work_location",
        object_id=row.pk,
        before={"name": row.name},
        after={},
    )
    return {"deleted": True}


def work_location_for_business(actor, location_id, *, business_day):
    """供有权限的人员业务校验新选择；不写人员，也不代替办理/审批权限。"""
    operation_guard(actor)("view_work_locations")
    row = selectable_work_location(location_id, business_day=business_day)
    return {
        "id": row.pk,
        "name": row.name,
        "version": row.version,
        "business_day": business_day,
    }


def selectable_work_location_options(*, business_day, search):
    """Return only names and IDs to an already-authorized business caller."""
    rows = (
        WorkLocation.objects.filter(
            deleted_at__isnull=True,
            status=WorkLocation.Status.IN_USE,
            name__icontains=search,
        )
        .filter(
            Q(validity_mode=ValidityMode.ALWAYS_ENABLED)
            | Q(
                validity_mode=ValidityMode.DATE_RANGE,
                valid_from__lte=business_day,
                valid_until__gte=business_day,
            )
        )
        .order_by("name", "pk")
        .values_list("pk", "name")[:50]
    )
    return [{"id": pk, "label": name} for pk, name in rows]


def selectable_work_location(location_id, *, business_day):
    """供已核验执行权限的业务服务验证地点。"""
    row = get_object_or_404(WorkLocation, pk=location_id, deleted_at__isnull=True)
    if not _entry(row, business_day)["selectable"]:
        raise HttpError(422, "工作地点在对应业务日期不可选")
    return row
