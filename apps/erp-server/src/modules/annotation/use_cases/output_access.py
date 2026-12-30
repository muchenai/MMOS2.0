"""Fresh output-domain authorization, independent of configuration editing."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from modules.annotation.project_roles import is_project_operator
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    business_authorization_summary,
    business_permissions_enabled,
    project_authorization_summary,
)

from ..models import Project
from .member_permissions import member_project_ids

VIEW = "annotation.view_project_output"
SYNC = "annotation.sync_project_output"
REVIEW = "annotation.review_project_output_backfill"
BYPASS = "annotation.bypass_project_output_backfill"


def output_authorization(actor, *, permission_codes=(VIEW, SYNC, REVIEW, BYPASS)):
    actor = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    ).first()
    if actor is None:
        return {"scopes": {}, "person_id": None, "granular": True}
    granular = business_permissions_enabled()
    summary = (
        business_authorization_summary(actor)
        if granular
        else project_authorization_summary(actor, permission_codes=permission_codes)
    )
    return {
        "scopes": summary["scopes"],
        "person_id": active_person_id(actor),
        "granular": granular,
        "pa_read_projects": member_project_ids(actor, "output_read") if granular else None,
        "reviewer_eligible": summary.get("reviewer_eligible", False),
    }


def output_scope(actor, *, sync=False, authorization=None):
    snapshot = authorization if authorization is not None else output_authorization(actor)
    scopes = snapshot["scopes"]
    selected = [scopes.get(SYNC if sync else VIEW, "none")]
    if not snapshot["granular"]:
        if scopes.get("annotation.change_project", "none") != "none":
            selected.append("self")
        if not sync:
            selected.append(scopes.get("annotation.manage_all_projects", "none"))
    scope = (
        "all"
        if "all" in selected or "self" in selected and "all_except_self" in selected
        else next((s for s in selected if s != "none"), "none")
    )
    return scope, snapshot["person_id"]


def output_sync_allowed(actor, project, *, authorization=None):
    if project.status == "CLOSED" and hasattr(project, "manual_closure"):
        return False
    return output_project_allowed(actor, project, sync=True, authorization=authorization)


def output_project_allowed(actor, project, *, sync=False, authorization=None):
    snapshot = authorization if authorization is not None else output_authorization(actor)
    scope, person = output_scope(actor, sync=sync, authorization=snapshot)
    limited = pa_read_projects(actor, snapshot) if scope == "self" and not sync else None
    own = is_project_operator(project, person, pa_project_ids=limited)
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def pa_read_projects(actor, snapshot):
    if not snapshot["granular"] or actor is None:
        return None
    if "pa_read_projects" in snapshot:
        return snapshot["pa_read_projects"]
    return member_project_ids(actor, "output_read")


def output_fact_project(actor, project_id, *, sync=False, lock=False, authorization=None):
    project = get_object_or_404(
        Project.objects.select_for_update() if lock else Project.objects, pk=project_id
    )
    if not output_project_allowed(actor, project, sync=sync, authorization=authorization):
        raise PermissionDenied
    return project


def dedicated_output_allowed(actor, project, code, *, authorization=None):
    snapshot = authorization if authorization is not None else output_authorization(actor)
    scope = snapshot["scopes"].get(code, "none")
    own = is_project_operator(project, snapshot["person_id"])
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def output_review_allowed(actor, project, *, authorization=None):
    snapshot = authorization if authorization is not None else output_authorization(actor)
    if dedicated_output_allowed(actor, project, REVIEW, authorization=snapshot):
        return True
    if snapshot["granular"]:
        return False
    return bool(
        snapshot["scopes"].get("annotation.manage_all_projects") == "all"
        and snapshot.get("reviewer_eligible", False)
    )
