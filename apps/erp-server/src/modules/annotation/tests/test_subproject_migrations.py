import pytest
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction

from modules.annotation.models import Customer, Project, ProjectInitiationRequest
from modules.hr.models import Person
from modules.iam.permission_catalog import BUSINESS_CATALOG
from modules.iam.use_cases.permission_conversion import converter_coverage, mapped_operations


@pytest.mark.django_db
def test_subproject_creation_is_manual_only_and_catalogue_is_integrated():
    definition = BUSINESS_CATALOG["annotation.create_subproject"]
    assert definition.integration_status == "integrated"
    assert definition.supported_scopes == ("self", "all")
    coverage = converter_coverage()
    assert "annotation.create_subproject" in coverage["manual_only_operations"]
    assert "annotation.create_subproject" not in coverage["implemented_operations"]
    assert not coverage["missing_operations"]
    for source in (
        "annotation.view_project",
        "annotation.change_project",
        "annotation.manage_all_projects",
    ):
        assert "annotation.create_subproject" not in {
            code for code, scope in mapped_operations(source, "all", "allow")
        }
    permission = Permission.objects.get(
        content_type__app_label="annotation", codename="create_subproject"
    )
    assert not permission.user_set.exists()
    assert not permission.group_set.exists()


@pytest.mark.django_db
def test_typed_project_links_keep_ordinary_requirement_and_child_parent_required():
    customer = Customer.objects.create(customer_name="约束客户")
    person = Person.objects.create(employee_no="constraints", name="PM")
    parent = Project.objects.create(project_code="P", project_name="父", customer=customer)
    common = dict(project_name="新", customer=customer, pm=person, is_legacy=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(project_code="ordinary", **common)
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.create(project_code="child-no-parent", project_type="SUBPROJECT", **common)
    child = Project.objects.create(
        project_code="child", project_type="SUBPROJECT", parent=parent, **common
    )
    assert child.requirement_id is None
    with pytest.raises(IntegrityError), transaction.atomic():
        Project.objects.filter(pk=child.pk).update(parent_id=child.pk)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectInitiationRequest.objects.create(project_type="SUBPROJECT", parent=parent)
