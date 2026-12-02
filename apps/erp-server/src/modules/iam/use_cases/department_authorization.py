"""层级变更授权影响检查；只模拟上下文，不跨模块修改组织或人员。"""

from copy import copy

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.utils import timezone

from ..models import User
from ..permission_catalog import BUSINESS_CATALOG
from .authorization import code, matches, scope_data
from .business_authorization import (
    _summary_for_context,
    business_authorization_summary,
    business_explanation,
    business_permissions_enabled,
)
from .company_qualification import qualify
from .organization_scope import resolve_read_scope


def _signature(person, context, now):
    """包含未来角色及未开通账号人员，比较真实范围而不只比较范围标签。"""
    # Same qualification as the runtime evaluator, so the simulation reports real scopes.
    assignment = qualify(person, context, allow_leaving=True)[1]
    if assignment is None:
        return {}
    scopes = []
    for binding in context["bindings"]:
        if (
            binding.is_legacy_source
            or not binding.is_active
            or not binding.role.is_active
            or binding.valid_until is not None
            and binding.valid_until <= now
            or not matches(binding, person, assignment, context)
        ):
            continue
        permissions = {permission.pk for permission in binding.role.permissions.all()}
        scopes.extend(s for s in binding.scopes.all() if s.permission_id in permissions)
    scopes.extend(s for s in context["exceptions"] if s.person_id == person.pk)
    operations = {}
    for scope in sorted(scopes, key=lambda s: s.pk):
        key = code(scope.permission)
        definition = BUSINESS_CATALOG.get(key)
        if (
            not definition
            or scope.is_legacy_source
            or not scope.is_active
            or scope.valid_until is not None
            and scope.valid_until <= now
            or scope.scope not in definition.supported_scopes
        ):
            continue
        # 分别比较每个授权源；未来禁止不能提前抵消当前/其他时期的授予。
        item = {"allows": [], "denies": []}
        item["denies" if scope.effect == "deny" else "allows"].append(scope_data(scope))
        operations.setdefault(key, []).append(
            (scope.pk, scope.effect, resolve_read_scope(person, item, context))
        )
    return operations


def _current_signature(person, context, now):
    info = business_explanation(person, now, context)
    return {
        row["permission_code"]: resolve_read_scope(person, row, context)
        for row in info["operations"]
    }


def department_write_authorization(actor):
    """结构锁内的单次摘要和模拟检查闭包；不得持久化或跨请求复用。"""
    from . import business_authorization

    if not connection.in_atomic_block or not business_permissions_enabled():
        raise PermissionDenied
    user = User.objects.filter(pk=getattr(actor, "pk", None), is_active=True).first()
    if not user:
        raise PermissionDenied
    if user.is_superuser:
        return business_authorization_summary(user, granular=True), lambda *args, **kwargs: None
    now = timezone.now()
    context = business_authorization.evaluation_context(now)
    operator = next(
        (
            context["people"].get(pk)
            for pk, link in context["links"].items()
            if link.user_id == user.pk
        ),
        None,
    )
    if operator is None:
        raise PermissionDenied
    info = business_explanation(operator, now, context)
    if not info["login_ready"]:
        raise PermissionDenied
    summary = _summary_for_context(operator, info, context)

    def validate(department_id, *, parent_id, status):
        if not connection.in_atomic_block:
            raise PermissionDenied
        _require_structure_change(
            user, operator, info, context, now, department_id, parent_id, status
        )

    return summary, validate


def _require_structure_change(user, operator, info, context, now, department_id, parent_id, status):
    ceiling = {
        row["permission_code"] for row in info["operations"] if row["effective_scope"] == "all"
    }
    moved = copy(context["departments"][department_id])
    moved.parent_id = parent_id
    moved.status = status
    after = {**context, "departments": {**context["departments"], department_id: moved}}
    subtree = {department_id}
    pending = [department_id]
    while pending:
        pk = pending.pop()
        for row in context["departments"].values():
            if row.parent_id == pk and row.pk not in subtree:
                subtree.add(row.pk)
                pending.append(row.pk)
    # 保护自身主任职和超级管理员关联人员，不以当期角色未变化作为放行理由。
    protected = {operator.pk} | {
        pk for pk, link in context["links"].items() if link.user.is_superuser
    }
    # 仅启停不改变人员任职和范围；移动本人/管理员部门仍保持保护。
    if parent_id != context["departments"][department_id].parent_id and any(
        context["people"][pk].organization_id in subtree
        or any(row.organization_id in subtree for row in context["assignments"].get(pk, []))
        for pk in protected
    ):
        raise PermissionDenied
    # 即使本人不在子树，挂入其部门树也可能扩大当前或未来的数据范围。
    if _current_signature(operator, context, now) != _current_signature(
        operator, after, now
    ) or _signature(operator, context, now) != _signature(operator, after, now):
        raise PermissionDenied
    for person in context["people"].values():
        before_rights, after_rights = (
            _signature(person, context, now),
            _signature(person, after, now),
        )
        if any(
            key not in ceiling and before_rights.get(key) != value
            for key, value in after_rights.items()
        ):
            raise PermissionDenied
