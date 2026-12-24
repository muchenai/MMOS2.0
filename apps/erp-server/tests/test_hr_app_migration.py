import httpx
import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import grant_operation
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig
from test_sync_queries import sync_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def migration_roster(request, settings):
    r = request.getfixturevalue("sync_roster")
    settings.FEISHU_HR_APP_ID = "cli_new_hr"
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    grant_operation(r.person, "integration.manage_mapping", "all")
    grant_operation(r.person, "hr.view_people", "all")
    grant_operation(r.person, "integration.view_sync", "all")
    grant_operation(r.person, "hr.edit_person", "all")
    FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.person,
        open_id="ou_old",
        user_id="user_stable",
        employee_no_snapshot=r.person.employee_no,
    )
    return r


def contact_client(r, *, mismatched=False):
    from modules.integration.feishu.apps import business_app
    from modules.integration.feishu.contact_client import FeishuContactClient

    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "hr-token"})
        assert request.url.params["user_id_type"] == "user_id"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {
                            "user_id": "user_stable",
                            "open_id": "ou_new_hr",
                            "union_id": "on_same",
                            "employee_no": "wrong" if mismatched else r.person.employee_no,
                        }
                    ]
                },
            },
        )

    return FeishuContactClient(httpx.MockTransport(respond), app=business_app("hr"))


def test_preview_is_read_only_and_apply_creates_only_separate_hr_mapping(migration_roster):
    from modules.integration import services

    r = migration_roster
    migrate = getattr(services, "prepare_hr_application", None)
    assert callable(migrate), "缺少可预览的人事应用迁移入口"
    result = migrate(r.actor, source_config_id=r.config.pk, client=contact_client(r))
    assert result["verified"] == 1
    assert FeishuSyncConfig.objects.count() == 1
    result = migrate(r.actor, source_config_id=r.config.pk, apply=True, client=contact_client(r))
    config = FeishuSyncConfig.objects.get(pk=result["config_id"])
    assert config.app_id == "cli_new_hr"
    assert config.read_enabled and not config.approval_enabled and not config.writeback_enabled
    assert config.authority_mode == "INITIALIZING"
    mapping = FeishuPersonMapping.objects.get(app_id="cli_new_hr")
    assert mapping.open_id == "ou_new_hr"
    assert mapping.person_id == r.person.pk
    assert FeishuPersonMapping.objects.get(app_id=r.config.app_id).open_id == "ou_old"
    migrate(r.actor, source_config_id=r.config.pk, apply=True, client=contact_client(r))
    assert FeishuSyncConfig.objects.count() == FeishuPersonMapping.objects.count() == 2


def test_wrong_employee_number_never_creates_mapping(migration_roster):
    from modules.integration import services

    r = migration_roster
    migrate = getattr(services, "prepare_hr_application", None)
    assert callable(migrate), "缺少可预览的人事应用迁移入口"
    with pytest.raises(ValueError, match="hr_app_identity_conflict"):
        migrate(
            r.actor,
            source_config_id=r.config.pk,
            apply=True,
            client=contact_client(r, mismatched=True),
        )
    assert FeishuSyncConfig.objects.count() == FeishuPersonMapping.objects.count() == 1


def test_conflicting_hr_app_login_identity_blocks_the_new_mapping(migration_roster):
    from modules.iam.models import FeishuIdentity, User
    from modules.integration import services

    r = migration_roster
    FeishuIdentity.objects.create(
        user=User.objects.create(username="hr-app-earlier-login"),
        app_id="cli_new_hr",
        tenant_key=r.tenant.tenant_key,
        open_id="ou_other_hr",
        employee_no=r.person.employee_no,
    )
    with pytest.raises(ValueError, match="hr_app_identity_conflict"):
        services.prepare_hr_application(
            r.actor, source_config_id=r.config.pk, apply=True, client=contact_client(r)
        )
    assert FeishuSyncConfig.objects.count() == FeishuPersonMapping.objects.count() == 1


def test_migration_does_not_bypass_permissions(request):
    from modules.integration import services

    roster = request.getfixturevalue("sync_roster")
    migrate = getattr(services, "prepare_hr_application", None)
    assert callable(migrate), "缺少可预览的人事应用迁移入口"
    with pytest.raises(PermissionDenied):
        migrate(roster.actor, source_config_id=roster.config.pk)


@pytest.mark.parametrize("code", ["hr.edit_person", "integration.view_sync"])
def test_migration_requires_existing_mapping_write_permission_intersection(migration_roster, code):
    from modules.iam.models import PermissionScope
    from modules.integration import services

    r = migration_roster
    PermissionScope.objects.filter(
        person=r.person, permission__codename=code.split(".")[1]
    ).delete()
    with pytest.raises(PermissionDenied):
        services.prepare_hr_application(
            r.actor, source_config_id=r.config.pk, apply=True, client=contact_client(r)
        )
    assert FeishuSyncConfig.objects.count() == 1
