"""Every grantable permission can be found under a real menu page of the admin UI."""

import re
from collections import Counter
from pathlib import Path

from modules.iam.authorization_schemas import AuthorizationCatalogItem, AuthorizationMenuPage
from modules.iam.finance_field_catalog import FINANCE_PERMISSION_FIELDS, RESOURCE_LABELS
from modules.iam.permission_catalog import PERMISSION_CATALOG, catalog_items
from modules.iam.permission_descriptions import DESCRIPTIONS
from modules.iam.permission_locations import (
    CODE_PLACEMENTS,
    FINANCE_RESOURCE_PLACEMENTS,
    MENU_PAGES,
    OBJECT_PLACEMENTS,
    PAGES,
    UNMAPPED_PAGE,
    menu_pages,
)

NAVIGATION = Path(__file__).resolve().parents[3] / "apps/web-admin/src/app/navigation.tsx"
# Navigation keys built from imported constants instead of literal routes.
CONSTANT_ROUTES = {"/hr-approvals"}


def items_by_code():
    return {item["code"]: item for item in catalog_items()}


def test_every_catalogue_permission_has_a_registered_page():
    items = catalog_items()
    assert len(items) == len(PERMISSION_CATALOG)
    assert [i["code"] for i in items if i["page_key"] == UNMAPPED_PAGE] == []
    assert all(i["page_key"] in PAGES for i in items)
    assert all(i["kind"] and i["kind_label"] for i in items)


def test_registry_has_no_dead_or_inconsistent_entries():
    assert len(PAGES) == len(MENU_PAGES)
    routes = [page.route for page in MENU_PAGES if page.route]
    assert len(routes) == len(set(routes))
    objects = {definition.object for definition in PERMISSION_CATALOG.values()}
    assert set(OBJECT_PLACEMENTS) <= objects
    assert set(CODE_PLACEMENTS) <= set(PERMISSION_CATALOG)
    assert set(FINANCE_RESOURCE_PLACEMENTS) == set(RESOURCE_LABELS)
    placements = [*OBJECT_PLACEMENTS.values(), *CODE_PLACEMENTS.values()]
    for placement in [*placements, *FINANCE_RESOURCE_PLACEMENTS.values()]:
        assert placement.page in PAGES
        assert placement.page not in placement.also
        assert set(placement.also) <= set(PAGES)


def test_menu_entry_conditions_reference_grantable_permissions():
    for page in MENU_PAGES:
        for group in page.entry:
            assert group
            for code in group:
                definition = PERMISSION_CATALOG[code]
                assert not definition.deprecated, (page.key, code)
                assert definition.integration_status == "integrated", (page.key, code)


def test_customer_entry_and_field_dependencies_are_independent_of_finance():
    items = items_by_code()
    assert ("annotation.view_customers",) in PAGES["customers"].entry
    assert ("annotation.create_customer",) in PAGES["customers"].entry
    assert items["iam.fin_customer_customer_name_edit"]["dependencies"] == [
        "iam.fin_customer_customer_name_view"
    ]
    for code, (field, _) in FINANCE_PERMISSION_FIELDS.items():
        assert ("iam.access_finance" in items[code]["dependencies"]) == (
            field.resource != "customer"
        )


def test_project_people_menu_accepts_either_directory_or_scheduling_access():
    page = PAGES["project_people"]
    assert set(page.entry) == {
        ("annotation.view_project",),
        ("annotation.read_personnel_schedule",),
    }
    assert "/project-personnel" not in {page.route for page in MENU_PAGES}
    assert "project_people" in items_by_code()["annotation.view_project"]["also_on_pages"]


def test_company_tab_is_an_entry_to_organization_maintenance():
    items = items_by_code()
    assert ("organization.view_companies",) in PAGES["organization"].entry
    assert items["organization.view_companies"]["kind"] == "entry"
    assert items["organization.view_companies"]["page_area"] == "公司"
    for code in ("organization.edit_company", "organization.set_company_status"):
        assert items[code]["page_key"] == "organization"
        assert items[code]["kind"] == "operation"


def test_person_link_permission_does_not_claim_a_removed_page_button():
    item = items_by_code()["iam.manage_person_links"]
    assert item["page_key"] == "people"
    assert item["page_area"].startswith("无页面按钮")
    for name in ("查看同步批次", "生成同步预览", "维护飞书映射", "编辑人员资料"):
        assert name in item["description"]


def test_kinds_separate_fields_gates_delegations_and_scope_extensions():
    items = items_by_code()
    kinds = Counter(item["kind"] for item in items.values())
    assert kinds["field"] == len(FINANCE_PERMISSION_FIELDS)
    assert kinds["delegation"] == 12
    assert items["annotation.delegate_project_member_management_link"]["kind"] == "delegation"
    assert "annotation.delegate_project_member_trial_pass" not in items
    assert "annotation.delegate_project_member_trial_fail" not in items
    assert items["annotation.delegate_project_member_training_assess"]["kind"] == "delegation"
    assert [c for c, i in items.items() if i["kind"] == "module_gate"] == ["iam.access_finance"]
    assert {c for c, i in items.items() if i["kind"] == "scope_extension"} == {
        "annotation.view_all_requirements",
        "annotation.view_part_time_settlements_all",
        "audit.view_all_audit_events",
    }
    assert items["annotation.view_bank_accounts"]["kind"] == "entry"
    assert items["annotation.manage_bank_accounts"]["kind"] == "operation"


def test_known_misfiled_permissions_land_on_their_menu_pages():
    items = items_by_code()
    expected = {
        "annotation.view_bank_accounts": "banking",
        "annotation.manage_bank_transfers": "banking",
        "annotation.import_bank_statements": "cash_journal",
        "annotation.view_cash_journal": "cash_journal",
        "annotation.view_cash_balance": "finance_home",
        "annotation.view_customer_contacts": "customers",
        "annotation.view_customer_visits": "customers",
        "annotation.view_monthly_attendance": "output_attendance",
        "annotation.view_attendance_month_summary": "output_attendance",
        "annotation.read_personnel_schedule": "project_people",
        "annotation.view_part_time_settlements_all": "finance_approvals",
        "annotation.manage_billing_applications": "billing_arrangement",
        "integration.view_sync": "directory_sync",
        "approval.configure_project_approval": "project_settings",
        "iam.access_finance": "finance_module",
    }
    assert {code: items[code]["page_key"] for code in expected} == expected
    assert items["annotation.view_cash_balance"]["page_area"] == "收支分析"
    assert items["annotation.close_project_manually"]["page_area"] == "项目详情 · 项目结束"
    detail = items["annotation.view_project_cost_details"]
    assert (detail["page_key"], detail["page_area"], detail["kind"]) == (
        "projects",
        "项目详情 · 成本与利润",
        "operation",
    )
    # The finance home is the workbench's first tab, not a finance menu item.
    assert PAGES["finance_home"].path == ("工作台", "财务首页")
    assert not PAGES["finance_home"].in_navigation
    assert "cash_journal" in items["annotation.view_cash_balance"]["also_on_pages"]
    assert "renewals" in items["hr.change_employmentcontract"]["also_on_pages"]


def test_statement_import_permissions_follow_the_journal_entry_point():
    items = items_by_code()
    expected = {
        "import_bank_statements": ("cash_journal", "导入流水", ["banking"]),
        "post_bank_statements": ("cash_journal", "导入流水 · 预览审核", ["banking"]),
        "match_bank_statements": ("cash_journal", "导入流水 · 预览审核", ["banking"]),
        "cancel_bank_imports": ("banking", "账户详情 · 导入记录", ["cash_journal"]),
        "view_bank_sources": ("banking", "账户详情 · 导入记录", ["cash_journal"]),
        "confirm_bank_opening": ("banking", "账户详情 · 期初", ["cash_journal"]),
    }
    for key, (page, area, also) in expected.items():
        item = items["annotation." + key]
        assert (item["page_key"], item["page_area"], item["also_on_pages"]) == (page, area, also)
        assert item["kind"] == "operation", key
    # Account maintenance itself stays on the bank account page.
    assert items["annotation.manage_bank_accounts"]["page_key"] == "banking"
    assert items["annotation.manage_bank_accounts"]["also_on_pages"] == []


def test_finance_fields_carry_backend_labels_for_every_resource():
    items = items_by_code()
    resources = set()
    for code, (field, _action) in FINANCE_PERMISSION_FIELDS.items():
        item = items[code]
        resources.add(field.resource)
        assert item["finance_resource_label"] == RESOURCE_LABELS[field.resource]
        assert item["finance_field_name"] == field.name
        assert item["finance_action_label"]
        assert item["page_key"] == FINANCE_RESOURCE_PLACEMENTS[field.resource].page
    # bank and cash_balance were missing from the former frontend matrix labels.
    assert {"bank", "cash_balance"} <= resources
    assert items["annotation.view_bank_accounts"]["finance_resource_label"] is None


def test_descriptions_moved_from_frontend_overlay_are_served():
    items = items_by_code()
    assert len(DESCRIPTIONS) == 88
    assert items["payroll.confirm_statutory_imports"]["page_key"] == "monthly_salary_trial"
    assert items["payroll.view_monthly_salary_trial"]["page_key"] == "monthly_salary_trial"
    assert items["hr.record_renewal_salary"]["page_key"] == "renewals"
    assert items["hr.view_person_bank_details"]["page_key"] == "people"
    for code in DESCRIPTIONS:
        assert items[code]["description"] == DESCRIPTIONS[code]
    assert items["annotation.view_acceptance_history"]["description"].startswith("独立查看")
    assert items["iam.fin_bank_account_number_view"]["description"]


def test_payroll_permissions_use_the_same_plain_names_as_the_admin_pages():
    items = items_by_code()
    for code, title, action in (
        ("view_monthly_salary_trial", "月薪试算", "查看月薪试算"),
        ("correct_statutory_tax", "月薪试算", "更正并确认整月个税"),
        ("prepare_monthly_salary", "月薪核对归档", "执行月薪试算核对"),
        ("reopen_monthly_salary", "月薪核对归档", "重算并更正月薪"),
        ("generate_funding_estimates", "发薪备资预估", "生成发薪备资预估"),
        ("view_payslips", "每月工资条", "查看员工工资条"),
    ):
        item = items[f"payroll.{code}"]
        assert PAGES[item["page_key"]].path == ("薪资管理", title)
        assert item["name"] == action


def test_catalogue_and_menu_pages_validate_against_the_contract():
    for item in catalog_items():
        AuthorizationCatalogItem.model_validate(item)
    pages = menu_pages()
    assert [page["order"] for page in pages] == list(range(len(MENU_PAGES)))
    for page in pages:
        AuthorizationMenuPage.model_validate(page)
        assert page["section"] == page["menu_path"][0]


def navigation_entries():
    source = NAVIGATION.read_text(encoding="utf-8")
    pattern = r"key:\s*['\"](/[^'\"]*)['\"]\s*,\s*label:\s*['\"]([^'\"]+)['\"]"
    entries = {}
    for route, label in re.findall(pattern, source):
        entries.setdefault(route, set()).add(label)
    return entries


def test_registered_menu_pages_match_frontend_navigation_routes_and_labels():
    navigation = navigation_entries()
    assert navigation, "navigation.tsx no longer matches the route/label pattern"
    for page in MENU_PAGES:
        if not page.in_navigation or page.route in CONSTANT_ROUTES:
            continue
        assert page.route in navigation, page.key
        assert navigation[page.route] & {page.path[-1], *page.labels}, page.key
    registered = {page.route for page in MENU_PAGES}
    assert set(navigation) - registered == set()
