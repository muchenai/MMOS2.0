"""Real-service regressions for independent actions and current object scopes."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import attach_company_fixture

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.annotation.models import (
    Customer,
    Project,
    ProjectInitiationRequest,
    ProjectRequirement,
    ProjectTrial,
)
from modules.approval import services as approvals
from modules.audit.models import BusinessOperation
from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy, RoleProfile

pytestmark = pytest.mark.django_db

# Annotation operations registered by feature work after the frozen settlement catalogue.
LATER_ANNOTATION_CODES = frozenset(
    f"annotation.{code}"
    for code in (
        # 8c15158d customer company subjects and project company attribution
        "change_project_company",
        "reconcile_customer_companies",
        # e99c09ce PMO billing applications
        "manage_billing_applications",
        # 78094087 audited company cash balance
        "confirm_cash_opening",
        "correct_cash_entry",
        "correct_cash_opening",
        "reconcile_cash_balance",
        "review_cash_history",
        "view_cash_balance",
        # 25a03ffa / 42578cb0 bank accounts, statement imports and openings
        "cancel_bank_imports",
        "confirm_bank_opening",
        "import_bank_statements",
        "manage_bank_accounts",
        "manage_bank_transfers",
        "manage_banks",
        "match_bank_statements",
        "post_bank_statements",
        "reconcile_bank_accounts",
        "view_bank_accounts",
        "view_bank_sources",
        # 8be32793 part-time settlements
        "link_part_time_settlement_person",
        "reveal_part_time_identity",
        "view_part_time_settlements_all",
        # 81e650c2 per-project PA/QA delegation
        "delegate_project_member_acceptance",
        "delegate_project_member_cost",
        "delegate_project_member_invoice",
        "delegate_project_member_output_config",
        "delegate_project_member_profit",
        "delegate_project_member_quote",
        "delegate_project_member_receipt",
        "delegate_project_member_recruitment",
        "delegate_project_member_training_assess",
        "delegate_project_member_management_link",
        "delegate_project_member_trial_review",
        "delegate_project_member_value",
        # f95de4ca personnel scheduling
        "change_personnel_schedule",
        "confirm_personnel_schedule",
        "extract_personnel_schedule",
        "leave_personnel_schedule",
        "read_personnel_schedule",
        "recheck_personnel_schedule",
        "release_personnel_schedule",
        "request_personnel_schedule",
        "return_personnel_schedule",
        # project personnel cost details
        "view_project_cost_details",
        "close_project_manually",
    )
)


@pytest.mark.parametrize(
    ("actions", "expected"),
    [
        (("return_application",), (False, True)),
        (("approve_application",), (True, False)),
        ((), (False, False)),
    ],
)
def test_todo_application_output_preserves_independent_review_flags(ctx, actions, expected):
    from modules.approval.schemas import ApprovalApplicationOut

    reviewer(ctx, *actions)
    submitted(ctx)
    output = ApprovalApplicationOut.model_validate(
        services.application_detail(ctx.other, ctx.application.pk)
    )
    assert (output.can_approve, output.can_return) == expected


def test_todo_application_output_preserves_legacy_superuser_review(ctx):
    from modules.approval.schemas import ApprovalApplicationOut
    from modules.iam.models import BusinessPermissionCutover

    submitted(ctx)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    ctx.other.is_superuser = True
    ctx.other.save(update_fields=["is_superuser"])
    output = ApprovalApplicationOut.model_validate(
        services.application_detail(ctx.other, ctx.application.pk)
    )
    assert output.can_approve is True
    assert output.can_return is True


@pytest.fixture
def ctx(settings):
    from django.contrib.contenttypes.models import ContentType

    # Restore migration-only registrations after transactional migration tests;
    # registration alone does not authorize either synthetic actor.
    for codename in ("view_project_notifications", "manage_project_output_configuration"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(Project),
            codename=codename,
            defaults={"name": codename},
        )
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    other, other_person = create_ready_actor(settings, suffix="other")
    attach_company_fixture(person)
    attach_company_fixture(other_person)
    customer = Customer.objects.create(
        customer_code="GC", customer_name="客户", project_prefix="GC"
    )
    requirement = ProjectRequirement.objects.create(
        name="需求",
        customer=customer,
        is_legacy=False,
        status="AVAILABLE",
        business_type="文本",
        pricing_method="计件",
        source_text="private body",
    )
    project = Project.objects.create(
        project_name="项目",
        project_code="GP",
        customer=customer,
        requirement=requirement,
        pm=person,
        is_legacy=False,
        status="TRIAL",
    )
    application = ProjectInitiationRequest.objects.create(
        actor=actor,
        responsible_pm=person,
        requirement=requirement,
        idempotency_key="draft",
        snapshot={
            "project_name": "待立项项目",
            "customer_id": customer.pk,
            "task_type": "文本",
            "start_date": "2026-10-01",
        },
        status="EDITING",
    )
    trial = ProjectTrial.objects.create(
        project=project, status="IN_PROGRESS", started_at=timezone.now()
    )
    return SimpleNamespace(
        actor=actor,
        person=person,
        other=other,
        other_person=other_person,
        customer=customer,
        requirement=requirement,
        project=project,
        application=application,
        trial=trial,
    )


def grant(ctx, *codes, person=None, scope="all"):
    for code in codes:
        grant_operation(person or ctx.person, "annotation." + code, scope)


def old_manager(actor):
    actor.user_permissions.add(Permission.objects.get(codename="manage_all_projects"))


def reviewer(ctx, *actions):
    role = RoleProfile.objects.create(group=Group.objects.create(name="review-policy"))
    ProjectAuthorizationPolicy.objects.create(
        pk=1, department=ctx.other_person.organization, role=role
    )
    AuthorizationBinding.objects.create(
        role=role, person=ctx.other_person, target_type="person", reason="test"
    )
    grant(ctx, "view_application", *actions, person=ctx.other_person)


def submitted(ctx):
    ctx.application.status = "SUBMITTED"
    ctx.application.details = {"submissions": [{"round": 1}]}
    ctx.application.save()
    ctx.requirement.status = "CLAIMING"
    ctx.requirement.save()
    return approvals.open_project_task(
        application_id=ctx.application.pk,
        initiator_id=ctx.actor.pk,
        round=1,
        snapshot=ctx.application.snapshot,
    )


def test_viewer_cannot_claim_from_old_manage_permission(ctx):
    old_manager(ctx.actor)
    grant(ctx, "view_project", "view_available_requirements", "view_application")
    with pytest.raises(PermissionDenied):
        services.claim_requirement(
            ctx.actor, ctx.requirement.pk, {"version": 1, "idempotency_key": "claim"}
        )
    ctx.requirement.refresh_from_db()
    assert ctx.requirement.status == "AVAILABLE"


def test_mixed_patch_is_atomic_and_progress_alone_succeeds(ctx):
    old_manager(ctx.actor)
    grant(ctx, "view_project", "update_project_progress")
    count = BusinessOperation.objects.count()
    with pytest.raises(PermissionDenied):
        services.update_project(
            ctx.actor, ctx.project.pk, {"version": 1, "remarks": "allowed", "terminal": "denied"}
        )
    ctx.project.refresh_from_db()
    assert (ctx.project.remarks, ctx.project.terminal, ctx.project.version) == ("", "", 1)
    assert BusinessOperation.objects.count() == count
    # An unchanged prohibited field still makes the whole request invalid.
    with pytest.raises(PermissionDenied):
        services.update_project(
            ctx.actor, ctx.project.pk, {"version": 1, "remarks": "allowed", "project_name": "项目"}
        )
    assert BusinessOperation.objects.count() == count
    result = services.update_project(
        ctx.actor, ctx.project.pk, {"version": 1, "remarks": "allowed"}
    )
    assert result["remarks"] == "allowed"


def test_basic_editor_needs_no_old_manage_or_progress(ctx):
    grant(ctx, "view_project", "edit_project_basics")
    result = services.update_project(ctx.actor, ctx.project.pk, {"version": 1, "terminal": "basis"})
    assert result["terminal"] == "basis"
    with pytest.raises(PermissionDenied):
        services.update_project(ctx.actor, ctx.project.pk, {"version": 2, "remarks": "denied"})


def test_current_personnel_selector_requires_exact_basics_action(ctx):
    ctx.person.person_type = "INTERNAL"
    ctx.person.employment_status = "EMPLOYED"
    ctx.person.save()
    grant(ctx, "view_project", "edit_project_basics")
    assert services.project_people_options(ctx.actor, ctx.project.pk)["count"] >= 1
    grant_operation(ctx.person, "annotation.edit_project_basics", "all", effect="deny")
    old_manager(ctx.actor)
    with pytest.raises(PermissionDenied):
        services.project_people_options(ctx.actor, ctx.project.pk)


def test_trial_summary_intersects_trial_scope_and_next_call_denial(ctx):
    grant(ctx, "view_project")
    assert services.trial_summary(ctx.actor)["in_progress"] == 0
    grant(ctx, "view_trial", scope="self")
    assert services.trial_summary(ctx.actor)["in_progress"] == 1
    grant_operation(ctx.person, "annotation.view_trial", "self", effect="deny")
    assert services.trial_summary(ctx.actor)["in_progress"] == 0


def test_current_basics_and_personnel_mixed_progress_patch_remains_atomic(ctx):
    ctx.other_person.person_type = "INTERNAL"
    ctx.other_person.employment_status = "EMPLOYED"
    ctx.other_person.save()
    grant(ctx, "view_project", "update_project_progress")
    before = BusinessOperation.objects.count()
    with pytest.raises(PermissionDenied):
        services.update_project(
            ctx.actor,
            ctx.project.pk,
            {
                "version": 1,
                "remarks": "progress",
                "terminal": "new",
                "pa_ids": [ctx.other_person.pk],
            },
        )
    ctx.project.refresh_from_db()
    assert (
        ctx.project.remarks,
        ctx.project.terminal,
        list(ctx.project.role_assignments.all()),
        ctx.project.version,
    ) == (
        "",
        "",
        [],
        1,
    )
    assert BusinessOperation.objects.count() == before
    grant(ctx, "edit_project_basics")
    result = services.update_project(
        ctx.actor,
        ctx.project.pk,
        {
            "version": 1,
            "remarks": "progress",
            "terminal": "new",
            "pa_ids": [ctx.other_person.pk],
        },
    )
    assert (result["terminal"], result["pa_ids"], result["remarks"]) == (
        "new",
        [ctx.other_person.pk],
        "progress",
    )


def test_project_detail_survives_history_denial_and_snapshot_is_redacted(ctx):
    grant(ctx, "view_project")
    ctx.application.project = ctx.project
    ctx.application.save()
    assert services.project_detail(ctx.actor, ctx.project.pk)["can_view_history"] is False
    with pytest.raises(PermissionDenied):
        services.project_history(ctx.actor, ctx.project.pk)
    grant(ctx, "view_project_history")
    assert services.project_history(ctx.actor, ctx.project.pk)["application"] is None


def test_list_milestones_require_history_action_and_recheck_denial(ctx):
    from modules.annotation.models import ProjectStatusHistory

    ProjectStatusHistory.objects.create(
        project=ctx.project,
        from_status="WAITING_TRIAL",
        to_status="TRIAL",
        changed_by_id=ctx.actor.pk,
    )
    grant(ctx, "view_project")
    assert services.projects(ctx.actor)["items"][0]["stage_history"] == []
    grant(ctx, "view_project_history", scope="self")
    assert len(services.projects(ctx.actor)["items"][0]["stage_history"]) == 1
    grant_operation(ctx.person, "annotation.view_project_history", "self", effect="deny")
    assert services.projects(ctx.actor)["items"][0]["stage_history"] == []
    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    old_manager(ctx.actor)
    assert len(services.projects(ctx.actor)["items"][0]["stage_history"]) == 1


def test_available_only_reader_cannot_read_drafts_or_raw_body(ctx):
    old_manager(ctx.actor)
    grant(ctx, "view_available_requirements")
    assert services.requirement_detail(ctx.actor, ctx.requirement.pk).source_text == ""
    ctx.requirement.status = "DRAFT"
    ctx.requirement.save()
    assert services.requirements(ctx.actor)["count"] == 0
    with pytest.raises(Http404):
        services.requirement_detail(ctx.actor, ctx.requirement.pk)


@pytest.mark.parametrize("action", ["save", "submit", "withdraw", "force"])
def test_application_read_and_old_management_do_not_grant_actions(ctx, action):
    old_manager(ctx.actor)
    grant(ctx, "view_application")
    fn = {
        "save": services.save_application,
        "submit": services.submit_application,
        "withdraw": services.withdraw_application,
        "force": services.force_withdraw_application,
    }[action]
    with pytest.raises(PermissionDenied):
        fn(
            ctx.actor,
            ctx.application.pk,
            {
                "version": 1,
                **(
                    {"project_name": "new"}
                    if action == "save"
                    else {"reason": "reason"}
                    if action in {"withdraw", "force"}
                    else {}
                ),
            },
        )


def test_application_editor_with_no_project_view_can_edit_own(ctx):
    grant(ctx, "view_application", "edit_application")
    result = services.save_application(
        ctx.actor, ctx.application.pk, {"version": 1, "project_name": "changed"}
    )
    assert result["snapshot"]["project_name"] == "changed"
    grant(ctx, "view_application", "edit_application", person=ctx.other_person)
    with pytest.raises(PermissionDenied):
        services.save_application(
            ctx.other, ctx.application.pk, {"version": 2, "project_name": "takeover"}
        )


def test_qualified_application_only_reviewer_can_return_but_cannot_approve(ctx):
    reviewer(ctx, "return_application")
    task = submitted(ctx)
    assert approvals.todo_count(ctx.other) == {"count": 1}
    detail = approvals.todo_detail(ctx.other, task.pk)
    assert detail["application"]["can_return"] is True
    assert detail["application"]["can_approve"] is False
    with pytest.raises(PermissionDenied):
        approvals.review_todo(
            ctx.other, task.pk, {"version": 1, "decision": "APPROVE", "reason": ""}
        )
    result = approvals.review_todo(
        ctx.other, task.pk, {"version": 1, "decision": "RETURN", "reason": "fix"}
    )
    assert result["status"] == "RETURNED"
    assert approvals.todos(ctx.other, tab="HANDLED")["count"] == 1
    grant_operation(ctx.other_person, "annotation.view_application", "all", effect="deny")
    assert approvals.todos(ctx.other, tab="HANDLED")["count"] == 0


def test_submission_requires_approve_reviewer_and_supports_application_only_reviewer(ctx):
    grant(ctx, "view_application", "submit_application")
    reviewer(ctx, "return_application")
    with pytest.raises(HttpError) as error:
        services.submit_application(ctx.actor, ctx.application.pk, {"version": 1})
    assert error.value.status_code == 409
    ctx.application.refresh_from_db()
    assert ctx.application.status == "EDITING"
    grant(ctx, "approve_application", person=ctx.other_person)
    assert (
        services.submit_application(ctx.actor, ctx.application.pk, {"version": 1})["status"]
        == "SUBMITTED"
    )


def test_trial_registration_requires_pmo_role_and_project_scoped_grants(ctx):
    grant(ctx, "view_project", "view_trial", "record_trial_result", "correct_trial_result")
    data = {"version": 1, "result": "SUCCESS"}
    detail = services.trial_detail(ctx.actor, ctx.project.pk)
    assert not detail["can_record_result"] and not detail["can_record_failure"]
    with pytest.raises(PermissionDenied):
        services.record_trial_result(ctx.actor, ctx.trial.pk, data)
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(
            ctx.actor, "trial.result", {"trial_id": ctx.trial.pk, **data}
        )

    reviewer(ctx, "view_project", "view_trial")
    with pytest.raises(PermissionDenied):
        services.record_trial_result(ctx.other, ctx.trial.pk, data)
    grant_record = grant_operation(ctx.other_person, "annotation.record_trial_result", "self")
    assert not services.trials(ctx.other)["items"][0]["can_record_result"]
    with pytest.raises(PermissionDenied):
        services.record_trial_result(ctx.other, ctx.trial.pk, data)
    grant_record.scope = "all"
    grant_record.save()
    assert services.trials(ctx.other)["items"][0]["can_record_result"]
    assert not services.capabilities(ctx.actor)["operations"]["annotation.record_trial_result"]
    assert services.capabilities(ctx.other)["operations"]["annotation.record_trial_result"]
    result = services.record_trial_result(ctx.other, ctx.trial.pk, data)
    assert result["result"] == "SUCCESS"
    assert ctx.trial.result_revisions.get().recorded_by_id == ctx.other.pk
    assert not services.trial_detail(ctx.actor, ctx.project.pk)["can_correct_result"]
    ctx.project.refresh_from_db()
    assert ctx.project.status == "WAITING_QUOTE"


def test_admin_without_pmo_assignment_cannot_register_trial(ctx):
    ctx.other.is_superuser = True
    ctx.other.save(update_fields=["is_superuser"])
    assert not services.trial_detail(ctx.other, ctx.project.pk)["can_record_result"]
    with pytest.raises(PermissionDenied):
        services.record_trial_result(ctx.other, ctx.trial.pk, {"version": 1, "result": "SUCCESS"})


def test_project_editor_cannot_read_trial_without_trial_view(ctx):
    old_manager(ctx.actor)
    grant(ctx, "view_project", "update_project_progress")
    with pytest.raises(PermissionDenied):
        services.trial_detail(ctx.actor, ctx.project.pk)
    assert services.project_detail(ctx.actor, ctx.project.pk)["can_view_trial"] is False
    grant(ctx, "view_trial", scope="self")
    assert services.project_detail(ctx.actor, ctx.project.pk)["can_view_trial"] is True


@pytest.mark.parametrize(
    ("flow_revision", "expected"),
    [(1, ("FAILED", "ENDED")), (7, ("RETROSPECTIVE", "RETROSPECTIVE"))],
)
def test_pmo_registers_failure_independently_of_retrospective_permission(
    ctx, flow_revision, expected
):
    ctx.project.flow_revision = flow_revision
    ctx.project.save(update_fields=["flow_revision"])
    if flow_revision == 7:
        from modules.annotation.models import ProjectOutputConfiguration

        # Revision 7 results require a validated output binding; keep only the
        # permission split under test as the missing prerequisite.
        ProjectOutputConfiguration.objects.create(
            project=ctx.project,
            updated_by=ctx.actor,
            source_status="CONFIGURED",
            logical_source_id="permission-source",
            version=1,
            validated_at=timezone.now(),
        )
    reviewer(ctx, "view_project", "view_trial", "record_trial_result")
    detail = services.trial_detail(ctx.other, ctx.project.pk)
    assert detail["can_record_result"] is True
    assert detail["can_record_failure"] is True
    assert services.trials(ctx.other)["items"][0]["can_record_failure"] is True
    payload = {
        "version": 1,
        "result": "FAILURE",
        "failure_reason": "failure",
        "retrospective_content": "review",
    }
    if flow_revision == 7:
        payload = {
            "version": 1,
            "result": "FAILURE",
            "failure_reason_code": "SELF_QUALITY_FAIL",
            "responsibility_code": "DELIVERY",
        }
    result = services.record_trial_result(ctx.other, ctx.trial.pk, payload)
    assert (result["status"], result["project_status"]) == expected
    assert not result["can_complete_retrospective"]


def test_correcting_to_failure_requires_review_permission_and_closes_project(ctx):
    reviewer(ctx, "view_project", "view_trial", "record_trial_result", "correct_trial_result")
    succeeded = services.record_trial_result(
        ctx.other, ctx.trial.pk, {"version": 1, "result": "SUCCESS"}
    )
    assert succeeded["can_correct_failure"] is False
    payload = {
        "version": succeeded["version"],
        "result": "FAILURE",
        "reason": "correction",
        "failure_reason": "failure",
        "retrospective_content": "review",
    }
    with pytest.raises(PermissionDenied):
        services.correct_trial_result(ctx.other, ctx.trial.pk, payload)
    grant(ctx, "complete_trial_retrospective", person=ctx.other_person)
    assert services.trial_detail(ctx.other, ctx.project.pk)["can_correct_failure"] is True
    result = services.correct_trial_result(ctx.other, ctx.trial.pk, payload)
    assert (result["status"], result["project_status"]) == ("FAILED", "ENDED")


def test_trial_result_grant_does_not_imply_correction(ctx):
    old_manager(ctx.actor)
    grant(ctx, "view_project", "view_trial", "record_trial_result")
    ctx.trial.status = "SUCCEEDED"
    ctx.trial.result = "SUCCESS"
    ctx.trial.save()
    ctx.project.status = "QUOTING"
    ctx.project.save()
    with pytest.raises(PermissionDenied):
        services.correct_trial_result(
            ctx.actor,
            ctx.trial.pk,
            {
                "version": 1,
                "result": "FAILURE",
                "reason": "correction",
                "failure_reason": "failure",
                "retrospective_content": "review",
                "lessons_learned": "lesson",
                "improvement_actions": "improve",
            },
        )


def test_legacy_policy_binding_cannot_qualify_granular_reviewer(ctx):
    reviewer(ctx, "approve_application", "return_application")
    AuthorizationBinding.objects.filter(person=ctx.other_person).update(is_legacy_source=True)
    task = submitted(ctx)
    assert approvals.todo_count(ctx.other) == {"count": 0}
    with pytest.raises(PermissionDenied):
        services.review_application(
            ctx.other,
            ctx.application.pk,
            {"version": 1, "decision": "APPROVE", "reason": ""},
            task_id=task.pk,
        )


@pytest.mark.parametrize("kind", ["recommendation", "secondment"])
def test_each_resource_action_is_independent_and_rechecked_on_replay(ctx, kind):
    from datetime import timedelta

    from modules.annotation.models import TrialRecommendationRequest, TrialResourceCandidate

    grant(ctx, "view_project", "view_trial", "request_trial_" + kind)
    ctx.application.project = ctx.project
    ctx.application.save()
    command = {"idempotency_key": "resource-1"}
    if kind == "recommendation":
        command["pool"] = "IDLE"
        fn = services.create_recommendation_request
    else:
        recommendation = TrialRecommendationRequest.objects.create(
            trial=ctx.trial,
            requested_by=ctx.actor,
            status="SUCCEEDED",
            pool="IDLE",
            idempotency_key="seed",
            expires_at=timezone.now() + timedelta(days=1),
        )
        candidate = TrialResourceCandidate.objects.create(
            recommendation_request=recommendation,
            person=ctx.other_person,
            source_pool="IDLE",
            display_name_snapshot="候选",
            employee_no_snapshot=ctx.other_person.employee_no,
        )
        command["candidate_id"] = candidate.pk
        fn = services.create_secondment_request
    result = fn(ctx.actor, ctx.trial.pk, command)
    assert result["trial_id"] == ctx.trial.pk
    old_manager(ctx.actor)
    grant_operation(ctx.person, "annotation.request_trial_" + kind, "all", effect="deny")
    with pytest.raises(PermissionDenied):
        fn(ctx.actor, ctx.trial.pk, command)


def test_available_pool_candidate_list_needs_no_project_or_application_read(ctx):
    grant(ctx, "view_available_requirements")
    result = services.application_candidates(ctx.actor)
    assert result["count"] == 1
    assert result["can_claim"] is False
    assert result["items"][0]["kind"] == "REQUIREMENT"


def test_candidates_hide_own_draft_without_edit_permission(ctx):
    grant(ctx, "view_application")
    assert services.application_candidates(ctx.actor)["count"] == 0
    grant(ctx, "edit_application")
    assert services.application_candidates(ctx.actor)["count"] == 1


def test_project_overview_does_not_require_application_read(ctx):
    grant(ctx, "view_project")
    result = services.project_overview_summary(ctx.actor)
    assert (result["projects"], result["applications"]) == (1, 0)


def test_requirements_create_edit_submit_are_separate(ctx):
    grant(ctx, "create_requirement")
    data = {
        "name": "new",
        "business_type": "文本",
        "customer_id": ctx.customer.pk,
        "pricing_method": "计件",
    }
    row = services.save_requirement(ctx.actor, data)
    assert row.pk != ctx.requirement.pk
    with pytest.raises(PermissionDenied):
        services.save_requirement(
            ctx.actor, {**data, "version": row.version}, requirement_id=row.pk
        )
    grant(ctx, "view_all_requirements", "submit_requirement")
    assert (
        services.submit_requirement(ctx.actor, row.pk, {"version": row.version}).status
        == "AVAILABLE"
    )
    assert services.options(ctx.actor, "customers")["items"] == [
        {"id": ctx.customer.pk, "label": "GC · 客户"}
    ]
    with pytest.raises(PermissionDenied):
        services.customers(ctx.actor)


def requirement_submit_actor(ctx, mode):
    from modules.iam.models import BusinessPermissionCutover

    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
        old_manager(ctx.actor)
        ctx.other.user_permissions.add(Permission.objects.get(codename="view_project"))
    else:
        grant(ctx, "create_requirement", "view_all_requirements", "submit_requirement")
        grant(
            ctx,
            "view_available_requirements",
            "view_application",
            person=ctx.other_person,
        )
        grant(ctx, "claim_requirement", person=ctx.other_person, scope="self")


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
def test_requirement_intake_sources_submit_and_correct_legacy_incomplete(ctx, mode):
    requirement_submit_actor(ctx, mode)
    grant(ctx, "edit_requirement")
    data = {"name": "intake", "customer_id": ctx.customer.pk, "business_type": "文本"}
    # Validated creation publishes in one step; an older client's submit is a no-op.
    row = services.save_requirement(ctx.actor, data)
    assert row.status == "AVAILABLE"
    assert services.requirement_detail(ctx.actor, row.pk).can_submit is False
    replay = services.submit_requirement(ctx.actor, row.pk, {"version": row.version})
    assert (replay.status, replay.version, replay.can_submit) == ("AVAILABLE", row.version, False)
    # Historical intake rows with unsupported values still require correction;
    # blank pricing is valid and the corrected save publishes the row.
    ProjectRequirement.objects.filter(pk=row.pk).update(
        status="ACTIVE" if mode == "LEGACY" else "DRAFT", pricing_method="按量"
    )
    assert services.requirement_detail(ctx.actor, row.pk).can_submit is True
    incomplete = services.submit_requirement(ctx.actor, row.pk, {"version": row.version})
    assert (incomplete.status, incomplete.can_submit) == ("INCOMPLETE", True)
    edited = services.save_requirement(
        ctx.actor,
        {**data, "pricing_method": "", "version": incomplete.version},
        requirement_id=row.pk,
    )
    assert (edited.status, edited.can_submit) == ("AVAILABLE", False)
    available = services.submit_requirement(ctx.actor, row.pk, {"version": edited.version})
    assert (available.status, available.version) == ("AVAILABLE", edited.version)


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize(
    "status", ["ACTIVE", "DRAFT", "INCOMPLETE", "AVAILABLE", "CLAIMING", "CLAIMED"]
)
def test_requirement_submit_flags_match_intake_states(ctx, mode, status):
    requirement_submit_actor(ctx, mode)
    ctx.requirement.status = status
    ctx.requirement.save(update_fields=["status"])
    expected = status in {"ACTIVE", "DRAFT", "INCOMPLETE"}
    assert services.requirement_detail(ctx.actor, ctx.requirement.pk).can_submit is expected
    assert services.requirements(ctx.actor)["items"][0].can_submit is expected


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("status", ["AVAILABLE", "CLAIMING", "CLAIMED"])
def test_requirement_submit_cannot_reopen_published_or_claimed_state(ctx, mode, status):
    requirement_submit_actor(ctx, mode)
    ctx.requirement.status = status
    ctx.requirement.save(update_fields=["status"])
    before_requirement = ProjectRequirement.objects.filter(pk=ctx.requirement.pk).values().get()
    before_applications = list(ProjectInitiationRequest.objects.values())
    before_audits = list(BusinessOperation.objects.values())
    if status == "AVAILABLE":
        # Published rows answer an older client's submit without reopening them.
        replay = services.submit_requirement(
            ctx.actor, ctx.requirement.pk, {"version": ctx.requirement.version}
        )
        assert (replay.status, replay.version) == ("AVAILABLE", ctx.requirement.version)
    else:
        with pytest.raises(HttpError) as denied:
            services.submit_requirement(
                ctx.actor, ctx.requirement.pk, {"version": ctx.requirement.version}
            )
        assert denied.value.status_code == 409
    assert (
        ProjectRequirement.objects.filter(pk=ctx.requirement.pk).values().get()
        == before_requirement
    )
    assert list(ProjectInitiationRequest.objects.values()) == before_applications
    assert list(BusinessOperation.objects.values()) == before_audits
    if status in {"CLAIMING", "CLAIMED"}:
        with pytest.raises(HttpError) as competing:
            services.claim_requirement(
                ctx.other,
                ctx.requirement.pk,
                {
                    "version": ctx.requirement.version,
                    "idempotency_key": "competing-after-denied-submit",
                },
            )
        assert competing.value.status_code == 409
        assert (
            ProjectRequirement.objects.filter(pk=ctx.requirement.pk).values().get()
            == before_requirement
        )
        assert list(ProjectInitiationRequest.objects.values()) == before_applications
        assert list(BusinessOperation.objects.values()) == before_audits


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("ordinary_allowed", [True, False])
def test_own_application_never_advertises_force_withdraw(ctx, mode, ordinary_allowed):
    from modules.iam.models import BusinessPermissionCutover

    if mode == "LEGACY":
        BusinessPermissionCutover.objects.filter(pk=1).update(mode=mode)
        ctx.actor.is_superuser = True
        ctx.actor.save(update_fields=["is_superuser"])
    else:
        grant(ctx, "view_application", "force_withdraw_application")
        if ordinary_allowed:
            grant(ctx, "withdraw_application")
    result = services.application_detail(ctx.actor, ctx.application.pk)
    assert result["can_withdraw"] is (mode == "LEGACY" or ordinary_allowed)
    assert result["can_force_withdraw"] is False


def test_force_only_actor_can_withdraw_another_initiators_application(ctx, client, settings):
    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    grant(ctx, "view_application", "force_withdraw_application", person=ctx.other_person)
    ctx.requirement.status = "CLAIMING"
    ctx.requirement.save(update_fields=["status"])
    client.force_login(ctx.other)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.other).pk
    session["iam_auth_version"] = ctx.other.auth_version
    session.save()
    path = f"/api/v1/annotation-projects/applications/{ctx.application.pk}"
    response = client.get(path)
    assert response.status_code == 200
    detail = response.json()
    assert (detail["can_withdraw"], detail["can_force_withdraw"]) == (False, True)
    body = {"version": 1, "reason": "需求调整"}
    assert client.post(path + "/withdraw", body, content_type="application/json").status_code == 403
    response = client.post(path + "/force-withdraw", body, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["status"] == "WITHDRAWN"
    ctx.requirement.refresh_from_db()
    assert ctx.requirement.status == "AVAILABLE"


def test_reassign_and_void_do_not_need_basics_edit(ctx):
    grant(ctx, "view_project", "reassign_project")
    result = services.reassign_project(
        ctx.actor,
        ctx.project.pk,
        {"version": 1, "pm_id": ctx.other_person.pk, "reason": "rotation"},
    )
    assert result["pm_id"] == ctx.other_person.pk
    ctx.project.refresh_from_db()
    ctx.project.status = "WAITING_TRIAL"
    ctx.project.save()
    # The retired action is never advertised, including on legacy rows.
    assert services.project_detail(ctx.actor, ctx.project.pk)["can_void"] is False


def test_same_day_project_reassignments_keep_earlier_period_unknown(ctx, monkeypatch):
    from datetime import timedelta

    from tests.granular_helpers import grant_operation

    from modules.annotation.models import PersonnelScheduleEvidence, SchedulingProjectManagerPeriod
    from modules.annotation.tests.test_personnel_transfers import TODAY, set_date

    set_date(monkeypatch, TODAY)
    for name in ("view_project", "reassign_project", "read_personnel_schedule"):
        grant_operation(ctx.person, "annotation." + name)
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="roster", source_key="real", source_version="1", verified=True
    )
    initial = SchedulingProjectManagerPeriod.objects.create(
        project=ctx.project,
        manager=ctx.person,
        confirmed_by=ctx.actor,
        evidence=evidence,
        starts_on=TODAY,
    )
    for target in (ctx.other_person, ctx.person):
        services.reassign_project(
            ctx.actor,
            ctx.project.pk,
            {"version": ctx.project.version, "reason": "rotation", "pm_id": target.pk},
        )
        ctx.project.refresh_from_db()
    assert (
        services.project_manager_on(ctx.actor, project_id=ctx.project.pk, day=TODAY)["manager_id"]
        == ctx.person.pk
    )
    assert (
        services.project_manager_on(
            ctx.actor, project_id=ctx.project.pk, day=TODAY - timedelta(days=1)
        )["reason"]
        == "PROJECT_PM_UNVERIFIED"
    )
    initial.refresh_from_db()
    assert initial.superseded_at and initial.evidence_id == evidence.pk


def test_application_action_scope_uses_responsible_pm_and_cannot_edit_others(ctx):
    grant(ctx, "view_application", "edit_application", scope="self")
    ctx.application.responsible_pm = ctx.other_person
    ctx.application.save()
    assert services.applications(ctx.actor)["count"] == 0
    with pytest.raises(PermissionDenied):
        services.save_application(
            ctx.actor, ctx.application.pk, {"version": 1, "project_name": "wrong owner"}
        )


def test_todo_scope_is_intersection_before_count_pagination_and_detail(ctx):
    reviewer(ctx, "approve_application")
    task = submitted(ctx)
    grant_operation(ctx.other_person, "annotation.approve_application", "all", effect="deny")
    grant(ctx, "return_application", person=ctx.other_person, scope="self")
    assert approvals.todos(ctx.other)["count"] == 0
    with pytest.raises(PermissionDenied):
        approvals.todo_detail(ctx.other, task.pk)
    grant(ctx, "view_application")
    assert approvals.todos(ctx.actor, tab="INITIATED")["count"] == 1
    grant_operation(ctx.person, "annotation.view_application", "self", effect="deny")
    assert approvals.todos(ctx.actor, tab="INITIATED")["count"] == 0


def test_direct_eligibility_does_not_turn_normal_submit_into_direct(ctx):
    reviewer(ctx, "approve_application")
    ProjectAuthorizationPolicy.objects.filter(pk=1).update(department=ctx.person.organization)
    grant(ctx, "view_application", "submit_application", "direct_create_project")
    ctx.requirement.status = "CLAIMING"
    ctx.requirement.save()
    result = services.submit_application(ctx.actor, ctx.application.pk, {"version": 1})
    assert result["status"] == "SUBMITTED"
    assert result["project_id"] is None
    direct = services.direct_initiate_application(ctx.actor, ctx.application.pk, {"version": 2})
    assert direct["status"] == "APPROVED"


def test_superuser_with_valid_identity_can_direct_initiate_outside_policy_department(ctx):
    reviewer(ctx, "approve_application")
    ctx.actor.is_superuser = True
    ctx.actor.save()
    ctx.requirement.status = "CLAIMING"
    ctx.requirement.save(update_fields=["status"])
    result = services.direct_initiate_application(ctx.actor, ctx.application.pk, {"version": 1})
    assert result["status"] == "APPROVED"


def test_legacy_project_create_endpoint_cannot_bypass_granular_application_flow(ctx):
    reviewer(ctx, "approve_application")
    ProjectAuthorizationPolicy.objects.filter(pk=1).update(department=ctx.person.organization)
    grant(ctx, "view_application", "direct_create_project")
    old_manager(ctx.actor)
    with pytest.raises(HttpError) as error:
        services.create_project(
            ctx.actor,
            {
                "idempotency_key": "old",
                "project_name": "old",
                "requirement_id": ctx.requirement.pk,
                "pm_id": ctx.other_person.pk,
                "purpose": "bypass",
            },
        )
    assert error.value.status_code == 409


def test_capabilities_and_record_flags_survive_api_schema(ctx, settings):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    grant(ctx, "view_project", "view_trial", "update_project_progress")
    client = Client()
    client.force_login(ctx.actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    result = client.get("/api/v1/annotation-projects/capabilities")
    assert result.status_code == 200
    assert result.json()["permissions_mode"] == "GRANULAR"
    assert result.json()["operations"]["annotation.update_project_progress"] is True
    detail = client.get(f"/api/v1/annotation-projects/projects/{ctx.project.pk}")
    assert detail.status_code == 200
    assert detail.json()["can_update_progress"] is True
    assert detail.json()["can_edit_basics"] is False


def test_capability_operations_intersect_view_scopes_and_policy(ctx):
    grant(ctx, "view_project", scope="self")
    grant(ctx, "update_project_progress")
    grant_operation(ctx.person, "annotation.update_project_progress", "self", effect="deny")
    grant(ctx, "approve_application", "direct_create_project")
    operations = services.capabilities(ctx.actor)["operations"]
    assert operations["annotation.update_project_progress"] is False
    assert operations["annotation.approve_application"] is False
    assert operations["annotation.direct_create_project"] is False


def test_conversion_projection_models_application_scopes_without_project_read(ctx):
    from modules.iam.use_cases.permission_conversion import _domain_projection

    result = _domain_projection(
        {
            "annotation.view_application": "self",
            "annotation.approve_application": "all",
            "annotation.return_application": "all_except_self",
            "annotation.force_withdraw_application": "all",
        },
        review_qualified=True,
    )
    assert result["annotation.approve_application"] == "self"
    assert result["annotation.return_application"] == "none"
    assert result["annotation.force_withdraw_application"] == "self"


def test_trial_complete_requires_its_own_action(ctx):
    grant(ctx, "view_project", "view_trial")
    ctx.project.status = "RETROSPECTIVE"
    ctx.project.save()
    ctx.trial.status = "RETROSPECTIVE"
    ctx.trial.result = "FAILURE"
    ctx.trial.save()
    data = {
        "version": 1,
        "failure_reason": "原因",
        "retrospective_content": "复盘",
        "material_url": "",
    }
    with pytest.raises(PermissionDenied):
        services.complete_trial_retrospective(ctx.actor, ctx.trial.pk, data)
    grant(ctx, "complete_trial_retrospective")
    assert (
        services.complete_trial_retrospective(ctx.actor, ctx.trial.pk, data)["project_status"]
        == "ENDED"
    )


def test_project_scope_applies_before_filters_and_trial_pagination(ctx):
    grant(ctx, "view_project", scope="self")
    grant(ctx, "view_trial")
    other_customer = Customer.objects.create(
        customer_code="HIDDEN", customer_name="hidden", project_prefix="HC"
    )
    other_project = Project.objects.create(
        project_name="other",
        project_code="OTHER",
        customer=other_customer,
        requirement=ctx.requirement,
        pm=ctx.other_person,
        is_legacy=False,
        status="TRIAL",
    )
    ProjectTrial.objects.create(
        project=other_project, status="IN_PROGRESS", started_at=timezone.now()
    )
    assert services.projects(ctx.actor, limit=1)["count"] == 1
    assert services.project_filter_options(ctx.actor, "customer")["items"] == [
        {"value": str(ctx.customer.pk), "label": "客户"}
    ]
    assert services.trials(ctx.actor, limit=1)["count"] == 1
    grant_operation(ctx.person, "annotation.view_trial", "self", effect="deny")
    assert services.trials(ctx.actor)["count"] == 0


def test_successful_approval_needs_no_project_view_and_forbids_self_review(ctx):
    reviewer(ctx, "approve_application")
    submitted(ctx)
    grant(ctx, "view_application", "approve_application")
    AuthorizationBinding.objects.create(
        role=ProjectAuthorizationPolicy.objects.get(pk=1).role,
        person=ctx.person,
        target_type="person",
        reason="eligible initiator must still not self-review",
    )
    with pytest.raises(PermissionDenied):
        services.review_application(
            ctx.actor, ctx.application.pk, {"version": 1, "decision": "APPROVE", "reason": ""}
        )
    ctx.application.refresh_from_db()
    assert ctx.application.status == "SUBMITTED"
    result = services.review_application(
        ctx.other, ctx.application.pk, {"version": 1, "decision": "APPROVE", "reason": ""}
    )
    assert result["status"] == "APPROVED"
    assert result["project_status"] == "TRIAL"


def test_granular_business_catalog_is_integrated_after_hr_organization_callers(ctx):
    from modules.iam.models import BusinessPermissionCutover
    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.iam.services import preview_permission_conversion
    from test_granular_settlement_catalog import (
        EXPECTED_BUSINESS_CODES,
        QUOTATION_AMENDMENT_SCOPES,
        REFINEMENT_CODES,
    )

    ctx.actor.is_superuser = True
    ctx.actor.save()
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    # Readiness must reflect services actually switched in this task.
    report = preview_permission_conversion(ctx.actor)
    assert all(not code.startswith("annotation.") for code in report["pending_integrations"])
    annotation_codes = {code for code in BUSINESS_CATALOG if code.startswith("annotation.")}
    assert annotation_codes == {
        code
        for code in EXPECTED_BUSINESS_CODES | REFINEMENT_CODES | LATER_ANNOTATION_CODES
        if code.startswith("annotation.")
    }
    assert len(annotation_codes) == 158
    assert annotation_codes.intersection(QUOTATION_AMENDMENT_SCOPES) == set(
        QUOTATION_AMENDMENT_SCOPES
    )
    from modules.iam.permission_catalog import INTEGRATED_SYNC_OPERATIONS, SYNC_OPERATIONS

    assert set(report["pending_integrations"]) == SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS


def test_conversion_reports_active_requirements_supported_by_legacy_create(ctx, monkeypatch):
    from dataclasses import replace

    from modules.iam import services as iam
    from modules.iam.models import BusinessPermissionCutover
    from modules.iam.permission_catalog import BUSINESS_CATALOG

    reviewer(ctx, "approve_application")
    ProjectAuthorizationPolicy.objects.filter(pk=1).update(department=ctx.person.organization)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    old_manager(ctx.actor)
    ctx.actor.user_permissions.add(Permission.objects.get(codename="direct_create_project"))
    legacy = ProjectRequirement.objects.create(
        name="旧入口", customer=ctx.customer, business_type="文本", status="ACTIVE", is_legacy=False
    )
    result = services.create_project(
        ctx.actor,
        {
            "idempotency_key": "legacy-success",
            "project_name": "old",
            "purpose": "old",
            "pm_id": ctx.other_person.pk,
            "requirement_id": legacy.pk,
        },
    )
    assert result["pm_id"] == ctx.other_person.pk
    ctx.actor.is_superuser = True
    ctx.actor.save()
    for code, definition in BUSINESS_CATALOG.items():
        monkeypatch.setitem(
            BUSINESS_CATALOG, code, replace(definition, integration_status="integrated")
        )
    report = iam.preview_permission_conversion(ctx.actor)
    assert report["pending_integrations"] == []
    blockers = [
        item
        for item in report["blocked_reasons"]
        if item["reason"] == "legacy_project_creation_requires_resolution"
    ]
    assert blockers
    assert legacy.pk in blockers[0]["requirement_ids"]
    with pytest.raises(HttpError) as error:
        iam.apply_permission_conversion(
            ctx.actor, preview_token=report["preview_token"], reason="reviewed"
        )
    assert error.value.status_code == 409
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    legacy.refresh_from_db()
    assert legacy.status == "ACTIVE"


def test_application_action_flags_follow_submission_readiness(ctx):
    grant(ctx, "view_application", "submit_application")
    assert services.application_detail(ctx.actor, ctx.application.pk)["can_submit"] is False
    reviewer(ctx, "approve_application")
    assert services.application_detail(ctx.actor, ctx.application.pk)["can_submit"] is True
    ctx.application.snapshot["start_date"] = None
    ctx.application.save()
    assert services.application_detail(ctx.actor, ctx.application.pk)["can_submit"] is False


def test_conversion_legacy_reviewer_does_not_gain_review_from_new_policy_alone(ctx):
    from modules.iam import services as iam
    from modules.iam.models import BusinessPermissionCutover, PermissionScope

    reviewer(ctx, "approve_application")
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    # Policy role alone was never a LEGACY reviewer; actual broad management was required.
    ctx.other.user_permissions.add(Permission.objects.get(codename="view_project"))
    PermissionScope.objects.filter(person=ctx.other_person).delete()
    ctx.actor.is_superuser = True
    ctx.actor.save()
    report = iam.preview_permission_conversion(ctx.actor)
    comparison = next(row for row in report["comparisons"] if row["user_id"] == ctx.other.pk)
    assert comparison["before"]["annotation.approve_application"] == "none"
    assert comparison["after"]["annotation.approve_application"] == "none"
    assert comparison["before"]["annotation.view_application"] == "self"
    assert comparison["after"]["annotation.view_application"] == "self"


def test_draft_page_reviewer_query_growth_is_not_users_times_drafts(ctx, settings):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    grant(ctx, "view_application", "submit_application")
    for index in range(3):
        requirement = ProjectRequirement.objects.create(
            name=f"draft requirement {index}",
            customer=ctx.customer,
            is_legacy=False,
            status="CLAIMED",
            business_type="文本",
        )
        ProjectInitiationRequest.objects.create(
            actor=ctx.actor,
            responsible_pm=ctx.person,
            requirement=requirement,
            idempotency_key=f"draft-{index}",
            snapshot=ctx.application.snapshot,
            status="EDITING",
        )

    def measured(limit):
        with CaptureQueriesContext(connection) as queries:
            result = services.applications(ctx.actor, limit=limit)
        assert len(result["items"]) == limit
        assert all(row["can_submit"] is False for row in result["items"])
        return len(queries)

    single_before, page_before = measured(1), measured(4)
    for index in range(4):
        create_ready_actor(settings, suffix=f"not-reviewer-{index}")
    single_after, page_after = measured(1), measured(4)
    user_growth_single = single_after - single_before
    user_growth_page = page_after - page_before
    print(f"Reviewer query growth: one draft={user_growth_single}, four drafts={user_growth_page}")
    assert user_growth_page <= user_growth_single + 2, (
        f"Adding users costs {user_growth_single} queries for one draft but "
        f"{user_growth_page} for four drafts; reviewer authorization must be request-local."
    )


def test_draft_list_reviewer_snapshot_is_fresh_for_next_request_and_submit(ctx):
    grant(ctx, "view_application", "submit_application")
    reviewer(ctx, "approve_application")
    assert services.applications(ctx.actor)["items"][0]["can_submit"] is True
    grant_operation(ctx.other_person, "annotation.approve_application", "all", effect="deny")
    assert services.applications(ctx.actor)["items"][0]["can_submit"] is False
    with pytest.raises(HttpError) as error:
        services.submit_application(ctx.actor, ctx.application.pk, {"version": 1})
    assert error.value.status_code == 409
    ctx.application.refresh_from_db()
    assert ctx.application.status == "EDITING"


def test_batched_approvers_keep_each_applications_owner_intersection(ctx):
    grant(ctx, "view_application", "submit_application")
    reviewer(ctx, "approve_application")
    grant_operation(ctx.other_person, "annotation.approve_application", "self", effect="deny")
    requirement = ProjectRequirement.objects.create(
        name="different owner",
        customer=ctx.customer,
        is_legacy=False,
        status="CLAIMED",
        business_type="文本",
    )
    same_owner_as_reviewer = ProjectInitiationRequest.objects.create(
        actor=ctx.actor,
        responsible_pm=ctx.other_person,
        requirement=requirement,
        idempotency_key="different-owner",
        snapshot=ctx.application.snapshot,
        status="EDITING",
    )
    result = services.applications(ctx.actor)
    flags = {row["id"]: row["can_submit"] for row in result["items"]}
    assert flags == {ctx.application.pk: True, same_owner_as_reviewer.pk: False}


def test_assigned_application_scope_preserved_in_business_explanation_and_deny(ctx):
    from modules.iam import services as iam
    from modules.iam.use_cases.business_authorization import business_explanation

    grant_operation(ctx.other_person, "annotation.view_application", "assigned")
    grant_operation(ctx.other_person, "annotation.approve_application", "assigned")
    info = business_explanation(ctx.other_person)
    scopes = {row["permission_code"]: row["effective_scope"] for row in info["operations"]}
    assert scopes["annotation.view_application"] == "restricted"
    assert scopes["annotation.approve_application"] == "restricted"
    assert iam.business_has_permission(ctx.other, "annotation.approve_application") is True
    # Assigned-only reviewer must not qualify as an unrouted fallback reviewer.
    assert all(uid != ctx.other.pk for uid, *_ in iam.project_reviewer_candidates())

    # allow: all + deny: assigned must report restricted (not all).
    grant_operation(ctx.person, "annotation.approve_application", "all")
    grant_operation(ctx.person, "annotation.approve_application", "assigned", effect="deny")
    info_denied = business_explanation(ctx.person)
    denied_scopes = {
        row["permission_code"]: row["effective_scope"] for row in info_denied["operations"]
    }
    assert denied_scopes["annotation.approve_application"] == "restricted"
