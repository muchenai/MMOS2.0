"""Explicit batch targets and role scope propagation within the preview/save transaction."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import AuthorizationBinding, PermissionScope, RoleProfile


def syncable_role_bindings(role, *, binding_ids=None, now=None):
    # Include future grants, preserving their original effective dates. Never revive ended grants.
    current_time = timezone.now() if now is None else now
    queryset = AuthorizationBinding.objects.filter(
        role=role,
        is_active=True,
        is_legacy_source=False,
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=current_time))
    if binding_ids:
        queryset = queryset.filter(pk__in=binding_ids)
    return queryset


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
    sync_binding_ids = data["sync_binding_ids"]
    if data["sync_existing_bindings"]:
        if data["kind"] != "role" or not data["id"]:
            raise HttpError(422, "只有编辑已有角色时可以同步权限")
        role = get_object_or_404(RoleProfile, pk=data["id"])
        existing = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in role.permissions.select_related("content_type")
        }
        selected = set(data["permission_codes"])
        added = selected - existing
        sync_codes = {s["permission_code"] for s in data["sync_scopes"]}
        if not added <= sync_codes:
            raise HttpError(422, "请为每项新增权限选择同步数据范围")
        if not sync_codes:
            raise HttpError(422, "请至少选择一项需要同步数据范围的权限")
        if not sync_codes <= selected:
            raise HttpError(422, "同步数据范围包含不在角色权限中的操作")
        if sync_binding_ids:
            if len(set(sync_binding_ids)) != len(sync_binding_ids):
                raise HttpError(422, "同步授权记录重复")
            if syncable_role_bindings(role, binding_ids=sync_binding_ids).count() != len(
                sync_binding_ids
            ):
                raise HttpError(422, "部分同步授权记录不存在或不可同步")
        validate_scopes(data["sync_scopes"])
    elif data["sync_scopes"]:
        raise HttpError(422, "未启用同步时不能提交同步数据范围")
    elif sync_binding_ids:
        raise HttpError(422, "未启用同步时不能指定同步授权记录")


def propagate_role_permissions(role, data, put_scopes, *, perm_map=None):
    if not data["sync_existing_bindings"] or not data["sync_scopes"]:
        return
    bindings = list(syncable_role_bindings(role, binding_ids=data["sync_binding_ids"] or None))
    if not bindings:
        return
    binding_ids = [binding.pk for binding in bindings]
    sync_codes = {scope["permission_code"] for scope in data["sync_scopes"]}
    if perm_map is not None:
        sync_perm_ids = [perm_map[code_value].pk for code_value in sync_codes]
        existing_rows = list(
            PermissionScope.objects.filter(
                binding_id__in=binding_ids,
                permission_id__in=sync_perm_ids,
            ).values_list("pk", "binding_id", "permission_id", "is_legacy_source")
        )
        removable_ids = [pk for pk, _, _, is_legacy in existing_rows if not is_legacy]
        if removable_ids:
            PermissionScope.objects.filter(pk__in=removable_ids).delete()
        # Preserve any remaining historical (is_legacy_source=True) scopes intact.
        kept_pairs = {
            (binding_id, permission_id)
            for _, binding_id, permission_id, is_legacy in existing_rows
            if is_legacy
        }
        specs = [
            (scope, {"binding": binding})
            for binding in bindings
            for scope in data["sync_scopes"]
            if (binding.pk, perm_map[scope["permission_code"]].pk) not in kept_pairs
        ]
    else:
        existing_rows = list(
            PermissionScope.objects.filter(binding_id__in=binding_ids).values_list(
                "pk",
                "binding_id",
                "permission__content_type__app_label",
                "permission__codename",
                "is_legacy_source",
            )
        )
        removable_ids = [
            pk
            for pk, _, app, codename, is_legacy in existing_rows
            if not is_legacy and f"{app}.{codename}" in sync_codes
        ]
        if removable_ids:
            PermissionScope.objects.filter(pk__in=removable_ids).delete()
        kept_pairs = {
            (binding_id, f"{app}.{codename}")
            for _, binding_id, app, codename, is_legacy in existing_rows
            if is_legacy and f"{app}.{codename}" in sync_codes
        }
        specs = [
            (scope, {"binding": binding})
            for binding in bindings
            for scope in data["sync_scopes"]
            if (binding.pk, scope["permission_code"]) not in kept_pairs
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
