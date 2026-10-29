from datetime import timedelta

import pytest
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_authorization as fixtures

from modules.hr.models import Person
from modules.iam import services
from modules.iam.models import AuthorizationBinding, AuthorizationRevision, PermissionScope

admin, employee = fixtures.admin, fixtures.employee
role, save = fixtures.role, fixtures.save
pytestmark = pytest.mark.django_db
VIEW = "annotation.view_project"
EDIT = "annotation.change_project"


def test_batch_preview_and_save_are_atomic(admin, employee):
    person = employee[0]
    other = Person.objects.create(employee_no="batch-2", name="乙")
    data = dict(
        kind="binding",
        role_id=role(admin),
        target_type="person",
        person_ids=[person.pk, other.pk],
        scopes=[dict(permission_code=VIEW, scope="self")],
        reason="批量授权",
    )
    preview = services.authorization_preview(admin, data)
    assert not AuthorizationBinding.objects.exists()
    result = services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert set(AuthorizationBinding.objects.values_list("person_id", flat=True)) == {
        person.pk,
        other.pk,
    }
    assert PermissionScope.objects.count() == 2
    assert result["revision"] == preview["revision"] + 1
    with pytest.raises(HttpError):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})


def test_batch_invalid_member_leaves_no_partial_grants(admin, employee):
    data = dict(
        kind="binding",
        role_id=role(admin),
        person_ids=[employee[0].pk, 999999],
        reason="批量",
        scopes=[dict(permission_code=VIEW, scope="self")],
    )
    with pytest.raises(HttpError):
        services.authorization_preview(admin, data)
    assert not AuthorizationBinding.objects.exists()


@pytest.mark.parametrize("sync", [False, True])
def test_role_additions_sync_only_when_requested_and_preserve_scope(admin, employee, sync):
    person = employee[0]
    rid = role(admin)
    binding = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=person.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]
    data = dict(
        kind="role",
        id=rid,
        name="项目查看",
        permission_codes=[VIEW, EDIT],
        sync_existing_bindings=sync,
        sync_scopes=[dict(permission_code=EDIT, scope="self")] if sync else [],
        reason="新增",
    )
    preview = services.authorization_preview(admin, data)
    assert preview["affected_count"] == (1 if sync else 0)
    assert not PermissionScope.objects.filter(permission__codename="change_project").exists()
    services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    scopes = dict(
        PermissionScope.objects.filter(binding_id=binding).values_list(
            "permission__codename", "scope"
        )
    )
    assert scopes == (
        {"view_project": "all", "change_project": "self"} if sync else {"view_project": "all"}
    )


def test_sync_skips_expired_disabled_and_historical_bindings(admin, employee):
    rid = role(admin)
    for flags in [
        dict(is_active=False),
        dict(valid_until=timezone.now() - timedelta(days=1)),
        dict(is_legacy_source=True),
        dict(valid_from=timezone.now() + timedelta(days=1)),
    ]:
        AuthorizationBinding.objects.create(
            role_id=rid, target_type="person", person=employee[0], reason="原授权", **flags
        )
    save(
        admin,
        kind="role",
        id=rid,
        name="项目查看",
        permission_codes=[VIEW, EDIT],
        sync_existing_bindings=True,
        sync_scopes=[dict(permission_code=EDIT, scope="self")],
    )
    scopes = PermissionScope.objects.filter(permission__codename="change_project")
    assert scopes.count() == 1
    assert scopes.get().binding.valid_from > timezone.now()


def test_sync_requires_explicit_valid_ranges(admin, employee):
    rid = role(admin)
    revision = AuthorizationRevision.objects.get(pk=1).version
    with pytest.raises(HttpError):
        save(
            admin,
            kind="role",
            id=rid,
            name="项目查看",
            permission_codes=[VIEW, EDIT],
            sync_existing_bindings=True,
        )
    assert AuthorizationRevision.objects.get(pk=1).version == revision
