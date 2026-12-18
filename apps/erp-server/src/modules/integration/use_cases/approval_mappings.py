"""审批文本选项到 ERP 主键的显式绑定，授权与目标读取范围相交。"""

import hashlib

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.organization.models import WorkLocation
from modules.organization.services import lock_structure_mutation

from ..dto.approval_mapping import ApprovalTargetMappingInput
from ..dto.directory_review import SyncPageQuery
from ..feishu.approval_field_mapping import MAPPINGS
from ..models import ApprovalTargetMapping
from .directory_mappings import _targets
from .sync_access import current_configs, full_scope, object_scope, sync_context


def _mapping_config(actor, config_id, expected_version=None):
    from ..models import FeishuSyncConfig
    from .approval_execution_policy import execution_configs

    rows = FeishuSyncConfig.objects.filter(
        Q(pk__in=current_configs().values("pk")) | Q(pk__in=execution_configs().values("pk"))
    ).select_related("tenant", "company")
    if expected_version is not None:
        rows = rows.select_for_update(of=("self",))
    config = get_object_or_404(rows, pk=config_id)
    if execution_configs().filter(pk=config.pk).exists():
        iam.require_sync_operation(actor, "integration.configure_hr_approvals")
    if expected_version is not None and config.version != expected_version:
        raise HttpError(409, "同步配置或映射已变化，请重新读取")
    try:
        config.full_clean()
    except ValidationError:
        raise HttpError(409, "同步配置不合法，请人工核实") from None
    return config


def _field(kind):
    fields = {
        "departments": "department",
        "positions": "position",
        "work-locations": "work_location",
    }
    if kind not in fields:
        raise HttpError(422, "不支持该审批选项映射")
    return fields[kind]


def approval_targets_match_evidence(evidence):
    """人工放行持有结构锁，锁定审批所用的每个选项直到任职变更提交。"""
    mapping = MAPPINGS["POSITION_TRANSFER"]
    event = evidence.event
    if event.approval_code != mapping.approval_code:
        return False
    fields = {
        "POSITION_TRANSFER": ("department", "position"),
        "WORK_LOCATION_CHANGE": ("work_location",),
    }[evidence.change_type]
    for field in fields:
        mapping_id = getattr(evidence, field + "_mapping_id")
        if mapping_id is None:
            raise HttpError(409, "审批目标映射缺失，请先核对映射")
        if (
            not ApprovalTargetMapping.objects.select_for_update()
            .filter(
                pk=mapping_id,
                version=getattr(evidence, field + "_mapping_version"),
                config_id=event.config_id,
                approval_code=event.approval_code,
                widget_id=mapping.fields[field],
                kind=field.upper(),
                is_active=True,
            )
            .exists()
        ):
            return False
    return True


def _approval_targets(actor, context, config, kind, *, writing=False):
    if kind != "work-locations":
        return _targets(context, config, kind, writing=writing)
    iam.require_sync_operation(actor, "integration.configure_hr_approvals")
    rows = WorkLocation.objects.filter(deleted_at__isnull=True)
    codes = ["integration.view_sync"] + (["integration.manage_mapping"] if writing else [])
    if context["scopes"].get("organization.view_work_locations") != "all" or not all(
        full_scope(object_scope(context, code)) for code in codes
    ):
        return rows.none()
    return rows


def _result(row, kind, config):
    target = getattr(row, _field(kind))
    return dict(
        id=row.pk,
        kind=kind,
        target_id=target.pk,
        target_name=getattr(
            target,
            {
                "departments": "organization_name",
                "positions": "position_name",
                "work-locations": "name",
            }[kind],
        ),
        employee_no=None,
        external_value=row.external_value,
        external_value_type="APPROVAL_TEXT",
        version=row.version,
        config_version=config.version,
    )


def approval_target_mappings(actor, config_id, kind, *, limit=20, offset=0, q=""):
    field = _field(kind)
    data = validated(SyncPageQuery, dict(limit=limit, offset=offset, q=q))
    context = sync_context(actor)
    config = _mapping_config(actor, config_id)
    targets = _approval_targets(actor, context, config, kind)
    rows = ApprovalTargetMapping.objects.filter(
        config=config,
        kind=field.upper(),
        **{field + "__in": targets},
        is_active=True,
        approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code,
    )
    if data["q"]:
        rows = rows.filter(external_value__icontains=data["q"])
    total = rows.count()
    page = rows.select_related(field).order_by("pk")[
        data["offset"] : data["offset"] + data["limit"]
    ]
    return dict(items=[_result(row, kind, config) for row in page], total=total)


@transaction.atomic
def save_approval_target_mapping(actor, config_id, kind, payload):
    field = _field(kind)
    data = validated(ApprovalTargetMappingInput, payload)
    lock_structure_mutation()
    context = sync_context(actor, "integration.manage_mapping")
    iam.require_sync_operation(actor, "integration.view_sync")
    config = _mapping_config(actor, config_id, data["config_version"])
    allowed = _approval_targets(actor, context, config, kind, writing=True)
    target = get_object_or_404(allowed.select_for_update(), pk=data["target_id"])
    expected_status = "IN_USE" if kind == "work-locations" else "ACTIVE"
    if target.version != data["target_version"] or target.status != expected_status:
        raise HttpError(409, "目标组织资料已经变化，请重新选择")
    mapping = MAPPINGS["POSITION_TRANSFER"]
    row = (
        ApprovalTargetMapping.objects.select_for_update()
        .filter(
            config=config,
            approval_code=mapping.approval_code,
            widget_id=mapping.fields[field],
            external_value=data["external_value"],
        )
        .first()
    )
    if row:
        get_object_or_404(allowed, pk=getattr(row, field + "_id"))
        if row.version != data["expected_version"]:
            raise HttpError(409, "映射已经变化，请重新读取")
        row.version += 1
    else:
        if data["expected_version"] is not None:
            raise HttpError(409, "映射不存在")
        row = ApprovalTargetMapping(
            config=config,
            approval_code=mapping.approval_code,
            widget_id=mapping.fields[field],
            kind=field.upper(),
            external_value=data["external_value"],
        )
    setattr(row, field, target)
    row.is_active, row.updated_by = True, actor
    row.save()
    record_business_operation(
        actor=actor,
        action="feishu_mapping.saved",
        object_type="approval_target_mapping",
        object_id=row.pk,
        after=dict(
            kind=kind,
            target_id=target.pk,
            version=row.version,
            external_fingerprint=hashlib.sha256(row.external_value.encode()).hexdigest(),
        ),
    )
    return _result(row, kind, config)
