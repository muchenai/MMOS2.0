"""Explicit finance cutover refinement, preserving source rows and their lifetime."""

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict
from types import MappingProxyType

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..finance_conversion_catalog import PATHS, VERSION, conversion_catalogue
from ..finance_conversion_serialization import FinanceConversionJSONEncoder
from ..finance_field_catalog import (
    FINANCE_FIELDS,
    FINANCE_PERMISSION_CODES,
    FINANCE_PERMISSION_FIELDS,
    FINANCE_WORKSPACE,
)
from ..models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    RoleProfile,
    User,
)
from ..permission_catalog import BUSINESS_CATALOG
from .business_authorization import interactive_user
from .finance_authorization import FinanceAuthorization, finance_field_access
from .lifecycle_access import person_access_ended

RECEIPT_KEY = "finance_field_permissions_v1"
MAX_NEW_SCOPES = 10000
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
        json.dumps(value, sort_keys=True, cls=FinanceConversionJSONEncoder).encode()
    ).hexdigest()


def _actor(actor):
    if not isinstance(actor, User) or actor.pk is None or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if user is None or not user.is_superuser or person_access_ended(user.pk):
        raise PermissionDenied
    state = BusinessPermissionCutover.objects.filter(pk=1, mode="GRANULAR").first()
    if state is None:
        raise HttpError(409, "须先完成基础细粒度权限切换")
    return user, state


def _code(permission):
    return f"{permission.content_type.app_label}.{permission.codename}"


def _data(row):
    return {
        **{key: getattr(row, key) for key in COPY_FIELDS},
        "department_ids": sorted(item.pk for item in row.departments.all()),
        "person_ids": sorted(item.pk for item in row.people.all()),
    }


def _snapshot(codes):
    permissions = {
        _code(p): p
        for p in Permission.objects.select_related("content_type").all()
        if _code(p) in codes
    }
    rows = list(
        PermissionScope.objects.filter(permission__in=permissions.values())
        .select_related("permission__content_type")
        .prefetch_related("departments", "people")
        .order_by("pk")
    )
    scoped_roles = AuthorizationBinding.objects.filter(
        pk__in=[row.binding_id for row in rows if row.binding_id]
    ).values("role_id")
    roles = list(
        RoleProfile.objects.filter(Q(permissions__in=permissions.values()) | Q(pk__in=scoped_roles))
        .distinct()
        .prefetch_related("permissions__content_type")
        .order_by("pk")
    )
    bindings = list(
        AuthorizationBinding.objects.filter(role_id__in=[r.pk for r in roles])
        .order_by("pk")
        .values()
    )
    return permissions, rows, roles, bindings


def _union(left, right):
    """Only identical intervals/flags/selectors permit an all/self allow union."""
    if left == right:
        return left
    if (
        left["effect"] == right["effect"] == "allow"
        and {left["scope"], right["scope"]} == {"self", "all"}
        and {k: v for k, v in left.items() if k != "scope"}
        == {k: v for k, v in right.items() if k != "scope"}
    ):
        return left if left["scope"] == "all" else right
    return None


def _full_dependencies(field, action):
    """Finite transitive target prerequisites, including original content policy."""
    result = {field.code()}
    pending = list(field.dependencies) + list(field.full_grant_dependencies)
    if action == "export":
        pending += list(field.original_dependencies)
    seen = set()
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        item = FINANCE_FIELDS[field.resource][key]
        result.add(item.code())
        pending.extend(item.dependencies)
        pending.extend(item.full_grant_dependencies)
    return result


def _same_source_coverage(source, other):
    """An additional prerequisite is provable without resolving current people."""
    a, b = _data(source), _data(other)
    # Matching the binding retains its full target selector and validity. Personal
    # exceptions require the very same person, not a snapshot of a role's members.
    if (
        any(
            a[k] != b[k]
            for k in (
                "binding_id",
                "person_id",
                "is_legacy_source",
                "is_active",
                "department_ids",
                "person_ids",
            )
        )
        or b["effect"] != "allow"
    ):
        return False
    if b["scope"] != "all" and b["scope"] != a["scope"]:
        return False
    return (
        b["valid_from"] is None
        or a["valid_from"] is not None
        and b["valid_from"] <= a["valid_from"]
    ) and (
        b["valid_until"] is None
        or a["valid_until"] is not None
        and b["valid_until"] >= a["valid_until"]
    )


def _overlap(left, right, bindings):
    """Disjoint immutable person selectors or exact time intervals cannot collide."""

    def selector(row):
        binding = bindings.get(row.binding_id, {})
        person = row.person_id or (
            binding.get("person_id") if binding.get("target_type") == "person" else None
        )
        starts = [v for v in (row.valid_from, binding.get("valid_from")) if v is not None]
        ends = [v for v in (row.valid_until, binding.get("valid_until")) if v is not None]
        return person, max(starts) if starts else None, min(ends) if ends else None

    a_person, a_start, a_end = selector(left)
    b_person, b_start, b_end = selector(right)
    if a_person and b_person and a_person != b_person:
        return False
    starts = [v for v in (a_start, b_start) if v is not None]
    ends = [v for v in (a_end, b_end) if v is not None]
    return not (starts and ends and max(starts) >= min(ends))


def _equivalence(actor, rows, edges, denies, role_codes, binding_roles, bindings):
    """Prove added intersections structurally, for every time/selector/owner.

    The old page/object/company predicates remain untouched. Added full/edit/
    original predicates must follow from those old prerequisites or an exact
    same-selector source with covering windows. Otherwise report a blocker.
    No current-user enumeration is a proof of future role membership.
    """
    blockers, comparisons = [], []
    decisions = {}
    old = [r for r in rows if _code(r.permission) in edges]

    def live_catalogue(row):
        return not row.binding_id or _code(row.permission) in role_codes.get(
            binding_roles[row.binding_id], set()
        )

    allows = [r for r in old if r.effect == "allow" and live_catalogue(r)]
    for path in PATHS:
        sources = [r for r in allows if _code(r.permission) == path.source]
        if not sources:
            continue
        implied = set().union(*(edges.get(code, set()) for code in path.requirements))
        for source in sources:
            exact = set().union(
                *(edges[_code(r.permission)] for r in allows if _same_source_coverage(source, r))
            )
            required = set()
            for target in path.targets:
                field, action = FINANCE_PERMISSION_FIELDS[target]
                required.update(_full_dependencies(field, action))
            missing = sorted(required - implied - exact)
            # Intersect the original source row at each representative owner;
            # additional IAM predicates never replace the domain's page scope.
            granted = tuple(sorted(implied | exact))
            scopes = dict.fromkeys(granted, source.scope)
            if FINANCE_WORKSPACE in scopes:
                scopes[FINANCE_WORKSPACE] = "all"
            context = FinanceAuthorization(
                actor.pk,
                True,
                True,
                1,
                MappingProxyType(scopes),
            )
            ownership = []
            for owner, person_id in (("self", 1), ("other", 2), ("unknown", None)):
                key = (path.resource, granted, source.scope, person_id)
                if key not in decisions:
                    decisions[key] = finance_field_access(
                        actor, path.resource, owner_person_id=person_id, context=context
                    )
                access = decisions[key]
                old_allowed = source.scope == "all" or source.scope == "self" and owner == "self"
                new_allowed = old_allowed and all(
                    access[field]["read"] == "full"
                    if path.action == "view"
                    else access[field]["editable"]
                    if path.action == "edit"
                    else access[field]["exportable"]
                    for field in path.fields
                )
                ownership.append(
                    {"owner": owner, "old_allowed": old_allowed, "new_allowed": new_allowed}
                )
            equivalent = all(x["old_allowed"] == x["new_allowed"] for x in ownership)
            comparisons.append(
                {
                    "source_id": source.pk,
                    "source_code": path.source,
                    "resource": path.resource,
                    "action": path.action,
                    "old_prerequisites": list(path.requirements),
                    "fields": list(path.fields),
                    "owner_comparison": ownership,
                    "company_boundary": "retained"
                    if path.resource in {"contract", "finance_approval", "position_cost"}
                    else "none_inferred",
                    "temporal_proof": "source_and_binding_windows_preserved",
                    "equivalent": equivalent,
                    "missing_permissions": missing,
                    "proof": path.proof,
                }
            )
            if missing:
                blockers.append(
                    {
                        "kind": "additional_field_prerequisite",
                        "source_ids": [source.pk],
                        "permission_codes": missing,
                        "resource": path.resource,
                        "action": path.action,
                        "message": "旧访问路径不能证明新增字段前提；不补授无来源字段",
                    }
                )
            elif not equivalent:
                blockers.append(
                    {
                        "kind": "field_semantics_changed",
                        "source_ids": [source.pk],
                        "resource": path.resource,
                        "action": path.action,
                        "owner_comparison": ownership,
                        "message": "当前字段求值与旧路径的本人/他人/未知负责人比较不等价",
                    }
                )
    # A read/page deny is local in the old graph. A canonical target deny applies
    # to all paths. Refuse the representational collision rather than spreading it.
    for source in old:
        code = _code(source.permission)
        if source.effect != "deny":
            continue
        if source.is_legacy_source:
            continue
        if source.scope == "self" and any(
            _code(row.permission) == code
            and row.scope == "all"
            and not row.is_legacy_source
            and _overlap(source, row, bindings)
            for row in allows
        ):
            blockers.append(
                {
                    "kind": "unknown_owner_semantics",
                    "source_ids": [source.pk],
                    "permission_code": code,
                    "owner_comparison": [
                        {"owner": "self", "old_allowed": False, "new_allowed": False},
                        {"owner": "other", "old_allowed": True, "new_allowed": True},
                        {"owner": "unknown", "old_allowed": True, "new_allowed": False},
                    ],
                    "message": "旧全部减本人范围允许无负责人对象，新字段对未知负责人拒绝，须审阅",
                }
            )
        targets = denies.get(code, set())
        for path in PATHS:
            alternatives = [
                row
                for row in allows
                if _code(row.permission) == path.source
                and not row.is_legacy_source
                and _overlap(source, row, bindings)
            ]
            if not alternatives or code in path.requirements:
                continue
            path_targets = set(path.targets)
            for target in path.targets:
                field, action = FINANCE_PERMISSION_FIELDS[target]
                path_targets.update(_full_dependencies(field, action))
            conflict = sorted(targets & path_targets)
            if conflict:
                blockers.append(
                    {
                        "kind": "alternative_path_deny",
                        "source_ids": [source.pk],
                        "permission_codes": conflict,
                        "alternative_source": path.source,
                        "alternative_source_ids": [row.pk for row in alternatives],
                        "message": "旧页面禁止与独立来源共用字段，直接复制会收回另一条旧路径",
                    }
                )
    return blockers, comparisons


def _build(actor):
    actor, state = _actor(actor)
    if receipt := state.mapping.get(RECEIPT_KEY):
        return {**receipt, "status": "APPLIED", "can_apply": False}, None
    edges, denies, errors = conversion_catalogue()
    targets = set(FINANCE_PERMISSION_CODES)
    prerequisites = {code for path in PATHS for code in path.prerequisites}
    permissions, rows, roles, bindings = _snapshot(set(edges) | prerequisites | targets)
    blockers = []
    if errors:
        blockers.append(
            {
                "kind": "catalogue_coverage",
                "items": errors,
                "message": "存在未审阅的字段或操作，不允许自动扩展",
            }
        )
    missing = sorted((set(edges) | prerequisites | targets) - permissions.keys())
    if missing:
        blockers.append(
            {
                "kind": "missing_permissions",
                "permission_codes": missing,
                "message": "须完整执行迁移图",
            }
        )
    role_codes = {r.pk: {_code(p) for p in r.permissions.all()} for r in roles}
    binding_roles = {b["id"]: b["role_id"] for b in bindings}
    planned_roles = defaultdict(set)
    for role in roles:
        for code in role_codes[role.pk] & edges.keys():
            planned_roles[role.pk].update(edges[code])
    planned, slots = {}, {}
    for row in rows:
        code = _code(row.permission)
        selected = edges.get(code, set()) if row.effect == "allow" else denies.get(code, set())
        if not selected:
            continue
        supported = BUSINESS_CATALOG[code].supported_scopes
        if row.scope not in supported:
            blockers.append(
                {
                    "kind": "unsupported_source_scope",
                    "source_ids": [row.pk],
                    "message": "旧范围不被该操作支持，不能激活为财务范围",
                }
            )
        for target in sorted(selected):
            values = _data(row)
            if target == FINANCE_WORKSPACE:
                values["scope"] = "all"
            role = binding_roles.get(row.binding_id)
            if row.binding_id and code not in role_codes[role] and target in planned_roles[role]:
                blockers.append(
                    {
                        "kind": "dormant_source",
                        "source_ids": [row.pk],
                        "permission_code": target,
                        "message": "目标角色权限会激活未纳入旧角色的潜在来源",
                    }
                )
            key = (target, _digest(values))
            if row.binding_id:
                slot = (row.binding_id, target)
                if slot in slots:
                    previous_key = slots[slot]
                    previous = planned[previous_key]
                    merged = _union(previous["values"], values)
                    if merged is None:
                        blockers.append(
                            {
                                "kind": "source_collision",
                                "binding_id": row.binding_id,
                                "permission_code": target,
                                "source_ids": sorted({*previous["source_ids"], row.pk}),
                                "message": "一个绑定的目标槽不能精确表达不同范围/时间窗/来源状态",
                            }
                        )
                        continue
                    del planned[previous_key]
                    previous["values"] = merged
                    previous["source_ids"] = sorted({*previous["source_ids"], row.pk})
                    key = (target, _digest(merged))
                    planned[key] = previous
                    slots[slot] = key
                    continue
                slots[slot] = key
            if key not in planned:
                planned[key] = {"target": target, "values": values, "source_ids": []}
            planned[key]["source_ids"].append(row.pk)
    existing = set()
    for row in rows:
        code = _code(row.permission)
        if code not in targets:
            continue
        key = (code, _digest(_data(row)))
        if key in planned:
            existing.add(key)
        else:
            blockers.append(
                {
                    "kind": "target_conflict",
                    "source_ids": [row.pk],
                    "permission_code": code,
                    "message": "已有目标授权不是本次来源的精确副本",
                }
            )
    for role in roles:
        unexpected = (role_codes[role.pk] & targets) - planned_roles[role.pk]
        if unexpected:
            blockers.append(
                {
                    "kind": "role_conflict",
                    "role_id": role.pk,
                    "permission_codes": sorted(unexpected),
                    "message": "已有目标角色权限不是本次来源映射",
                }
            )
    checks, comparisons = _equivalence(
        actor, rows, edges, denies, role_codes, binding_roles, {b["id"]: b for b in bindings}
    )
    blockers.extend(checks)
    from modules.integration.services import finance_original_conversion_evidence

    evidence = finance_original_conversion_evidence(actor)
    approval_sources = [
        r.pk
        for r in rows
        if _code(r.permission) == "integration.view_finance_approval"
        and r.effect == "allow"
        and not r.is_legacy_source
    ]
    if approval_sources:
        for item in evidence["records"]:
            if item["old_eligible"] and not item["known"]:
                blockers.append(
                    {
                        "kind": "original_content_unmapped",
                        "source_ids": approval_sources,
                        "record_id": item["record_id"],
                        "reason": item["reason"],
                        "message": "旧受控原件内容无法由已登记字段证明，须先审阅来源映射",
                    }
                )
    role_changes = [
        {"role_id": r.pk, "permission_codes": sorted(planned_roles[r.pk] - role_codes[r.pk])}
        for r in roles
        if planned_roles[r.pk] - role_codes[r.pk]
    ]
    candidates = [value for key, value in planned.items() if key not in existing]
    if len(candidates) > MAX_NEW_SCOPES:
        blockers.append(
            {
                "kind": "plan_too_large",
                "copy_count": len(candidates),
                "limit": MAX_NEW_SCOPES,
                "message": "转换超过有界事务上限，须另行评审批次方案，不部分应用",
            }
        )
    revision = (
        AuthorizationRevision.objects.filter(pk=1).values_list("version", flat=True).first() or 0
    )
    signature = {
        "actor_id": actor.pk,
        "version": VERSION,
        "revision": revision,
        "state": state.mapping,
        "paths": [asdict(p) for p in PATHS],
        "allow_edges": {code: sorted(values) for code, values in edges.items()},
        "deny_edges": {code: sorted(values) for code, values in denies.items()},
        "catalogue": {r: {k: asdict(f) for k, f in fs.items()} for r, fs in FINANCE_FIELDS.items()},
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
        "scopes": [{"id": r.pk, "code": _code(r.permission), **_data(r)} for r in rows],
        "original_evidence": evidence,
        "comparisons": comparisons,
        "blockers": blockers,
    }
    result = {
        "status": "PREVIEW",
        "fingerprint": _digest(signature),
        "version": VERSION,
        "revision": revision,
        "can_apply": not blockers,
        "blockers": blockers,
        "copy_count": len(candidates),
        "deduplicated_count": len(existing),
        "role_changes": role_changes,
        "comparisons": comparisons,
        "original_evidence": evidence,
        "sources": [
            {"source_ids": v["source_ids"], "permission_code": v["target"], **v["values"]}
            for v in planned.values()
        ],
        "mask_policy": "old full views copied; no new mask allows; read denies cover masks",
    }
    return result, (actor, state, permissions, candidates, role_changes)


def preview_finance_field_permissions(actor):
    """Read-only; includes inactive, expired, future and legacy source rows."""
    return _build(actor)[0]


@transaction.atomic
def apply_finance_field_permissions(actor, fingerprint, *, reason="按已核对来源转换财务字段权限"):
    lock_structure_mutation()
    actor, state = _actor(actor)
    state = BusinessPermissionCutover.objects.select_for_update().get(pk=state.pk)
    if receipt := state.mapping.get(RECEIPT_KEY):
        if receipt["fingerprint"] != fingerprint or receipt["actor_id"] != actor.pk:
            raise HttpError(409, "转换已执行，请核对原回执")
        return {**receipt, "already_applied": True}
    revision, _ = AuthorizationRevision.objects.get_or_create(pk=1)
    revision = AuthorizationRevision.objects.select_for_update().get(pk=revision.pk)
    value, prepared = _build(actor)
    if not isinstance(fingerprint, str) or fingerprint != value["fingerprint"]:
        raise HttpError(409, "来源、内容证明或配置版本已变化，请重新预览")
    if value["blockers"]:
        raise HttpError(409, "存在无法精确转换的来源，请核对预览阻塞项")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise HttpError(422, "请填写有效转换原因")
    _, _, permissions, candidates, role_changes = prepared
    for change in role_changes:
        role = RoleProfile.objects.select_for_update().get(pk=change["role_id"])
        role.permissions.add(*(permissions[code] for code in change["permission_codes"]))
        role.version += 1
        role.save(update_fields=["version"])
    scope_ids, source_mappings = [], []
    for item in candidates:
        values = item["values"]
        row = PermissionScope.objects.create(
            permission=permissions[item["target"]], **{key: values[key] for key in COPY_FIELDS}
        )
        row.departments.set(values["department_ids"])
        row.people.set(values["person_ids"])
        scope_ids.append(row.pk)
        source_mappings.append(
            {
                "scope_id": row.pk,
                "source_ids": item["source_ids"],
                "permission_code": item["target"],
            }
        )
    revision.version += 1
    revision.save(update_fields=["version"])
    receipt = {
        "fingerprint": fingerprint,
        "actor_id": actor.pk,
        "version": RECEIPT_KEY,
        "converter_version": VERSION,
        "revision": revision.version,
        "applied_at": timezone.now().isoformat(),
        "scope_ids": scope_ids,
        "role_count": len(role_changes),
        "copied_sources": len(scope_ids),
        "source_mappings": source_mappings,
    }
    state.mapping = {**state.mapping, RECEIPT_KEY: receipt}
    state.save(update_fields=["mapping"])
    record_business_operation(
        actor=actor,
        action="authorization.finance_fields_converted",
        object_type="authorization",
        object_id=1,
        after={"configuration": receipt},
        reason=reason.strip(),
    )
    return {**receipt, "already_applied": False}
