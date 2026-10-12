import runpy
from datetime import timedelta
from importlib import import_module
from pathlib import Path

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import attach_company_fixture

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.hr.models import EmploymentAssignment
from modules.iam import models, services
from modules.iam.authorization_schemas import AuthorizationState
from modules.iam.models import AuthorizationBinding, FeishuIdentity, LoginGrant, RoleProfile, User

pytestmark = pytest.mark.django_db


def decision(name, *args, **kwargs):
    service = getattr(services, name, None)
    assert callable(service), f"Missing unified business decision: {name}"
    return service(*args, **kwargs)


@pytest.fixture(autouse=True)
def granular_mode():
    if hasattr(models, "BusinessPermissionCutover"):
        activate_granular_permissions()


@pytest.fixture
def ready_actor(settings):
    return create_ready_actor(settings)


@pytest.fixture
def operation_grant():
    return grant_operation


def test_full_read_does_not_grant_full_write(ready_actor, operation_grant):
    actor, person = ready_actor
    # A missing decision fails before registration setup on the pre-feature code.
    assert decision("business_permission_scope", actor, "annotation.edit_project_basics") == "none"
    operation_grant(person, "annotation.view_project", "all")
    operation_grant(person, "annotation.update_project_progress", "self")
    assert decision(
        "business_has_permission", actor, "annotation.view_project", owner_person_id=person.pk + 1
    )
    assert not decision(
        "business_has_permission",
        actor,
        "annotation.update_project_progress",
        owner_person_id=person.pk + 1,
    )
    assert decision(
        "business_has_permission",
        actor,
        "annotation.update_project_progress",
        owner_person_id=person.pk,
    )
    assert not decision(
        "business_has_permission",
        actor,
        "annotation.edit_project_basics",
        owner_person_id=person.pk,
    )


def test_old_group_cannot_bypass_explicit_new_denial(ready_actor, operation_grant):
    actor, person = ready_actor
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"
    actor.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    operation_grant(person, "annotation.view_project", "all", effect="deny")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"


def test_old_django_grants_do_not_become_new_sources(ready_actor):
    actor, _ = ready_actor
    group = Group.objects.create(name="old-project-admin")
    group.permissions.add(Permission.objects.get(codename="manage_all_projects"))
    actor.groups.add(group)
    actor.user_permissions.add(Permission.objects.get(codename="view_project"))
    actor.get_all_permissions()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"
    assert decision("business_permission_scope", actor, "annotation.change_project") == "none"


def test_all_grant_minus_self_denial(ready_actor, operation_grant):
    actor, person = ready_actor
    operation_grant(person, "annotation.view_project", "all")
    operation_grant(person, "annotation.view_project", "self", effect="deny")
    assert (
        decision("business_permission_scope", actor, "annotation.view_project") == "all_except_self"
    )
    assert not decision(
        "business_has_permission", actor, "annotation.view_project", owner_person_id=person.pk
    )
    assert decision(
        "business_has_permission", actor, "annotation.view_project", owner_person_id=person.pk + 1
    )


@pytest.mark.parametrize(
    "change", ["account", "person", "external", "identity", "grant", "link", "tenant", "employee"]
)
def test_identity_and_person_revocations_are_immediate(ready_actor, operation_grant, change):
    actor, person = ready_actor
    operation_grant(person, "annotation.view_project", "all")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "all"
    if change == "account":
        User.objects.filter(pk=actor.pk).update(is_active=False)
    elif change in {"person", "external"}:
        setattr(
            person,
            "status" if change == "person" else "person_type",
            "INACTIVE" if change == "person" else "EXTERNAL",
        )
        person.save()
    elif change == "identity":
        FeishuIdentity.objects.filter(user=actor).update(is_active=False)
    elif change == "grant":
        LoginGrant.objects.filter(user=actor).update(is_active=False)
    elif change == "link":
        models.UserPersonLink.objects.filter(user=actor).delete()
    elif change == "tenant":
        LoginGrant.objects.filter(user=actor).update(tenant_key="outside")
    else:
        LoginGrant.objects.filter(user=actor).update(employee_no="different")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"


def bind(person, permission_code, *, scope="all", target_type="person", **kwargs):
    app, codename = permission_code.split(".")
    permission = Permission.objects.get(content_type__app_label=app, codename=codename)
    role = RoleProfile.objects.create(group=Group.objects.create(name=f"role-{permission_code}"))
    role.permissions.add(permission)
    target = (
        {"person": person} if target_type == "person" else {"department_id": person.organization_id}
    )
    binding = AuthorizationBinding.objects.create(
        role=role, target_type=target_type, reason="test", **target, **kwargs
    )
    row = models.PermissionScope.objects.create(binding=binding, permission=permission, scope=scope)
    return role, binding, row


@pytest.mark.parametrize(
    "source",
    ["role", "binding", "binding-expired", "scope-expired", "scope-future", "role-permission"],
)
def test_role_and_binding_sources_are_rechecked(ready_actor, source):
    actor, person = ready_actor
    role, binding, row = bind(person, "annotation.view_project")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "all"
    if source == "role":
        role.is_active = False
        role.save()
    elif source == "binding":
        binding.is_active = False
        binding.save()
    elif source == "binding-expired":
        binding.valid_until = timezone.now() - timedelta(seconds=1)
        binding.save()
    elif source == "scope-expired":
        row.valid_until = timezone.now() - timedelta(seconds=1)
        row.save()
    elif source == "scope-future":
        row.valid_from = timezone.now() + timedelta(days=1)
        row.save()
    else:
        role.permissions.clear()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"


def test_department_binding_uses_current_primary_assignment(ready_actor):
    actor, person = ready_actor
    attach_company_fixture(person)
    bind(person, "annotation.view_project", target_type="department")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "all"
    EmploymentAssignment.objects.filter(person=person).update(effective_to=timezone.localdate())
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"


def test_person_source_does_not_require_department_binding(ready_actor, operation_grant):
    actor, person = ready_actor
    EmploymentAssignment.objects.filter(person=person).update(effective_to=timezone.localdate())
    operation_grant(person, "annotation.view_project", "self")
    assert decision(
        "business_has_permission", actor, "annotation.view_project", owner_person_id=person.pk
    )


def test_expired_exception_and_revocation_have_no_stale_cache(ready_actor, operation_grant):
    actor, person = ready_actor
    row = operation_grant(person, "annotation.view_project", "all")
    actor.get_all_permissions()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "all"
    row.valid_until = timezone.now() - timedelta(seconds=1)
    row.save()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"
    row.valid_until = None
    row.save()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "all"
    row.delete()
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"


def test_adding_role_permission_never_adds_existing_binding_scope(ready_actor):
    actor, person = ready_actor
    role, _, _ = bind(person, "annotation.view_project")
    role.permissions.add(Permission.objects.get(codename="edit_project_basics"))
    assert decision("business_permission_scope", actor, "annotation.edit_project_basics") == "none"


@pytest.mark.parametrize(
    "code",
    [
        "annotation.change_project",
        "annotation.add_project",
        "annotation.delete_project",
        "hr.change_person",
        "unknown.any",
    ],
)
def test_unregistered_or_deprecated_crud_cannot_grant_access(ready_actor, code):
    actor, _ = ready_actor
    actor.is_superuser = True
    actor.save()
    assert decision("business_permission_scope", actor, code) == "none"
    with pytest.raises(PermissionDenied):
        decision("require_business_permission", actor, code)


def test_dormant_crud_and_pending_configuration_are_ineffective(ready_actor, operation_grant):
    actor, person = ready_actor
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="change_person")
    )
    operation_grant(person, "hr.manage_people", "all")
    operation_grant(person, "organization.manage_structure", "all")
    assert decision("business_permission_scope", actor, "hr.edit_person") == "none"
    assert decision("business_permission_scope", actor, "organization.edit_department") == "none"


def test_superuser_is_fresh_active_special_subject(ready_actor):
    actor, _ = ready_actor
    actor.is_superuser = True
    actor.save()
    assert decision("business_permission_scope", actor, "annotation.edit_project_basics") == "all"
    decision("require_business_permission", actor, "annotation.edit_project_basics")
    User.objects.filter(pk=actor.pk).update(is_active=False)
    assert decision("business_permission_scope", actor, "annotation.edit_project_basics") == "none"


def test_cutover_defaults_legacy_and_does_not_activate_from_grants(ready_actor, operation_grant):
    actor, person = ready_actor
    models.BusinessPermissionCutover.objects.all().delete()
    assert not decision("business_permissions_enabled")
    row = models.BusinessPermissionCutover.objects.create(pk=1)
    assert row.mode == "LEGACY"
    operation_grant(person, "annotation.view_project", "all")
    assert decision("business_permission_scope", actor, "annotation.view_project") == "none"
    actor.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    assert services.project_permission_scope(actor, "annotation.view_project") == "all"
    with transaction.atomic(), pytest.raises(IntegrityError):
        models.BusinessPermissionCutover.objects.create(pk=2)


def test_test_activation_refuses_non_pytest_context(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    with pytest.raises(RuntimeError, match="disposable Pytest"):
        activate_granular_permissions()


def test_test_activation_refuses_business_database_before_queries(
    monkeypatch, django_assert_num_queries
):
    models.BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with monkeypatch.context() as guard_context:
        guard_context.setenv("PYTEST_CURRENT_TEST", "test_business_database_guard (call)")
        guard_context.setitem(connection.settings_dict, "NAME", "enterprise_erp")
        with django_assert_num_queries(0), pytest.raises(RuntimeError, match="disposable Pytest"):
            activate_granular_permissions()
    assert models.BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"


def test_test_settings_protect_database_and_preserve_per_run_isolation(monkeypatch):
    from erp_server.settings import base

    settings_path = Path(__file__).resolve().parents[1] / "src/erp_server/settings/test.py"
    names = []
    for base_name in ("enterprise_erp", "mmos_granular_task1_ci_a", "mmos_granular_task1_ci_b"):
        with monkeypatch.context() as config_context:
            config_context.setattr(base, "DATABASES", {"default": {"NAME": base_name}})
            result = runpy.run_path(
                str(settings_path), run_name="erp_server.settings._test_configuration"
            )
        database = result["DATABASES"]["default"]
        assert database["NAME"] == base_name
        name = database["TEST"]["NAME"]
        assert name.startswith("test_mmos_granular_")
        assert name != base_name
        assert len(name.encode()) <= 63
        names.append(name)
    assert len(set(names)) == 3


def test_catalogue_exposes_actual_status_and_operation_metadata():
    admin = User.objects.create(username="catalog-admin", is_superuser=True)
    state = services.authorization_state(admin)
    catalog = {item["code"]: item for item in state["catalog"]}
    assert "annotation.update_project_progress" in catalog
    item = catalog["annotation.update_project_progress"]
    assert item["object"] == "project" and item["action"] == "update_progress"
    assert item["supported_scopes"] == ["self", "all"]
    assert item["integration_status"] == "integrated"
    assert not item["deprecated"]
    assert catalog["annotation.change_project"]["deprecated"]
    assert catalog["annotation.manage_customers"]["integration_status"] == "integrated"
    assert catalog["iam.manage_person_links"]["integration_status"] == "integrated"
    AuthorizationState.model_validate(state)


def test_granular_explanation_does_not_union_legacy_sources(ready_actor, operation_grant):
    actor, person = ready_actor
    actor.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))
    operation_grant(person, "annotation.view_project", "self")
    admin = User.objects.create(username="explain-admin", is_superuser=True)
    operations = {
        item["permission_code"]: item
        for item in services.authorization_explain(admin, person.pk)["operations"]
    }
    assert operations["annotation.view_project"]["effective_scope"] == "self"
    assert not any(
        source["source"] == "现有Django授权"
        for source in operations["annotation.view_project"]["allows"]
    )


def test_new_config_rejects_unsupported_operation_scope(ready_actor):
    admin = User.objects.create(username="scope-admin", is_superuser=True)
    _, person = ready_actor
    with pytest.raises(HttpError):
        services.authorization_preview(
            admin,
            {
                "kind": "role",
                "name": "unknown",
                "permission_codes": ["unknown.operation"],
                "reason": "test",
            },
        )
    with pytest.raises(HttpError, match="数据范围"):
        services.authorization_preview(
            admin,
            {
                "kind": "exception",
                "person_id": person.pk,
                "scopes": [{"permission_code": "annotation.claim_requirement", "scope": "all"}],
                "reason": "test",
            },
        )


def test_catalogue_registration_preserves_ids_and_invalidates_old_previews(ready_actor):
    actor, person = ready_actor
    role, binding, row = bind(person, "annotation.view_project")
    old_id = row.permission_id
    revision, _ = models.AuthorizationRevision.objects.update_or_create(
        pk=1, defaults={"version": 7}
    )
    admin = User.objects.create(username="migration-admin", is_superuser=True)
    data = {"kind": "role", "name": "pre-upgrade", "reason": "test"}
    preview = services.authorization_preview(admin, data)
    migration = import_module("modules.iam.migrations.0009_granular_business_permissions")
    register = getattr(migration, "register_permissions", None)
    assert callable(register), "Missing additive permission registration and revision invalidation"
    models.BusinessPermissionCutover.objects.all().delete()
    with connection.schema_editor() as editor:
        register(apps, editor)
    assert models.BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    revision.refresh_from_db()
    assert revision.version == 8
    assert Permission.objects.get(pk=old_id).codename == "view_project"
    assert list(role.permissions.values_list("pk", flat=True)) == [old_id]
    assert models.PermissionScope.objects.get(pk=row.pk).binding_id == binding.pk
    with pytest.raises(HttpError, match="变化"):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})


def test_granular_explanation_matches_superuser_special_subject(ready_actor):
    actor, person = ready_actor
    actor.is_superuser = True
    actor.save()
    operations = {
        item["permission_code"]: item
        for item in services.authorization_explain(actor, person.pk)["operations"]
    }
    assert operations["annotation.edit_project_basics"]["effective_scope"] == "all"
