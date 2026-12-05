"""Uncached granular decisions, isolated from all legacy Django grants."""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from ..models import BusinessPermissionCutover, UserPersonLink
from ..permission_catalog import BUSINESS_CATALOG
from ..read_scope import memoized_read, read_scope_active
from .authorization import active, code, current_assignment, evaluation_context, matches, scope_data
from .company_qualification import employee_valid


def business_permission_catalog():
    """Registered business metadata for owning-module capability projections."""
    return dict(BUSINESS_CATALOG)


@memoized_read
def project_member_iam_subjects(person_ids, operation_codes):
    """Resolve ready people together, retaining explicit denials and their original scopes."""
    now = timezone.now()
    context = evaluation_context(now, person_ids=person_ids)
    subjects = {}
    for person_id in person_ids:
        person = context["people"].get(person_id)
        if person is None or person.employment_status == "LEFT":
            continue
        info = business_explanation(person, now, context)
        if not info["login_ready"]:
            continue
        operations = {
            row["permission_code"]: row
            for row in info["operations"]
            if row["permission_code"] in operation_codes
        }
        subjects[person_id] = {
            "user_id": context["links"][person_id].user_id,
            "scopes": {code: row["effective_scope"] for code, row in operations.items()},
            "denied_scopes": {
                code: {source["scope"] for source in row["denies"]}
                for code, row in operations.items()
                if row["denies"]
            },
        }
    return subjects


def interactive_user(actor):
    """Current active, non-integration, not access-ended user; read once per scope."""
    from .active_users import active_user

    return active_user(actor, exclude_access_ended=True)


@memoized_read
def business_permissions_enabled() -> bool:
    return BusinessPermissionCutover.objects.filter(pk=1, mode="GRANULAR").exists()


def effective_scope(allows, denies) -> str:
    if not allows or "all" in denies:
        return "none"
    if "all" in allows:
        return "all_except_self" if "self" in denies else "all"
    return "self" if "self" in allows and "self" not in denies else "none"


def business_explanation(person, now=None, context=None):
    """Explain configured granular sources without Django permission expansion."""
    from .application_authorization import APPLICATION_OPERATIONS, application_scope_summary
    from .organization_scope import OBJECT_OPERATIONS, read_scope_label

    now = now or timezone.now()
    context = context if context is not None else evaluation_context(now, person_id=person.pk)
    link = context["links"].get(person.pk)
    grant = context["grants"].get(link.user_id) if link else None
    access_ended = person.pk in context["access_ended"] or bool(
        link and link.user_id in context["access_ended_users"]
    )
    person_ok = employee_valid(person, resigning=context.get("resignation_pending", frozenset()))
    from django.conf import settings

    ready = bool(
        not access_ended
        and person_ok
        and link
        and link.user.is_active
        and not link.user.is_integration_principal
        and grant
        and grant.is_active
        and grant.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
        and grant.employee_no == person.employee_no
        and (link.user_id, grant.tenant_key, person.employee_no) in context["identities"]
    )
    if not access_ended and person_ok and link and link.user.is_active and link.user.is_superuser:
        return dict(
            login_ready=ready,
            operations=[
                dict(
                    permission_code=key,
                    effective_scope="all",
                    allows=[
                        dict(
                            scope="all",
                            department_ids=[],
                            person_ids=[],
                            source="超级管理员特殊主体（不参与普通禁止）",
                            valid_until=None,
                        )
                    ],
                    denies=[],
                )
                for key in BUSINESS_CATALOG
            ],
        )
    assignment = current_assignment(person, context) if ready else None
    rows = []
    if ready:
        for binding in context["bindings"]:
            if not (
                binding.role.is_active
                and not binding.is_legacy_source
                and active(binding, now)
                and matches(binding, person, assignment, context)
            ):
                continue
            allowed = {p.pk for p in binding.role.permissions.all()}
            rows.extend(
                (scope, f"{binding.target_type} → {binding.role.group.name}", binding.valid_until)
                for scope in binding.scopes.all()
                if not scope.is_legacy_source
                and scope.permission_id in allowed
                and active(scope, now)
            )
    rows.extend(
        (scope, "人员明确禁止" if scope.effect == "deny" else "人员额外授予", scope.valid_until)
        for scope in context["exceptions"]
        if not scope.is_legacy_source
        and scope.person_id == person.pk
        and active(scope, now)
        and (ready or scope.effect == "deny")
    )
    operations = {}
    for scope, source, binding_until in rows:
        key = code(scope.permission)
        definition = BUSINESS_CATALOG.get(key)
        if not definition or scope.scope not in definition.supported_scopes:
            continue
        item = operations.setdefault(key, dict(permission_code=key, allows=[], denies=[]))
        data = scope_data(scope)
        data.pop("permission_code")
        periods = [until for until in (scope.valid_until, binding_until) if until is not None]
        data.update(source=source, valid_until=min(periods) if periods else None)
        item["denies" if scope.effect == "deny" else "allows"].append(data)
    for item in operations.values():
        if item["permission_code"] in OBJECT_OPERATIONS:
            item["effective_scope"] = read_scope_label(person, item, context)
        elif item["permission_code"] in APPLICATION_OPERATIONS:
            item["effective_scope"] = application_scope_summary(item)
        else:
            item["effective_scope"] = effective_scope(
                {row["scope"] for row in item["allows"]}, {row["scope"] for row in item["denies"]}
            )
    return dict(login_ready=ready, operations=list(operations.values()))


def _decision(actor, permission_code):
    if permission_code not in BUSINESS_CATALOG or not business_permissions_enabled():
        return "none", None
    user = interactive_user(actor)
    if not user:
        return "none", None
    if user.is_superuser:
        return "all", None
    link = UserPersonLink.objects.filter(user_id=user.pk).first()
    if not link:
        return "none", None
    now = timezone.now()
    context = evaluation_context(now, person_id=link.person_id)
    person = context["people"].get(link.person_id)
    if not person:
        return "none", None
    info = business_explanation(person, now, context)
    if not info["login_ready"]:
        return "none", None
    operation = next(
        (item for item in info["operations"] if item["permission_code"] == permission_code), None
    )
    return operation["effective_scope"] if operation else "none", person.pk


@memoized_read
def business_permission_scope(actor, permission_code: str) -> str:
    """LEGACY always denies; callers choose one complete mode before evaluating."""
    if read_scope_active():
        return business_authorization_summary(actor)["scopes"].get(permission_code, "none")
    return _decision(actor, permission_code)[0]


def business_authorization_summary(actor, *, granular=None):
    """All registered scopes from one fresh, call-local granular evaluation."""
    enabled = business_permissions_enabled() if granular is None else granular
    return _business_summary(actor, enabled)


@memoized_read
def _business_summary(actor, enabled):
    from ..types import OrganizationObjectScope
    from .organization_scope import OBJECT_OPERATIONS, READ_OPERATIONS

    scopes = dict.fromkeys(BUSINESS_CATALOG, "none")
    result = dict(scopes=scopes, person_id=None, read_scopes={}, object_scopes={})
    if not enabled:
        return result
    # runtime_context applies this same user filter (its context-level access-ended set
    # is a subset of access_ended_user_ids), so checking it first changes no decision
    # and spares superusers from loading the organisation-wide graph.
    user = interactive_user(actor)
    if not user:
        return result
    if user.is_superuser:
        result["scopes"] = dict.fromkeys(BUSINESS_CATALOG, "all")
        result["object_scopes"] = {
            code: OrganizationObjectScope(allow_all=True) for code in OBJECT_OPERATIONS
        }
        result["read_scopes"] = {code: result["object_scopes"][code] for code in READ_OPERATIONS}
        return result
    if read_scope_active():
        from .project_authorization import runtime_context

        scoped_user, person, _, _, context, now = runtime_context(actor)
        if not scoped_user or not person:
            return result
        return _summary_for_context(person, business_explanation(person, now, context), context)
    link = UserPersonLink.objects.filter(user=user).first()
    if not link:
        return result
    now = timezone.now()
    context = evaluation_context(now, person_id=link.person_id)
    person = context["people"].get(link.person_id)
    if person is None:
        return result
    return _summary_for_context(person, business_explanation(person, now, context), context)


def _summary_for_context(person, info, context):
    """IAM 内部纯投影；部门写入可复用锁内完整上下文，不接受外部授权快照。"""
    from .organization_scope import OBJECT_OPERATIONS, READ_OPERATIONS, resolve_read_scope

    result = dict(
        scopes=dict.fromkeys(BUSINESS_CATALOG, "none"),
        person_id=None,
        read_scopes={},
        object_scopes={},
    )
    scopes = result["scopes"]
    if info["login_ready"]:
        result["person_id"] = person.pk
        scopes.update(
            {row["permission_code"]: row["effective_scope"] for row in info["operations"]}
        )
        result["object_scopes"] = {
            row["permission_code"]: resolve_read_scope(person, row, context)
            for row in info["operations"]
            if row["permission_code"] in OBJECT_OPERATIONS
        }
        result["read_scopes"] = {
            code: scope
            for code, scope in result["object_scopes"].items()
            if code in READ_OPERATIONS
        }
    return result


def audit_permission_scope(actor):
    """Union all audit allows, then subtract every deny, across both view codes."""
    if not business_permissions_enabled():
        return "none"
    user = interactive_user(actor)
    if not user:
        return "none"
    if user.is_superuser:
        return "all"
    link = UserPersonLink.objects.select_related("person").filter(user=user).first()
    info = business_explanation(link.person) if link else None
    if not info or not info["login_ready"]:
        return "none"
    rows = [
        row
        for row in info["operations"]
        if row["permission_code"] in {"audit.view_auditevent", "audit.view_all_audit_events"}
    ]
    return effective_scope(
        {s["scope"] for row in rows for s in row["allows"]},
        {s["scope"] for row in rows for s in row["denies"]},
    )


def business_has_permission(
    actor, permission_code: str, *, owner_person_id: int | None = None
) -> bool:
    """The owner is provided by the domain (PM/responsible PM/claimant as appropriate).

    Without an owner this asks for functional capability, not object access.
    Business state and required view intersections remain the caller's responsibility.
    """
    from .application_authorization import APPLICATION_OPERATIONS, application_has_permission
    from .organization_scope import OBJECT_OPERATIONS, business_object_scope

    if permission_code in OBJECT_OPERATIONS and owner_person_id is not None:
        from modules.hr.models import Person

        try:
            scope = business_object_scope(actor, permission_code)
        except PermissionDenied:
            return False
        return Person.objects.filter(scope.people_filter(), pk=owner_person_id).exists()
    if permission_code in APPLICATION_OPERATIONS and owner_person_id is not None:
        return application_has_permission(
            actor, permission_code, owner_person_id=owner_person_id, assigned=False
        )
    scope, person_id = _decision(actor, permission_code)
    if owner_person_id is None:
        return scope != "none"
    own = person_id is not None and person_id == owner_person_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def business_all_scope_person_ids(permission_codes) -> set[int]:
    """Batch active person IDs whose granular scope is 'all' for every given permission."""
    from django.conf import settings

    codes = tuple(permission_codes)
    if not codes or any(key not in BUSINESS_CATALOG for key in codes):
        return set()
    if not business_permissions_enabled():
        return set()
    now = timezone.now()
    context = evaluation_context(now)
    allowed_tenants = set(settings.FEISHU_ALLOWED_TENANT_KEYS)
    result = set()
    for person_id, link in context["links"].items():
        user = link.user
        if not user.is_active or user.pk in context["access_ended_users"]:
            continue
        person = context["people"].get(person_id)
        grant = context["grants"].get(user.pk)
        if not (
            employee_valid(person, resigning=context.get("resignation_pending", frozenset()))
            and grant
            and grant.is_active
            and grant.tenant_key in allowed_tenants
            and grant.employee_no == person.employee_no
        ):
            continue
        if user.is_superuser:
            result.add(person_id)
            continue
        info = business_explanation(person, now, context)
        if not info["login_ready"]:
            continue
        scopes = {row["permission_code"]: row["effective_scope"] for row in info["operations"]}
        if all(scopes.get(key) == "all" for key in codes):
            result.add(person_id)
    return result


def require_business_permission(
    actor, permission_code: str, *, owner_person_id: int | None = None
) -> None:
    if not business_has_permission(actor, permission_code, owner_person_id=owner_person_id):
        raise PermissionDenied
