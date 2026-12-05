"""Explain sources; only existing IAM services decide effective authorization."""

from types import SimpleNamespace

from django.contrib.auth.models import Group, Permission

from ..permission_catalog import CATALOG
from .application_authorization import (
    APPLICATION_OPERATIONS,
    application_authorization,
    application_scope_allows,
    application_scope_summary,
)
from .authorization import active, code, current_assignment, matches
from .business_authorization import business_has_permission
from .company_qualification import employee_valid
from .integration_authorization import interactive_login_forbidden
from .project_authorization import (
    permission_scope_from_context,
    project_authorization_summary,
    project_has_permission,
    project_permission_scope,
)


def _object_match(scope, person_id, owner_person_id, assigned):
    if scope not in {"all", "self", "assigned"}:
        return None
    context = {
        "person_id": person_id,
        "operations": {"annotation.view_application": {"allows": [{"scope": scope}], "denies": []}},
    }
    return application_scope_allows(
        context, "annotation.view_application", owner_person_id=owner_person_id, assigned=assigned
    )


def _source_state(scope, binding, *, now, granular, applicable, available, special):
    rows = [scope, *([binding] if binding else [])]
    if granular and any(row.is_legacy_source for row in rows):
        return "legacy_ignored"
    if any(not row.is_active for row in rows) or binding and not binding.role.is_active:
        return "inactive"
    if any(row.valid_until and row.valid_until <= now for row in rows):
        return "expired"
    if any(row.valid_from and now < row.valid_from for row in rows):
        return "not_started"
    if not applicable or special:
        return "not_applicable"
    if not available:
        return "unavailable"
    # Keep the runtime boundary (inclusive start / exclusive end) authoritative.
    return "effective" if all(active(row, now) for row in rows) else "unavailable"


def _configured_sources(person, subject, codes, *, context, info, now, granular, owner, assigned):
    result = {key: [] for key in codes}
    assignment = current_assignment(person, context)
    anchor = SimpleNamespace(organization_id=person.organization_id, position_id=person.position_id)
    person_ok = employee_valid(person, resigning=context.get("resignation_pending", frozenset()))
    special = bool(
        subject
        and subject.is_active
        and not interactive_login_forbidden(subject.pk)
        and subject.is_superuser
        and not info["access_ended"]
        and subject.pk not in context["access_ended_users"]
        and person_ok
    )
    rows = [(scope, None, True) for scope in context["exceptions"] if scope.person_id == person.pk]
    for binding in context["bindings"]:
        applicable = matches(binding, person, assignment, context)
        if not applicable and not matches(binding, person, anchor, context):
            continue
        allowed = {permission.pk for permission in binding.role.permissions.all()}
        rows.extend(
            (scope, binding, applicable and scope.permission_id in allowed)
            for scope in binding.scopes.all()
        )
    for scope, binding, applicable in rows:
        actual = code(scope.permission)
        keys = [actual] if actual in result else []
        if not granular and actual == "annotation.manage_all_projects" and scope.effect == "allow":
            keys.extend(
                key
                for key in ("annotation.view_project", "annotation.change_project")
                if key in result
            )
        if not keys:
            continue
        starts = [row.valid_from for row in (scope, binding) if row and row.valid_from]
        ends = [row.valid_until for row in (scope, binding) if row and row.valid_until]
        available = bool(subject and (info["login_ready"] or scope.effect == "deny"))
        for key in keys:
            expanded = key != actual
            expansion_active = (
                any(
                    row["permission_code"] == actual and row["effective_scope"] == "all"
                    for row in info["operations"]
                )
                if expanded
                else True
            )
            source = {
                "reference": f"binding:{binding.pk}/scope:{scope.pk}"
                if binding
                else f"scope:{scope.pk}",
                "kind": "binding" if binding else "person_exception",
                "label": f"角色绑定：{binding.role.group.name}"
                if binding
                else ("人员明确禁止" if scope.effect == "deny" else "人员额外授予"),
                "effect": scope.effect,
                "scope": scope.scope,
                "state": _source_state(
                    scope,
                    binding,
                    now=now,
                    granular=granular,
                    applicable=applicable and expansion_active,
                    available=available,
                    special=special,
                ),
                "matches_object": _object_match(scope.scope, person.pk, owner, assigned),
                "valid_from": max(starts) if starts else None,
                "valid_until": min(ends) if ends else None,
            }
            if expanded:
                source["label"] += "（管理全部项目派生）"
            result[key].append(source)
    return result


def _django_sources(subject, codes, *, person, context, info, granular, owner, assigned):
    result = {key: [] for key in codes}
    if not subject:
        return result
    forbidden = interactive_login_forbidden(subject.pk)
    direct = list(subject.user_permissions.select_related("content_type"))
    groups = Group.objects.filter(user=subject).prefetch_related("permissions__content_type")
    rows = [
        (permission, f"django_permission:{permission.pk}", "django_direct", "Django 直接授权")
        for permission in direct
    ]
    for group in groups:
        rows.extend(
            (
                permission,
                f"django_group:{group.pk}/permission:{permission.pk}",
                "django_group",
                f"Django 组：{group.name}",
            )
            for permission in group.permissions.all()
        )
    live = set(
        Permission.objects.filter(user=subject).values_list("content_type__app_label", "codename")
    )
    live.update(
        Permission.objects.filter(group__user=subject).values_list(
            "content_type__app_label", "codename"
        )
    )
    live_codes = {f"{app}.{name}" for app, name in live}
    for key in codes:
        for permission, reference, kind, label in rows:
            actual = code(permission)
            implied = actual == "annotation.manage_all_projects" and key in {
                "annotation.view_project",
                "annotation.change_project",
            }
            implied = implied or (
                actual == "annotation.manage_all_projects"
                and key in {"annotation.view_quotation", "annotation.change_quotation"}
                and key in live_codes
            )
            if actual != key and not implied:
                continue
            scope = permission_scope_from_context(subject, person, None, live_codes, key)
            result[key].append(
                {
                    "reference": reference,
                    "kind": kind,
                    "label": label,
                    "effect": "allow",
                    "scope": scope,
                    "state": "legacy_ignored"
                    if granular
                    else "effective"
                    if subject.is_active
                    and not forbidden
                    and not info["access_ended"]
                    and subject.pk not in context["access_ended_users"]
                    and employee_valid(
                        person, resigning=context.get("resignation_pending", frozenset())
                    )
                    else "unavailable",
                    "matches_object": _object_match(scope, person.pk, owner, assigned),
                    "valid_from": None,
                    "valid_until": None,
                }
            )
    return result


def permission_sources(subject, person, codes, *, context, info, now, granular, owner, assigned):
    codes = list(dict.fromkeys(codes))
    sources = _configured_sources(
        person,
        subject,
        codes,
        context=context,
        info=info,
        now=now,
        granular=granular,
        owner=owner,
        assigned=assigned,
    )
    django_sources = _django_sources(
        subject,
        codes,
        person=person,
        context=context,
        info=info,
        granular=granular,
        owner=owner,
        assigned=assigned,
    )
    application = (
        application_authorization(subject)
        if subject and granular and APPLICATION_OPERATIONS.intersection(codes)
        else None
    )
    result = []
    for key in codes:
        effective_scope, allowed = "none", False
        if subject:
            if granular and key in APPLICATION_OPERATIONS:
                effective_scope = application_scope_summary(application["operations"].get(key, {}))
                allowed = application_scope_allows(
                    application, key, owner_person_id=owner, assigned=assigned
                )
            elif not granular and key == "annotation.assign_application_pm":
                # The legacy PMO path requests this global code explicitly in its
                # IAM summary; it is intentionally outside PROJECT_PERMISSIONS.
                effective_scope = project_authorization_summary(subject, permission_codes=(key,))[
                    "scopes"
                ][key]
                allowed = effective_scope == "all"
            else:
                effective_scope = project_permission_scope(subject, key)
                allowed = (business_has_permission if granular else project_has_permission)(
                    subject, key, owner_person_id=owner
                )
        rows = sources[key] + django_sources[key]
        if subject and subject.is_superuser and effective_scope == "all":
            rows.insert(
                0,
                {
                    "reference": f"superuser:{subject.pk}",
                    "kind": "superuser",
                    "label": "超级管理员特殊主体（仍需业务校验）",
                    "effect": "allow",
                    "scope": "all",
                    "state": "effective",
                    "matches_object": True,
                    "valid_from": None,
                    "valid_until": None,
                },
            )
        result.append(
            {
                "code": key,
                "label": CATALOG.get(key, (key,))[0],
                "effective_scope": effective_scope,
                "allowed": bool(allowed),
                "sources": rows,
            }
        )
    return result
