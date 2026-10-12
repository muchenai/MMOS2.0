"""同步操作独立注册，不能从历史组织/人事权限扩展。"""

from dataclasses import replace
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from modules.iam.permission_catalog import BUSINESS_CATALOG, INTEGRATED_SYNC_OPERATIONS
from modules.iam.use_cases import permission_conversion as conversion

SYNC_CODES = {
    "integration.view_sync",
    "integration.preview_sync",
    "integration.confirm_import",
    "integration.manage_mapping",
    "integration.confirm_writeback",
    "integration.retry_sync",
    "integration.view_approval_events",
    "iam.provision_directory_accounts",
}
PENDING_SYNC_CODES = SYNC_CODES - INTEGRATED_SYNC_OPERATIONS


@pytest.mark.django_db
def test_sync_operations_registered_but_not_falsely_integrated():
    assert BUSINESS_CATALOG.keys() >= SYNC_CODES
    for code in SYNC_CODES:
        definition = BUSINESS_CATALOG[code]
        assert definition.integration_status == (
            "integrated" if code in INTEGRATED_SYNC_OPERATIONS else "pending"
        )
        app, codename = code.split(".")
        assert (
            Permission.objects.filter(content_type__app_label=app, codename=codename).count() == 1
        )
    assert SYNC_CODES <= conversion.MANUAL_ONLY_OPERATIONS
    assert not conversion.converter_coverage()["missing_operations"]


@pytest.mark.parametrize(
    "legacy", ["hr.manage_people", "hr.manage_assignment", "organization.manage_structure"]
)
def test_old_operations_do_not_expand_into_sync(legacy):
    assert not SYNC_CODES.intersection(
        code for code, _ in conversion.mapped_operations(legacy, "all", "allow")
    )


@pytest.mark.django_db
@pytest.mark.parametrize("code", sorted(PENDING_SYNC_CODES))
def test_pending_operation_cannot_be_enabled_by_superuser(code):
    from granular_helpers import activate_granular_permissions
    from modules.iam import services
    from modules.iam.models import User

    activate_granular_permissions()
    actor = User.objects.create(username="sync-admin", is_superuser=True)
    with pytest.raises(PermissionDenied):
        services.require_sync_operation(actor, code)


@pytest.mark.django_db
def test_pending_manual_sync_does_not_block_existing_equivalent_conversion():
    from modules.iam import services
    from modules.iam.models import User

    admin = User.objects.create(username="manual-pending-reviewer", is_superuser=True)
    report = services.preview_permission_conversion(admin)
    assert set(report["pending_integrations"]) == PENDING_SYNC_CODES
    assert not report["blocked_reasons"]
    assert not SYNC_CODES.intersection(report["converter_coverage"]["implemented_operations"])
    result = services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="仅转换已接入的原有权限"
    )
    assert result["mode"] == "GRANULAR"
    for code in PENDING_SYNC_CODES:
        with pytest.raises(PermissionDenied):
            services.require_sync_operation(admin, code)
    for code in INTEGRATED_SYNC_OPERATIONS:
        services.require_sync_operation(admin, code)


@pytest.mark.django_db
@pytest.mark.parametrize("code", sorted(SYNC_CODES))
def test_future_integrated_gate_uses_exact_grant_deny_expiry_and_granular_only(
    code, settings, monkeypatch
):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.iam import services
    from modules.iam.models import BusinessPermissionCutover

    # pending 项仅模拟调用者接入；不能称真实同步已完成。
    monkeypatch.setitem(
        BUSINESS_CATALOG, code, replace(BUSINESS_CATALOG[code], integration_status="integrated")
    )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="sync-exact")
    app, codename = code.split(".")
    actor.user_permissions.add(
        Permission.objects.get(content_type__app_label=app, codename=codename)
    )
    with pytest.raises(PermissionDenied):
        services.require_sync_operation(actor, code)
    grant = grant_operation(person, code)
    services.require_sync_operation(actor, code)
    deny = grant_operation(person, code, effect="deny")
    with pytest.raises(PermissionDenied):
        services.require_sync_operation(actor, code)
    deny.delete()
    grant.valid_until = timezone.now() - timedelta(seconds=1)
    grant.save()
    with pytest.raises(PermissionDenied):
        services.require_sync_operation(actor, code)
    grant.valid_until = None
    grant.save()
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        services.require_sync_operation(actor, code)
