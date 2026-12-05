"""Fresh batch scopes for output notice recipients; no grants or role-name guesses."""

from django.conf import settings
from django.utils import timezone

from ..models import ProjectAuthorizationPolicy, User
from .authorization import (
    current_assignment,
    evaluation_context,
    explanation,
    legacy_permissions_by_user,
)
from .business_authorization import business_explanation, business_permissions_enabled
from .company_qualification import employee_valid
from .project_authorization import permission_scope_from_context, reviewer_from_context

OUTPUT_CODES = (
    "annotation.review_project_output_backfill",
    "annotation.bypass_project_output_backfill",
)
LEGACY_CODES = ("annotation.manage_all_projects", "annotation.view_project")


def output_notification_candidates():
    """One call-local batch evaluation. Return only identity and safe permission scopes."""
    now = timezone.now()
    granular = business_permissions_enabled()
    users = list(
        User.objects.filter(
            is_active=True, is_integration_principal=False, integration_authorities__isnull=True
        ).order_by("pk")
    )
    context = evaluation_context(now)
    context["granular"] = granular
    legacy = legacy_permissions_by_user(user.pk for user in users) if not granular else {}
    context["legacy_permissions"] = legacy
    links = {link.user_id: link for link in context["links"].values()}
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    result = []
    for user in users:
        link = links.get(user.pk)
        person = context["people"].get(link.person_id) if link else None
        access_ended = user.pk in context["access_ended_users"] or bool(
            person and person.pk in context["access_ended"]
        )
        person_ok = person is None or employee_valid(
            person, resigning=context.get("resignation_pending", frozenset())
        )
        if access_ended or not person_ok:
            continue
        info = (
            (business_explanation if granular else explanation)(person, now, context)
            if person
            else None
        )
        assignment = current_assignment(person, context) if person else None
        if granular:
            operations = {
                row["permission_code"]: row["effective_scope"]
                for row in (info["operations"] if info and info["login_ready"] else [])
            }
            scopes = {
                code: "all" if user.is_superuser else operations.get(code, "none")
                for code in (*OUTPUT_CODES, *LEGACY_CODES)
            }
        else:
            scopes = {
                code: permission_scope_from_context(user, person, info, legacy[user.pk], code)
                for code in (*OUTPUT_CODES, *LEGACY_CODES)
            }
        grant = context["grants"].get(user.pk)
        person_id = (
            person.pk
            if person
            and person.status == "ACTIVE"
            and person.person_type == "INTERNAL"
            and grant
            and grant.is_active
            and grant.tenant_key in settings.FEISHU_ALLOWED_TENANT_KEYS
            and grant.employee_no == person.employee_no
            else None
        )
        result.append(
            dict(
                user_id=user.pk,
                person_id=person_id,
                granular=granular,
                scopes=scopes,
                reviewer_eligible=reviewer_from_context(
                    user, person, assignment, info, context, now, policy, granular, scopes
                ),
            )
        )
    return result
