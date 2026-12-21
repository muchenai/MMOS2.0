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


def test_role_sync_updates_existing_permission_scopes_and_preserves_unlisted_scopes(
    admin, employee
):
    person = employee[0]
    other = Person.objects.create(employee_no="sync-2", name="乙")
    rid = role(admin, [VIEW, EDIT])
    first_binding = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=person.pk,
        scopes=[
            dict(permission_code=VIEW, scope="all"),
            dict(permission_code=EDIT, scope="all"),
        ],
    )["id"]
    second_binding = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=other.pk,
        scopes=[
            dict(permission_code=VIEW, scope="all"),
            dict(permission_code=EDIT, scope="all"),
        ],
    )["id"]
    disabled_binding = AuthorizationBinding.objects.create(
        role_id=rid, target_type="person", person=other, is_active=False, reason="停用"
    )
    PermissionScope.objects.create(
        binding=disabled_binding,
        permission=PermissionScope.objects.filter(
            binding_id=first_binding, permission__codename="view_project"
        )
        .first()
        .permission,
        scope="all",
    )

    # Update ONLY VIEW across all syncable bindings without adding any new role permissions.
    data = dict(
        kind="role",
        id=rid,
        name="项目查看",
        permission_codes=[VIEW, EDIT],
        sync_existing_bindings=True,
        sync_scopes=[dict(permission_code=VIEW, scope="self")],
        reason="收紧项目查看范围",
    )
    preview = services.authorization_preview(admin, data)
    assert preview["affected_count"] == 2
    services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})

    for bid in (first_binding, second_binding):
        scopes = dict(
            PermissionScope.objects.filter(binding_id=bid).values_list(
                "permission__codename", "scope"
            )
        )
        assert scopes == {"view_project": "self", "change_project": "all"}
    assert (
        PermissionScope.objects.get(
            binding=disabled_binding, permission__codename="view_project"
        ).scope
        == "all"
    )


def test_role_sync_supports_sync_binding_ids_and_validates_inputs(admin, employee):
    person = employee[0]
    other = Person.objects.create(employee_no="sync-part-2", name="乙")
    rid = role(admin, [VIEW])
    b1 = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=person.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]
    b2 = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=other.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]
    inactive_b = AuthorizationBinding.objects.create(
        role_id=rid, target_type="person", person=other, is_active=False, reason="停用"
    )

    # Empty sync_scopes with sync_existing_bindings=True is rejected
    with pytest.raises(HttpError) as exc:
        services.authorization_preview(
            admin,
            dict(
                kind="role",
                id=rid,
                name="项目查看",
                permission_codes=[VIEW],
                sync_existing_bindings=True,
                sync_scopes=[],
                reason="空同步",
            ),
        )
    assert exc.value.status_code == 422

    # Permission not in selected role codes is rejected
    with pytest.raises(HttpError) as exc:
        services.authorization_preview(
            admin,
            dict(
                kind="role",
                id=rid,
                name="项目查看",
                permission_codes=[VIEW],
                sync_existing_bindings=True,
                sync_scopes=[dict(permission_code=EDIT, scope="self")],
                reason="越界权限",
            ),
        )
    assert exc.value.status_code == 422

    # Inactive or duplicate sync_binding_ids rejected
    for bad_ids in ([inactive_b.pk], [b1, b1]):
        with pytest.raises(HttpError) as exc:
            services.authorization_preview(
                admin,
                dict(
                    kind="role",
                    id=rid,
                    name="项目查看",
                    permission_codes=[VIEW],
                    sync_existing_bindings=True,
                    sync_scopes=[dict(permission_code=VIEW, scope="self")],
                    sync_binding_ids=bad_ids,
                    reason="非法目标",
                ),
            )
        assert exc.value.status_code == 422

    # Valid subset sync_binding_ids updates only b1 and leaves b2 intact
    subset_data = dict(
        kind="role",
        id=rid,
        name="项目查看",
        permission_codes=[VIEW, EDIT],
        sync_existing_bindings=True,
        sync_scopes=[
            dict(permission_code=VIEW, scope="self"),
            dict(permission_code=EDIT, scope="self"),
        ],
        sync_binding_ids=[b1],
        reason="仅同步第一个人",
    )
    preview = services.authorization_preview(admin, subset_data)
    assert preview["affected_count"] == 1
    services.authorization_save(admin, {**subset_data, "preview_token": preview["preview_token"]})
    assert dict(
        PermissionScope.objects.filter(binding_id=b1).values_list("permission__codename", "scope")
    ) == {"view_project": "self", "change_project": "self"}
    assert dict(
        PermissionScope.objects.filter(binding_id=b2).values_list("permission__codename", "scope")
    ) == {"view_project": "all"}


def test_authorization_batch_preview_and_save_multi_role_and_sequential_dependencies(
    admin, employee
):
    from modules.audit.models import BusinessOperation

    person_a = employee[0]
    person_b = Person.objects.create(employee_no="batch-dep-2", name="乙")
    role_pm = save(admin, kind="role", name="PM角色", permission_codes=[VIEW])["id"]
    role_qa = save(admin, kind="role", name="QA角色", permission_codes=[VIEW])["id"]
    b_pm = save(
        admin,
        kind="binding",
        role_id=role_pm,
        person_id=person_a.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]
    b_qa = save(
        admin,
        kind="binding",
        role_id=role_qa,
        person_id=person_b.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]

    # Item 0: update PM role syncing existing VIEW->self and adding EDIT->self
    # Item 1: update QA role adding EDIT (no sync)
    # Item 2: update QA binding using newly added EDIT from Item 1 (sequential dependency!)
    batch_payload = dict(
        reason="统一调整 PM 与 QA 范围",
        items=[
            dict(
                kind="role",
                id=role_pm,
                name="PM角色",
                permission_codes=[VIEW, EDIT],
                sync_existing_bindings=True,
                sync_scopes=[
                    dict(permission_code=VIEW, scope="self"),
                    dict(permission_code=EDIT, scope="self"),
                ],
            ),
            dict(
                kind="role",
                id=role_qa,
                name="QA角色",
                permission_codes=[VIEW, EDIT],
                sync_existing_bindings=False,
                sync_scopes=[],
            ),
            dict(
                kind="binding",
                id=b_qa,
                role_id=role_qa,
                target_type="person",
                person_id=person_b.pk,
                scopes=[
                    dict(permission_code=VIEW, scope="self"),
                    dict(permission_code=EDIT, scope="self"),
                ],
            ),
        ],
    )
    before_rev = AuthorizationRevision.objects.get(pk=1).version
    before_ops = BusinessOperation.objects.filter(object_type="authorization").count()

    preview = services.authorization_batch_preview(admin, batch_payload)
    assert preview["affected_count"] == 2
    assert preview["revision"] == before_rev
    # Preview must be rolled back completely
    assert dict(
        PermissionScope.objects.filter(binding_id=b_pm).values_list("permission__codename", "scope")
    ) == {"view_project": "all"}
    assert dict(
        PermissionScope.objects.filter(binding_id=b_qa).values_list("permission__codename", "scope")
    ) == {"view_project": "all"}

    # Single-change preview token cannot be used on batch_save (salt isolation)
    single_preview = services.authorization_preview(
        admin,
        dict(kind="role", id=role_pm, name="PM角色", permission_codes=[VIEW], reason="单条"),
    )
    with pytest.raises(HttpError) as salt_exc:
        services.authorization_batch_save(
            admin, {**batch_payload, "preview_token": single_preview["preview_token"]}
        )
    assert salt_exc.value.status_code == 409

    saved = services.authorization_batch_save(
        admin, {**batch_payload, "preview_token": preview["preview_token"]}
    )
    assert saved["revision"] == before_rev + 1
    assert saved["applied_count"] == 3
    assert saved["items"] == [
        {"kind": "role", "id": role_pm},
        {"kind": "role", "id": role_qa},
        {"kind": "binding", "id": b_qa},
    ]
    assert BusinessOperation.objects.filter(object_type="authorization").count() == before_ops + 3
    assert dict(
        PermissionScope.objects.filter(binding_id=b_pm).values_list("permission__codename", "scope")
    ) == {"view_project": "self", "change_project": "self"}
    assert dict(
        PermissionScope.objects.filter(binding_id=b_qa).values_list("permission__codename", "scope")
    ) == {"view_project": "self", "change_project": "self"}

    # Reusing batch preview_token after revision bump fails with 409
    with pytest.raises(HttpError) as stale_exc:
        services.authorization_batch_save(
            admin, {**batch_payload, "preview_token": preview["preview_token"]}
        )
    assert stale_exc.value.status_code == 409


def test_authorization_batch_rejects_duplicate_target_and_rolls_back_on_error(admin, employee):
    person = employee[0]
    rid = save(admin, kind="role", name="校验角色", permission_codes=[VIEW])["id"]
    bid = save(
        admin,
        kind="binding",
        role_id=rid,
        person_id=person.pk,
        scopes=[dict(permission_code=VIEW, scope="all")],
    )["id"]

    # Duplicate (kind, id) rejected
    with pytest.raises(HttpError) as dup_exc:
        services.authorization_batch_preview(
            admin,
            dict(
                reason="重复对象",
                items=[
                    dict(kind="role", id=rid, name="校验角色", permission_codes=[VIEW]),
                    dict(kind="role", id=rid, name="校验角色2", permission_codes=[VIEW]),
                ],
            ),
        )
    assert dup_exc.value.status_code == 422

    # Failure in second item rolls back first item cleanly
    with pytest.raises(HttpError) as fail_exc:
        services.authorization_batch_preview(
            admin,
            dict(
                reason="第二项失败",
                items=[
                    dict(
                        kind="role",
                        id=rid,
                        name="已修改名称",
                        permission_codes=[VIEW],
                    ),
                    dict(
                        kind="binding",
                        id=bid,
                        role_id=rid,
                        target_type="person",
                        person_id=person.pk,
                        scopes=[dict(permission_code=EDIT, scope="self")],
                    ),
                ],
            ),
        )
    assert fail_exc.value.status_code == 422
    from modules.iam.models import RoleProfile

    assert RoleProfile.objects.get(pk=rid).group.name == "校验角色"
