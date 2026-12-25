"""Business operations are integrated; unconverted modules retain their own checks."""

import ast
import hashlib
import json

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, prefetch_related_objects
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.models import BusinessOperation
from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.services import person_display_names
from modules.organization.models import Organization, Position
from modules.organization.services import lock_structure_mutation

from ..authorization_schemas import AuthorizationBatchChange, AuthorizationChange
from ..models import (
    AuthorizationBinding,
    AuthorizationRevision,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from ..permission_catalog import BUSINESS_CATALOG, CATALOG, LEGACY_CATALOG, catalog_items
from ..permission_locations import menu_pages
from .authorization_expansion import (
    propagate_role_permissions,
    referenced_people,
    validate_expansion,
)
from .display_names import attach_user_names, user_display_names

NOTICE = (
    "已接入的细粒度业务权限及待接入项以目录为准；当前环境是否启用以 LEGACY/GRANULAR 模式为准。"
    "客户、报价、身份关联和安全审计已接入统一决策；发布仍仅限有效超级管理员。"
)


def require(actor, write=False):
    from .business_authorization import (
        business_has_permission,
        business_permissions_enabled,
        interactive_user,
    )

    if not actor or not getattr(actor, "is_active", False):
        raise PermissionDenied
    user = interactive_user(actor)
    if not user:
        raise PermissionDenied
    if business_permissions_enabled():
        if user.is_superuser or (
            not write and business_has_permission(user, "iam.view_permission_management")
        ):
            return user
        raise PermissionDenied
    if not (user.is_superuser or (not write and user.has_perm("iam.view_permission_management"))):
        raise PermissionDenied
    return user


def code(permission):
    return f"{permission.content_type.app_label}.{permission.codename}"


def permission(code_value):
    if code_value not in CATALOG:
        raise HttpError(422, "未注册或未实现的权限")
    app, codename = code_value.split(".")
    return get_object_or_404(Permission, content_type__app_label=app, codename=codename)


def permissions_by_code(codes):
    unique_codes = list(dict.fromkeys(codes))
    if not unique_codes:
        return {}
    apps, codenames = set(), set()
    for code_value in unique_codes:
        if code_value not in CATALOG:
            raise HttpError(422, "未注册或未实现的权限")
        app, codename = code_value.split(".", 1)
        apps.add(app)
        codenames.add(codename)
    found = {
        code(p): p
        for p in Permission.objects.select_related("content_type").filter(
            content_type__app_label__in=apps, codename__in=codenames
        )
    }
    for code_value in unique_codes:
        if code_value not in found:
            raise Http404(f"Permission not found: {code_value}")
    return {code_value: found[code_value] for code_value in unique_codes}


def revision():
    return AuthorizationRevision.objects.get_or_create(pk=1)[0]


def encode(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def fingerprint():
    models = [
        Organization,
        Position,
        Person,
        EmploymentAssignment,
        UserPersonLink,
        LoginGrant,
        FeishuIdentity,
    ]
    digest = hashlib.sha256()
    encoder = DjangoJSONEncoder(sort_keys=True)
    for model in models:
        rows = list(model.objects.order_by("pk").values())
        for chunk in encoder.iterencode(rows):
            digest.update(chunk.encode())
        digest.update(b"\0")
    users = list(User.objects.order_by("pk").values("id", "is_active", "is_superuser"))
    for chunk in encoder.iterencode(users):
        digest.update(chunk.encode())
    return digest.hexdigest()


def _scopes_queryset():
    return PermissionScope.objects.prefetch_related(
        "permission__content_type", "departments", "people"
    )


def _role_queryset():
    return RoleProfile.objects.select_related("group").prefetch_related(
        Prefetch("permissions", queryset=Permission.objects.select_related("content_type"))
    )


def _role_bindings_queryset(role):
    return AuthorizationBinding.objects.filter(role=role).prefetch_related(
        Prefetch("scopes", queryset=_scopes_queryset())
    )


def scope_data(scope):
    return {
        "permission_code": code(scope.permission),
        "scope": scope.scope,
        "department_ids": sorted(d.pk for d in scope.departments.all()),
        "person_ids": sorted(p.pk for p in scope.people.all()),
    }


def role_data(role):
    return dict(
        id=role.pk,
        name=role.group.name,
        description=role.description,
        is_active=role.is_active,
        permission_codes=sorted(code(p) for p in role.permissions.all()),
        version=role.version,
    )


def binding_data(binding):
    return dict(
        kind="binding",
        is_legacy_source=binding.is_legacy_source,
        id=binding.pk,
        role_id=binding.role_id,
        target_type=binding.target_type,
        department_id=binding.department_id,
        position_id=binding.position_id,
        person_id=binding.person_id,
        include_descendants=binding.include_descendants,
        is_active=binding.is_active,
        valid_from=binding.valid_from,
        valid_until=binding.valid_until,
        scopes=[scope_data(s) for s in binding.scopes.all()],
        reason=binding.reason,
    )


def exception_data(scope):
    return dict(
        kind="exception",
        is_legacy_source=scope.is_legacy_source,
        id=scope.pk,
        person_id=scope.person_id,
        is_active=scope.is_active,
        effect=scope.effect,
        valid_from=scope.valid_from,
        valid_until=scope.valid_until,
        scopes=[scope_data(scope)],
        reason=scope.reason,
    )


def legacy_data(users):
    users = list(users)
    permissions = Permission.objects.select_related("content_type")
    prefetch_related_objects(
        users,
        Prefetch(
            "groups",
            queryset=Group.objects.prefetch_related(Prefetch("permissions", queryset=permissions)),
        ),
        Prefetch("user_permissions", queryset=permissions),
    )
    # The configured ModelBackend's permission queries bypass relation prefetch caches.
    # Project its union from this read's relations, keeping custom backends authoritative.
    model_backend = settings.AUTHENTICATION_BACKENDS == [
        "django.contrib.auth.backends.ModelBackend"
    ]
    superuser_permissions = (
        sorted({code(p) for p in permissions})
        if model_backend and any(u.is_active and u.is_superuser for u in users)
        else []
    )
    names = user_display_names(u.pk for u in users)
    result = []
    for user in users:
        groups = list(user.groups.all())
        if not model_backend:
            granted = sorted(user.get_all_permissions())
        elif not user.is_active:
            granted = []
        elif user.is_superuser:
            granted = superuser_permissions
        else:
            granted = sorted(
                {code(p) for p in user.user_permissions.all()}
                | {code(p) for group in groups for p in group.permissions.all()}
            )
        result.append(
            dict(
                user_id=user.pk,
                username=user.username,
                display_name=names[user.pk],
                is_active=user.is_active,
                is_superuser=user.is_superuser,
                groups=[group.name for group in groups],
                permissions=granted,
            )
        )
    return result


def _actor_has_permission(actor, permission_code):
    from .business_authorization import business_has_permission, business_permissions_enabled

    if actor.is_superuser:
        return True
    if business_permissions_enabled():
        return business_has_permission(actor, permission_code)
    return actor.has_perm(permission_code)


def _attach_people_avatars(actor, people):
    from modules.hr.services import visible_directory_people
    from modules.integration.services import person_avatar_urls

    if not people:
        return
    try:
        visible = visible_directory_people(actor)
    except PermissionDenied:
        return
    ids = [row["id"] for row in people]
    urls = person_avatar_urls(visible.filter(pk__in=ids).values_list("pk", flat=True))
    for row in people:
        if row["id"] in urls:
            row["avatar_url"] = urls[row["id"]]


def authorization_state(actor, *, include_legacy=True, include_events=True):
    user = require(actor)
    is_full_admin = bool(user.is_superuser)
    can_view_people = is_full_admin or _actor_has_permission(user, "hr.view_people")
    can_view_audit = is_full_admin or _actor_has_permission(user, "audit.view_all_audit_events")
    # Keep the scope query unjoined: joining permissions can change the existing
    # database traversal order of scopes within a binding.
    scopes = _scopes_queryset()
    bindings = [
        binding_data(b)
        for b in AuthorizationBinding.objects.prefetch_related(Prefetch("scopes", queryset=scopes))
    ]
    exceptions = [exception_data(s) for s in scopes.filter(binding=None)]

    def person_option(person):
        return dict(
            id=person.pk,
            name=person.name,
            status=person.status,
            employee_no=person.employee_no if can_view_people else None,
            department_id=person.organization_id if can_view_people else None,
        )

    people = (
        [person_option(p) for p in Person.objects.order_by("pk")[:100]] if is_full_admin else []
    )
    referenced = set()
    for row in bindings + exceptions:
        if row.get("person_id"):
            referenced.add(row["person_id"])
        for scope in row["scopes"]:
            referenced.update(scope["person_ids"])
    referenced.difference_update(row["id"] for row in people)
    if referenced:
        people.extend(
            person_option(p) for p in Person.objects.filter(pk__in=referenced).order_by("pk")
        )
    _attach_people_avatars(actor, people)
    events = (
        list(BusinessOperation.objects.filter(object_type="authorization").order_by("-id")[:200])
        if include_events and can_view_audit
        else []
    )
    if events:
        attach_user_names(events)
        attach_event_object_labels(events)
    return dict(
        revision=AuthorizationRevision.objects.filter(pk=1)
        .values_list("version", flat=True)
        .first()
        or 0,
        notice=NOTICE + " 历史授权与变更记录支持分页查询；人员可按姓名或工号搜索。",
        catalog=catalog_items(),
        menu_pages=menu_pages(),
        roles=[role_data(r) for r in _role_queryset()],
        bindings=bindings,
        exceptions=exceptions,
        people=people,
        departments=[
            dict(
                id=d.pk,
                name=d.organization_name,
                status=d.status,
                parent_id=d.parent_id,
                organization_type=d.organization_type,
            )
            for d in Organization.objects.filter(deleted_at__isnull=True).order_by("pk")
        ],
        positions=[
            dict(
                id=p.pk,
                name=p.position_name,
                status=p.status,
                department_id=p.department_id or p.organization_id,
            )
            for p in Position.objects.filter(deleted_at__isnull=True).order_by("pk")
        ],
        legacy=(
            legacy_data(User.objects.order_by("pk")[:200])
            if include_legacy and is_full_admin
            else []
        ),
        events=events,
    )


def evaluation_context(now, person_id=None, *, person_ids=None, include_diagnostic_sources=False):
    from .company_qualification import employee_valid
    from .lifecycle_access import (
        access_ended_person_ids,
        access_ended_user_ids,
        resignation_pending_person_ids,
    )

    targeted = person_id is not None or person_ids is not None
    departments = {d.pk: d for d in Organization.objects.all()}
    positions = {p.pk: p for p in Position.objects.all()}
    today = timezone.localdate(now)

    if not targeted:
        assignments = {}
        for row in EmploymentAssignment.objects.filter(
            is_primary=True,
            status="ACTIVE",
            effective_from__lte=today,
        ).filter(Q(effective_to=None) | Q(effective_to__gt=today)):
            assignments.setdefault(row.person_id, []).append(row)
        context = dict(
            departments=departments,
            positions=positions,
            people={
                p.pk: p
                for p in Person.objects.annotate(
                    access_ended=Q(pk__in=access_ended_person_ids(now)),
                    resignation_pending=Q(pk__in=resignation_pending_person_ids(now)),
                )
            },
            assignments=assignments,
            links={
                link.person_id: link
                for link in UserPersonLink.objects.select_related("user").filter(
                    user__is_integration_principal=False,
                    user__integration_authorities__isnull=True,
                )
            },
            grants={
                g.user_id: g
                for g in LoginGrant.objects.annotate(
                    access_ended=Q(user_id__in=access_ended_user_ids(now))
                )
            },
            identities={
                (i.user_id, i.tenant_key, i.employee_no)
                for i in FeishuIdentity.objects.filter(
                    is_active=True, app_id=settings.FEISHU_CLIENT_ID
                )
            },
            bindings=list(
                AuthorizationBinding.objects.select_related("role", "role__group").prefetch_related(
                    "role__permissions__content_type",
                    "scopes__permission__content_type",
                    "scopes__departments",
                    "scopes__people",
                )
            ),
            exceptions=list(
                PermissionScope.objects.filter(binding=None)
                .select_related("permission__content_type")
                .prefetch_related("departments", "people")
            ),
        )
        # These facts are projected in existing SQL reads, never one lookup per person.
        context["access_ended"] = {p.pk for p in context["people"].values() if p.access_ended}
        context["resignation_pending"] = {
            p.pk for p in context["people"].values() if p.resignation_pending
        }
        context["access_ended_users"] = {
            link.user_id
            for link in context["links"].values()
            if link.person_id in context["access_ended"]
        } | {g.user_id for g in context["grants"].values() if g.access_ended}
        return context

    target_ids = frozenset({person_id} if person_ids is None else person_ids)
    if not target_ids or target_ids == frozenset({-1}):
        return dict(
            departments=departments,
            positions=positions,
            people={},
            assignments={},
            links={},
            grants={},
            identities=set(),
            bindings=[],
            exceptions=[],
            access_ended=set(),
            resignation_pending=set(),
            access_ended_users=set(),
        )

    person_filter = (
        {"person_id": person_id} if person_ids is None else {"person_id__in": target_ids}
    )
    user_filter = (
        {"user__userpersonlink__person_id": person_id}
        if person_ids is None
        else {"user__userpersonlink__person_id__in": target_ids}
    )
    assignments = {}
    for row in EmploymentAssignment.objects.filter(
        **person_filter,
        is_primary=True,
        status="ACTIVE",
        effective_from__lte=today,
    ).filter(Q(effective_to=None) | Q(effective_to__gt=today)):
        assignments.setdefault(row.person_id, []).append(row)

    access_ended_q = Q(pk__in=access_ended_person_ids(now))
    resigning_q = Q(pk__in=resignation_pending_person_ids(now))
    people = {}
    pending = set(target_ids) | {
        row.manager_id for rows in assignments.values() for row in rows if row.manager_id
    }
    while pending:
        loaded = list(
            Person.objects.filter(pk__in=pending).annotate(
                access_ended=access_ended_q,
                resignation_pending=resigning_q,
            )
        )
        people.update((p.pk, p) for p in loaded)
        pending = {p.manager_id for p in loaded if p.manager_id} - people.keys()

    links = {
        link.person_id: link
        for link in UserPersonLink.objects.select_related("user").filter(
            user__is_integration_principal=False,
            user__integration_authorities__isnull=True,
            **person_filter,
        )
    }
    grants = {
        g.user_id: g
        for g in LoginGrant.objects.filter(**user_filter).annotate(
            access_ended=Q(user_id__in=access_ended_user_ids(now))
        )
    }
    identities = {
        (i.user_id, i.tenant_key, i.employee_no)
        for i in FeishuIdentity.objects.filter(
            is_active=True, app_id=settings.FEISHU_CLIENT_ID, **user_filter
        )
    }
    access_ended_set = {p.pk for p in people.values() if p.access_ended}
    resignation_pending_set = {p.pk for p in people.values() if p.resignation_pending}
    access_ended_users_set = {
        link.user_id for link in links.values() if link.person_id in access_ended_set
    } | {g.user_id for g in grants.values() if g.access_ended}

    def _skip_sources_for(pid):
        person = people.get(pid)
        if person is None:
            return True
        link = links.get(pid)
        return bool(
            person.pk not in access_ended_set
            and employee_valid(person, resigning=resignation_pending_set)
            and link
            and link.user.is_active
            and link.user.is_superuser
            and link.user_id not in access_ended_users_set
        )

    if not include_diagnostic_sources and all(_skip_sources_for(pid) for pid in target_ids):
        bindings, exceptions = [], []
    else:
        target_people = [people[pid] for pid in target_ids if pid in people]
        dept_exact_ids = {
            row.organization_id
            for pid in target_ids
            for row in assignments.get(pid, [])
            if row.organization_id is not None
        } | {p.organization_id for p in target_people if p.organization_id is not None}
        pos_ids = {
            row.position_id
            for pid in target_ids
            for row in assignments.get(pid, [])
            if row.position_id is not None
        } | {p.position_id for p in target_people if p.position_id is not None}
        dept_context = {"departments": departments}
        dept_ancestor_ids = set()
        for dept_id in dept_exact_ids:
            dept_ancestor_ids.update(ancestors(dept_id, dept_context))

        binding_q = Q(target_type="person", person_id__in=target_ids)
        if target_people:
            pos_q = Q(position_id__isnull=True)
            if pos_ids:
                pos_q |= Q(position_id__in=pos_ids)
            dept_q = Q(department_id__isnull=True)
            if dept_exact_ids:
                dept_q |= Q(department_id__in=dept_exact_ids)
            if dept_ancestor_ids:
                dept_q |= Q(include_descendants=True, department_id__in=dept_ancestor_ids)
            binding_q |= ~Q(target_type="person") & pos_q & dept_q

        if include_diagnostic_sources:
            scope_qs = (
                PermissionScope.objects.select_related("permission__content_type")
                .prefetch_related("departments", "people")
                .order_by("pk")
            )
            binding_qs = AuthorizationBinding.objects.filter(binding_q)
            exception_qs = PermissionScope.objects.filter(binding=None, **person_filter)
        else:
            active_window = (
                Q(is_active=True)
                & (Q(valid_from__isnull=True) | Q(valid_from__lte=now))
                & (Q(valid_until__isnull=True) | Q(valid_until__gt=now))
            )
            scope_qs = (
                PermissionScope.objects.filter(active_window)
                .select_related("permission__content_type")
                .prefetch_related("departments", "people")
                .order_by("pk")
            )
            binding_qs = AuthorizationBinding.objects.filter(
                binding_q, active_window, role__is_active=True
            )
            exception_qs = PermissionScope.objects.filter(binding=None, **person_filter).filter(
                active_window
            )

        bindings = list(
            binding_qs.select_related("role", "role__group").prefetch_related(
                "role__permissions__content_type",
                Prefetch("scopes", queryset=scope_qs),
            )
        )
        exceptions = list(
            exception_qs.select_related("permission__content_type").prefetch_related(
                "departments", "people"
            )
        )
        scope_person_ids = {
            p.pk
            for scope in [*(s for b in bindings for s in b.scopes.all()), *exceptions]
            for p in scope.people.all()
        } - people.keys()
        if scope_person_ids:
            for p in Person.objects.filter(pk__in=scope_person_ids).annotate(
                access_ended=access_ended_q,
                resignation_pending=resigning_q,
            ):
                people[p.pk] = p
                if p.access_ended:
                    access_ended_set.add(p.pk)
                if p.resignation_pending:
                    resignation_pending_set.add(p.pk)

    return dict(
        departments=departments,
        positions=positions,
        people=people,
        assignments=assignments,
        links=links,
        grants=grants,
        identities=identities,
        bindings=bindings,
        exceptions=exceptions,
        access_ended=access_ended_set,
        resignation_pending=resignation_pending_set,
        access_ended_users=access_ended_users_set,
    )


def legacy_permissions_by_user(user_ids):
    """Read current direct/group grants in bulk without Django's User caches."""
    user_ids = set(user_ids)
    result = {user_id: set() for user_id in user_ids}
    for relation in ("user", "group__user"):
        for user_id, app, name in Permission.objects.filter(
            **{f"{relation}__pk__in": user_ids}
        ).values_list(f"{relation}__pk", "content_type__app_label", "codename"):
            result[user_id].add(f"{app}.{name}")
    return result


def batch_evaluation_context(now):
    """Fresh context for one all-person projection, including mode and legacy grants."""
    from .business_authorization import business_permissions_enabled

    context = evaluation_context(now)
    context["granular"] = business_permissions_enabled()
    context["legacy_permissions"] = legacy_permissions_by_user(
        link.user_id for link in context["links"].values()
    )
    return context


def targeted_batch_evaluation_context(now, person_ids):
    """Targeted equivalent of batch_evaluation_context for a bounded person subset."""
    from .business_authorization import business_permissions_enabled

    context = evaluation_context(now, person_ids=person_ids)
    context["granular"] = business_permissions_enabled()
    user_ids = {link.user_id for link in context["links"].values()}
    context["legacy_permissions"] = legacy_permissions_by_user(user_ids) if user_ids else {}
    return context


def _descendant_department_ids(root_ids, departments):
    children = {}
    for dep in departments.values():
        if dep.status == "ACTIVE" and dep.parent_id is not None:
            children.setdefault(dep.parent_id, []).append(dep.pk)
    result = set()
    stack = [rid for rid in root_ids if rid in departments and departments[rid].status == "ACTIVE"]
    while stack:
        current = stack.pop()
        if current in result:
            continue
        result.add(current)
        stack.extend(children.get(current, ()))
    return result


def binding_candidate_person_ids(specs, now):
    """Return a sound superset of person IDs matching the given binding target specs."""
    if not specs:
        return set()
    person_ids = set()
    non_person_specs = []
    for target_type, person_id, department_id, position_id, include_descendants in specs:
        if target_type == "person":
            if person_id:
                person_ids.add(person_id)
        else:
            non_person_specs.append((department_id, position_id, include_descendants))
    if not non_person_specs:
        return person_ids
    departments = None
    query = Q(pk__in=[])
    for department_id, position_id, include_descendants in non_person_specs:
        branch = Q()
        if position_id is not None:
            branch &= Q(position_id=position_id)
        if department_id is not None:
            if include_descendants:
                if departments is None:
                    departments = {d.pk: d for d in Organization.objects.all()}
                dept_ids = _descendant_department_ids({department_id}, departments)
                if not dept_ids:
                    continue
                branch &= Q(organization_id__in=dept_ids)
            else:
                branch &= Q(organization_id=department_id)
        query |= branch
    today = timezone.localdate(now)
    person_ids.update(
        EmploymentAssignment.objects.filter(
            is_primary=True,
            status="ACTIVE",
            effective_from__lte=today,
        )
        .filter(Q(effective_to=None) | Q(effective_to__gt=today))
        .filter(query)
        .values_list("person_id", flat=True)
        .distinct()
    )
    return person_ids


def _candidate_person_ids(data, now):
    if data["kind"] == "role":
        if not data["id"]:
            return set()
        specs = list(
            AuthorizationBinding.objects.filter(role_id=data["id"]).values_list(
                "target_type", "person_id", "department_id", "position_id", "include_descendants"
            )
        )
        return binding_candidate_person_ids(specs, now)
    if data["kind"] == "binding":
        if data["person_ids"]:
            specs = [("person", pid, None, None, False) for pid in data["person_ids"]]
        else:
            specs = [
                (
                    data["target_type"],
                    data["person_id"],
                    data["department_id"],
                    data["position_id"],
                    data["include_descendants"],
                )
            ]
        if data["id"]:
            specs.extend(
                AuthorizationBinding.objects.filter(pk=data["id"]).values_list(
                    "target_type",
                    "person_id",
                    "department_id",
                    "position_id",
                    "include_descendants",
                )
            )
        return binding_candidate_person_ids(specs, now)
    candidate_ids = {data["person_id"]} if data["person_id"] else set()
    if data["id"]:
        candidate_ids.update(
            PermissionScope.objects.filter(pk=data["id"], binding=None).values_list(
                "person_id", flat=True
            )
        )
    return {pid for pid in candidate_ids if pid}


def ancestors(department_id, context):
    result = []
    while department_id:
        if department_id in result:
            return []
        dep = context["departments"].get(department_id)
        if not dep or dep.status != "ACTIVE":
            return []
        result.append(dep.pk)
        department_id = dep.parent_id
    return result


def current_assignment(person, context):
    from .company_qualification import qualify

    # Existing rights: a LEAVING person keeps them until the verified access cutoff.
    return qualify(person, context, allow_leaving=True)[1]


def active(row, now):
    return (
        row.is_active
        and (not row.valid_from or row.valid_from <= now)
        and (not row.valid_until or now < row.valid_until)
    )


def matches(binding, person, assignment, context):
    if binding.target_type == "person":
        return binding.person_id == person.pk
    if not assignment:
        return False
    if binding.position_id and binding.position_id != assignment.position_id:
        return False
    if binding.department_id:
        return assignment.organization_id == binding.department_id or (
            binding.include_descendants
            and binding.department_id in ancestors(assignment.organization_id, context)
        )
    return True


def explanation(person, now, context=None):
    from .business_authorization import business_explanation, business_permissions_enabled
    from .company_qualification import employee_valid

    context = context or evaluation_context(now, person_id=person.pk)
    granular = context["granular"] if "granular" in context else business_permissions_enabled()
    link = context["links"].get(person.pk)
    grant = context["grants"].get(link.user_id) if link else None
    access_ended = person.pk in context["access_ended"] or bool(
        link and link.user_id in context["access_ended_users"]
    )
    person_ok = employee_valid(person, resigning=context.get("resignation_pending", frozenset()))
    ready = bool(
        not access_ended
        and person_ok
        and link
        and link.user.is_active
        and grant
        and grant.is_active
        and grant.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
        and grant.employee_no == person.employee_no
        and (link.user_id, grant.tenant_key, person.employee_no) in context["identities"]
    )
    eligible = not access_ended and person_ok and (not link or link.user.is_active)
    assignment = current_assignment(person, context) if eligible else None
    if not access_ended and person_ok and link and link.user.is_active and link.user.is_superuser:
        operations = {
            key: dict(
                permission_code=key,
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
            for key in CATALOG
        }
    else:
        operations = {}
        scopes = []
        if eligible:
            for binding in context["bindings"]:
                if (
                    binding.role.is_active
                    and active(binding, now)
                    and matches(binding, person, assignment, context)
                ):
                    allowed = {p.pk for p in binding.role.permissions.all()}
                    scopes.extend(
                        (
                            s,
                            f"{binding.target_type} → {binding.role.group.name}",
                            binding.valid_until,
                        )
                        for s in binding.scopes.all()
                        if s.permission_id in allowed and active(s, now)
                    )
        # Ineligibility removes grants, never explicit restrictions on legacy grants.
        scopes.extend(
            (s, "人员明确禁止" if s.effect == "deny" else "人员额外授予", s.valid_until)
            for s in context["exceptions"]
            if s.person_id == person.pk and active(s, now) and (eligible or s.effect == "deny")
        )
        for scope, source, until in scopes:
            key = code(scope.permission)
            item = operations.setdefault(key, dict(permission_code=key, allows=[], denies=[]))
            data = scope_data(scope)
            data.pop("permission_code")
            data["person_names"] = {p.pk: p.name for p in scope.people.all()}
            data.update(source=source, valid_until=until)
            item["denies" if scope.effect == "deny" else "allows"].append(data)
        if eligible and link and link.user.is_active:
            legacy = (
                set(context["legacy_permissions"].get(link.user_id, ()))
                if "legacy_permissions" in context
                else {
                    code(p)
                    for p in Permission.objects.filter(
                        Q(user=link.user) | Q(group__user=link.user)
                    ).select_related("content_type")
                }
            )
            if "annotation.manage_all_projects" in legacy:
                legacy.update(["annotation.view_project", "annotation.change_project"])
            for key in legacy.intersection(LEGACY_CATALOG):
                item = operations.setdefault(key, dict(permission_code=key, allows=[], denies=[]))
                own = (
                    key
                    in {
                        "annotation.view_project",
                        "annotation.change_project",
                        "annotation.view_quotation",
                        "annotation.change_quotation",
                    }
                    and "annotation.manage_all_projects" not in legacy
                )
                item["allows"].append(
                    dict(
                        scope="self" if own else "all",
                        department_ids=[],
                        person_ids=[],
                        source="现有Django授权",
                        valid_until=None,
                    )
                )
    for item in operations.values():
        allows = {s["scope"] for s in item["allows"]}
        denies = {s["scope"] for s in item["denies"]}
        item["effective_scope"] = (
            "none"
            if not allows or "all" in denies
            else ("all_except_self" if "self" in denies else "all")
            if "all" in allows
            else "none"
            if "self" in denies
            else "self"
        )
    if granular:
        # Explain migrated actions using the same sources as the runtime decision.
        # Historical and unconverted permissions keep their separate explanation.
        business = business_explanation(person, now, context)
        operations = {key: item for key, item in operations.items() if key not in BUSINESS_CATALOG}
        operations.update({item["permission_code"]: dict(item) for item in business["operations"]})
        from .application_authorization import APPLICATION_OPERATIONS, application_scope_summary

        for key in APPLICATION_OPERATIONS:
            if key in operations:
                operations[key]["effective_scope"] = application_scope_summary(operations[key])
    return dict(
        person_id=person.pk,
        name=person.name,
        status="inactive" if not eligible else ("ready" if assignment else "assignment_invalid"),
        notice=NOTICE + " 允许范围并集减去禁止范围；禁止优先。",
        login_ready=ready,
        access_ended=access_ended,
        is_superuser=bool(link and link.user.is_superuser),
        operations=list(operations.values()),
    )


def authorization_explain(actor, person_id):
    require(actor)
    return explanation(get_object_or_404(Person, pk=person_id), timezone.now())


def validate_change(data):
    data = validated(AuthorizationChange, data)
    from .pending_permissions import validate_pending_change

    validate_pending_change(data, code=code, scope_data=scope_data)
    validate_expansion(data, validate_scopes)
    from ..permission_catalog import PERMISSION_CATALOG
    from .business_authorization import business_permissions_enabled

    if business_permissions_enabled():
        owner_model = {"binding": AuthorizationBinding, "exception": PermissionScope}.get(
            data["kind"]
        )
        if (
            owner_model
            and data["id"]
            and owner_model.objects.filter(pk=data["id"], is_legacy_source=True).exists()
        ):
            raise HttpError(422, "迁移历史来源只读，请修改新授权")
        selected = (
            data["permission_codes"]
            if data["kind"] == "role"
            else [s["permission_code"] for s in data["scopes"]]
        )
        deprecated = {
            c for c in selected if PERMISSION_CATALOG.get(c) and PERMISSION_CATALOG[c].deprecated
        }
        if data["sync_scopes"] and any(
            PERMISSION_CATALOG.get(s["permission_code"])
            and PERMISSION_CATALOG[s["permission_code"]].deprecated
            for s in data["sync_scopes"]
        ):
            raise HttpError(422, "历史权限只读，不能同步授权")
        if data["kind"] == "role" and data["id"]:
            # Preview/save already hold the structure and authorization revision locks.
            # A live mixed role remains maintainable, but its historical code set is immutable.
            role = get_object_or_404(RoleProfile, pk=data["id"])
            existing = {
                code(p)
                for p in role.permissions.select_related("content_type")
                if PERMISSION_CATALOG.get(code(p)) and PERMISSION_CATALOG[code(p)].deprecated
            }
            if deprecated != existing:
                raise HttpError(422, "历史权限集合只读，不能新增或移除")
        elif deprecated:
            raise HttpError(422, "历史权限只读，不能新增授权")
    if (
        data["valid_from"]
        and timezone.is_naive(data["valid_from"])
        or data["valid_until"]
        and timezone.is_naive(data["valid_until"])
    ):
        raise HttpError(422, "有效期必须包含时区")
    if data["valid_from"] and data["valid_until"] and data["valid_from"] >= data["valid_until"]:
        raise HttpError(422, "失效时间必须晚于生效时间")
    if data["kind"] == "role":
        if not data["name"]:
            raise HttpError(422, "角色名称必填")
        permissions_by_code(data["permission_codes"])
    else:
        if data["kind"] == "exception":
            from ..finance_field_catalog import FINANCE_PERMISSION_CODES

            finance_batch = (
                not data["id"]
                and 1 <= len(data["scopes"]) <= 500
                and all(s["permission_code"] in FINANCE_PERMISSION_CODES for s in data["scopes"])
            )
            if not data["person_id"] or not (len(data["scopes"]) == 1 or finance_batch):
                raise HttpError(422, "人员例外仅新增财务字段时支持最多500项，其他操作必须逐项编辑")
        if data["kind"] == "binding":
            role = get_object_or_404(RoleProfile, pk=data["role_id"])
            allowed = {code(p) for p in role.permissions.select_related("content_type")}
            shape = (
                bool(data["department_id"]),
                bool(data["position_id"]),
                bool(data["person_id"] or data["person_ids"]),
            )
            expected = {
                "department": (True, False, False),
                "position": (False, True, False),
                "department_position": (True, True, False),
                "person": (False, False, True),
            }
            if shape != expected[data["target_type"]]:
                raise HttpError(422, "授权对象组合不合法")
            if data["include_descendants"] and data["target_type"] != "department":
                raise HttpError(422, "仅部门授权可包含下级")
            if any(s["permission_code"] not in allowed for s in data["scopes"]):
                raise HttpError(422, "操作不在角色权限中")
        for field, model in [
            ("department_id", Organization),
            ("position_id", Position),
            ("person_id", Person),
        ]:
            if data[field]:
                obj = get_object_or_404(model, pk=data[field])
                if field == "department_id" and (
                    obj.deleted_at is not None or obj.organization_type == "COMPANY"
                ):
                    raise HttpError(422, "不能选择公司根节点或已删除部门")
                if field == "position_id" and obj.deleted_at is not None:
                    raise HttpError(422, "不能选择已删除职位")
        if data["department_id"] and data["position_id"]:
            from .company_qualification import department_valid

            department = Organization.objects.get(pk=data["department_id"])
            position = Position.objects.get(pk=data["position_id"])
            context = {"departments": {row.pk: row for row in Organization.objects.all()}}
            if (
                not department_valid(department.pk, department.company_id, context)
                or position.company_id != department.company_id
                or position.status != "ACTIVE"
            ):
                raise HttpError(422, "部门和职位必须属于同一启用公司")
        validate_scopes(data["scopes"])
    return data


def validate_scopes(scopes):
    codes = [s["permission_code"] for s in scopes]
    if len(set(codes)) != len(scopes):
        raise HttpError(422, "操作重复")
    permissions_by_code(codes)
    all_dept_ids = set()
    all_person_ids = set()
    for s in scopes:
        if s["scope"] not in CATALOG[s["permission_code"]][1]:
            raise HttpError(422, "当前业务操作不支持该数据范围")
        for ids, expected_scope, bucket in [
            (s["department_ids"], "departments", all_dept_ids),
            (s["person_ids"], "people", all_person_ids),
        ]:
            if bool(ids) != (s["scope"] == expected_scope) or len(set(ids)) != len(ids):
                raise HttpError(422, "范围目标不合法")
            bucket.update(ids)
    if all_dept_ids and Organization.objects.filter(
        pk__in=all_dept_ids, deleted_at__isnull=True
    ).exclude(organization_type="COMPANY").count() != len(all_dept_ids):
        raise HttpError(422, "范围目标不合法")
    if all_person_ids and Person.objects.filter(pk__in=all_person_ids).count() != len(
        all_person_ids
    ):
        raise HttpError(422, "范围目标不合法")


def put_scope(data, **owner):
    targets = {k: data[k] for k in ["department_ids", "person_ids"]}
    scope = PermissionScope.objects.create(
        permission=permission(data["permission_code"]), scope=data["scope"], **owner
    )
    if targets["department_ids"]:
        scope.departments.set(targets["department_ids"])
    if targets["person_ids"]:
        scope.people.set(targets["person_ids"])
    return scope


def put_scopes(specs, *, perm_map=None):
    """Bulk-create PermissionScope rows and their department/person M2M links."""
    if not specs:
        return []
    resolved = (
        perm_map
        if perm_map is not None
        else permissions_by_code(scope_data["permission_code"] for scope_data, _ in specs)
    )
    rows = [
        PermissionScope(
            permission=resolved[scope_item["permission_code"]],
            scope=scope_item["scope"],
            **owner,
        )
        for scope_item, owner in specs
    ]
    created = PermissionScope.objects.bulk_create(rows)
    dept_through = PermissionScope.departments.through
    person_through = PermissionScope.people.through
    dept_links = [
        dept_through(permissionscope_id=scope.pk, organization_id=dept_id)
        for scope, (scope_item, _) in zip(created, specs, strict=True)
        for dept_id in scope_item["department_ids"]
    ]
    person_links = [
        person_through(permissionscope_id=scope.pk, person_id=person_id)
        for scope, (scope_item, _) in zip(created, specs, strict=True)
        for person_id in scope_item["person_ids"]
    ]
    if dept_links:
        dept_through.objects.bulk_create(dept_links)
    if person_links:
        person_through.objects.bulk_create(person_links)
    return created


def mutate(data, *, capture_audit=True):
    kind, object_id = data["kind"], data["id"]
    if data["person_ids"]:
        from .pending_permissions import pending

        active_scopes = [s for s in data["scopes"] if not pending(s["permission_code"])]
        perm_map = permissions_by_code(s["permission_code"] for s in active_scopes)
        bindings = AuthorizationBinding.objects.bulk_create(
            [
                AuthorizationBinding(
                    role_id=data["role_id"],
                    target_type=data["target_type"],
                    department_id=None,
                    position_id=None,
                    person_id=person_id,
                    include_descendants=data["include_descendants"],
                    is_active=data["is_active"],
                    valid_from=data["valid_from"],
                    valid_until=data["valid_until"],
                    reason=data["reason"],
                )
                for person_id in data["person_ids"]
            ]
        )
        put_scopes(
            [
                (scope_item, {"binding": binding})
                for binding in bindings
                for scope_item in active_scopes
            ],
            perm_map=perm_map,
        )
        if not capture_audit:
            return bindings[0].pk, {}, {}
        loaded = {
            b.pk: b
            for b in AuthorizationBinding.objects.filter(
                pk__in=[b.pk for b in bindings]
            ).prefetch_related(Prefetch("scopes", queryset=_scopes_queryset()))
        }
        return (
            bindings[0].pk,
            {},
            {"kind": "batch_binding", "bindings": [binding_data(loaded[b.pk]) for b in bindings]},
        )
    if kind == "role":
        obj = get_object_or_404(_role_queryset(), pk=object_id) if object_id else None
        before = {}
        if capture_audit and obj:
            before = role_data(obj)
            before["bindings"] = [binding_data(b) for b in _role_bindings_queryset(obj)]
        if obj:
            obj.group.name = data["name"]
            obj.group.save(update_fields=["name"])
            obj.version += 1
        else:
            obj = RoleProfile(group=Group.objects.create(name=data["name"]))
        obj.description, obj.is_active = data["description"], data["is_active"]
        obj.save()
        perm_map = permissions_by_code(
            [*data["permission_codes"], *(s["permission_code"] for s in data["sync_scopes"])]
        )
        selected = [perm_map[c] for c in data["permission_codes"]]
        obj.permissions.set(selected)
        PermissionScope.objects.filter(binding__role=obj, is_legacy_source=False).exclude(
            permission__in=selected
        ).delete()
        propagate_role_permissions(
            obj, data, lambda specs: put_scopes(specs, perm_map=perm_map), perm_map=perm_map
        )
        if not capture_audit:
            return obj.pk, {}, {}
        reloaded = _role_queryset().get(pk=obj.pk)
        after = role_data(reloaded)
        after["bindings"] = [binding_data(b) for b in _role_bindings_queryset(reloaded)]
        return obj.pk, before, after
    if kind == "binding":
        obj = (
            get_object_or_404(
                AuthorizationBinding.objects.prefetch_related(
                    Prefetch("scopes", queryset=_scopes_queryset())
                ),
                pk=object_id,
            )
            if object_id
            else AuthorizationBinding()
        )
        before = binding_data(obj) if (capture_audit and obj.pk) else {}
        for field in [
            "role_id",
            "target_type",
            "department_id",
            "position_id",
            "person_id",
            "include_descendants",
            "is_active",
            "valid_from",
            "valid_until",
            "reason",
        ]:
            setattr(obj, field, data[field])
        obj.full_clean()
        obj.save()
        from .pending_permissions import pending

        # Keep unavailable historical rows verbatim, including their own dates,
        # effects and disabled flags. Editing active operations must not revive them.
        preserved = [
            s.pk
            for s in obj.scopes.select_related("permission__content_type")
            if pending(code(s.permission))
        ]
        obj.scopes.exclude(pk__in=preserved).delete()
        active_scopes = [s for s in data["scopes"] if not pending(s["permission_code"])]
        put_scopes([(s, {"binding": obj}) for s in active_scopes])
        if not capture_audit:
            return obj.pk, {}, {}
        reloaded = AuthorizationBinding.objects.prefetch_related(
            Prefetch("scopes", queryset=_scopes_queryset())
        ).get(pk=obj.pk)
        return obj.pk, before, binding_data(reloaded)
    obj = get_object_or_404(_scopes_queryset(), pk=object_id, binding=None) if object_id else None
    before = exception_data(obj) if (capture_audit and obj) else {}
    from .pending_permissions import pending

    if obj and pending(code(obj.permission)):
        obj.reason, obj.is_active = data["reason"], data["is_active"]
        obj.save(update_fields=["reason", "is_active"])
        return obj.pk, before, exception_data(obj) if capture_audit else {}
    if obj:
        obj.delete()
    owner = {
        **{
            k: data[k]
            for k in ["person_id", "effect", "is_active", "valid_from", "valid_until", "reason"]
        },
        **({"id": object_id} if object_id else {}),
    }
    rows = put_scopes([(scope_item, owner) for scope_item in data["scopes"]])
    if not capture_audit:
        return rows[0].pk, {}, {}
    loaded = {row.pk: row for row in _scopes_queryset().filter(pk__in=[r.pk for r in rows])}
    ordered = [loaded[r.pk] for r in rows]
    after = (
        exception_data(ordered[0])
        if len(ordered) == 1
        else {
            "kind": "batch_exception",
            "exceptions": [exception_data(row) for row in ordered],
        }
    )
    return ordered[0].pk, before, after


def time_signature(now):
    values = []
    for model in [AuthorizationBinding, PermissionScope]:
        values.append(
            [
                (
                    pk,
                    is_active
                    and (not valid_from or valid_from <= now)
                    and (not valid_until or now < valid_until),
                )
                for pk, is_active, valid_from, valid_until in model.objects.order_by(
                    "pk"
                ).values_list("pk", "is_active", "valid_from", "valid_until")
            ]
        )
    return [str(timezone.localdate(now)), values]


def _preview_summary(changes):
    return {
        "affected_count": len(changes),
        "affected_people": [
            {"person_id": item["person_id"], "name": item["name"]} for item in changes[:30]
        ],
        "truncated": len(changes) > 30,
    }


def _normalize_batch_change(data):
    batch = validated(AuthorizationBatchChange, data)
    top_reason = batch["reason"]
    items = []
    seen_targets = set()
    for raw_item in batch["items"]:
        item_payload = dict(raw_item)
        if not item_payload.get("reason"):
            item_payload["reason"] = top_reason
        normalized = validated(AuthorizationChange, item_payload)
        if normalized["id"] is not None:
            target_key = (normalized["kind"], normalized["id"])
            if target_key in seen_targets:
                raise HttpError(422, "批量变更中包含重复的目标对象")
            seen_targets.add(target_key)
        items.append(normalized)
    return {"reason": top_reason, "items": items}


def verify_authorization_preview_token(actor, data, *, lock=False):
    require(actor, write=True)
    raw = dict(data)
    token = raw.pop("preview_token", "")
    try:
        payload = signing.loads(token, salt="iam.authorization", max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if lock:
        lock_structure_mutation()
        require(User.objects.get(pk=actor.pk), write=True)
    rev = revision()
    if lock:
        rev = AuthorizationRevision.objects.select_for_update().get(pk=rev.pk)
    normalized = validate_change(raw)
    now = timezone.now()
    if (
        payload["actor"] != actor.pk
        or payload["revision"] != rev.version
        or payload["snapshot"] != fingerprint()
        or payload["data"] != encode(normalized)
        or payload["times"] != encode(time_signature(now))
        or payload["candidate_active"] != candidate_active(normalized, now)
    ):
        raise HttpError(409, "配置、组织任职或有效期已变化，请重新预览")
    return rev, normalized, payload


def verify_authorization_batch_preview_token(actor, data, *, lock=False):
    require(actor, write=True)
    raw = dict(data)
    token = raw.pop("preview_token", "")
    try:
        payload = signing.loads(token, salt="iam.authorization.batch", max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if lock:
        lock_structure_mutation()
        require(User.objects.get(pk=actor.pk), write=True)
    rev = revision()
    if lock:
        rev = AuthorizationRevision.objects.select_for_update().get(pk=rev.pk)
    normalized = _normalize_batch_change(raw)
    now = timezone.now()
    if (
        payload["actor"] != actor.pk
        or payload["revision"] != rev.version
        or payload["snapshot"] != fingerprint()
        or payload["data"] != encode(normalized)
        or payload["times"] != encode(time_signature(now))
        or payload["candidates_active"]
        != [candidate_active(item, now) for item in normalized["items"]]
    ):
        raise HttpError(409, "配置、组织任职或有效期已变化，请重新预览")
    return rev, normalized, payload


@transaction.atomic
def authorization_preview(actor, data):
    require(actor, write=True)
    lock_structure_mutation()
    require(User.objects.get(pk=actor.pk), write=True)
    rev = revision()
    rev = AuthorizationRevision.objects.select_for_update().get(pk=rev.pk)
    data = validate_change(data)
    now = timezone.now()
    candidate_ids = _candidate_person_ids(data, now)
    if candidate_ids:
        context = targeted_batch_evaluation_context(now, candidate_ids)
        people = [
            context["people"][pid] for pid in sorted(candidate_ids) if pid in context["people"]
        ]
        before = {p.pk: explanation(p, now, context)["operations"] for p in people}
    else:
        people = []
        before = {}
    snapshot, times = fingerprint(), time_signature(now)
    try:
        with transaction.atomic():
            mutate(data, capture_audit=False)
            if people:
                context = targeted_batch_evaluation_context(now, {p.pk for p in people})
                changes = [
                    dict(
                        person_id=p.pk,
                        name=p.name,
                        before=before[p.pk],
                        after=explanation(p, now, context)["operations"],
                    )
                    for p in people
                ]
                changes = [c for c in changes if c["before"] != c["after"]]
            else:
                changes = []
            transaction.set_rollback(True)
    except (IntegrityError, ValidationError):
        raise HttpError(422, "配置不合法或名称冲突") from None
    token = signing.dumps(
        dict(
            actor=actor.pk,
            revision=rev.version,
            snapshot=snapshot,
            times=times,
            candidate_active=candidate_active(data, now),
            data=encode(data),
            summary=_preview_summary(changes),
        ),
        salt="iam.authorization",
    )
    return dict(
        preview_token=token,
        revision=rev.version,
        affected_count=len(changes),
        changes=changes,
        notice=NOTICE,
    )


@transaction.atomic
def authorization_save(actor, data):
    rev, data, _ = verify_authorization_preview_token(actor, data, lock=True)
    try:
        object_id, before, after = mutate(data)
    except (IntegrityError, ValidationError):
        raise HttpError(422, "配置不合法或名称冲突") from None
    rev.version += 1
    rev.save(update_fields=["version"])
    record_business_operation(
        actor=actor,
        action="authorization.changed",
        object_type="authorization",
        object_id=object_id,
        before={"configuration": before},
        after={"configuration": after},
        reason=data["reason"],
    )
    return dict(id=object_id, revision=rev.version)


@transaction.atomic
def authorization_batch_preview(actor, data):
    require(actor, write=True)
    lock_structure_mutation()
    require(User.objects.get(pk=actor.pk), write=True)
    rev = revision()
    rev = AuthorizationRevision.objects.select_for_update().get(pk=rev.pk)
    normalized = _normalize_batch_change(data)
    now = timezone.now()
    candidate_ids = set()
    for item in normalized["items"]:
        candidate_ids.update(_candidate_person_ids(item, now))
    if candidate_ids:
        context = targeted_batch_evaluation_context(now, candidate_ids)
        people = [
            context["people"][pid] for pid in sorted(candidate_ids) if pid in context["people"]
        ]
        before = {p.pk: explanation(p, now, context)["operations"] for p in people}
    else:
        people = []
        before = {}
    snapshot, times = fingerprint(), time_signature(now)
    try:
        with transaction.atomic():
            for item in normalized["items"]:
                validated_item = validate_change(item)
                mutate(validated_item, capture_audit=False)
            if people:
                context = targeted_batch_evaluation_context(now, {p.pk for p in people})
                changes = [
                    dict(
                        person_id=p.pk,
                        name=p.name,
                        before=before[p.pk],
                        after=explanation(p, now, context)["operations"],
                    )
                    for p in people
                ]
                changes = [c for c in changes if c["before"] != c["after"]]
            else:
                changes = []
            transaction.set_rollback(True)
    except (IntegrityError, ValidationError):
        raise HttpError(422, "配置不合法或名称冲突") from None
    token = signing.dumps(
        dict(
            actor=actor.pk,
            revision=rev.version,
            snapshot=snapshot,
            times=times,
            candidates_active=[candidate_active(item, now) for item in normalized["items"]],
            data=encode(normalized),
            summary=_preview_summary(changes),
        ),
        salt="iam.authorization.batch",
    )
    return dict(
        preview_token=token,
        revision=rev.version,
        affected_count=len(changes),
        changes=changes,
        notice=NOTICE,
    )


@transaction.atomic
def authorization_batch_save(actor, data):
    rev, normalized, _ = verify_authorization_batch_preview_token(actor, data, lock=True)
    saved_items = []
    audit_records = []
    try:
        for item in normalized["items"]:
            validated_item = validate_change(item)
            object_id, before, after = mutate(validated_item)
            saved_items.append({"kind": validated_item["kind"], "id": object_id})
            audit_records.append((object_id, before, after, validated_item["reason"]))
    except (IntegrityError, ValidationError):
        raise HttpError(422, "配置不合法或名称冲突") from None
    rev.version += 1
    rev.save(update_fields=["version"])
    for object_id, before, after, item_reason in audit_records:
        record_business_operation(
            actor=actor,
            action="authorization.changed",
            object_type="authorization",
            object_id=object_id,
            before={"configuration": before},
            after={"configuration": after},
            reason=item_reason,
        )
    return dict(revision=rev.version, applied_count=len(saved_items), items=saved_items)


def authorization_people_options(actor, search="", offset=0, limit=50):
    from django.db.models import Q

    require(actor)
    people = [
        dict(
            id=p.pk,
            name=p.name,
            status=p.status,
            employee_no=p.employee_no,
            department_id=p.organization_id,
        )
        for p in Person.objects.filter(
            Q(name__icontains=search) | Q(employee_no__icontains=search)
        ).order_by("pk")[offset : offset + min(limit, 100)]
    ]
    _attach_people_avatars(actor, people)
    return people


def candidate_active(data, now):
    return (
        data["is_active"]
        and (not data["valid_from"] or data["valid_from"] <= now)
        and (not data["valid_until"] or now < data["valid_until"])
    )


def authorization_legacy(actor, search="", offset=0, limit=50):
    require(actor)
    query = User.objects.filter(
        Q(username__icontains=search)
        | Q(logingrant__display_name__icontains=search)
        | Q(logingrant__employee_no__icontains=search)
        | Q(userpersonlink__person__name__icontains=search)
    ).order_by("pk")
    rows = list(query[offset : offset + min(limit, 100)])
    return dict(
        count=query.count(),
        items=legacy_data(rows),
    )


_SYSTEM_EVENT_LABELS = {
    "authorization.permissions_converted": "全站权限模式转换",
    "authorization.permissions_refined": "全站权限细化",
    "authorization.finance_fields_converted": "财务字段权限转换",
    "authorization.pmo_initialized": "PMO 权限初始化",
    "authorization.pmo_policy_configured": "PMO 审核人策略",
    "authorization.quotation_bypass_converted": "免审报价权限转换",
    "authorization.quotation_permission_transition": "报价权限策略切换",
    "authorization.diagnosed": "权限诊断",
}


def _parse_dict_like(value):
    if isinstance(value, dict):
        return value, True
    if not isinstance(value, str):
        return None, False
    text = value.strip()
    if not (text.startswith("{") and text.endswith("}")) or len(text) > 8192:
        return None, False
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        try:
            parsed = ast.literal_eval(text)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            return None, False
    return (parsed, True) if isinstance(parsed, dict) else (None, False)


def _clean_text(value):
    return value.strip() if isinstance(value, str) else ""


def _format_target_dict(mapping, target_type=None):
    person_name = _clean_text(mapping.get("person_name"))
    employee_no = _clean_text(mapping.get("employee_no"))
    department_name = _clean_text(mapping.get("department_name"))
    position_name = _clean_text(mapping.get("position_name"))
    fallback_name = _clean_text(mapping.get("name"))

    def _person_text():
        if person_name and employee_no:
            return f"{person_name}（{employee_no}）"
        return person_name or employee_no

    if target_type == "person":
        return _person_text()
    if target_type == "department":
        return f"部门：{department_name}" if department_name else ""
    if target_type == "position":
        return f"职位：{position_name}" if position_name else ""
    if target_type == "department_position":
        return " / ".join(part for part in (department_name, position_name) if part)

    if person_name or employee_no:
        return _person_text()
    if department_name and position_name:
        return f"{department_name} / {position_name}"
    if department_name:
        return f"部门：{department_name}"
    if position_name:
        return f"职位：{position_name}"
    return fallback_name


def _format_target_value(raw_target, target_type=None):
    mapping, is_mapping = _parse_dict_like(raw_target)
    if is_mapping:
        formatted = _format_target_dict(mapping, target_type)
        if formatted:
            return formatted
        if isinstance(raw_target, str) and any(val not in (None, "") for val in mapping.values()):
            return raw_target.strip()
        return ""
    if isinstance(raw_target, str):
        return raw_target.strip()
    return ""


def _format_role_value(raw_role):
    mapping, is_mapping = _parse_dict_like(raw_role)
    if is_mapping:
        name = _clean_text(mapping.get("name"))
        if name:
            return name
        if isinstance(raw_role, str) and any(val not in (None, "") for val in mapping.values()):
            return raw_role.strip()
        return ""
    if isinstance(raw_role, str):
        return raw_role.strip()
    return ""


def attach_event_object_labels(rows, person_names=None):
    if not rows:
        return rows
    person_ids, role_ids, dept_ids, pos_ids = set(), set(), set(), set()

    def _collect(config):
        if not isinstance(config, dict):
            return
        for key, bucket in (
            ("person_id", person_ids),
            ("role_id", role_ids),
            ("department_id", dept_ids),
            ("position_id", pos_ids),
        ):
            val = config.get(key)
            if isinstance(val, int) and val > 0:
                bucket.add(val)
        for item in config.get("bindings", []) or []:
            _collect(item)
        for item in config.get("exceptions", []) or []:
            _collect(item)

    for row in rows:
        for side in (row.after, row.before):
            if isinstance(side, dict):
                _collect(side.get("configuration"))

    names = dict(person_names or {})
    missing_people = person_ids - set(names)
    if missing_people:
        names.update(person_display_names(missing_people))
    role_names = (
        dict(RoleProfile.objects.filter(pk__in=role_ids).values_list("pk", "group__name"))
        if role_ids
        else {}
    )
    dept_names = (
        dict(Organization.objects.filter(pk__in=dept_ids).values_list("pk", "organization_name"))
        if dept_ids
        else {}
    )
    pos_names = (
        dict(Position.objects.filter(pk__in=pos_ids).values_list("pk", "position_name"))
        if pos_ids
        else {}
    )

    def _describe_single(config):
        if not isinstance(config, dict) or not config or config.get("archived"):
            return ""
        kind = config.get("kind")
        if not kind and ("permission_codes" in config or config.get("name")):
            name = _clean_text(config.get("name"))
            return f"角色：{name}" if name else ""
        if kind == "role":
            name = _clean_text(config.get("name"))
            return f"角色：{name}" if name else ""
        if kind == "batch_binding":
            items = config.get("bindings") or []
            labels = [lbl for lbl in (_describe_single(item) for item in items[:2]) if lbl]
            if not items:
                return "批量授权"
            if len(items) == 1 and labels:
                return labels[0]
            if labels:
                return f"批量授权（{len(items)} 条）：{'；'.join(labels)}"
            return f"批量授权（{len(items)} 条）"
        if kind == "batch_exception":
            items = config.get("exceptions") or []
            if len(items) == 1:
                return _describe_single(items[0])
            return f"批量人员例外（{len(items)} 条）"
        if kind == "exception":
            person = _format_target_value(config.get("target"), "person") or names.get(
                config.get("person_id"), ""
            )
            effect = "明确禁止" if config.get("effect") == "deny" else "额外授予"
            if not person:
                return f"人员例外（{effect}）"
            return f"{person} · {effect}" if "（" in person else f"{person}（{effect}）"
        if kind == "binding" or config.get("target_type"):
            target_type = config.get("target_type")
            target = _format_target_value(config.get("target"), target_type)
            if not target:
                if target_type == "person":
                    target = names.get(config.get("person_id"), "")
                elif target_type == "department":
                    dept = dept_names.get(config.get("department_id"), "")
                    target = f"部门：{dept}" if dept else ""
                elif target_type == "position":
                    pos = pos_names.get(config.get("position_id"), "")
                    target = f"职位：{pos}" if pos else ""
                elif target_type == "department_position":
                    dept = dept_names.get(config.get("department_id"), "")
                    pos = pos_names.get(config.get("position_id"), "")
                    target = " / ".join(p for p in (dept, pos) if p)
            role = _format_role_value(config.get("role")) or role_names.get(
                config.get("role_id"), ""
            )
            if target and role:
                return f"{target} → {role}"
            return target or role
        return ""

    for row in rows:
        after_cfg = row.after.get("configuration") if isinstance(row.after, dict) else None
        before_cfg = row.before.get("configuration") if isinstance(row.before, dict) else None
        label = (
            _describe_single(after_cfg)
            or _describe_single(before_cfg)
            or _SYSTEM_EVENT_LABELS.get(row.action, "")
        )
        row.object_label = label or f"权限配置 #{row.object_id}"
    return rows


def authorization_events(actor, search="", offset=0, limit=50, *, role_id=None):
    require(actor)
    query = BusinessOperation.objects.filter(object_type="authorization")
    if role_id is not None:
        query = query.filter(
            Q(before__configuration__role_id=role_id)
            | Q(after__configuration__role_id=role_id)
            | (
                Q(before__configuration__has_key="permission_codes")
                & Q(before__configuration__id=role_id)
            )
            | (
                Q(after__configuration__has_key="permission_codes")
                & Q(after__configuration__id=role_id)
            )
            | Q(after__configuration__bindings__contains=[{"role_id": role_id}])
        )
    if search:
        query = query.filter(
            Q(reason__icontains=search)
            | Q(action__icontains=search)
            | Q(actor__username__icontains=search)
            | Q(actor__logingrant__display_name__icontains=search)
            | Q(actor__userpersonlink__person__name__icontains=search)
        )
    query = query.order_by("-id")
    rows = attach_user_names(query[offset : offset + min(limit, 100)])
    referenced = set()
    for row in rows:
        for values in (row.before, row.after):
            configuration = values.get("configuration", {})
            referenced.update(referenced_people(configuration))
    names = person_display_names(referenced)
    for row in rows:
        row.person_names = names
    attach_event_object_labels(rows, names)
    return dict(count=query.count(), items=rows)
