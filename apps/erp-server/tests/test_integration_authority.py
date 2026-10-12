"""集成主体逐次核验，不授予交互登录或通用业务写权限。"""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions
from modules.iam import models, services
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


def test_public_guard_requires_explicit_scoped_authority():
    guard = getattr(services, "require_integration_operation", None)
    assert callable(guard), "IAM 必须提供受限集成授权公开服务"
    with pytest.raises(PermissionDenied):
        guard(
            principal_user_id=123,
            app_id="app",
            tenant_key="tenant",
            company_id=123,
            operation="RESIGNATION",
            expected_version=1,
        )


@pytest.fixture
def authority(settings):
    activate_granular_permissions()
    settings.FEISHU_CLIENT_ID = "authority-tests"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["authority-tenant"]
    model = getattr(models, "IntegrationAuthorityGrant", None)
    assert model is not None, "缺少结构化受限集成授权模型"
    user = models.User(username="integration-principal", is_integration_principal=True)
    user.set_unusable_password()
    user.save()
    company = Organization.objects.create(
        organization_code="authority-company",
        organization_name="测试公司",
        organization_type="COMPANY",
    )
    grant = model.objects.create(
        principal=user,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key="authority-tenant",
        company=company,
        operation="RESIGNATION",
        valid_until=timezone.now() + timedelta(days=1),
    )
    return user, company, grant


def require(authority, **overrides):
    user, company, grant = authority
    arguments = dict(
        principal_user_id=user.pk,
        app_id=grant.app_id,
        tenant_key=grant.tenant_key,
        company_id=company.pk,
        operation=grant.operation,
        expected_version=grant.version,
    )
    arguments.update(overrides)
    return services.require_integration_operation(**arguments)


def test_valid_authority_and_revocation_are_checked_on_every_call(authority):
    user, _, grant = authority
    assert require(authority).pk == user.pk
    grant.is_active = False
    grant.save()
    with pytest.raises(PermissionDenied):
        require(authority)


@pytest.mark.parametrize(
    "overrides",
    [
        {"app_id": "other"},
        {"tenant_key": "other"},
        {"company_id": 999999},
        {"operation": "PROBATION_CONVERSION"},
        {"operation": "UNKNOWN"},
        {"expected_version": 0},
        {"expected_version": True},
        {"principal_user_id": None},
    ],
)
def test_mismatched_or_malformed_context_rejected(authority, overrides):
    with pytest.raises(PermissionDenied):
        require(authority, **overrides)


@pytest.mark.parametrize(
    "change", ["expired", "user_disabled", "company_disabled", "legacy", "config_changed"]
)
def test_runtime_state_is_not_a_cached_credential(authority, settings, change):
    user, company, grant = authority
    require(authority)
    if change == "expired":
        grant.valid_until = timezone.now() - timedelta(seconds=1)
        grant.save()
    elif change == "user_disabled":
        models.User.objects.filter(pk=user.pk).update(is_active=False)
    elif change == "company_disabled":
        Organization.objects.filter(pk=company.pk).update(status="INACTIVE")
    elif change == "legacy":
        models.BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    else:
        settings.FEISHU_CLIENT_ID = "changed-app"
    with pytest.raises(PermissionDenied):
        require(authority)


@pytest.mark.parametrize("change", ["grant", "identity", "group", "permission", "person_link"])
def test_human_authorization_contamination_denied(authority, change):
    from django.contrib.auth.models import Group, Permission

    from modules.hr.models import Person

    user, _, grant = authority
    if change == "grant":
        models.LoginGrant.objects.create(
            user=user, tenant_key=grant.tenant_key, employee_no="SYS", display_name="系统"
        )
    elif change == "identity":
        models.FeishuIdentity.objects.create(
            user=user,
            app_id=grant.app_id,
            tenant_key=grant.tenant_key,
            open_id="sys",
            employee_no="SYS",
        )
    elif change == "group":
        user.groups.add(Group.objects.create(name="不应拥有人员角色"))
    elif change == "permission":
        user.user_permissions.add(Permission.objects.first())
    else:
        person = Person.objects.create(employee_no="SYS", name="测试人员")
        models.UserPersonLink.objects.create(user=user, person=person, created_by=user)
    with pytest.raises(PermissionDenied):
        require(authority)


@pytest.mark.parametrize(
    "updates", [{"is_superuser": True}, {"is_staff": True}, {"password": "pbkdf2_sha256$fake"}]
)
def test_database_prohibits_interactive_or_privileged_principal(authority, updates):
    user, _, _ = authority
    with pytest.raises(IntegrityError), transaction.atomic():
        models.User.objects.filter(pk=user.pk).update(**updates)


@pytest.mark.parametrize(
    "updates", [{"app_id": ""}, {"tenant_key": " "}, {"operation": "UNKNOWN"}, {"version": 0}]
)
def test_database_rejects_invalid_authority(authority, updates):
    _, _, grant = authority
    with pytest.raises(IntegrityError), transaction.atomic():
        models.IntegrationAuthorityGrant.objects.filter(pk=grant.pk).update(**updates)


def test_duplicate_authority_denied(authority):
    user, company, grant = authority
    with pytest.raises(IntegrityError), transaction.atomic():
        models.IntegrationAuthorityGrant.objects.create(
            principal=user,
            company=company,
            app_id=grant.app_id,
            tenant_key=grant.tenant_key,
            operation=grant.operation,
            valid_until=grant.valid_until,
        )


def test_changed_version_rejects_queued_context(authority):
    _, _, grant = authority
    old_version = grant.version
    grant.version += 1
    grant.save()
    with pytest.raises(PermissionDenied):
        require(authority, expected_version=old_version)


def test_principal_never_becomes_interactive_even_if_identity_is_misconfigured(
    authority, client, settings
):
    from modules.integration.feishu.oauth_client import FeishuProfile

    user, _, grant = authority
    settings.FEISHU_SSO_ENABLED = True
    models.LoginGrant.objects.create(
        user=user, tenant_key=grant.tenant_key, employee_no="SYS", display_name="系统"
    )
    identity = models.FeishuIdentity.objects.create(
        user=user,
        app_id=grant.app_id,
        tenant_key=grant.tenant_key,
        open_id="sys",
        employee_no="SYS",
    )
    with pytest.raises(services.LoginRejected):
        services.resolve_identity(FeishuProfile(grant.tenant_key, "sys", "SYS", "", ""))
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    assert not client.get("/api/v1/iam/session").json()["authenticated"]
    assert "_auth_user_id" not in client.session


def test_identity_linking_does_not_convert_system_principal(authority, settings):
    from granular_helpers import create_ready_actor

    user, _, grant = authority
    admin, _ = create_ready_actor(settings, suffix="authority-admin")
    admin.is_superuser = True
    admin.save()
    from modules.hr.models import Person

    person = Person.objects.create(employee_no="SYS", name="测试人员")
    models.LoginGrant.objects.create(
        user=user, tenant_key="test-tenant", employee_no="SYS", display_name="系统"
    )
    models.FeishuIdentity.objects.create(
        user=user,
        app_id=settings.FEISHU_CLIENT_ID,
        tenant_key="test-tenant",
        open_id="sys",
        employee_no="SYS",
    )
    from ninja.errors import HttpError

    with pytest.raises(HttpError):
        services.link_person(admin, user_id=user.pk, person_id=person.pk)
    assert not models.UserPersonLink.objects.filter(user=user).exists()


def test_principal_cannot_bypass_guard_by_using_human_business_services(authority, settings):
    from granular_helpers import create_ready_actor, grant_operation

    user, _, grant = authority
    human, person = create_ready_actor(settings, suffix="mixed-human")
    models.UserPersonLink.objects.filter(user=human).update(user=user)
    models.LoginGrant.objects.filter(user=human).update(user=user)
    models.FeishuIdentity.objects.filter(user=human).update(user=user)
    grant_operation(person, "annotation.view_project")
    grant_operation(person, "hr.view_people")
    assert not services.business_has_permission(user, "annotation.view_project")
    assert not services.business_has_permission(user, "hr.view_people", owner_person_id=person.pk)
    assert not services.project_has_permission(user, "annotation.view_project")


@pytest.mark.parametrize("change", ["grant", "principal_flag"])
def test_authority_changes_invalidate_permission_preview_fingerprint(authority, change):
    from modules.iam.use_cases.permission_conversion import configuration_fingerprint

    user, _, grant = authority
    now = timezone.now()
    before = configuration_fingerprint(now)
    if change == "grant":
        models.IntegrationAuthorityGrant.objects.filter(pk=grant.pk).update(is_active=False)
    else:
        models.User.objects.filter(pk=user.pk).update(is_integration_principal=False)
    assert configuration_fingerprint(now) != before


def test_directory_account_provisioning_cannot_convert_system_principal(authority, settings):
    from modules.hr.models import Person

    user, _, grant = authority
    Person.objects.create(employee_no="SYS", name="测试人员")
    models.LoginGrant.objects.create(
        user=user, tenant_key=grant.tenant_key, employee_no="SYS", display_name="系统"
    )
    admin = models.User.objects.create(username="directory-principal-admin", is_superuser=True)
    with pytest.raises(HttpError) as retired:
        services.sync_directory_accounts(
            admin,
            app_id=grant.app_id,
            tenant_key=grant.tenant_key,
            records=[dict(employee_no="SYS", open_id="sys", name="测试人员", status="ACTIVE")],
        )
    assert retired.value.status_code == 503
    assert not models.FeishuIdentity.objects.filter(user=user).exists()
    assert not models.UserPersonLink.objects.filter(user=user).exists()
