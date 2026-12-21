"""PA/QA lists preserve independent roles, identity validation and PATCH semantics."""

import pytest

from modules.annotation.schemas import ProjectUpdate
from modules.hr.models import Person
from test_project_v1 import BASE, patch, post
from test_project_v1 import admin as admin
from test_project_v1 import setup_project as setup_project
from test_project_v1 import sso as sso


@pytest.mark.django_db
def test_multi_role_patch_preserves_omitted_lists_and_allows_historical_removal(
    admin, setup_project
):
    from modules.annotation.models import ProjectRoleAssignment

    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    people = [
        Person.objects.create(
            employee_no=f"MULTI-{i}", name=f"角色{i}", employment_status="EMPLOYED"
        )
        for i in range(2)
    ]
    ids = [p.pk for p in people]
    response = patch(
        pm, path, {"version": project["version"], "pa_ids": ids, "qa_lead_ids": [ids[1]]}
    )
    assert response.status_code == 200, response.content
    row = response.json()
    assert row["pa_ids"] == ids
    assert row["qa_lead_ids"] == [ids[1]]
    assert row["pa_people"] == [
        {
            "id": p.pk,
            "name": p.name,
            "employee_no": p.employee_no,
            "status": "ACTIVE",
            "employment_status": "EMPLOYED",
        }
        for p in people
    ]
    people[0].employment_status = "LEFT"
    people[0].save()
    preserved = patch(pm, path, {"version": row["version"], "pa_ids": ids})
    assert preserved.status_code == 200, preserved.content
    assert preserved.json()["pa_people"][0]["employment_status"] == "LEFT"
    row = preserved.json()
    missing = patch(pm, path, {"version": row["version"], "remarks": "preserve"})
    assert missing.json()["pa_ids"] == ids
    stale = patch(pm, path, {"version": row["version"], "pa_ids": []})
    assert stale.status_code == 409
    cleared = patch(pm, path, {"version": missing.json()["version"], "pa_ids": []})
    assert cleared.status_code == 200, cleared.content
    assert cleared.json()["pa_ids"] == []
    assert cleared.json()["qa_lead_ids"] == [ids[1]]
    assert not ProjectRoleAssignment.objects.filter(
        project_id=project["project_id"], role="PA"
    ).exists()
    rejected = patch(
        pm, path, {"version": cleared.json()["version"], "pa_ids": ids, "remarks": "must roll back"}
    )
    assert rejected.status_code == 422
    assert pm.get(path).json()["remarks"] == "preserve"


@pytest.mark.django_db
@pytest.mark.parametrize("invalid", ["missing", "external", "left", "no_number"])
def test_role_patch_rejects_new_ineligible_people_atomically(admin, setup_project, invalid):
    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    fields = {"employee_no": "INVALID", "name": "Invalid", "employment_status": "EMPLOYED"}
    if invalid == "external":
        fields["person_type"] = "EXTERNAL"
    elif invalid == "left":
        fields["employment_status"] = "LEFT"
    elif invalid == "no_number":
        fields["employee_no"] = ""
    person_id = 999999 if invalid == "missing" else Person.objects.create(**fields).pk
    response = patch(
        pm, path, {"version": project["version"], "pa_ids": [person_id], "remarks": "bad"}
    )
    assert response.status_code == 422
    assert pm.get(path).json()["version"] == project["version"]


def test_project_update_accepts_multiple_role_ids_and_explicit_clear():
    data = ProjectUpdate.model_validate({"version": 1, "pa_ids": [1, 2], "qa_lead_ids": []})
    assert data.model_dump(exclude_unset=True) == {
        "version": 1,
        "pa_ids": [1, 2],
        "qa_lead_ids": [],
    }


@pytest.mark.parametrize("ids", [[1, 1], [0], [-1], [True], [2**63]])
def test_project_update_rejects_duplicate_or_invalid_role_ids(ids):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ProjectUpdate.model_validate({"version": 1, "pa_ids": ids})


@pytest.mark.django_db
def test_second_pa_scope_is_live_and_qa_does_not_gain_operation_scope():
    from modules.annotation.models import Customer, Project, ProjectRoleAssignment
    from modules.annotation.project_roles import is_project_operator, operator_filter

    people = [Person.objects.create(employee_no=f"SCOPE-{i}", name=str(i)) for i in range(3)]
    project = Project.objects.create(
        project_code="MULTI-SCOPE",
        project_name="scope",
        customer=Customer.objects.create(customer_name="scope"),
    )
    for person in people[:2]:
        ProjectRoleAssignment.objects.create(project=project, person=person, role="PA")
    ProjectRoleAssignment.objects.create(project=project, person=people[2], role="QA")
    assert is_project_operator(project, people[1].pk)
    assert list(Project.objects.filter(operator_filter(people[1].pk))) == [project]
    assert not is_project_operator(project, people[2].pk)
    assert not Project.objects.filter(operator_filter(people[2].pk)).exists()
    project.role_assignments.filter(person=people[1]).delete()
    assert not is_project_operator(project, people[1].pk)
    assert not Project.objects.filter(operator_filter(people[1].pk)).exists()


@pytest.mark.django_db
def test_second_pa_still_needs_original_attendance_and_output_permissions():
    from modules.annotation.attendance_access import VIEW, allowed
    from modules.annotation.models import Customer, Project
    from modules.annotation.use_cases.output_access import output_project_allowed

    first = Person.objects.create(employee_no="FIRST", name="First")
    second = Person.objects.create(employee_no="SECOND", name="Second")
    project = Project.objects.create(
        project_code="TWO-PA",
        project_name="Two PA",
        customer=Customer.objects.create(customer_name="scope"),
    )
    project.role_assignments.create(role="PA", person=first)
    project.role_assignments.create(role="PA", person=second)
    snapshot = {
        "scopes": {"annotation.view_project_output": "self"},
        "person_id": second.pk,
        "granular": True,
    }
    assert allowed(project, {VIEW: "self"}, second.pk, VIEW)
    assert output_project_allowed(None, project, authorization=snapshot)
    assert not allowed(project, {}, second.pk, VIEW)
    assert not output_project_allowed(None, project, authorization={**snapshot, "scopes": {}})
    project.role_assignments.filter(role="PA", person=second).delete()
    assert not allowed(project, {VIEW: "self"}, second.pk, VIEW)
    assert not output_project_allowed(None, project, authorization=snapshot)
    assert allowed(project, {VIEW: "all"}, second.pk, VIEW)
    assert output_project_allowed(
        None,
        project,
        authorization={**snapshot, "scopes": {"annotation.view_project_output": "all"}},
    )
    project.role_assignments.create(role="QA", person=second)
    assert not allowed(project, {VIEW: "self"}, second.pk, VIEW)
    assert not output_project_allowed(None, project, authorization=snapshot)


@pytest.mark.django_db
def test_legacy_snapshot_read_is_normalized_without_rewriting_frozen_names():
    from modules.annotation.project_roles import snapshot_projection

    person = Person.objects.create(employee_no="OLD", name="current name", employment_status="LEFT")
    frozen = {"pa_id": person.pk, "pa": "frozen name", "pa_employee_no": "OLD"}
    result = snapshot_projection(frozen)
    assert result["pa_ids"] == [person.pk]
    assert result["pa_people"][0]["name"] == "frozen name"
    assert result["pa_people"][0]["employment_status"] == "LEFT"
    assert frozen == {"pa_id": person.pk, "pa": "frozen name", "pa_employee_no": "OLD"}


@pytest.mark.django_db
def test_role_projection_consumes_prefetched_assignments_without_per_project_queries(
    django_assert_num_queries,
):
    from modules.annotation.models import Customer, Project
    from modules.annotation.project_roles import assignment_people, is_project_operator

    customer = Customer.objects.create(customer_name="query budget")
    person = Person.objects.create(employee_no="BUDGET", name="PA")
    for number in range(3):
        project = Project.objects.create(
            project_code=f"BUDGET-{number}", project_name=f"budget {number}", customer=customer
        )
        project.role_assignments.create(role="PA", person=person)
    with django_assert_num_queries(3):
        rows = list(Project.objects.prefetch_related("role_assignments__person"))
        for row in rows:
            assert assignment_people(row)["pa_ids"] == [person.pk]
            assert is_project_operator(row, person.pk)


def test_null_historical_role_list_is_normalized_as_empty():
    from modules.annotation.project_roles import role_ids

    assert role_ids({"pa_ids": None}, "pa") == []


@pytest.mark.django_db
def test_219_project_fields_are_enforced_on_the_whole_patch(admin, setup_project):
    pm, _, _, payload = setup_project
    project = post(admin, BASE + "projects", payload).json()
    path = BASE + f"projects/{project['project_id']}"
    fields = pm.get(path).json()["editable_fields"]
    assert set(fields) == {
        "remarks",
        "management_document_url",
        "key_progress",
        "pa_ids",
        "qa_lead_ids",
        "deputy_pm_id",
        "mentor_pm_id",
    }
    assert len(admin.get(path).json()["editable_fields"]) == 15
    invalid = {
        "version": project["version"],
        "project_name": project["project_name"],
        "remarks": "不应保存",
    }
    assert patch(pm, path, invalid).status_code == 403
    assert pm.get(path).json()["version"] == project["version"]
