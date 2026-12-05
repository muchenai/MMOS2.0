"""Authorization snapshot owned by one read call; never attached to a user or cache."""

from modules.iam.services import (
    APPLICATION_OPERATIONS,
    active_person_id,
    application_scope_allows,
    business_permissions_enabled,
    project_authorization_summary,
)


class ProjectReadAuthorization:
    def __init__(self, actor, *, snapshot=None):
        # A public read service may pass the calling service's same-call IAM summary.
        # Never reuse this object across requests or across a business mutation.
        self.granular = (
            snapshot["granular"] if snapshot is not None else business_permissions_enabled()
        )
        summary = (
            snapshot
            if snapshot is not None
            else project_authorization_summary(
                actor,
                granular=self.granular,
                permission_codes=(
                    "annotation.assign_application_pm",
                    "approval.reassign_project_approval",
                    "annotation.create_subproject",
                    "annotation.view_project_output_configuration",
                    "annotation.manage_project_output_configuration",
                    "annotation.view_project_output",
                    "annotation.sync_project_output",
                    "annotation.review_project_output_backfill",
                    "annotation.bypass_project_output_backfill",
                ),
            )
        )
        self.application_context = summary.get(
            "application_context", {"person_id": None, "operations": {}}
        )
        self.routing_subject = summary["routing_subject"]
        self.routing_assignments = summary.get("routing_assignments", {})
        self.application_tasks = {}
        self.application_candidates = {}
        self.routing_types = None
        self.quotation_policies = None
        self.quotation_task_access = {}
        self._member_permissions = None
        self.scopes = summary["scopes"]
        self.denied_scopes = summary.get("denied_scopes", {})
        self.reviewer_eligible = summary["reviewer_eligible"]
        self.direct_eligibility = summary["direct_eligibility"]
        self.person_id = snapshot["person_id"] if snapshot is not None else active_person_id(actor)
        self.manager = (
            actor.is_active
            and not self.granular
            and self.scopes.get("annotation.manage_all_projects", "none") != "none"
        )

    def member_permissions(self, actor):
        from .member_permissions import member_permissions_by_project

        if self._member_permissions is None:
            self._member_permissions = member_permissions_by_project(actor) if self.granular else {}
        return self._member_permissions

    def has_permission(self, actor, code, *, owner_person_id=None):
        if self.granular and code in APPLICATION_OPERATIONS and owner_person_id is not None:
            return application_scope_allows(
                self.application_context, code, owner_person_id=owner_person_id, assigned=False
            )
        scope = self.scopes.get(code, "none")
        if owner_person_id is None:
            return scope != "none"
        own = self.person_id == owner_person_id
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    def explicitly_denied(self, code, *, owner_person_id):
        own = self.person_id is not None and self.person_id == owner_person_id
        scopes = self.denied_scopes.get(code, ())
        return "all" in scopes or ("self" if own else "all_except_self") in scopes
