import pytest
from django.contrib.auth.models import Group

from modules.iam.services import initialize_hr_roles


@pytest.mark.django_db
@pytest.mark.legacy_permissions
def test_hr_role_template_has_narrow_permissions_and_no_users():
    assert initialize_hr_roles() == ["ERP HR Administrator"]
    group = Group.objects.get(name="ERP HR Administrator")
    assert set(group.permissions.values_list("content_type__app_label", "codename")) == {
        ("hr", "manage_people"),
        ("hr", "manage_assignment"),
        ("organization", "manage_structure"),
    }
    assert group.user_set.count() == 0
    initialize_hr_roles()
    assert Group.objects.filter(name="ERP HR Administrator").count() == 1


@pytest.mark.django_db
def test_granular_mode_seeds_no_django_group():
    # GRANULAR ignores Django group permissions, so seeding the LEGACY template would only
    # create an inert group; roles come from role templates and bindings instead.
    assert initialize_hr_roles() == ["ERP HR Administrator"]
    assert not Group.objects.filter(name="ERP HR Administrator").exists()
