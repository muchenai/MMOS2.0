import pytest

from granular_helpers import grant_operation
from modules.integration.models import ApprovalTargetMapping
from test_sync_queries import sync_roster  # noqa: F401

pytestmark = pytest.mark.django_db


def allow(r):
    for code in (
        "integration.view_sync",
        "integration.manage_mapping",
        "organization.view_departments",
        "organization.edit_department",
    ):
        grant_operation(r.person, code, "all")


def test_http_explicit_mapping_does_not_bind_matching_name_automatically(request):
    r = request.getfixturevalue("sync_roster")
    allow(r)
    url = f"/api/v1/integrations/feishu/configs/{r.config.pk}/approval-mappings/departments"
    payload = dict(
        config_version=r.config.version,
        external_value="飞书选项名称",
        target_id=r.other.pk,
        target_version=r.other.version,
        expected_version=None,
    )
    response = r.client.put(url, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    row = ApprovalTargetMapping.objects.get()
    assert row.department_id == r.other.pk
    assert row.external_value == "飞书选项名称"
    assert row.updated_by_id == r.actor.pk
    assert r.client.get(url).json()["total"] == 1
    response = r.client.put(url, payload, content_type="application/json")
    assert response.status_code == 409
    assert ApprovalTargetMapping.objects.count() == 1


def test_missing_mapping_permission_cannot_write(request):
    r = request.getfixturevalue("sync_roster")
    grant_operation(r.person, "integration.view_sync", "all")
    grant_operation(r.person, "organization.view_departments", "all")
    response = r.client.put(
        f"/api/v1/integrations/feishu/configs/{r.config.pk}/approval-mappings/departments",
        dict(
            config_version=r.config.version,
            external_value="部门",
            target_id=r.other.pk,
            target_version=r.other.version,
        ),
        content_type="application/json",
    )
    assert response.status_code == 403
    assert not ApprovalTargetMapping.objects.exists()


def test_out_of_scope_target_is_neither_visible_nor_bindable(request):
    r = request.getfixturevalue("sync_roster")
    for code in (
        "integration.view_sync",
        "integration.manage_mapping",
        "organization.view_departments",
        "organization.edit_department",
    ):
        grant_operation(r.person, code, "department")
    response = r.client.put(
        f"/api/v1/integrations/feishu/configs/{r.config.pk}/approval-mappings/departments",
        dict(
            config_version=r.config.version,
            external_value="隐藏部门",
            target_id=r.other.pk,
            target_version=r.other.version,
        ),
        content_type="application/json",
    )
    assert response.status_code == 404
    assert not ApprovalTargetMapping.objects.exists()


def test_hr_app_mapping_is_explicit_and_requires_execution_configuration_permission(
    request, settings
):
    from modules.integration.models import FeishuSyncConfig

    r = request.getfixturevalue("sync_roster")
    allow(r)
    settings.FEISHU_HR_APP_ID = "hr-mapping-app"
    config = FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        company=r.config.company,
        tenant=r.config.tenant,
        read_enabled=True,
    )
    url = f"/api/v1/integrations/feishu/configs/{config.pk}/approval-mappings/departments"
    payload = dict(
        config_version=config.version,
        external_value="HR部门选项",
        target_id=r.other.pk,
        target_version=r.other.version,
        expected_version=None,
    )
    assert r.client.put(url, payload, content_type="application/json").status_code == 403
    grant_operation(r.person, "integration.configure_hr_approvals", "all")
    saved = r.client.put(url, payload, content_type="application/json")
    assert saved.status_code == 200, saved.content
    assert r.client.get(url).json()["total"] == 1
    # Adding the HR mapping must not expose this config to directory imports.
    from modules.integration.use_cases.sync_access import current_configs

    assert not current_configs().filter(pk=config.pk).exists()
