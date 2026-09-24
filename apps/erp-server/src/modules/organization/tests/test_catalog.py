from importlib import import_module
from types import SimpleNamespace

import pytest
from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import Client

from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, User
from modules.iam.services import provision_access
from modules.organization import services
from modules.organization.models import Organization, Position


@pytest.fixture
def admin(db):
    return User.objects.create_user(username="org-admin", is_superuser=True)


@pytest.fixture
def company(db):
    return Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )


def _api_actor(settings, employee_no: str, *, administrator: bool) -> Client:
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "org-test-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["org-test-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    grant = provision_access(
        tenant_key="org-test-tenant",
        employee_no=employee_no,
        display_name=employee_no,
        administrator=administrator,
    )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="org-test-app",
        tenant_key="org-test-tenant",
        open_id=f"open-{employee_no}",
        employee_no=employee_no,
    )
    test_client = Client()
    test_client.force_login(grant.user)
    session = test_client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return test_client


@pytest.fixture
def api_admin(settings, db):
    return _api_actor(settings, "ORG-ADMIN", administrator=True)


@pytest.fixture
def api_outsider(settings, db):
    return _api_actor(settings, "ORG-OUT", administrator=False)


@pytest.mark.django_db
def test_unprivileged_user_cannot_read_or_change_organization(company):
    actor = User.objects.create_user(username="ordinary")

    with pytest.raises(PermissionDenied):
        services.list_departments(actor)
    with pytest.raises(PermissionDenied):
        services.save_department(
            actor,
            {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
        )
    with pytest.raises(PermissionDenied):
        services.list_positions(actor)

    assert Organization.objects.count() == 1


@pytest.mark.django_db
def test_department_parent_cycle_is_rejected(admin, company):
    parent = services.save_department(
        admin,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )
    child = services.save_department(
        admin,
        {"organization_code": "HR-1", "organization_name": "招聘组", "parent_id": parent.pk},
    )

    with pytest.raises(ValueError, match="organization_cycle"):
        services.save_department(admin, {"parent_id": child.pk}, parent.pk)

    parent.refresh_from_db()
    assert parent.parent_id == company.pk
    assert len(services.list_departments(admin)) == 3


@pytest.mark.django_db
def test_company_position_is_reusable_across_departments(admin, company):
    first = services.save_department(
        admin,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )
    second = services.save_department(
        admin,
        {"organization_code": "IT", "organization_name": "技术处", "parent_id": company.pk},
    )
    position = services.save_position(
        admin,
        {"position_code": "ANALYST", "position_name": "分析师", "company_id": company.pk},
    )

    assert position.organization_id == company.pk
    assert Position.objects.count() == 1
    assert {first.pk, second.pk} == {
        row["id"] for row in services.list_departments(admin) if row["parent_id"] == company.pk
    }
    assert services.list_positions(admin)[0]["position_code"] == "ANALYST"


@pytest.mark.django_db
def test_cannot_deactivate_department_with_active_child(admin, company):
    parent = services.save_department(
        admin,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )
    services.save_department(
        admin,
        {"organization_code": "HR-1", "organization_name": "招聘组", "parent_id": parent.pk},
    )

    with pytest.raises(ValueError, match="active_children"):
        services.save_department(admin, {"status": "INACTIVE"}, parent.pk)

    parent.refresh_from_db()
    assert parent.status == "ACTIVE"


@pytest.mark.django_db
def test_department_rejects_duplicate_code_and_active_people(admin, company):
    department = services.save_department(
        admin,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )
    with pytest.raises(ValueError, match="organization_code_duplicate"):
        services.save_department(
            admin,
            {"organization_code": "HR", "organization_name": "另一个部门", "parent_id": company.pk},
        )
    Person.objects.create(employee_no="E-1", name="张三", organization=department)
    with pytest.raises(ValueError, match="active_people"):
        services.save_department(admin, {"status": "INACTIVE"}, department.pk)


@pytest.mark.django_db
def test_position_rejects_duplicate_name_inside_company(admin, company):
    services.save_position(
        admin,
        {"position_code": "P-1", "position_name": "分析师", "company_id": company.pk},
    )
    with pytest.raises(ValueError, match="position_name_duplicate"):
        services.save_position(
            admin,
            {"position_code": "P-2", "position_name": "分析师", "company_id": company.pk},
        )


@pytest.mark.django_db
def test_organization_mutations_leave_business_audit(admin, company):
    department = services.save_department(
        admin,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )
    services.save_department(admin, {"organization_name": "人力资源部"}, department.pk)
    position = services.save_position(
        admin,
        {"position_code": "P-1", "position_name": "招聘专员", "company_id": company.pk},
    )

    assert list(
        BusinessOperation.objects.filter(actor=admin)
        .order_by("pk")
        .values_list("action", "object_id")
    ) == [
        ("organization.created", department.pk),
        ("organization.updated", department.pk),
        ("position.created", position.pk),
    ]


@pytest.mark.django_db
def test_explicit_organization_permission_allows_hr_user(company):
    actor = User.objects.create_user(username="hr-operator")
    actor.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="organization", codename="manage_organization"
        )
    )

    created = services.save_department(
        actor,
        {"organization_code": "HR", "organization_name": "人事处", "parent_id": company.pk},
    )

    assert created.parent_id == company.pk


@pytest.mark.django_db
def test_department_api_creates_and_lists_department(api_admin, company):
    created = api_admin.post(
        "/api/v1/organization/departments",
        data={
            "organization_code": "HR",
            "organization_name": "人事处",
            "parent_id": company.pk,
        },
        content_type="application/json",
    )
    listed = api_admin.get("/api/v1/organization/departments")

    assert created.status_code == 200
    assert created.json()["organization_code"] == "HR"
    assert listed.status_code == 200
    assert any(item["organization_code"] == "HR" for item in listed.json())


@pytest.mark.django_db
def test_department_api_denies_unprivileged_user(api_outsider, company):
    response = api_outsider.get("/api/v1/organization/departments")

    assert response.status_code == 403


@pytest.mark.django_db
def test_position_api_creates_company_position(api_admin, company):
    response = api_admin.post(
        "/api/v1/organization/positions",
        data={"position_code": "P-1", "position_name": "分析师", "company_id": company.pk},
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["company_id"] == company.pk


@pytest.mark.django_db
def test_assignment_summary_only_exposes_current_minimal_fields(api_admin, company):
    department = Organization.objects.create(
        organization_code="HR", organization_name="人事处", parent=company
    )
    position = Position.objects.create(
        position_code="P-1", position_name="专员", organization=company
    )
    person = Person.objects.create(
        employee_no="E-1", name="张三", organization=department, position=position
    )
    Person.objects.create(
        employee_no="E-2", name="离职者", organization=department, status="INACTIVE"
    )

    response = api_admin.get(f"/api/v1/organization/assignments?department_id={department.pk}")

    assert response.status_code == 200
    assert response.json() == {
        "total": 1,
        "items": [
            {
                "person_id": person.pk,
                "employee_no": "E-1",
                "name": "张三",
                "department_id": department.pk,
                "department_name": "人事处",
                "position_name": "专员",
            }
        ],
    }


@pytest.mark.django_db
def test_assignment_summary_requires_organization_permission(api_outsider):
    assert api_outsider.get("/api/v1/organization/assignments").status_code == 403


@pytest.mark.django_db
def test_position_migration_keeps_id_and_original_department(company):
    department = Organization.objects.create(
        organization_code="OLD", organization_name="旧部门", parent=company
    )
    position = Position.objects.create(
        position_code="OLD-P", position_name="旧职位", organization=department
    )
    migration = import_module(
        "modules.organization.migrations.0002_company_positions_and_permission"
    )
    editor = SimpleNamespace(connection=connection)

    migration.promote_positions_to_company(apps, editor)
    position.refresh_from_db()
    assert (position.pk, position.organization_id, position.legacy_organization_id) == (
        position.pk,
        company.pk,
        department.pk,
    )

    migration.restore_position_organization(apps, editor)
    position.refresh_from_db()
    assert position.organization_id == department.pk
