"""Public project projection for controlled attachments."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import business_permissions_enabled, project_has_permission

from .access import project_for_actor
from .settlement_access import operation_allowed


def project_file_access(actor, project_id, *, purpose=None, write=False, lock=False):
    if purpose == "OUTPUT":
        from .output_sources import output_project

        project = output_project(actor, project_id, write=write, lock=lock)
        return {"project_id": project.pk}
    if purpose == "SIGNING":
        from ..models import ProjectQuote
        from .quotation_queries import quotation_project, quote_capabilities

        project = quotation_project(actor, project_id, lock=lock)
        if write:
            quote = ProjectQuote.objects.filter(
                project=project, is_legacy=False, status="SUBMITTED"
            ).first()
            if not (
                project.customer.requires_quotation_signing
                and quote
                and quote_capabilities(actor, project, quote)["can_review"]
            ):
                raise PermissionDenied
        return {"project_id": project.pk}
    project = project_for_actor(actor, project_id, lock=lock)
    if business_permissions_enabled():
        if purpose == "PROFIT":
            codes = ("change_quotation",) if write else ("view_quotation",)
        elif purpose in {"EVIDENCE", "ACCEPTANCE"}:
            codes = (
                ("create_acceptance", "edit_acceptance", "submit_acceptance")
                if write
                else ("view_acceptance",)
            )
        else:
            raise PermissionDenied
        if not any(operation_allowed(actor, project, "annotation." + code) for code in codes):
            raise PermissionDenied
        return {"project_id": project.pk}
    permission = "annotation.change_project" if write else "annotation.view_project"
    if not project_has_permission(actor, permission, owner_person_id=project.pm_id):
        raise PermissionDenied
    return {"project_id": project.pk}
