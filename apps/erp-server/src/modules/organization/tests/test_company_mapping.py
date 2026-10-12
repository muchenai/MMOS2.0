"""公司扩展回填：无默认写入、明确 ID、全量校验与原子审计。"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections
from django.utils import timezone

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import User
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def roster(tmp_path):
    company = Organization.objects.create(
        organization_code="COMPANY",
        organization_name="重庆沐晨人工智能科技有限公司",
        organization_type="COMPANY",
    )
    department = Organization.objects.create(organization_code="D1", organization_name="部门")
    position = Position.objects.create(
        position_code="P1",
        position_name="工程师",
        organization=department,
    )
    person = Person.objects.create(
        name="人员", employee_no="E1", organization=department, position=position
    )
    unassigned = Person.objects.create(name="尚无任职", employee_no="E2")
    assignment = EmploymentAssignment.objects.create(
        person=person,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    admin = User.objects.create(username="mapping-admin", is_active=True, is_superuser=True)
    inventory = tmp_path / "inventory.json"
    call_command("audit_organization_model", output=str(inventory), stdout=StringIO())
    manifest = {
        "inventory_digest": hashlib.sha256(inventory.read_bytes()).hexdigest(),
        "departments": [{"department_id": department.pk, "company_id": company.pk}],
        "positions": [{"position_id": position.pk, "company_id": company.pk}],
        "people": [{"person_id": p.pk, "company_id": company.pk} for p in [person, unassigned]],
        "assignments": [{"assignment_id": assignment.pk, "company_id": company.pk}],
    }
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return locals()


def invoke(r, *, apply=False):
    output = StringIO()
    call_command(
        "apply_company_mapping",
        manifest=str(r["path"]),
        inventory=str(r["inventory"]),
        confirmed_by=r["admin"].pk,
        apply=apply,
        stdout=output,
    )
    return json.loads(output.getvalue())


def rewrite(r):
    r["path"].write_text(json.dumps(r["manifest"]), encoding="utf-8")


def test_default_dry_run_does_not_write_company_or_audit(roster):
    r = roster
    result = invoke(r)
    assert result["mode"] == "DRY_RUN"
    assert result["changes"] == {"departments": 1, "positions": 1, "people": 2, "assignments": 1}
    for name in ["department", "position", "person", "unassigned", "assignment"]:
        r[name].refresh_from_db()
        assert r[name].company_id is None
    assert not BusinessOperation.objects.exists()


def test_apply_preserves_ids_history_and_noop_does_not_rewrite(roster):
    r = roster
    invoke(r, apply=True)
    stamps = {}
    for name in ["department", "position", "person", "unassigned", "assignment"]:
        r[name].refresh_from_db()
        assert r[name].company_id == r["company"].pk
        stamps[name] = r[name].updated_at
    assert r["assignment"].company_name_snapshot is None
    assert r["assignment"].department_name_snapshot is None
    assert r["assignment"].effective_from == timezone.localdate()
    assert r["person"].organization_id == r["department"].pk
    assert r["person"].position_id == r["position"].pk
    assert EmploymentAssignment.objects.count() == 1
    assert BusinessOperation.objects.count() == 1
    operation = BusinessOperation.objects.get()
    assert operation.actor_id == r["admin"].pk
    assert operation.after["inventory_digest"] == r["manifest"]["inventory_digest"]
    assert invoke(r, apply=True)["changes"] == {
        "departments": 0,
        "positions": 0,
        "people": 0,
        "assignments": 0,
    }
    for name, stamp in stamps.items():
        r[name].refresh_from_db()
        assert r[name].updated_at == stamp
    assert BusinessOperation.objects.count() == 1


def test_inventory_reports_confirmed_company_after_apply(roster, tmp_path):
    r = roster
    invoke(r, apply=True)
    output = tmp_path / "after.json"
    call_command("audit_organization_model", output=str(output), stdout=StringIO())
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["departments_without_company"] == []
    assert report["positions_without_company"] == []


def test_inventory_from_other_database_is_rejected(roster):
    r = roster
    report = json.loads(r["inventory"].read_text(encoding="utf-8"))
    report["database"]["name"] = "other_database"
    r["inventory"].write_text(json.dumps(report), encoding="utf-8")
    r["manifest"]["inventory_digest"] = hashlib.sha256(r["inventory"].read_bytes()).hexdigest()
    rewrite(r)
    with pytest.raises(CommandError, match="数据库"):
        invoke(r, apply=True)
    assert not BusinessOperation.objects.exists()


def test_current_projection_drift_omitted_from_old_inventory_is_rejected(roster):
    r = roster
    Person.objects.filter(pk=r["person"].pk).update(job_level="changed")
    with pytest.raises(CommandError, match="投影"):
        invoke(r, apply=True)
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize("group", ["departments", "positions", "people", "assignments"])
def test_missing_mapping_rejects_without_partial_writes(roster, group):
    r = roster
    r["manifest"][group].pop()
    rewrite(r)
    with pytest.raises(CommandError, match="完整"):
        invoke(r, apply=True)
    assert (
        not Organization.objects.exclude(organization_type="COMPANY").exclude(company=None).exists()
    )
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize("kind", ["duplicate", "boolean_id", "digest", "wrong_company", "unknown"])
def test_malformed_mapping_rejects(roster, kind):
    r = roster
    if kind == "duplicate":
        r["manifest"]["positions"] *= 2
    elif kind == "boolean_id":
        r["manifest"]["departments"][0]["department_id"] = True
    elif kind == "digest":
        r["manifest"]["inventory_digest"] = "0" * 64
    elif kind == "unknown":
        r["manifest"]["unsafe"] = True
    else:
        r["manifest"]["assignments"][0]["company_id"] = r["department"].pk
    rewrite(r)
    with pytest.raises(CommandError):
        invoke(r, apply=True)
    assert not BusinessOperation.objects.exists()
    assert Person.objects.filter(company__isnull=True).count() == 2


def test_stale_inventory_rejects(roster):
    r = roster
    Position.objects.filter(pk=r["position"].pk).update(position_name="修改后的职位")
    with pytest.raises(CommandError, match="盘点"):
        invoke(r, apply=True)
    assert not BusinessOperation.objects.exists()


def test_non_superuser_cannot_confirm_mapping(roster):
    r = roster
    r["admin"].is_superuser = False
    r["admin"].save()
    with pytest.raises(CommandError, match="管理员"):
        invoke(r, apply=True)
    assert not BusinessOperation.objects.exists()


def test_audit_failure_rolls_back_all_modules(roster, monkeypatch):
    r = roster

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("modules.audit.services.record_business_operation", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        invoke(r, apply=True)
    assert Person.objects.filter(company__isnull=True).count() == 2
    assert Position.objects.filter(company__isnull=True).count() == 1
    assert Organization.objects.get(pk=r["department"].pk).company_id is None


def test_concurrent_confirmation_only_writes_once(roster):
    r = roster

    def confirm():
        close_old_connections()
        try:
            return invoke(r, apply=True)["changes"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: confirm(), range(2)))
    assert sorted(result["people"] for result in results) == [0, 2]
    assert BusinessOperation.objects.count() == 1
    r["person"].refresh_from_db()
    assert r["person"].assignment_version == 1


def test_existing_conflicting_company_is_never_overwritten(roster):
    r = roster
    Person.objects.filter(pk=r["person"].pk).update(company_id=r["department"].pk)
    with pytest.raises(CommandError, match="归属冲突"):
        invoke(r, apply=True)
    r["person"].refresh_from_db()
    assert r["person"].company_id == r["department"].pk
    assert not BusinessOperation.objects.exists()


@pytest.mark.parametrize("confirmed", [True, False])
def test_mapping_handles_company_positions_without_guessing_missing_ownership(roster, confirmed):
    r = roster
    new = Position.objects.create(
        position_code="company-only",
        position_name="公司职位",
        company=r["company"] if confirmed else None,
    )
    new_stamp = new.updated_at
    new_inventory = r["inventory"].with_name("with-company-position.json")
    call_command("audit_organization_model", output=str(new_inventory), stdout=StringIO())
    r["inventory"] = new_inventory
    r["manifest"]["inventory_digest"] = hashlib.sha256(new_inventory.read_bytes()).hexdigest()
    r["manifest"]["positions"].append({"position_id": new.pk, "company_id": r["company"].pk})
    rewrite(r)
    if confirmed:
        result = invoke(r, apply=True)
        assert result["changes"]["positions"] == 1
        new.refresh_from_db()
        assert new.organization_id is None and new.updated_at == new_stamp and new.version == 0
    else:
        with pytest.raises(CommandError):
            invoke(r, apply=True)
        r["department"].refresh_from_db()
        assert r["department"].company_id is None and not BusinessOperation.objects.exists()
