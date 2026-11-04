"""Global settings; saving a dictionary never reinterprets historical output."""

from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import (
    attach_user_names,
    business_permissions_enabled,
    project_authorization_summary,
)

from ..models import (
    OutputPersonType,
    OutputPersonTypeAlias,
    OutputPersonTypeRegistry,
    OutputPersonTypeRegistryRevision,
)
from .output_access import VIEW
from .output_person_type_registry import normalize_type_alias

CONFIGURE = "annotation.configure_output_person_types"
RESERVED = frozenset({"内部", "internal", "外部", "external", "项目汇总", "summary"})


def person_type_permissions(actor):
    granular = business_permissions_enabled()
    summary = project_authorization_summary(
        actor, granular=granular, permission_codes=(CONFIGURE, VIEW)
    )
    scopes = summary["scopes"]
    manage = scopes.get(CONFIGURE) == "all"
    allowed = {scopes.get(VIEW, "none")}
    if not granular:
        if scopes.get("annotation.change_project", "none") != "none":
            allowed.add("self")
        allowed.add(scopes.get("annotation.manage_all_projects", "none"))
    owners = {"all": {"self", "other"}, "self": {"self"}, "all_except_self": {"other"}}
    allowed_owners = set().union(*(owners.get(scope, set()) for scope in allowed))
    denied_owners = set().union(
        *(owners.get(scope, set()) for scope in summary["denied_scopes"].get(VIEW, []))
    )
    view = bool(allowed_owners - denied_owners)
    # Global dictionary authority is independent of project-output data access.
    return {"can_view": manage or view, "can_manage": manage}


def require_person_type_access(actor, *, manage=False):
    permissions = person_type_permissions(actor)
    if not permissions["can_manage" if manage else "can_view"]:
        raise PermissionDenied
    return permissions


def _row(item, aliases):
    return {
        "id": item.pk,
        "code": item.code,
        "billing_key": item.billing_key,
        "name": item.name,
        "aliases": [
            alias.value
            for alias in aliases
            if alias.enabled and alias.normalized != normalize_type_alias(item.name)
        ],
        "enabled": item.enabled,
        "notes": item.notes,
        "version": item.version,
        "updated_by_name": item.updated_by_name,
        "updated_at": item.updated_at,
    }


def list_output_person_types(actor, *, search="", status="", offset=0, limit=20):
    permissions = require_person_type_access(actor)
    if offset < 0 or not 1 <= limit <= 100 or status not in ("", "enabled", "disabled"):
        raise HttpError(422, "分页或状态参数无效")
    # Both rows and revision belong to the same dictionary even during a concurrent save.
    with transaction.atomic():
        state = OutputPersonTypeRegistry.objects.select_for_update().get(pk=1)
        query = OutputPersonType.objects.prefetch_related("aliases").order_by("pk")
        if search.strip():
            query = query.filter(
                Q(name__icontains=search.strip())
                | Q(aliases__value__icontains=search.strip(), aliases__enabled=True)
            ).distinct()
        if status:
            query = query.filter(enabled=status == "enabled")
        items = list(query[offset : offset + limit])
        attach_user_names(items, id_field="updated_by_id", name_field="updated_by_name")
        return {
            "items": [_row(item, item.aliases.all()) for item in items],
            "total": query.count(),
            "revision": state.version,
            "can_manage": permissions["can_manage"],
        }


def _values(name, aliases):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        raise HttpError(422, "类型名称须为1至64个字符")
    if not isinstance(aliases, list) or any(
        not isinstance(alias, str) or not 1 <= len(alias.strip()) <= 128 for alias in aliases
    ):
        raise HttpError(422, "别名须为1至128个字符")
    name = name.strip()
    values = [name, *(alias.strip() for alias in aliases)]
    keys = [normalize_type_alias(value) for value in values]
    if len(keys) != len(set(keys)) or RESERVED.intersection(keys):
        raise HttpError(422, "名称和别名不可重复或使用保留字")
    return name, dict(zip(keys, values, strict=True))


def _check_reservations(values, type_id=None):
    if (
        OutputPersonTypeAlias.objects.filter(normalized__in=values)
        .exclude(type_id=type_id)
        .exists()
    ):
        raise HttpError(409, "名称或别名已被其他类型使用；历史别名不可转移")


def _aliases(item, values):
    # Disabled rows remain permanent reservations of the same type.
    item.aliases.exclude(normalized__in=values).update(enabled=False)
    for normalized, value in values.items():
        OutputPersonTypeAlias.objects.update_or_create(
            normalized=normalized, defaults={"type": item, "value": value, "enabled": True}
        )


def _publish(state, actor):
    state.version += 1
    state.save(update_fields=["version"])
    snapshot = {
        "version": state.version,
        "types": [
            {
                "id": item.pk,
                "code": item.code,
                "billing_key": item.billing_key,
                "name": item.name,
                "aliases": [alias.value for alias in item.aliases.all() if alias.enabled],
                "enabled": item.enabled,
            }
            for item in OutputPersonType.objects.prefetch_related("aliases").order_by("pk")
        ],
    }
    OutputPersonTypeRegistryRevision.objects.create(
        version=state.version, snapshot=snapshot, actor=actor
    )


def _lock(actor, registry_version):
    state = OutputPersonTypeRegistry.objects.select_for_update().get(pk=1)
    require_person_type_access(actor, manage=True)
    if state.version != registry_version:
        raise HttpError(409, "人员类型配置已变化，请刷新后重试")
    return state


def _audit(item, actor, state, *, before=None):
    after = {
        key: getattr(item, key)
        for key in ("code", "billing_key", "name", "enabled", "notes", "version")
    }
    after.update(
        registry_version=state.version,
        aliases=list(item.aliases.filter(enabled=True).values_list("value", flat=True)),
    )
    record_business_operation(
        actor=actor,
        action="output_person_type.saved",
        object_type="output_person_type",
        object_id=item.pk,
        before=before,
        after=after,
    )


@transaction.atomic
def create_output_person_type(actor, *, name, aliases, enabled=True, notes="", registry_version):
    state = _lock(actor, registry_version)
    name, values = _values(name, aliases)
    _check_reservations(values)
    code = "opt_" + uuid4().hex[:28]
    item = OutputPersonType.objects.create(
        code=code, billing_key=code, name=name, enabled=enabled, notes=notes, updated_by=actor
    )
    _aliases(item, values)
    _publish(state, actor)
    _audit(item, actor, state)
    attach_user_names([item], id_field="updated_by_id", name_field="updated_by_name")
    return _row(item, item.aliases.all())


@transaction.atomic
def update_output_person_type(
    actor, type_id, *, name, aliases, enabled, notes, version, registry_version
):
    state = _lock(actor, registry_version)
    item = get_object_or_404(OutputPersonType.objects.select_for_update(), pk=type_id)
    if item.version != version:
        raise HttpError(409, "该人员类型已变化，请刷新后重试")
    name, values = _values(name, aliases)
    _check_reservations(values, item.pk)
    before = {key: getattr(item, key) for key in ("name", "enabled", "notes", "version")}
    before["aliases"] = list(item.aliases.filter(enabled=True).values_list("value", flat=True))
    if normalize_type_alias(name) != normalize_type_alias(item.name):
        values[normalize_type_alias(item.name)] = item.name
    item.name, item.enabled, item.notes = name, enabled, notes
    item.version += 1
    item.updated_by = actor
    item.save(update_fields=["name", "enabled", "notes", "version", "updated_by", "updated_at"])
    _aliases(item, values)
    _publish(state, actor)
    _audit(item, actor, state, before=before)
    attach_user_names([item], id_field="updated_by_id", name_field="updated_by_name")
    return _row(item, item.aliases.all())
