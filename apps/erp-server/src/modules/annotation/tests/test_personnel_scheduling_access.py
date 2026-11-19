import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import services
from modules.annotation.models import Project, ProjectRoleAssignment
from modules.annotation.use_cases.personnel_scheduling_access import personnel_schedule_project


@pytest.mark.django_db
def test_grant_does_not_expand_project_scope(output_fixture, monkeypatch):
    f = output_fixture
    from modules.annotation.use_cases import personnel_scheduling_access as access

    monkeypatch.setattr(access, "require_business_permission", lambda *args, **kwargs: None)
    assert personnel_schedule_project(f.actor, f.project.pk, f.person.pk, "confirm")[1] == f.project
    f.project.pm = None
    f.project.save()
    with pytest.raises(PermissionDenied):
        personnel_schedule_project(f.actor, f.project.pk, f.person.pk, "confirm")


@pytest.mark.django_db
def test_pa_is_limited_to_assigned_project(output_fixture, monkeypatch, settings):
    from modules.annotation.use_cases import personnel_scheduling_access as access

    f = output_fixture
    pa, person = create_ready_actor(settings, suffix="schedule-pa")
    monkeypatch.setattr(access, "require_business_permission", lambda *args, **kwargs: None)
    with pytest.raises(PermissionDenied):
        personnel_schedule_project(pa, f.project.pk, f.person.pk, "confirm")
    ProjectRoleAssignment.objects.create(project=f.project, person=person, role="PA")
    assert personnel_schedule_project(pa, f.project.pk, f.person.pk, "confirm")[0] == pa
    with pytest.raises(PermissionDenied):
        personnel_schedule_project(pa, f.project.pk, person.pk, "confirm")


@pytest.mark.django_db
def test_read_uses_resource_owner(output_fixture, monkeypatch):
    from modules.annotation.use_cases import personnel_scheduling_access as access

    f = output_fixture
    seen = []
    monkeypatch.setattr(
        access, "require_business_permission", lambda *args, **kwargs: seen.append(kwargs)
    )
    personnel_schedule_project(f.actor, f.project.pk, f.person.pk, "read")
    assert seen == [{"owner_person_id": f.person.pk}]


@pytest.mark.django_db
def test_registered_action_grant_allows_confirm_for_assigned_pa_only(output_fixture, settings):
    f = output_fixture
    activate_granular_permissions()
    assert set(
        Permission.objects.filter(
            content_type__app_label="annotation", codename__endswith="_personnel_schedule"
        ).values_list("codename", flat=True)
    ) == {
        f"{action}_personnel_schedule"
        for action in (
            "read",
            "release",
            "request",
            "confirm",
            "change",
            "return",
            "leave",
            "extract",
            "recheck",
        )
    }
    pa, person = create_ready_actor(settings, suffix="schedule-confirm")
    ProjectRoleAssignment.objects.create(project=f.project, person=person, role="PA")
    with pytest.raises(PermissionDenied):
        services.personnel_schedule_project(pa, f.project.pk, f.person.pk, "confirm")
    grant_operation(person, "annotation.confirm_personnel_schedule", scope="self")
    assert services.personnel_schedule_project(pa, f.project.pk, f.person.pk, "confirm") == (
        pa,
        f.project,
    )
    with pytest.raises(PermissionDenied):
        services.personnel_schedule_project(pa, f.project.pk, f.person.pk, "request")
    other_project = Project.objects.create(
        project_code="OTHER-1", project_name="Other", customer=f.project.customer, pm=f.person
    )
    with pytest.raises(PermissionDenied):
        services.personnel_schedule_project(pa, other_project.pk, f.person.pk, "confirm")


@pytest.mark.django_db
def test_ownerless_project_read_checks_real_grant_and_project_operator(output_fixture):
    f = output_fixture
    activate_granular_permissions()
    f.project.pm = None
    f.project.save(update_fields=["pm"])
    grant = grant_operation(f.person, "annotation.read_personnel_schedule", scope="self")
    with pytest.raises(PermissionDenied):
        services.personnel_schedule_project(f.actor, f.project.pk, None, "read")
    role = ProjectRoleAssignment.objects.create(project=f.project, person=f.person, role="PA")
    assert services.personnel_schedule_project(f.actor, f.project.pk, None, "read")[1] == f.project
    role.delete()
    grant.scope = "all"
    grant.save(update_fields=["scope"])
    assert services.personnel_schedule_project(f.actor, f.project.pk, None, "read")[1] == f.project
