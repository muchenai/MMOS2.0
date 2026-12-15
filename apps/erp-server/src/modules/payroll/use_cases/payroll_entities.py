"""公司发薪主体（PayrollEntity）配置与快照留痕。

注意：
- 本表独立于 `organization.Organization`，绝不破坏组织树单公司不变量；
- 默认经数据迁移预置「沐晨」「橙晨」，所有下拉与下游均动态读取；
- 停用前校验无在用未结任务（例如该主体下存在同日冲突待核版本）；停用后历史引用保持只读可查。
"""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import attach_user_names

from ..models import PayrollEntity, PayrollEntityChange, PayrollProfileVersion
from .payroll_access import (
    PERM_MANAGE_ENTITIES,
    PERM_VIEW_ENTITIES,
    PERM_VIEW_PROFILES,
    has_payroll_permission,
    require_any_payroll_permission,
    require_payroll_permission,
)

CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,31}$")


def _snapshot(entity: PayrollEntity) -> dict:
    return {
        "code": entity.code,
        "name": entity.name,
        "taxpayer_id": entity.taxpayer_id,
        "region_note": entity.region_note,
        "is_enabled": entity.is_enabled,
        "version": entity.version,
    }


def _serialize_entity(entity: PayrollEntity, *, profile_count: int = 0) -> dict:
    return {
        "id": entity.pk,
        "code": entity.code,
        "name": entity.name,
        "taxpayer_id": entity.taxpayer_id,
        "region_note": entity.region_note,
        "is_enabled": entity.is_enabled,
        "version": entity.version,
        "profile_count": profile_count,
        "created_at": entity.created_at.isoformat(),
        "updated_at": entity.updated_at.isoformat(),
        "updated_by_name": getattr(entity, "updated_by_name", None),
    }


def list_payroll_entities(actor, *, enabled_only: bool = False, search: str = "") -> dict:
    require_payroll_permission(actor, PERM_VIEW_ENTITIES)
    query = PayrollEntity.objects.annotate(profile_count=Count("profiles", distinct=True)).order_by(
        "-is_enabled", "pk"
    )
    if enabled_only:
        query = query.filter(is_enabled=True)
    term = (search or "").strip()
    if term:
        query = query.filter(
            Q(code__icontains=term)
            | Q(name__icontains=term)
            | Q(taxpayer_id__icontains=term)
            | Q(region_note__icontains=term)
        )
    rows = list(query)
    attach_user_names(rows, id_field="updated_by_id", name_field="updated_by_name")
    return {
        "can_manage": has_payroll_permission(actor, PERM_MANAGE_ENTITIES),
        "items": [_serialize_entity(row, profile_count=row.profile_count) for row in rows],
        "total": len(rows),
    }


def payroll_entity_options(actor, *, enabled_only: bool = True) -> list[dict]:
    """供薪资档案等页面动态读取公司发薪主体下拉项。"""
    require_any_payroll_permission(actor, PERM_VIEW_ENTITIES, PERM_VIEW_PROFILES)
    query = PayrollEntity.objects.order_by("-is_enabled", "pk")
    if enabled_only:
        query = query.filter(is_enabled=True)
    return [
        {
            "id": row.pk,
            "code": row.code,
            "name": row.name,
            "taxpayer_id": row.taxpayer_id,
            "region_note": row.region_note,
            "is_enabled": row.is_enabled,
        }
        for row in query
    ]


def list_enabled_payroll_entities_internal() -> list[PayrollEntity]:
    """只读内部服务：供后续闭环二/三/四/五动态获取启用发薪主体。"""
    return list(PayrollEntity.objects.filter(is_enabled=True).order_by("pk"))


def get_payroll_entity(actor, entity_id: int) -> dict:
    require_payroll_permission(actor, PERM_VIEW_ENTITIES)
    entity = get_object_or_404(PayrollEntity, pk=entity_id)
    attach_user_names([entity], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_entity(entity, profile_count=entity.profiles.count())


@transaction.atomic
def create_payroll_entity(
    actor,
    *,
    code: str,
    name: str,
    taxpayer_id: str,
    region_note: str = "",
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_ENTITIES)
    clean_code = (code or "").strip().upper()
    clean_name = (name or "").strip()
    clean_taxpayer_id = (taxpayer_id or "").strip()
    if not CODE_PATTERN.fullmatch(clean_code):
        raise HttpError(422, "主体编码须为 2-32 位大写字母、数字、下划线或短横线")
    if not clean_name:
        raise HttpError(422, "公司发薪主体名称不可为空")
    if not clean_taxpayer_id:
        raise HttpError(422, "纳税人识别号不可为空")
    try:
        entity = PayrollEntity.objects.create(
            code=clean_code,
            name=clean_name,
            taxpayer_id=clean_taxpayer_id,
            region_note=(region_note or "").strip(),
            is_enabled=True,
            version=1,
            created_by=user,
            updated_by=user,
        )
    except IntegrityError:
        raise HttpError(409, "发薪主体编码或名称已存在，请更换后重试") from None
    change = PayrollEntityChange.objects.create(
        entity=entity,
        action=PayrollEntityChange.Action.CREATE,
        before_snapshot={},
        after_snapshot=_snapshot(entity),
        reason="新增公司发薪主体",
        actor=user,
    )
    record_business_operation(
        actor=user,
        action="payroll_entity.created",
        object_type="payroll_entity",
        object_id=entity.pk,
        after={
            "code": entity.code,
            "name": entity.name,
            "is_enabled": entity.is_enabled,
            "version": entity.version,
            "change_id": change.pk,
        },
    )
    attach_user_names([entity], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_entity(entity, profile_count=0)


@transaction.atomic
def update_payroll_entity(
    actor,
    entity_id: int,
    *,
    name: str,
    taxpayer_id: str = "",
    region_note: str = "",
    reason: str = "",
    expected_version: int,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_ENTITIES)
    entity = get_object_or_404(PayrollEntity.objects.select_for_update(), pk=entity_id)
    if entity.version != expected_version:
        raise HttpError(409, "发薪主体已被他人更新，请刷新后重试")
    clean_name = (name or "").strip()
    clean_taxpayer_id = (taxpayer_id or "").strip()
    if not clean_name:
        raise HttpError(422, "公司发薪主体名称不可为空")
    if not clean_taxpayer_id:
        raise HttpError(422, "纳税人识别号不可为空")
    before = _snapshot(entity)
    entity.name = clean_name
    entity.taxpayer_id = clean_taxpayer_id
    entity.region_note = (region_note or "").strip()
    entity.version += 1
    entity.updated_by = user
    try:
        entity.save(
            update_fields=[
                "name",
                "taxpayer_id",
                "region_note",
                "version",
                "updated_by",
                "updated_at",
            ]
        )
    except IntegrityError:
        raise HttpError(409, "发薪主体名称已被其他记录占用") from None
    change = PayrollEntityChange.objects.create(
        entity=entity,
        action=PayrollEntityChange.Action.UPDATE,
        before_snapshot=before,
        after_snapshot=_snapshot(entity),
        reason=(reason or "").strip() or "更新公司发薪主体资料",
        actor=user,
    )
    record_business_operation(
        actor=user,
        action="payroll_entity.updated",
        object_type="payroll_entity",
        object_id=entity.pk,
        after={
            "code": entity.code,
            "name": entity.name,
            "is_enabled": entity.is_enabled,
            "version": entity.version,
            "change_id": change.pk,
        },
    )
    attach_user_names([entity], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_entity(entity, profile_count=entity.profiles.count())


@transaction.atomic
def set_payroll_entity_enabled(
    actor,
    entity_id: int,
    *,
    is_enabled: bool,
    reason: str = "",
    expected_version: int,
) -> dict:
    user = require_payroll_permission(actor, PERM_MANAGE_ENTITIES)
    entity = get_object_or_404(PayrollEntity.objects.select_for_update(), pk=entity_id)
    if entity.version != expected_version:
        raise HttpError(409, "发薪主体已被他人更新，请刷新后重试")
    if entity.is_enabled == is_enabled:
        attach_user_names([entity], id_field="updated_by_id", name_field="updated_by_name")
        return _serialize_entity(entity, profile_count=entity.profiles.count())
    if not is_enabled:
        # 停用前校验无在用未结任务（当前闭环一校验不存在未处理同日冲突版本）
        pending_conflicts = PayrollProfileVersion.objects.filter(
            payroll_entity=entity,
            status=PayrollProfileVersion.Status.CONFLICT_PENDING,
        ).count()
        if pending_conflicts > 0:
            raise HttpError(
                409,
                f"该发薪主体下仍有 {pending_conflicts} 条同日冲突待核薪资版本未处理，暂不可停用",
            )
    before = _snapshot(entity)
    entity.is_enabled = is_enabled
    entity.version += 1
    entity.updated_by = user
    entity.save(update_fields=["is_enabled", "version", "updated_by", "updated_at"])
    action = PayrollEntityChange.Action.ENABLE if is_enabled else PayrollEntityChange.Action.DISABLE
    change = PayrollEntityChange.objects.create(
        entity=entity,
        action=action,
        before_snapshot=before,
        after_snapshot=_snapshot(entity),
        reason=(reason or "").strip() or ("启用发薪主体" if is_enabled else "停用发薪主体"),
        actor=user,
    )
    record_business_operation(
        actor=user,
        action="payroll_entity.enabled" if is_enabled else "payroll_entity.disabled",
        object_type="payroll_entity",
        object_id=entity.pk,
        after={
            "code": entity.code,
            "name": entity.name,
            "is_enabled": entity.is_enabled,
            "version": entity.version,
            "change_id": change.pk,
        },
    )
    attach_user_names([entity], id_field="updated_by_id", name_field="updated_by_name")
    return _serialize_entity(entity, profile_count=entity.profiles.count())


def payroll_entity_changes(actor, entity_id: int) -> list[dict]:
    require_payroll_permission(actor, PERM_VIEW_ENTITIES)
    entity = get_object_or_404(PayrollEntity, pk=entity_id)
    rows = list(entity.changes.order_by("-created_at", "-pk")[:100])
    attach_user_names(rows, id_field="actor_id", name_field="actor_name")
    return [
        {
            "id": row.pk,
            "entity_id": row.entity_id,
            "action": row.action,
            "before_snapshot": row.before_snapshot,
            "after_snapshot": row.after_snapshot,
            "reason": row.reason,
            "actor_name": getattr(row, "actor_name", None),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
