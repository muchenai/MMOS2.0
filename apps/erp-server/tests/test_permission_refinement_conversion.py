"""Permission refinement preserves source boundaries, not just today's effective users."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor
from modules.audit.models import BusinessOperation
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    RoleProfile,
)
from modules.iam.use_cases import permission_refinement_conversion as conversion

pytestmark = pytest.mark.django_db


def permission(code):
    app, codename = code.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=codename)


@pytest.fixture
def context(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="refinement")
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    role = RoleProfile.objects.create(group=Group.objects.create(name="ordinary-label"))
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="reviewed source"
    )
    return actor, person, role, binding


def scope(person, code, *, binding=None, **kwargs):
    return PermissionScope.objects.create(
        person=person if binding is None else None,
        binding=binding,
        permission=permission(code),
        scope=kwargs.pop("scope", "all"),
        reason="source reason",
        **kwargs,
    )


def apply(actor):
    preview = conversion.preview_permission_refinements(actor)
    assert preview["can_apply"], preview["blockers"]
    return conversion.apply_permission_refinements(actor, preview["fingerprint"])


def test_preview_reads_only_and_apply_preserves_future_inactive_and_denied_sources(context):
    actor, person, role, binding = context
    old = "annotation.manage_customers"
    role.permissions.add(permission(old))
    future = timezone.now() + timedelta(days=20)
    binding.valid_from = future
    binding.valid_until = future + timedelta(days=20)
    binding.is_active = False
    binding.save()
    original = scope(
        person,
        old,
        binding=binding,
        valid_from=future,
        valid_until=future + timedelta(days=10),
        is_active=False,
    )
    original.departments.add(person.organization)
    original.people.add(person)
    denied = scope(
        person, old, effect="deny", valid_from=future, valid_until=future + timedelta(days=5)
    )
    before = (
        PermissionScope.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
        BusinessOperation.objects.count(),
    )
    preview = conversion.preview_permission_refinements(actor)
    assert before == (
        PermissionScope.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
        BusinessOperation.objects.count(),
    )
    assert preview["can_apply"]
    result = conversion.apply_permission_refinements(actor, preview["fingerprint"])
    assert result["copied_sources"] == 10
    copy = PermissionScope.objects.get(
        binding=binding, permission=permission("annotation.edit_customer")
    )
    assert (
        not copy.is_active
        and copy.valid_from == original.valid_from
        and copy.valid_until == original.valid_until
    )
    assert list(copy.departments.all()) == list(original.departments.all())
    assert list(copy.people.all()) == list(original.people.all())
    copied_deny = PermissionScope.objects.get(
        person=person, permission=permission("annotation.view_customers"), effect="deny"
    )
    assert (
        copied_deny.valid_from == denied.valid_from
        and copied_deny.valid_until == denied.valid_until
    )
    binding.refresh_from_db()
    assert not binding.is_active and binding.valid_from == future
    assert role.permissions.filter(codename="edit_customer").exists()
    assert not actor.groups.exists()


def test_stale_preview_rejected_atomically(context):
    actor, person, _, _ = context
    original = scope(person, "annotation.manage_customers")
    preview = conversion.preview_permission_refinements(actor)
    original.valid_until = timezone.now() + timedelta(days=1)
    original.save()
    count = PermissionScope.objects.count()
    with pytest.raises(HttpError, match="已变化"):
        conversion.apply_permission_refinements(actor, preview["fingerprint"])
    assert PermissionScope.objects.count() == count
    assert conversion.RECEIPT_KEY not in BusinessPermissionCutover.objects.get(pk=1).mapping


def test_apply_is_idempotent_without_regranting_revoked_targets(context):
    actor, person, _, _ = context
    scope(person, "annotation.manage_customers")
    result = apply(actor)
    target = PermissionScope.objects.get(
        person=person, permission=permission("annotation.edit_customer")
    )
    target.is_active = False
    target.save()
    count = PermissionScope.objects.count()
    replay = conversion.apply_permission_refinements(actor, result["fingerprint"])
    assert replay["already_applied"]
    assert PermissionScope.objects.count() == count
    target.refresh_from_db()
    assert not target.is_active
    assert BusinessOperation.objects.filter(action="authorization.permissions_refined").count() == 1


def test_existing_conflicting_target_blocks_every_copy(context):
    actor, person, _, _ = context
    scope(person, "annotation.manage_customers")
    scope(person, "annotation.edit_customer", is_active=False)
    preview = conversion.preview_permission_refinements(actor)
    assert any(row["kind"] == "target_conflict" for row in preview["blockers"])
    count = PermissionScope.objects.count()
    with pytest.raises(HttpError, match="无法精确转换"):
        conversion.apply_permission_refinements(actor, preview["fingerprint"])
    assert PermissionScope.objects.count() == count


def test_exact_existing_target_is_deduplicated(context):
    actor, person, _, _ = context
    scope(person, "annotation.manage_customers")
    scope(person, "annotation.edit_customer")
    result = apply(actor)
    assert result["copied_sources"] == 4
    assert (
        PermissionScope.objects.filter(
            person=person, permission=permission("annotation.edit_customer")
        ).count()
        == 1
    )


def test_quote_requires_all_four_matching_sources_and_roles(context):
    actor, person, role, binding = context
    for code in conversion.QUOTE_SOURCES:
        role.permissions.add(permission(code))
        scope(person, code, binding=binding)
        scope(person, code, effect="deny", is_active=False)
    result = apply(actor)
    assert result["copied_sources"] == 2
    assert role.permissions.filter(codename="perform_project_quotation").exists()
    assert PermissionScope.objects.filter(
        permission=permission(conversion.QUOTE_TARGET), effect="deny", is_active=False
    ).exists()


def test_nonidentical_quote_role_or_sources_block_intersection(context):
    actor, person, role, binding = context
    for code in conversion.QUOTE_SOURCES:
        scope(person, code, binding=binding)
    role.permissions.add(*(permission(code) for code in conversion.QUOTE_SOURCES[:-1]))
    preview = conversion.preview_permission_refinements(actor)
    assert any(b["kind"] == "quotation_intersection" for b in preview["blockers"])


@pytest.mark.parametrize("scopes", [("self", "all"), ("all", "self")])
def test_same_binding_amount_sources_merge_exact_self_all_union(context, scopes):
    actor, person, role, binding = context
    codes = ("annotation.view_operating_reports", "annotation.view_operating_finance")
    originals = []
    for code, value in zip(codes, scopes, strict=True):
        role.permissions.add(permission(code))
        originals.append(scope(person, code, binding=binding, scope=value))
    denied = scope(person, codes[0], scope="self", effect="deny")
    preview = conversion.preview_permission_refinements(actor)
    assert preview["can_apply"], preview["blockers"]
    source = next(
        item
        for item in preview["sources"]
        if item["permission_code"] == "annotation.view_operating_value" and item["binding_id"]
    )
    assert source["scope"] == "all"
    assert set(source["source_ids"]) == {row.pk for row in originals}
    result = conversion.apply_permission_refinements(actor, preview["fingerprint"])
    assert result["copied_sources"] == 6
    for code in conversion.REFINEMENT_MAPPINGS[codes[0]]:
        assert (
            PermissionScope.objects.get(binding=binding, permission=permission(code)).scope == "all"
        )
        assert (
            PermissionScope.objects.get(
                person=person, permission=permission(code), effect="deny"
            ).scope
            == denied.scope
        )
    assert list(
        PermissionScope.objects.filter(pk__in=[row.pk for row in originals])
        .order_by("pk")
        .values_list("scope", flat=True)
    ) == list(scopes)


@pytest.mark.parametrize(
    "difference",
    ["valid_from", "valid_until", "is_active", "is_legacy_source", "departments", "reason"],
)
def test_nonidentical_binding_amount_conditions_still_block_conversion(context, difference):
    actor, person, role, binding = context
    codes = ("annotation.view_operating_reports", "annotation.view_operating_finance")
    for code in codes:
        role.permissions.add(permission(code))
        original = scope(person, code, binding=binding, scope="self" if code == codes[0] else "all")
    if difference == "departments":
        original.departments.add(person.organization)
    else:
        value = {
            "valid_from": timezone.now() + timedelta(days=1),
            "valid_until": timezone.now() + timedelta(days=5),
            "is_active": False,
            "is_legacy_source": True,
            "reason": "different source",
        }[difference]
        setattr(original, difference, value)
        original.save(update_fields=[difference])
    preview = conversion.preview_permission_refinements(actor)
    assert any(b["kind"] == "source_collision" for b in preview["blockers"])


def test_dormant_source_cannot_become_effective_through_another_role_edge(context):
    actor, person, role, binding = context
    role.permissions.add(permission("annotation.view_operating_reports"))
    scope(person, "annotation.view_operating_finance", binding=binding)
    preview = conversion.preview_permission_refinements(actor)
    assert any(b["kind"] == "dormant_source" for b in preview["blockers"])


def test_historical_sources_remain_historical(context):
    actor, person, role, binding = context
    old = "annotation.manage_customers"
    role.permissions.add(permission(old))
    binding.is_legacy_source = True
    binding.save()
    scope(person, old, binding=binding, is_legacy_source=True)
    result = apply(actor)
    assert result["copied_sources"] == 5
    assert not PermissionScope.objects.filter(binding=binding, is_legacy_source=False).exists()


@pytest.mark.parametrize("state", ["ordinary", "inactive", "integration", "access_ended"])
def test_only_fresh_active_nonintegration_administrator_may_preview(context, monkeypatch, state):
    actor, _, _, _ = context
    if state == "access_ended":
        monkeypatch.setattr(conversion, "person_access_ended", lambda _: True)
    else:
        setattr(
            actor,
            {
                "ordinary": "is_superuser",
                "inactive": "is_active",
                "integration": "is_integration_principal",
            }[state],
            state == "integration",
        )
        if state == "integration":
            actor.is_superuser = False
            actor.set_unusable_password()
        actor.save()
    with pytest.raises(PermissionDenied):
        conversion.preview_permission_refinements(actor)


def test_unrelated_pm_read_edit_sources_do_not_block_complete_pmo_conversion(context, settings):
    actor, person, role, binding = context
    for code in conversion.QUOTE_SOURCES:
        role.permissions.add(permission(code))
        source = scope(person, code, binding=binding)
        source.reason = code
        source.save(update_fields=["reason"])
    _, pm = create_ready_actor(settings, suffix="pm-only")
    pm_role = RoleProfile.objects.create(group=Group.objects.create(name="PM-only"))
    pm_binding = AuthorizationBinding.objects.create(
        role=pm_role, target_type="person", person=pm, reason="PM own applications"
    )
    for code in ("annotation.view_application", "annotation.edit_application"):
        pm_role.permissions.add(permission(code))
        scope(pm, code, binding=pm_binding, scope="self")
    result = apply(actor)
    assert result["copied_sources"] == 1
    assert PermissionScope.objects.filter(
        binding=binding, permission=permission(conversion.QUOTE_TARGET)
    ).exists()
    assert not pm_role.permissions.filter(codename="perform_project_quotation").exists()
    assert not PermissionScope.objects.filter(
        binding=pm_binding, permission=permission(conversion.QUOTE_TARGET)
    ).exists()


def test_asymmetric_quote_deny_blocks_an_otherwise_complete_pmo_source(context):
    actor, person, role, binding = context
    for code in conversion.QUOTE_SOURCES:
        role.permissions.add(permission(code))
        scope(person, code, binding=binding)
    denied = scope(person, "annotation.view_application", effect="deny")
    preview = conversion.preview_permission_refinements(actor)
    blocker = next(item for item in preview["blockers"] if item["kind"] == "quotation_intersection")
    assert denied.pk in blocker["deny_source_ids"]
    with pytest.raises(HttpError):
        conversion.apply_permission_refinements(actor, preview["fingerprint"])
    assert not PermissionScope.objects.filter(
        permission=permission(conversion.QUOTE_TARGET)
    ).exists()
