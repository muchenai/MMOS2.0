from modules.iam.authorization_schemas import AuthorizationScopeInput
from modules.iam.permission_catalog import catalog_items


def test_every_editable_catalogue_scope_is_accepted_by_configuration_contract():
    for item in catalog_items():
        if item["deprecated"] or item["integration_status"] != "integrated":
            continue
        for scope in item["supported_scopes"]:
            AuthorizationScopeInput.model_validate(
                {
                    "permission_code": item["code"],
                    "scope": scope,
                    "department_ids": [1] if scope == "departments" else [],
                    "person_ids": [1] if scope == "people" else [],
                }
            )


def test_project_member_ceilings_are_configurable_separately_from_pm_view_rights():
    items = {row["code"]: row for row in catalog_items()}
    for key in (
        "management_link",
        "trial_review",
        "output_config",
        "acceptance",
        "recruitment",
        "quote",
        "value",
        "cost",
        "profit",
        "invoice",
        "receipt",
    ):
        code = "annotation.delegate_project_member_" + key
        assert code in items
        assert items[code]["supported_scopes"] == ["self"]
        assert items[code]["integration_status"] == "integrated"


def test_catalogue_explains_company_boundary_and_business_dependencies():
    items = {row["code"]: row for row in catalog_items()}
    assert "所属公司" in items["annotation.view_contracts"]["scope_description"]
    assert "annotation.view_customers" in items["annotation.edit_customer"]["dependencies"]
    assert "annotation.allocate_cash_entry" in items["annotation.create_cash_entry"]["dependencies"]
    assert any("数学" in text for text in items["annotation.view_operating_cost"]["conditions"])
    close = items["annotation.close_project_manually"]
    assert close["dependencies"] == ["annotation.view_project"]
    assert close["supported_scopes"] == ["all"]
    assert any("PMO" in text for text in close["conditions"])
    detail = items["annotation.view_project_cost_details"]
    assert detail["dependencies"] == ["annotation.view_operating_cost"]
    assert detail["supported_scopes"] == ["self", "all"]
    assert any("项目主库" in text for text in detail["conditions"])
    assert all(item["scope_description"] for item in items.values())


def test_statement_import_actions_require_the_cash_journal_they_are_entered_from():
    items = {row["code"]: row for row in catalog_items()}
    for key in (
        "import_bank_statements",
        "post_bank_statements",
        "match_bank_statements",
        "cancel_bank_imports",
    ):
        item = items["annotation." + key]
        assert item["dependencies"] == ["annotation.view_cash_journal"], key
        assert any("日记账「导入流水」" in text for text in item["conditions"]), key
    for key in ("view_bank_sources", "confirm_bank_opening", "view_bank_accounts"):
        assert "annotation.view_cash_journal" not in items["annotation." + key]["dependencies"]
