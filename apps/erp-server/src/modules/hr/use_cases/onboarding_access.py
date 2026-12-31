"""Shared candidate and onboarding authorization for API and navigation."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from ninja.errors import HttpError

from modules.iam import services as iam
from modules.integration import services as integration_services

from ..material_intake_form import MATERIAL_UPLOAD_FIELDS, material_attachment_path_valid
from ..models import OnboardingMaterialReceipt, Person

BUSINESS_ACTIONS = {
    "hr.view_candidate": "hr.view_onboarding_candidates",
    "hr.add_candidate": "hr.manage_onboarding_candidate_scope",
    "hr.change_candidate": "hr.assess_onboarding_candidates",
    "hr.manage_candidate_training_scope": "hr.manage_onboarding_candidate_scope",
    "hr.correct_candidate_training": "hr.correct_onboarding_training",
    "hr.view_training_subsidy_amount": "hr.view_training_subsidy_amount",
    "hr.view_pendingonboarding": "hr.view_onboarding_cases",
    "hr.add_pendingonboarding": "hr.manage_onboarding_cases",
    "hr.change_pendingonboarding": "hr.manage_onboarding_cases",
}
LEGACY_HR_FALLBACK = frozenset(BUSINESS_ACTIONS) - {
    "hr.correct_candidate_training",
    "hr.view_training_subsidy_amount",
}


def permits_onboarding_action(actor, permission):
    if not actor or not actor.is_active:
        return False
    granular = iam.business_permissions_enabled()
    if granular and permission in BUSINESS_ACTIONS:
        return iam.business_permission_scope(actor, BUSINESS_ACTIONS[permission]) == "all"
    return actor.has_perm(permission) or (
        permission in LEGACY_HR_FALLBACK and not granular and actor.has_perm("hr.manage_people")
    )


def onboarding_enabled():
    return settings.HR_ONBOARDING_ENABLED or getattr(
        settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False
    )


def onboarding_simulation_enabled():
    return settings.HR_ONBOARDING_SIMULATION_ENABLED and getattr(
        settings, "CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED", False
    )


def require_onboarding_simulation():
    if not onboarding_simulation_enabled():
        raise HttpError(404, "模拟办理尚未启用")


def authorize_onboarding_action(actor, permission):
    if not onboarding_enabled():
        raise HttpError(404, "候选人和入职办理尚未启用")
    if not permits_onboarding_action(actor, permission):
        raise PermissionDenied


def has_global_onboarding_case_scope(actor):
    """Whether actor has company-wide visibility over onboarding cases (入职清单).

    In GRANULAR mode, `hr.view_onboarding_cases` is an `all`-scoped permission and
    is decoupled from `hr.manage_onboarding_candidate_scope` (which also governs
    candidate creation and training-scope mutation).
    In LEGACY mode, project/department managers may hold Django pending-onboarding
    permissions without global scope, so legacy mode retains training-scope checks.
    """
    if not actor or not actor.is_active:
        return False
    if iam.business_permissions_enabled():
        return permits_onboarding_action(actor, "hr.view_pendingonboarding")
    return permits_onboarding_action(actor, "hr.manage_candidate_training_scope")


def onboarding_case_scope(actor):
    if (
        not actor
        or not actor.is_active
        or iam.interactive_login_forbidden(actor.pk)
        or iam.person_access_ended(actor.pk)
    ):
        raise PermissionDenied
    if has_global_onboarding_case_scope(actor):
        return None
    return iam.active_person_id(actor), {}


def onboarding_page_capabilities(actor):
    enabled = onboarding_enabled()
    capabilities = {
        BUSINESS_ACTIONS[code]: enabled and permits_onboarding_action(actor, code)
        for code in ("hr.view_candidate", "hr.add_candidate", "hr.view_pendingonboarding")
    }
    capabilities["hr.view_formal_candidate_register"] = (
        settings.HR_ONBOARDING_ENABLED and permits_onboarding_action(actor, "hr.view_candidate")
    )
    capabilities["hr.view_employmentcontract"] = permits_historical_contract_read(actor)
    capabilities["hr.issue_onboarding_material_links"] = permits_offer_material_issuance(actor)
    capabilities["hr.review_onboarding_materials"] = permits_material_review(actor)
    capabilities["hr.view_contract_templates"] = permits_contract_template_action(
        actor, "hr.view_contract_templates"
    )
    capabilities["hr.manage_contract_templates"] = permits_contract_template_action(
        actor, "hr.manage_contract_templates"
    )
    capabilities["hr.dispatch_contracts"] = permits_contract_template_action(
        actor, "hr.dispatch_contracts"
    )
    capabilities["hr.view_certificate_templates"] = permits_contract_template_action(
        actor, "hr.view_certificate_templates"
    )
    capabilities["hr.manage_certificate_templates"] = permits_contract_template_action(
        actor, "hr.manage_certificate_templates"
    )
    capabilities["hr.issue_certificates"] = permits_contract_template_action(
        actor, "hr.issue_certificates"
    )
    capabilities["hr.manage_school_documents"] = permits_contract_template_action(
        actor, "hr.manage_school_documents"
    )
    return capabilities


def _can_access_materials(actor):
    return (
        (
            getattr(settings, "ONBOARDING_MATERIALS_ENABLED", False)
            or onboarding_simulation_enabled()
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


_MATERIAL_MAINTENANCE_WRITE_PERMISSIONS = (
    "hr.correct_onboarding_material_contacts",
    "hr.correct_onboarding_material_education",
    "hr.correct_onboarding_material_personal",
    "hr.correct_onboarding_material_bank",
    "hr.correct_onboarding_material_attachments",
)


def permits_material_delete(actor):
    """Deleting unlinked onboarding materials requires review access and maintenance write perm."""
    if not permits_material_review(actor):
        return False
    for permission in _MATERIAL_MAINTENANCE_WRITE_PERMISSIONS:
        try:
            scope = iam.business_object_scope(actor, permission)
        except PermissionDenied:
            continue
        if scope.allow_all and not scope.deny_departments and not scope.deny_people:
            return True
    return False


def can_view_person_material_attachments(actor, person_id):
    if not actor or not actor.is_active or not person_id:
        return False
    try:
        scope = iam.business_object_scope(actor, "hr.view_person_material_attachments")
    except PermissionDenied:
        return False
    return Person.objects.filter(scope.people_filter(), pk=person_id).exists()


def can_view_unbound_material_attachments(actor):
    if not permits_material_review(actor):
        return False
    return _permits_configured_action(actor, "hr.view_person_material_attachments")


def can_access_submitted_bank_field(actor, intake, permission_code):
    """The field grant must cover the person whose registration verified this exact intake."""
    from ..services import can_access_person_sensitive_field
    from .person_dossier import _verified_intake

    person_id = intake.receipt.bound_person_id if intake.receipt_id else None
    if not person_id or not can_access_person_sensitive_field(actor, person_id, permission_code):
        return False
    _, verified = _verified_intake(person_id)
    return verified is not None and verified.pk == intake.pk


def can_view_person_bank_attachment(actor, person_id):
    from ..services import can_access_person_sensitive_field

    return (
        bool(person_id)
        and can_access_person_sensitive_field(actor, person_id, "hr.view_person_bank_details")
        and can_view_person_material_attachments(actor, person_id)
    )


def can_view_intake_attachments(actor, intake):
    person_id = intake.receipt.bound_person_id if intake.receipt_id else None
    if person_id:
        return can_view_person_material_attachments(actor, person_id)
    return can_view_unbound_material_attachments(actor)


def can_view_intake_bank_attachment(actor, intake):
    receipt = intake.receipt
    if iam.business_permissions_enabled():
        return (
            receipt is not None
            and can_view_person_material_attachments(actor, receipt.bound_person_id)
            and can_access_submitted_bank_field(actor, intake, "hr.view_person_bank_details")
        )

    if receipt and receipt.bound_person_id and actor.has_perm("annotation.view_bank_accounts"):
        from ..services import can_view_onboarding_person

        matched = receipt.match_status == OnboardingMaterialReceipt.MatchStatus.MATCHED
        return ((matched and not receipt.match_issue) or permits_material_review(actor)) and (
            can_view_onboarding_person(actor, receipt.bound_person_id)
        )
    return permits_material_review(actor) and can_view_intake_attachments(actor, intake)


def submitted_material_attachment_path(intake, field):
    paths = intake.attachment_paths if isinstance(intake.attachment_paths, dict) else {}
    path = paths.get(field)
    if not material_attachment_path_valid(intake.pk, field, path):
        return None
    # Original upload paths do not encode the field. A duplicate has ambiguous contents.
    return path if list(paths.values()).count(path) == 1 else None


def material_attachment_exists(intake, field):
    path = submitted_material_attachment_path(intake, field)
    if path is None:
        return False
    try:
        return default_storage.exists(path)
    except integration_services.STORAGE_IO_ERRORS:
        return False


def readable_material_attachments(actor, intake):
    can_view = can_view_intake_attachments(actor, intake)
    can_view_bank = can_view_intake_bank_attachment(actor, intake)
    return [
        field
        for field in MATERIAL_UPLOAD_FIELDS
        if (can_view_bank if field == "bank_file" else can_view)
        and material_attachment_exists(intake, field)
    ]


def _permits_configured_action(actor, permission):
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, permission) == "all"
    return actor.has_perm(permission)


def permits_contract_action(actor, permission):
    return actor.is_active and _permits_configured_action(actor, permission)


def permits_contract_template_action(actor, permission: str) -> bool:
    """Strict isolation check for contract template/rule/entity configuration permissions.

    Never falls back to hr.manage_people and enforces permission dependencies in both modes.
    """

    if not actor or not getattr(actor, "is_active", False):
        return False
    if iam.business_permissions_enabled():
        if iam.business_permission_scope(actor, permission) != "all":
            return False
        for dep in iam.business_permission_dependencies(permission):
            if iam.business_permission_scope(actor, dep) != "all":
                return False
        return True
    if not actor.has_perm(permission):
        return False
    return all(actor.has_perm(dep) for dep in iam.business_permission_dependencies(permission))


def permits_historical_contract_read(actor):
    return (
        onboarding_enabled()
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
