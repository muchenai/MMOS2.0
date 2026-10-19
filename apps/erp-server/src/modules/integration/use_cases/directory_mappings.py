"""稳定 ID 映射维护与查询；不写人员任职、LoginGrant 或登录身份。"""

import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import FeishuIdentity, UserPersonLink
from modules.organization import services as org
from modules.organization.models import (
    FeishuDepartmentMapping,
    FeishuPositionMapping,
    Organization,
    Position,
)

from ..dto.directory_review import (
    DepartmentMappingInput,
    PersonMappingInput,
    PositionMappingInput,
    SyncQuery,
)
from ..models import FeishuPersonMapping
from .sync_access import current_configs, full_scope, locked_config, object_scope, sync_context

KINDS = {
    "persons": (Person, FeishuPersonMapping, "person", PersonMappingInput),
    "departments": (Organization, FeishuDepartmentMapping, "organization", DepartmentMappingInput),
    "positions": (Position, FeishuPositionMapping, "position", PositionMappingInput),
}


def _targets(context, config, kind, *, writing=False):
    if kind not in KINDS:
        raise HttpError(422, "映射类型无效")
    model = KINDS[kind][0]
    rows = model.objects.filter(company=config.company)
    codes = ["integration.view_sync"]
    if writing:
        codes.append("integration.manage_mapping")
    if kind == "persons":
        codes += ["hr.view_people"] + (["hr.edit_person"] if writing else [])
        for code in codes:
            rows = rows.filter(object_scope(context, code).people_filter())
    elif kind == "departments":
        rows = rows.filter(organization_type="DEPARTMENT")
        codes += ["organization.view_departments"] + (
            ["organization.edit_department"] if writing else []
        )
        for code in codes:
            rows = rows.filter(object_scope(context, code).departments_filter())
    else:
        if not all(full_scope(object_scope(context, code)) for code in codes):
            return rows.none()
        reads = ["organization.view_positions"] + (
            ["organization.edit_position"] if writing else []
        )
        if any(context["scopes"][code] != "all" for code in reads):
            return rows.none()
    return rows


def _result(row, kind, config):
    target = getattr(row, KINDS[kind][2])
    name = (
        target.name
        if kind == "persons"
        else target.organization_name
        if kind == "departments"
        else target.position_name
    )
    external = (
        row.open_id
        if kind == "persons"
        else row.external_id
        if kind == "departments"
        else row.external_value
    )
    return dict(
        id=row.pk,
        kind=kind,
        target_id=target.pk,
        target_name=name,
        employee_no=target.employee_no if kind == "persons" else None,
        external_value=external,
        external_value_type={
            "persons": "OPEN_ID",
            "departments": "OPEN_DEPARTMENT_ID",
            "positions": "JOB_TITLE",
        }[kind],
        version=row.version,
        config_version=config.version,
        user_id=row.user_id if kind == "persons" else None,
        union_id=row.union_id if kind == "persons" else None,
    )


def directory_mappings(actor, config_id, kind, *, limit=20, offset=0, q=""):
    data = validated(SyncQuery, dict(limit=limit, offset=offset, q=q))
    context = sync_context(actor)
    config = get_object_or_404(current_configs(), pk=config_id)
    targets = _targets(context, config, kind)
    _, model, field, _ = KINDS[kind]
    rows = model.objects.filter(app_id=config.app_id, **{field + "__in": targets})
    rows = (
        rows.filter(tenant=config.tenant)
        if kind == "persons"
        else rows.filter(tenant_key=config.tenant.tenant_key)
    )
    if data["q"]:
        name = {
            "persons": "person__name",
            "departments": "organization__organization_name",
            "positions": "position__position_name",
        }[kind]
        external = {
            "persons": "open_id",
            "departments": "external_id",
            "positions": "external_value",
        }[kind]
        condition = Q(**{name + "__icontains": data["q"]}) | Q(
            **{external + "__icontains": data["q"]}
        )
        if kind == "persons":
            condition |= Q(person__employee_no__icontains=data["q"])
        rows = rows.filter(condition)
    total = rows.count()
    page = rows.select_related(field).order_by("pk")[
        data["offset"] : data["offset"] + data["limit"]
    ]
    return dict(items=[_result(row, kind, config) for row in page], total=total)


def _person_audit_snapshot(row):
    identifiers = dict(
        open_id=row.open_id,
        user_id=row.user_id,
        union_id=row.union_id,
        employee_no=row.employee_no_snapshot,
    )
    fingerprint = hashlib.sha256(
        json.dumps(identifiers, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    return dict(
        kind="person",
        target_id=row.person_id,
        version=row.version,
        external_fingerprint=fingerprint,
    )


def _person_mapping(actor, config, person, data):
    if person.assignment_version != data["target_version"]:
        raise HttpError(409, "人员任职已变化")
    if (
        person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or person.employment_status in {"LEFT", "LEAVING"}
        or person.employee_no != data["employee_no"]
    ):
        raise HttpError(422, "人员状态或员工编号不一致")
    return _persist_person_mapping(actor, config, person, data)


def _validate_person_mapping_identity(config, person, data):
    """Internal identity invariant shared by verified and legacy persistence."""
    linked_users = UserPersonLink.objects.filter(person=person).values("user_id")
    identities = FeishuIdentity.objects.filter(
        app_id=config.app_id, tenant_key=config.tenant.tenant_key
    )
    own = identities.filter(Q(user_id__in=linked_users) | Q(employee_no=person.employee_no))
    if (
        identities.filter(Q(user_id__in=linked_users) | Q(employee_no=person.employee_no))
        .exclude(open_id=data["open_id"])
        .exists()
        or identities.filter(open_id=data["open_id"])
        .exclude(employee_no=person.employee_no)
        .exists()
    ):
        raise HttpError(409, "现有登录身份与人员映射不一致，请人工核实")
    for field, identity_field in (("user_id", "feishu_user_id"), ("union_id", "union_id")):
        value = data[field]
        if value and (
            own.exclude(**{identity_field: ""}).exclude(**{identity_field: value}).exists()
            or identities.filter(**{identity_field: value})
            .exclude(open_id=data["open_id"])
            .exists()
        ):
            raise HttpError(409, "飞书稳定标识与现有登录身份不一致，请人工核实")
    if (
        UserPersonLink.objects.filter(
            user_id__in=identities.filter(open_id=data["open_id"]).values("user_id")
        )
        .exclude(person=person)
        .exists()
    ):
        raise HttpError(409, "现有登录身份已关联其他人员")


def _persist_person_mapping(actor, config, person, data):
    """Internal persistence only; callers own authorization and verification."""
    _validate_person_mapping_identity(config, person, data)
    row = (
        FeishuPersonMapping.objects.select_for_update()
        .filter(app_id=config.app_id, tenant=config.tenant, person=person)
        .first()
    )
    before = {} if row is None else _person_audit_snapshot(row)
    if row is None:
        if data["expected_version"] is not None:
            raise HttpError(409, "映射不存在")
        row = FeishuPersonMapping(app_id=config.app_id, tenant=config.tenant, person=person)
    elif row.version != data["expected_version"]:
        raise HttpError(409, "映射已变化，请重新读取")
    else:
        row.version += 1
    row.open_id, row.user_id, row.union_id = data["open_id"], data["user_id"], data["union_id"]
    row.employee_no_snapshot = person.employee_no
    try:
        with transaction.atomic():
            row.full_clean(validate_unique=False, validate_constraints=False)
            row.save()
    except IntegrityError:
        raise HttpError(409, "外部人员 ID 已映射其他人员") from None
    except ValidationError:
        raise HttpError(422, "人员映射不合法") from None
    audit.record_business_operation(
        actor=actor,
        action="feishu_mapping.saved",
        object_type="feishu_person_mapping",
        object_id=row.pk,
        before=before,
        after=_person_audit_snapshot(row),
    )
    return row


@transaction.atomic
def save_directory_mapping(actor, config_id, kind, target_id, data):
    org.lock_structure_mutation()
    # config 行锁与结构锁使同配置的并发绑定、改版按统一顺序串行。
    context = sync_context(actor, "integration.manage_mapping")
    iam.require_sync_operation(actor, "integration.view_sync")
    if kind not in KINDS:
        raise HttpError(422, "映射类型无效")
    data = validated(KINDS[kind][3], data)
    config = locked_config(config_id, data["config_version"])
    target = get_object_or_404(
        _targets(context, config, kind, writing=True).select_for_update(), pk=target_id
    )
    kwargs = dict(
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        target_version=data["target_version"],
        expected_version=data["expected_version"],
    )
    if kind == "persons":
        row = _person_mapping(actor, config, target, data)
    elif kind == "departments":
        row = org.bind_feishu_department(
            actor, organization_id=target.pk, external_id=data["external_id"], **kwargs
        )
    else:
        row = org.bind_feishu_position(
            actor,
            position_id=target.pk,
            external_value=data["external_value"],
            external_value_type=data["external_value_type"],
            **kwargs,
        )
    before_version = config.version
    config.version += 1
    config.save(update_fields=["version", "updated_at"])
    if kind == "persons":
        iam.advance_authorization_revision()
    result = _result(row, kind, config)
    audit.record_business_operation(
        actor=actor,
        action="feishu_mapping.config_changed",
        object_type="feishu_sync_config",
        object_id=config.pk,
        before={"config_version": before_version},
        after={
            "kind": kind,
            "target_id": target.pk,
            "version": row.version,
            "config_version": config.version,
        },
    )
    return result
