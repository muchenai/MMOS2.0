import pytest
from django.db import IntegrityError

from modules.annotation.models import ExternalWorkSubject, ProjectMember


@pytest.mark.django_db
def test_external_member_requires_external_subject():
    with pytest.raises(IntegrityError):
        ProjectMember.objects.create(
            project_id=1,
            member_type=ProjectMember.MemberType.EXTERNAL,
            name_snapshot="待核实外部人员-1",
        )


@pytest.mark.django_db
def test_external_work_subject_has_stable_code():
    subject = ExternalWorkSubject.objects.create(
        subject_code="EXT-P001-0001",
        subject_type=ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
        display_name="待核实外部人员-1",
    )
    assert subject.subject_code == "EXT-P001-0001"


@pytest.mark.django_db
def test_post_migrate_restores_external_management_permission_without_granting_users():
    from django.apps import apps
    from django.contrib.auth.management import create_permissions
    from django.contrib.auth.models import Permission

    Permission.objects.filter(
        content_type__app_label="annotation", codename="manage_external_people"
    ).delete()
    create_permissions(apps.get_app_config("annotation"), verbosity=0)
    permission = Permission.objects.filter(
        content_type__app_label="annotation", codename="manage_external_people"
    ).first()
    assert permission is not None
    assert not permission.user_set.exists()
    assert not permission.group_set.exists()
