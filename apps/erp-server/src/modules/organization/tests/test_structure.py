import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.organization.models import Organization
from modules.organization.services import (
    bind_feishu_department,
    list_organizations,
    list_positions,
    save_organization,
    save_position,
)


@pytest.fixture
def admin(db):
    return get_user_model().objects.create_superuser(username="structure-admin", password="test")


@pytest.mark.django_db
def test_create_department_tree_and_position_generates_codes(admin):
    root = save_organization(admin, {"organization_name": "总部"})
    child = save_organization(admin, {"organization_name": "研发", "parent_id": root.pk})
    position = save_position(admin, {"position_name": "工程师", "organization_id": child.pk})

    assert root.organization_code.startswith("ORG-")
    assert child.organization_code != root.organization_code
    assert child.parent_id == root.pk
    assert position.position_code.startswith("POS-")
    assert [row.pk for row in list_organizations(admin)] == [root.pk, child.pk]
    assert [row.pk for row in list_positions(admin, child.pk)] == [position.pk]


@pytest.mark.django_db
def test_cannot_move_department_under_descendant(admin):
    root = save_organization(admin, {"organization_name": "总部"})
    child = save_organization(admin, {"organization_name": "研发", "parent_id": root.pk})

    with pytest.raises(HttpError) as error:
        save_organization(
            admin, {"organization_name": "总部", "parent_id": child.pk}, organization_id=root.pk
        )
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_cannot_deactivate_department_with_active_child_or_people(admin):
    root = save_organization(admin, {"organization_name": "总部"})
    child = save_organization(admin, {"organization_name": "研发", "parent_id": root.pk})
    with pytest.raises(HttpError) as error:
        save_organization(admin, {"organization_name": "总部", "status": "INACTIVE"}, root.pk)
    assert error.value.status_code == 409

    Person.objects.create(employee_no="E-901", name="员工", organization=child)
    with pytest.raises(HttpError) as error:
        save_organization(admin, {"organization_name": "研发", "status": "INACTIVE"}, child.pk)
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_cannot_deactivate_position_assigned_to_person(admin):
    department = save_organization(admin, {"organization_name": "研发"})
    position = save_position(admin, {"position_name": "工程师", "organization_id": department.pk})
    Person.objects.create(
        employee_no="E-902", name="员工", organization=department, position=position
    )

    with pytest.raises(HttpError) as error:
        save_position(
            admin,
            {"position_name": "工程师", "organization_id": department.pk, "status": "INACTIVE"},
            position.pk,
        )
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_inactive_department_cannot_receive_position(admin):
    department = Organization.objects.create(
        organization_code="OLD", organization_name="旧部门", status="INACTIVE"
    )
    with pytest.raises(HttpError) as error:
        save_position(admin, {"position_name": "工程师", "organization_id": department.pk})
    assert error.value.status_code == 409


@pytest.mark.django_db
def test_non_admin_cannot_manage_structure(db):
    actor = get_user_model().objects.create_user(username="ordinary", password="test")
    with pytest.raises(PermissionDenied):
        save_organization(actor, {"organization_name": "研发"})
    with pytest.raises(PermissionDenied):
        list_organizations(actor)


@pytest.mark.django_db
def test_feishu_department_mapping_is_stable_per_tenant(admin):
    first = save_organization(admin, {"organization_name": "研发"})
    second = save_organization(admin, {"organization_name": "产品"})
    mapping = bind_feishu_department("dept-1", first, "tenant-a")
    assert bind_feishu_department("dept-1", first, "tenant-a").pk == mapping.pk
    with pytest.raises(HttpError) as error:
        bind_feishu_department("dept-1", second, "tenant-a")
    assert error.value.status_code == 409
    assert bind_feishu_department("dept-1", second, "tenant-b").organization_id == second.pk
