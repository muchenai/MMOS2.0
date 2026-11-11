from modules.iam.use_cases.permission_conversion import mapped_operations


def test_coarse_management_cannot_infer_billing_arrangement_permission():
    assert "annotation.manage_billing_applications" not in {
        code for code, _ in mapped_operations("annotation.manage_all_projects", "all", "allow")
    }


def test_explicit_billing_arrangement_keeps_its_scope_during_conversion():
    assert mapped_operations("annotation.manage_billing_applications", "self", "allow") == [
        ("annotation.manage_billing_applications", "self")
    ]
