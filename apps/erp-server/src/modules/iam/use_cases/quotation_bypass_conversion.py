"""Explicit conversion of review sources into independent bypass sources.

In GRANULAR mode old direct authority was view AND write AND review. Runtime
keeps view AND write. Only identical, currently effective three-operation sources
are representable; every unsupported intersection blocks the whole conversion.
Legacy Django grants cannot represent arbitrary intersections of group sources;
fail closed and require the existing reviewed granular cutover first.
"""

import hashlib
import json

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import AuthorizationBinding, AuthorizationRevision, PermissionScope, RoleProfile, User
from .business_authorization import business_permissions_enabled, interactive_user


def _preview(actor):
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if user is None or not user.is_superuser:
        raise PermissionDenied
    if not business_permissions_enabled():
        raise HttpError(
            409, "LEGACY来源交集不可安全复制：须先完成现有细粒度权限切换，再预览报价免审迁移"
        )
    review = Permission.objects.get(
        content_type__app_label="annotation", codename="review_quotation"
    )
    bypass = Permission.objects.get(
        content_type__app_label="annotation", codename="bypass_quotation_review"
    )
    if (
        PermissionScope.objects.filter(permission=bypass).exists()
        or RoleProfile.objects.filter(permissions=bypass).exists()
    ):
        raise HttpError(409, "已存在免审授权，必须单独审阅，不能混合自动迁移")
    from django.utils import timezone

    from .authorization import active, current_assignment, evaluation_context, matches
    from .business_authorization import business_explanation

    now = timezone.now()
    codes = {"view_quotation", "change_quotation", "review_quotation"}
    all_rows = list(
        PermissionScope.objects.filter(
            permission__content_type__app_label="annotation",
            permission__codename__in=codes,
            is_legacy_source=False,
        )
        .select_related("permission")
        .order_by("pk")
    )
    rows = [row for row in all_rows if row.permission_id == review.pk]
    blockers = []
    fields = (
        "binding_id",
        "person_id",
        "effect",
        "scope",
        "is_active",
        "valid_from",
        "valid_until",
    )

    def signature(row):
        return tuple(getattr(row, field) for field in fields)

    signatures = {
        code: {signature(row) for row in all_rows if row.permission.codename == code}
        for code in codes
    }
    # Require equality, including every deny, across the three current source sets.
    # This deliberately rejects broader/narrower grants instead of guessing intersections.
    if not (
        signatures["view_quotation"]
        == signatures["change_quotation"]
        == signatures["review_quotation"]
    ):
        blockers.append("查看/编辑/审核来源不完全相同（包括其他来源的拒绝），不能精确自动转换")
    for row in all_rows:
        if row.scope != "all" or row.departments.exists() or row.people.exists():
            blockers.append(f"授权来源 {row.pk} 的范围不属于可精确转换子集 all")
        if not active(row, now):
            blockers.append(f"授权来源 {row.pk} 当前未生效、已失效或停用")
    role_objects = list(RoleProfile.objects.filter(permissions=review).order_by("pk"))
    roles = [
        {
            "id": role.pk,
            "version": role.version,
            "is_active": role.is_active,
            "permission_ids": sorted(role.permissions.values_list("pk", flat=True)),
        }
        for role in role_objects
    ]
    bindings = list(
        AuthorizationBinding.objects.filter(role_id__in=[role["id"] for role in roles])
        .order_by("pk")
        .values()
    )
    for role in role_objects:
        configured = set(
            role.permissions.filter(content_type__app_label="annotation").values_list(
                "codename", flat=True
            )
        )
        if not codes <= configured or not role.is_active:
            blockers.append(f"角色 {role.pk} 不是当前有效的完整三权限来源")
    context = evaluation_context(now)
    subjects = set(row.person_id for row in rows if row.person_id)
    for binding in context["bindings"]:
        if binding.role_id not in {role["id"] for role in roles}:
            continue
        if binding.is_legacy_source or not active(binding, now):
            blockers.append(f"绑定 {binding.pk} 当前不可转换")
        members = [
            person
            for person in context["people"].values()
            if matches(binding, person, current_assignment(person, context), context)
        ]
        if not members:
            blockers.append(f"绑定 {binding.pk} 当前没有可确认主体")
        subjects.update(person.pk for person in members)
    affected = []
    for pid in sorted(subjects):
        person = context["people"].get(pid)
        info = business_explanation(person, now, context) if person else None
        operations = (
            {row["permission_code"]: row["effective_scope"] for row in info["operations"]}
            if info
            else {}
        )
        scope = operations.get("annotation.review_quotation", "none")
        ready = bool(info and info["login_ready"])
        affected.append(
            {
                "person_id": pid,
                "login_ready": ready,
                "old_direct_scope": scope,
                "operation_scopes": {
                    code: operations.get("annotation." + code, "none") for code in sorted(codes)
                },
            }
        )
        if not ready or scope == "none":
            blockers.append(f"人员 {pid} 当前没有有效旧免审能力，不能迁移潜在授权")
    sources = [
        {
            "permission_code": row.permission.codename,
            **{field: getattr(row, field) for field in ("id", *fields, "reason")},
        }
        for row in all_rows
    ]
    data = {
        "roles": roles,
        "bindings": bindings,
        "sources": sources,
        "subjects": affected,
        "blockers": blockers,
        "can_apply": not blockers,
        "semantics": (
            "仅转换当前有效且查看/编辑/审核来源完全相同的all范围；"
            "保留原绑定和有效期；其余来源整体阻止"
        ),
    }
    digest = hashlib.sha256(
        json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    return data | {"fingerprint": digest}, rows, bypass, roles


def preview_quotation_bypass_conversion(actor):
    return _preview(actor)[0]


@transaction.atomic
def apply_quotation_bypass_conversion(actor, fingerprint):
    lock_structure_mutation()
    preview, rows, permission, roles = _preview(actor)
    if fingerprint != preview["fingerprint"]:
        raise HttpError(409, "授权来源已变化，请重新审阅预览")
    if preview["blockers"]:
        raise HttpError(409, "；".join(preview["blockers"]))
    for role in RoleProfile.objects.filter(pk__in=[row["id"] for row in roles]):
        role.permissions.add(permission)
        role.version += 1
        role.save(update_fields=["version"])
    for row in rows:
        PermissionScope.objects.create(
            permission=permission,
            **{
                field: getattr(row, field)
                for field in (
                    "binding_id",
                    "person_id",
                    "effect",
                    "scope",
                    "is_active",
                    "valid_from",
                    "valid_until",
                    "reason",
                )
            },
        )
    revision, _ = AuthorizationRevision.objects.get_or_create(pk=1)
    revision.version += 1
    revision.save(update_fields=["version"])
    record_business_operation(
        actor=actor,
        action="authorization.quotation_bypass_converted",
        object_type="authorization",
        object_id=1,
        after={
            "configuration": {
                "fingerprint": fingerprint,
                "source_count": len(rows),
                "role_count": len(roles),
            }
        },
    )
    return {"fingerprint": fingerprint, "copied_sources": len(rows), "roles": len(roles)}
