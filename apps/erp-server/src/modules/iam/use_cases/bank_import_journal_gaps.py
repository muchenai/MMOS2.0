"""Read-only list of grants that lose statement import once it requires the cash journal.

Configuration-level check: a person may still receive the journal view from another
binding or exception, so every row is a candidate for manual review, never an auto-grant.
"""

from django.contrib.auth.models import Group, Permission
from django.db.models import Q
from django.utils import timezone

from ..models import AuthorizationBinding, PermissionScope, User
from ..permission_catalog import BANK_JOURNAL_BOUND_CODES
from .authorization import active

JOURNAL_VIEW = "annotation.view_cash_journal"
RELEVANT = (*BANK_JOURNAL_BOUND_CODES, JOURNAL_VIEW)


def _code(permission):
    return f"{permission.content_type.app_label}.{permission.codename}"


def _relevant_permissions():
    query = Q()
    for value in RELEVANT:
        app, codename = value.split(".", 1)
        query |= Q(content_type__app_label=app, codename=codename)
    return Permission.objects.filter(query).select_related("content_type")


def _gap(codes):
    bound = sorted(set(codes) & set(BANK_JOURNAL_BOUND_CODES))
    return bound if bound and JOURNAL_VIEW not in codes else []


def _role_bindings(now):
    rows = []
    bindings = (
        AuthorizationBinding.objects.filter(role__is_active=True)
        .select_related("role__group")
        .prefetch_related("role__permissions__content_type", "scopes__permission__content_type")
        .order_by("role_id", "pk")
    )
    for binding in bindings:
        if not active(binding, now):
            continue
        role_codes = {_code(p) for p in binding.role.permissions.all()}
        codes = {
            _code(scope.permission)
            for scope in binding.scopes.all()
            if scope.effect == "allow"
            and active(scope, now)
            and _code(scope.permission) in role_codes
        }
        if missing := _gap(codes):
            rows.append(
                {
                    "role_id": binding.role_id,
                    "role_name": binding.role.group.name,
                    "binding_id": binding.pk,
                    "target_type": binding.target_type,
                    "department_id": binding.department_id,
                    "position_id": binding.position_id,
                    "person_id": binding.person_id,
                    "permission_codes": missing,
                }
            )
    return rows


def _person_exceptions(now, permissions):
    by_person = {}
    scopes = PermissionScope.objects.filter(
        binding=None, permission__in=permissions
    ).select_related("permission__content_type")
    for scope in scopes:
        if scope.effect == "allow" and active(scope, now):
            by_person.setdefault(scope.person_id, set()).add(_code(scope.permission))
    return [
        {"person_id": person_id, "permission_codes": missing}
        for person_id, codes in sorted(by_person.items())
        if (missing := _gap(codes))
    ]


def _legacy(permissions):
    names = {p.pk: _code(p) for p in permissions}
    groups, group_names = {}, {}
    for group_id, name, permission_id in Group.objects.filter(permissions__in=names).values_list(
        "pk", "name", "permissions"
    ):
        groups.setdefault(group_id, set()).add(names[permission_id])
        group_names[group_id] = name
    for group_id, codes in sorted(groups.items()):
        if missing := _gap(codes):
            yield (
                "groups",
                {
                    "group_id": group_id,
                    "group_name": group_names[group_id],
                    "permission_codes": missing,
                },
            )
    direct = {}
    for user_id, permission_id in User.objects.filter(
        is_superuser=False, user_permissions__in=names
    ).values_list("pk", "user_permissions"):
        direct.setdefault(user_id, set()).add(names[permission_id])
    memberships = User.groups.through.objects.filter(user_id__in=direct, group_id__in=groups)
    for user_id, group_id in memberships.values_list("user_id", "group_id"):
        direct[user_id] |= groups[group_id]
    for user_id, codes in sorted(direct.items()):
        if missing := _gap(codes):
            yield "users", {"user_id": user_id, "permission_codes": missing}


def bank_import_journal_gaps(now=None):
    from .business_authorization import business_permissions_enabled

    now = now or timezone.now()
    permissions = list(_relevant_permissions())
    legacy = {"groups": [], "users": []}
    for kind, row in _legacy(permissions):
        legacy[kind].append(row)
    return {
        "mode": "GRANULAR" if business_permissions_enabled() else "LEGACY",
        "required_permission": JOURNAL_VIEW,
        "bound_permissions": list(BANK_JOURNAL_BOUND_CODES),
        "role_bindings": _role_bindings(now),
        "person_exceptions": _person_exceptions(now, permissions),
        "legacy_groups": legacy["groups"],
        "legacy_users": legacy["users"],
    }
