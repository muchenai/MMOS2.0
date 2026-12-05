"""公司任职的只读权限投影及授权上限；HR 不导入 IAM 内部实现。"""

import hashlib
import json
from copy import copy

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.organization.services import lock_structure_mutation

from ..models import AuthorizationRevision, BusinessPermissionCutover, User, UserPersonLink
from ..permission_catalog import BUSINESS_CATALOG
from .authorization import (
    binding_data,
    code,
    encode,
    evaluation_context,
    fingerprint,
    matches,
    role_data,
    time_signature,
)
from .business_authorization import business_explanation, business_permissions_enabled
from .company_qualification import employee_valid, qualify
from .organization_scope import business_object_scope


def require_assignment_operator(actor, person_id, *, department_id=None, manager_id=None):
    """即时动作范围：源人员、目标部门和选定主管都不能越界。"""
    scope = business_object_scope(actor, "hr.change_primary_assignment")
    user = User.objects.get(pk=actor.pk, is_active=True)
    if not user.is_superuser:
        from .lifecycle_access import resignation_pending_person_ids

        link = UserPersonLink.objects.select_related("person").filter(user=user).first()
        # The operator's own rights: a LEAVING operator keeps them until the access cutoff.
        resigning = (
            set(resignation_pending_person_ids(timezone.now()).filter(person_id=link.person_id))
            if link and link.person.employment_status == "LEAVING"
            else set()
        )
        if (
            not link
            or not employee_valid(link.person, resigning=resigning)
            or link.person_id == person_id
        ):
            raise PermissionDenied
    person = get_object_or_404(Person.objects.filter(scope.people_filter()), pk=person_id)
    if (
        not user.is_superuser
        and UserPersonLink.objects.filter(person_id=person_id, user__is_superuser=True).exists()
    ):
        raise PermissionDenied
    if department_id is not None and not scope.assignment_department_allowed(person, department_id):
        raise Http404
    if manager_id is not None:
        get_object_or_404(
            Person.objects.filter(scope.people_filter()).only("person_id"), pk=manager_id
        )
    return scope


def require_company_business_permission(actor, permission_code, *, owner_person_id=None):
    """新公司用例的准入，共用粒度解释器；不启用旧 Django 权限或缺公司兜底。"""
    from .business_authorization import interactive_user

    if permission_code not in BUSINESS_CATALOG or not business_permissions_enabled():
        raise PermissionDenied
    user = interactive_user(actor)
    if not user:
        raise PermissionDenied
    if user.is_superuser:
        return
    now = timezone.now()
    context = _context(now)
    link = UserPersonLink.objects.filter(user=user).first()
    person = context["people"].get(link.person_id) if link else None
    info = _operations(person, context, now)
    scope = next(
        (
            item["effective_scope"]
            for item in info["operations"]
            if item["permission_code"] == permission_code
        ),
        "none",
    )
    own = person is not None and owner_person_id == person.pk
    allowed = (
        scope != "none"
        if owner_person_id is None
        else scope == "all" or scope == "self" and own or scope == "all_except_self" and not own
    )
    if not info["login_ready"] or not allowed:
        raise PermissionDenied


def _context(now):
    return evaluation_context(now)


def _operations(person, context, now):
    # Mirrors the runtime evaluator, which keeps a LEAVING person's rights until the cutoff.
    if not employee_valid(person, resigning=context.get("resignation_pending", frozenset())):
        return dict(login_ready=False, operations=[])
    result = business_explanation(person, now, context)
    return dict(
        login_ready=result["login_ready"],
        operations=sorted(
            [
                dict(
                    permission_code=item["permission_code"], effective_scope=item["effective_scope"]
                )
                for item in result["operations"]
            ],
            key=lambda item: item["permission_code"],
        ),
    )


_RELATIVE_SCOPES = frozenset({"department", "department_tree"})


def _potential(person, assignment, context, now):
    grants = set()
    for binding in context["bindings"]:
        # 包括未来生效角色，防止今天调岗、明天自动提权；人员直绑若含相对部门范围也会随调岗变化。
        is_person_binding = binding.target_type == "person"
        if (
            binding.is_legacy_source
            or not binding.is_active
            or not binding.role.is_active
            or binding.valid_until is not None
            and binding.valid_until <= now
            or not matches(binding, person, assignment, context)
        ):
            continue
        allowed = {row.pk for row in binding.role.permissions.all()}
        for scope in binding.scopes.all():
            key = code(scope.permission)
            definition = BUSINESS_CATALOG.get(key)
            if (
                scope.permission_id in allowed
                and not scope.is_legacy_source
                and scope.is_active
                and (scope.valid_until is None or scope.valid_until > now)
                and definition
                and scope.scope in definition.supported_scopes
                and (not is_person_binding or scope.scope in _RELATIVE_SCOPES)
            ):
                grants.add((key, scope.scope))
    for scope in context["exceptions"]:
        key = code(scope.permission)
        definition = BUSINESS_CATALOG.get(key)
        if (
            not scope.is_legacy_source
            and scope.is_active
            and scope.effect == "allow"
            and scope.person_id == person.pk
            and (scope.valid_until is None or scope.valid_until > now)
            and definition
            and scope.scope in _RELATIVE_SCOPES
            and scope.scope in definition.supported_scopes
        ):
            grants.add((key, scope.scope))
    return [dict(permission_code=key, scope=scope) for key, scope in sorted(grants)]


def _removed_relative_deny_codes(original, person, qualified, context, after_context, now):
    """Relative personal denies can expand access when the target moves departments."""
    if person.organization_id == original.organization_id:
        return set()
    removed_denies = set()
    for scope in context["exceptions"]:
        key = code(scope.permission)
        definition = BUSINESS_CATALOG.get(key)
        if (
            not scope.is_legacy_source
            and scope.is_active
            and scope.effect == "deny"
            and scope.person_id == person.pk
            and (scope.valid_until is None or scope.valid_until > now)
            and definition
            and scope.scope in _RELATIVE_SCOPES
            and scope.scope in definition.supported_scopes
        ):
            removed_denies.add(key)
    if not removed_denies:
        return set()
    has_allow = set()
    for binding in after_context["bindings"]:
        if (
            not binding.is_legacy_source
            and binding.is_active
            and binding.role.is_active
            and (binding.valid_until is None or binding.valid_until > now)
            and matches(binding, person, qualified, after_context)
        ):
            allowed = {p.pk for p in binding.role.permissions.all()}
            for scope in binding.scopes.all():
                key = code(scope.permission)
                if (
                    key in removed_denies
                    and scope.permission_id in allowed
                    and not scope.is_legacy_source
                    and scope.is_active
                    and scope.effect == "allow"
                    and (scope.valid_until is None or scope.valid_until > now)
                ):
                    has_allow.add(key)
    for scope in after_context["exceptions"]:
        key = code(scope.permission)
        if (
            key in removed_denies
            and not scope.is_legacy_source
            and scope.is_active
            and scope.effect == "allow"
            and scope.person_id == person.pk
            and (scope.valid_until is None or scope.valid_until > now)
        ):
            has_allow.add(key)
    return has_allow


def _scope_expanded(before_scope, after_scope):
    if not after_scope.has_grant:
        return False
    if not before_scope.has_grant:
        return True
    return bool(
        (after_scope.allow_all and not before_scope.allow_all)
        or (after_scope.allow_departments - before_scope.allow_departments)
        or (after_scope.allow_people - before_scope.allow_people)
        or (before_scope.deny_all and not after_scope.deny_all)
        or (before_scope.deny_departments - after_scope.deny_departments)
        or (before_scope.deny_people - after_scope.deny_people)
    )


def _expanded_permission_codes(original, person, context, after_context, now):
    from .organization_scope import OBJECT_OPERATIONS, resolve_read_scope

    before_info = business_explanation(original, now, context)
    after_info = business_explanation(person, now, after_context)
    if not after_info["login_ready"]:
        return set()
    before_ops = (
        {item["permission_code"]: item for item in before_info["operations"]}
        if before_info["login_ready"]
        else {}
    )
    after_ops = {item["permission_code"]: item for item in after_info["operations"]}
    expanded = set()
    for key, after_item in after_ops.items():
        before_item = before_ops.get(key)
        if key in OBJECT_OPERATIONS:
            empty = {"allows": [], "denies": []}
            before_scope = resolve_read_scope(original, before_item or empty, context)
            after_scope = resolve_read_scope(person, after_item, after_context)
            if _scope_expanded(before_scope, after_scope):
                expanded.add(key)
            continue
        before_eff = before_item["effective_scope"] if before_item else "none"
        after_eff = after_item["effective_scope"]
        if after_eff == "none" or after_eff == before_eff:
            continue
        if before_eff == "all" and after_eff in {"self", "all_except_self", "restricted"}:
            continue
        expanded.add(key)
    return expanded


def assignment_authorization_impact(
    actor, person_id, *, company_id, department_id, position_id, manager_id, check_manager=True
):
    """被 HR 关系校验后调用；不写任职或身份，不暴露其他人员的授权明细。"""
    require_assignment_operator(
        actor,
        person_id,
        department_id=department_id,
        manager_id=manager_id if check_manager else None,
    )
    user = User.objects.get(pk=actor.pk, is_active=True)
    now = timezone.now()
    context = _context(now)
    original = context["people"][person_id]
    person = copy(original)
    person.company_id, person.organization_id = company_id, department_id
    person.position_id, person.manager_id = position_id, manager_id
    candidate = EmploymentAssignment(
        person_id=person.pk,
        company_id=company_id,
        organization_id=department_id,
        position_id=position_id,
        manager_id=manager_id,
        employment_type=person.employment_type,
        job_level=person.job_level,
        effective_from=timezone.localdate(now),
    )
    after_context = {
        **context,
        "assignments": {**context["assignments"], person.pk: [candidate]},
        "people": {**context["people"], person.pk: person},
    }
    qualified = qualify(person, after_context)[1]
    if qualified is None:
        raise PermissionDenied
    potential = _potential(person, qualified, after_context, now)
    if not user.is_superuser:
        operator = next(
            (
                row
                for row in context["people"].values()
                if (link := context["links"].get(row.pk)) and link.user_id == user.pk
            ),
            None,
        )
        rights = _operations(operator, context, now)["operations"] if operator else []
        # 首版授权配置只有超级管理员能发布，普通维护人的上限从即时有效 all 权限取。
        ceiling = {item["permission_code"] for item in rights if item["effective_scope"] == "all"}
        required_codes = (
            {item["permission_code"] for item in potential}
            | _expanded_permission_codes(original, person, context, after_context, now)
            | _removed_relative_deny_codes(original, person, qualified, context, after_context, now)
        )
        if any(permission_code not in ceiling for permission_code in required_codes):
            raise PermissionDenied
    before = _operations(original, context, now)
    after = _operations(person, after_context, now)
    return dict(
        operations_before=before["operations"],
        operations_after=after["operations"],
        login_ready=after["login_ready"],
        potential_permissions=potential,
    )


def assignment_authorization_stamp():
    """只返回摘要。名称、身份、角色、范围、有效期及环境开关全部参与失效判断。"""
    from ..models import AuthorizationBinding, PermissionScope, RoleProfile
    from .authorization import exception_data

    now = timezone.now()
    state = dict(
        master=fingerprint(),
        roles=[
            role_data(row)
            for row in RoleProfile.objects.select_related("group")
            .prefetch_related("permissions__content_type")
            .order_by("pk")
        ],
        bindings=[
            binding_data(row)
            for row in AuthorizationBinding.objects.prefetch_related(
                "scopes__permission__content_type", "scopes__departments", "scopes__people"
            ).order_by("pk")
        ],
        exceptions=[
            exception_data(row)
            for row in PermissionScope.objects.filter(binding=None)
            .select_related("permission__content_type")
            .prefetch_related("departments", "people")
            .order_by("pk")
        ],
        scopes=list(PermissionScope.objects.order_by("pk").values()),
        users=list(User.objects.order_by("pk").values("id", "auth_version")),
        cutover=list(BusinessPermissionCutover.objects.order_by("pk").values()),
        environment=[
            settings.FEISHU_SSO_ENABLED,
            settings.FEISHU_CLIENT_ID,
            sorted(settings.FEISHU_ALLOWED_TENANT_KEYS),
        ],
        times=time_signature(now),
    )
    return dict(
        revision=AuthorizationRevision.objects.filter(pk=1)
        .values_list("version", flat=True)
        .first()
        or 0,
        digest=hashlib.sha256(json.dumps(encode(state), sort_keys=True).encode()).hexdigest(),
    )


def advance_authorization_revision():
    """组织/HR 真实变更的技术失效通知；不授予权限，必须与业务写入同事务。"""
    if not connection.in_atomic_block:
        raise RuntimeError("Authorization revision requires a business transaction")
    lock_structure_mutation()
    with transaction.atomic():
        row, _ = AuthorizationRevision.objects.get_or_create(pk=1)
        row = AuthorizationRevision.objects.select_for_update().get(pk=row.pk)
        row.version += 1
        row.save(update_fields=["version"])
    return row.version
