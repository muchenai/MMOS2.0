"""MMOS-12 work locations; no inferred migration of legacy work_location text."""

from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation

from ..location_schemas import WorkLocationCreate, WorkLocationUpdate
from ..models import WorkLocation
from .resource_validation import check_version, operation_guard
from .resource_validity import ValidityMode, resource_is_selectable

# MMOS-12 待接入：入职清单通过公开服务读取可用地点；旧文本须经预检确认后关联。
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
        items=[_entry(row, day) for row in WorkLocation.objects.order_by("name", "pk")],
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
            if existing.created_by_id != actor.pk or any(
                getattr(existing, key) != value for key, value in values.items()
            ):
                raise HttpError(409, "请求编号已使用，请重新加载核对")
            return _entry(existing, _day())
        row = None
    else:
        row = get_object_or_404(WorkLocation.objects.select_for_update(), pk=location_id)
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
