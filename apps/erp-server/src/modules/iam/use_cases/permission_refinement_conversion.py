"""Explicit source-preserving permission refinements; never a startup grant hook."""

import hashlib
import json
from collections import defaultdict

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    RoleProfile,
    User,
)
from ..permission_refinements import REFINEMENT_MAPPINGS
from .lifecycle_access import person_access_ended

RECEIPT_KEY = "permission_refinements_v1"
QUOTE_TARGET = "annotation.perform_project_quotation"
QUOTE_SOURCES = (
    "annotation.assign_application_pm",
    "annotation.direct_create_project",
    "annotation.view_application",
    "annotation.edit_application",
)
COPY_FIELDS = (
    "binding_id",
    "person_id",
    "is_legacy_source",
    "effect",
    "scope",
    "is_active",
    "valid_from",
    "valid_until",
    "reason",
)


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, cls=DjangoJSONEncoder).encode()
    ).hexdigest()


def _actor(actor):
    user = User.objects.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_superuser=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if user is None or person_access_ended(user.pk):
        raise PermissionDenied
    state = BusinessPermissionCutover.objects.filter(pk=1, mode="GRANULAR").first()
    if state is None:
        raise HttpError(409, "须先完成细粒度权限切换，再预览权限拆分迁移")
    return user, state


def _scope_data(row):
    return {
        **{field: getattr(row, field) for field in COPY_FIELDS},
        "department_ids": sorted(item.pk for item in row.departments.all()),
        "person_ids": sorted(item.pk for item in row.people.all()),
    }


def _permission_code(permission):
    return f"{permission.content_type.app_label}.{permission.codename}"


def _exact_amount_union(target, previous, current):
    """All already contains self; every other source condition must be identical."""
    return (
        target in REFINEMENT_MAPPINGS["annotation.view_operating_reports"]
        and previous["binding_id"] is not None
        and previous["effect"] == current["effect"] == "allow"
        and {previous["scope"], current["scope"]} == {"self", "all"}
        and not previous["department_ids"]
        and not previous["person_ids"]
        and {key: value for key, value in previous.items() if key != "scope"}
        == {key: value for key, value in current.items() if key != "scope"}
    )


def _snapshot():
    edges = {source: tuple(targets) for source, targets in REFINEMENT_MAPPINGS.items()}
    sources = set(edges) | set(QUOTE_SOURCES)
    targets = {item for values in edges.values() for item in values} | {QUOTE_TARGET}
    codes = sources | targets
    permissions = {
        _permission_code(row): row
        for row in Permission.objects.select_related("content_type").all()
        if _permission_code(row) in codes
    }
    rows = list(
        PermissionScope.objects.filter(permission_id__in=[p.pk for p in permissions.values()])
        .select_related("permission__content_type")
        .prefetch_related("departments", "people")
        .order_by("pk")
    )
    scoped_role_ids = AuthorizationBinding.objects.filter(
        pk__in=[row.binding_id for row in rows if row.binding_id]
    ).values("role_id")
    roles = list(
        RoleProfile.objects.filter(
            Q(permissions__in=permissions.values()) | Q(pk__in=scoped_role_ids)
        )
        .distinct()
        .prefetch_related("permissions__content_type")
        .order_by("pk")
    )
    bindings = list(
        AuthorizationBinding.objects.filter(role_id__in=[r.pk for r in roles])
        .order_by("pk")
        .values()
    )
    return edges, sources, targets, permissions, rows, roles, bindings


def _quote_sources(rows, roles, blockers):
    by_code = {code: [] for code in QUOTE_SOURCES}
    for row in rows:
        code = _permission_code(row.permission)
        if code in by_code:
            by_code[code].append(row)

    def semantic_signature(row):
        value = _scope_data(row)
        value.pop("reason")
        return _digest(value)

    signatures = {
        code: {semantic_signature(row) for row in selected} for code, selected in by_code.items()
    }
    selected = by_code[QUOTE_SOURCES[0]]
    role_codes = {role.pk: {_permission_code(p) for p in role.permissions.all()} for role in roles}
    quote_roles = [role_id for role_id, codes in role_codes.items() if QUOTE_SOURCES[0] in codes]
    incomplete_roles = [
        role_id for role_id in quote_roles if not set(QUOTE_SOURCES) <= role_codes[role_id]
    ]
    incomplete_sources = [
        row.pk
        for row in selected
        if any(semantic_signature(row) not in signatures[code] for code in QUOTE_SOURCES)
    ]
    # Unrelated PM read/edit allows cannot create a quote entitlement. Denies do
    # affect the conjunction: each must have an exact ASSIGN counterpart, so it
    # survives copying without accidentally granting a previously forbidden PMO.
    incomplete_denies = [
        row.pk
        for code_rows in by_code.values()
        for row in code_rows
        if row.effect == "deny"
        and any(semantic_signature(row) not in signatures[code] for code in QUOTE_SOURCES)
    ]
    if incomplete_roles or incomplete_sources or incomplete_denies:
        blockers.append(
            {
                "kind": "quotation_intersection",
                "permission_code": QUOTE_TARGET,
                "message": "旧PMO报价来源交集或禁止规则不能精确转换，须人工核对",
                "source_ids": incomplete_sources,
                "deny_source_ids": incomplete_denies,
                "role_ids": incomplete_roles,
            }
        )
        return [], []
    invalid = [
        row.pk
        for row in selected
        if row.scope != "all" or row.departments.all() or row.people.all()
    ]
    if invalid:
        blockers.append(
            {
                "kind": "quotation_scope",
                "source_ids": invalid,
                "message": "旧PMO报价交集只允许精确转换全部范围",
            }
        )
        return [], []
    return selected, quote_roles


def _build(actor):
    actor, state = _actor(actor)
    receipt = state.mapping.get(RECEIPT_KEY)
    if receipt:
        return {**receipt, "status": "APPLIED", "can_apply": False}, None
    edges, sources, targets, permissions, rows, roles, bindings = _snapshot()
    blockers = []
    missing = sorted((sources | targets) - permissions.keys())
    if missing:
        blockers.append(
            {
                "kind": "missing_permissions",
                "permission_codes": missing,
                "message": "权限尚未注册，请先执行全部迁移",
            }
        )
    quote_rows, quote_roles = _quote_sources(rows, roles, blockers)
    planned_roles = defaultdict(set)
    for role in roles:
        codes = {_permission_code(p) for p in role.permissions.all()}
        for source in codes & edges.keys():
            planned_roles[role.pk].update(edges[source])
        if role.pk in quote_roles:
            planned_roles[role.pk].add(QUOTE_TARGET)
    planned = {}
    binding_slots = {}
    binding_roles = {binding["id"]: binding["role_id"] for binding in bindings}
    role_codes = {
        role.pk: {_permission_code(permission) for permission in role.permissions.all()}
        for role in roles
    }
    for row in rows:
        code = _permission_code(row.permission)
        target_codes = list(edges.get(code, ()))
        if row in quote_rows:
            target_codes.append(QUOTE_TARGET)
        for target in target_codes:
            values = _scope_data(row)
            role_id = binding_roles.get(row.binding_id)
            if (
                row.binding_id
                and code not in role_codes.get(role_id, set())
                and target in planned_roles[role_id]
            ):
                blockers.append(
                    {
                        "kind": "dormant_source",
                        "scope_id": row.pk,
                        "permission_code": target,
                        "message": "原范围未纳入角色，转换会激活潜在权限，须人工核对",
                    }
                )
            key = (target, _digest(values))
            if row.binding_id:
                slot = (row.binding_id, target)
                if slot in binding_slots and binding_slots[slot] != key:
                    previous_key = binding_slots[slot]
                    previous = planned[previous_key]
                    if _exact_amount_union(target, previous["values"], values):
                        previous["source_ids"].append(row.pk)
                        if values["scope"] == "all":
                            del planned[previous_key]
                            previous["values"] = values
                            planned[key] = previous
                            binding_slots[slot] = key
                        continue
                    blockers.append(
                        {
                            "kind": "source_collision",
                            "binding_id": row.binding_id,
                            "permission_code": target,
                            "message": "同一绑定的多个来源范围或有效期不同，不能合并为单条目标授权",
                        }
                    )
                binding_slots[slot] = key
            if key not in planned:
                planned[key] = {"target": target, "values": values, "source_ids": []}
            planned[key]["source_ids"].append(row.pk)
    existing = set()
    for row in rows:
        code = _permission_code(row.permission)
        if code not in targets:
            continue
        key = (code, _digest(_scope_data(row)))
        if key not in planned:
            blockers.append(
                {
                    "kind": "target_conflict",
                    "scope_id": row.pk,
                    "permission_code": code,
                    "message": "已有目标授权不等同于原始来源，须单独审阅，自动迁移不会覆盖",
                }
            )
        else:
            existing.add(key)
    for role in roles:
        for code in {_permission_code(p) for p in role.permissions.all()} & targets:
            if code not in planned_roles[role.pk]:
                blockers.append(
                    {
                        "kind": "role_conflict",
                        "role_id": role.pk,
                        "permission_code": code,
                        "message": "已有目标角色权限不属于本次来源转换",
                    }
                )
    role_changes = []
    for role in roles:
        current = {_permission_code(p) for p in role.permissions.all()}
        added = sorted(planned_roles[role.pk] - current)
        if added:
            role_changes.append({"role_id": role.pk, "permission_codes": added})
    revision = (
        AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0
    )
    signature = {
        "actor_id": actor.pk,
        "version": RECEIPT_KEY,
        "revision": revision,
        "mapping_digest": _digest(state.mapping),
        "edges": edges,
        "quote_sources": QUOTE_SOURCES,
        "permissions": {code: p.pk for code, p in permissions.items()},
        "roles": [
            {
                "id": r.pk,
                "version": r.version,
                "active": r.is_active,
                "permissions": sorted(p.pk for p in r.permissions.all()),
            }
            for r in roles
        ],
        "bindings": bindings,
        "scopes": [
            {"id": r.pk, "permission": _permission_code(r.permission), **_scope_data(r)}
            for r in rows
        ],
    }
    candidates = [value for key, value in planned.items() if key not in existing]
    preview = {
        "status": "PREVIEW",
        "fingerprint": _digest(signature),
        "revision": revision,
        "can_apply": not blockers,
        "blockers": blockers,
        "copy_count": len(candidates),
        "deduplicated_count": len(existing),
        "role_changes": role_changes,
        "sources": [
            {"source_ids": v["source_ids"], "permission_code": v["target"], **v["values"]}
            for v in candidates
        ],
    }
    return preview, (actor, state, permissions, candidates, role_changes)


def preview_permission_refinements(actor):
    """Read-only preview; inactive and future sources are preserved, not activated."""
    return _build(actor)[0]


@transaction.atomic
def apply_permission_refinements(actor, fingerprint, *, reason="按已核对来源拆分业务权限"):
    lock_structure_mutation()
    actor, state = _actor(actor)
    state = BusinessPermissionCutover.objects.select_for_update().get(pk=state.pk)
    receipt = state.mapping.get(RECEIPT_KEY)
    if receipt:
        if receipt["fingerprint"] != fingerprint or receipt["actor_id"] != actor.pk:
            raise HttpError(409, "权限拆分已执行，请核对原迁移回执")
        return {**receipt, "already_applied": True}
    revision, _ = AuthorizationRevision.objects.get_or_create(pk=1)
    revision = AuthorizationRevision.objects.select_for_update().get(pk=revision.pk)
    preview, prepared = _build(actor)
    if not isinstance(fingerprint, str) or fingerprint != preview["fingerprint"]:
        raise HttpError(409, "授权来源或配置版本已变化，请重新预览")
    if preview["blockers"]:
        raise HttpError(409, "存在无法精确转换的授权，请先核对预览中的阻止原因")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise HttpError(422, "请填写有效迁移原因")
    _, _, permissions, candidates, role_changes = prepared
    for change in role_changes:
        role = RoleProfile.objects.select_for_update().get(pk=change["role_id"])
        role.permissions.add(*(permissions[code] for code in change["permission_codes"]))
        role.version += 1
        role.save(update_fields=["version"])
    copied = []
    for item in candidates:
        values = item["values"]
        row = PermissionScope.objects.create(
            permission=permissions[item["target"]], **{key: values[key] for key in COPY_FIELDS}
        )
        row.departments.set(values["department_ids"])
        row.people.set(values["person_ids"])
        copied.append(row.pk)
    revision.version += 1
    revision.save(update_fields=["version"])
    result = {
        "fingerprint": fingerprint,
        "actor_id": actor.pk,
        "applied_at": timezone.now().isoformat(),
        "revision": revision.version,
        "copied_sources": len(copied),
        "role_count": len(role_changes),
        "scope_ids": copied,
        "version": RECEIPT_KEY,
    }
    state.mapping = {**state.mapping, RECEIPT_KEY: result}
    state.save(update_fields=["mapping"])
    record_business_operation(
        actor=actor,
        action="authorization.permissions_refined",
        object_type="authorization",
        object_id=1,
        after={"configuration": result},
        reason=reason.strip(),
    )
    return {**result, "already_applied": False}
