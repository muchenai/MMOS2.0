import pytest
from django.contrib.auth.models import Permission
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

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


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_historical_type_parent_and_permission_ids():
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    old = [
        # Roll back the independent HR branch as well: the historical Person
        # model cannot populate the newer non-null probation_status column.
        ("hr", "0019_approval_transfer_guard"),
        ("annotation", "0050_project_name_unique"),
        (
            "annotation",
            "0056_remove_monthlyattendancesubmission_attendance_active_project_month_uq_and_more",
        ),
    ]
    executor.migrate(old)
    apps = executor.loader.project_state(old).apps
    try:
        CustomerOld = apps.get_model("annotation", "Customer")
        ProjectOld = apps.get_model("annotation", "Project")
        customer = CustomerOld.objects.create(customer_name="历史")
        parent = ProjectOld.objects.create(
            project_code="HIST-1", project_name="历史父", customer_id=customer.pk
        )
        child = ProjectOld.objects.create(
            project_code="HIST-2",
            project_name="历史关联",
            customer_id=customer.pk,
            parent_id=parent.pk,
        )
        application = apps.get_model("annotation", "ProjectInitiationRequest").objects.create(
            snapshot={"old": True}
        )
        permission = apps.get_model("auth", "Permission").objects.get(
            content_type__app_label="annotation", codename="view_project"
        )
        original_id = permission.pk
        group = apps.get_model("auth", "Group").objects.create(name="historical-subproject-test")
        group.permissions.add(permission)
        old_person = apps.get_model("hr", "Person").objects.create(
            employee_no="MIG-PM", name="历史人员"
        )
        scope = apps.get_model("iam", "PermissionScope").objects.create(
            person_id=old_person.pk, permission_id=original_id, scope="self", effect="deny"
        )
        # Registration migrations deliberately have noop reverse. Reconstruct an
        # actual old installation only inside our explicitly owned test database.
        assert str(connection.settings_dict["NAME"]).startswith("test_mmos_")
        apps.get_model("auth", "Permission").objects.filter(
            content_type__app_label="annotation", codename="create_subproject"
        ).delete()
        MigrationExecutor(connection).migrate(leaves)
        # The historical class still selects the approved removed scalar role
        # columns. Read the upgraded row through the current model instead.
        upgraded = Project.objects.get(pk=child.pk)
        assert not upgraded.role_assignments.exists()
        assert upgraded.project_type == "ORDINARY"
        assert upgraded.parent_id == parent.pk
        assert upgraded.requirement_id is None and upgraded.is_legacy
        upgraded_application = ProjectInitiationRequest.objects.get(pk=application.pk)
        assert upgraded_application.project_type == "ORDINARY"
        assert upgraded_application.snapshot == {"old": True}
        assert Permission.objects.get(pk=original_id).codename == "view_project"
        assert group.permissions.filter(pk=original_id).exists()
        from modules.iam.models import PermissionScope

        preserved = PermissionScope.objects.get(pk=scope.pk)
        assert preserved.person_id == old_person.pk
        assert preserved.permission_id == original_id
        assert preserved.scope == "self" and preserved.effect == "deny"
        registered = Permission.objects.get(
            content_type__app_label="annotation", codename="create_subproject"
        )
        assert not registered.group_set.exists() and not registered.user_set.exists()
    finally:
        MigrationExecutor(connection).migrate(leaves)
