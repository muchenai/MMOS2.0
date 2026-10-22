from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    PermissionScope,
    RoleProfile,
    User,
)

pytestmark = pytest.mark.django_db
WRITE = "annotation.change_quotation"
READ = "annotation.view_quotation"
CHILD = "annotation.create_subproject"


def permission(code):
    app, name = code.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=name)


@pytest.fixture
def admin():
    return User.objects.create(username="transition-admin", is_superuser=True)


@pytest.fixture
def employee(settings):
    actor, person = create_ready_actor(settings, suffix="transition")
    attach_company_fixture(person)
    return actor, person


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def mode(request):
    if request.param == "GRANULAR":
        activate_granular_permissions()
    return request.param


def source(person, *, name="Explicit source", scope="self", **kwargs):
    role = RoleProfile.objects.create(group=Group.objects.create(name=name))
    role.permissions.set([permission(READ), permission(WRITE), permission(CHILD)])
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="Existing reviewed grant", **kwargs
    )
    for code in [READ, WRITE, CHILD]:
        PermissionScope.objects.create(binding=binding, permission=permission(code), scope=scope)
    return role, binding


def restriction(kind, object_id, *operations):
    return {
        "kind": kind,
        "id": object_id,
        "operations": list(operations),
        "reason": "Reviewed restriction",
    }


def test_new_pm_template_is_read_only_and_explicit_grants_still_work(employee):
    actor, _ = employee
    services.initialize_project_roles()
    actor.groups.add(Group.objects.get(name="ERP Project PM"))
    assert services.project_permission_scope(actor, READ) == "self"
    assert services.project_permission_scope(actor, WRITE) == "none"
    assert not actor.has_perm(CHILD)
    actor.user_permissions.add(permission(WRITE))
    assert services.project_permission_scope(actor, WRITE) == "self"


def test_initializer_never_changes_existing_groups_and_pmo_keeps_independent_bypass():
    pm = Group.objects.create(name="ERP Project PM")
    pm.permissions.add(permission(WRITE), permission(CHILD))
    pmo = Group.objects.create(name="ERP Project PMO")
    services.initialize_project_roles()
    assert set(pm.permissions.all()) == {permission(WRITE), permission(CHILD)}
    assert not pmo.permissions.exists()
    pmo.delete()
    services.initialize_project_roles()
    pmo = Group.objects.get(name="ERP Project PMO")
    assert pmo.permissions.filter(codename="bypass_quotation_review").exists()
    assert pmo.permissions.filter(codename="review_quotation").exists()


def test_native_quote_scope_respects_pm_pmo_explicit_all_and_denies(employee):
    actor, person = employee
    actor.user_permissions.add(permission(READ), permission(WRITE))
    assert services.project_permission_scope(actor, READ) == "self"
    assert services.project_permission_scope(actor, WRITE) == "self"
    actor.user_permissions.add(permission("annotation.manage_all_projects"))
    assert services.project_permission_scope(actor, READ) == "all"
    assert services.project_permission_scope(actor, WRITE) == "all"
    actor.user_permissions.remove(permission("annotation.manage_all_projects"))
    grant_operation(person, READ, "all")
    assert services.project_permission_scope(actor, READ) == "all"
    grant_operation(person, READ, "self", effect="deny")
    assert services.project_permission_scope(actor, READ) == "all_except_self"
    grant_operation(person, READ, "all", effect="deny")
    assert services.project_permission_scope(actor, READ) == "none"


def test_preview_lists_sources_exceptions_and_does_not_write(admin, employee):
    actor, person = employee
    role, binding = source(person)
    other, _ = source(person, name="Second legitimate role")
    extra = grant_operation(person, WRITE, "all")
    deny = grant_operation(person, CHILD, "self", effect="deny")
    actor.user_permissions.add(permission(WRITE))
    counts = (BusinessOperation.objects.count(), AuthorizationRevision.objects.count())
    preview = services.preview_quotation_permission_transition(admin)
    assert (BusinessOperation.objects.count(), AuthorizationRevision.objects.count()) == counts
    assert {
        ("role", role.pk),
        ("binding", binding.pk),
        ("exception", extra.pk),
        ("exception", deny.pk),
    } <= {(row["kind"], row["id"]) for row in preview["sources"]}
    info = next(row for row in preview["subjects"] if row["user_id"] == actor.pk)
    assert set(info["role_ids"]) == {role.pk, other.pk}
    assert extra.pk in info["individual_source_ids"]
    assert WRITE in info["legacy_individual_operations"]
    assert any(row["user_id"] == admin.pk and row["is_superuser"] for row in preview["subjects"])
    assert preview["counts"]["multi_role_subjects"] == 1


def test_preview_rejects_native_source_change_during_inventory(admin, employee, monkeypatch):
    from modules.iam.use_cases import quotation_permission_transition as transition

    actor, _ = employee
    inventory = transition._inventory

    def concurrent_native_grant():
        result = inventory()
        actor.user_permissions.add(permission(WRITE))
        return result

    monkeypatch.setattr(transition, "_inventory", concurrent_native_grant)
    with pytest.raises(HttpError, match="变化"):
        services.preview_quotation_permission_transition(admin)


def test_apply_only_selected_binding_operations_preserves_other_sources_and_audits(
    admin, employee, mode
):
    actor, person = employee
    end = timezone.now() + timedelta(days=20)
    role, binding = source(person, valid_until=end, is_active=False)
    other, _ = source(person, name="Legitimate PMO")
    extra = grant_operation(person, WRITE, "all", valid_until=end)
    deny = grant_operation(person, CHILD, "self", effect="deny", valid_until=end)
    preview = services.preview_quotation_permission_transition(admin)
    result = services.apply_quotation_permission_transition(
        admin, preview["fingerprint"], [restriction("binding", binding.pk, WRITE, CHILD)]
    )
    binding.refresh_from_db()
    assert binding.valid_until == end and binding.is_active is False
    assert list(binding.scopes.values_list("permission__codename", "scope")) == [
        ("view_quotation", "self")
    ]
    assert role.permissions.count() == other.permissions.count() == 3
    assert PermissionScope.objects.get(pk=extra.pk).valid_until == end
    assert PermissionScope.objects.get(pk=deny.pk).effect == "deny"
    assert services.project_permission_scope(actor, WRITE) == "all"
    assert result["applied_count"] == 1
    assert (
        BusinessOperation.objects.filter(action="authorization.changed", actor=admin).count() == 1
    )
    assert BusinessOperation.objects.filter(
        action="authorization.quotation_permission_transition", actor=admin
    ).exists()


def test_multiple_selected_sources_get_fresh_public_save_previews(admin, employee, mode):
    _, person = employee
    _, first = source(person)
    _, second = source(person, name="Second source")
    extra = grant_operation(person, WRITE, "self", valid_until=timezone.now() + timedelta(days=1))
    before = (extra.valid_until, extra.scope)
    preview = services.preview_quotation_permission_transition(admin)
    result = services.apply_quotation_permission_transition(
        admin,
        preview["fingerprint"],
        [
            restriction("binding", first.pk, WRITE),
            restriction("binding", second.pk, CHILD),
            restriction("exception", extra.pk, WRITE),
        ],
    )
    extra.refresh_from_db()
    assert not extra.is_active and (extra.valid_until, extra.scope) == before
    assert result["applied_count"] == 3
    assert result["revision"] == preview["revision"] + 3


@pytest.mark.parametrize("stage", ["preview", "save"])
@pytest.mark.parametrize("source_kind", ["binding", "role"])
@pytest.mark.parametrize(
    "mutation",
    [
        "native_individual",
        "native_group",
        "unrelated_scope",
        "retained_scope",
        "retained_permission",
    ],
)
def test_apply_rejects_unreviewed_configuration_changes_during_public_mutation(
    admin, employee, monkeypatch, stage, mutation, source_kind
):
    actor, person = employee
    role, binding = source(person)
    extra = grant_operation(person, WRITE, "self")
    group = Group.objects.create(name="Concurrent native authority")
    group.permissions.add(permission(WRITE))
    preview = services.preview_quotation_permission_transition(admin)
    original = getattr(services, f"authorization_{stage}")
    calls = 0

    def mutate_after_first_public_call(*args, **kwargs):
        nonlocal calls
        result = original(*args, **kwargs)
        calls += 1
        if calls == 1:
            if mutation == "native_individual":
                actor.user_permissions.add(permission(WRITE))
            elif mutation == "native_group":
                actor.groups.add(group)
            elif mutation == "unrelated_scope":
                grant_operation(person, CHILD, "all")
            elif mutation == "retained_scope":
                binding.scopes.filter(permission=permission(READ)).update(scope="all")
            else:
                role.permissions.add(permission("annotation.review_quotation"))
        return result

    monkeypatch.setattr(services, f"authorization_{stage}", mutate_after_first_public_call)
    with pytest.raises(HttpError, match="变化"):
        services.apply_quotation_permission_transition(
            admin,
            preview["fingerprint"],
            [
                restriction(
                    source_kind, binding.pk if source_kind == "binding" else role.pk, WRITE
                ),
                restriction("exception", extra.pk, WRITE),
            ],
        )
    assert binding.scopes.filter(permission=permission(WRITE)).exists()
    assert PermissionScope.objects.get(pk=extra.pk).is_active
    assert not BusinessOperation.objects.filter(action__startswith="authorization.").exists()
    assert not actor.user_permissions.filter(pk=permission(WRITE).pk).exists()
    assert not actor.groups.filter(pk=group.pk).exists()
    assert not PermissionScope.objects.filter(person=person, permission=permission(CHILD)).exists()


def test_exact_role_restriction_preserves_other_role_bindings_and_scope(admin, employee, mode):
    _, person = employee
    role, binding = source(person, valid_until=timezone.now() + timedelta(days=2))
    _, other_binding = source(person, name="Explicit independent ability", scope="all")
    unchanged = list(other_binding.scopes.values())
    read = binding.scopes.get(permission=permission(READ))
    read.valid_until = timezone.now() + timedelta(days=1)
    read.reason = "independent metadata"
    read.save()
    preview = services.preview_quotation_permission_transition(admin)
    services.apply_quotation_permission_transition(
        admin, preview["fingerprint"], [restriction("role", role.pk, WRITE)]
    )
    assert set(role.permissions.values_list("codename", flat=True)) == {
        "view_quotation",
        "create_subproject",
    }
    assert not binding.scopes.filter(permission=permission(WRITE)).exists()
    assert list(other_binding.scopes.values()) == unchanged
    read.refresh_from_db()
    assert read.reason == "independent metadata" and read.valid_until is not None
    assert binding.scopes.filter(permission=permission(CHILD), scope="self").exists()


@pytest.mark.parametrize("kind", ["role", "binding"])
def test_applied_restriction_cannot_restore_removed_scope_before_commit(
    admin, employee, monkeypatch, kind
):
    _, person = employee
    role, binding = source(person)
    preview = services.preview_quotation_permission_transition(admin)
    save = services.authorization_save

    def restore_removed_scope(*args, **kwargs):
        result = save(*args, **kwargs)
        PermissionScope.objects.get_or_create(
            binding=binding, permission=permission(WRITE), defaults={"scope": "self"}
        )
        return result

    monkeypatch.setattr(services, "authorization_save", restore_removed_scope)
    with pytest.raises(HttpError, match="变化"):
        services.apply_quotation_permission_transition(
            admin,
            preview["fingerprint"],
            [restriction(kind, role.pk if kind == "role" else binding.pk, WRITE)],
        )
    assert role.permissions.filter(pk=permission(WRITE).pk).exists()
    assert binding.scopes.filter(permission=permission(WRITE)).exists()
    assert not BusinessOperation.objects.filter(action__startswith="authorization.").exists()


def test_legacy_bound_role_is_unresolved_and_cannot_be_changed(admin, employee):
    _, person = employee
    role, binding = source(person, is_legacy_source=True)
    preview = services.preview_quotation_permission_transition(admin)
    item = next(s for s in preview["sources"] if s["kind"] == "role" and s["id"] == role.pk)
    assert item["unresolved"]
    with pytest.raises(HttpError):
        services.apply_quotation_permission_transition(
            admin, preview["fingerprint"], [restriction("role", role.pk, WRITE)]
        )
    assert binding.scopes.filter(permission=permission(WRITE)).exists()


def test_preview_inventory_contains_pending_ids_without_quotation_details(admin, employee):
    from modules.annotation.models import ProjectQuote
    from modules.approval.models import ApprovalInstance, ApprovalTask

    actor, _ = employee
    services.initialize_project_roles()
    actor.groups.add(Group.objects.get(name="ERP Project PM"))
    quote = ProjectQuote.objects.create(
        status="DRAFT", created_by=actor, details={"secret": "not in preview"}
    )
    instance = ApprovalInstance.objects.create(
        approval_type="PROJECT_QUOTATION", object_id=quote.pk
    )
    task = ApprovalTask.objects.create(instance=instance, initiator=actor, status="PENDING")
    preview = services.preview_quotation_permission_transition(admin)
    assert preview["pm_default"]["user_ids"] == [actor.pk]
    assert preview["pending"]["quotations"][0]["id"] == quote.pk
    assert preview["pending"]["tasks"][0]["id"] == task.pk
    assert "not in preview" not in str(preview)


@pytest.mark.parametrize(
    "invalid",
    [
        "tampered",
        "expired",
        "different_actor",
        "empty",
        "extra_field",
        "duplicate",
        "role_binding_overlap",
    ],
)
def test_invalid_accepted_preview_or_manifest_cannot_mutate(admin, employee, monkeypatch, invalid):
    _, person = employee
    role, binding = source(person)
    preview = services.preview_quotation_permission_transition(admin)
    fingerprint = preview["fingerprint"]
    changes = [restriction("binding", binding.pk, WRITE)]
    if invalid == "tampered":
        fingerprint += "tampered"
    elif invalid == "expired":
        import time

        now = time.time()
        monkeypatch.setattr("django.core.signing.time.time", lambda: now + 301)
    elif invalid == "different_actor":
        admin = User.objects.create(username="other-admin", is_superuser=True)
    elif invalid == "empty":
        changes = []
    elif invalid == "extra_field":
        changes[0]["scope"] = "all"
    elif invalid == "duplicate":
        changes *= 2
    else:
        changes.append(restriction("role", role.pk, CHILD))
    with pytest.raises(HttpError):
        services.apply_quotation_permission_transition(admin, fingerprint, changes)
    assert binding.scopes.filter(permission=permission(WRITE)).exists()
    assert not BusinessOperation.objects.filter(action="authorization.changed").exists()


@pytest.mark.parametrize("mutation", ["scope", "legacy", "microsecond", "actor"])
def test_stale_fingerprint_rejects_all_changes(admin, employee, mutation):
    actor, person = employee
    _, binding = source(person)
    preview = services.preview_quotation_permission_transition(admin)
    if mutation == "scope":
        binding.scopes.filter(permission=permission(WRITE)).update(scope="all")
    elif mutation == "legacy":
        actor.user_permissions.add(permission(WRITE))
    elif mutation == "microsecond":
        binding.valid_until = timezone.now() + timedelta(days=1)
        binding.save()
    else:
        admin.is_superuser = False
        admin.save()
    with pytest.raises((HttpError, PermissionDenied)):
        services.apply_quotation_permission_transition(
            admin, preview["fingerprint"], [restriction("binding", binding.pk, WRITE)]
        )
    assert binding.scopes.filter(permission=permission(WRITE)).exists()
    assert not BusinessOperation.objects.filter(action="authorization.changed").exists()


@pytest.mark.parametrize("kind", ["deny", "legacy", "metadata", "unrelated"])
def test_ambiguous_or_expanding_restrictions_are_rejected(admin, employee, kind):
    _, person = employee
    _, binding = source(person)
    target = restriction("binding", binding.pk, WRITE)
    if kind == "deny":
        row = grant_operation(person, WRITE, "self", effect="deny")
        target = restriction("exception", row.pk, WRITE)
    elif kind == "legacy":
        binding.is_legacy_source = True
        binding.save()
    elif kind == "metadata":
        binding.scopes.filter(permission=permission(READ)).update(is_active=False)
    else:
        target["operations"] = [READ]
    preview = services.preview_quotation_permission_transition(admin)
    if kind != "unrelated":
        row = next(
            row
            for row in preview["sources"]
            if row["kind"] == target["kind"] and row["id"] == target["id"]
        )
        assert row["unresolved"]
    with pytest.raises(HttpError):
        services.apply_quotation_permission_transition(admin, preview["fingerprint"], [target])
    assert binding.scopes.filter(permission=permission(WRITE)).exists()


def test_legacy_native_sources_are_visible_unresolved_and_not_guessed(admin, employee):
    actor, _ = employee
    group = Group.objects.create(name="PM-looking but explicit")
    group.permissions.add(permission(WRITE))
    actor.groups.add(group)
    preview = services.preview_quotation_permission_transition(admin)
    row = next(
        row for row in preview["sources"] if row["kind"] == "legacy_group" and row["id"] == group.pk
    )
    assert row["unresolved"] and row["operations"] == [WRITE]
    with pytest.raises(HttpError):
        services.apply_quotation_permission_transition(
            admin, preview["fingerprint"], [restriction("legacy_group", group.pk, WRITE)]
        )
    assert group.permissions.filter(pk=permission(WRITE).pk).exists()


def test_batch_audit_failure_rolls_back_every_source(admin, employee, monkeypatch):
    _, person = employee
    _, binding = source(person)
    extra = grant_operation(person, WRITE, "self")
    preview = services.preview_quotation_permission_transition(admin)

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.iam.use_cases.quotation_permission_transition.record_business_operation", fail
    )
    with pytest.raises(RuntimeError):
        services.apply_quotation_permission_transition(
            admin,
            preview["fingerprint"],
            [restriction("binding", binding.pk, WRITE), restriction("exception", extra.pk, WRITE)],
        )
    assert binding.scopes.filter(permission=permission(WRITE)).exists()
    assert PermissionScope.objects.get(pk=extra.pk).is_active
    assert not BusinessOperation.objects.filter(action="authorization.changed").exists()


def test_management_command_defaults_to_preview_and_requires_apply_evidence(admin):
    output = StringIO()
    call_command("preview_quotation_permission_transition", actor_id=admin.pk, stdout=output)
    assert '"fingerprint"' in output.getvalue()
    assert not BusinessOperation.objects.exists()
    from django.core.management.base import CommandError

    with pytest.raises(CommandError):
        call_command("preview_quotation_permission_transition", actor_id=admin.pk, apply=True)


def test_management_command_applies_only_explicit_manifest(admin, employee, tmp_path):
    import json

    _, person = employee
    _, binding = source(person)
    preview = services.preview_quotation_permission_transition(admin)
    manifest = tmp_path / "changes.json"
    manifest.write_text(json.dumps([restriction("binding", binding.pk, WRITE)]), encoding="utf-8")
    output = StringIO()
    call_command(
        "preview_quotation_permission_transition",
        actor_id=admin.pk,
        apply=True,
        fingerprint=preview["fingerprint"],
        changes_file=manifest,
        stdout=output,
    )
    assert json.loads(output.getvalue())["applied_count"] == 1
    assert not binding.scopes.filter(permission=permission(WRITE)).exists()


def test_granular_initializer_does_not_create_native_grants(mode):
    if mode == "LEGACY":
        return
    assert "ERP Project PM" in services.initialize_project_roles()
    assert not Group.objects.filter(name="ERP Project PM").exists()
