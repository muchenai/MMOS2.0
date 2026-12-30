"""Uncached project authorization: union of grants, then explicit person denies."""

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import (
    AuthorizationBinding,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
    UserPersonLink,
)
from ..read_scope import memoized_shared_read
from .authorization import (
    active,
    current_assignment,
    evaluation_context,
    explanation,
    legacy_permissions_by_user,
    matches,
)

LEGACY_PMO_PERMISSIONS = (
    "annotation.view_project",
    "annotation.change_project",
    "annotation.manage_all_projects",
    "annotation.manage_customers",
    "annotation.direct_create_project",
)
PROJECT_PERMISSIONS = LEGACY_PMO_PERMISSIONS + (
    "annotation.manage_billing_applications",
    "annotation.reconcile_customer_companies",
    "annotation.change_project_company",
    "annotation.view_project_incentive_plans",
    "annotation.view_project_incentive_sensitive_attachments",
    "annotation.link_project_incentive_plans",
    "integration.manage_project_incentive_sync",
    "integration.retry_project_incentive_sync",
    "annotation.view_customer_contacts",
    "annotation.manage_customer_contacts",
    "annotation.view_customer_visits",
    "annotation.manage_customer_visits",
    "annotation.manage_project_customers",
    "annotation.manage_external_people",
    "annotation.configure_output_person_types",
    "annotation.view_project_signing",
    "annotation.manage_project_signing",
    "annotation.view_operating_reports",
    "annotation.submit_operating_reports",
    "annotation.comment_operating_reports",
    "annotation.view_operating_finance",
    "annotation.manage_operating_sources",
    "annotation.view_cash_journal",
    "annotation.manage_cash_journal",
    "approval.configure_project_approval",
    "approval.reassign_project_approval",
    "annotation.bypass_quotation_review",
    "annotation.view_settlement",
    "annotation.manage_settlement",
    "annotation.record_receipt",
    "annotation.view_quotation",
    "annotation.change_quotation",
    "annotation.review_quotation",
    "annotation.request_quotation_amendment",
    "annotation.review_quotation_amendment",
    "annotation.apply_quotation_amendment",
    "annotation.adjust_quotation_history",
    "annotation.resolve_quotation_adjustment",
)


@memoized_shared_read
def runtime_context(actor, *, now=None):
    """Read-only: the result is shared across one read scope, never mutate it."""
    from .business_authorization import interactive_user
    from .lifecycle_access import access_ended_user_ids, linked_person_blocked_user_ids

    if not actor:
        user = None
    elif now is None:
        # Same filter as the explicit-time branch, shared with business summaries.
        user = interactive_user(actor)
    else:
        user = (
            User.objects.filter(
                pk=actor.pk,
                is_active=True,
                is_integration_principal=False,
                integration_authorities__isnull=True,
            )
            .exclude(pk__in=access_ended_user_ids(now))
            .exclude(pk__in=linked_person_blocked_user_ids(now))
            .first()
        )
    now = now or timezone.now()
    link = UserPersonLink.objects.filter(user=user).first() if user else None
    context = evaluation_context(now, person_id=link.person_id if link else -1)
    if user and user.pk in context["access_ended_users"]:
        user = None
    # 本次即时上下文已批量读取人员/主管，复用同一读取，不额外查询当前人员。
    person = context["people"].get(link.person_id) if link else None
    info = explanation(person, now, context) if person else None
    assignment = current_assignment(person, context) if person else None
    return user, person, assignment, info, context, now


def project_permission_scope(actor, permission_code, *, now=None):
    from .business_authorization import business_permission_scope, business_permissions_enabled

    if business_permissions_enabled():
        return business_permission_scope(actor, permission_code)
    if permission_code not in PROJECT_PERMISSIONS:
        return "none"
    user, person, assignment, info, context, now = runtime_context(actor, now=now)
    return permission_scope_from_context(
        user, person, info, legacy_permissions(user), permission_code
    )


def legacy_permissions(user):
    if not user or user.is_superuser:
        return set()
    return {
        f"{app}.{name}"
        for app, name in Permission.objects.filter(Q(user=user) | Q(group__user=user)).values_list(
            "content_type__app_label", "codename"
        )
    }


def permission_scope_from_context(user, person, info, legacy, permission_code):
    if not user or info and info.get("access_ended"):
        return "none"
    if user.is_superuser:
        return "all"
    if person and (person.status != "ACTIVE" or person.person_type != "INTERNAL"):
        return "none"
    allows, denies = set(), set()
    if permission_code in legacy:
        allows.add(
            "self"
            if permission_code
            in (
                *PROJECT_PERMISSIONS[:2],
                "annotation.view_project_incentive_plans",
                "annotation.view_project_incentive_sensitive_attachments",
                "annotation.view_quotation",
                "annotation.change_quotation",
                "annotation.request_quotation_amendment",
                "annotation.adjust_quotation_history",
                "annotation.view_operating_reports",
                "annotation.submit_operating_reports",
            )
            else "all"
        )
    if permission_code in PROJECT_PERMISSIONS[:2] and "annotation.manage_all_projects" in legacy:
        allows.add("all")
    if (
        permission_code in {"annotation.view_quotation", "annotation.change_quotation"}
        and permission_code in legacy
        and "annotation.manage_all_projects" in legacy
    ):
        allows.add("all")
    if info:
        for item in info["operations"]:
            if item["permission_code"] == permission_code:
                denies.update(s["scope"] for s in item["denies"])
                if info["login_ready"]:
                    allows.update(s["scope"] for s in item["allows"])
            if (
                item["permission_code"] == "annotation.manage_all_projects"
                and permission_code in PROJECT_PERMISSIONS[:2]
                and info["login_ready"]
                and item["effective_scope"] == "all"
            ):
                allows.add("all")
    if "all" in denies or not allows:
        return "none"
    if "all" in allows:
        return "all_except_self" if "self" in denies else "all"
    return "none" if "self" in denies else "self"


def _routing_subject(user, person, info, context):
    departments = set()
    ancestor_ids = set()
    if person:
        for assignment in context["assignments"].get(person.pk, []):
            node = context["departments"].get(assignment.organization_id)
            if node and node.status == "ACTIVE":
                departments.add(node.pk)
            visited = set()
            while node and node.status == "ACTIVE" and node.pk not in visited:
                visited.add(node.pk)
                ancestor_ids.add(node.pk)
                node = context["departments"].get(node.parent_id)
    return {
        "user_id": user.pk if user else None,
        "person_id": person.pk if person else None,
        "ready": bool(user and info and info["login_ready"]),
        "department_ids": departments,
        "ancestor_ids": ancestor_ids,
    }


def project_authorization_summary(
    actor, *, granular=False, permission_codes=(), check_trial_role=False
):
    """Evaluate one call's project capabilities; never retain a cross-request cache."""
    user, person, assignment, info, context, now = runtime_context(actor)
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    summary = _project_summary(
        user,
        person,
        assignment,
        info,
        context,
        now,
        policy,
        granular=granular,
        permission_codes=permission_codes,
    )
    if check_trial_role:
        # Approval permits a superuser exception. Recording trial results always
        # requires the actual PMO role, including when the user is an admin.
        summary["pmo_member"] = summary["reviewer_eligible"]
        if user and user.is_superuser and summary["reviewer_eligible"]:
            summary["pmo_member"] = reviewer_from_context(
                user,
                person,
                assignment,
                info,
                context,
                now,
                policy,
                granular,
                summary["scopes"],
                allow_superuser=False,
            )
    return summary


def _project_summary(
    user,
    person,
    assignment,
    info,
    context,
    now,
    policy,
    *,
    granular,
    permission_codes=(),
    legacy=None,
):
    audit_scope = "none"
    application_context = {"person_id": person.pk if person else None, "operations": {}}
    if granular:
        from ..permission_catalog import BUSINESS_CATALOG
        from .business_authorization import business_explanation, effective_scope

        business_info = business_explanation(person, now, context) if person else None
        operations = {
            row["permission_code"]: row
            for row in (
                business_info["operations"]
                if business_info and business_info["login_ready"]
                else []
            )
        }
        from .application_authorization import APPLICATION_OPERATIONS

        application_context["operations"] = (
            {code: {"allows": [{"scope": "all"}], "denies": []} for code in APPLICATION_OPERATIONS}
            if user and user.is_superuser
            else operations
        )
        scopes = {
            code: "all"
            if user and user.is_superuser
            else operations.get(code, {}).get("effective_scope", "none")
            for code in (*BUSINESS_CATALOG, *PROJECT_PERMISSIONS)
        }
        audit_rows = [
            row
            for code, row in operations.items()
            if code in {"audit.view_auditevent", "audit.view_all_audit_events"}
        ]
        audit_scope = (
            "all"
            if user and user.is_superuser
            else effective_scope(
                {scope["scope"] for row in audit_rows for scope in row["allows"]},
                {scope["scope"] for row in audit_rows for scope in row["denies"]},
            )
        )
    else:
        legacy = legacy_permissions(user) if legacy is None else legacy
        scopes = {
            code: permission_scope_from_context(user, person, info, legacy, code)
            for code in (*PROJECT_PERMISSIONS, *permission_codes)
        }
    return {
        "scopes": scopes,
        "denied_scopes": {
            row["permission_code"]: [entry["scope"] for entry in row["denies"]]
            for row in ((business_info if granular else info) or {}).get("operations", [])
            if row.get("denies") and user and not user.is_superuser
        },
        "application_context": application_context,
        "routing_subject": _routing_subject(user, person, info, context),
        "audit_scope": audit_scope,
        "reviewer_eligible": reviewer_from_context(
            user, person, assignment, info, context, now, policy, granular, scopes
        ),
        "direct_eligibility": direct_eligibility_from_context(
            user,
            person,
            assignment,
            info,
            policy,
            scopes["annotation.direct_create_project"] != "none",
        ),
    }


def project_authorization_summaries(actors, *, granular=False, permission_codes=()):
    """One fresh authorization graph for a finite set of actors; never cached on users."""
    from .lifecycle_access import access_ended_user_ids, linked_person_blocked_user_ids

    ids = {actor.pk for actor in actors}
    if not ids:
        return {}
    now = timezone.now()
    users = {
        user.pk: user
        for user in User.objects.filter(
            pk__in=ids,
            is_active=True,
            is_integration_principal=False,
            integration_authorities__isnull=True,
        )
        .exclude(pk__in=access_ended_user_ids(now))
        .exclude(pk__in=linked_person_blocked_user_ids(now))
    }
    context = evaluation_context(now)
    context["granular"] = granular
    legacy = legacy_permissions_by_user(ids)
    context["legacy_permissions"] = legacy
    links = {link.user_id: link for link in context["links"].values()}
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    result = {}
    for actor_id in ids:
        user = users.get(actor_id)
        link = links.get(actor_id) if user else None
        person = context["people"].get(link.person_id) if link else None
        info = explanation(person, now, context) if person else None
        assignment = current_assignment(person, context) if person else None
        result[actor_id] = _project_summary(
            user,
            person,
            assignment,
            info,
            context,
            now,
            policy,
            granular=granular,
            permission_codes=permission_codes,
            legacy=legacy.get(actor_id, set()),
        )
    return result


def project_has_permission(actor, permission_code, *, owner_person_id=None):
    scope = project_permission_scope(actor, permission_code)
    if owner_person_id is None:
        return scope != "none"
    from .person_links import active_person_id

    own = active_person_id(actor) == owner_person_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def project_reviewer_eligible(actor):
    from .business_authorization import business_permissions_enabled

    return reviewer_qualified(actor, granular=business_permissions_enabled())


def _unrouted_application_scope(row):
    from .application_authorization import _row_allows

    if not row:
        return "none"
    other = _row_allows(row, own=False, assigned=False)
    own = _row_allows(row, own=True, assigned=False)
    if other and own:
        return "all"
    if own:
        return "self"
    if other:
        return "all_except_self"
    return "none"


def project_reviewer_candidates(*, granular=None):
    """Batch current approval qualification and scopes without per-user SQL."""
    from django.conf import settings

    from .business_authorization import business_explanation, business_permissions_enabled
    from .company_qualification import employee_valid

    granular = business_permissions_enabled() if granular is None else granular
    now = timezone.now()
    users = list(
        User.objects.filter(
            is_active=True, is_integration_principal=False, integration_authorities__isnull=True
        ).order_by("pk")
    )
    context = evaluation_context(now)
    context["granular"] = granular
    legacy = legacy_permissions_by_user(u.pk for u in users) if not granular else {}
    context["legacy_permissions"] = legacy
    people = {person.pk: person for person in Person.objects.all()}
    links = {link.user_id: link for link in context["links"].values()}
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    resigning = context.get("resignation_pending", frozenset())
    candidates = []
    for user in users:
        if user.pk in context["access_ended_users"]:
            continue
        link = links.get(user.pk)
        person = people.get(link.person_id) if link else None
        if person is not None and not employee_valid(person, resigning=resigning):
            continue
        info = (
            (business_explanation if granular else explanation)(person, now, context)
            if person
            else None
        )
        assignment = current_assignment(person, context) if person else None
        scopes = (
            {}
            if granular
            else {
                code: permission_scope_from_context(user, person, info, legacy[user.pk], code)
                for code in ("annotation.manage_all_projects", "annotation.view_project")
            }
        )
        if not reviewer_from_context(
            user, person, assignment, info, context, now, policy, granular, scopes
        ):
            continue
        if not granular:
            candidates.append((user.pk, None, "all", "all"))
            continue
        operations = {
            row["permission_code"]: row
            for row in (info["operations"] if info and info["login_ready"] else [])
        }
        view = (
            "all"
            if user.is_superuser
            else _unrouted_application_scope(operations.get("annotation.view_application"))
        )
        approve = (
            "all"
            if user.is_superuser
            else _unrouted_application_scope(operations.get("annotation.approve_application"))
        )
        if view == "none" or approve == "none":
            continue
        grant = context["grants"].get(user.pk)
        person_id = (
            person.pk
            if employee_valid(person, resigning=resigning)
            and grant
            and grant.is_active
            and grant.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
            and grant.employee_no == person.employee_no
            else None
        )
        candidates.append((user.pk, person_id, view, approve))
    return candidates


def reviewer_qualified(actor, *, granular, now=None):
    """Policy qualification for runtime and transactional conversion simulation."""
    user, person, assignment, info, context, now = runtime_context(actor, now=now)
    if not user:
        return False
    if user.is_superuser:
        return True
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    scopes = (
        {}
        if granular
        else {
            code: permission_scope_from_context(user, person, info, legacy_permissions(user), code)
            for code in ("annotation.manage_all_projects", "annotation.view_project")
        }
    )
    return reviewer_from_context(
        user, person, assignment, info, context, now, policy, granular, scopes
    )


def reviewer_from_context(
    user, person, assignment, info, context, now, policy, granular, scopes, *, allow_superuser=True
):
    if not user or user.pk in context["access_ended_users"]:
        return False
    if allow_superuser and user.is_superuser:
        return True
    if not policy or not info or not info["login_ready"]:
        return False
    # Targeted IAM reads skip all bindings for administrators. For a role-only
    # decision load just the policy bindings, without widening other IAM reads.
    bindings = (
        AuthorizationBinding.objects.filter(role_id=policy.role_id, is_active=True)
        .filter(Q(person_id=person.pk) | Q(person_id__isnull=True))
        .select_related("role")
        if user.is_superuser
        else context["bindings"]
    )
    return bool(
        any(
            binding.role_id == policy.role_id
            and (not granular or not binding.is_legacy_source)
            and binding.role.is_active
            and active(binding, now)
            and matches(binding, person, assignment, context)
            for binding in bindings
        )
        and (
            granular
            or (
                scopes["annotation.manage_all_projects"] != "none"
                and scopes["annotation.view_project"] == "all"
            )
        )
    )


def project_direct_eligibility(actor):
    from .business_authorization import business_has_permission, business_permissions_enabled

    if business_permissions_enabled():
        user, person, assignment, info, context, now = runtime_context(actor)
        policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
        return direct_eligibility_from_context(
            user,
            person,
            assignment,
            info,
            policy,
            business_has_permission(actor, "annotation.direct_create_project"),
        )
    return project_authorization_summary(actor)["direct_eligibility"]


def direct_eligibility_from_context(user, person, assignment, info, policy, allowed):
    if not (user and info and info["login_ready"] and assignment and allowed):
        return None
    return dict(
        department_id=assignment.organization_id,
        role_id=policy.role_id if policy else None,
        assignment_id=assignment.pk,
        person_id=person.pk,
    )


@transaction.atomic
def initialize_pmo_policy(*, department_id, role_id, actor):
    from .business_authorization import business_permissions_enabled, interactive_user

    lock_structure_mutation()
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if not user or not user.is_superuser:
        raise PermissionDenied
    department = Organization.objects.get(pk=department_id, status="ACTIVE")
    role = RoleProfile.objects.get(pk=role_id, is_active=True)
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    if policy and (policy.department_id != department_id or policy.role_id != role_id):
        raise ValueError("PMO policy already configured with different IDs")

    if business_permissions_enabled():
        if not policy:
            raise ValueError("Configure policy explicitly before permission cutover")
        return policy
    permissions = [
        Permission.objects.get(content_type__app_label="annotation", codename=k.split(".")[1])
        for k in (
            *LEGACY_PMO_PERMISSIONS,
            "annotation.view_quotation",
            "annotation.change_quotation",
            "annotation.review_quotation",
            "annotation.bypass_quotation_review",
        )
        if k != "annotation.manage_customers"
    ]
    role.permissions.set(permissions)
    binding, _ = AuthorizationBinding.objects.get_or_create(
        role=role,
        target_type="department",
        department=department,
        position=None,
        person=None,
        include_descendants=False,
        defaults={"reason": "明确初始化PMO直属部门授权"},
    )
    binding.is_active = True
    binding.valid_from = binding.valid_until = None
    binding.save()
    for permission in permissions:
        PermissionScope.objects.update_or_create(
            binding=binding,
            permission=permission,
            defaults={
                "scope": "all",
                "effect": "allow",
                "is_active": True,
                "valid_from": None,
                "valid_until": None,
            },
        )
    policy, _ = ProjectAuthorizationPolicy.objects.get_or_create(
        pk=1, defaults={"department": department, "role": role}
    )
    from ..models import AuthorizationRevision

    revision, _ = AuthorizationRevision.objects.get_or_create(pk=1)
    revision.version += 1
    revision.save(update_fields=["version"])
    record_business_operation(
        actor=actor,
        action="authorization.pmo_initialized",
        object_type="authorization",
        object_id=1,
        after={"configuration": {"department_id": department_id, "role_id": role_id}},
    )
    return policy
