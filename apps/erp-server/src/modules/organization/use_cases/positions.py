"""公司级职位服务；旧部门外键只保留数据，不用于新业务判断。"""

from dataclasses import asdict
from uuid import uuid4

from django.db import transaction
from django.db.models.functions import Trim
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit

from ..models import Position
from ..schemas import CompanyResourceCommandInput
from ..types import PositionCommand
from .resource_validation import active_company, check_owned, check_version, operation_guard


@transaction.atomic
def save_position(actor, command: PositionCommand, position_id=None):
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    return _save_position(actor, command, position_id, operation_guard(actor))


def _save_position(actor, command, position_id, require):
    from modules.iam.services import advance_authorization_revision

    require("create_position" if position_id is None else "view_positions")
    if not isinstance(command, PositionCommand):
        raise HttpError(422, "职位维护必须使用明确的公司命令")
    data = validated(CompanyResourceCommandInput, asdict(command))
    position = (
        get_object_or_404(
            Position.objects.select_for_update().filter(deleted_at__isnull=True), pk=position_id
        )
        if position_id is not None
        else None
    )
    company = active_company(data["company_id"])
    check_owned(position, company)
    check_version(position, data["expected_version"])
    before = (
        {
            "position_name": position.position_name,
            "company_id": position.company_id,
            "status": position.status,
            "version": position.version,
            "assignment_access_preserved": position.assignment_access_preserved,
        }
        if position
        else {}
    )
    after = dict(position_name=data["name"], company_id=company.pk, status=data["status"])
    if position and position.status == "INACTIVE" and after["status"] == "ACTIVE":
        after["assignment_access_preserved"] = True
    changed = {key for key, value in after.items() if before.get(key) != value}
    if position:
        if "position_name" in changed:
            require("edit_position")
        if "status" in changed:
            require("set_position_status")
        if not changed:
            return position
    elif after["status"] != "ACTIVE":
        require("set_position_status")
    # 停用只禁止新选择，不删除原人员任职和授权。
    if (
        position
        and position.department_id
        and Position.objects.annotate(normalized_name=Trim("position_name"))
        .filter(
            department_id=position.department_id,
            normalized_name=after["position_name"],
            deleted_at__isnull=True,
        )
        .exclude(pk=position.pk)
        .exists()
    ):
        raise HttpError(409, "同部门已有同名岗位")
    if position and position.deleted_at is not None:
        raise HttpError(404, "岗位已删除")
    if position is None:
        position = Position.objects.create(
            position_code=f"POS-{uuid4().hex[:16].upper()}",
            position_name=after["position_name"],
            company=company,
            status=after["status"],
        )
        action = "position.created"
    else:
        for key, value in after.items():
            setattr(position, key, value)
        position.version += 1
        position.save(update_fields=[*after, "version", "updated_at"])
        action = "position.updated"
    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action=action,
        object_type="position",
        object_id=position.pk,
        before=before,
        after={**after, "version": position.version},
    )
    return position


@transaction.atomic
def update_position(actor, position_id, *, company_id, expected_version, name=None, status=None):
    """PATCH 在结构锁内合并省略字段，仍经唯一的职位命令写服务。"""
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    require = operation_guard(actor)
    require("view_positions")
    row = get_object_or_404(
        Position.objects.select_for_update().filter(deleted_at__isnull=True), pk=position_id
    )
    if row.company_id != company_id:
        raise HttpError(409, "公司归属缺失或冲突，请使用明确的升级回填清单处理")
    return _save_position(
        actor,
        PositionCommand(
            row.position_name if name is None else name,
            company_id,
            row.status if status is None else status,
            expected_version,
        ),
        position_id,
        require,
    )
