"""导入回执是新增技术表；升级不伪造历史导入、不改变人员或任职。"""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_receipt_upgrade_preserves_existing_people_assignments_and_changes():
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    previous = [("hr", "0014_assignment_command_receipts")]
    try:
        executor.migrate(previous)
        old = MigrationExecutor(connection).loader.project_state(previous).apps
        company = old.get_model("organization", "Organization").objects.create(
            organization_code="receipt-upgrade",
            organization_name="历史公司",
            organization_type="COMPANY",
        )
        department = old.get_model("organization", "Organization").objects.create(
            organization_code="receipt-department",
            organization_name="历史部门",
            company=company,
            parent=company,
        )
        person = old.get_model("hr", "Person").objects.create(
            employee_no="UPGRADE-1", name="历史人员", company=company, organization=department
        )
        assignment = old.get_model("hr", "EmploymentAssignment").objects.create(
            person=person, company=company, organization=department, effective_from="2026-01-01"
        )
        change = old.get_model("hr", "PersonnelChange").objects.create(
            person=person,
            assignment=assignment,
            status="APPLIED",
            idempotency_key="historical-manual",
            request_digest="a" * 64,
            result_version=0,
            details={"source": "MANUAL_ASSIGNMENT"},
        )
        evidence = {
            name: (row.pk, old.get_model("hr", name).objects.values().get(pk=row.pk))
            for name, row in (
                ("Person", person),
                ("EmploymentAssignment", assignment),
                ("PersonnelChange", change),
            )
        }
        MigrationExecutor(connection).migrate(leaves)
        final = MigrationExecutor(connection).loader.project_state(leaves).apps
        for name, (pk, values) in evidence.items():
            assert final.get_model("hr", name).objects.values(*values).get(pk=pk) == values
        assert not final.get_model("hr", "DirectoryPersonImportReceipt").objects.exists()
        upgraded = final.get_model("hr", "PersonnelChange").objects.get(pk=change.pk)
        for field in (
            "source_event_id",
            "approval_evidence_id",
            "source_key",
            "company_id",
            "change_type",
            "effective_at",
            "access_cutoff_at",
            "expected_version",
            "applied_at",
        ):
            assert getattr(upgraded, field) is None
        assert upgraded.error_code == ""
        assert not final.get_model("integration", "ApprovalEvidence").objects.exists()
        assert not final.get_model("hr", "Resignation").objects.exists()
        assert not final.get_model("hr", "ProbationConversion").objects.exists()
    finally:
        MigrationExecutor(connection).migrate(leaves)
