"""Batch current identity and own-project read eligibility for PM assignment."""

from django.conf import settings
from django.utils import timezone

from ..models import User
from .authorization import evaluation_context, explanation, legacy_permissions_by_user
from .business_authorization import business_explanation, business_permissions_enabled
from .company_qualification import employee_valid
from .project_authorization import permission_scope_from_context


def project_pm_candidate_ids():
    now = timezone.now()
    granular = business_permissions_enabled()
    users = list(
        User.objects.filter(
            is_active=True, is_integration_principal=False, integration_authorities__isnull=True
        )
    )
    context = evaluation_context(now)
    context["granular"] = granular
    legacy = legacy_permissions_by_user(user.pk for user in users) if not granular else {}
    context["legacy_permissions"] = legacy
    links = {link.user_id: link for link in context["links"].values()}
    result = []
    for user in users:
        link = links.get(user.pk)
        person = context["people"].get(link.person_id) if link else None
        grant = context["grants"].get(user.pk)
        if (
            not person
            or user.pk in context["access_ended_users"]
            or person.pk in context["access_ended"]
            or not employee_valid(person, resigning=context.get("resignation_pending", frozenset()))
            or not (
                person.employee_no
                and grant
                and grant.is_active
                and grant.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
                and grant.employee_no == person.employee_no
            )
        ):
            continue
        info = (business_explanation if granular else explanation)(person, now, context)
        if granular:
            scopes = {
                row["permission_code"]: row["effective_scope"]
                for row in (info["operations"] if info["login_ready"] else [])
            }
            scope = "all" if user.is_superuser else scopes.get("annotation.view_project", "none")
        else:
            scope = permission_scope_from_context(
                user, person, info, legacy[user.pk], "annotation.view_project"
            )
        if scope in {"self", "all"}:
            result.append(person.pk)
    return result
