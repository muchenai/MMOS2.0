from datetime import timedelta

import pytest
from django.utils import timezone

import test_project_v1 as project_fixtures
from modules.annotation.models import Project, ProjectMember
from modules.hr.models import Person
from modules.organization.models import Organization, Position
from test_project_v1 import BASE, actor, post

admin = project_fixtures.admin
setup_project = project_fixtures.setup_project
sso = project_fixtures.sso

pytestmark = pytest.mark.django_db


def test_personnel_uses_current_identity_deduplicates_roles_and_excludes_exited(
    admin, setup_project
):
    pm, _, person, payload = setup_project
    project_id = post(admin, BASE + "projects", payload).json()["project_id"]
    department = Organization.objects.create(organization_code="ROSTER", organization_name="交付")
    position = Position.objects.create(
        position_code="LEAD", position_name="组长", organization=department
    )
    person.position = position
    person.save()
    Project.objects.get(pk=project_id).role_assignments.create(role="PA", person=person)
    now = timezone.now()
    for number, state, joined, exited in [
        ("ACTIVE", "ACTIVE", now - timedelta(days=1), None),
        ("ACTIVE2", "ACTIVE", now - timedelta(days=1), None),
        ("EXITED", "ACTIVE", now - timedelta(days=2), now - timedelta(days=1)),
        ("PENDING", "PENDING", now, None),
        ("FUTURE", "ACTIVE", now + timedelta(days=1), None),
    ]:
        member_person = Person.objects.create(employee_no=number, name="同名人员")
        ProjectMember.objects.create(
            project_id=project_id,
            person=member_person,
            member_type="INTERNAL",
            project_role="ANNOTATOR",
            work_type="TEXT",
            status=state,
            joined_at=joined,
            exited_at=exited,
            name_snapshot="旧姓名",
        )
    ProjectMember.objects.create(
        project_id=project_id,
        person=person,
        member_type="INTERNAL",
        project_role="QA",
        work_type="TEXT",
        status="ACTIVE",
        joined_at=now,
        name_snapshot="旧姓名",
    )
    response = pm.get(BASE + f"projects/{project_id}/personnel")
    assert response.status_code == 200
    rows = response.json()
    by_no = {row["employee_no"]: row for row in rows}
    # 4da0fca2 (11-21): exited members stay listed as history, not as current members.
    current = [row for row in rows if row["current_member"]]
    assert {row["employee_no"] for row in current} == {person.employee_no, "ACTIVE", "ACTIVE2"}
    assert len([row for row in current if row["name"] == "同名人员"]) == 2
    assert by_no["EXITED"]["current_member"] is False
    assert "FUTURE" not in by_no
    # No production path writes a PENDING member; only require that it is not current.
    assert not by_no.get("PENDING", {}).get("current_member", False)
    owner = by_no[person.employee_no]
    assert owner["name"] == person.name
    assert owner["position"] == "组长"
    assert owner["roles"] == ["PM", "PA", "QA"]
    assert next(row for row in rows if row["employee_no"] == "ACTIVE")["roles"] == ["标注员"]
    outsider, _ = actor("OUTSIDER", permissions=["annotation.view_project"])
    assert outsider.get(BASE + f"projects/{project_id}/personnel").status_code in {403, 404}
