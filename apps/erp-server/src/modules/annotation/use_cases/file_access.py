"""Public project projection for controlled attachments."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import business_permissions_enabled, project_has_permission

from .access import project_for_actor


def project_file_access(actor, project_id, *, write=False, lock=False):
    # Purpose-aware granular attachment checks are introduced in runtime Task 2.
    # Never let deprecated project rights authorize controlled files in the meantime.
    if business_permissions_enabled():
        raise PermissionDenied
    project = project_for_actor(actor, project_id, lock=lock)
    permission = "annotation.change_project" if write else "annotation.view_project"
    if not project_has_permission(actor, permission, owner_person_id=project.pm_id):
        raise PermissionDenied
    return {"project_id": project.pk}
