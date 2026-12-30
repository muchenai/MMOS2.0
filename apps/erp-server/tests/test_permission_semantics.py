from itertools import product

import pytest

from modules.iam.use_cases.application_authorization import (
    application_entry_allowed,
    application_scope_allows,
    application_scope_summary,
)
from modules.iam.use_cases.business_authorization import effective_scope


@pytest.mark.parametrize(
    "allows,denies,expected",
    [
        ({"assigned"}, set(), "restricted"),
        ({"assigned"}, {"assigned"}, "none"),
        ({"assigned"}, {"all"}, "none"),
        ({"all"}, {"assigned"}, "restricted"),
        ({"self", "assigned"}, set(), "restricted"),
        ({"all"}, {"self"}, "all_except_self"),
        ({"all"}, set(), "all"),
    ],
)
def test_application_summary_keeps_conditional_ranges(allows, denies, expected):
    row = {"allows": [{"scope": s} for s in allows], "denies": [{"scope": s} for s in denies]}
    assert application_scope_summary(row) == expected
    # Functional scope information is never a substitute for object assignment evidence.
    assert effective_scope({"assigned"}, set()) == "none"


def test_conditional_entry_is_the_intersection_of_read_and_action():
    view, approve = "annotation.view_application", "annotation.approve_application"
    context = {
        "person_id": 1,
        "operations": {
            view: {"allows": [{"scope": "assigned"}], "denies": []},
            approve: {"allows": [{"scope": "all"}], "denies": [{"scope": "assigned"}]},
        },
    }
    assert not application_entry_allowed(context, approve)
    context["operations"][approve]["denies"] = []
    assert application_entry_allowed(context, approve)
    for own, assigned in product((False, True), repeat=2):
        assert (
            application_scope_allows(
                context, view, owner_person_id=1 if own else 2, assigned=assigned
            )
            is assigned
        )


def test_read_only_assignment_never_enables_approval():
    context = {
        "person_id": 1,
        "operations": {
            "annotation.view_application": {"allows": [{"scope": "assigned"}], "denies": []}
        },
    }
    assert application_entry_allowed(context, "annotation.view_application")
    assert not application_entry_allowed(context, "annotation.approve_application")


def test_capabilities_expose_conditional_entries_without_bypassing_denies(monkeypatch):
    from types import SimpleNamespace

    from modules.annotation.use_cases import access
    from modules.iam.permission_catalog import BUSINESS_CATALOG

    monkeypatch.setattr(access, "business_permissions_enabled", lambda: True)
    view, approve = "annotation.view_application", "annotation.approve_application"
    context = {
        "person_id": 1,
        "operations": {
            view: {"allows": [{"scope": "assigned"}], "denies": []},
            approve: {"allows": [{"scope": "assigned"}], "denies": []},
        },
    }
    authority = dict(
        scopes=dict.fromkeys(BUSINESS_CATALOG, "none"),
        application_context=context,
        reviewer_eligible=False,
        pmo_member=False,
        direct_eligibility=None,
        audit_scope="none",
    )
    result = access.operation_capabilities(
        SimpleNamespace(is_active=True), authorization=authority, person_id=1
    )
    assert result[view] and result[approve]
    context["operations"][approve]["denies"] = [{"scope": "assigned"}]
    assert not access.operation_capabilities(
        SimpleNamespace(is_active=True), authorization=authority, person_id=1
    )[approve]


@pytest.mark.django_db
def test_real_explanation_does_not_misreport_assigned_as_denied(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.iam import services
    from modules.iam.models import User

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="assigned-explanation")
    grant_operation(person, "annotation.view_application", "assigned")
    admin = User.objects.create(username="explanation-admin", is_superuser=True)
    explanation = services.authorization_explain(admin, person.pk)
    operation = next(
        item
        for item in explanation["operations"]
        if item["permission_code"] == "annotation.view_application"
    )
    assert operation["effective_scope"] == "restricted"
    assert services.application_has_permission(
        actor, "annotation.view_application", owner_person_id=-1, assigned=True
    )
    assert not services.application_has_permission(
        actor, "annotation.view_application", owner_person_id=-1, assigned=False
    )


@pytest.fixture
def pending_setup():
    from django.contrib.auth.models import Group, Permission

    from modules.iam.models import RoleProfile

    role = RoleProfile.objects.create(group=Group.objects.create(name="pending-review-role"))
    permission = Permission.objects.get(
        content_type__app_label="integration", codename="confirm_writeback"
    )
    role.permissions.add(permission)
    return role, permission


@pytest.mark.django_db
def test_pending_role_permissions_are_readonly_but_other_edits_work(pending_setup):
    from ninja.errors import HttpError

    from modules.iam.use_cases.authorization import mutate, validate_change

    role, _ = pending_setup
    original = dict(
        kind="role",
        id=role.pk,
        name="renamed",
        reason="edit metadata",
        permission_codes=["integration.confirm_writeback", "annotation.view_project"],
    )
    validated = validate_change(original)
    mutate(validated)
    role.refresh_from_db()
    assert role.group.name == "renamed"
    for changes in [dict(id=None), dict(permission_codes=["annotation.view_project"])]:
        with pytest.raises(HttpError, match="待接入"):
            validate_change(original | changes)


@pytest.mark.django_db
def test_pending_scope_cannot_be_newly_granted_or_retargeted(pending_setup, settings):
    from ninja.errors import HttpError
    from tests.granular_helpers import create_ready_actor

    from modules.iam.models import AuthorizationBinding, PermissionScope
    from modules.iam.use_cases.authorization import mutate, validate_change

    role, permission = pending_setup
    _, person = create_ready_actor(settings, suffix="pending-binding")
    scope = dict(
        permission_code="integration.confirm_writeback",
        scope="all",
        department_ids=[],
        person_ids=[],
    )
    data = dict(
        kind="binding",
        role_id=role.pk,
        target_type="person",
        person_id=person.pk,
        reason="metadata only",
        scopes=[scope],
    )
    with pytest.raises(HttpError, match="待接入"):
        validate_change(data)
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="existing"
    )
    old = PermissionScope.objects.create(
        binding=binding, permission=permission, scope="all", is_active=False
    )
    mutate(validate_change(data | dict(id=binding.pk)))
    old.refresh_from_db()
    assert not old.is_active
    assert binding.scopes.count() == 1
    with pytest.raises(HttpError, match="待接入"):
        validate_change(data | dict(id=binding.pk, scopes=[]))
    with pytest.raises(HttpError, match="待接入"):
        validate_change(data | dict(id=binding.pk, person_id=person.pk + 10000))
