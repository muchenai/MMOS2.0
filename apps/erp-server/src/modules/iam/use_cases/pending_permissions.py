"""Pending directory entries are visible evidence, not configurable grants."""

from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import AuthorizationBinding, PermissionScope, RoleProfile
from ..permission_catalog import PERMISSION_CATALOG


def pending(code):
    definition = PERMISSION_CATALOG.get(code)
    return bool(
        definition and not definition.deprecated and definition.integration_status != "integrated"
    )


def validate_pending_change(data, *, code, scope_data):
    if any(pending(row["permission_code"]) for row in data["sync_scopes"]):
        raise HttpError(422, "待接入权限只读，不能同步新增授权")
    if data["kind"] == "role":
        selected = {value for value in data["permission_codes"] if pending(value)}
        existing = set()
        if data["id"]:
            role = get_object_or_404(RoleProfile, pk=data["id"])
            existing = {
                code(p) for p in role.permissions.select_related("content_type") if pending(code(p))
            }
        if selected != existing:
            raise HttpError(422, "待接入权限集合只读，不能新增或移除")
        return
    current = None
    fields = ["valid_from", "valid_until"]
    if data["kind"] == "binding":
        if data["id"]:
            current = get_object_or_404(AuthorizationBinding, pk=data["id"])
        rows = (
            current.scopes.select_related("permission__content_type").prefetch_related(
                "departments", "people"
            )
            if current
            else ()
        )
        fields += [
            "role_id",
            "target_type",
            "person_id",
            "department_id",
            "position_id",
            "include_descendants",
        ]
    else:
        if data["id"]:
            current = get_object_or_404(
                PermissionScope.objects.select_related("permission__content_type").prefetch_related(
                    "departments", "people"
                ),
                pk=data["id"],
                binding=None,
            )
        rows = [current] if current else ()
        fields += ["person_id", "effect"]
    before = {
        code(row.permission): scope_data(row) for row in rows if pending(code(row.permission))
    }
    after = {
        row["permission_code"]: row for row in data["scopes"] if pending(row["permission_code"])
    }
    if before != after:
        raise HttpError(422, "待接入权限范围只读，不能新增、移除或修改")
    if before and (
        any(getattr(current, field) != data[field] for field in fields)
        or (data["is_active"] and not current.is_active)
    ):
        raise HttpError(422, "包含待接入权限的历史授权不能更换对象、有效期或重新启用")
