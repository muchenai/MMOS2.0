"""Explicit PMO initiation authority; selecting a PM never grants them permissions."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam.models import UserPersonLink
from modules.iam.services import active_person_id, project_has_permission, project_pm_candidate_ids

from .project_read_authorization import ProjectReadAuthorization

ASSIGN_PM = "annotation.assign_application_pm"


def pmo_initiation_allowed(actor, *, authorization=None):
    authority = authorization or ProjectReadAuthorization(actor)
    if not authority.direct_eligibility or authority.scopes.get(ASSIGN_PM) != "all":
        return False
    reads = ("view_application", "edit_application") if authority.granular else ("view_project",)
    return all(authority.scopes.get("annotation." + code) == "all" for code in reads)


def require_pmo_initiator(actor):
    if not pmo_initiation_allowed(actor):
        raise PermissionDenied


def require_subproject_assignment_scope(actor, pm_id, *, quotation=True):
    authority = ProjectReadAuthorization(actor)
    if not all(
        authority.has_permission(actor, "annotation." + code, owner_person_id=pm_id)
        for code in (
            ("create_subproject", "view_project", "view_quotation", "change_quotation")
            if quotation
            else ("create_subproject", "view_project")
        )
    ):
        raise PermissionDenied


def pm_candidates():
    # A narrow read projection of HR/identity, not a grant or a personnel mutation.
    linked = UserPersonLink.objects.filter(
        user__is_active=True,
        user__logingrant__is_active=True,
        user__is_integration_principal=False,
        user__integration_authorities__isnull=True,
    ).values("person_id")
    return (
        Person.objects.filter(status="ACTIVE", person_type="INTERNAL", pk__in=linked)
        .exclude(employee_no__isnull=True)
        .exclude(employee_no="")
        .exclude(employment_status__in=("LEAVING", "LEFT"))
    )


def selected_pm(person_id, *, lock=True):
    if not person_id:
        raise HttpError(422, "请选择项目经理")
    person = get_object_or_404(
        (pm_candidates().select_for_update() if lock else pm_candidates()), pk=person_id
    )
    user = UserPersonLink.objects.select_related("user").get(person=person).user
    if active_person_id(user) != person.pk:
        raise HttpError(422, "所选PM的系统访问资格已失效，请重新选择")
    if not project_has_permission(user, "annotation.view_project", owner_person_id=person.pk):
        raise HttpError(422, "所选PM尚未获得本人项目查看权限，请先配置权限")
    return person


def pmo_pm_options(actor, *, search="", offset=0, limit=20, application_id=None):
    if application_id is None:
        require_pmo_initiator(actor)
    else:
        from .applications import _application_for_actor, application_review_allowed

        row = _application_for_actor(actor, application_id)
        if not (
            row.initiation_source
            and row.status == "SUBMITTED"
            and any(
                application_review_allowed(actor, row, operation)
                for operation in ("approve_application", "return_application")
            )
        ):
            raise PermissionDenied
    rows = (
        pm_candidates()
        .filter(pk__in=project_pm_candidate_ids())
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("person_id")
    )
    return {
        "count": rows.count(),
        "items": [
            {"id": row.pk, "label": f"{row.name} · {row.employee_no}"}
            for row in rows[offset : offset + limit]
        ],
    }


def pmo_requirement_options(actor, *, search="", offset=0, limit=20):
    from .catalog import visible_available_requirements

    require_pmo_initiator(actor)
    rows = visible_available_requirements(actor, search=search).order_by("id")
    return {
        "count": rows.count(),
        "items": [
            {
                "id": row.pk,
                "label": f"{row.name} · {row.customer.customer_name}",
                "version": row.version,
            }
            for row in rows[offset : offset + limit]
        ],
    }
