from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import (
    active_person_id,
    authorization_read_scope,
    business_has_permission,
    business_permission_catalog,
    business_permission_dependencies,
    business_permission_scope,
    business_permissions_enabled,
    can_view_system_status,
    directory_sync_eligible,
    project_authorization_summary,
    project_has_permission,
    project_permission_scope,
    settlement_ledger_operation,
)

from ..models import Project
from ..project_status import TERMINAL_PROJECT_STATUSES
from .quoted_efficiency import QUOTE_FIELDS, is_piecework_project


def scoped_rows(actor, rows, code, owner_field, *, authorization=None):
    scope = (
        authorization.scopes.get(code, "none")
        if authorization is not None
        else business_permission_scope(actor, code)
    )
    person_id = authorization.person_id if authorization is not None else active_person_id(actor)
    if scope == "none":
        return rows.none()
    if scope == "self":
        return rows.filter(**{owner_field: person_id}) if person_id else rows.none()
    if scope == "all_except_self" and person_id:
        return rows.exclude(**{owner_field: person_id})
    return rows


def project_operation(actor, project, operation, *, authorization=None):
    if authorization is not None:
        allowed = authorization.has_permission
        if authorization.granular:
            return allowed(
                actor, "annotation.view_project", owner_person_id=project.pm_id
            ) and allowed(actor, "annotation." + operation, owner_person_id=project.pm_id)
        if operation == "view_project_history":
            return allowed(actor, "annotation.view_project", owner_person_id=project.pm_id)
        return allowed(actor, "annotation.change_project", owner_person_id=project.pm_id) and (
            operation == "update_project_progress" or authorization.manager
        )
    if business_permissions_enabled():
        return business_has_permission(
            actor, "annotation.view_project", owner_person_id=project.pm_id
        ) and business_has_permission(
            actor, "annotation." + operation, owner_person_id=project.pm_id
        )
    if operation == "view_project_history":
        return project_has_permission(
            actor, "annotation.view_project", owner_person_id=project.pm_id
        )
    change = project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    )
    return change and (operation == "update_project_progress" or manages_projects(actor))


BASIC_FIELDS = (
    "project_name",
    "business_type",
    "confidentiality_level",
    "started_on",
    "ended_on",
    "terminal",
    "project_tag",
    "risk_level",
)
PROGRESS_FIELDS = ("remarks", "management_document_url", "key_progress")
PEOPLE_FIELDS = ("pa_ids", "qa_lead_ids", "deputy_pm_id", "mentor_pm_id")


def editable_project_fields(actor, project, authorization):
    if not actor.is_active or project.is_legacy or project.status in TERMINAL_PROJECT_STATUSES:
        return []
    basics = project_operation(actor, project, "edit_project_basics", authorization=authorization)
    # §9.1: the 8 core PMO fields require full-portfolio basics authority in GRANULAR mode,
    # matching LEGACY manager checks; a PM self-only grant (edit_project_basics:self) never
    # unlocks PMO basic fields.
    pmo_basics = basics and (
        not authorization.granular
        or authorization.scopes.get("annotation.edit_project_basics") in {"all", "all_except_self"}
    )
    progress = project_operation(
        actor, project, "update_project_progress", authorization=authorization
    )
    owner = authorization.person_id is not None and authorization.person_id == project.pm_id
    progress_fields = PROGRESS_FIELDS if progress else ()
    if progress and project.flow_revision == 7:
        from .project_startup import _can_submit

        if not _can_submit(actor, project, authorization=authorization):
            progress_fields = tuple(
                key for key in PROGRESS_FIELDS if key != "management_document_url"
            )
    # A scoped progress grant on another project never confers personnel administration.
    # 报价人效 is a PMO basics field that exists only while the effective quote is 计件.
    return [
        *(BASIC_FIELDS if pmo_basics else ()),
        *(QUOTE_FIELDS if pmo_basics and is_piecework_project(project) else ()),
        *progress_fields,
        *(PEOPLE_FIELDS if pmo_basics or (owner and progress) else ()),
    ]


def require_project_operation(actor, project, operation):
    if not project_operation(actor, project, operation):
        raise PermissionDenied


def manages_projects(actor, *, authorization=None):
    if authorization is not None:
        return authorization.manager
    if business_permissions_enabled():
        return False
    return actor.is_active and project_has_permission(actor, "annotation.manage_all_projects")


def require_pmo(actor):
    if not manages_projects(actor):
        raise PermissionDenied


def operation_capabilities(actor, *, authorization=None, person_id=None):
    """Functional entry points; record responses additionally check ownership and state."""
    from .operations.access import cash_operation_capabilities

    catalog = business_permission_catalog()

    if not business_permissions_enabled():
        source_codes = (
            "annotation.view_project_incentive_plans",
            "annotation.view_project_incentive_sensitive_attachments",
            "annotation.link_project_incentive_plans",
            "integration.manage_project_incentive_sync",
            "integration.retry_project_incentive_sync",
            "annotation.configure_output_person_types",
            "annotation.manage_external_people",
            "annotation.create_subproject",
            "integration.configure_project_groups",
            "annotation.view_project_output_configuration",
            "annotation.manage_project_output_configuration",
            "annotation.view_project_output",
            "annotation.sync_project_output",
            "annotation.review_project_output_backfill",
            "annotation.bypass_project_output_backfill",
            "annotation.view_monthly_attendance",
            "annotation.submit_monthly_attendance",
            "annotation.review_monthly_attendance",
            "annotation.view_customer_contacts",
            "annotation.manage_customer_contacts",
            "annotation.view_customer_visits",
            "annotation.manage_customer_visits",
            "annotation.manage_project_customers",
        )
        authorization = authorization or project_authorization_summary(
            actor, permission_codes=source_codes, check_trial_role=True
        )
        scopes = authorization["scopes"]
        person_id = person_id if person_id is not None else active_person_id(actor)
        view = scopes["annotation.view_project"] != "none"
        change = scopes["annotation.change_project"] != "none" and view
        own = bool(person_id) and scopes["annotation.view_project"] in {"all", "self"}
        manager = actor.is_active and scopes["annotation.manage_all_projects"] != "none"
        operations = {code: False for code in catalog}
        people = actor.is_active and actor.has_perm("hr.manage_people")
        assignment = actor.is_active and actor.has_perm("hr.manage_assignment")
        organization = actor.is_active and actor.has_perm("organization.manage_structure")
        for code in ("view_people", "create_person", "edit_person", "set_person_status"):
            operations["hr." + code] = people
        for code in ("view_assignment_history", "change_primary_assignment"):
            operations["hr." + code] = assignment
        for code in (
            "view_departments",
            "create_department",
            "edit_department",
            "reparent_department",
            "set_department_status",
            "view_positions",
            "create_position",
            "edit_position",
            "set_position_status",
        ):
            operations["organization." + code] = (
                organization or assignment
                if code in {"view_departments", "view_positions"}
                else organization
            )
        for code in ("view_project", "view_project_history", "view_application", "view_trial"):
            operations["annotation." + code] = view
        operations["annotation.view_available_requirements"] = bool(person_id) and view
        for code in (
            "claim_requirement",
            "edit_application",
            "submit_application",
            "withdraw_application",
        ):
            operations["annotation." + code] = own
        for code in (
            "update_project_progress",
            "complete_trial_retrospective",
            "request_trial_recommendation",
            "request_trial_secondment",
            "request_trial_recruitment",
        ):
            operations["annotation." + code] = change
        for code in (
            "view_all_requirements",
            "create_requirement",
            "edit_requirement",
            "submit_requirement",
            "force_withdraw_application",
        ):
            operations["annotation." + code] = manager
        for code in (
            "edit_project_basics",
            "reassign_project",
            "start_trial_retrospective",
        ):
            operations["annotation." + code] = manager and change
        for code in ("record_trial_result", "correct_trial_result"):
            operations["annotation." + code] = change and authorization["pmo_member"]
        for code in ("approve_application", "return_application"):
            operations["annotation." + code] = authorization["reviewer_eligible"]
        operations["annotation.direct_create_project"] = bool(authorization["direct_eligibility"])
        creation_scope = scopes.get("annotation.create_subproject")
        if creation_scope is None:
            creation_scope = project_authorization_summary(
                actor, permission_codes=("annotation.create_subproject",)
            )["scopes"].get("annotation.create_subproject")
        operations["annotation.create_subproject"] = (
            bool(person_id) and own and creation_scope in {"self", "all", "all_except_self"}
        )
        from .settlement_access import operation_capability_scopes

        operations.update(
            {
                code: bool(allowed)
                for code, allowed in operation_capability_scopes(
                    actor,
                    # Ledger reads lost their 查看项目 dependency (FIN-019) but keep their
                    # legacy settlement mapping, so they stay in this adapter-owned list.
                    [
                        code
                        for code in catalog
                        if business_permission_dependencies(code)
                        or settlement_ledger_operation(code)
                    ],
                    authorization=authorization,
                ).items()
            }
        )
        for code in (
            "annotation.manage_customers",
            "annotation.view_quotation",
            "annotation.change_quotation",
            "annotation.review_quotation",
        ):
            codes = (code, *business_permission_dependencies(code))
            scope_owners = {
                "all": {"self", "other"},
                "self": {"self"},
                "all_except_self": {"other"},
                "none": set(),
            }
            allowed = {"self", "other"}
            for required in codes:
                allowed &= scope_owners[scopes[required]]
            operations[code] = bool(allowed) and (code != "annotation.review_quotation" or manager)
        finance_view = actor.is_active and actor.has_perm("integration.view_finance_approval")
        operations["integration.view_finance_approval"] = finance_view
        operations["integration.read_finance_approval"] = finance_view and actor.has_perm(
            "integration.read_finance_approval"
        )
        for code in ("iam.manage_person_links", "iam.view_permission_management"):
            operations[code] = actor.is_active and actor.has_perm(code)
        operations["audit.view_auditevent"] = actor.is_active and actor.has_perm(
            "audit.view_auditevent"
        )
        operations["audit.view_all_audit_events"] = operations[
            "audit.view_auditevent"
        ] and actor.has_perm("audit.view_all_audit_events")
        from .output_sources import _scope

        source_scopes = (
            scopes
            if all(code in scopes for code in source_codes)
            else project_authorization_summary(actor, permission_codes=source_codes)["scopes"]
        )
        incentive_owners = {
            "all": {"self", "other"},
            "self": {"self"},
            "all_except_self": {"other"},
            "none": set(),
        }
        incentive_view = (
            incentive_owners[source_scopes["annotation.view_project"]]
            & incentive_owners[source_scopes["annotation.view_project_incentive_plans"]]
        )
        operations["annotation.view_project_incentive_plans"] = bool(incentive_view)
        operations["annotation.view_project_incentive_sensitive_attachments"] = bool(
            incentive_view
            & incentive_owners[
                source_scopes["annotation.view_project_incentive_sensitive_attachments"]
            ]
        )
        for code in (
            "annotation.link_project_incentive_plans",
            "integration.manage_project_incentive_sync",
            "integration.retry_project_incentive_sync",
        ):
            operations[code] = source_scopes[code] == "all"
        for code in (
            "view_customer_contacts",
            "manage_customer_contacts",
            "view_customer_visits",
            "manage_customer_visits",
            "manage_project_customers",
        ):
            operations["annotation." + code] = source_scopes["annotation." + code] == "all"
        operations["annotation.manage_customer_contacts"] &= operations[
            "annotation.view_customer_contacts"
        ]
        operations["annotation.manage_customer_visits"] &= operations[
            "annotation.view_customer_visits"
        ]
        operations["annotation.view_project_output_configuration"] = (
            _scope(actor, authorization=source_scopes, granular=False) != "none"
        )
        operations["annotation.manage_project_output_configuration"] = (
            _scope(actor, write=True, authorization=source_scopes, granular=False) != "none"
        )
        from .output_access import output_scope

        output_authorization = {"scopes": source_scopes, "granular": False, "person_id": person_id}
        operations["annotation.view_project_output"] = (
            output_scope(actor, authorization=output_authorization)[0] != "none"
        )
        operations["annotation.sync_project_output"] = (
            output_scope(actor, sync=True, authorization=output_authorization)[0] != "none"
        )
        operations["annotation.manage_external_people"] = (
            source_scopes.get("annotation.manage_external_people", "none") == "all"
        )
        operations["annotation.configure_output_person_types"] = (
            source_scopes.get("annotation.configure_output_person_types", "none") == "all"
        )
        operations["annotation.review_project_output_backfill"] = source_scopes.get(
            "annotation.review_project_output_backfill", "none"
        ) != "none" or bool(authorization["reviewer_eligible"] and manager)
        operations["annotation.bypass_project_output_backfill"] = (
            source_scopes.get("annotation.bypass_project_output_backfill", "none") != "none"
        )
        for code in (
            "annotation.view_monthly_attendance",
            "annotation.submit_monthly_attendance",
            "annotation.review_monthly_attendance",
        ):
            operations[code] = source_scopes.get(code, "none") != "none"
        operations["integration.configure_project_groups"] = (
            source_scopes.get("integration.configure_project_groups") == "all"
        )
        operations["hr.configure_project_training"] = actor.is_active and actor.has_perm(
            "hr.configure_project_training"
        )
        for code in (
            "approval.configure_project_approval",
            "approval.reassign_project_approval",
            "annotation.bypass_quotation_review",
        ):
            operations[code] = scopes.get(code, "none") != "none"
        for code in (
            "view_customers",
            "create_customer",
            "edit_customer",
            "set_customer_status",
            "delete_customer",
        ):
            operations["annotation." + code] = operations["annotation.manage_customers"]
        operations["annotation.view_external_people"] = view
        for code in ("verify_external_person", "merge_external_people", "split_external_person"):
            operations["annotation." + code] = operations["annotation.manage_external_people"]
        operations["organization.manage_operating_calendar"] = (
            scopes.get("annotation.manage_operating_sources") == "all"
        )
        operations.update(cash_operation_capabilities(scopes, granular=False))
        return operations
    authorization = authorization or project_authorization_summary(
        actor, granular=True, check_trial_role=True
    )
    scopes = authorization["scopes"]
    owners = {
        "all": {"self", "other"},
        "self": {"self"},
        "all_except_self": {"other"},
        "none": set(),
        # 这里只决定功能入口可见性；局部 HR/组织对象由所属域的结构化范围过滤。
        "restricted": {"self", "other"},
    }
    from modules.iam.services import (
        APPLICATION_OPERATIONS,
        application_entry_allowed,
        application_scope_allows,
    )

    application_context = authorization.get(
        "application_context", {"person_id": None, "operations": {}}
    )

    def _code_owners(permission_code):
        if permission_code not in APPLICATION_OPERATIONS:
            return owners[scopes[permission_code]]
        ctx_person = application_context.get("person_id")
        resolved = set()
        if ctx_person is not None and application_scope_allows(
            application_context, permission_code, owner_person_id=ctx_person, assigned=False
        ):
            resolved.add("self")
        other_owner = -1 if ctx_person != -1 else -2
        if application_scope_allows(
            application_context, permission_code, owner_person_id=other_owner, assigned=False
        ):
            resolved.add("other")
        return resolved

    operations = {}
    for code, definition in catalog.items():
        allowed = _code_owners(code).copy()
        dependencies = list(business_permission_dependencies(code))
        if definition.object == "project" and code != "annotation.view_project":
            dependencies = ["annotation.view_project"]
        elif definition.object == "application" and code != "annotation.view_application":
            dependencies = ["annotation.view_application"]
        elif definition.object == "trial":
            dependencies = ["annotation.view_project"]
            if code != "annotation.view_trial":
                dependencies.append("annotation.view_trial")
        elif code in {"annotation.edit_requirement", "annotation.submit_requirement"}:
            dependencies = ["annotation.view_all_requirements"]
        elif code in {"hr.edit_person", "hr.set_person_status"}:
            dependencies = ["hr.view_people"]
        elif code in {
            "organization.edit_department",
            "organization.reparent_department",
            "organization.set_department_status",
        }:
            dependencies = ["organization.view_departments"]
        elif code in {"organization.edit_position", "organization.set_position_status"}:
            dependencies = ["organization.view_positions"]
        for dependency in dependencies:
            allowed &= _code_owners(dependency)
        operations[code] = bool(allowed)
    for code in ("annotation.approve_application", "annotation.return_application"):
        operations[code] &= authorization["reviewer_eligible"]
    for code in ("annotation.record_trial_result", "annotation.correct_trial_result"):
        operations[code] &= authorization["pmo_member"]
    # Assignment scopes cannot be flattened into owner-only scopes. This only
    # enables an entry; application_operation rechecks the concrete pending task.
    for code in (
        "annotation.view_application",
        "annotation.approve_application",
        "annotation.return_application",
    ):
        rows = application_context["operations"]
        conditional = any(
            s["scope"] == "assigned"
            for key in ("annotation.view_application", code)
            for effect in ("allows", "denies")
            for s in rows.get(key, {}).get(effect, [])
        )
        if conditional:
            assigned_grant = any(
                s["scope"] == "assigned"
                for key in ("annotation.view_application", code)
                for s in rows.get(key, {}).get("allows", [])
            )
            operations[code] = application_entry_allowed(application_context, code) and (
                code == "annotation.view_application"
                or authorization["reviewer_eligible"]
                or assigned_grant
            )
    operations["annotation.direct_create_project"] &= bool(authorization["direct_eligibility"])
    person_id = person_id if person_id is not None else active_person_id(actor)
    own_view_application = bool(person_id) and application_scope_allows(
        application_context,
        "annotation.view_application",
        owner_person_id=person_id,
        assigned=False,
    )

    for code in ("audit.view_auditevent", "audit.view_all_audit_events"):
        operations[code] = authorization["audit_scope"] != "none"
    operations["annotation.claim_requirement"] &= own_view_application and (
        operations["annotation.view_available_requirements"]
        or operations["annotation.view_all_requirements"]
    )
    operations["annotation.create_subproject"] &= (
        own_view_application
        and scopes["annotation.create_subproject"] in {"self", "all", "all_except_self"}
        and scopes["annotation.edit_application"] in {"self", "all"}
    )
    operations.update(cash_operation_capabilities(scopes, granular=True))
    return operations


@authorization_read_scope
def capabilities(actor):
    from modules.integration.services import contract_capabilities
    from modules.payroll.services import can_manage_position_costs, position_cost_capabilities

    from ..flow_revision import new_flow_revision
    from .pmo_initiation import pmo_initiation_allowed
    from .project_read_authorization import ProjectReadAuthorization

    granular = business_permissions_enabled()
    person_id = active_person_id(actor)
    authorization = project_authorization_summary(
        actor,
        granular=granular,
        check_trial_role=True,
        permission_codes=(
            "annotation.assign_application_pm",
            "annotation.create_subproject",
            "integration.configure_project_groups",
            "annotation.view_project_output_configuration",
            "annotation.manage_project_output_configuration",
            "annotation.view_project_output",
            "annotation.sync_project_output",
            "annotation.review_project_output_backfill",
            "annotation.bypass_project_output_backfill",
            "annotation.view_monthly_attendance",
            "annotation.submit_monthly_attendance",
            "annotation.review_monthly_attendance",
            "annotation.view_customer_contacts",
            "annotation.manage_customer_contacts",
            "annotation.view_customer_visits",
            "annotation.manage_customer_visits",
            "annotation.manage_project_customers",
        ),
    )
    scopes = authorization["scopes"]
    view_projects = scopes["annotation.view_project"] != "none"
    view_settlement = scopes["annotation.view_settlement"] != "none" and view_projects
    result = {
        "position_costs": position_cost_capabilities(actor),
        "contracts": contract_capabilities(actor),
        "manage_position_costs": can_manage_position_costs(actor),
        "can_view_settlement": not granular and view_settlement,
        "can_manage_settlement": scopes["annotation.manage_settlement"] != "none"
        and view_settlement,
        "can_record_receipt": scopes["annotation.record_receipt"] != "none" and view_settlement,
        "can_direct_create_project": bool(authorization["direct_eligibility"]),
        "can_view_projects": view_projects,
        "can_edit_projects": scopes["annotation.change_project"] != "none" and view_projects,
        "manage_all_projects": actor.is_active
        and scopes["annotation.manage_all_projects"] != "none",
        "manage_customers": scopes["annotation.manage_customers"] != "none",
        "manage_people": actor.has_perm("hr.manage_people"),
        "manage_organization": actor.has_perm("organization.manage_structure"),
        "manage_assignments": actor.has_perm("hr.manage_assignment"),
        "manage_directory_sync": directory_sync_eligible(
            actor, scopes=scopes if granular else None
        ),
        "manage_person_links": actor.has_perm("iam.manage_person_links"),
        "view_permission_management": actor.is_active
        and (actor.is_superuser or actor.has_perm("iam.view_permission_management")),
        "manage_permission_management": actor.is_active and actor.is_superuser,
        "person_id": person_id,
    }
    from ..flow_revision import unified_initiation_enabled

    result["flow_revision"] = new_flow_revision()
    result["unified_initiation_enabled"] = unified_initiation_enabled()
    result["can_view_own_project_notifications"] = bool(
        result["person_id"]
        and scopes["annotation.view_project"] in {"all", "self"}
        and Project.objects.filter(
            flow_revision__gte=7, pm_id=result["person_id"], is_legacy=False
        ).exists()
    )
    result["permissions_mode"] = "GRANULAR" if granular else "LEGACY"
    result["operations"] = operation_capabilities(
        actor, authorization=authorization, person_id=person_id
    )
    from modules.hr.services import onboarding_page_capabilities
    from modules.integration.services import candidate_sync_capabilities
    from modules.payroll.services import payroll_foundation_capabilities

    result["operations"].update(onboarding_page_capabilities(actor))
    result["operations"].update(candidate_sync_capabilities(actor))
    result["operations"].update(payroll_foundation_capabilities(actor))
    result["operations"]["iam.view_system_status"] = can_view_system_status(actor)
    from modules.iam.services import can_diagnose_object_permissions

    result["operations"]["iam.diagnose_object_permissions"] = can_diagnose_object_permissions(actor)
    from .project_signing_management import can_manage_project_signing, signing_scope_owners

    signing_auth = ProjectReadAuthorization(
        actor, snapshot={**authorization, "granular": granular, "person_id": person_id}
    )
    result["can_manage_project_signing"] = can_manage_project_signing(
        actor, authorization=signing_auth
    )
    result["operations"]["annotation.manage_project_signing"] = result["can_manage_project_signing"]
    result["operations"]["annotation.view_project_signing"] = bool(
        signing_scope_owners(actor, authorization=signing_auth)
    )
    result["operations"]["annotation.assign_application_pm"] = pmo_initiation_allowed(
        actor,
        authorization=ProjectReadAuthorization(
            actor, snapshot={**authorization, "granular": granular, "person_id": person_id}
        ),
    )
    result["can_pmo_ordinary_initiate"] = (
        new_flow_revision() < 7 or result["unified_initiation_enabled"]
    ) and result["operations"]["annotation.assign_application_pm"]
    if new_flow_revision() < 7:
        result["operations"]["annotation.create_subproject"] &= (
            result["operations"]["annotation.assign_application_pm"]
            and scopes.get("annotation.view_quotation", "none") != "none"
            and scopes.get("annotation.change_quotation", "none") != "none"
        )
    elif not result["operations"]["annotation.assign_application_pm"]:
        result["operations"]["annotation.create_subproject"] &= scopes.get(
            "annotation.create_subproject"
        ) in {"self", "all"}
    if granular:
        result["manage_customers"] = result["operations"]["annotation.manage_customers"]
        result["manage_person_links"] = result["operations"]["iam.manage_person_links"]
        result["view_permission_management"] = result["operations"][
            "iam.view_permission_management"
        ]
        result["can_view_projects"] = scopes["annotation.view_project"] != "none"
        from .member_permissions import member_permissions_by_project

        member_grants = member_permissions_by_project(actor)
        result["can_initiate_member_acceptance"] = any(
            "acceptance" in keys for keys in member_grants.values()
        )
        result["can_view_member_trials"] = any(
            {"trial_read", "trial_review"} & keys for keys in member_grants.values()
        )
        if not result["can_view_projects"]:
            result["can_view_projects"] = any(
                "project_read" in keys for keys in member_grants.values()
            )
            result["operations"]["annotation.view_project"] = result["can_view_projects"]
        result["can_edit_projects"] = any(
            result["operations"]["annotation." + op]
            for op in ("edit_project_basics", "update_project_progress")
        )
        result["can_direct_create_project"] = result["operations"][
            "annotation.direct_create_project"
        ]
    result["can_direct_create_project"] &= (
        new_flow_revision() < 7 or result["can_pmo_ordinary_initiate"]
    )
    from .finance_capabilities import finance_capabilities

    return finance_capabilities(actor, result, scopes=scopes)


def visible_projects(actor, *, authorization=None, include_members=False):
    if not actor.is_active:
        raise PermissionDenied
    rows = Project.objects.filter(is_legacy=False)
    scope = (
        authorization.scopes.get("annotation.view_project", "none")
        if authorization
        else (
            business_permission_scope
            if business_permissions_enabled()
            else project_permission_scope
        )(actor, "annotation.view_project")
    )
    if scope == "all":
        return rows
    member_filter = Q(pk__in=[])
    if include_members:
        from .project_read_authorization import ProjectReadAuthorization

        authorization = authorization or ProjectReadAuthorization(actor)
        memberships = authorization.member_permissions(actor)
        member_filter = Q(pk__in=[pk for pk, keys in memberships.items() if "project_read" in keys])
        if scope == "none" and memberships:
            return rows.filter(member_filter)
    if scope == "none":
        raise PermissionDenied
    person_id = authorization.person_id if authorization else active_person_id(actor)
    if scope == "all_except_self":
        return rows.filter(~Q(pm_id=person_id) | member_filter) if person_id else rows
    return rows.filter(Q(pm_id=person_id) | member_filter) if person_id else rows.none()


def with_project_relations(rows):
    return (
        rows.select_related("customer", "requirement", "pm", "parent", "deputy_pm", "mentor_pm")
        .annotate(
            _trial_status=F("trial__status"),
            _trial_failure_category=F("trial__failure_category"),
        )
        .prefetch_related("role_assignments__person")
    )


def project_for_actor(
    actor,
    project_id,
    *,
    lock=False,
    no_key=False,
    authorization=None,
    include_members=False,
    with_relations=False,
):
    if lock:
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
        # Write-side authorization must be evaluated after acquiring the lock.
        authorization = None
    if include_members:
        if not actor.is_active:
            raise PermissionDenied
        from django.http import Http404

        from .project_read_authorization import (
            ProjectReadAuthorization,
            member_permissions_for_project,
        )

        rows = Project.objects.filter(is_legacy=False)
        scope = (
            authorization.scopes.get("annotation.view_project", "none")
            if authorization
            else (
                business_permission_scope
                if business_permissions_enabled()
                else project_permission_scope
            )(actor, "annotation.view_project")
        )
        if scope != "all":
            authorization = authorization or ProjectReadAuthorization(actor)
            member_allowed = "project_read" in member_permissions_for_project(
                authorization, actor, project_id
            )
            if scope == "none":
                if not member_allowed:
                    if authorization.member_permissions(actor):
                        raise Http404
                    raise PermissionDenied
            elif not member_allowed:
                person_id = authorization.person_id
                if scope == "all_except_self":
                    rows = rows.exclude(pm_id=person_id) if person_id else rows
                else:
                    rows = rows.filter(pm_id=person_id) if person_id else rows.none()
    else:
        rows = visible_projects(actor, authorization=authorization, include_members=False)
    if lock:
        rows = rows.select_for_update(no_key=no_key)
    elif with_relations:
        rows = with_project_relations(rows).select_related("manual_closure__history")
    return get_object_or_404(rows, pk=project_id)


def check_version(project, version):
    if project.is_legacy or project.status in TERMINAL_PROJECT_STATUSES:
        raise HttpError(409, "历史未回填或已作废记录不可操作")
    if project.version != version:
        raise HttpError(409, "记录已更新，请刷新后重试")


def check_dates(start, end):
    if start and end and end < start:
        raise HttpError(422, "结束日期不能早于开始日期")


def check_url(url):
    if not url:
        return
    try:
        URLValidator(schemes=["https", "http"])(url)
    except ValidationError:
        raise HttpError(422, "文档链接须为有效 HTTP(S) 地址") from None


def search_projects(query, search):
    return query.filter(Q(project_name__icontains=search) | Q(project_code__icontains=search))


def filter_project_list_search(rows, search, *, actor=None, authorization=None):
    term = search.strip()
    if not term:
        return rows
    parent_match = Q(parent__project_name__icontains=term)
    if authorization and authorization.member_permissions(actor):
        # Ordinary project readers retain the prior parent-label search. Membership-only
        # readers can search a parent name only if they can open the parent itself.
        reachable = visible_projects(actor, authorization=authorization, include_members=True)
        scope = authorization.scopes.get("annotation.view_project", "none")
        if scope != "all":
            allowed = Q(parent_id__in=reachable.values("pk"))
            if scope == "self" and authorization.person_id:
                allowed |= Q(pm_id=authorization.person_id)
            elif scope == "all_except_self":
                allowed |= ~Q(pm_id=authorization.person_id)
            parent_match &= allowed
    matching = (
        Q(project_name__icontains=term)
        | Q(project_code__icontains=term)
        | Q(customer__customer_name__icontains=term)
        | Q(pm__name__icontains=term)
        | parent_match
        | Q(requirement__name__icontains=term)
    )
    if term.isdecimal() and len(term) < 19:
        matching |= Q(requirement_id=int(term))
    return rows.filter(matching)


def project_snapshot(project):
    fields = (
        "project_type",
        "project_name",
        "terminal",
        "project_tag",
        "deputy_pm_id",
        "mentor_pm_id",
        "project_code",
        "requirement_id",
        "purpose",
        "customer_id",
        "parent_id",
        "pm_id",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "risk_level",
        "quoted_efficiency",
        "started_on",
        "ended_on",
        "status",
        "version",
    )
    result = {field: getattr(project, field) for field in fields}
    from ..project_roles import assignment_people

    result.update(assignment_people(project))
    for role in ("deputy_pm", "mentor_pm"):
        person = getattr(project, role)
        result[f"{role}_name"] = person.name if person else ""
    return result


def project_result(
    actor, project, *, authorization=None, signing_summaries=None, quotation_summaries=None
):
    from functools import partial

    from .delivery import execution_plan, lifecycle_actions, project_progress
    from .project_read_authorization import (
        ProjectReadAuthorization,
        member_permissions_for_project,
        preload_member_permissions,
    )
    from .project_signing import project_quotation_summaries, project_signing_summaries
    from .settlement_access import operation_allowed as check_operation

    # This is a response projection; default write callers need a fresh post-mutation read.
    authorization = authorization if authorization is not None else ProjectReadAuthorization(actor)
    operation_allowed = partial(check_operation, authorization=authorization)
    operation = partial(project_operation, authorization=authorization)
    permitted = authorization.has_permission if authorization else project_has_permission
    granular = authorization.granular if authorization else business_permissions_enabled()

    result = project_snapshot(project)
    if project.parent_id:
        preload_member_permissions(authorization, actor, (project.pk, project.parent_id))
    member_actions = member_permissions_for_project(authorization, actor, project.pk)
    result["member_actions"] = sorted(member_actions)
    from .member_permissions import can_manage_member_permissions
    from .output_access import output_project_allowed

    if member_actions:
        result["can_view_full_output"] = output_project_allowed(
            actor,
            project,
            authorization={
                "granular": granular,
                "person_id": authorization.person_id,
                "scopes": authorization.scopes,
                "pa_read_projects": {project.pk} if "output_read" in member_actions else set(),
            },
        )

    result["can_manage_member_permissions"] = bool(
        granular
        and authorization.person_id == project.pm_id
        and can_manage_member_permissions(actor, project, authorization=authorization)
    )
    from .customer_contacts import project_customer_projection

    result.update(project_customer_projection(project))
    if quotation_summaries is None:
        quotation_summaries = project_quotation_summaries(
            actor, [project], authorization=authorization
        )
    if signing_summaries is None:
        signing_summaries = project_signing_summaries(
            actor, [project], authorization=authorization, quotation_summaries=quotation_summaries
        )
    result["signing_summary"] = signing_summaries[project.pk]
    result["quotation_summary"] = quotation_summaries[project.pk]
    # Readable by anyone who may open the project, unlike the finance-gated price; shown only
    # while the effective quote is 计件 (the summaries batch records that per project).
    result["quoted_efficiency_visible"] = is_piecework_project(project)
    if not result["quoted_efficiency_visible"]:
        result["quoted_efficiency"] = None
    progress = project_progress(actor, project, authorization=authorization)
    if progress["overdue_amount"] is not None:
        progress["overdue_amount"] = str(progress["overdue_amount"])
    result.update(progress)
    result["lifecycle_actions"] = lifecycle_actions(actor, project, authorization=authorization)
    result["execution_plan"] = execution_plan(project)
    from .acceptance_eligibility import can_create_acceptance

    result["can_create_acceptance"] = can_create_acceptance(
        actor, project, authorization=authorization
    )
    result["can_request_execution_recruitment"] = False
    result["can_retry_execution_recruitment"] = False
    for read in (
        "acceptance",
        "settlement_summary",
        "settlement_invoice",
        "settlement_receipt",
        "settlement_receivable",
    ):
        result["can_view_" + read] = operation_allowed(actor, project, "annotation.view_" + read)
    result.pop("parent_id")
    mutable = project.status not in TERMINAL_PROJECT_STATUSES and not project.is_legacy
    pmo = manages_projects(actor, authorization=authorization)
    can_edit = mutable and permitted(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    )
    result.update(
        requires_trial=project.requires_trial,
        quotation_timing=project.quotation_timing,
        pending_deferred_price=getattr(project, "pending_deferred_price", False),
        editable_fields=editable_project_fields(actor, project, authorization),
        project_origin=project.project_origin,
        historical_import_metadata=project.historical_import_metadata,
        commercial_workflow_version=project.commercial_workflow_version,
        flow_revision=project.flow_revision,
        first_started_at=project.first_started_at,
        can_view_finance=permitted(
            actor, "annotation.view_settlement", owner_person_id=project.pm_id
        ),
        project_id=project.pk,
        requirement_name=project.requirement.name if project.requirement_id else "",
        requirement_code=project.requirement.requirement_code if project.requirement_id else None,
        non_applicable_stages=(
            ["TRIAL"]
            if project.requires_trial is False
            else ["REQUIREMENT", "TRIAL", "QUOTATION_REVIEW"]
            if project.project_type == "SUBPROJECT" and project.requires_trial is None
            else []
        ),
        customer_name=project.customer.customer_name,
        pm_name=project.pm.name,
        parent={
            "project_id": project.parent_id
            if not project.parent.is_legacy
            and (
                permitted(actor, "annotation.view_project", owner_person_id=project.parent.pm_id)
                or "project_read"
                in member_permissions_for_project(authorization, actor, project.parent_id)
            )
            else None,
            "project_code": project.parent.project_code,
            "project_name": project.parent.project_name,
        }
        if project.parent_id
        else None,
        created_at=project.created_at,
        updated_at=project.updated_at,
        can_edit=mutable
        and permitted(actor, "annotation.change_project", owner_person_id=project.pm_id),
        can_reassign=can_edit and pmo,
        can_manual_close=False,
        can_void=False,
    )
    result.update(
        can_view_history=operation(actor, project, "view_project_history"),
        can_view_trial=operation(actor, project, "view_trial")
        if granular
        else permitted(actor, "annotation.view_project", owner_person_id=project.pm_id),
        can_edit_basics=mutable and operation(actor, project, "edit_project_basics"),
        can_update_progress=mutable and operation(actor, project, "update_project_progress"),
    )
    if granular:
        result.update(
            can_view_finance=result["can_view_settlement_summary"],
            can_edit=result["can_edit_basics"] or result["can_update_progress"],
            can_reassign=mutable and operation(actor, project, "reassign_project"),
            can_void=False,
        )
    result["trial_status"] = None
    if project.requires_trial is False or (
        project.project_type == "SUBPROJECT" and project.requires_trial is None
    ):
        result["can_view_trial"] = False
    elif (
        result["can_view_trial"]
        or "trial_read" in member_actions
        or "trial_review" in member_actions
    ):
        from .trial_failures import EXTERNAL

        if hasattr(project, "_trial_status"):
            status, category = project._trial_status, project._trial_failure_category
        else:
            trial = getattr(project, "trial", None)
            status, category = (trial.status, trial.failure_category) if trial else (None, None)
        # Review-only access ends with the pending review, as in trials._pending_reviews.
        pending_review = (
            status == "RETROSPECTIVE"
            and category != EXTERNAL
            and (
                project.status == "RETROSPECTIVE"
                or (project.status == "TRIAL_FAILED" and project.flow_revision != 7)
            )
        )
        result["can_view_trial"] = (
            result["can_view_trial"] or "trial_read" in member_actions or pending_review
        )
        if result["can_view_trial"]:
            result["trial_status"] = status
    if member_actions and not permitted(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    ):
        result["member_only_read"] = True
        # Unstructured import evidence and source documents have no field-level projection.
        result["historical_import_metadata"] = {}
        if "management_link" not in member_actions:
            result["management_document_url"] = ""
        result["company_snapshot"] = None
        if result["parent"] and result["parent"]["project_id"] is None:
            result["parent"] = None
    return result
