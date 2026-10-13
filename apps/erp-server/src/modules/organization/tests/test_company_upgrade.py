"""离线单公司初始化：不切换权限、不伪造任职，拒绝不完整或过期清单。"""

import hashlib
import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import BusinessPermissionCutover, User
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def source(tmp_path):
    admin = User.objects.create(username="upgrade-admin", is_superuser=True, is_active=True)
    root = Organization.objects.create(organization_code="R", organization_name="旧根部门")
    child = Organization.objects.create(
        organization_code="C", organization_name="子部门", parent=root
    )
    person = Person.objects.create(employee_no="UNCHANGED", name="无任职人员")
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    inventory = tmp_path / "inventory.json"
    call_command("audit_organization_model", output=str(inventory), stdout=StringIO())
    manifest = {
        "inventory_digest": hashlib.sha256(inventory.read_bytes()).hexdigest(),
        "company_name": "重庆沐晨人工智能科技有限公司",
        "root_department_ids": [root.pk],
    }
    path = tmp_path / "manifest.json"
    return locals()


def invoke(source, apply=False):
    source["path"].write_text(json.dumps(source["manifest"]), encoding="utf-8")
    out = StringIO()
    call_command(
        "initialize_company_upgrade",
        manifest=str(source["path"]),
        inventory=str(source["inventory"]),
        confirmed_by=source["admin"].pk,
        apply=apply,
        stdout=out,
    )
    return json.loads(out.getvalue())


def test_dry_run_is_zero_write(source):
    before = list(Organization.objects.values())
    result = invoke(source)
    assert result["mode"] == "DRY_RUN"
    assert result["root_department_count"] == 1
    assert list(Organization.objects.values()) == before
    assert not BusinessOperation.objects.exists()


def test_apply_attaches_only_roots_preserves_mode_and_does_not_backfill_people(source):
    r = source
    original = list(Person.objects.values())
    result = invoke(r, True)
    company = Organization.objects.get(pk=result["company_id"])
    r["root"].refresh_from_db()
    r["child"].refresh_from_db()
    assert company.organization_type == "COMPANY"
    assert company.organization_name == "重庆沐晨人工智能科技有限公司"
    assert company.parent_id is None
    assert r["root"].parent_id == company.pk
    assert r["root"].version == 1
    assert r["child"].parent_id == r["root"].pk
    assert r["child"].version == 0
    assert r["root"].company_id is None  # 归属交给既有完整清单工具。
    assert list(Person.objects.values()) == original
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    event = BusinessOperation.objects.get(action="company_upgrade.initialized")
    assert event.actor_id == r["admin"].pk
    assert event.after["inventory_digest"] == r["manifest"]["inventory_digest"]
    with pytest.raises(CommandError):
        invoke(r, True)
    assert Organization.objects.filter(organization_type="COMPANY").count() == 1


@pytest.mark.parametrize("ids", [[], [True], [999], "1", [1, 1]])
def test_bad_or_incomplete_root_ids_do_not_create_company(source, ids):
    source["manifest"]["root_department_ids"] = ids
    with pytest.raises(CommandError):
        invoke(source, True)
    assert not Organization.objects.filter(organization_type="COMPANY").exists()


@pytest.mark.parametrize("change", ["hash", "stale", "ordinary", "inactive", "principal"])
def test_untrusted_context_is_rejected(source, change):
    if change == "hash":
        source["manifest"]["inventory_digest"] = "wrong"
    elif change == "stale":
        Organization.objects.filter(pk=source["root"].pk).update(organization_name="changed")
    else:
        field = {
            "ordinary": "is_superuser",
            "inactive": "is_active",
            "principal": "is_integration_principal",
        }[change]
        changes = {field: change == "principal"}
        if change == "principal":
            changes["is_superuser"] = False
            changes["password"] = "!"
        User.objects.filter(pk=source["admin"].pk).update(**changes)
    with pytest.raises(CommandError):
        invoke(source, True)
    assert not Organization.objects.filter(organization_type="COMPANY").exists()


def test_audit_failure_rolls_back_creation_and_reparenting(source, monkeypatch):
    def unavailable(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("modules.audit.services.record_business_operation", unavailable)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        invoke(source, True)
    source["root"].refresh_from_db()
    assert source["root"].parent_id is None
    assert not Organization.objects.filter(organization_type="COMPANY").exists()


def test_changed_migration_history_after_inventory_blocks_initialization(source):
    from django.db.migrations.recorder import MigrationRecorder

    MigrationRecorder.Migration.objects.create(app="organization", name="unexpected_upgrade")
    try:
        with pytest.raises(CommandError, match="迁移"):
            invoke(source, True)
        assert not Organization.objects.filter(organization_type="COMPANY").exists()
    finally:
        MigrationRecorder.Migration.objects.filter(
            app="organization", name="unexpected_upgrade"
        ).delete()
