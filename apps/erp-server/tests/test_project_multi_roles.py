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


@pytest.mark.django_db
def test_granular_pm_with_self_edit_project_basics_cannot_edit_pmo_basic_fields(settings):
    from django.test import Client

    from granular_helpers import (
        activate_granular_permissions,
        attach_company_fixture,
        create_ready_actor,
        grant_operation,
    )
    from modules.annotation.cli import with_effective_actions
    from modules.annotation.models import Customer, Project, ProjectRequirement
    from modules.annotation.use_cases.access import BASIC_FIELDS, PEOPLE_FIELDS, PROGRESS_FIELDS
    from modules.iam.models import FeishuIdentity

    settings.SESSION_COOKIE_SECURE = False
    activate_granular_permissions()

    def session_client(user):
        identity = FeishuIdentity.objects.get(user=user)
        client = Client()
        client.force_login(user)
        session = client.session
        session["iam_identity_id"] = identity.pk
        session["iam_auth_version"] = user.auth_version
        session.save()
        return client

    pm_user, pm_person = create_ready_actor(settings, suffix="pm-self")
    pm_only_basics_user, pm_only_basics_person = create_ready_actor(settings, suffix="pm-basics")
    pmo_user, pmo_person = create_ready_actor(settings, suffix="pmo-all")
    su_user, su_person = create_ready_actor(settings, suffix="su-all")
    su_user.is_superuser = True
    su_user.save(update_fields=["is_superuser"])
    for person in (pm_person, pm_only_basics_person, pmo_person, su_person):
        attach_company_fixture(person)

    pa = Person.objects.create(
        employee_no="PM-ROLE-PA-1",
        name="项目助理甲",
        person_type="INTERNAL",
        employment_status="EMPLOYED",
    )
    customer = Customer.objects.create(
        customer_code="PM-91", customer_name="§9.1测试客户", project_prefix="PM91"
    )
    requirement = ProjectRequirement.objects.create(
        name="§9.1测试需求",
        customer=customer,
        is_legacy=False,
        status="AVAILABLE",
        business_type="文本",
    )
    pm_project = Project.objects.create(
        project_code="PM91-001",
        project_name="纯PM责任项目",
        customer=customer,
        requirement=requirement,
        pm=pm_person,
        is_legacy=False,
        status="OPERATING",
        business_type="文本",
        confidentiality_level="L2",
        risk_level="LOW",
    )
    pmo_own_project = Project.objects.create(
        project_code="PM91-002",
        project_name="PMO本人项目",
        customer=customer,
        requirement=requirement,
        pm=pmo_person,
        is_legacy=False,
        status="OPERATING",
    )
    basics_only_project = Project.objects.create(
        project_code="PM91-003",
        project_name="仅基础权限PM项目",
        customer=customer,
        requirement=requirement,
        pm=pm_only_basics_person,
        is_legacy=False,
        status="OPERATING",
    )

    # 复现测试站场景：纯 PM 角色绑定 edit_project_basics:self + update_project_progress:self
    for code in (
        "annotation.view_project",
        "annotation.edit_project_basics",
        "annotation.update_project_progress",
    ):
        grant_operation(pm_person, code, "self")
        grant_operation(pmo_person, code, "all")
    grant_operation(pm_only_basics_person, "annotation.view_project", "self")
    grant_operation(pm_only_basics_person, "annotation.edit_project_basics", "self")

    pm_client = session_client(pm_user)
    pm_only_basics_client = session_client(pm_only_basics_user)
    pmo_client = session_client(pmo_user)
    su_client = session_client(su_user)

    pm_path = BASE + f"projects/{pm_project.pk}"
    pm_detail = pm_client.get(pm_path)
    assert pm_detail.status_code == 200, pm_detail.content
    pm_body = pm_detail.json()
    expected_pm_fields = set(PROGRESS_FIELDS) | set(PEOPLE_FIELDS)
    assert len(expected_pm_fields) == 7
    assert set(pm_body["editable_fields"]) == expected_pm_fields
    assert not (set(pm_body["editable_fields"]) & set(BASIC_FIELDS))

    # 夹带任意前 8 项 PMO 字段（单独或与后 7 项混提）必须整次 403 拒绝且不修改数据
    pmo_field_probes = {
        "project_name": "越权改名",
        "business_type": "语音",
        "confidentiality_level": "L3",
        "started_on": "2026-12-01",
        "ended_on": "2026-12-31",
        "terminal": "越权终端",
        "project_tag": "越权标签",
        "risk_level": "HIGH",
    }
    assert set(pmo_field_probes) == set(BASIC_FIELDS)
    for field, value in pmo_field_probes.items():
        rejected = patch(
            pm_client,
            pm_path,
            {"version": pm_body["version"], field: value, "remarks": "不应写入"},
        )
        assert rejected.status_code == 403, (field, rejected.status_code, rejected.content)
    pm_project.refresh_from_db()
    assert pm_project.project_name == "纯PM责任项目"
    assert pm_project.remarks == ""
    assert pm_project.version == 1

    # 仅修改后 7 项（进展 + 人员）成功，且人员候选接口可用
    assert pm_client.get(pm_path + "/people-options").status_code == 200
    allowed_patch = patch(
        pm_client,
        pm_path,
        {
            "version": 1,
            "remarks": "PM正常更新备注",
            "key_progress": "阶段推进中",
            "pa_ids": [pa.pk],
        },
    )
    assert allowed_patch.status_code == 200, allowed_patch.content
    assert allowed_patch.json()["remarks"] == "PM正常更新备注"
    assert allowed_patch.json()["pa_ids"] == [pa.pk]

    # 仅持有 edit_project_basics:self（无 update_project_progress）时不可编辑任何字段
    basics_only_path = BASE + f"projects/{basics_only_project.pk}"
    basics_only_detail = pm_only_basics_client.get(basics_only_path).json()
    assert basics_only_detail["editable_fields"] == []
    basics_only_actions = with_effective_actions("project", basics_only_detail)["effective_actions"]
    assert "project.update" not in basics_only_actions
    assert (
        patch(
            pm_only_basics_client,
            basics_only_path,
            {"version": 1, "project_name": "越权"},
        ).status_code
        == 403
    )

    # PMO（edit_project_basics:all）与超管保留全部 15 项编辑权
    all_15 = set(BASIC_FIELDS) | set(PROGRESS_FIELDS) | set(PEOPLE_FIELDS)
    assert len(all_15) == 15
    assert set(pmo_client.get(pm_path).json()["editable_fields"]) == all_15
    pmo_own_path = BASE + f"projects/{pmo_own_project.pk}"
    assert set(pmo_client.get(pmo_own_path).json()["editable_fields"]) == all_15
    pmo_patch = patch(pmo_client, pm_path, {"version": 2, "project_name": "PMO合规改名"})
    assert pmo_patch.status_code == 200, pmo_patch.content
    assert pmo_patch.json()["project_name"] == "PMO合规改名"

    assert set(su_client.get(pm_path).json()["editable_fields"]) == all_15
    su_patch = patch(su_client, pm_path, {"version": 3, "project_name": "超管合规改名"})
    assert su_patch.status_code == 200, su_patch.content
    assert su_patch.json()["project_name"] == "超管合规改名"

    # PMO 显式禁止本人（all_except_self）时：他人项目仍可改 15 项，本人项目不可改前 8 项
    grant_operation(pmo_person, "annotation.edit_project_basics", "self", effect="deny")
    assert set(pmo_client.get(pm_path).json()["editable_fields"]) == all_15
    own_detail = pmo_client.get(pmo_own_path).json()
    assert set(own_detail["editable_fields"]) == expected_pm_fields
    assert (
        patch(
            pmo_client,
            pmo_own_path,
            {"version": 1, "project_name": "本人被禁止改名"},
        ).status_code
        == 403
    )
