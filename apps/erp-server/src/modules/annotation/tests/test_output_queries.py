import pytest
from django.contrib.auth.models import Permission
from ninja.testing import TestClient

from modules.annotation import services
from modules.annotation.output_api import router
from modules.iam.models import User


def test_ninja_records_pagination_and_summary(sync_fixture):
    f = sync_fixture
    f.sync([f.row(确认状态="待确认"), f.row(日期="2026-10-11", 确认状态="已确认")])
    client = TestClient(router)
    result = client.get(f"/projects/{f.project.pk}/output-records?limit=1", auth=f.actor)
    assert result.status_code == 200
    assert result.json()["count"] == 2 and len(result.json()["items"]) == 1
    key = result.json()["items"][0]["person_key"]
    person = client.get(f"/projects/{f.project.pk}/output-people/{key}/records", auth=f.actor)
    assert person.status_code == 200 and person.json()["count"] == 2
    assert (
        client.get(f"/projects/{f.project.pk}/output-records?limit=0", auth=f.actor).status_code
        == 422
    )


def test_source_editor_cannot_sync_or_read_facts(output_fixture):
    from django.core.exceptions import PermissionDenied

    f = output_fixture
    editor = User.objects.create_user(username="source-only")
    editor.user_permissions.add(
        Permission.objects.get(
            codename="manage_project_output_configuration", content_type__app_label="annotation"
        )
    )
    assert not services.output_sync_allowed(editor, f.project)
    with pytest.raises(PermissionDenied):
        services.output_records(editor, f.project.pk, {})


def test_outsider_denied_and_stale_superuser_loss(sync_fixture):
    from django.core.exceptions import PermissionDenied

    outsider = User.objects.create_user(username="outsider-facts")
    with pytest.raises(PermissionDenied):
        services.output_projects(outsider, {})
    admin = User.objects.create_superuser(username="facts-admin")
    assert services.output_projects(admin, {})["count"] == 1
    User.objects.filter(pk=admin.pk).update(is_superuser=False)
    assert admin.is_superuser
    with pytest.raises(PermissionDenied):
        services.output_projects(admin, {})


def test_intersecting_nonnested_summary_scopes_do_not_publish_guessed_total(sync_fixture):
    from modules.annotation.models import Project

    f = sync_fixture
    child = Project.objects.create(
        project_code="CROSS-CHILD",
        project_name="Child",
        parent=f.project,
        customer=f.project.customer,
    )
    f.sync(
        [
            f.row(人员类型="项目汇总", 工号="", 姓名="", 产出量="20"),
            f.row(
                人员类型="项目汇总",
                工号="",
                姓名="",
                子项目标识=str(child.pk),
                工作类型="",
                产出量="15",
            ),
        ]
    )
    result = services.output_summary(f.actor, f.project.pk, {})
    assert result["basis"] == "AMBIGUOUS_SOURCE_SUMMARIES"
    assert result["totals"] == {} and result["error_code"] == "overlapping_summary_scopes"
