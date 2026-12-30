"""Explicit, fail-closed conversion. No startup hook or migration applies grants.

Source scopes are copied, never collapsed into an effective person snapshot. The
finite supported mappings distribute over unions; combinations needing a policy
expression (notably manage denies) are deliberately blocked for manual resolution.
"""

import hashlib
import json
from datetime import datetime, time, timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.payroll_permissions import COMPLETION_CODES
from erp_server.person_sensitive_permissions import PERSON_SENSITIVE_CODES
from erp_server.project_member_catalog import DELEGATION_PERMISSIONS
from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.organization.models import Organization, Position
from modules.organization.services import lock_structure_mutation

from ..finance_field_catalog import FINANCE_PERMISSION_CODES
from ..models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    FeishuIdentity,
    IntegrationAuthorityGrant,
    LoginGrant,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
    UserPersonLink,
)
from ..permission_catalog import BUSINESS_CATALOG, SYNC_OPERATIONS, business_permission_dependencies
from ..permission_refinements import REFINED_DEFINITIONS
from .authorization import (
    active,
    code,
    current_assignment,
    encode,
    evaluation_context,
    explanation,
    legacy_permissions_by_user,
    revision,
)
from .business_authorization import (
    business_explanation,
    business_permissions_enabled,
    interactive_user,
)

SALT = "iam.permission-conversion.v1"
VIEW = "annotation.view_project"
CHANGE = "annotation.change_project"
MANAGE = "annotation.manage_all_projects"
DIRECT = "annotation.direct_create_project"
NEW_VIEW_ACTIONS = ("annotation.view_acceptance", "annotation.view_acceptance_history")
NEW_CHANGE_ACTIONS = (
    "annotation.manage_project_output_configuration",
    "annotation.request_execution_recruitment",
    "annotation.retry_execution_recruitment",
    "annotation.withdraw_acceptance",
    "annotation.pause_project_execution",
    "annotation.resume_project_execution",
    "annotation.create_acceptance",
    "annotation.edit_acceptance",
    "annotation.submit_acceptance",
)
NEW_MANAGER_ACTIONS = (
    "annotation.retry_acceptance_billing",
    "annotation.approve_acceptance",
    "annotation.return_acceptance",
)
FINANCIAL_MAPPINGS = {
    "annotation.view_settlement": (
        "annotation.view_settlement_summary",
        "annotation.view_settlement_invoice",
        "annotation.view_settlement_receipt",
        "annotation.view_settlement_receivable",
    ),
    "annotation.manage_settlement": (
        "annotation.create_settlement_invoice",
        "annotation.reverse_settlement_invoice",
    ),
    "annotation.record_receipt": (
        "annotation.create_settlement_receipt",
        "annotation.allocate_settlement_receipt",
        "annotation.reverse_settlement_receipt",
        "annotation.reverse_settlement_allocation",
    ),
}
VIEW_ACTIONS = (
    VIEW,
    "annotation.view_project_history",
    "annotation.view_application",
    "annotation.view_trial",
) + NEW_VIEW_ACTIONS
OWN_ACTIONS = (
    "annotation.claim_requirement",
    "annotation.edit_application",
    "annotation.submit_application",
    "annotation.withdraw_application",
)
CHANGE_ACTIONS = (
    "annotation.update_project_progress",
    "annotation.record_trial_result",
    "annotation.complete_trial_retrospective",
    "annotation.request_trial_recommendation",
    "annotation.request_trial_secondment",
    "annotation.request_trial_recruitment",
) + NEW_CHANGE_ACTIONS
MANAGE_ACTIONS = (
    "annotation.view_project_notifications",
    "annotation.view_all_requirements",
    "annotation.create_requirement",
    "annotation.edit_requirement",
    "annotation.submit_requirement",
    "annotation.force_withdraw_application",
    "annotation.edit_project_basics",
    "annotation.reassign_project",
    "annotation.start_trial_retrospective",
    "annotation.correct_trial_result",
    "annotation.approve_application",
    "annotation.return_application",
) + NEW_MANAGER_ACTIONS
CHANGE_DEPENDENT = (
    "annotation.edit_project_basics",
    "annotation.reassign_project",
    "annotation.start_trial_retrospective",
    "annotation.correct_trial_result",
) + NEW_MANAGER_ACTIONS
# 旧运行时的验收内部审核/退回除 manage+change+view 外，还要求当前 PMO 审核策略
# 角色资格，因此不随 manage 来源复制，而由策略角色绑定单独复制，再经比较校验交集。
ACCEPTANCE_REVIEW_ACTIONS = ("annotation.approve_acceptance", "annotation.return_acceptance")
POLICY_REVIEW_SOURCE = "policy_binding"
DJANGO_ACTIONS = {
    "hr.view_onboardingmaterialintake": ("hr.review_onboarding_materials",),
    "hr.issue_onboarding_material_links": ("hr.issue_onboarding_material_links",),
    "hr.view_employmentcontract": ("hr.view_employmentcontract",),
    "hr.add_employmentcontract": ("hr.add_employmentcontract",),
    "hr.change_employmentcontract": ("hr.change_employmentcontract",),
    "hr.view_employmentcontract_original": ("hr.view_employmentcontract_original",),
    "hr.export_employmentcontracts": ("hr.export_employmentcontracts",),
    "iam.manage_person_links": ("iam.manage_person_links",),
    "iam.view_permission_management": ("iam.view_permission_management",),
    "audit.view_auditevent": ("audit.view_auditevent",),
    "audit.view_all_audit_events": ("audit.view_all_audit_events",),
    "hr.manage_people": (
        "hr.view_people",
        "hr.view_people_dashboard",
        "hr.create_person",
        "hr.edit_person",
        "hr.set_person_status",
        "hr.view_onboarding_candidates",
        "hr.assess_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.view_onboarding_cases",
        "hr.manage_onboarding_cases",
    ),
    "hr.manage_assignment": (
        "hr.view_assignment_history",
        "hr.change_primary_assignment",
        "organization.view_departments",
        "organization.view_positions",
    ),
    "organization.manage_structure": (
        "organization.view_departments",
        "organization.create_department",
        "organization.edit_department",
        "organization.reparent_department",
        "organization.set_department_status",
        "organization.view_positions",
        "organization.create_position",
        "organization.edit_position",
        "organization.set_position_status",
    ),
}
RETAINED_PROJECT_CODES = {
    "annotation.manage_billing_applications",
    "annotation.manage_external_people",
    "annotation.request_quotation_amendment",
    "annotation.review_quotation_amendment",
    "annotation.apply_quotation_amendment",
    "annotation.adjust_quotation_history",
    "annotation.resolve_quotation_adjustment",
    "annotation.manage_customers",
    "annotation.view_quotation",
    "annotation.change_quotation",
    "annotation.review_quotation",
}
PROJECT_CODES = {VIEW, CHANGE, MANAGE, DIRECT, *FINANCIAL_MAPPINGS, *RETAINED_PROJECT_CODES}

# This version certifies the implemented legacy mappings AND domain comparisons,
# independently of the runtime callers' catalogue integration status. Extend only
# when both conversion paths really cover the additional operations.
CONVERTER_COVERAGE_VERSION = "manual-project-close.v33"
# 公司维护没有对应旧权限，必须独立授予，禁止加入旧管理权限扩展。
MANUAL_ONLY_OPERATIONS = (
    COMPLETION_CODES
    | frozenset(code for code, *_ in REFINED_DEFINITIONS)
    | frozenset("annotation." + code for code, _ in DELEGATION_PERMISSIONS)
    | FINANCE_PERMISSION_CODES
    | PERSON_SENSITIVE_CODES
    | frozenset(
        {
            "iam.view_system_status",
            "hr.correct_onboarding_material_contacts",
            "hr.correct_onboarding_material_education",
            "hr.correct_onboarding_material_attachments",
            "hr.correct_onboarding_material_personal",
            "hr.correct_onboarding_material_bank",
            "hr.view_training_subsidy_amount",
            "hr.provision_onboarding_accounts",
            "hr.configure_project_training",
            "hr.review_training_checkout",
            "hr.sync_person_attendance",
            "hr.import_assignment_history",
            "hr.maintain_monthly_cost_label",
            "hr.view_contract_templates",
            "hr.manage_contract_templates",
            "hr.dispatch_contracts",
            "hr.view_certificate_templates",
            "hr.manage_certificate_templates",
            "hr.issue_certificates",
            "hr.manage_school_documents",
            # 薪资体系一期独立权限：严禁由旧人事/财务/项目角色自动扩展。
            "payroll.view_payroll_entities",
            "payroll.manage_payroll_entities",
            "payroll.view_salary_profiles",
            "payroll.manage_salary_profiles",
            "payroll.change_payroll_bank_card",
            "payroll.manage_special_cost_plans",
            "payroll.export_sensitive_payroll",
            "payroll.view_monthly_salary_trial",
            "payroll.manage_monthly_salary_adjustments",
            "payroll.manage_statutory_imports",
            "payroll.confirm_statutory_imports",
            "payroll.view_attendance_fusion",
            "payroll.manage_attendance_fusion",
            "payroll.view_subsidy_ledgers",
            "payroll.manage_subsidy_ledgers",
            "payroll.view_commission_ledgers",
            "payroll.manage_commission_ledgers",
            "payroll.view_social_security",
            "payroll.manage_social_security",
            "payroll.view_cost_grade_standards",
            "payroll.manage_cost_grade_standards",
            "payroll.view_cost_grade_mappings",
            "payroll.publish_cost_grade_reevaluation",
            # These newer bank, personnel scheduling, recruitment, candidate sync,
            # and outing operations have no legacy permission source.
            "annotation.cancel_bank_imports",
            "annotation.import_bank_statements",
            "annotation.manage_bank_accounts",
            "annotation.manage_bank_transfers",
            "annotation.manage_banks",
            "annotation.match_bank_statements",
            "annotation.post_bank_statements",
            "annotation.reconcile_bank_accounts",
            "annotation.view_bank_accounts",
            "annotation.view_bank_sources",
            "annotation.change_personnel_schedule",
            "annotation.confirm_personnel_schedule",
            "annotation.extract_personnel_schedule",
            "annotation.leave_personnel_schedule",
            "annotation.read_personnel_schedule",
            "annotation.recheck_personnel_schedule",
            "annotation.release_personnel_schedule",
            "annotation.request_personnel_schedule",
            "annotation.return_personnel_schedule",
            "hr.assign_recruitment_request",
            "hr.correct_onboarding_training",
            "hr.retry_recruitment_request",
            "hr.review_recruitment_request",
            "hr.submit_recruitment_request",
            "hr.view_person_material_attachments",
            "hr.view_person_sensitive_profile",
            "hr.view_recruitment_requests",
            "integration.retry_candidate_sync",
            "integration.submit_outing_approval",
            "integration.supplement_candidates",
            "integration.sync_candidates",
            "integration.view_candidate_sync",
            "annotation.confirm_bank_opening",
            "annotation.view_project_incentive_plans",
            "annotation.view_project_incentive_sensitive_attachments",
            "annotation.link_project_incentive_plans",
            "integration.manage_project_incentive_sync",
            "integration.retry_project_incentive_sync",
            "annotation.configure_output_person_types",
            "annotation.view_customer_contacts",
            "annotation.manage_customer_contacts",
            "annotation.view_customer_visits",
            "annotation.manage_customer_visits",
            "annotation.manage_project_customers",
            "annotation.change_project_company",
            "annotation.reconcile_customer_companies",
            "annotation.view_part_time_settlements_all",
            "annotation.reveal_part_time_identity",
            "annotation.link_part_time_settlement_person",
            # These financial and contract operations have no legacy grant expansion.
            "payroll.view_position_costs",
            "payroll.view_current_position_costs",
            "payroll.create_position_costs",
            "payroll.change_position_costs",
            "payroll.maintain_cost_grade_rates",
            "payroll.delete_position_costs",
            "payroll.import_position_costs",
            "payroll.retry_position_cost_recalculation",
            "annotation.view_contracts",
            "integration.configure_contract_sources",
            "integration.delete_contract_sources",
            "integration.sync_contracts",
            "integration.retry_contract_sync",
            "integration.view_contract_sync",
            # Routing administration is explicit; bypass uses its separate reviewed converter.
            "approval.configure_project_approval",
            "approval.reassign_project_approval",
            "approval.view_project_team_history",
            "approval.view_hr_team_history",
            "approval.view_finance_team_history",
            "audit.view_businessoperation",
            "audit.export_businessoperation",
            "annotation.bypass_quotation_review",
            "annotation.assign_application_pm",
            "annotation.view_project_signing",
            "annotation.manage_project_signing",
            "annotation.create_subproject",
            "integration.configure_project_groups",
            "integration.configure_hr_approvals",
            "integration.view_finance_approval",
            "integration.read_finance_approval",
            "annotation.view_monthly_attendance",
            "annotation.submit_monthly_attendance",
            "annotation.review_monthly_attendance",
            "annotation.manage_attendance_scope",
            "annotation.view_attendance_month_summary",
            "annotation.reconcile_attendance_duplicates",
            "annotation.view_operating_reports",
            "annotation.submit_operating_reports",
            "annotation.comment_operating_reports",
            "annotation.view_operating_finance",
            "annotation.view_project_cost_details",
            "annotation.close_project_manually",
            "annotation.manage_operating_sources",
            "annotation.view_cash_journal",
            "annotation.manage_cash_journal",
            "annotation.view_project_output_configuration",
            "annotation.view_project_output",
            "annotation.sync_project_output",
            "annotation.review_project_output_backfill",
            "annotation.bypass_project_output_backfill",
            "organization.view_companies",
            "organization.create_company",
            "organization.edit_company",
            "organization.set_company_status",
            # 新增资源操作没有对应的历史权限，必须显式授予。
            # 旧 manage_structure 不能自动获得删除或工作地点维护能力。
            "organization.delete_department",
            "organization.delete_position",
            "organization.view_work_locations",
            "organization.create_work_location",
            "organization.edit_work_location",
            "organization.delete_work_location",
        }
    )
    | SYNC_OPERATIONS
)
IMPLEMENTED_CONVERSION_OPERATIONS = frozenset(
    (
        *VIEW_ACTIONS,
        *OWN_ACTIONS,
        *CHANGE_ACTIONS,
        *MANAGE_ACTIONS,
        "annotation.view_available_requirements",
        DIRECT,
        *RETAINED_PROJECT_CODES,
        *(operation for operations in DJANGO_ACTIONS.values() for operation in operations),
        *(operation for operations in FINANCIAL_MAPPINGS.values() for operation in operations),
    )
)


def converter_coverage():
    return {
        "version": CONVERTER_COVERAGE_VERSION,
        "implemented_operations": sorted(IMPLEMENTED_CONVERSION_OPERATIONS),
        "manual_only_operations": sorted(MANUAL_ONLY_OPERATIONS),
        "missing_operations": sorted(
            BUSINESS_CATALOG.keys() - IMPLEMENTED_CONVERSION_OPERATIONS - MANUAL_ONLY_OPERATIONS
        ),
    }


def require_admin(actor):
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    user = interactive_user(actor)
    if not user or not user.is_superuser:
        raise PermissionDenied
    return user


def configuration_models():
    return [
        AuthorizationRevision,
        BusinessPermissionCutover,
        Group,
        ContentType,
        Permission,
        Group.permissions.through,
        User.groups.through,
        User.user_permissions.through,
        RoleProfile,
        RoleProfile.permissions.through,
        AuthorizationBinding,
        PermissionScope,
        PermissionScope.departments.through,
        PermissionScope.people.through,
        UserPersonLink,
        LoginGrant,
        FeishuIdentity,
        IntegrationAuthorityGrant,
        ProjectAuthorizationPolicy,
        Organization,
        Position,
        Person,
        EmploymentAssignment,
    ]


def lock_configuration():
    # Structure lock first, as used by all ERP authorization/identity writers.
    # Table locks also cover legacy Django M2M writes that don't take that lock,
    # including inserts and phantom memberships. Release at transaction end.
    lock_structure_mutation()
    tables = sorted({m._meta.db_table for m in [User, *configuration_models()]})
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '5s'")
        cursor.execute(
            "LOCK TABLE "
            + ", ".join(connection.ops.quote_name(t) for t in tables)
            + " IN SHARE ROW EXCLUSIVE MODE"
        )


def configuration_fingerprint(now):
    values = {
        m._meta.label: list(m.objects.order_by("pk").values()) for m in configuration_models()
    }
    values["users"] = list(
        User.objects.order_by("pk").values(
            "id", "is_active", "is_superuser", "auth_version", "is_integration_principal"
        )
    )
    values["runtime"] = {
        "converter_coverage": converter_coverage(),
        "client_id": settings.FEISHU_CLIENT_ID,
        "allowed_tenants": sorted(settings.FEISHU_ALLOWED_TENANT_KEYS),
        "local_date": str(timezone.localdate(now)),
        "periods": [
            [m._meta.label, row.pk, active(row, now)]
            for m in [AuthorizationBinding, PermissionScope]
            for row in m.objects.order_by("pk")
        ],
        "catalog": [
            (c, d.supported_scopes, d.integration_status) for c, d in BUSINESS_CATALOG.items()
        ],
    }
    return hashlib.sha256(json.dumps(encode(values), sort_keys=True).encode()).hexdigest()


def mapped_operations(key, scope, effect):
    if key in RETAINED_PROJECT_CODES or key in {
        "audit.view_auditevent",
        "audit.view_all_audit_events",
    }:
        return [(key, scope)]
    if key in FINANCIAL_MAPPINGS:
        return [(c, scope) for c in FINANCIAL_MAPPINGS[key]]
    if key == VIEW:
        return (
            [(c, scope) for c in VIEW_ACTIONS]
            + [(c, "self") for c in OWN_ACTIONS]
            + [("annotation.view_available_requirements", "all")]
        )
    if key == CHANGE:
        return [(c, scope) for c in CHANGE_ACTIONS + (CHANGE_DEPENDENT if effect == "deny" else ())]
    if key == MANAGE:
        return (
            [
                (c, "all")
                for c in (*VIEW_ACTIONS, *CHANGE_ACTIONS, *MANAGE_ACTIONS)
                if c not in ACCEPTANCE_REVIEW_ACTIONS
            ]
            + [(c, "self") for c in OWN_ACTIONS]
            + [("annotation.view_available_requirements", "all")]
        )
    if key == DIRECT:
        return [(DIRECT, "all")]
    return [(c, "all") for c in DJANGO_ACTIONS.get(key, ())]


def build_report(now):
    from modules.annotation.services import permission_conversion_blockers

    candidates, pending, blocked = [], [], permission_conversion_blockers()
    coverage = converter_coverage()
    context = evaluation_context(now)
    scopes = list(
        PermissionScope.objects.select_related("permission__content_type", "binding__role")
        .prefetch_related("people", "departments")
        .order_by("pk")
    )
    has_manage = any(code(s.permission) == MANAGE and s.effect == "allow" for s in scopes)
    has_manage = (
        has_manage
        or Permission.objects.filter(codename="manage_all_projects")
        .filter(
            pk__in=list(
                User.user_permissions.through.objects.values_list("permission_id", flat=True)
            )
            + list(Group.permissions.through.objects.values_list("permission_id", flat=True))
        )
        .exists()
    )
    for source in scopes:
        key = code(source.permission)
        if source.is_legacy_source or source.binding_id and source.binding.is_legacy_source:
            pending.append(
                dict(
                    source_type="scope",
                    source_id=source.pk,
                    permission_code=key,
                    status="archived_source",
                )
            )
            continue
        if key not in PROJECT_CODES:
            if key in DJANGO_ACTIONS or key in BUSINESS_CATALOG:
                pending.append(
                    dict(
                        source_type="scope",
                        source_id=source.pk,
                        permission_code=key,
                        effect=source.effect,
                        status="pending_confirmation",
                    )
                )
            continue
        if (
            source.scope
            not in (
                {"self", "all"}
                if key
                in {
                    VIEW,
                    CHANGE,
                    "annotation.view_settlement",
                    "annotation.view_quotation",
                    "annotation.change_quotation",
                }
                else {"all"}
            )
            or source.people.exists()
            or source.departments.exists()
        ):
            blocked.append(dict(source_id=source.pk, reason="unsupported_legacy_scope"))
            continue
        if source.effect == "deny" and (
            key == MANAGE or key == VIEW and (source.scope == "self" or has_manage)
        ):
            blocked.append(
                dict(source_id=source.pk, reason="conditional_denial_requires_explicit_resolution")
            )
            continue
        if (
            source.binding_id
            and not source.binding.role.permissions.filter(pk=source.permission_id).exists()
        ):
            # Dormant scopes must not become active just because another source expands the role.
            pending.append(
                dict(
                    source_type="scope",
                    source_id=source.pk,
                    permission_code=key,
                    effect=source.effect,
                    status="unselected_role_permission",
                )
            )
            continue
        candidates.append(
            dict(
                source_type="scope",
                source_id=source.pk,
                permission_code=key,
                binding_id=source.binding_id,
                person_id=source.person_id,
                effect=source.effect,
                scope=source.scope,
                is_active=source.is_active,
                valid_from=source.valid_from,
                valid_until=source.valid_until,
                binding_target=_binding_target(source.binding) if source.binding_id else None,
                operations=[
                    dict(permission_code=c, scope=s)
                    for c, s in mapped_operations(key, source.scope, source.effect)
                ],
            )
        )
    # 验收审核/退回只复制给当前 PMO 审核策略角色的绑定，保留原目标、启停与期限。
    # 旧运行时同时要求 manage 与全量项目查看；缺少这些来源的持有人会在比较中
    # 出现差异并阻止切换，不能借策略角色扩大审核范围。
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    for binding in (
        AuthorizationBinding.objects.filter(
            role_id=policy.role_id, is_legacy_source=False
        ).order_by("pk")
        if policy
        else ()
    ):
        candidates.append(
            dict(
                source_type=POLICY_REVIEW_SOURCE,
                source_id=binding.pk,
                permission_code=None,
                binding_id=binding.pk,
                person_id=None,
                effect="allow",
                scope="all",
                is_active=True,
                valid_from=None,
                valid_until=None,
                binding_target=_binding_target(binding),
                operations=[
                    dict(permission_code=c, scope="all") for c in ACCEPTANCE_REVIEW_ACTIONS
                ],
            )
        )
    permissions = {p.pk: code(p) for p in Permission.objects.select_related("content_type")}
    groups = {}
    for row in Group.permissions.through.objects.order_by("pk").values():
        groups.setdefault(row["group_id"], []).append(row["permission_id"])
    django_sources = []
    for row in User.user_permissions.through.objects.order_by("pk").values():
        django_sources.append((row["user_id"], row["permission_id"], "django_direct", row["id"]))
    for row in User.groups.through.objects.order_by("pk").values():
        for permission_id in groups.get(row["group_id"], []):
            django_sources.append((row["user_id"], permission_id, "django_group", row["group_id"]))
    users = {u.pk: u for u in User.objects.all()}
    django_codes = {}
    for user_id, permission_id, _, _ in django_sources:
        django_codes.setdefault(user_id, set()).add(permissions[permission_id])
    links = {link.user_id: link for link in context["links"].values()}
    people = {p.pk: p for p in Person.objects.all()}
    for user_id, permission_id, source_type, source_id in django_sources:
        key = permissions[permission_id]
        if key not in PROJECT_CODES | DJANGO_ACTIONS.keys():
            continue
        user = users[user_id]
        if user.is_superuser:
            continue
        link = links.get(user_id)
        person = people.get(link.person_id) if link else None
        if not person or not business_explanation(person, now, context)["login_ready"]:
            blocked.append(
                dict(
                    user_id=user_id,
                    source_type=source_type,
                    source_id=source_id,
                    reason="legacy_account_without_ready_person_identity",
                )
            )
            continue
        scope = "self" if key in {VIEW, CHANGE, "audit.view_auditevent"} else "all"
        if key in {"annotation.view_quotation", "annotation.change_quotation"}:
            scope = "all" if MANAGE in django_codes[user_id] else "self"
        operations = mapped_operations(key, scope, "allow")
        if (
            key == "audit.view_all_audit_events"
            and "audit.view_auditevent" not in django_codes[user_id]
        ):
            operations = []
        candidates.append(
            dict(
                source_type=source_type,
                source_id=source_id,
                user_id=user_id,
                person_id=person.pk,
                binding_id=None,
                permission_code=key,
                scope=scope,
                effect="allow",
                is_active=True,
                valid_from=None,
                valid_until=None,
                operations=[dict(permission_code=c, scope=s) for c, s in operations],
            )
        )
    # Trace role-only proposed configurations, even when no binding currently uses them.
    for role in RoleProfile.objects.prefetch_related("permissions__content_type").order_by("pk"):
        for p in role.permissions.all():
            key = code(p)
            if key in DJANGO_ACTIONS or key in BUSINESS_CATALOG and key not in PROJECT_CODES:
                pending.append(
                    dict(
                        source_type="role",
                        source_id=role.pk,
                        permission_code=key,
                        status="pending_confirmation",
                    )
                )
    report = dict(
        candidate_sources=encode(candidates),
        # Original Django graph is retained as audit evidence, never a GRANULAR fallback.
        source_snapshot={
            name: list(model.objects.order_by("pk").values(*fields))
            for name, model, fields in [
                ("groups", Group, ("id", "name")),
                ("permissions", Permission, ("id", "content_type_id", "codename")),
                ("content_types", ContentType, ("id", "app_label", "model")),
                (
                    "group_permissions",
                    Group.permissions.through,
                    ("id", "group_id", "permission_id"),
                ),
                ("group_memberships", User.groups.through, ("id", "user_id", "group_id")),
                (
                    "direct_permissions",
                    User.user_permissions.through,
                    ("id", "user_id", "permission_id"),
                ),
                ("roles", RoleProfile, ("id", "group_id", "is_active", "version")),
                (
                    "role_permissions",
                    RoleProfile.permissions.through,
                    ("id", "roleprofile_id", "permission_id"),
                ),
            ]
        },
        pending_configurations=pending,
        blocked_reasons=blocked,
        converter_coverage=coverage,
        differences=[dict(kind="blocked", **r) for r in blocked],
        pending_integrations=[
            c for c, d in BUSINESS_CATALOG.items() if d.integration_status != "integrated"
        ],
        enumerated_users=len(users),
        enumerated_people=len(people),
        invariants=[
            "source_target_role_and_windows_preserved",
            "owner_and_view_intersections_required",
            "synthetic_file_purpose_and_owner_read_write_equivalence",
            "review_requires_current_policy_role_and_application_action_view_intersection",
            "acceptance_review_requires_legacy_policy_role_and_management",
            "direct_requires_policy_department",
            "public_v1_ordinary_projects_require_pm_and_requirement_and_typed_children_require_parent",
            "nullable_legacy_projects_excluded_from_public_project_queries",
        ],
    )
    report["comparisons"] = []
    if not blocked:
        comparisons, differences = compare_candidates(candidates, now)
        report["comparisons"] = comparisons
        report["differences"].extend(differences)
        report["blocked_reasons"].extend(differences)
    if coverage["missing_operations"]:
        report["blocked_reasons"].append(dict(reason="converter_coverage_incomplete", **coverage))
    return report


def _binding_target(binding):
    return dict(
        role_id=binding.role_id,
        target_type=binding.target_type,
        department_id=binding.department_id,
        position_id=binding.position_id,
        person_id=binding.person_id,
        include_descendants=binding.include_descendants,
        is_active=binding.is_active,
        valid_from=binding.valid_from,
        valid_until=binding.valid_until,
    )


def _owners(scope):
    return {
        "all": {"self", "other"},
        "self": {"self"},
        "all_except_self": {"other"},
        "none": set(),
    }[scope]


def _scope(owners):
    return (
        "all"
        if len(owners) == 2
        else next(iter(owners), "none").replace("other", "all_except_self")
    )


def _domain_projection(scopes, *, review_qualified, direct_qualified=False, legacy=False):
    """Compare synthetic self/other objects, independent of existing row counts.

    These are the approved domain intersections, not additional runtime grants.
    Public project queries exclude legacy records in both modes; lawful V1 rows
    require a PM and requirement. A nullable legacy object is consequently not a
    third public owner class. Its pure adapter decision is not a public ability.
    """
    result = dict(scopes)
    # Direct eligibility follows identity and explicit permission, not a fixed
    # department policy. Even an "all" grant only covers the caller's applications.
    result[DIRECT] = (
        "self"
        if direct_qualified
        and "self" in _owners(scopes.get(DIRECT, "none"))
        and "self" in _owners(scopes.get("annotation.view_application", "none"))
        else "none"
    )
    audit_owners = _owners(scopes.get("audit.view_auditevent", "none")) | _owners(
        scopes.get("audit.view_all_audit_events", "none")
    )
    for key in ("audit.view_auditevent", "audit.view_all_audit_events"):
        result[key] = _scope(audit_owners)
    if not legacy:
        for operation, definition in BUSINESS_CATALOG.items():
            if operation == DIRECT:
                continue
            allowed = _owners(scopes.get(operation, "none"))
            reads = list(business_permission_dependencies(operation))
            if reads:
                pass
            elif definition.object == "project" and operation != VIEW:
                reads = [VIEW]
            elif definition.object == "application" and operation != "annotation.view_application":
                reads = ["annotation.view_application"]
            elif definition.object == "trial":
                reads = [VIEW]
                if operation != "annotation.view_trial":
                    reads.append("annotation.view_trial")
            elif operation in {"annotation.edit_requirement", "annotation.submit_requirement"}:
                reads = ["annotation.view_all_requirements"]
            for read in reads:
                allowed &= _owners(scopes.get(read, "none"))
            if (
                operation in {"annotation.approve_application", "annotation.return_application"}
                and not review_qualified
            ):
                allowed.clear()
            if operation == "annotation.claim_requirement":
                allowed &= _owners(scopes.get("annotation.view_application", "none")) & {"self"}
                if not any(
                    scopes.get(code, "none") != "none"
                    for code in (
                        "annotation.view_available_requirements",
                        "annotation.view_all_requirements",
                    )
                ):
                    allowed.clear()
            result[operation] = (
                _scope(audit_owners)
                if operation in {"audit.view_auditevent", "audit.view_all_audit_events"}
                else _scope(allowed)
            )
        return result
    for operation in (*CHANGE_ACTIONS, *CHANGE_DEPENDENT):
        result[operation] = _scope(
            _owners(scopes.get(operation, "none")) & _owners(scopes.get(VIEW, "none"))
        )
    if not review_qualified:
        # 旧运行时验收审核/退回另需 PMO 审核策略资格（含 manage 与全量项目查看）。
        for operation in ACCEPTANCE_REVIEW_ACTIONS:
            result[operation] = "none"
    for operation in OWN_ACTIONS:
        result[operation] = "self" if "self" in _owners(scopes.get(operation, "none")) else "none"
    for operation in ("annotation.approve_application", "annotation.return_application"):
        result[operation] = (
            scopes.get(operation, "none")
            if review_qualified and scopes.get(VIEW) == "all"
            else "none"
        )
    result["annotation.view_project_notifications"] = _scope(
        _owners(scopes.get("annotation.view_project_notifications", "none"))
        & _owners(scopes.get(VIEW, "none"))
    )
    for operation in (
        "annotation.view_quotation",
        "annotation.change_quotation",
        "annotation.review_quotation",
        "annotation.request_quotation_amendment",
        "annotation.review_quotation_amendment",
        "annotation.apply_quotation_amendment",
        "annotation.adjust_quotation_history",
        "annotation.resolve_quotation_adjustment",
    ):
        allowed = _owners(scopes.get(operation, "none")) & _owners(scopes.get(VIEW, "none"))
        if operation != "annotation.view_quotation":
            allowed &= _owners(scopes.get("annotation.view_quotation", "none"))
        result[operation] = _scope(allowed)
    return {key: result.get(key, "none") for key in BUSINESS_CATALOG}


def _file_projection(scopes, *, legacy_change=None):
    """Compare future as well as existing controlled files without querying their rows."""
    amendment_write = set()
    for amendment_code in (
        "request_quotation_amendment",
        "apply_quotation_amendment",
        "review_quotation_amendment",
    ):
        amendment_write |= _owners(scopes.get("annotation." + amendment_code, "none"))
    amendment_write &= _owners(scopes.get("annotation.view_quotation", "none"))
    if legacy_change is not None:
        read = scopes.get(VIEW, "none")
        write = _scope(_owners(read) & _owners(legacy_change))
        return {
            f"files.{purpose}.{action}": scope
            for purpose in ("PROFIT", "EVIDENCE", "ACCEPTANCE")
            for action, scope in (("read", read), ("write", write))
        } | {
            "files.PROFIT.write": _scope(
                _owners(scopes.get("annotation.change_quotation", "none")) | amendment_write
            )
        }
    writes = set()
    for operation in ("create_acceptance", "edit_acceptance", "submit_acceptance"):
        writes |= _owners(scopes.get(f"annotation.{operation}", "none"))
    return {
        "files.PROFIT.read": scopes.get("annotation.view_quotation", "none"),
        "files.PROFIT.write": _scope(
            _owners(scopes.get("annotation.change_quotation", "none")) | amendment_write
        ),
        **{
            f"files.{purpose}.{action}": scope
            for purpose in ("EVIDENCE", "ACCEPTANCE")
            for action, scope in (
                ("read", scopes.get("annotation.view_acceptance", "none")),
                ("write", _scope(writes)),
            )
        },
    }


def compare_candidates(candidates, now):
    """Compare each finite source-time regime, including not-yet-active grants.

    Time samples cover both sides of every binding/scope boundary. Sources remain
    live copies; these samples are verification, never permanent grants.
    """
    boundaries = {
        boundary
        for model in (AuthorizationBinding, PermissionScope)
        for start, end in model.objects.values_list("valid_from", "valid_until")
        for boundary in (start, end)
        if boundary is not None
    }
    boundaries.update(
        timezone.make_aware(datetime.combine(day, time.min))
        for start, end in EmploymentAssignment.objects.values_list("effective_from", "effective_to")
        for day in (start, end)
        if day is not None
    )
    future_boundaries = {boundary for boundary in boundaries if boundary >= now}
    samples = sorted(
        {now, *future_boundaries, *(b - timedelta(microseconds=1) for b in future_boundaries)}
    )
    comparisons, differences = [], []
    for sample in samples:
        rows, errors = _compare_at(candidates, sample)
        comparisons.extend(rows)
        differences.extend(errors)
    return comparisons, differences


def _compare_at(candidates, now):
    from .project_authorization import (
        direct_eligibility_from_context,
        permission_scope_from_context,
        reviewer_from_context,
    )

    users = list(User.objects.filter(is_active=True, is_superuser=False))
    valid_users = set(
        User.objects.filter(
            pk__in=[u.pk for u in users],
            is_integration_principal=False,
            integration_authorities__isnull=True,
        ).values_list("pk", flat=True)
    )
    legacy = legacy_permissions_by_user(u.pk for u in users)
    context = evaluation_context(now)
    granular = business_permissions_enabled()
    context.update(granular=granular, legacy_permissions=legacy)
    links = {link.user_id: link for link in context["links"].values()}
    policy = ProjectAuthorizationPolicy.objects.filter(pk=1).first()
    before, review = {}, {}
    for user in users:
        actor = user if user.pk in valid_users else None
        link = links.get(user.pk)
        person = context["people"].get(link.person_id) if link else None
        info = explanation(person, now, context) if person else None
        scopes = {}
        legacy_scopes = {
            key: permission_scope_from_context(actor, person, info, legacy[user.pk], key)
            for key in PROJECT_CODES
        }
        for key in (VIEW, CHANGE, MANAGE, DIRECT):
            old = legacy_scopes[key]
            if old == "none":
                continue
            for target, scope in mapped_operations(key, old, "allow"):
                scopes[target] = _scope(_owners(scopes.get(target, "none")) | _owners(scope))
        # Expansion of manage is removed by explicit VIEW/CHANGE denies in old runtime.
        view, change = legacy_scopes[VIEW], legacy_scopes[CHANGE]
        for key in VIEW_ACTIONS:
            scopes[key] = view
        for key in CHANGE_ACTIONS:
            scopes[key] = change
        for key in OWN_ACTIONS:
            scopes[key] = "self" if "self" in _owners(view) else "none"
        for key in CHANGE_DEPENDENT:
            scopes[key] = change if legacy_scopes[MANAGE] != "none" else "none"
        # Actual legacy adapter combinations. Management here requires manage,
        # edit and view; only acceptance review/return additionally requires the
        # current PMO policy qualification, applied in the legacy domain projection.
        for source, operations in FINANCIAL_MAPPINGS.items():
            permitted = _owners(legacy_scopes[source]) & _owners(view)
            if source != "annotation.view_settlement":
                permitted &= _owners(legacy_scopes["annotation.view_settlement"])
            for operation in operations:
                scopes[operation] = _scope(permitted)
        for key, operations in DJANGO_ACTIONS.items():
            if key in legacy[user.pk]:
                if (
                    key == "audit.view_all_audit_events"
                    and "audit.view_auditevent" not in legacy[user.pk]
                ):
                    continue
                scopes.update(
                    {
                        operation: "self" if key == "audit.view_auditevent" else "all"
                        for operation in operations
                    }
                )
        for key in RETAINED_PROJECT_CODES:
            scopes[key] = legacy_scopes[key]
        if legacy_scopes[MANAGE] == "none":
            scopes["annotation.review_quotation"] = "none"
        review[user.pk] = reviewer_from_context(
            actor,
            person,
            current_assignment(person, context) if person else None,
            info,
            context,
            now,
            policy,
            False,
            {key: legacy_scopes[key] for key in (MANAGE, VIEW)},
        )
        before[user.pk] = _domain_projection(
            scopes,
            review_qualified=review[user.pk],
            direct_qualified=bool(
                direct_eligibility_from_context(
                    actor,
                    person,
                    current_assignment(person, context) if person else None,
                    info,
                    policy,
                    legacy_scopes[DIRECT] != "none",
                )
            ),
            legacy=True,
        )
        before[user.pk].update(_file_projection(before[user.pk], legacy_change=change))
    comparisons, differences = [], []
    with transaction.atomic():
        materialize(candidates)
        context = evaluation_context(now)
        context.update(granular=granular, legacy_permissions=legacy)
        people = {p.pk: p for p in Person.objects.all()}
        links = {link.user_id: link for link in context["links"].values()}
        for user in users:
            link = links.get(user.pk)
            info = business_explanation(people[link.person_id], now, context) if link else None
            from .application_authorization import APPLICATION_OPERATIONS
            from .business_authorization import effective_scope

            scopes = (
                {
                    item["permission_code"]: (
                        effective_scope(
                            {row["scope"] for row in item["allows"] if row["scope"] != "assigned"},
                            {row["scope"] for row in item["denies"] if row["scope"] != "assigned"},
                        )
                        if item["permission_code"] in APPLICATION_OPERATIONS
                        else item["effective_scope"]
                    )
                    for item in info["operations"]
                }
                if info and info["login_ready"]
                else {}
            )
            person = people.get(link.person_id) if link else None
            legacy_info = explanation(person, now, context) if person else None
            after = _domain_projection(
                scopes,
                direct_qualified=bool(
                    direct_eligibility_from_context(
                        user if user.pk in valid_users else None,
                        person,
                        current_assignment(person, context) if person else None,
                        legacy_info,
                        policy,
                        scopes.get(DIRECT, "none") != "none",
                    )
                ),
                review_qualified=reviewer_from_context(
                    user if user.pk in valid_users else None,
                    person,
                    current_assignment(person, context) if person else None,
                    legacy_info,
                    context,
                    now,
                    policy,
                    True,
                    {},
                ),
            )
            after.update(_file_projection(after))
            if any(value != "none" for value in before[user.pk].values()) or any(
                value != "none" for value in after.values()
            ):
                comparisons.append(
                    dict(
                        user_id=user.pk,
                        evaluated_at=now.isoformat(),
                        before=before[user.pk],
                        after=after,
                    )
                )
            for operation in before[user.pk]:
                if before[user.pk][operation] != after[operation]:
                    differences.append(
                        dict(
                            user_id=user.pk,
                            evaluated_at=now.isoformat(),
                            permission_code=operation,
                            before=before[user.pk][operation],
                            after=after[operation],
                            reason="effective_runtime_difference",
                        )
                    )
        transaction.set_rollback(True)
    return comparisons, differences


@transaction.atomic
def preview_permission_conversion(actor):
    actor = require_admin(actor)
    lock_configuration()
    require_admin(actor)
    state = BusinessPermissionCutover.objects.get(pk=1)
    if state.mode != "LEGACY":
        raise HttpError(409, "业务权限已经切换")
    now = timezone.now()
    report = build_report(now)
    fingerprint = configuration_fingerprint(now)
    version = revision().version
    report.update(fingerprint=fingerprint, revision=version, mode=state.mode)
    report["preview_token"] = signing.dumps(
        dict(actor_id=actor.pk, fingerprint=fingerprint, revision=version, batch_id=str(uuid4())),
        salt=SALT,
    )
    return report


def materialize(candidates):
    permissions = {code(p): p for p in Permission.objects.select_related("content_type")}
    # Keep old sources intact and read-only. Only explicit copies participate in new decisions.
    PermissionScope.objects.filter(
        permission__in=[
            permissions[c] for c in PROJECT_CODES | DJANGO_ACTIONS.keys() | BUSINESS_CATALOG.keys()
        ]
    ).update(is_legacy_source=True)
    AuthorizationBinding.objects.filter(scopes__is_legacy_source=True).update(is_legacy_source=True)
    for item in candidates:
        origin = f"{item['source_type']}:{item['source_id']}"
        binding = None
        source = (
            PermissionScope.objects.get(pk=item["source_id"])
            if item["source_type"] == "scope"
            else None
        )
        original = (
            source.binding
            if source and source.binding_id
            else AuthorizationBinding.objects.get(pk=item["source_id"])
            if item["source_type"] == POLICY_REVIEW_SOURCE
            else None
        )
        if original:
            binding = AuthorizationBinding.objects.create(
                role=original.role,
                target_type=original.target_type,
                department_id=original.department_id,
                position_id=original.position_id,
                person_id=original.person_id,
                include_descendants=original.include_descendants,
                is_active=original.is_active,
                valid_from=original.valid_from,
                valid_until=original.valid_until,
                reason=(
                    f"Permission conversion of binding {original.pk}, scope {source.pk}"
                    if source
                    else f"Permission conversion of PMO policy binding {original.pk} "
                    "for acceptance review"
                ),
            )
        for operation in item["operations"]:
            permission_label = operation["permission_code"]
            permission = permissions[permission_label]
            if binding:
                binding.role.permissions.add(permission)
            PermissionScope.objects.create(
                binding=binding,
                person_id=None if binding else item["person_id"],
                permission=permission,
                scope=operation["scope"],
                effect=item["effect"],
                is_active=item["is_active"],
                valid_from=source.valid_from if source else None,
                valid_until=source.valid_until if source else None,
                reason=f"Converted {origin} {item['permission_code'] or permission_label}",
            )


@transaction.atomic
def apply_permission_conversion(actor, *, preview_token: str, reason: str):
    actor = require_admin(actor)
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise HttpError(422, "切换原因必填且不超过1000字")
    try:
        payload = signing.loads(preview_token, salt=SALT)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if payload.get("actor_id") != actor.pk:
        raise HttpError(409, "预览操作者不匹配")
    lock_configuration()
    require_admin(actor)
    state = BusinessPermissionCutover.objects.select_for_update().get(pk=1)
    digest = hashlib.sha256(preview_token.encode()).hexdigest()
    if state.mode == "GRANULAR":
        if state.preview_digest == digest:
            return dict(
                batch_id=str(state.batch_id), revision=state.applied_revision, mode=state.mode
            )
        raise HttpError(409, "业务权限已经由其他批次切换")
    try:
        signing.loads(preview_token, salt=SALT, max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    now = timezone.now()
    rev = revision()
    if (
        payload.get("fingerprint") != configuration_fingerprint(now)
        or payload.get("revision") != rev.version
    ):
        raise HttpError(409, "配置、身份、任职、策略或有效期已变化，请重新预览")
    report = build_report(now)
    # 未映射的独立新动作保留 pending 展示，但不阻止原有权限等价转换。
    # 任何映射目标未接入仍阻断，不能通过将目标随意标 manual 来绕过。
    pending_mapped = set(report["pending_integrations"]) & (
        IMPLEMENTED_CONVERSION_OPERATIONS | (BUSINESS_CATALOG.keys() - MANUAL_ONLY_OPERATIONS)
    )
    if report["blocked_reasons"] or pending_mapped:
        raise HttpError(409, "存在无法等价的授权或尚未接入的业务操作，禁止切换")
    materialize(report["candidate_sources"])
    rev.version += 1
    rev.save(update_fields=["version"])
    state.mode = "GRANULAR"
    state.batch_id = payload["batch_id"]
    state.preview_digest = digest
    state.applied_revision = rev.version
    state.mapping = report
    state.save()
    result = dict(batch_id=str(state.batch_id), revision=rev.version, mode=state.mode)
    record_business_operation(
        actor=actor,
        action="authorization.permissions_converted",
        object_type="authorization",
        object_id=1,
        after={"configuration": result},
        reason=reason.strip(),
    )
    return result
