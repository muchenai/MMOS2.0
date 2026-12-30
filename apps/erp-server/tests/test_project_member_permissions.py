import pytest
from django.test import Client
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation.models import Customer, Project, ProjectRoleAssignment
from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity

pytestmark = pytest.mark.django_db
BUSINESS_READS = {
    "project_read",
    "trial_read",
    "weekly_read",
    "output_read",
    "acceptance_read",
    "recruitment_read",
    "signing_read",
    "monthly_attendance_read",
}


def signed_in(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


@pytest.fixture
def roster(settings):
    activate_granular_permissions()
    pm, pa, qa, outsider = [
        create_ready_actor(settings, suffix="member-" + key)
        for key in ("pm", "pa", "qa", "outsider")
    ]
    customer = Customer.objects.create(customer_name="项目成员授权客户")
    project = Project.objects.create(
        project_code="MEMBER-1",
        project_name="成员项目一",
        pm=pm[1],
        customer=customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    project.role_assignments.create(person=pa[1], role="PA")
    project.role_assignments.create(person=qa[1], role="QA")
    url = f"/api/v1/annotation-projects/projects/{project.pk}/member-permissions"
    return project, url, pm, pa, qa, outsider


def put(client, url, version, *, pa=(), qa=(), overrides=()):
    return client.put(
        url,
        {
            "version": version,
            "defaults": {"PA": list(pa), "QA": list(qa)},
            "members": [
                {"person_id": person.pk, "overrides": values} for person, values in overrides
            ],
        },
        content_type="application/json",
    )


def test_member_defaults_and_qa_delegation_follow_current_pm_ceiling(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, qa, _ = roster
    writes = {
        "management_link",
        "output_config",
        "trial_review",
        "training_assess",
        "acceptance",
        "recruitment",
    }
    for key in writes | {"invoice"}:
        grant_operation(pm[1], "annotation.delegate_project_member_" + key, "self")
    assert member_keys(pa[0], project) == BUSINESS_READS | writes | {"invoice"}
    assert member_keys(qa[0], project) == BUSINESS_READS | {"invoice"}
    client = signed_in(pm[0])
    saved = put(client, url, project.version, qa=["management_link", "invoice"])
    assert saved.status_code == 200
    assert member_keys(qa[0], project) == {"project_read", "management_link", "invoice"}
    assert put(client, url, saved.json()["version"], qa=["receipt"]).status_code == 403
    assert member_keys(qa[0], project) == {"project_read", "management_link", "invoice"}


def test_historical_trial_grants_are_neither_exposed_nor_reusable(roster):
    project, url, pm, pa, _, _ = roster
    project.member_permission_defaults = {"PA": ["trial_pass", "trial_review"], "QA": []}
    project.save(update_fields=["member_permission_defaults"])
    project.role_assignments.filter(person=pa[1]).update(
        permission_overrides={"trial_fail": True, "weekly_read": False}
    )
    editor = signed_in(pm[0])
    data = editor.get(url).json()
    assert data["defaults"] == {"PA": ["project_read", "trial_review"], "QA": ["project_read"]}
    assert not {"trial_pass", "trial_fail"} & {a["key"] for a in data["actions"]}
    assert next(m for m in data["members"] if m["person_id"] == pa[1].pk)["overrides"] == {
        "weekly_read": False,
    }
    assert put(editor, url, data["version"], pa=["trial_pass"]).status_code == 422
    assert (
        put(editor, url, data["version"], overrides=[(pa[1], {"trial_fail": True})]).status_code
        == 422
    )


def test_dual_role_personal_denial_beats_both_defaults_and_can_be_reset(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, qa, _ = roster
    project.role_assignments.create(person=pa[1], role="QA")
    grant_operation(pm[1], "annotation.delegate_project_member_management_link", "self")
    client = signed_in(pm[0])
    roles = {"pa": ["management_link"], "qa": ["management_link"]}
    saved = put(
        client,
        url,
        project.version,
        **roles,
        overrides=[(pa[1], {"management_link": False})],
    )
    assert saved.status_code == 200
    assert "management_link" not in member_keys(pa[0], project)
    assert "management_link" in member_keys(qa[0], project)
    restored = put(client, url, saved.json()["version"], **roles, overrides=[(pa[1], {})])
    assert restored.status_code == 200
    assert "management_link" in member_keys(pa[0], project)
    assert not project.role_assignments.exclude(permission_overrides={}).exists()


def test_editing_one_member_preserves_unmentioned_personal_exceptions(roster):
    project, url, pm, pa, qa, _ = roster
    editor = signed_in(pm[0])
    first = put(editor, url, project.version, overrides=[(pa[1], {"weekly_read": False})])
    second = put(editor, url, first.json()["version"], overrides=[(qa[1], {"trial_read": True})])
    assert {row["person_id"]: row["overrides"] for row in second.json()["members"]} == {
        pa[1].pk: {"weekly_read": False},
        qa[1].pk: {"trial_read": True},
    }


def test_personal_enable_under_company_denial_cannot_be_saved_for_later(roster):
    project, url, pm, _, qa, _ = roster
    grant_operation(pm[1], "annotation.delegate_project_member_management_link", "self")
    deny = grant_operation(qa[1], "annotation.edit_project_basics", "all", effect="deny")
    editor = signed_in(pm[0])
    denied = put(editor, url, project.version, overrides=[(qa[1], {"management_link": True})])
    assert denied.status_code == 403
    deny.delete()
    assert project.role_assignments.get(person=qa[1]).permission_overrides == {}
    assert editor.get(url).json()["version"] == project.version
    assert not BusinessOperation.objects.filter(
        action="project.member_permissions_updated"
    ).exists()


def test_current_pm_sees_only_current_roster_and_separate_delegation_ceiling(roster):
    project, url, pm, pa, qa, outsider = roster
    grant_operation(pm[1], "annotation.view_operating_cost", "all")
    response = signed_in(pm[0]).get(url)
    assert response.status_code == 200
    data = response.json()
    assert data["version"] == project.version
    assert {role: set(keys) for role, keys in data["defaults"].items()} == {
        "PA": BUSINESS_READS,
        "QA": BUSINESS_READS,
    }
    assert not next(action for action in data["actions"] if action["key"] == "cost")["delegable"]
    assert {m["person_id"]: set(m["effective"]) for m in data["members"]} == {
        pa[1].pk: BUSINESS_READS,
        qa[1].pk: BUSINESS_READS,
    }
    grant_operation(outsider[1], "annotation.view_project", "all")
    assert signed_in(outsider[0]).get(url).status_code == 403
    assert put(signed_in(qa[0]), url, project.version).status_code == 403


def test_preview_shows_independent_operating_reads_above_project_membership(roster):
    _, url, pm, _, qa, _ = roster
    for code in (
        "view_operating_reports",
        "view_operating_value",
        "view_operating_cost",
        "view_operating_profit",
    ):
        grant_operation(qa[1], "annotation." + code)
    editor = signed_in(pm[0])

    def preview():
        response = editor.get(url)
        assert response.status_code == 200
        person = next(row for row in response.json()["members"] if row["person_id"] == qa[1].pk)
        return set(person["independent"])

    assert preview() == {"weekly_read", "quote", "value", "cost", "profit", "invoice", "receipt"}
    for code in ("view_quotation", "view_settlement_receipt", "view_operating_cost"):
        grant_operation(qa[1], "annotation." + code, effect="deny")
    assert preview() == {"weekly_read", "value", "profit", "invoice"}
    grant_operation(qa[1], "annotation.view_operating_finance", effect="deny")
    assert not preview()


def test_preview_shows_independent_project_summary_and_output_read_scopes(roster):
    _, url, pm, pa, qa, _ = roster
    for code in ("view_project", "view_acceptance", "view_trial", "view_settlement_summary"):
        grant_operation(qa[1], "annotation." + code)
    grant_operation(pa[1], "annotation.view_project_output")
    grant_operation(qa[1], "annotation.view_project_output", "self")
    members = signed_in(pm[0]).get(url).json()["members"]
    reads = {row["person_id"]: set(row["independent"]) for row in members}
    assert reads[qa[1].pk] == {
        "project_read",
        "trial_read",
        "acceptance_read",
        "invoice",
        "receipt",
    }
    assert reads[pa[1].pk] == {"output_read"}


def test_v2_financial_sources_respect_field_denials_in_the_editor(roster):
    project, url, pm, _, qa, _ = roster
    Project.objects.filter(pk=project.pk).update(commercial_workflow_version=2)
    for code in ("view_project", "view_settlement_summary", "view_settlement_receipt"):
        grant_operation(qa[1], "annotation." + code)
    editor = signed_in(pm[0])

    def preview():
        rows = editor.get(url).json()["members"]
        return set(next(row["independent"] for row in rows if row["person_id"] == qa[1].pk))

    assert preview() == {"project_read", "quote", "invoice", "receipt"}
    for code in ("view_quotation", "view_settlement_invoice"):
        grant_operation(qa[1], "annotation." + code, effect="deny")
    assert preview() == {"project_read", "receipt"}


def test_preview_distinguishes_own_recruitment_and_manager_access(roster, settings):
    from django.utils import timezone

    from modules.hr.models import RecruitmentRequest

    project, url, pm, pa, qa, _ = roster
    grant_operation(pa[1], "hr.view_recruitment_requests", "self")
    grant_operation(qa[1], "hr.view_recruitment_requests", "all")
    qa[1].employment_status = "EMPLOYED"
    qa[1].save(update_fields=["employment_status"])
    settings.RECRUITMENT_MANAGER_POSITION_ID = 999999
    editor = signed_in(pm[0])

    def readers():
        return {
            row["person_id"]
            for row in editor.get(url).json()["members"]
            if "recruitment_read" in row["independent"]
        }

    assert readers() == {qa[1].pk}
    now = timezone.now()
    RecruitmentRequest.objects.create(
        applicant=pa[0],
        applicant_person=pa[1],
        department_id=pa[1].organization_id,
        position_id=pa[1].position_id,
        project=project,
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=now.date(),
        idempotency_key="preview",
        submitted_at=now,
        latest_submitted_at=now,
    )
    assert readers() == {qa[1].pk, pa[1].pk}
    grant_operation(pa[1], "hr.view_recruitment_requests", "self", effect="deny")
    assert readers() == {qa[1].pk}


def test_defaults_overrides_and_audit_stay_project_local_and_versioned(roster):
    from modules.annotation.use_cases import member_permissions

    project, url, pm, pa, qa, _ = roster
    second = Project.objects.create(
        project_code="MEMBER-2",
        project_name="成员项目二",
        pm=pm[1],
        customer=project.customer,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    second.role_assignments.create(person=pa[1], role="QA")
    for key in ("trial_review", "value", "receipt"):
        grant_operation(pm[1], "annotation.delegate_project_member_" + key, "self")
    editor = signed_in(pm[0])
    response = put(
        editor,
        url,
        project.version,
        pa=["trial_review", "value"],
        overrides=[(pa[1], {"value": False}), (qa[1], {"receipt": True})],
    )
    assert response.status_code == 200, response.content
    assert {m["person_id"]: set(m["effective"]) for m in response.json()["members"]} == {
        pa[1].pk: {"project_read", "trial_review"},
        qa[1].pk: {"project_read", "receipt"},
    }
    assert member_permissions.member_project_ids(qa[0], "receipt") == {project.pk}
    assert member_permissions.member_permissions_by_project(pa[0]) == {
        project.pk: {"project_read", "trial_review"},
        second.pk: BUSINESS_READS | {"value", "receipt"},
    }
    assert not member_permissions.member_allows(pa[0], project, "trial_fail")
    assert put(editor, url, project.version).status_code == 409
    event = BusinessOperation.objects.get(action="project.member_permissions_updated")
    assert event.actor_id == pm[0].pk and str(event.object_id) == str(project.pk)
    assert event.after["version"] == response.json()["version"]
    assert event.before["defaults"] != event.after["defaults"]


def test_retired_actions_foreign_members_and_excess_ceiling_reject_atomically(roster):
    project, url, pm, pa, qa, outsider = roster
    editor = signed_in(pm[0])
    for key in ("trial_review", "quote"):
        grant_operation(pm[1], "annotation.delegate_project_member_" + key, "self")
    for invalid in [
        {"qa": ["trial_pass"]},
        {"qa": ["trial_fail"]},
        {"overrides": [(qa[1], {"trial_fail": True})]},
        {"overrides": [(outsider[1], {"quote": True})]},
        {"overrides": [(pa[1], {"quote": True}), (pa[1], {"quote": False})]},
        {"pa": ["unknown"]},
    ]:
        assert put(editor, url, project.version, **invalid).status_code == 422
    assert put(editor, url, project.version, pa=["cost"]).status_code == 403
    project.refresh_from_db()
    assert project.version == 1
    assert not BusinessOperation.objects.filter(
        action="project.member_permissions_updated"
    ).exists()


def test_removal_rejoin_transfer_and_recipient_explicit_deny_take_immediate_effect(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, qa, next_pm = roster
    grant_operation(pm[1], "annotation.delegate_project_member_cost", "self")
    assert (
        put(
            signed_in(pm[0]), url, project.version, pa=["cost"], overrides=[(qa[1], {"cost": True})]
        ).status_code
        == 200
    )
    assert member_keys(qa[0], project) == {"project_read", "cost"}
    veto = grant_operation(qa[1], "annotation.view_operating_cost", "all", effect="deny")
    assert member_keys(qa[0], project) == {"project_read"}
    veto.delete()
    ProjectRoleAssignment.objects.filter(project=project, person=qa[1]).delete()
    assert member_keys(qa[0], project) == set()
    project.role_assignments.create(person=qa[1], role="QA")
    assert member_keys(qa[0], project) == {"project_read"}
    assert member_keys(pa[0], project) == {"project_read", "cost"}
    Project.objects.filter(pk=project.pk).update(pm=next_pm[1])
    assert member_keys(pa[0], project) == {"project_read"}
    assert signed_in(pm[0]).get(url).status_code == 403
    assert signed_in(next_pm[0]).get(url).status_code == 200
    grant_operation(next_pm[1], "annotation.delegate_project_member_cost", "self")
    assert member_keys(pa[0], project) == {"project_read", "cost"}
    grant_operation(pa[1], "annotation.view_project", "all", effect="deny")
    assert member_keys(pa[0], project) == set()


def test_permission_edits_preserve_business_snapshot_versions_and_reject_stale_roster(roster):
    from django.db.models import F

    project, url, pm, *_ = roster
    editor = signed_in(pm[0])
    before = Project.objects.values("version", "updated_at").get(pk=project.pk)
    first = put(editor, url, project.version, qa=["weekly_read"])
    assert first.status_code == 200
    fresh_version = first.json()["version"]
    assert fresh_version > project.version
    assert Project.objects.values("version", "updated_at").get(pk=project.pk) == before
    Project.objects.filter(pk=project.pk).update(version=F("version") + 1)
    assert put(editor, url, fresh_version).status_code == 409


def test_unconfigured_pa_amounts_follow_company_ceiling_until_pm_saves_exact_defaults(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, qa, _ = roster
    grant_operation(pm[1], "annotation.delegate_project_member_quote", "self")
    assert member_keys(pa[0], project) == BUSINESS_READS | {"quote"}
    assert member_keys(qa[0], project) == BUSINESS_READS | {"quote"}
    response = put(signed_in(pm[0]), url, project.version, qa=["weekly_read"], pa=["output_read"])
    assert response.status_code == 200
    grant_operation(pm[1], "annotation.delegate_project_member_cost", "self")
    assert member_keys(pa[0], project) == {"project_read", "output_read"}
    assert member_keys(qa[0], project) == {"project_read", "weekly_read"}


def test_dual_role_override_survives_only_while_at_least_one_authorized_role_remains(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, _, _ = roster
    project.role_assignments.create(person=pa[1], role="QA")
    for key in ("receipt", "trial_review"):
        grant_operation(pm[1], "annotation.delegate_project_member_" + key, "self")
    saved = put(
        signed_in(pm[0]),
        url,
        project.version,
        overrides=[(pa[1], {"trial_review": True, "receipt": True})],
    )
    assert saved.status_code == 200
    assert member_keys(pa[0], project) == {"project_read", "trial_review", "receipt"}
    project.role_assignments.filter(role="PA", person=pa[1]).delete()
    assert member_keys(pa[0], project) == {"project_read", "trial_review", "receipt"}
    project.role_assignments.filter(person=pa[1]).delete()
    project.role_assignments.create(person=pa[1], role="QA")
    assert member_keys(pa[0], project) == {"project_read"}


def test_denying_pm_action_and_disabling_member_account_revoke_existing_member_access(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, _, qa, _ = roster
    grant_operation(pm[1], "annotation.delegate_project_member_invoice", "self")
    assert (
        put(
            signed_in(pm[0]),
            url,
            project.version,
            overrides=[(qa[1], {"invoice": True})],
        ).status_code
        == 200
    )
    assert member_keys(qa[0], project) == {"project_read", "invoice"}
    grant_operation(pm[1], "annotation.view_settlement_invoice", "self", effect="deny")
    assert member_keys(qa[0], project) == {"project_read"}
    FeishuIdentity.objects.filter(user=qa[0]).update(is_active=False)
    assert not member_keys(qa[0], project)


def test_pm_can_edit_remaining_items_without_regranting_revoked_saved_items(roster):
    project, url, pm, pa, qa, _ = roster
    editor = signed_in(pm[0])
    grant = grant_operation(pm[1], "annotation.delegate_project_member_quote", "self")
    saved = put(editor, url, project.version, pa=["quote"], overrides=[(qa[1], {"quote": True})])
    assert saved.status_code == 200
    grant.delete()
    defaults = put(
        editor,
        url,
        saved.json()["version"],
        pa=["quote", "weekly_read"],
        overrides=[(qa[1], {"quote": True})],
    )
    assert defaults.status_code == 200
    assert {m["person_id"]: set(m["effective"]) for m in defaults.json()["members"]} == {
        pa[1].pk: {"project_read", "weekly_read"},
        qa[1].pk: {"project_read"},
    }
    assert (
        put(
            editor, url, defaults.json()["version"], overrides=[(pa[1], {"quote": True})]
        ).status_code
        == 403
    )


def test_section_company_veto_also_protects_forms_exposed_by_delegated_write(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, _, _ = roster
    grant_operation(pm[1], "annotation.delegate_project_member_trial_review", "self")
    saved = put(signed_in(pm[0]), url, project.version, pa=["trial_read", "trial_review"])
    assert saved.status_code == 200
    grant_operation(pa[1], "annotation.view_trial", "all", effect="deny")
    assert member_keys(pa[0], project) == {"project_read"}


@pytest.mark.parametrize(
    "key,code,scope",
    [
        ("output_config", "annotation.manage_project_output_configuration", "self"),
        ("output_config", "annotation.view_project_output_configuration", "self"),
        ("recruitment", "hr.submit_recruitment_request", "self"),
        ("recruitment", "hr.view_recruitment_requests", "self"),
        ("acceptance", "annotation.withdraw_acceptance", "all"),
    ],
)
def test_write_veto_uses_ownership_of_the_underlying_operation(roster, key, code, scope):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, url, pm, pa, _, _ = roster
    grant_operation(pm[1], "annotation.delegate_project_member_" + key, "self")
    assert put(signed_in(pm[0]), url, project.version, pa=[key]).status_code == 200
    assert key in member_keys(pa[0], project)
    grant_operation(pa[1], code, scope, effect="deny")
    assert key not in member_keys(pa[0], project)


def test_recruitment_progress_uses_applicant_ownership_for_row_level_self_deny(roster):
    from modules.annotation.use_cases.member_permissions import member_keys

    project, _, pm, *_ = roster
    project.role_assignments.create(person=pm[1], role="PA")
    grant_operation(pm[1], "hr.view_recruitment_requests", "self", effect="deny")
    assert "recruitment_read" in member_keys(pm[0], project)
    grant_operation(pm[1], "hr.view_recruitment_requests", "all", effect="deny")
    assert "recruitment_read" not in member_keys(pm[0], project)


def test_legacy_mode_does_not_apply_project_member_delegation(roster):
    from modules.annotation.use_cases.member_permissions import member_permissions_by_project
    from modules.iam.models import BusinessPermissionCutover

    _, url, pm, pa, _, _ = roster
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    assert not member_permissions_by_project(pa[0])
    assert signed_in(pm[0]).get(url).status_code == 403
