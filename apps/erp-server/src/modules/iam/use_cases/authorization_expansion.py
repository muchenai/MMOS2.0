"""Explicit batch targets and additive role propagation within the preview/save transaction."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import AuthorizationBinding, PermissionScope, RoleProfile


def validate_expansion(data, validate_scopes):
    people = data["person_ids"]
    if people:
        if (
            data["kind"] != "binding"
            or data["id"]
            or data["target_type"] != "person"
            or data["person_id"]
        ):
            raise HttpError(422, "批量人员仅用于新增人员角色授权")
        if len(set(people)) != len(people):
            raise HttpError(422, "授权人员重复")
        if Person.objects.filter(pk__in=people).count() != len(people):
            raise HttpError(422, "授权人员不存在，请重新选择")
    if data["sync_existing_bindings"]:
        if data["kind"] != "role" or not data["id"]:
            raise HttpError(422, "只有编辑已有角色时可以同步权限")
        role = get_object_or_404(RoleProfile, pk=data["id"])
        existing = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in role.permissions.select_related("content_type")
        }
        added = set(data["permission_codes"]) - existing
        if {s["permission_code"] for s in data["sync_scopes"]} != added:
            raise HttpError(422, "请为每项新增权限选择同步数据范围")
        validate_scopes(data["sync_scopes"])
    elif data["sync_scopes"]:
        raise HttpError(422, "未启用同步时不能提交同步数据范围")


def propagate_role_permissions(role, data, put_scopes):
    if not data["sync_existing_bindings"] or not data["sync_scopes"]:
        return
    # Include future grants, preserving their original effective dates. Never revive ended grants.
    bindings = list(
        AuthorizationBinding.objects.filter(
            role=role,
            is_active=True,
            is_legacy_source=False,
        ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=timezone.now()))
    )
    if not bindings:
        return
    binding_ids = [binding.pk for binding in bindings]
    existing_pairs = {
        (binding_id, f"{app}.{codename}")
        for binding_id, app, codename in PermissionScope.objects.filter(
            binding_id__in=binding_ids
        ).values_list("binding_id", "permission__content_type__app_label", "permission__codename")
    }
    # Keep limits on any historical scopes for a newly added permission.
    specs = [
        (scope, {"binding": binding})
        for binding in bindings
        for scope in data["sync_scopes"]
        if (binding.pk, scope["permission_code"]) not in existing_pairs
    ]
    if specs:
        put_scopes(specs)


def referenced_people(configuration):
    """Collect names for nested batch and role-change audit snapshots."""
    result = set()
    if isinstance(configuration, dict):
        if configuration.get("person_id"):
            result.add(configuration["person_id"])
        result.update(configuration.get("person_ids", []))
        for value in configuration.values():
            if isinstance(value, (dict, list)):
                result.update(referenced_people(value))
    elif isinstance(configuration, list):
        for item in configuration:
            result.update(referenced_people(item))
    return result
