"""Shared candidate and onboarding authorization for API and navigation."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.iam import services as iam

from ..models import Person

BUSINESS_ACTIONS = {
    "hr.view_candidate": "hr.view_onboarding_candidates",
    "hr.add_candidate": "hr.manage_onboarding_candidate_scope",
    "hr.change_candidate": "hr.assess_onboarding_candidates",
    "hr.manage_candidate_training_scope": "hr.manage_onboarding_candidate_scope",
    "hr.correct_candidate_training": "hr.correct_onboarding_training",
    "hr.view_pendingonboarding": "hr.view_onboarding_cases",
    "hr.add_pendingonboarding": "hr.manage_onboarding_cases",
    "hr.change_pendingonboarding": "hr.manage_onboarding_cases",
}
LEGACY_HR_FALLBACK = frozenset(BUSINESS_ACTIONS) - {"hr.correct_candidate_training"}


def permits_onboarding_action(actor, permission):
    if not actor or not actor.is_active:
        return False
    if iam.business_permissions_enabled() and permission in BUSINESS_ACTIONS:
        return iam.business_permission_scope(actor, BUSINESS_ACTIONS[permission]) == "all"
    return actor.has_perm(permission) or (
        permission in LEGACY_HR_FALLBACK
        and not iam.business_permissions_enabled()
        and actor.has_perm("hr.manage_people")
    )


def authorize_onboarding_action(actor, permission):
    if not getattr(settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False):
        raise HttpError(404, "候选人和入职办理尚未启用")
    if not permits_onboarding_action(actor, permission):
        raise PermissionDenied


def onboarding_page_capabilities(actor):
    enabled = getattr(settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False)
    capabilities = {
        BUSINESS_ACTIONS[code]: enabled and permits_onboarding_action(actor, code)
        for code in ("hr.view_candidate", "hr.add_candidate", "hr.view_pendingonboarding")
    }
    capabilities["hr.view_employmentcontract"] = permits_historical_contract_read(actor)
    capabilities["hr.issue_onboarding_material_links"] = permits_offer_material_issuance(actor)
    capabilities["hr.review_onboarding_materials"] = permits_material_review(actor)
    return capabilities


def _can_access_materials(actor):
    return (
        (
            getattr(settings, "ONBOARDING_MATERIALS_ENABLED", False)
            or getattr(settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False)
        )
        and actor.is_active
        and not iam.interactive_login_forbidden(actor.pk)
        and not iam.person_access_ended(actor.pk)
    )


def permits_offer_material_issuance(actor):
    return _can_access_materials(actor) and _permits_configured_action(
        actor, "hr.issue_onboarding_material_links"
    )


def permits_material_review(actor):
    if not _can_access_materials(actor):
        return False
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, "hr.review_onboarding_materials") == "all"
    return actor.has_perm("hr.view_onboardingmaterialintake") and (
        actor.has_perm("hr.manage_candidate_training_scope") or actor.has_perm("hr.manage_people")
    )


def _permits_configured_action(actor, permission):
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, permission) == "all"
    return actor.has_perm(permission)


def permits_contract_action(actor, permission):
    return actor.is_active and _permits_configured_action(actor, permission)


def permits_historical_contract_read(actor):
    return (
        getattr(settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False)
        and permits_contract_action(actor, "hr.view_employmentcontract")
        and (
            iam.business_permission_scope(actor, "hr.view_people") != "none"
            if iam.business_permissions_enabled()
            else actor.has_perm("hr.manage_people")
        )
    )


def person_status_scope(actor):
    if not iam.business_permissions_enabled():
        return Person.objects.all() if actor.has_perm("hr.manage_people") else Person.objects.none()
    if iam.business_permission_scope(actor, "hr.set_person_status") == "none":
        return Person.objects.none()
    scope = iam.business_object_scope(actor, "hr.set_person_status")
    return Person.objects.filter(scope.people_filter())


def require_pending_person_status_change(actor, person_id):
    person = (
        Person.objects.select_for_update()
        .filter(
            pk=person_id,
            status="ACTIVE",
            employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
        )
        .first()
    )
    if person and not person_status_scope(actor).filter(pk=person.pk).exists():
        raise PermissionDenied
    return person
