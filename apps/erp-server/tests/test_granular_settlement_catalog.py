"""Exact registration, prerequisites, and no implicit settlement authorization."""

from importlib import import_module, util

import pytest
from django.contrib.auth.models import Permission

from granular_helpers import create_ready_actor, grant_operation
from modules.iam import services
from modules.iam.models import AuthorizationBinding, BusinessPermissionCutover, PermissionScope
from modules.iam.permission_catalog import BUSINESS_CATALOG, LEGACY_CATALOG, catalog_items

# Frozen pre-amendment contract; registry values must not define their own expectations.
BASE_BUSINESS_CODES = frozenset(
    {
        "annotation.create_subproject",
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
        "integration.configure_project_groups",
        "annotation.allocate_settlement_receipt",
        "annotation.approve_acceptance",
        "annotation.approve_application",
        "annotation.change_quotation",
        "annotation.claim_requirement",
        "annotation.close_project",
        "annotation.complete_trial_retrospective",
        "annotation.confirm_acceptance",
        "annotation.correct_trial_result",
        "annotation.create_acceptance",
        "annotation.create_requirement",
        "annotation.create_settlement_invoice",
        "annotation.create_settlement_receipt",
        "annotation.direct_create_project",
        "annotation.edit_acceptance",
        "annotation.edit_application",
        "annotation.edit_project_basics",
        "annotation.edit_requirement",
        "annotation.establish_project",
        "annotation.force_withdraw_application",
        "annotation.manage_customers",
        "annotation.manage_project_output_configuration",
        "annotation.pause_project_execution",
        "annotation.reassign_project",
        "annotation.record_trial_result",
        "annotation.reopen_project_execution",
        "annotation.request_execution_recruitment",
        "annotation.request_final_acceptance",
        "annotation.request_trial_recommendation",
        "annotation.request_trial_recruitment",
        "annotation.request_trial_secondment",
        "annotation.resume_project_execution",
        "annotation.retry_acceptance_billing",
        "annotation.retry_execution_recruitment",
        "annotation.return_acceptance",
        "annotation.return_application",
        "annotation.return_customer_acceptance",
        "annotation.reverse_settlement_allocation",
        "annotation.reverse_settlement_invoice",
        "annotation.reverse_settlement_receipt",
        "annotation.review_quotation",
        "annotation.start_project_execution",
        "annotation.start_project_settlement",
        "annotation.start_trial_retrospective",
        "annotation.submit_acceptance",
        "annotation.submit_application",
        "annotation.submit_requirement",
        "annotation.update_project_execution_plan",
        "annotation.update_project_progress",
        "annotation.view_acceptance",
        "annotation.view_acceptance_history",
        "annotation.view_all_requirements",
        "annotation.view_application",
        "annotation.view_available_requirements",
        "annotation.view_project",
        "annotation.view_project_history",
        "annotation.view_project_notifications",
        "annotation.view_quotation",
        "annotation.view_settlement_invoice",
        "annotation.view_settlement_receipt",
        "annotation.view_settlement_receivable",
        "annotation.view_settlement_summary",
        "annotation.view_trial",
        "annotation.void_acceptance",
        "annotation.void_project",
        "annotation.withdraw_acceptance",
        "annotation.withdraw_application",
        "audit.view_all_audit_events",
        "audit.view_auditevent",
        "hr.change_primary_assignment",
        "hr.create_person",
        "hr.edit_person",
        "hr.set_person_status",
        "hr.view_assignment_history",
        "hr.view_people",
        "iam.manage_person_links",
        "iam.provision_directory_accounts",
        "iam.view_permission_management",
        "integration.confirm_import",
        "integration.confirm_writeback",
        "integration.manage_mapping",
        "integration.preview_sync",
        "integration.retry_sync",
        "integration.view_approval_events",
        "integration.view_sync",
        "organization.create_company",
        "organization.create_department",
        "organization.create_position",
        "organization.edit_company",
        "organization.edit_department",
        "organization.edit_position",
        "organization.reparent_department",
        "organization.set_company_status",
        "organization.set_department_status",
        "organization.set_position_status",
        "organization.view_companies",
        "organization.view_departments",
        "organization.view_positions",
    }
)
QUOTATION_AMENDMENT_SCOPES = {
    "annotation.request_quotation_amendment": ["self", "all"],
    "annotation.review_quotation_amendment": ["all"],
    "annotation.apply_quotation_amendment": ["all"],
    "annotation.adjust_quotation_history": ["self", "all"],
    "annotation.resolve_quotation_adjustment": ["all"],
}
REFINEMENT_CODES = frozenset(
    (
        "annotation.view_customers",
        "annotation.create_customer",
        "annotation.edit_customer",
        "annotation.set_customer_status",
        "annotation.delete_customer",
        "annotation.manage_operating_external_rates",
        "annotation.manage_operating_month_days",
        "organization.manage_operating_calendar",
        "annotation.create_cash_entry",
        "annotation.allocate_cash_entry",
        "annotation.perform_project_quotation",
        "annotation.view_external_people",
        "annotation.verify_external_person",
        "annotation.merge_external_people",
        "annotation.split_external_person",
        "annotation.view_operating_value",
        "annotation.view_operating_cost",
        "annotation.view_operating_profit",
    )
)

EXPECTED_BUSINESS_CODES = (
    BASE_BUSINESS_CODES
    | QUOTATION_AMENDMENT_SCOPES.keys()
    | {
        "annotation.view_project_incentive_plans",
        "annotation.view_project_incentive_sensitive_attachments",
        "annotation.link_project_incentive_plans",
        "integration.manage_project_incentive_sync",
        "integration.retry_project_incentive_sync",
        "annotation.configure_output_person_types",
        "annotation.manage_customer_contacts",
        "annotation.manage_customer_visits",
        "annotation.manage_external_people",
        "annotation.manage_project_customers",
        "annotation.manage_project_signing",
        "annotation.view_contracts",
        "annotation.view_customer_contacts",
        "annotation.view_customer_visits",
        "annotation.view_project_signing",
        "integration.configure_contract_sources",
        "integration.read_finance_approval",
        "integration.retry_contract_sync",
        "integration.sync_contracts",
        "integration.view_contract_sync",
        "integration.view_finance_approval",
        "payroll.change_position_costs",
        "payroll.create_position_costs",
        "payroll.delete_position_costs",
        "payroll.import_position_costs",
        "payroll.retry_position_cost_recalculation",
        "payroll.view_current_position_costs",
        "payroll.view_position_costs",
        "annotation.view_operating_reports",
        "annotation.submit_operating_reports",
        "annotation.comment_operating_reports",
        "annotation.view_operating_finance",
        "annotation.manage_operating_sources",
        "annotation.view_cash_journal",
        "annotation.manage_cash_journal",
        "annotation.assign_application_pm",
        "integration.configure_hr_approvals",
        "annotation.bypass_quotation_review",
        "approval.configure_project_approval",
        "approval.reassign_project_approval",
    }
)

# Literal specification table, independent of the registry implementation.
DEFINITIONS = (
    ("view_acceptance", "查看验收", "acceptance", "view", "acceptancebatch"),
    ("create_acceptance", "新建验收", "acceptance", "create", "acceptancebatch"),
    ("edit_acceptance", "编辑验收", "acceptance", "edit", "acceptancebatch"),
    ("submit_acceptance", "提交验收", "acceptance", "submit", "acceptancebatch"),
    ("approve_acceptance", "内部审核通过", "acceptance", "approve", "acceptancebatch"),
    ("return_acceptance", "内部审核退回", "acceptance", "return", "acceptancebatch"),
    ("confirm_acceptance", "登记客户通过", "acceptance", "confirm", "acceptancebatch"),
    (
        "return_customer_acceptance",
        "登记客户退回",
        "acceptance",
        "customer_return",
        "acceptancebatch",
    ),
    ("void_acceptance", "作废验收", "acceptance", "void", "acceptancebatch"),
    ("view_acceptance_history", "查看验收历史", "acceptance", "view_history", "acceptancebatch"),
    ("view_settlement_summary", "查看财务汇总", "settlement_summary", "view", "project"),
    ("view_settlement_invoice", "查看发票台账", "settlement_invoice", "view", "settlementinvoice"),
    ("view_settlement_receipt", "查看回款台账", "settlement_receipt", "view", "settlementreceipt"),
    (
        "view_settlement_receivable",
        "查看应收台账",
        "settlement_receivable",
        "view",
        "settlementreceivable",
    ),
    ("create_settlement_invoice", "登记发票", "settlement_invoice", "create", "settlementinvoice"),
    (
        "reverse_settlement_invoice",
        "冲销发票",
        "settlement_invoice",
        "reverse",
        "settlementinvoice",
    ),
    ("create_settlement_receipt", "登记回款", "settlement_receipt", "create", "settlementreceipt"),
    (
        "allocate_settlement_receipt",
        "分配回款",
        "settlement_receipt",
        "allocate",
        "settlementreceipt",
    ),
    (
        "reverse_settlement_receipt",
        "冲销回款",
        "settlement_receipt",
        "reverse",
        "settlementreceipt",
    ),
    (
        "reverse_settlement_allocation",
        "冲销回款分配",
        "settlement_allocation",
        "reverse",
        "receiptallocation",
    ),
    ("establish_project", "确认立项", "project", "establish", "project"),
    ("start_project_execution", "开始执行", "project", "start_execution", "project"),
    (
        "request_final_acceptance",
        "发起最终验收",
        "project",
        "request_final_acceptance",
        "project",
    ),
    ("reopen_project_execution", "退回执行", "project", "reopen_execution", "project"),
    ("start_project_settlement", "进入结算", "project", "start_settlement", "project"),
    ("close_project", "结项", "project", "close", "project"),
)

DEPENDENCIES = {
    "view_acceptance": ("annotation.view_project",),
    "create_acceptance": ("annotation.view_project",),
    "edit_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "submit_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "approve_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "return_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "confirm_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "return_customer_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "void_acceptance": ("annotation.view_project", "annotation.view_acceptance"),
    "view_acceptance_history": ("annotation.view_project", "annotation.view_acceptance"),
    "view_settlement_summary": ("annotation.view_project",),
    "view_settlement_invoice": ("annotation.view_project",),
    "view_settlement_receipt": ("annotation.view_project",),
    "view_settlement_receivable": ("annotation.view_project",),
    "create_settlement_invoice": ("annotation.view_project", "annotation.view_settlement_invoice"),
    "reverse_settlement_invoice": ("annotation.view_project", "annotation.view_settlement_invoice"),
    "create_settlement_receipt": ("annotation.view_project", "annotation.view_settlement_receipt"),
    "allocate_settlement_receipt": (
        "annotation.view_project",
        "annotation.view_settlement_receipt",
    ),
    "reverse_settlement_receipt": ("annotation.view_project", "annotation.view_settlement_receipt"),
    "reverse_settlement_allocation": (
        "annotation.view_project",
        "annotation.view_settlement_receipt",
    ),
    "establish_project": ("annotation.view_project",),
    "start_project_execution": ("annotation.view_project",),
    "request_final_acceptance": ("annotation.view_project",),
    "reopen_project_execution": ("annotation.view_project",),
    "start_project_settlement": ("annotation.view_project",),
    "close_project": ("annotation.view_project",),
}


@pytest.mark.django_db
def test_catalog_extends_43_operations_without_automatic_grants():
    assert len(BASE_BUSINESS_CODES) == 111
    assert len(QUOTATION_AMENDMENT_SCOPES) == 5
    assert set(BUSINESS_CATALOG) == EXPECTED_BUSINESS_CODES | REFINEMENT_CODES
    assert set(BUSINESS_CATALOG) - BASE_BUSINESS_CODES == set(
        QUOTATION_AMENDMENT_SCOPES
    ) | REFINEMENT_CODES | {
        "annotation.view_project_incentive_plans",
        "annotation.view_project_incentive_sensitive_attachments",
        "annotation.link_project_incentive_plans",
        "integration.manage_project_incentive_sync",
        "integration.retry_project_incentive_sync",
        "annotation.configure_output_person_types",
        "annotation.manage_customer_contacts",
        "annotation.manage_customer_visits",
        "annotation.manage_external_people",
        "annotation.manage_project_customers",
        "annotation.manage_project_signing",
        "annotation.view_contracts",
        "annotation.view_customer_contacts",
        "annotation.view_customer_visits",
        "annotation.view_project_signing",
        "integration.configure_contract_sources",
        "integration.read_finance_approval",
        "integration.retry_contract_sync",
        "integration.sync_contracts",
        "integration.view_contract_sync",
        "integration.view_finance_approval",
        "payroll.change_position_costs",
        "payroll.create_position_costs",
        "payroll.delete_position_costs",
        "payroll.import_position_costs",
        "payroll.retry_position_cost_recalculation",
        "payroll.view_current_position_costs",
        "payroll.view_position_costs",
        "annotation.view_operating_reports",
        "annotation.submit_operating_reports",
        "annotation.comment_operating_reports",
        "annotation.view_operating_finance",
        "annotation.manage_operating_sources",
        "annotation.view_cash_journal",
        "annotation.manage_cash_journal",
        "annotation.assign_application_pm",
        "integration.configure_hr_approvals",
        "annotation.bypass_quotation_review",
        "approval.configure_project_approval",
        "approval.reassign_project_approval",
    }
    assert len(BUSINESS_CATALOG) == 174
    # 审批只读查询也已接入；回写与重试仍 pending，接入不代表自动授权。
    assert sum(item.integration_status == "integrated" for item in BUSINESS_CATALOG.values()) == 172
    assert BUSINESS_CATALOG["integration.configure_hr_approvals"].supported_scopes == ("all",)
    child = BUSINESS_CATALOG["annotation.create_subproject"]
    assert (child.object, child.action, child.supported_scopes) == (
        "application",
        "create_subproject",
        ("self", "all"),
    )
    assert BUSINESS_CATALOG["integration.view_approval_events"].integration_status == "integrated"
    assert {
        code for code, item in BUSINESS_CATALOG.items() if item.integration_status == "pending"
    } == {
        "integration.confirm_writeback",
        "integration.retry_sync",
    }
    acceptance_integrated = {
        "view_acceptance",
        "create_acceptance",
        "edit_acceptance",
        "submit_acceptance",
        "approve_acceptance",
        "return_acceptance",
        "confirm_acceptance",
        "return_customer_acceptance",
        "void_acceptance",
        "view_acceptance_history",
        "view_settlement_summary",
        "view_settlement_invoice",
        "view_settlement_receipt",
        "view_settlement_receivable",
        "create_settlement_invoice",
        "reverse_settlement_invoice",
        "create_settlement_receipt",
        "allocate_settlement_receipt",
        "reverse_settlement_receipt",
        "reverse_settlement_allocation",
        "establish_project",
        "start_project_execution",
        "request_final_acceptance",
        "reopen_project_execution",
        "start_project_settlement",
        "close_project",
    }
    items = {item["code"]: item for item in catalog_items()}
    for code, scopes in QUOTATION_AMENDMENT_SCOPES.items():
        assert items[code]["supported_scopes"] == scopes
        assert items[code]["integration_status"] == "integrated"
        assert not items[code]["deprecated"]
        permissions = Permission.objects.filter(
            content_type__app_label="annotation", codename=code.split(".")[1]
        )
        assert list(permissions.values_list("content_type__model", flat=True)) == ["projectquote"]
        assert not permissions.filter(group__isnull=False).exists()
        assert not permissions.filter(user__isnull=False).exists()
        assert not permissions.filter(roleprofile__isnull=False).exists()
    for key, name, object_name, action, owner in DEFINITIONS:
        item = items["annotation." + key]
        assert (item["name"], item["object"], item["action"]) == (name, object_name, action)
        assert item["supported_scopes"] == ["self", "all"]
        assert item["integration_status"] == (
            "integrated" if key in acceptance_integrated else "pending"
        )
        assert not item["deprecated"]
        permissions = Permission.objects.filter(content_type__app_label="annotation", codename=key)
        assert list(permissions.values_list("content_type__model", flat=True)) == [owner]
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    assert AuthorizationBinding.objects.count() == PermissionScope.objects.count() == 0


def test_finite_read_dependencies_are_public_and_do_not_require_whole_ledgers():
    dependency_service = getattr(services, "business_permission_dependencies", None)
    assert callable(dependency_service), "Missing public settlement read-dependency service"
    for code, expected in DEPENDENCIES.items():
        assert dependency_service("annotation." + code) == expected
    assert dependency_service("annotation.not_registered") == ()
    assert dependency_service("hr.view_people") == ()


@pytest.mark.django_db
def test_settlement_helper_grants_only_project_read_and_keeps_other_actor_unprivileged(settings):
    assert util.find_spec("granular_settlement_helpers") is not None, "Missing settlement fixture"
    context = import_module("granular_settlement_helpers").create_settlement_context(settings)
    assert context.project.pm_id == context.person.pk
    assert context.batch.project_id == context.project.pk
    assert str(context.batch.amount) == "100.00"
    assert context.other_person.pk != context.person.pk
    assert services.business_permission_scope(context.actor, "annotation.view_project") == "all"
    assert services.business_permission_scope(context.other, "annotation.view_project") == "none"
    for key, *_ in DEFINITIONS:
        assert services.business_permission_scope(context.actor, "annotation." + key) == "none"
        assert services.business_permission_scope(context.other, "annotation." + key) == "none"
    assert PermissionScope.objects.count() == 1


@pytest.mark.django_db
def test_legacy_financial_capabilities_and_deprecated_sources_survive_integration(settings):
    actor, person = create_ready_actor(settings, suffix="legacy-finance")
    grant_operation(person, "annotation.view_project", "all")
    items = {item["code"]: item for item in catalog_items()}
    for key, expected in (
        ("view_settlement", ["self", "all"]),
        ("manage_settlement", ["all"]),
        ("record_receipt", ["all"]),
    ):
        code = "annotation." + key
        assert code in LEGACY_CATALOG
        assert LEGACY_CATALOG[code][1] == expected
        assert items[code]["deprecated"]
        grant_operation(person, code, "all")
        assert services.project_permission_scope(actor, code) == "all"
