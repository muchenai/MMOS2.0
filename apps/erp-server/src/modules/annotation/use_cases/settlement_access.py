"""Finite settlement authorization adapter; IAM decisions use public services."""

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from modules.iam.services import (
    active_person_id,
    business_has_permission,
    business_permission_dependencies,
    business_permission_scope,
    business_permissions_enabled,
    project_has_permission,
    project_permission_scope,
    project_reviewer_eligible,
)

from ..models import Project
from .access import manages_projects, scoped_rows

_LEGACY_READS = {
    "view_project_notifications": ("view_project", "manage_all_projects"),
    "view_acceptance": ("view_project",),
    "view_acceptance_history": ("view_project",),
    "view_settlement_summary": ("view_project", "view_settlement"),
    "view_settlement_invoice": ("view_project", "view_settlement"),
    "view_settlement_receipt": ("view_project", "view_settlement"),
    "view_settlement_receivable": ("view_project", "view_settlement"),
}
_PROJECT_WRITES = {
    "manage_project_output_configuration",
    "request_execution_recruitment",
    "retry_execution_recruitment",
    "withdraw_acceptance",
    "pause_project_execution",
    "resume_project_execution",
    "create_acceptance",
    "edit_acceptance",
    "submit_acceptance",
}
_MANAGEMENT_WRITES = {
    "retry_acceptance_billing",
    "approve_acceptance",
    "return_acceptance",
}
_INVOICE_WRITES = {"create_settlement_invoice", "reverse_settlement_invoice"}
_RECEIPT_WRITES = {
    "create_settlement_receipt",
    "allocate_settlement_receipt",
    "reverse_settlement_receipt",
    "reverse_settlement_allocation",
}
# 44107a86: legacy acceptance review also needs a current PMO reviewer.
_REVIEW_CODES = frozenset({"annotation.approve_acceptance", "annotation.return_acceptance"})


def _legacy_codes(permission_code):
    if not permission_code.startswith("annotation."):
        return ()
    key = permission_code.removeprefix("annotation.")
    if key == "manage_billing_applications":
        return ("annotation.view_project", "annotation.manage_billing_applications")
    if key in _LEGACY_READS:
        codes = _LEGACY_READS[key]
    elif key in _PROJECT_WRITES | _MANAGEMENT_WRITES:
        codes = ("view_project", "change_project")
    elif key in _INVOICE_WRITES:
        codes = ("view_project", "view_settlement", "manage_settlement")
    elif key in _RECEIPT_WRITES:
        codes = ("view_project", "view_settlement", "record_receipt")
    else:
        return ()
    return tuple("annotation." + code for code in codes)


def legacy_operation_allowed(actor, project, permission_code: str) -> bool:
    if business_permissions_enabled():
        return False
    codes = _legacy_codes(permission_code)
    return (
        bool(codes)
        and (permission_code not in _REVIEW_CODES or project_reviewer_eligible(actor))
        and all(
            project_has_permission(actor, code, owner_person_id=project.pm_id) for code in codes
        )
        and (
            permission_code.removeprefix("annotation.") not in _MANAGEMENT_WRITES
            or manages_projects(actor)
        )
    )


def operation_capability_scopes(
    actor, permission_codes, *, authorization=None
) -> dict[str, set[str]]:
    """Request-local functional intersections, using the same finite adapter rules."""
    granular = business_permissions_enabled()
    requirements = {
        code: (code, *business_permission_dependencies(code)) if granular else _legacy_codes(code)
        for code in permission_codes
    }
    scope_service = business_permission_scope if granular else project_permission_scope
    scopes = (
        authorization["scopes"]
        if authorization is not None and not granular
        else {
            code: scope_service(actor, code)
            for code in {code for codes in requirements.values() for code in codes}
        }
    )
    owners = {
        "all": {"self", "other"},
        "self": {"self"},
        "all_except_self": {"other"},
        "none": set(),
    }
    manager = (
        scopes["annotation.manage_all_projects"] != "none"
        if authorization is not None and not granular
        else manages_projects(actor)
        if not granular
        else False
    )
    result = {}
    for code, dependencies in requirements.items():
        allowed = {"self", "other"} if dependencies else set()
        for dependency in dependencies:
            allowed &= owners[scopes[dependency]]
        if not granular and code.removeprefix("annotation.") in _MANAGEMENT_WRITES and not manager:
            allowed.clear()
        result[code] = allowed
    return result


def operation_allowed(actor, project, permission_code: str, *, authorization=None) -> bool:
    if authorization is not None:
        codes = (
            (permission_code, *business_permission_dependencies(permission_code))
            if authorization.granular
            else _legacy_codes(permission_code)
        )
        if authorization.granular and project.pm_id is None:
            return all(
                authorization.scopes.get(code, "none") in {"all", "all_except_self"}
                for code in codes
            )
        return (
            bool(codes)
            and (
                authorization.granular
                or permission_code not in _REVIEW_CODES
                or authorization.reviewer_eligible
            )
            and all(
                authorization.has_permission(actor, code, owner_person_id=project.pm_id)
                for code in codes
            )
            and (
                authorization.granular
                or permission_code.removeprefix("annotation.") not in _MANAGEMENT_WRITES
                or authorization.manager
            )
        )
    if business_permissions_enabled():
        codes = (permission_code, *business_permission_dependencies(permission_code))
        if project.pm_id is None:
            # None means an unowned object here, not IAM's functional-capability query.
            return all(
                business_permission_scope(actor, code) in {"all", "all_except_self"}
                for code in codes
            )
        return all(
            business_has_permission(actor, code, owner_person_id=project.pm_id) for code in codes
        )
    return legacy_operation_allowed(actor, project, permission_code)


def require_operation(actor, project, permission_code: str) -> None:
    if not operation_allowed(actor, project, permission_code):
        raise PermissionDenied


def settlement_projects(actor) -> QuerySet:
    """Projects the 开票/回款 ledgers start from; ``operation_rows`` applies their scope.

    The invoice, receipt, receivable and allocation permissions no longer depend on 查看项目
    (2026-12-28 product decision), so the ledgers do not intersect project reads. LEGACY
    settlement codes still carry 查看项目 in ``_legacy_codes``, so that mode is unchanged.
    """
    if not actor.is_active:
        raise PermissionDenied
    return Project.objects.filter(is_legacy=False)


def settlement_project(actor, project_id, permission_code, *, authorization=None, lock=False):
    """One project for a ledger filter or a ledger write; hidden and absent IDs answer alike."""
    if lock:
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
        # Write-side authorization must be evaluated after acquiring the lock.
        authorization = None
    rows = operation_rows(
        actor, settlement_projects(actor), permission_code, "pm_id", authorization=authorization
    )
    if lock:
        rows = rows.select_for_update()
    return get_object_or_404(rows, pk=project_id)


def operation_rows(
    actor, rows, permission_code: str, owner_field: str, *, authorization=None
) -> QuerySet:
    if authorization is not None:
        codes = (
            (permission_code, *business_permission_dependencies(permission_code))
            if authorization.granular
            else _legacy_codes(permission_code)
        )
        if not codes or (
            not authorization.granular
            and permission_code.removeprefix("annotation.") in _MANAGEMENT_WRITES
            and not authorization.manager
        ):
            raise PermissionDenied
        for code in codes:
            scope = authorization.scopes.get(code, "none")
            if scope == "none":
                raise PermissionDenied
            if scope == "self":
                rows = (
                    rows.filter(**{owner_field: authorization.person_id})
                    if authorization.person_id
                    else rows.none()
                )
            elif scope == "all_except_self" and authorization.person_id:
                rows = rows.exclude(**{owner_field: authorization.person_id})
        if (
            not authorization.granular
            and permission_code in _REVIEW_CODES
            and not authorization.reviewer_eligible
        ):
            # Same rule as operation_allowed: a non-reviewer has nothing to review.
            return rows.none()
        return rows
    if business_permissions_enabled():
        for code in (permission_code, *business_permission_dependencies(permission_code)):
            if not business_has_permission(actor, code):
                raise PermissionDenied
            rows = scoped_rows(actor, rows, code, owner_field)
        return rows
    codes = _legacy_codes(permission_code)
    if not codes or (
        permission_code.removeprefix("annotation.") in _MANAGEMENT_WRITES
        and not manages_projects(actor)
    ):
        raise PermissionDenied
    person_id = active_person_id(actor)
    for code in codes:
        scope = project_permission_scope(actor, code)
        if scope == "none":
            raise PermissionDenied
        if scope == "self":
            rows = rows.filter(**{owner_field: person_id}) if person_id else rows.none()
        elif scope == "all_except_self" and person_id:
            rows = rows.exclude(**{owner_field: person_id})
    if permission_code in _REVIEW_CODES and not project_reviewer_eligible(actor):
        # Same rule as legacy_operation_allowed: a non-reviewer has nothing to review.
        return rows.none()
    return rows
