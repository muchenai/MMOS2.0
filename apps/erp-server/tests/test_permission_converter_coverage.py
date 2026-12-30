"""Runtime integration cannot release conversion before implemented mapping coverage."""

from dataclasses import replace

import pytest
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import create_ready_actor, grant_operation
from modules.audit.models import BusinessOperation
from modules.iam import services
from modules.iam.finance_field_catalog import FINANCE_PERMISSION_CODES
from modules.iam.models import (
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    User,
)
from modules.iam.permission_catalog import BUSINESS_CATALOG, SYNC_OPERATIONS
from modules.iam.permission_refinements import REFINED_DEFINITIONS
from modules.iam.use_cases import permission_conversion as conversion

pytestmark = pytest.mark.django_db


def test_company_operations_require_manual_grants_not_legacy_expansion():
    from erp_server.payroll_permissions import COMPLETION_CODES

    company_codes = set(COMPLETION_CODES) | {
        "organization.view_companies",
        "organization.create_company",
        "organization.edit_company",
        "organization.set_company_status",
        "organization.delete_work_location",
        "organization.edit_work_location",
        "organization.create_work_location",
        "organization.view_work_locations",
        "organization.delete_position",
        "organization.delete_department",
    }
    coverage = conversion.converter_coverage()
    assert coverage["version"] == "manual-project-close.v33"
    assert set(
        coverage.get("manual_only_operations", [])
    ) == company_codes | SYNC_OPERATIONS | FINANCE_PERMISSION_CODES | {
        "annotation.delegate_project_member_" + key
        for key in (
            "management_link",
            "trial_review",
            "training_assess",
            "output_config",
            "acceptance",
            "recruitment",
            "quote",
            "value",
            "cost",
            "profit",
            "invoice",
            "receipt",
        )
    } | {code for code, *_ in REFINED_DEFINITIONS} | {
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
        "hr.view_person_salary",
        "hr.record_renewal_salary",
        "hr.view_person_bank_summary",
        "hr.view_person_bank_details",
        "hr.view_recruitment_requests",
        "integration.retry_candidate_sync",
        "integration.submit_outing_approval",
        "integration.supplement_candidates",
        "integration.sync_candidates",
        "integration.view_candidate_sync",
        "annotation.confirm_bank_opening",
        "annotation.view_part_time_settlements_all",
        "annotation.reveal_part_time_identity",
        "annotation.link_part_time_settlement_person",
        "integration.delete_contract_sources",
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
        "annotation.view_operating_reports",
        "annotation.submit_operating_reports",
        "annotation.comment_operating_reports",
        "annotation.view_operating_finance",
        "annotation.view_project_cost_details",
        "annotation.close_project_manually",
        "annotation.manage_operating_sources",
        "annotation.view_cash_journal",
        "annotation.manage_cash_journal",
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
        "annotation.view_project_output_configuration",
        "annotation.view_project_output",
        "annotation.sync_project_output",
        "annotation.review_project_output_backfill",
        "annotation.bypass_project_output_backfill",
        "payroll.view_position_costs",
        "payroll.view_current_position_costs",
        "payroll.create_position_costs",
        "payroll.view_cost_grade_standards",
        "payroll.manage_cost_grade_standards",
        "payroll.view_cost_grade_mappings",
        "payroll.publish_cost_grade_reevaluation",
        "payroll.view_monthly_salary_trial",
        "payroll.manage_monthly_salary_adjustments",
        "payroll.manage_statutory_imports",
        "payroll.confirm_statutory_imports",
        "payroll.view_payroll_entities",
        "payroll.manage_payroll_entities",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.change_payroll_bank_card",
        "payroll.manage_special_cost_plans",
        "payroll.export_sensitive_payroll",
        "payroll.view_attendance_fusion",
        "payroll.manage_attendance_fusion",
        "payroll.view_subsidy_ledgers",
        "payroll.manage_subsidy_ledgers",
        "payroll.view_commission_ledgers",
        "payroll.manage_commission_ledgers",
        "payroll.view_social_security",
        "payroll.manage_social_security",
        "payroll.change_position_costs",
        "payroll.maintain_cost_grade_rates",
        "payroll.delete_position_costs",
        "payroll.import_position_costs",
        "payroll.retry_position_cost_recalculation",
        "annotation.view_contracts",
        "integration.configure_contract_sources",
        "integration.sync_contracts",
        "integration.retry_contract_sync",
        "integration.view_contract_sync",
    }
    assert not coverage["missing_operations"]
    assert not FINANCE_PERMISSION_CODES.intersection(coverage["implemented_operations"])
    assert not FINANCE_PERMISSION_CODES.intersection(
        code
        for source in conversion.PROJECT_CODES | conversion.DJANGO_ACTIONS.keys()
        for code, _ in conversion.mapped_operations(source, "all", "allow")
    )
    assert not company_codes.intersection(coverage["implemented_operations"])
    assert not company_codes.intersection(
        code
        for code, scope in conversion.mapped_operations(
            "organization.manage_structure", "all", "allow"
        )
    )


@pytest.mark.parametrize(
    "operation",
    [
        "hr.correct_onboarding_material_contacts",
        "hr.correct_onboarding_material_education",
        "hr.correct_onboarding_material_attachments",
        "hr.view_training_subsidy_amount",
        "hr.provision_onboarding_accounts",
        "hr.configure_project_training",
        "hr.review_training_checkout",
        "hr.sync_person_attendance",
        "hr.view_person_salary",
        "hr.record_renewal_salary",
        "hr.view_person_bank_summary",
        "hr.view_person_bank_details",
    ],
)
def test_new_hr_operations_require_an_explicit_new_grant(operation):
    coverage = conversion.converter_coverage()
    assert operation in coverage["manual_only_operations"]
    assert operation not in coverage["missing_operations"]
    for old_permission in conversion.DJANGO_ACTIONS:
        assert operation not in {
            code for code, _ in conversion.mapped_operations(old_permission, "all", "allow")
        }


def test_converting_old_structure_manager_does_not_grant_company_access(settings):
    from django.contrib.auth.models import Group, Permission

    actor, person = create_ready_actor(settings, suffix="old-structure-owner")
    old_group = Group.objects.create(name="历史组织维护")
    old_group.permissions.add(Permission.objects.get(codename="manage_structure"))
    actor.groups.add(old_group)
    admin = User.objects.create(username="company-conversion-reviewer", is_superuser=True)
    report = services.preview_permission_conversion(admin)
    assert not report["blocked_reasons"], report["blocked_reasons"]
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="测试旧组织权限转换"
    )
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR"
    assert services.business_has_permission(actor, "organization.view_departments")
    for code in conversion.MANUAL_ONLY_OPERATIONS:
        assert not services.business_has_permission(actor, code)
    assert not PermissionScope.objects.filter(
        person=person,
        permission__codename__in=[
            "view_companies",
            "create_company",
            "edit_company",
            "set_company_status",
        ],
    ).exists()


def test_all_runtime_operations_integrated_still_blocks_real_apply(monkeypatch, settings):
    monkeypatch.setattr(
        conversion,
        "IMPLEMENTED_CONVERSION_OPERATIONS",
        conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.pause_project_execution"},
    )
    for code, definition in list(BUSINESS_CATALOG.items()):
        monkeypatch.setitem(
            BUSINESS_CATALOG, code, replace(definition, integration_status="integrated")
        )
    actor = User.objects.create(username="coverage-admin", is_superuser=True)
    _, person = create_ready_actor(settings, suffix="converter-source")
    grant_operation(person, "annotation.view_project", "self")
    source = grant_operation(person, "annotation.change_project", "self")
    before = (
        PermissionScope.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    )
    report = services.preview_permission_conversion(actor)
    assert report["pending_integrations"] == []
    assert any(
        reason["reason"] == "converter_coverage_incomplete" for reason in report["blocked_reasons"]
    )
    assert set(report["converter_coverage"]["implemented_operations"]) == set(
        BUSINESS_CATALOG
    ) - conversion.MANUAL_ONLY_OPERATIONS - {"annotation.pause_project_execution"}
    assert set(report["converter_coverage"]["implemented_operations"]) == set(
        BUSINESS_CATALOG
    ) - set(report["converter_coverage"]["manual_only_operations"]) - {
        "annotation.pause_project_execution"
    }
    assert report["converter_coverage"]["missing_operations"] == [
        "annotation.pause_project_execution"
    ]
    with pytest.raises(HttpError) as refused:
        services.apply_permission_conversion(
            actor, preview_token=report["preview_token"], reason="must remain blocked"
        )
    assert refused.value.status_code == 409
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    source.refresh_from_db()
    assert source.is_legacy_source is False
    assert (
        PermissionScope.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    ) == before


def test_converter_version_and_coverage_are_fingerprint_inputs(monkeypatch):
    now = timezone.now()
    original = conversion.configuration_fingerprint(now)
    monkeypatch.setattr(conversion, "CONVERTER_COVERAGE_VERSION", "test-future-version")
    assert conversion.configuration_fingerprint(now) != original
    changed = conversion.configuration_fingerprint(now)
    monkeypatch.setattr(
        conversion,
        "IMPLEMENTED_CONVERSION_OPERATIONS",
        conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.pause_project_execution"},
    )
    assert conversion.configuration_fingerprint(now) != changed


@pytest.mark.parametrize("change", ["version", "coverage"])
def test_existing_preview_invalidates_on_converter_change(monkeypatch, change):
    actor = User.objects.create(username="coverage-admin", is_superuser=True)
    report = services.preview_permission_conversion(actor)
    if change == "version":
        monkeypatch.setattr(conversion, "CONVERTER_COVERAGE_VERSION", "future-version")
    else:
        monkeypatch.setattr(
            conversion,
            "IMPLEMENTED_CONVERSION_OPERATIONS",
            conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.pause_project_execution"},
        )
    with pytest.raises(HttpError) as stale:
        services.apply_permission_conversion(
            actor, preview_token=report["preview_token"], reason="stale converter"
        )
    assert stale.value.status_code == 409
    assert "已变化" in stale.value.message
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"


@pytest.mark.parametrize("source", ["group", "role"])
def test_actual_project_conversion_never_grants_independent_manual_operations(settings, source):
    from django.contrib.auth.models import Group, Permission
    from tests.test_permission_conversion import role_source

    from granular_helpers import attach_company_fixture

    actor, person = create_ready_actor(settings, suffix=f"attendance-convert-{source}")
    attach_company_fixture(person)
    legacy = {
        "annotation.view_project": "self",
        "annotation.change_project": "self",
        "annotation.manage_all_projects": "all",
        "annotation.view_quotation": "all",
        "annotation.change_quotation": "all",
        "annotation.review_quotation": "all",
    }
    if source == "group":
        group = Group.objects.create(name="old-attendance-project-admin")
        group.permissions.set(
            [
                Permission.objects.get(
                    content_type__app_label="annotation", codename=code.split(".")[1]
                )
                for code in legacy
            ]
        )
        actor.groups.add(group)
    else:
        role_source(person, legacy)
    admin = User.objects.create(username=f"attendance-conversion-admin-{source}", is_superuser=True)
    report = services.preview_permission_conversion(admin)
    assert report["blocked_reasons"] == []
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="explicit review"
    )
    manual_codes = {
        "approval.configure_project_approval",
        "approval.reassign_project_approval",
        "annotation.bypass_quotation_review",
        "annotation.view_monthly_attendance",
        "annotation.submit_monthly_attendance",
        "annotation.review_monthly_attendance",
        "annotation.manage_attendance_scope",
        "annotation.view_attendance_month_summary",
        "annotation.reconcile_attendance_duplicates",
        "payroll.view_position_costs",
        "payroll.view_current_position_costs",
        "payroll.create_position_costs",
        "payroll.view_cost_grade_standards",
        "payroll.manage_cost_grade_standards",
        "payroll.view_cost_grade_mappings",
        "payroll.publish_cost_grade_reevaluation",
        "payroll.view_monthly_salary_trial",
        "payroll.manage_monthly_salary_adjustments",
        "payroll.manage_statutory_imports",
        "payroll.confirm_statutory_imports",
        "payroll.view_payroll_entities",
        "payroll.manage_payroll_entities",
        "payroll.view_salary_profiles",
        "payroll.manage_salary_profiles",
        "payroll.change_payroll_bank_card",
        "payroll.manage_special_cost_plans",
        "payroll.export_sensitive_payroll",
        "payroll.view_attendance_fusion",
        "payroll.manage_attendance_fusion",
        "payroll.view_subsidy_ledgers",
        "payroll.manage_subsidy_ledgers",
        "payroll.view_commission_ledgers",
        "payroll.manage_commission_ledgers",
        "payroll.view_social_security",
        "payroll.manage_social_security",
        "payroll.change_position_costs",
        "payroll.maintain_cost_grade_rates",
        "payroll.delete_position_costs",
        "payroll.import_position_costs",
        "payroll.retry_position_cost_recalculation",
        "annotation.view_contracts",
        "integration.configure_contract_sources",
        "integration.sync_contracts",
        "integration.retry_contract_sync",
        "integration.view_contract_sync",
    }
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR"
    assert services.business_has_permission(actor, "annotation.view_project")
    assert not any(services.business_has_permission(actor, code) for code in manual_codes)
    assert not PermissionScope.objects.filter(
        permission__codename__in=[code.split(".")[1] for code in manual_codes]
    ).exists()
    assert manual_codes <= set(report["converter_coverage"]["manual_only_operations"])
    assert all(
        not manual_codes.intersection(
            code for code, scope in conversion.mapped_operations(legacy_code, scope, "allow")
        )
        for legacy_code in legacy
        for scope in ("self", "all")
    )


def test_preview_from_pre_attendance_converter_is_stale_after_registration(monkeypatch):
    actor = User.objects.create(username="pre-attendance-preview-admin", is_superuser=True)
    attendance_codes = {
        "annotation.view_monthly_attendance",
        "annotation.submit_monthly_attendance",
        "annotation.review_monthly_attendance",
        "annotation.manage_attendance_scope",
        "annotation.view_attendance_month_summary",
        "annotation.reconcile_attendance_duplicates",
    }
    with monkeypatch.context() as old:
        old.setattr(conversion, "CONVERTER_COVERAGE_VERSION", "company-sync-manual-grants.v5")
        old.setattr(
            conversion,
            "MANUAL_ONLY_OPERATIONS",
            conversion.MANUAL_ONLY_OPERATIONS - attendance_codes,
        )
        for code in attendance_codes:
            old.delitem(BUSINESS_CATALOG, code)
        report = services.preview_permission_conversion(actor)
        assert report["blocked_reasons"] == []
    with pytest.raises(HttpError) as stale:
        services.apply_permission_conversion(
            actor, preview_token=report["preview_token"], reason="reject old preview"
        )
    assert stale.value.status_code == 409 and "已变化" in stale.value.message
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"


def test_external_people_is_retained_without_expanding_project_visibility(settings):
    from tests.test_permission_conversion import role_source

    code = "annotation.manage_external_people"
    assert conversion.mapped_operations(code, "all", "allow") == [(code, "all")]
    assert conversion.mapped_operations(code, "all", "deny") == [(code, "all")]
    assert code not in {
        item
        for item, _ in conversion.mapped_operations(
            "annotation.manage_all_projects", "all", "allow"
        )
    }
    actor, person = create_ready_actor(settings, suffix="external-allowed")
    role_source(
        person,
        {"annotation.view_project": "self", "annotation.view_quotation": "self", code: "all"},
    )
    denied_actor, denied_person = create_ready_actor(settings, suffix="external-denied")
    role_source(
        denied_person,
        {"annotation.view_project": "self", "annotation.view_quotation": "self", code: "all"},
    )
    grant_operation(denied_person, code, "all", effect="deny")
    manager, manager_person = create_ready_actor(settings, suffix="external-manager")
    role_source(
        manager_person,
        {"annotation.manage_all_projects": "all", "annotation.view_quotation": "all"},
    )
    ordinary, _ = create_ready_actor(settings, suffix="external-ordinary")
    admin = User.objects.create(username="external-conversion-reviewer", is_superuser=True)
    report = services.preview_permission_conversion(admin)
    assert report["blocked_reasons"] == []
    comparisons = {row["user_id"]: row for row in report["comparisons"]}
    for phase in ("before", "after"):
        assert comparisons[actor.pk][phase][code] == "all"
        assert comparisons[actor.pk][phase]["annotation.view_project"] == "self"
        assert comparisons[denied_actor.pk][phase][code] == "none"
        assert comparisons[manager.pk][phase][code] == "none"
    assert not services.business_has_permission(ordinary, code)
