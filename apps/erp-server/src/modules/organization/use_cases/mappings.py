"""组织拥有稳定部门/职位映射；公开写入口不接受无用户的旧绑定协议。"""

import hashlib

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.iam.types import OrganizationObjectScope

from ..models import FeishuDepartmentMapping, FeishuPositionMapping, Organization, Position


def _guard(actor, kind, app_id, tenant_key, company_id):
    from modules.iam import services as iam
    from modules.integration.models import FeishuSyncConfig

    iam.require_sync_operation(actor, "integration.manage_mapping")
    iam.require_sync_operation(actor, "integration.view_sync")
    if app_id != settings.FEISHU_CLIENT_ID or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        raise PermissionDenied
    if Organization.objects.filter(organization_type="COMPANY").count() != 1:
        raise HttpError(409, "公司归属尚未确认")
    if not FeishuSyncConfig.objects.filter(
        app_id=app_id,
        tenant__tenant_key=tenant_key,
        tenant__status="ACTIVE",
        company_id=company_id,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__parent__isnull=True,
        company__company__isnull=True,
    ).exists():
        raise PermissionDenied
    context = iam.business_authorization_summary(actor, granular=True)
    if kind == "department":
        rows = Organization.objects.filter(company_id=company_id, organization_type="DEPARTMENT")
        for code in (
            "integration.view_sync",
            "integration.manage_mapping",
            "organization.view_departments",
            "organization.edit_department",
        ):
            scope = context["object_scopes"].get(code, OrganizationObjectScope())
            rows = rows.filter(scope.departments_filter())
        return rows
    for code in ("integration.view_sync", "integration.manage_mapping"):
        scope = context["object_scopes"].get(code, OrganizationObjectScope())
        if not (
            scope.has_grant
            and scope.allow_all
            and not scope.deny_departments
            and not scope.deny_people
        ):
            raise PermissionDenied
    if any(
        context["scopes"][code] != "all"
        for code in ("organization.view_positions", "organization.edit_position")
    ):
        raise PermissionDenied
    return Position.objects.filter(company_id=company_id)


def _save(actor, row, expected_version):
    kind = "department" if isinstance(row, FeishuDepartmentMapping) else "position"
    target_id = row.organization_id if kind == "department" else row.position_id
    before = {}
    if row.pk:
        old = type(row).objects.get(pk=row.pk)
        before = _audit_snapshot(old, kind, target_id)
    if row.pk is None:
        if expected_version is not None:
            raise HttpError(409, "映射不存在，请重新读取")
    elif type(expected_version) is not int or expected_version != row.version:
        raise HttpError(409, "映射已变化，请重新读取")
    else:
        row.version += 1
    try:
        with transaction.atomic():
            row.full_clean(validate_unique=False, validate_constraints=False)
            row.save()
    except ValidationError:
        raise HttpError(422, "映射字段或归属不合法") from None
    except IntegrityError:
        raise HttpError(409, "外部标识或本地目标已有映射") from None
    from modules.iam.services import advance_authorization_revision

    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action="feishu_mapping.saved",
        object_type=f"feishu_{kind}_mapping",
        object_id=row.pk,
        before=before,
        after=_audit_snapshot(row, kind, target_id),
    )
    return row


def _audit_snapshot(row, kind, target_id):
    external = row.external_id if kind == "department" else row.external_value
    return dict(
        kind=kind,
        target_id=target_id,
        version=row.version,
        external_fingerprint=hashlib.sha256(external.encode()).hexdigest(),
    )


@transaction.atomic
def bind_feishu_department(
    actor,
    *,
    app_id,
    tenant_key,
    company_id,
    external_id,
    organization_id,
    target_version,
    expected_version=None,
):
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    department = get_object_or_404(
        _guard(actor, "department", app_id, tenant_key, company_id).select_for_update(),
        pk=organization_id,
    )
    if department.status != "ACTIVE" or department.version != target_version:
        raise HttpError(409, "部门已变化或停用")
    row = (
        FeishuDepartmentMapping.objects.select_for_update()
        .filter(app_id=app_id, tenant_key=tenant_key, organization=department)
        .first()
    )
    row = row or FeishuDepartmentMapping(
        app_id=app_id, tenant_key=tenant_key, organization=department
    )
    row.external_id = external_id
    return _save(actor, row, expected_version)


@transaction.atomic
def bind_feishu_position(
    actor,
    *,
    app_id,
    tenant_key,
    company_id,
    external_value,
    external_value_type,
    position_id,
    target_version,
    expected_version=None,
):
    from ..services import lock_structure_mutation

    lock_structure_mutation()
    position = get_object_or_404(
        _guard(actor, "position", app_id, tenant_key, company_id).select_for_update(),
        pk=position_id,
    )
    if position.status != "ACTIVE" or position.version != target_version:
        raise HttpError(409, "职位已变化或停用")
    row = (
        FeishuPositionMapping.objects.select_for_update()
        .filter(app_id=app_id, tenant_key=tenant_key, position=position)
        .first()
    )
    row = row or FeishuPositionMapping(app_id=app_id, tenant_key=tenant_key, position=position)
    row.external_value, row.external_value_type = external_value, external_value_type
    return _save(actor, row, expected_version)
