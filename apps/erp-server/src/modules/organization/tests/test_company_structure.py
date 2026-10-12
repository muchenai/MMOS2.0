"""公司维护的真实服务、权限与 Session API 边界。"""

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.test import Client
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, User
from modules.organization import services
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
COMPANY_NAME = "重庆沐晨人工智能科技有限公司"


def test_company_operation_permissions_registered_by_migrations():
    expected = {"view_companies", "create_company", "edit_company", "set_company_status"}
    actual = set(
        Permission.objects.filter(
            content_type__app_label="organization", codename__in=expected
        ).values_list("codename", flat=True)
    )
    assert actual == expected


@pytest.fixture
def ctx(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    for code in ("view_companies", "create_company", "edit_company", "set_company_status"):
        grant_operation(person, "organization." + code)
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return actor, person, client


def create(ctx):
    from modules.organization.types import CompanyCommand

    return services.save_company(ctx[0], CompanyCommand(name=COMPANY_NAME, status="ACTIVE"))


def test_create_company_without_changing_departments_people_or_identity(ctx):
    before = (Organization.objects.count(), Person.objects.count(), FeishuIdentity.objects.count())
    company = create(ctx)
    assert company.organization_type == "COMPANY"
    assert company.company_id is None and company.parent_id is None
    assert company.version == 0
    assert company.organization_name == COMPANY_NAME
    assert before == (
        Organization.objects.count() - 1,
        Person.objects.count(),
        FeishuIdentity.objects.count(),
    )
    assert not Person.objects.exclude(company=None).exists()
    log = BusinessOperation.objects.get(action="company.created")
    assert log.actor_id == ctx[0].pk and log.object_id == company.pk


def test_second_company_rejected_even_when_first_inactive(ctx):
    company = create(ctx)
    company.status = "INACTIVE"
    company.save(update_fields=["status"])
    with pytest.raises(HttpError) as error:
        create(ctx)
    assert error.value.status_code == 409
    assert Organization.objects.filter(organization_type="COMPANY").count() == 1
    assert BusinessOperation.objects.filter(action="company.created").count() == 1


def test_company_update_preserves_code_and_checks_version(ctx):
    from modules.organization.types import CompanyCommand

    company = create(ctx)
    code = company.organization_code
    updated = services.save_company(
        ctx[0],
        CompanyCommand(name="沐晨（测试改名）", status="ACTIVE", expected_version=0),
        company.pk,
    )
    assert updated.version == 1 and updated.organization_code == code
    with pytest.raises(HttpError) as error:
        services.save_company(
            ctx[0],
            CompanyCommand(name=COMPANY_NAME, status="ACTIVE", expected_version=0),
            company.pk,
        )
    assert error.value.status_code == 409
    company.refresh_from_db()
    assert company.organization_name == "沐晨（测试改名）"


def test_company_noop_does_not_bump_version_or_audit(ctx):
    from modules.organization.types import CompanyCommand

    company = create(ctx)
    before = BusinessOperation.objects.count()
    services.save_company(
        ctx[0], CompanyCommand(name=COMPANY_NAME, status="ACTIVE", expected_version=0), company.pk
    )
    company.refresh_from_db()
    assert company.version == 0 and BusinessOperation.objects.count() == before


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "changed"},
        {"name": "changed", "expected_version": -1},
        {"name": "changed", "expected_version": True},
        {"name": "", "expected_version": 0},
        {"name": "changed", "expected_version": 0, "parent_id": 123},
    ],
)
def test_invalid_api_updates_are_atomic(ctx, payload):
    company = create(ctx)
    before = BusinessOperation.objects.count()
    response = ctx[2].patch(
        f"/api/v1/organization/companies/{company.pk}", payload, content_type="application/json"
    )
    assert response.status_code == 422, response.content
    company.refresh_from_db()
    assert company.organization_name == COMPANY_NAME and company.version == 0
    assert BusinessOperation.objects.count() == before


def test_company_api_list_create_and_partial_update(ctx):
    response = ctx[2].post(
        "/api/v1/organization/companies", {"name": COMPANY_NAME}, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["version"] == 0 and data["name"] == COMPANY_NAME
    listing = ctx[2].get("/api/v1/organization/companies")
    assert listing.status_code == 200 and listing.json() == [data]
    response = ctx[2].patch(
        f"/api/v1/organization/companies/{data['id']}",
        {"name": "测试企业", "expected_version": 0},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "ACTIVE" and response.json()["version"] == 1


def test_old_department_endpoint_cannot_edit_or_list_company(ctx):
    company = create(ctx)
    grant_operation(ctx[1], "organization.view_departments")
    grant_operation(ctx[1], "organization.edit_department")
    response = ctx[2].patch(
        f"/api/v1/organization/departments/{company.pk}",
        {"name": "绕过公司权限", "company_id": company.pk, "expected_version": 0},
        content_type="application/json",
    )
    assert response.status_code == 404, response.content
    response = ctx[2].get("/api/v1/organization/departments")
    assert company.pk not in {row["organization_id"] for row in response.json()}
    company.refresh_from_db()
    assert company.organization_name == COMPANY_NAME


def test_company_permissions_do_not_use_legacy_broad_grants(ctx):
    from modules.iam.models import BusinessPermissionCutover

    actor = User.objects.create(username="legacy-organization-owner")
    actor.user_permissions.add(Permission.objects.get(codename="manage_structure"))
    with pytest.raises(PermissionDenied):
        services.list_companies(actor)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        create(ctx)


def test_company_mixed_update_requires_separate_status_permission(ctx):
    from modules.iam.models import PermissionScope
    from modules.organization.types import CompanyCommand

    company = create(ctx)
    PermissionScope.objects.filter(
        person=ctx[1], permission__codename="set_company_status"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.save_company(
            ctx[0],
            CompanyCommand(name="不能部分保存", status="INACTIVE", expected_version=0),
            company.pk,
        )
    company.refresh_from_db()
    assert company.organization_name == COMPANY_NAME and company.version == 0


@pytest.mark.parametrize("dependency", ["department", "unmapped_department", "position", "person"])
def test_company_deactivation_rejects_active_dependencies(ctx, dependency):
    from modules.organization.types import CompanyCommand

    company = create(ctx)
    operator = User.objects.create(username="company-status-admin", is_superuser=True)
    # 清除 fixture 的在岗依赖，仅保留本场景的依赖；所有写入均在测试库。
    Person.objects.all().update(status="INACTIVE")
    from modules.hr.models import EmploymentAssignment

    EmploymentAssignment.objects.all().update(status="CLOSED")
    Organization.objects.filter(organization_type="DEPARTMENT").update(
        status="INACTIVE", company=company
    )
    Position.objects.all().update(status="INACTIVE", company=company)
    if dependency in {"department", "unmapped_department"}:
        Organization.objects.create(
            organization_code="active-dep",
            organization_name="启用部门",
            company=company if dependency == "department" else None,
        )
    elif dependency == "position":
        Position.objects.create(
            position_code="active-pos",
            position_name="启用职位",
            organization=company,
            company=company,
        )
    else:
        Person.objects.create(employee_no="active-employee", name="在岗人员", company=company)
    with pytest.raises(HttpError) as error:
        services.save_company(
            operator,
            CompanyCommand(name=COMPANY_NAME, status="INACTIVE", expected_version=0),
            company.pk,
        )
    assert error.value.status_code == 409
    company.refresh_from_db()
    assert company.status == "ACTIVE" and company.version == 0


def test_audit_failure_rolls_back_company(ctx, monkeypatch):
    from modules.audit import services as audit

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record_business_operation", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        create(ctx)
    assert not Organization.objects.filter(organization_type="COMPANY").exists()


def test_company_disable_and_reactivate_without_dependencies(settings):
    from modules.organization.types import CompanyCommand

    activate_granular_permissions()
    operator = User.objects.create(username="sole-admin", is_superuser=True)
    company = services.save_company(operator, CompanyCommand(name=COMPANY_NAME))
    services.save_company(operator, CompanyCommand(COMPANY_NAME, "INACTIVE", 0), company.pk)
    services.save_company(operator, CompanyCommand(COMPANY_NAME, "ACTIVE", 1), company.pk)
    company.refresh_from_db()
    assert (company.status, company.version) == ("ACTIVE", 2)
    assert BusinessOperation.objects.filter(action="company.updated").count() == 2


def test_company_disable_protects_permission_binding(settings):
    from django.contrib.auth.models import Group

    from modules.iam.models import AuthorizationBinding, RoleProfile
    from modules.organization.types import CompanyCommand

    activate_granular_permissions()
    operator = User.objects.create(username="binding-admin", is_superuser=True)
    company = services.save_company(operator, CompanyCommand(name=COMPANY_NAME))
    role = RoleProfile.objects.create(group=Group.objects.create(name="部门管理角色"))
    AuthorizationBinding.objects.create(
        role=role, target_type="department", department=company, reason="依赖保护测试"
    )
    with pytest.raises(HttpError) as error:
        services.save_company(operator, CompanyCommand(COMPANY_NAME, "INACTIVE", 0), company.pk)
    assert error.value.status_code == 409
    company.refresh_from_db()
    assert company.status == "ACTIVE"


def test_revoked_company_permission_denies_already_open_form(ctx):
    from modules.iam.models import PermissionScope

    company = create(ctx)
    PermissionScope.objects.filter(person=ctx[1], permission__codename="edit_company").delete()
    response = ctx[2].patch(
        f"/api/v1/organization/companies/{company.pk}",
        {"name": "撤权后修改", "expected_version": 0},
        content_type="application/json",
    )
    assert response.status_code == 403, response.content
    company.refresh_from_db()
    assert company.version == 0 and company.organization_name == COMPANY_NAME


def test_unauthenticated_company_api_returns_401():
    assert Client().get("/api/v1/organization/companies").status_code == 401
