"""Runtime integration cannot release conversion before implemented mapping coverage."""

from dataclasses import replace

import pytest
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import create_ready_actor, grant_operation
from modules.audit.models import BusinessOperation
from modules.iam import services
from modules.iam.models import (
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    User,
)
from modules.iam.permission_catalog import BUSINESS_CATALOG, SYNC_OPERATIONS
from modules.iam.use_cases import permission_conversion as conversion

pytestmark = pytest.mark.django_db


def test_company_operations_require_manual_grants_not_legacy_expansion():
    company_codes = {
        "organization.view_companies",
        "organization.create_company",
        "organization.edit_company",
        "organization.set_company_status",
    }
    coverage = conversion.converter_coverage()
    assert set(coverage.get("manual_only_operations", [])) == company_codes | SYNC_OPERATIONS | {
        "annotation.view_project_output_configuration",
        "annotation.view_project_output",
        "annotation.sync_project_output",
        "annotation.review_project_output_backfill",
        "annotation.bypass_project_output_backfill",
    }
    assert not coverage["missing_operations"]
    assert not company_codes.intersection(coverage["implemented_operations"])
    assert not company_codes.intersection(
        code
        for code, scope in conversion.mapped_operations(
            "organization.manage_structure", "all", "allow"
        )
    )


def test_converting_old_structure_manager_does_not_grant_company_access(settings):
    from django.contrib.auth.models import Group, Permission

    actor, person = create_ready_actor(settings, suffix="old-structure-owner")
    old_group = Group.objects.create(name="历史组织维护")
    old_group.permissions.add(Permission.objects.get(codename="manage_structure"))
    actor.groups.add(old_group)
    admin = User.objects.create(username="company-conversion-reviewer", is_superuser=True)
    report = services.preview_permission_conversion(admin)
    assert not report["blocked_reasons"], report["blocked_reasons"]
    services.apply_permission_conversion(
        admin, preview_token=report["preview_token"], reason="测试旧组织权限转换"
    )
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "GRANULAR"
    assert services.business_has_permission(actor, "organization.view_departments")
    for code in conversion.MANUAL_ONLY_OPERATIONS:
        assert not services.business_has_permission(actor, code)
    assert not PermissionScope.objects.filter(
        person=person,
        permission__codename__in=[
            "view_companies",
            "create_company",
            "edit_company",
            "set_company_status",
        ],
    ).exists()


def test_all_runtime_operations_integrated_still_blocks_real_apply(monkeypatch, settings):
    monkeypatch.setattr(
        conversion,
        "IMPLEMENTED_CONVERSION_OPERATIONS",
        conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.close_project"},
    )
    for code, definition in list(BUSINESS_CATALOG.items()):
        monkeypatch.setitem(
            BUSINESS_CATALOG, code, replace(definition, integration_status="integrated")
        )
    actor = User.objects.create(username="coverage-admin", is_superuser=True)
    _, person = create_ready_actor(settings, suffix="converter-source")
    grant_operation(person, "annotation.view_project", "self")
    source = grant_operation(person, "annotation.change_project", "self")
    before = (
        PermissionScope.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    )
    report = services.preview_permission_conversion(actor)
    assert report["pending_integrations"] == []
    assert any(
        reason["reason"] == "converter_coverage_incomplete" for reason in report["blocked_reasons"]
    )
    assert len(report["converter_coverage"]["implemented_operations"]) == 85
    assert set(report["converter_coverage"]["implemented_operations"]) == set(
        BUSINESS_CATALOG
    ) - set(report["converter_coverage"]["manual_only_operations"]) - {"annotation.close_project"}
    assert report["converter_coverage"]["missing_operations"] == ["annotation.close_project"]
    with pytest.raises(HttpError) as refused:
        services.apply_permission_conversion(
            actor, preview_token=report["preview_token"], reason="must remain blocked"
        )
    assert refused.value.status_code == 409
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    source.refresh_from_db()
    assert source.is_legacy_source is False
    assert (
        PermissionScope.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    ) == before


def test_converter_version_and_coverage_are_fingerprint_inputs(monkeypatch):
    now = timezone.now()
    original = conversion.configuration_fingerprint(now)
    monkeypatch.setattr(conversion, "CONVERTER_COVERAGE_VERSION", "test-future-version")
    assert conversion.configuration_fingerprint(now) != original
    changed = conversion.configuration_fingerprint(now)
    monkeypatch.setattr(
        conversion,
        "IMPLEMENTED_CONVERSION_OPERATIONS",
        conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.close_project"},
    )
    assert conversion.configuration_fingerprint(now) != changed


@pytest.mark.parametrize("change", ["version", "coverage"])
def test_existing_preview_invalidates_on_converter_change(monkeypatch, change):
    actor = User.objects.create(username="coverage-admin", is_superuser=True)
    report = services.preview_permission_conversion(actor)
    if change == "version":
        monkeypatch.setattr(conversion, "CONVERTER_COVERAGE_VERSION", "future-version")
    else:
        monkeypatch.setattr(
            conversion,
            "IMPLEMENTED_CONVERSION_OPERATIONS",
            conversion.IMPLEMENTED_CONVERSION_OPERATIONS - {"annotation.close_project"},
        )
    with pytest.raises(HttpError) as stale:
        services.apply_permission_conversion(
            actor, preview_token=report["preview_token"], reason="stale converter"
        )
    assert stale.value.status_code == 409
    assert "已变化" in stale.value.message
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
