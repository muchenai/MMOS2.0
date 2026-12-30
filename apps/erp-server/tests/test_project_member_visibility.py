"""Object membership opens only project-scoped, redacted business reads."""

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import Customer, Project, ProjectTrial


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["PA", "QA"])
def test_operating_project_trial_status_requires_its_own_read_scope(settings, role):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="member-trial")
    _, owner = create_ready_actor(settings, suffix="member-trial-pm")
    project = Project.objects.create(
        project_code="TRIAL-299",
        project_name="试标后运行",
        customer=Customer.objects.create(customer_name="试标客户"),
        pm=owner,
        status="OPERATING",
        is_legacy=False,
        requires_trial=True,
        member_permission_defaults={role: ["project_read", "trial_read"]},
    )
    assignment = project.role_assignments.create(role=role, person=person)
    assert services.project_detail(actor, project.pk)["trial_status"] is None
    ProjectTrial.objects.create(project=project, status="SUCCEEDED", result="SUCCESS")
    detail = services.project_detail(actor, project.pk)
    assert not detail["can_view_history"] and detail["can_view_trial"]
    assert detail["trial_status"] == "SUCCEEDED"
    assert services.projects(actor)["items"][0]["trial_status"] == "SUCCEEDED"
    trial = services.trial_detail(actor, project.pk)
    assert not any(
        trial[key]
        for key in (
            "can_record_result",
            "can_record_failure",
            "can_correct_result",
            "can_complete_retrospective",
        )
    )
    assignment.permission_overrides = {"trial_read": False}
    assignment.save(update_fields=["permission_overrides"])
    assert services.project_detail(actor, project.pk)["trial_status"] is None
    assert services.projects(actor)["items"][0]["trial_status"] is None
    with pytest.raises(PermissionDenied):
        services.trial_detail(actor, project.pk)


@pytest.mark.django_db
def test_member_sees_only_assigned_projects_without_unlocking_the_iam_financial_path(settings):
    from modules.annotation.use_cases.access import project_for_actor

    activate_granular_permissions()
    actor, member = create_ready_actor(settings, suffix="project-member")
    _, manager = create_ready_actor(settings, suffix="project-owner")
    customer = Customer.objects.create(customer_name="Member scope")
    assigned, other = [
        Project.objects.create(
            project_code=f"SCOPE-{label}",
            project_name=label,
            customer=customer,
            pm=manager,
            is_legacy=False,
            project_origin="HISTORICAL_IMPORT",
            historical_import_metadata={"raw": "old invoice 93931"},
            management_document_url="https://example.invalid/restricted-ledger",
        )
        for label in ("Assigned", "Unassigned")
    ]
    assigned.role_assignments.create(role="QA", person=member)
    page = services.projects(actor)
    assert [row["project_id"] for row in page["items"]] == [assigned.pk]
    detail = services.project_detail(actor, assigned.pk)
    assert "project_read" in detail["member_actions"]
    assert detail["historical_import_metadata"] == {}
    assert detail["management_document_url"] == ""
    assert detail["can_manage_member_permissions"] is False
    with pytest.raises((PermissionDenied, Http404)):
        services.project_detail(actor, other.pk)
    # Other domains using this entry point must explicitly opt in and project data.
    with pytest.raises((PermissionDenied, Http404)):
        project_for_actor(actor, assigned.pk)


@pytest.mark.django_db
def test_archived_skeleton_does_not_expose_member_info_or_delegation(settings):
    from modules.annotation.use_cases.member_permissions import member_project_ids

    activate_granular_permissions()
    qa, member = create_ready_actor(settings, suffix="archive-member")
    pm, owner = create_ready_actor(settings, suffix="archive-pm")
    archived = Project.objects.create(
        project_code="ARCHIVE",
        project_name="Legacy skeleton",
        pm=owner,
        customer=Customer.objects.create(customer_name="Archived customer"),
        is_legacy=True,
    )
    archived.role_assignments.create(person=member, role="QA")
    assert archived.pk not in member_project_ids(qa, "project_read")
    with pytest.raises((PermissionDenied, Http404)):
        services.project_member_permissions(pm, archived.pk)


@pytest.mark.django_db
def test_subproject_membership_does_not_disclose_or_search_unassigned_parent(settings):
    activate_granular_permissions()
    user, qa = create_ready_actor(settings, suffix="child-qa")
    _, owner = create_ready_actor(settings, suffix="child-owner")
    customer = Customer.objects.create(customer_name="Child tests")
    parent = Project.objects.create(
        project_code="PARENT",
        project_name="Private parent",
        customer=customer,
        pm=owner,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
    )
    child = Project.objects.create(
        project_code="CHILD",
        project_name="Child",
        customer=customer,
        pm=owner,
        project_type="SUBPROJECT",
        parent=parent,
        is_legacy=False,
    )
    child.role_assignments.create(person=qa, role="QA")
    assert services.project_detail(user, child.pk)["parent"] is None
    assert services.projects(user, search=parent.project_name)["count"] == 0
    parent.role_assignments.create(person=qa, role="QA")
    assert services.project_detail(user, child.pk)["parent"]["project_id"] == parent.pk
    assert services.projects(user, search=parent.project_name)["count"] == 2


@pytest.mark.django_db
def test_member_project_detail_sub_reads_honor_membership_and_action_grants(settings):
    activate_granular_permissions()
    qa, member = create_ready_actor(settings, suffix="detail-qa")
    _, owner = create_ready_actor(settings, suffix="detail-pm")
    grant_operation(member, "annotation.view_project", "self")
    customer = Customer.objects.create(customer_name="Detail member scope")
    assigned = Project.objects.create(
        project_code="MEMBER-ASSIGNED",
        project_name="Assigned detail project",
        customer=customer,
        pm=owner,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
    )
    unassigned = Project.objects.create(
        project_code="MEMBER-UNASSIGNED",
        project_name="Unassigned detail project",
        customer=customer,
        pm=owner,
        project_origin="HISTORICAL_IMPORT",
        is_legacy=False,
    )
    role = assigned.role_assignments.create(role="QA", person=member)

    assert services.external_people_reconcile_capabilities(qa, assigned.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": False,
    }
    assert services.member_progress(qa, assigned.pk, "recruitment") == {"count": 0, "items": []}
    assert services.execution_recruitment_demands(qa, assigned.pk) == []

    for read in (
        lambda: services.external_people_reconcile_capabilities(qa, unassigned.pk),
        lambda: services.execution_recruitment_demands(qa, unassigned.pk),
    ):
        with pytest.raises(Http404):
            read()

    role.permission_overrides = {"recruitment_read": False}
    role.save(update_fields=["permission_overrides"])
    assert services.external_people_reconcile_capabilities(qa, assigned.pk) == {
        "can_reconcile": False,
        "can_submit_part_time_exception": False,
    }
    with pytest.raises(PermissionDenied):
        services.member_progress(qa, assigned.pk, "recruitment")
    with pytest.raises(PermissionDenied):
        services.execution_recruitment_demands(qa, assigned.pk)
    grant_operation(member, "annotation.view_project", "all")
    assert services.execution_recruitment_demands(qa, assigned.pk) == []
