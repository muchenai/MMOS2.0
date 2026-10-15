"""Removal must revoke live grants while preserving a durable, complete audit archive."""

from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
)
from tests.test_authorization import admin as admin
from tests.test_authorization import employee as employee
from tests.test_authorization import role, save

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    FeishuIdentity,
    PermissionScope,
    RoleProfile,
    User,
    UserPersonLink,
)

pytestmark = pytest.mark.django_db
CODE = "annotation.view_project"


def exception(admin, person, **kwargs):
    return save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": CODE, "scope": "self"}],
        **kwargs,
    )["id"]


def payload(kind, object_id, reason="撤销测试授权"):
    return dict(kind=kind, id=object_id, reason=reason)


def remove(admin, data):
    preview = services.authorization_delete_preview(admin, data)
    return services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})


def test_delete_preview_does_not_change_live_authorization(admin, employee):
    person, _, _, _ = employee
    object_id = exception(admin, person)
    data = payload("exception", object_id)
    revision = AuthorizationRevision.objects.get(pk=1).version
    preview = services.authorization_delete_preview(admin, data)
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()
    assert AuthorizationRevision.objects.get(pk=1).version == revision
    assert preview["affected_count"] == 1
    assert preview["changes"][0]["before"][0]["effective_scope"] == "self"
    assert preview["changes"][0]["after"] == []
    result = services.authorization_delete(
        admin, {**data, "preview_token": preview["preview_token"]}
    )
    assert result == {"id": object_id, "revision": revision + 1}
    assert not PermissionScope.objects.filter(pk=object_id).exists()
    assert services.authorization_explain(admin, person.pk)["operations"] == []
    assert services.authorization_archives(admin)["count"] == 1
    assert services.authorization_events(admin)["items"][0].action == "authorization.deleted"


def test_binding_removal_preserves_other_grants_and_archives_all_scope_fields(admin, employee):
    person, department, position, _ = employee
    role_id = role(admin)
    object_id = save(
        admin,
        kind="binding",
        role_id=role_id,
        target_type="department",
        department_id=department.pk,
        scopes=[{"permission_code": CODE, "scope": "self"}],
    )["id"]
    scope = PermissionScope.objects.get(binding_id=object_id)
    start, end = timezone.now() - timedelta(days=1), timezone.now() + timedelta(days=1)
    PermissionScope.objects.filter(pk=scope.pk).update(
        scope="people", is_active=False, valid_from=start, valid_until=end, reason="独立范围说明"
    )
    scope.departments.add(department)
    scope.people.add(person)
    exception(admin, person)
    remove(admin, payload("binding", object_id, "  删除部门授权  "))
    assert not AuthorizationBinding.objects.filter(pk=object_id).exists()
    assert not PermissionScope.objects.filter(pk=scope.pk).exists()
    assert (
        services.authorization_explain(admin, person.pk)["operations"][0]["effective_scope"]
        == "self"
    )
    event = services.authorization_archives(admin)["items"][0]
    configuration = event.before["configuration"]
    assert configuration["role"]["name"] == "项目查看"
    assert configuration["target"]["department_name"] == "部门"
    assert configuration["scopes"] == [
        {
            "id": scope.pk,
            "binding_id": object_id,
            "person_id": None,
            "permission_id": scope.permission_id,
            "permission_code": CODE,
            "effect": "allow",
            "scope": "people",
            "is_legacy_source": False,
            "is_active": False,
            "valid_from": start.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "valid_until": end.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "reason": "独立范围说明",
            "department_ids": [department.pk],
            "person_ids": [person.pk],
            "department_names": {str(department.pk): "部门"},
            "person_names": {str(person.pk): "甲"},
        }
    ]
    assert event.after == {"configuration": {"kind": "binding", "id": object_id, "archived": True}}
    assert event.reason == "删除部门授权"
    department.organization_name = "新部门"
    department.save()
    RoleProfile.objects.filter(pk=role_id).update(description="新说明")
    event.refresh_from_db()
    assert event.before["configuration"]["target"]["department_name"] == "部门"
    event.reason = "不可改写"
    with pytest.raises((ValueError, RuntimeError)):
        event.save()


def test_removing_deny_expands_access_and_preview_warns(admin, employee):
    person, _, _, _ = employee
    save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": CODE, "scope": "all"}],
    )
    object_id = exception(admin, person, effect="deny")
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    assert preview["changes"][0]["before"][0]["effective_scope"] == "all_except_self"
    assert preview["changes"][0]["after"][0]["effective_scope"] == "all"
    assert "扩大" in preview["notice"]
    services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert (
        services.authorization_explain(admin, person.pk)["operations"][0]["effective_scope"]
        == "all"
    )


def test_active_binding_delete_revokes_only_its_source(admin, employee):
    person = employee[0]
    object_id = save(
        admin,
        kind="binding",
        role_id=role(admin),
        person_id=person.pk,
        scopes=[{"permission_code": CODE, "scope": "all"}],
    )["id"]
    kept_id = exception(admin, person)
    data = payload("binding", object_id)
    preview = services.authorization_delete_preview(admin, data)
    assert preview["affected_count"] == 1
    assert preview["changes"][0]["before"][0]["effective_scope"] == "all"
    assert preview["changes"][0]["after"][0]["effective_scope"] == "self"
    services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert PermissionScope.objects.filter(pk=kept_id).exists()
    assert not PermissionScope.objects.filter(binding_id=object_id).exists()
    assert not AuthorizationBinding.objects.filter(pk=object_id).exists()


@pytest.mark.parametrize(
    "fields", [{"is_active": False}, {"valid_from": "future"}, {"valid_until": "past"}]
)
def test_inactive_rule_can_be_archived_without_impact(admin, employee, fields):
    fields = dict(fields)
    if fields.get("valid_from"):
        fields["valid_from"] = timezone.now() + timedelta(days=1)
    if fields.get("valid_until"):
        fields["valid_until"] = timezone.now() - timedelta(days=1)
    object_id = exception(admin, employee[0], **fields)
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    assert preview["affected_count"] == 0
    services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert not PermissionScope.objects.filter(pk=object_id).exists()


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("source", ["exception", "binding", "binding_scope"])
def test_historical_sources_are_read_only_in_both_modes(admin, employee, mode, source):
    person = employee[0]
    if source == "exception":
        object_id = exception(admin, person)
        PermissionScope.objects.filter(pk=object_id).update(is_legacy_source=True)
        kind = "exception"
    else:
        object_id = save(
            admin,
            kind="binding",
            role_id=role(admin),
            person_id=person.pk,
            scopes=[{"permission_code": CODE, "scope": "self"}],
        )["id"]
        if source == "binding":
            AuthorizationBinding.objects.filter(pk=object_id).update(is_legacy_source=True)
        else:
            PermissionScope.objects.filter(binding_id=object_id).update(is_legacy_source=True)
        kind = "binding"
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": mode})
    with pytest.raises(HttpError) as caught:
        services.authorization_delete_preview(admin, payload(kind, object_id))
    assert caught.value.status_code == 422
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


def test_exception_cannot_delete_binding_owned_scope(admin, employee):
    binding_id = save(
        admin,
        kind="binding",
        role_id=role(admin),
        person_id=employee[0].pk,
        scopes=[{"permission_code": CODE, "scope": "self"}],
    )["id"]
    scope = PermissionScope.objects.get(binding_id=binding_id)
    with pytest.raises(Http404):
        services.authorization_delete_preview(admin, payload("exception", scope.pk))
    assert PermissionScope.objects.filter(pk=scope.pk).exists()


@pytest.mark.parametrize(
    "override",
    [{"kind": "role"}, {"id": 0}, {"reason": " \t "}, {"reason": "x" * 1001}, {"unexpected": True}],
)
def test_delete_input_is_strict_and_reason_required(admin, employee, override):
    object_id = exception(admin, employee[0])
    with pytest.raises(HttpError) as caught:
        services.authorization_delete_preview(
            admin, {**payload("exception", object_id), **override}
        )
    assert caught.value.status_code == 422
    assert PermissionScope.objects.filter(pk=object_id).exists()


@pytest.mark.parametrize("phase", ["preview", "save"])
@pytest.mark.parametrize("field", ["is_superuser", "is_active"])
def test_delete_rechecks_actor_from_database(admin, employee, phase, field):
    object_id = exception(admin, employee[0])
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data) if phase == "save" else None
    User.objects.filter(pk=admin.pk).update(**{field: False})
    with pytest.raises(PermissionDenied):
        if phase == "preview":
            services.authorization_delete_preview(admin, data)
        else:
            services.authorization_delete(
                admin, {**data, "preview_token": preview["preview_token"]}
            )
    assert PermissionScope.objects.filter(pk=object_id).exists()


@pytest.mark.parametrize(
    "mismatch", ["actor", "reason", "id", "kind", "action", "expiry", "replay"]
)
def test_delete_token_binding_expiry_and_replay(admin, employee, mismatch, monkeypatch):
    object_id = exception(admin, employee[0])
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    actor = admin
    if mismatch == "actor":
        actor = User.objects.create(username="other-admin", is_superuser=True)
    elif mismatch == "reason":
        data["reason"] = "另一原因"
    elif mismatch == "id":
        data["id"] = exception(admin, employee[0])
    elif mismatch == "kind":
        data["kind"] = "binding"
    elif mismatch == "action":
        preview = services.authorization_preview(
            admin, dict(kind="role", name="角色", reason="测试")
        )
    elif mismatch == "expiry":
        now = signing.time.time()
        monkeypatch.setattr(signing.time, "time", lambda: now + 301)
    elif mismatch == "replay":
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    with pytest.raises((HttpError, Http404)):
        services.authorization_delete(actor, {**data, "preview_token": preview["preview_token"]})
    assert PermissionScope.objects.filter(pk=object_id).exists() == (mismatch != "replay")


@pytest.mark.parametrize(
    "change",
    [
        "scope_flags",
        "scope_people",
        "scope_departments",
        "role_permissions",
        "group_permissions",
        "user_permissions",
        "group_membership",
        "mode",
        "eligibility",
        "environment",
        "binding",
        "role_name",
        "person_status",
        "assignment",
        "auth_version",
    ],
)
def test_delete_preview_invalidates_on_complete_configuration_change(
    admin, employee, settings, change
):
    person, department, _, _ = employee
    object_id = exception(admin, person)
    role_id = role(admin)
    role_row = RoleProfile.objects.get(pk=role_id)
    user = User.objects.create(username="member")
    UserPersonLink.objects.create(user=user, person=person, created_by=admin)
    binding_id = save(
        admin,
        kind="binding",
        role_id=role_id,
        person_id=person.pk,
        scopes=[{"permission_code": CODE, "scope": "self"}],
    )["id"]
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="view_project"
    )
    if change == "scope_flags":
        PermissionScope.objects.filter(binding_id=binding_id).update(
            reason="范围改动", is_active=False
        )
    elif change == "scope_people":
        PermissionScope.objects.get(binding_id=binding_id).people.add(person)
    elif change == "scope_departments":
        PermissionScope.objects.get(binding_id=binding_id).departments.add(department)
    elif change == "role_permissions":
        role_row.permissions.clear()
    elif change == "group_permissions":
        role_row.group.permissions.add(permission)
    elif change == "user_permissions":
        user.user_permissions.add(permission)
    elif change == "group_membership":
        user.groups.add(role_row.group)
    elif change == "mode":
        activate_granular_permissions()
    elif change == "eligibility":
        User.objects.filter(pk=user.pk).update(
            is_integration_principal=True, password="!noninteractive"
        )
    elif change == "environment":
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["other-tenant"]
    elif change == "binding":
        AuthorizationBinding.objects.filter(pk=binding_id).update(include_descendants=True)
    elif change == "role_name":
        Group.objects.filter(pk=role_row.group_id).update(name="已改名")
    elif change == "person_status":
        person.status = "LEFT"
        person.save(update_fields=["status"])
    elif change == "assignment":
        assignment = employee[3]
        assignment.effective_to = timezone.localdate()
        assignment.save(update_fields=["effective_to"])
    elif change == "auth_version":
        User.objects.filter(pk=user.pk).update(auth_version=2)
    with pytest.raises(HttpError) as caught:
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert caught.value.status_code == 409
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


def test_boundary_crossing_after_preview_invalidates_delete(admin, employee, monkeypatch):
    now = timezone.now()
    object_id = exception(admin, employee[0], valid_until=now + timedelta(seconds=5))
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    monkeypatch.setattr(
        "modules.iam.use_cases.authorization_delete.timezone.now",
        lambda: now + timedelta(seconds=6),
    )
    with pytest.raises(HttpError) as caught:
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert caught.value.status_code == 409
    assert PermissionScope.objects.filter(pk=object_id).exists()


def test_audit_failure_rolls_back_live_delete_and_revision(admin, employee, monkeypatch):
    object_id = exception(admin, employee[0])
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.iam.use_cases.authorization_delete.record_business_operation", fail
    )
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert AuthorizationRevision.objects.get(pk=1).version == preview["revision"]
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


def test_archive_read_permission_search_and_pagination(admin, employee):
    person = employee[0]
    for reason in ["撤销甲", "撤销乙", "撤销丙"]:
        remove(admin, payload("exception", exception(admin, person), reason))
    page = services.authorization_archives(admin, offset=1, limit=1)
    assert page["count"] == 3
    assert [row.reason for row in page["items"]] == ["撤销乙"]
    assert services.authorization_archives(admin, "撤销甲")["count"] == 1
    actor = User.objects.create(username="reader")
    with pytest.raises(PermissionDenied):
        services.authorization_archives(actor)
    actor.user_permissions.add(Permission.objects.get(codename="view_permission_management"))
    assert services.authorization_archives(User.objects.get(pk=actor.pk))["count"] == 3
    with pytest.raises(PermissionDenied):
        services.authorization_delete_preview(actor, payload("exception", exception(admin, person)))


def test_http_delete_contract_and_archives(admin, employee, client, settings):
    admin, _ = create_ready_actor(settings, suffix="delete-http-admin")
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(admin)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=admin).pk
    session["iam_auth_version"] = admin.auth_version
    session.save()
    object_id = exception(admin, employee[0])
    data = payload("exception", object_id)
    assert (
        client.post(
            "/api/v1/iam/authorization/delete-preview",
            {**data, "extra": True},
            content_type="application/json",
        ).status_code
        == 422
    )
    preview = client.post(
        "/api/v1/iam/authorization/delete-preview", data, content_type="application/json"
    )
    assert preview.status_code == 200
    result = client.post(
        "/api/v1/iam/authorization/delete",
        {**data, "preview_token": preview.json()["preview_token"]},
        content_type="application/json",
    )
    assert result.status_code == 200
    assert result.json()["id"] == object_id
    archives = client.get("/api/v1/iam/authorization/archives?offset=0&limit=1")
    assert archives.status_code == 200
    assert archives.json()["count"] == 1
    assert archives.json()["items"][0]["before"]["configuration"]["kind"] == "exception"
    assert client.get("/api/v1/iam/authorization/archives?offset=-1").status_code == 422


def test_granular_runtime_revokes_deleted_source_but_keeps_other_source(admin, settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="delete-runtime")
    attach_company_fixture(person)
    object_id = save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": CODE, "scope": "all"}],
    )["id"]
    kept_id = exception(admin, person)
    assert services.business_permission_scope(actor, CODE) == "all"
    remove(admin, payload("exception", object_id))
    assert services.business_permission_scope(actor, CODE) == "self"
    remove(admin, payload("exception", kept_id))
    assert services.business_permission_scope(actor, CODE) == "none"


@pytest.mark.parametrize("phase", ["preview", "archive", "delete", "revision"])
def test_effective_boundary_crossed_during_work_rolls_back(admin, employee, monkeypatch, phase):
    from modules.iam.use_cases import authorization_delete as deletion

    now = timezone.now()
    object_id = exception(admin, employee[0], valid_until=now + timedelta(seconds=5))
    data = payload("exception", object_id)
    clock = [now]
    monkeypatch.setattr(deletion.timezone, "now", lambda: clock[0])
    revision = AuthorizationRevision.objects.get(pk=1).version
    if phase == "preview":
        original = deletion.explanation

        def cross_during_projection(*args, **kwargs):
            result = original(*args, **kwargs)
            clock[0] = now + timedelta(seconds=6)
            return result

        monkeypatch.setattr(deletion, "explanation", cross_during_projection)
        with pytest.raises(HttpError) as caught:
            services.authorization_delete_preview(admin, data)
    else:
        preview = services.authorization_delete_preview(admin, data)
        if phase == "archive":
            original = deletion.record_business_operation

            def cross_during_archive(**kwargs):
                result = original(**kwargs)
                clock[0] = now + timedelta(seconds=6)
                return result

            monkeypatch.setattr(deletion, "record_business_operation", cross_during_archive)
        elif phase == "delete":
            original = PermissionScope.delete

            def cross_during_delete(self, *args, **kwargs):
                result = original(self, *args, **kwargs)
                clock[0] = now + timedelta(seconds=6)
                return result

            monkeypatch.setattr(PermissionScope, "delete", cross_during_delete)
        else:
            original = AuthorizationRevision.save

            def cross_during_revision(self, *args, **kwargs):
                result = original(self, *args, **kwargs)
                clock[0] = now + timedelta(seconds=6)
                return result

            monkeypatch.setattr(AuthorizationRevision, "save", cross_during_revision)
        with pytest.raises(HttpError) as caught:
            services.authorization_delete(
                admin, {**data, "preview_token": preview["preview_token"]}
            )
    assert caught.value.status_code == 409
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert AuthorizationRevision.objects.get(pk=1).version == revision
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


def test_changed_configuration_during_preview_is_rejected(admin, employee, monkeypatch):
    from modules.iam.use_cases import authorization_delete as deletion

    object_id = exception(admin, employee[0])
    original = deletion.explanation
    mutated = [False]

    def change_before_simulation(*args, **kwargs):
        result = original(*args, **kwargs)
        if not mutated[0]:
            PermissionScope.objects.filter(pk=object_id).update(reason="计算过程中改变")
            mutated[0] = True
        return result

    monkeypatch.setattr(deletion, "explanation", change_before_simulation)
    with pytest.raises(HttpError) as caught:
        services.authorization_delete_preview(admin, payload("exception", object_id))
    assert caught.value.status_code == 409
    assert PermissionScope.objects.get(pk=object_id).reason == "测试"
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


def test_archive_read_uses_granular_permission_and_fresh_identity(admin, settings):
    activate_granular_permissions()
    reader, person = create_ready_actor(settings, suffix="archive-reader")
    attach_company_fixture(person)
    with pytest.raises(PermissionDenied):
        services.authorization_archives(reader)
    save(
        admin,
        kind="exception",
        person_id=person.pk,
        scopes=[{"permission_code": "iam.view_permission_management", "scope": "all"}],
    )
    assert services.authorization_archives(reader) == {"count": 0, "items": []}
    User.objects.filter(pk=reader.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.authorization_archives(reader)


def test_archive_preserves_exact_microsecond_validity(admin, employee):
    start = datetime(2020, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
    end = datetime(2090, 1, 2, 3, 4, 5, 654321, tzinfo=UTC)
    object_id = exception(admin, employee[0], valid_from=start, valid_until=end)
    remove(admin, payload("exception", object_id))
    snapshot = services.authorization_archives(admin)["items"][0].before["configuration"]
    assert snapshot["valid_from"] == "2020-01-02T03:04:05.123456Z"
    assert snapshot["valid_until"] == "2090-01-02T03:04:05.654321Z"
    assert snapshot["scopes"][0]["valid_from"] == "2020-01-02T03:04:05.123456Z"
    assert snapshot["scopes"][0]["valid_until"] == "2090-01-02T03:04:05.654321Z"


def test_submillisecond_scope_change_invalidates_preview(admin, employee):
    end = datetime(2090, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
    object_id = exception(admin, employee[0], valid_until=end)
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    PermissionScope.objects.filter(pk=object_id).update(valid_until=end.replace(microsecond=123457))
    with pytest.raises(HttpError) as caught:
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert caught.value.status_code == 409
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()


@pytest.mark.parametrize(
    "master", ["person", "assignment", "organization", "position", "identity", "grant", "link"]
)
def test_submillisecond_master_change_invalidates_preview(admin, settings, master):
    actor, person = create_ready_actor(settings, suffix="microseconds")
    attach_company_fixture(person)
    rows = {
        "person": person,
        "assignment": EmploymentAssignment.objects.get(person=person),
        "organization": person.organization,
        "position": person.position,
        "identity": FeishuIdentity.objects.get(user=actor),
        "grant": actor.logingrant,
        "link": actor.userpersonlink,
    }
    row = rows[master]
    original = datetime(2020, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
    type(row).objects.filter(pk=row.pk).update(created_at=original)
    object_id = exception(admin, person)
    data = payload("exception", object_id)
    preview = services.authorization_delete_preview(admin, data)
    type(row).objects.filter(pk=row.pk).update(created_at=original.replace(microsecond=123457))
    with pytest.raises(HttpError) as caught:
        services.authorization_delete(admin, {**data, "preview_token": preview["preview_token"]})
    assert caught.value.status_code == 409
    assert PermissionScope.objects.filter(pk=object_id).exists()
    assert not BusinessOperation.objects.filter(action="authorization.deleted").exists()
