"""真实同步配置初始化：明确主体和公司，独立写能力不能随读取一起开启。"""

import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import activate_granular_permissions
from modules.audit.models import BusinessOperation
from modules.iam.models import User
from modules.integration import services
from modules.integration.models import FeishuSyncConfig, FeishuTenant
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def configured(settings):
    activate_granular_permissions()
    settings.FEISHU_CLIENT_ID = "cli-configured"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["confirmed-tenant"]
    company = Organization.objects.create(
        organization_code="SYNC-COMPANY", organization_name="确认公司", organization_type="COMPANY"
    )
    admin = User.objects.create(username="sync-admin", is_superuser=True, is_active=True)
    return admin, company


def initialize(configured):
    assert hasattr(services, "initialize_directory_config"), "缺少受控同步配置初始化服务"
    actor, company = configured
    return services.initialize_directory_config(actor, company_id=company.pk, enable_read=True)


def test_initialization_enables_only_read_and_replay_is_zero_write(configured):
    row = initialize(configured)
    assert row.app_id == "cli-configured"
    assert row.tenant.tenant_key == "confirmed-tenant"
    assert row.read_enabled is True
    assert row.authority_mode == "INITIALIZING"
    assert row.approval_enabled is False
    assert row.writeback_enabled is False
    assert BusinessOperation.objects.count() == 1
    stamp = row.updated_at
    repeated = initialize(configured)
    assert repeated.pk == row.pk
    assert repeated.updated_at == stamp
    assert FeishuSyncConfig.objects.count() == 1
    assert FeishuTenant.objects.count() == 1
    assert BusinessOperation.objects.count() == 1


def test_unprivileged_initialization_is_rejected(configured):
    actor, company = configured
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    assert hasattr(services, "initialize_directory_config")
    with pytest.raises(PermissionDenied):
        services.initialize_directory_config(actor, company_id=company.pk, enable_read=True)
    assert not FeishuSyncConfig.objects.exists()


@pytest.mark.parametrize("problem", ["tenants", "app", "inactive_company", "department"])
def test_unknown_or_invalid_scope_is_not_initialized(configured, settings, problem):
    actor, company = configured
    if problem == "tenants":
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["a", "b"]
    elif problem == "app":
        settings.FEISHU_CLIENT_ID = ""
    elif problem == "inactive_company":
        company.status = "INACTIVE"
        company.save(update_fields=["status"])
    else:
        company.organization_type = "DEPARTMENT"
        company.save(update_fields=["organization_type"])
    assert hasattr(services, "initialize_directory_config")
    from ninja.errors import HttpError

    with pytest.raises(HttpError):
        initialize(configured)
    assert not FeishuSyncConfig.objects.exists()


def test_audit_failure_rolls_back_tenant_and_configuration(configured, monkeypatch):
    def unavailable(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("modules.audit.services.record_business_operation", unavailable)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        initialize(configured)
    assert not FeishuSyncConfig.objects.exists()
    assert not FeishuTenant.objects.exists()
