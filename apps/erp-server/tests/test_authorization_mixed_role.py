"""GRANULAR keeps existing deprecated role membership immutable, not the live role."""

import pytest
from django.contrib.auth.models import Group, Permission

from granular_helpers import activate_granular_permissions, create_ready_actor
from modules.iam import services
from modules.iam.models import FeishuIdentity, RoleProfile

pytestmark = pytest.mark.django_db


@pytest.fixture
def mixed(client, settings):
    activate_granular_permissions()
    admin, _ = create_ready_actor(settings, suffix="mixed-admin")
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])
    member, _ = create_ready_actor(settings, suffix="mixed-member")
    old = Permission.objects.get(
        content_type__app_label="annotation", codename="manage_all_projects"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="混合实时角色"))
    role.permissions.add(old)
    role.group.permissions.add(old)
    member.groups.add(role.group)
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(admin)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=admin).pk
    session["iam_auth_version"] = admin.auth_version
    session.save()
    body = {
        "kind": "role",
        "id": role.pk,
        "name": "可维护名称",
        "description": "可维护说明",
        "reason": "保留旧项并维护实时角色",
        "permission_codes": ["annotation.manage_all_projects", "annotation.view_project"],
    }
    return client, role, member, body


def test_retired_payroll_export_can_only_be_preserved(mixed):
    from modules.iam.models import UserPersonLink
    from modules.iam.permission_catalog import catalog_items

    client, role, member, body = mixed
    old = "payroll.export_salary_settlement"
    items = {row["code"]: row for row in catalog_items()}
    assert items[old]["deprecated"]
    for code in ("payroll.export_salary_bank", "payroll.export_tax_filing"):
        assert not items[code]["deprecated"]
    payload = {**body, "permission_codes": [*body["permission_codes"], old]}
    url = "/api/v1/iam/authorization/preview"
    assert client.post(url, payload, content_type="application/json").status_code == 422
    scope = [{"permission_code": old, "scope": "all"}]
    sync = {
        **payload,
        "permission_codes": ["annotation.manage_all_projects", old],
        "sync_existing_bindings": True,
        "sync_scopes": scope,
    }
    rejected = client.post(url, sync, content_type="application/json")
    assert rejected.status_code == 422
    assert "不能同步授权" in rejected.json()["detail"]
    permission = Permission.objects.get(
        content_type__app_label="payroll", codename="export_salary_settlement"
    )
    role.permissions.add(permission)
    role.group.permissions.add(permission)
    person_id = UserPersonLink.objects.get(user=member).person_id
    target = {"person_id": person_id, "scopes": scope, "reason": "历史权限不可新授"}
    for grant in ({"kind": "binding", "role_id": role.pk}, {"kind": "exception"}):
        rejected = client.post(url, {**target, **grant}, content_type="application/json")
        assert rejected.status_code == 422
        assert "历史权限只读" in rejected.json()["detail"]
    preview = client.post(url, payload, content_type="application/json")
    assert preview.status_code == 200
    copied = {**payload, "id": None, "name": "复制旧角色"}
    assert client.post(url, copied, content_type="application/json").status_code == 422
    saved = client.post(
        "/api/v1/iam/authorization/save",
        {**payload, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert saved.status_code == 200
    assert role.permissions.filter(pk=permission.pk).exists()
    assert role.group.permissions.filter(pk=permission.pk).exists()


def test_mixed_role_preview_and_save_preserve_old_codes_without_runtime_authority(mixed):
    client, role, member, body = mixed
    preview = client.post(
        "/api/v1/iam/authorization/preview", body, content_type="application/json"
    )
    assert preview.status_code == 200
    role.refresh_from_db()
    assert role.group.name == "混合实时角色"  # Preview never commits its simulation.
    response = client.post(
        "/api/v1/iam/authorization/save",
        {**body, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert response.status_code == 200
    role.refresh_from_db()
    assert role.group.name == "可维护名称"
    assert role.description == "可维护说明"
    assert set(role.permissions.values_list("codename", flat=True)) == {
        "manage_all_projects",
        "view_project",
    }
    assert role.group.permissions.filter(codename="manage_all_projects").exists()
    assert services.business_permission_scope(member, "annotation.manage_all_projects") == "none"
    assert services.business_permission_scope(member, "annotation.view_project") == "none"


@pytest.mark.parametrize("change", ["add", "remove", "new"])
def test_mixed_role_rejects_deprecated_changes_in_preview_and_save(mixed, change):
    client, role, _, body = mixed
    legal = {**body, "permission_codes": ["annotation.manage_all_projects"]}
    # A legal token is still revalidated at save; it cannot authorize a changed old-code set.
    preview = client.post(
        "/api/v1/iam/authorization/preview", legal, content_type="application/json"
    )
    assert preview.status_code == 200
    illegal = {**body}
    if change == "add":
        illegal["permission_codes"] = [*body["permission_codes"], "annotation.change_project"]
    elif change == "remove":
        illegal["permission_codes"] = ["annotation.view_project"]
    else:
        illegal["id"] = None
    rejected = client.post(
        "/api/v1/iam/authorization/preview", illegal, content_type="application/json"
    )
    assert rejected.status_code == 422
    rejected = client.post(
        "/api/v1/iam/authorization/save",
        {**illegal, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert rejected.status_code == 422
    role.refresh_from_db()
    assert role.group.name == "混合实时角色"


@pytest.mark.parametrize("change", ["preserve", "add", "remove", "new"])
def test_financial_legacy_set_is_exactly_immutable_in_mixed_roles(mixed, change):
    client, role, member, body = mixed
    financial = [
        "annotation.view_settlement",
        "annotation.manage_settlement",
        "annotation.record_receipt",
    ]
    old = Permission.objects.filter(
        content_type__app_label="annotation",
        codename__in=[code.split(".")[1] for code in financial],
    )
    role.permissions.add(*old)
    role.group.permissions.add(*old)
    legal = {**body, "permission_codes": [*body["permission_codes"], *financial]}
    response = client.post(
        "/api/v1/iam/authorization/preview", legal, content_type="application/json"
    )
    assert response.status_code == 200
    changed = dict(legal)
    if change == "add":
        changed["permission_codes"] = [*legal["permission_codes"], "annotation.change_project"]
    elif change == "remove":
        changed["permission_codes"] = [
            code for code in legal["permission_codes"] if code != "annotation.record_receipt"
        ]
    elif change == "new":
        changed["id"] = None
    saved = client.post(
        "/api/v1/iam/authorization/save",
        {**changed, "preview_token": response.json()["preview_token"]},
        content_type="application/json",
    )
    assert saved.status_code == (200 if change == "preserve" else 422)
    assert set(role.permissions.values_list("codename", flat=True)) == {
        "manage_all_projects",
        "view_settlement",
        "manage_settlement",
        "record_receipt",
        *(["view_project"] if change == "preserve" else []),
    }
    assert not services.business_has_permission(member, "annotation.create_settlement_invoice")
    assert not services.business_has_permission(member, "annotation.create_settlement_receipt")
