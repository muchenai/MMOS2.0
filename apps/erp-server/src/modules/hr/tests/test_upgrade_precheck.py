from modules.hr.use_cases.upgrade_precheck import compare_inventories, precheck_rows


def test_precheck_retains_identity_contract_project_and_attachment_issues_without_pii():
    result = precheck_rows(
        {
            "person": [{"person_id": 1, "employee_no": "MCE00000001", "employment_status": None}],
            "candidate": [
                {"id": 2, "details": {"name": "不得输出姓名", "identity_number": "不得输出证件"}}
            ],
            "project_member": [
                {"id": 1, "external_subject_id": 3, "project_id": 1, "status": "ACTIVE"},
                {"id": 2, "external_subject_id": 3, "project_id": 2, "status": "ACTIVE"},
            ],
            "employment_contract": [{"id": 3, "details": {"pdf_path": "private/contract.pdf"}}],
        }
    )
    codes = {item["code"] for item in result["issues"]}
    assert {
        "employment_status_unconfirmed",
        "recruitment_number_missing_or_duplicate",
        "external_project_conflict",
        "contract_owner_or_term_unverified",
        "attachment_owner_unverified",
    } <= codes
    assert "不得输出" not in str(result)
    assert "private/contract" not in str(result)


def test_upgrade_comparison_accepts_added_fields_and_reports_data_and_permission_changes():
    before = {
        "migrations": [["hr", "old"]],
        "tables": {
            "person": {"columns": ["id", "status"], "count": 1, "rows": {"old": 1}},
            "auth_permission": {"columns": ["id", "code"], "count": 1, "rows": {"p1": 1}},
        },
    }
    after = {
        "migrations": [["hr", "old"], ["hr", "new"]],
        "tables": {
            "person": {"columns": ["id", "status", "new_date"], "count": 1, "rows": {"old": 1}},
            "auth_permission": {"columns": ["id", "code"], "count": 2, "rows": {"p1": 1, "p2": 1}},
        },
    }
    result = compare_inventories(before, after)
    assert result["new_columns"] == {"person": ["new_date"]}
    assert result["differences"][0]["table"] == "auth_permission"
    assert result["applied_migrations"] == [["hr", "new"]]
    assert result["state"] == "DIFFERENCES_REQUIRE_REVIEW"


def test_precheck_reports_malformed_json_and_nonexistent_attachment_owner():
    result = precheck_rows(
        {
            "employment_contract": [
                {
                    "id": 1,
                    "details": {
                        "person_id": {"unexpected": 7},
                        "terms": [],
                        "pdf_path": "hidden.pdf",
                    },
                }
            ],
            "hr_onboardingmaterialintake": [
                {"id": 2, "receipt_id": 999, "attachment_paths": {"resume": "private.pdf"}}
            ],
        }
    )
    codes = [row["code"] for row in result["issues"]]
    assert codes.count("attachment_owner_unverified") == 2
    assert "contract_owner_or_term_unverified" in codes
    assert "hidden.pdf" not in str(result) and "private.pdf" not in str(result)
