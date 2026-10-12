import json
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import InternalError, connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import (
    AuthorizationBinding,
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)
from modules.organization.models import FeishuDepartmentMapping, Organization, Position

pytestmark = pytest.mark.django_db(transaction=True)


def department(code, *, parent=None, kind="DEPARTMENT", name="待确认部门"):
    return Organization.objects.create(
        organization_code=code, organization_name=name, parent=parent, organization_type=kind
    )


def inventory(tmp_path):
    path = tmp_path / "inventory.json"
    with CaptureQueriesContext(connection) as queries:
        call_command("audit_organization_model", output=str(path), stdout=StringIO())
    assert not any(
        query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "ALTER", "CREATE"))
        for query in queries
    )
    return json.loads(path.read_text(encoding="utf-8"))


def test_inventory_does_not_create_company_or_guess_from_root_name(tmp_path):
    row = department("D-INV", name="某某公司")
    report = inventory(tmp_path)
    assert Organization.objects.count() == 1
    assert report["companies"] == []
    assert report["departments_without_company"] == [row.pk]
    assert report["ownership_candidates"]["departments"] == [
        {"department_id": row.pk, "candidate_company_id": None}
    ]
    assert report["database"]["read_only"] is True
    assert report["database"]["isolation"] == "repeatable read"
    assert report["ready_for_company_backfill"] is False


def test_inventory_company_ancestor_is_only_a_candidate(tmp_path):
    company = department("C", kind="COMPANY")
    child = department("D", parent=company)
    role = Position.objects.create(position_code="P", position_name="工程师", organization=child)
    report = inventory(tmp_path)
    assert report["companies"][0]["organization_id"] == company.pk
    assert report["departments_without_company"] == [child.pk]
    assert report["positions_without_company"] == [role.pk]
    assert report["ownership_candidates"]["departments"] == [
        {"department_id": child.pk, "candidate_company_id": company.pk}
    ]
    assert report["ownership_candidates"]["positions"] == [
        {"position_id": role.pk, "candidate_company_id": company.pk}
    ]


def test_inventory_detects_cycle_without_hanging(tmp_path):
    first = department("A")
    second = department("B", parent=first)
    Organization.objects.filter(pk=first.pk).update(parent=second)
    report = inventory(tmp_path)
    assert report["department_cycles"] == [[first.pk, second.pk]]


def test_inventory_checks_projection_missing_assignments_and_dates(tmp_path):
    first, second = department("A"), department("B")
    person = Person.objects.create(
        name="不应输出的姓名", employee_no="PRIVATE-NO", organization=first
    )
    missing = Person.objects.create(name="缺任职", employee_no="E2")
    assignment = EmploymentAssignment.objects.create(
        person=person, organization=second, effective_from=timezone.localdate(), job_level="P3"
    )
    future = EmploymentAssignment.objects.create(
        person=missing,
        organization=first,
        is_primary=False,
        effective_from=timezone.localdate() + timedelta(days=2),
        effective_to=timezone.localdate(),
    )
    report = inventory(tmp_path)
    assert report["people_without_current_primary_assignment"] == [missing.pk]
    assert report["assignment_projection_conflicts"] == [
        {
            "person_id": person.pk,
            "assignment_id": assignment.pk,
            "fields": ["organization_id", "job_level"],
        }
    ]
    assert report["invalid_assignment_periods"] == [future.pk]
    assert "不应输出的姓名" not in json.dumps(report, ensure_ascii=False)
    assert "PRIVATE-NO" not in json.dumps(report)


def test_inventory_reports_duplicate_positions_by_id_without_merging(tmp_path):
    first, second = department("A"), department("B")
    positions = [
        Position.objects.create(position_code=str(i), position_name="工程师", organization=org)
        for i, org in enumerate([first, second])
    ]
    report = inventory(tmp_path)
    assert report["duplicate_position_names"] == [
        {"position_name": "工程师", "position_ids": [row.pk for row in positions]}
    ]
    assert Position.objects.count() == 2


def test_inventory_includes_authorization_and_identity_dependencies_without_secrets(tmp_path):
    org = department("D")
    person = Person.objects.create(name="人员", employee_no="PRIVATE-NO")
    user = User.objects.create_user(username="private-username", password="DO-NOT-REPORT")
    link = UserPersonLink.objects.create(user=user, person=person, created_by=user)
    role = RoleProfile.objects.create(group=Group.objects.create(name="角色"))
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="department", department=org, reason="不可输出的原因"
    )
    permission = Permission.objects.get(content_type__app_label="hr", codename="view_people")
    scope = PermissionScope.objects.create(
        binding=binding, permission=permission, scope="departments"
    )
    scope.departments.add(org)
    scope.people.add(person)
    mapping = FeishuDepartmentMapping.objects.create(
        tenant_key="tenant", external_id="department", organization=org
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id="app",
        tenant_key="tenant",
        open_id="PRIVATE-OPEN",
        employee_no="PRIVATE-NO",
    )
    grant = LoginGrant.objects.create(user=user, tenant_key="tenant", employee_no="PRIVATE-NO")
    report = inventory(tmp_path)
    assert report["authorization"]["bindings"][0]["department_id"] == org.pk
    assert report["authorization"]["scopes"][0]["department_ids"] == [org.pk]
    assert report["authorization"]["scopes"][0]["person_ids"] == [person.pk]
    assert report["identity_dependencies"]["user_person_links"][0]["id"] == link.pk
    assert report["identity_dependencies"]["feishu_identities"][0]["id"] == identity.pk
    assert report["identity_dependencies"]["login_grants"][0]["id"] == grant.pk
    assert report["feishu_department_mappings"][0]["mapping_id"] == mapping.pk
    encoded = json.dumps(report, ensure_ascii=False)
    for secret in (
        "private-username",
        "DO-NOT-REPORT",
        "PRIVATE-NO",
        "PRIVATE-OPEN",
        "不可输出的原因",
    ):
        assert secret not in encoded


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_inventory_reports_permission_mode_without_cutover(tmp_path, mode):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": mode})
    report = inventory(tmp_path)
    assert report["authorization"]["mode"] == mode
    assert BusinessPermissionCutover.objects.get(pk=1).mode == mode


def test_inventory_stops_model_queries_on_unknown_old_migration(tmp_path):
    recorder = MigrationRecorder(connection)
    name = "0002_company_positions_and_permission"
    recorder.record_applied("organization", name)
    try:
        report = inventory(tmp_path)
        assert report["migrations"]["old_organization_migration_applied"] is True
        assert ["organization", name] in report["migrations"]["unknown_applied"]
        assert report["collection_status"] == "MIGRATION_REVIEW_REQUIRED"
        assert report["ready_for_company_backfill"] is False
        assert report["model_collection_available"] is False
    finally:
        recorder.record_unapplied("organization", name)


def test_inventory_refuses_to_overwrite_existing_evidence(tmp_path):
    output = tmp_path / "inventory.json"
    output.write_text("原始证据", encoding="utf-8")
    with pytest.raises(CommandError, match="已存在"):
        call_command("audit_organization_model", output=str(output))
    assert output.read_text(encoding="utf-8") == "原始证据"


def test_inventory_unknown_unrelated_migration_keeps_readout_but_blocks_upgrade(tmp_path):
    department("D")
    recorder = MigrationRecorder(connection)
    name = "unrecognized_inventory_test_migration"
    recorder.record_applied("annotation", name)
    try:
        report = inventory(tmp_path)
        assert report["model_collection_available"] is True
        assert report["collection_status"] == "MIGRATION_REVIEW_REQUIRED"
        assert report["ready_for_company_backfill"] is False
        assert report["physical_schema"]["row_counts"]["organization"] == 1
        assert report["missing_model_columns"] == []
    finally:
        recorder.record_unapplied("annotation", name)


def test_postgresql_rejects_accidental_write_during_inventory(tmp_path, monkeypatch):
    from modules.organization.use_cases import model_inventory

    def accidental_write():
        department("SHOULD-NOT-EXIST")

    monkeypatch.setattr(model_inventory, "_structure_inventory", accidental_write)
    output = tmp_path / "inventory.json"
    with pytest.raises(InternalError, match="read-only transaction"):
        call_command("audit_organization_model", output=str(output))
    assert not Organization.objects.filter(organization_code="SHOULD-NOT-EXIST").exists()
    assert not output.exists()
    with connection.cursor() as cursor:
        cursor.execute("SHOW transaction_read_only")
        assert cursor.fetchone()[0] == "off"


def test_inventory_refuses_nested_transaction(tmp_path):
    with transaction.atomic(), pytest.raises(CommandError, match="不能嵌套"):
        call_command("audit_organization_model", output=str(tmp_path / "inventory.json"))
