"""Regression coverage for retiring legacy V1 project workflow branches and 10 permissions."""

from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation.use_cases.project_personnel import authorize_personnel_handoff
from modules.iam import services as iam_services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    PermissionScope,
    RoleProfile,
    User,
)
from modules.iam.permission_catalog import BUSINESS_CATALOG, PERMISSION_CATALOG, catalog_items

pytestmark = pytest.mark.django_db

RETIRED_CODENAMES = (
    "establish_project",
    "start_project_execution",
    "request_final_acceptance",
    "reopen_project_execution",
    "start_project_settlement",
    "close_project",
    "update_project_execution_plan",
    "confirm_acceptance",
    "return_customer_acceptance",
    "void_acceptance",
)
RETIRED_CODES = tuple("annotation." + code for code in RETIRED_CODENAMES)


def test_retired_v1_permissions_are_historical_deprecated_and_blocked_for_new_grants(settings):
    activate_granular_permissions()
    admin = User.objects.create(username="retire-v1-admin", is_superuser=True)
    _, person = create_ready_actor(settings, suffix="retire-v1-target")
    catalog_by_code = {item["code"]: item for item in catalog_items()}

    for code, codename in zip(RETIRED_CODES, RETIRED_CODENAMES, strict=True):
        assert code not in BUSINESS_CATALOG
        assert code in PERMISSION_CATALOG
        assert catalog_by_code[code]["deprecated"] is True
        assert catalog_by_code[code]["integration_status"] == "historical"
        # auth.Permission rows stay intact for historical audit integrity.
        assert Permission.objects.filter(
            content_type__app_label="annotation", codename=codename
        ).exists()
        # New authorization grants must be rejected as historical/read-only.
        with pytest.raises(HttpError) as exc:
            iam_services.authorization_preview(
                admin,
                {
                    "kind": "exception",
                    "person_id": person.pk,
                    "scopes": [{"permission_code": code, "scope": "all"}],
                    "reason": "attempt grant retired permission",
                },
            )
        assert exc.value.status_code == 422


def test_migration_0045_detaches_live_roles_and_non_legacy_scopes_while_keeping_history(settings):
    migration = import_module("modules.iam.migrations.0045_retire_v1_project_workflow_permissions")
    _, person = create_ready_actor(settings, suffix="mig-0045")

    retired_perms = list(
        Permission.objects.filter(
            content_type__app_label="annotation", codename__in=RETIRED_CODENAMES
        ).order_by("pk")
    )
    assert len(retired_perms) == len(RETIRED_CODENAMES)
    retired_perm_ids_before = [p.pk for p in retired_perms]

    keep_perm = Permission.objects.get(
        content_type__app_label="annotation", codename="pause_project_execution"
    )
    live_role = RoleProfile.objects.create(group=Group.objects.create(name="live-role-0045"))
    live_role.permissions.set([*retired_perms, keep_perm])
    live_binding = AuthorizationBinding.objects.create(
        role=live_role,
        target_type="person",
        person=person,
        is_legacy_source=False,
        reason="live binding",
    )
    for perm in (*retired_perms, keep_perm):
        PermissionScope.objects.create(
            binding=live_binding, permission=perm, scope="all", is_legacy_source=False
        )
    direct_retired_scope = PermissionScope.objects.create(
        person=person, permission=retired_perms[0], scope="self", is_legacy_source=False
    )
    direct_keep_scope = PermissionScope.objects.create(
        person=person, permission=keep_perm, scope="self", is_legacy_source=False
    )

    # Historical cutover sources (is_legacy_source=True) must be preserved.
    legacy_role = RoleProfile.objects.create(group=Group.objects.create(name="legacy-role-0045"))
    legacy_binding = AuthorizationBinding.objects.create(
        role=legacy_role,
        target_type="person",
        person=person,
        is_legacy_source=True,
        reason="historical source",
    )
    legacy_binding_scope = PermissionScope.objects.create(
        binding=legacy_binding,
        permission=retired_perms[0],
        scope="all",
        is_legacy_source=False,
    )
    legacy_direct_scope = PermissionScope.objects.create(
        person=person,
        permission=retired_perms[1],
        scope="self",
        is_legacy_source=True,
    )

    role_version_before = live_role.version
    rev_before = AuthorizationRevision.objects.get_or_create(pk=1)[0].version

    migration.retire_v1_workflow_permissions(apps, None)

    live_role.refresh_from_db()
    assert live_role.version == role_version_before + 1
    assert list(live_role.permissions.values_list("codename", flat=True)) == [
        "pause_project_execution"
    ]
    assert not PermissionScope.objects.filter(pk=direct_retired_scope.pk).exists()
    assert (
        PermissionScope.objects.filter(
            binding=live_binding, permission__codename__in=RETIRED_CODENAMES
        ).count()
        == 0
    )
    assert PermissionScope.objects.filter(binding=live_binding, permission=keep_perm).exists()
    assert PermissionScope.objects.filter(pk=direct_keep_scope.pk).exists()

    # Legacy snapshot scopes and auth.Permission rows/IDs are untouched.
    assert PermissionScope.objects.filter(pk=legacy_binding_scope.pk).exists()
    assert PermissionScope.objects.filter(pk=legacy_direct_scope.pk).exists()
    assert (
        list(
            Permission.objects.filter(
                content_type__app_label="annotation", codename__in=RETIRED_CODENAMES
            )
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        == retired_perm_ids_before
    )
    assert AuthorizationRevision.objects.get(pk=1).version == rev_before + 1

    # Idempotent when run a second time.
    rev_after_first = AuthorizationRevision.objects.get(pk=1).version
    migration.retire_v1_workflow_permissions(apps, None)
    assert AuthorizationRevision.objects.get(pk=1).version == rev_after_first


@pytest.mark.parametrize(
    "retired_code", ["annotation.close_project", "annotation.confirm_acceptance"]
)
def test_project_ended_handoff_no_longer_accepts_retired_v1_permissions(settings, retired_code):
    ctx = create_settlement_context(settings)
    activate_granular_permissions()
    grant_operation(ctx.person, retired_code, "self")
    with pytest.raises(PermissionDenied):
        authorize_personnel_handoff(ctx.actor, ctx.project.pk, "PROJECT_ENDED")
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    grant_operation(ctx.person, "annotation.approve_acceptance", "self")
    authorize_personnel_handoff(ctx.actor, ctx.project.pk, "PROJECT_ENDED")
