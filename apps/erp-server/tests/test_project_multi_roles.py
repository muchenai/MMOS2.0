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


@pytest.fixture
def migration_database(django_db_setup, django_db_blocker):
    # The round trip compares every permission row, so it owns a freshly migrated
    # database. Without a django_db marker pytest-django runs this test after the
    # transactional tests, whose flush erases permissions seeded by data migrations,
    # and a reused test database may already lack them. A dedicated database also
    # keeps the replayed migrations away from the shared test database.
    from django.conf import settings as django_settings
    from django.contrib.contenttypes.models import ContentType
    from django.db import connection

    with django_db_blocker.unblock():
        shared_name = connection.settings_dict["NAME"]
        test_settings = connection.settings_dict["TEST"]
        shared_test_name = test_settings["NAME"]
        assert shared_test_name.startswith("test_mmos_")
        test_settings["NAME"] = f"{shared_test_name}_migration"
        try:
            try:
                connection.creation.create_test_db(
                    verbosity=0, autoclobber=True, serialize=False, keepdb=False
                )
                ContentType.objects.clear_cache()
                yield
            finally:
                # Also covers a migrate failure after the connection was switched.
                if connection.settings_dict["NAME"] != shared_name:
                    try:
                        connection.creation.destroy_test_db(shared_name, verbosity=0, keepdb=False)
                    finally:
                        # destroy_test_db restores the name only after a successful DROP;
                        # never leave later tests connected to the dedicated database.
                        connection.close()
                        connection.settings_dict["NAME"] = shared_name
                        django_settings.DATABASES[connection.alias]["NAME"] = shared_name
        finally:
            test_settings["NAME"] = shared_test_name
            # Content type ids cached from the dedicated database are invalid afterwards.
            ContentType.objects.clear_cache()


def test_scalar_role_migration_preserves_departed_dual_role_identity_and_frozen_json(
    migration_database,
):
    from importlib import import_module
    from types import SimpleNamespace

    from django.contrib.auth.models import Permission
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    from modules.annotation.models import Customer, Project, ProjectInitiationRequest

    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_")
    permissions_before = list(Permission.objects.order_by("pk").values_list("pk", "codename"))
    project_ids, person_id, customer_id = [], None, None
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    old = [("annotation", "0064_pmo_initiation_permission")]
    try:
        executor.migrate(old)
        # Rolling annotation back also unapplies hr migrations that depend on it, so
        # neither the runtime Person nor the target's ancestor state matches the
        # table; build the state from what is really applied.
        loader = MigrationExecutor(connection).loader
        state = loader.project_state(
            [key for key in loader.applied_migrations if key in loader.graph.nodes]
        ).apps
        person = state.get_model("hr", "Person").objects.create(
            employee_no="MIGRATION-LEFT", name="同名历史人", employment_status="LEFT"
        )
        person_id = person.pk
        customer = state.get_model("annotation", "Customer").objects.create(
            customer_name="migration"
        )
        customer_id = customer.pk
        project = state.get_model("annotation", "Project").objects.create(
            project_code="MIGRATION-PAQA",
            project_name="migration",
            customer=customer,
            pa_id=person.pk,
            qa_lead_id=person.pk,
        )
        project_ids.append(project.pk)
        frozen = {"pa_id": person.pk, "pa": "旧姓名", "qa_lead_id": person.pk}
        application = state.get_model("annotation", "ProjectInitiationRequest").objects.create(
            project=project, snapshot=frozen
        )
        project_id, application_id = project.pk, application.pk
        explicit = state.get_model("annotation", "Project").objects.create(
            project_code="MIGRATION-EXPLICIT", project_name="explicit migration", customer=customer
        )
        project_ids.append(explicit.pk)
        explicit_snapshot = {
            "terminal": "历史终端",
            "pa_id": person_id,
            "qa_lead": person.name,
            "deputy_pm_id": -1,
            "mentor_pm_id": str(person_id),
        }
        state.get_model("annotation", "ProjectInitiationRequest").objects.create(
            project=explicit, snapshot=explicit_snapshot
        )
        import_module(
            "modules.annotation.migrations.0044_project_current_basics"
        ).backfill_current_basics(state, SimpleNamespace(connection=connection))
        MigrationExecutor(connection).migrate(latest)
        current = Project.objects.get(pk=project_id)
        assert list(
            current.role_assignments.order_by("role").values_list(
                "role", "person_id", "created_by_id"
            )
        ) == [("PA", person_id, None), ("QA", person_id, None)]
        assert ProjectInitiationRequest.objects.get(pk=application_id).snapshot == frozen
        explicit = Project.objects.get(pk=explicit.pk)
        assert explicit.terminal == "历史终端"
        assert list(explicit.role_assignments.values_list("person_id", "role")) == [
            (person_id, "PA")
        ]
        assert explicit.deputy_pm_id is None and explicit.mentor_pm_id is None
        assert explicit.initiation.snapshot == explicit_snapshot
    finally:
        MigrationExecutor(connection).migrate(latest)
        ProjectInitiationRequest.objects.filter(project_id__in=project_ids).delete()
        Project.objects.filter(pk__in=project_ids).delete()
        Person.objects.filter(pk=person_id).delete()
        Customer.objects.filter(pk=customer_id).delete()
    assert (
        list(Permission.objects.order_by("pk").values_list("pk", "codename")) == permissions_before
    )
