"""同步中心配置投影不泄露凭证；读取权限不能当作执行权限。"""

import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import grant_operation
from modules.iam.models import PermissionScope
from modules.integration import services
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db


def test_configuration_list_exposes_safe_flags_not_credentials(request):
    r = request.getfixturevalue("query_roster")
    grant_operation(r.person, "integration.view_sync", "all")
    result = services.directory_configs(r.actor)
    assert result[0]["id"] == r.config.pk
    assert result[0]["company_name"] == r.company.organization_name
    assert result[0]["version"] == r.config.version
    assert result[0]["can_request_preview"] is False
    assert result[0]["can_confirm_import"] is False
    assert result[0]["can_provision_accounts"] is False
    assert "secret" not in str(result).lower() and "token" not in str(result).lower()


def test_configuration_read_requires_sync_permission(request):
    r = request.getfixturevalue("query_roster")
    PermissionScope.objects.filter(person=r.person, permission__codename="view_sync").delete()
    with pytest.raises(PermissionDenied):
        services.directory_configs(r.actor)


def test_configuration_http_contract_is_scoped(request):
    r = request.getfixturevalue("query_roster")
    grant_operation(r.person, "integration.view_sync", "all")
    response = r.client.get("/api/v1/integrations/feishu/configs")
    assert response.status_code == 200, response.content
    assert response.json()[0]["id"] == r.config.pk
