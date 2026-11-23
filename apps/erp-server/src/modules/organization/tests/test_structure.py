import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from ninja.errors import HttpError
from tests.company_commands import department as save_department
from tests.company_commands import position as save_position
from tests.granular_helpers import activate_granular_permissions

from modules.hr.models import Person
from modules.organization.models import FeishuDepartmentMapping, Organization
from modules.organization.services import (
    bind_feishu_department,
    list_organizations,
    list_positions,
    save_company,
)
from modules.organization.types import CompanyCommand


@pytest.fixture
def admin(db):
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="structure-admin", password="test")
    save_company(actor, CompanyCommand("重庆沐晨人工智能科技有限公司"))
    return actor


@pytest.mark.django_db
def test_create_department_tree_and_position_generates_codes(admin):
    root = save_department(
        admin,
        {
            "organization_name": "总部",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    child = save_department(admin, {"organization_name": "研发", "parent_id": root.pk})
    position = save_position(admin, {"position_name": "工程师"})

    assert root.organization_code.startswith("ORG-")
    assert child.organization_code != root.organization_code
    assert child.parent_id == root.pk
    assert position.position_code.startswith("POS-")
    assert [row.pk for row in list_organizations(admin)] == [root.pk, child.pk]
    assert [row.pk for row in list_positions(admin)] == [position.pk]


@pytest.mark.django_db
def test_cannot_move_department_under_descendant(admin):
    root = save_department(
        admin,
        {
            "organization_name": "总部",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    child = save_department(admin, {"organization_name": "研发", "parent_id": root.pk})

    with pytest.raises(HttpError) as error:
        save_department(
            admin, {"organization_name": "总部", "parent_id": child.pk}, organization_id=root.pk
        )
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_deactivation_preserves_active_children_and_people(admin):
    root = save_department(
        admin,
        {
            "organization_name": "总部",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    child = save_department(admin, {"organization_name": "研发", "parent_id": root.pk})
    stopped = save_department(admin, {"organization_name": "总部", "status": "INACTIVE"}, root.pk)
    assert stopped.status == "INACTIVE"
    child.refresh_from_db()
    assert child.status == "ACTIVE" and child.parent_id == root.pk
    person = Person.objects.create(employee_no="E-901", name="员工", organization=child)
    before = Person.objects.filter(pk=person.pk).values().get()
    stopped_child = save_department(
        admin, {"organization_name": "研发", "status": "INACTIVE"}, child.pk
    )
    assert stopped_child.status == "INACTIVE"
    assert Person.objects.filter(pk=person.pk).values().get() == before


@pytest.mark.django_db
def test_stopped_parent_cannot_reactivate_stopped_child(admin):
    root = save_department(
        admin,
        {
            "organization_name": "总部",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    child = save_department(admin, {"organization_name": "研发", "parent_id": root.pk})
    save_department(admin, {"organization_name": "总部", "status": "INACTIVE"}, root.pk)
    save_department(admin, {"organization_name": "研发", "status": "INACTIVE"}, child.pk)

    with pytest.raises(HttpError) as error:
        save_department(admin, {"organization_name": "研发", "status": "ACTIVE"}, child.pk)

    assert error.value.status_code == 409
    child.refresh_from_db()
    assert child.status == "INACTIVE"


@pytest.mark.django_db
def test_position_deactivation_preserves_assigned_person(admin):
    department = save_department(
        admin,
        {
            "organization_name": "研发",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    position = save_position(admin, {"position_name": "工程师"})
    Person.objects.create(
        employee_no="E-902", name="员工", organization=department, position=position
    )

    before = list(Person.objects.order_by("pk").values())
    stopped = save_position(admin, {"position_name": "工程师", "status": "INACTIVE"}, position.pk)
    assert stopped.status == "INACTIVE"
    assert list(Person.objects.order_by("pk").values()) == before


@pytest.mark.django_db
def test_inactive_company_cannot_receive_position(admin):
    Organization.objects.create(
        organization_code="OLD", organization_name="旧部门", status="INACTIVE"
    )
    Organization.objects.filter(organization_type="COMPANY").update(status="INACTIVE")
    with pytest.raises(HttpError) as error:
        save_position(admin, {"position_name": "工程师"})
    assert error.value.status_code == 422


@pytest.mark.django_db
def test_non_admin_cannot_manage_structure(admin):
    actor = get_user_model().objects.create_user(username="ordinary", password="test")
    with pytest.raises(PermissionDenied):
        save_department(
            actor,
            {
                "organization_name": "研发",
                "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
            },
        )
    with pytest.raises(PermissionDenied):
        list_organizations(actor)


@pytest.mark.django_db
def test_feishu_department_mapping_is_stable_per_tenant(admin):
    first = save_department(
        admin,
        {
            "organization_name": "研发",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    second = save_department(
        admin,
        {
            "organization_name": "产品",
            "parent_id": Organization.objects.get(organization_type="COMPANY").pk,
        },
    )
    # 旧 NULL-app 映射保留原唯一性；新服务不能凭旧组织超级管理员身份写映射。
    mapping = FeishuDepartmentMapping.objects.create(
        external_id="dept-1",
        organization=first,
        tenant_key="tenant-a",
    )
    assert FeishuDepartmentMapping.objects.get(pk=mapping.pk).organization_id == first.pk
    with pytest.raises(IntegrityError), transaction.atomic():
        FeishuDepartmentMapping.objects.create(
            external_id="dept-1",
            organization=second,
            tenant_key="tenant-a",
        )
    assert (
        FeishuDepartmentMapping.objects.create(
            external_id="dept-1",
            organization=second,
            tenant_key="tenant-b",
        ).organization_id
        == second.pk
    )
    with pytest.raises(PermissionDenied):
        bind_feishu_department(
            admin,
            app_id="test-app",
            tenant_key="tenant-a",
            company_id=first.company_id,
            external_id="dept-2",
            organization_id=first.pk,
            target_version=first.version,
        )
