from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.approval import services
from modules.approval.models import ApprovalInstance, ApprovalTask
from modules.iam.models import BusinessPermissionCutover, LoginGrant, PermissionScope, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def case(settings):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    admin = User.objects.create(username="policy-admin", is_superuser=True)
    submitter, owner = create_ready_actor(settings, suffix="policy-owner")
    reviewer, person = create_ready_actor(settings, suffix="policy-reviewer")
    for op in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(person, "annotation." + op)
    return SimpleNamespace(
        admin=admin, submitter=submitter, owner=owner, reviewer=reviewer, person=person
    )


def policy_data(c, **changes):
    return (
        dict(
            version=0, mode="REQUIRED", person_ids=[c.person.pk], departments=[], reason="发布测试"
        )
        | changes
    )


def publish(c, kind="ORDINARY_QUOTATION", **changes):
    data = policy_data(c, **changes)
    preview = services.preview_quotation_policy(c.admin, kind, data)
    return services.save_quotation_policy(
        c.admin, kind, data | {"preview_token": preview["preview_token"]}
    )


def task_for(c, decision, *, suffix=""):
    from modules.annotation.models import Customer, Project, ProjectQuote

    project = Project.objects.create(
        project_code="policy-project" + suffix,
        project_name="测试报价项目" + suffix,
        pm=c.owner,
        customer=Customer.objects.create(
            customer_code="policy-customer" + suffix, customer_name="测试客户" + suffix
        ),
    )
    quote = ProjectQuote.objects.create(
        project=project, status="SUBMITTED", submitted_by=c.submitter, round=1
    )
    approval_type, object_type, object_id = "PROJECT_QUOTATION", "project_quote", quote.pk
    if decision["kind"] == "SUBPROJECT_INITIAL":
        from modules.annotation.models import ProjectInitiationRequest

        app = ProjectInitiationRequest.objects.create(
            actor=c.submitter,
            responsible_pm=c.owner,
            project_type="SUBPROJECT",
            parent=project,
            parent_version=1,
            status="SUBMITTED",
            details={"submissions": [{"round": 1}]},
        )
        approval_type, object_type, object_id = (
            "PROJECT_INITIATION",
            "project_initiation_request",
            app.pk,
        )
    elif decision["kind"] == "QUOTATION_AMENDMENT":
        from modules.annotation.models import QuotationAmendment

        amendment = QuotationAmendment.objects.create(
            project=project,
            quote=quote,
            base_version=1,
            before={},
            after={},
            actor=c.submitter,
            idempotency_key="policy-amendment" + suffix,
        )
        approval_type, object_type, object_id = (
            "PROJECT_QUOTATION_AMENDMENT",
            "quotation_amendment",
            amendment.pk,
        )
    instance = ApprovalInstance.objects.create(
        approval_type=approval_type,
        object_type=object_type,
        object_id=object_id,
        status="PENDING",
        current_round=1,
    )
    task = ApprovalTask.objects.create(
        instance=instance, initiator=c.submitter, status="PENDING", round=1
    )
    return services.freeze_quotation_routing(task, decision)


def decide(c, kind="ORDINARY_QUOTATION", **kwargs):
    return services.quotation_policy_decision(
        c.submitter, kind, c.owner.pk, for_submission=True, **kwargs
    )


def test_history_candidate_requires_adjustment_scope_for_actual_owner(case):
    c = case
    grant_operation(c.person, "annotation.review_quotation_amendment")
    publish(c, kind="QUOTATION_AMENDMENT")
    history = grant_operation(c.person, "annotation.adjust_quotation_history", "self")
    with pytest.raises(HttpError, match="没有可通过审批的有效候选人"):
        decide(c, kind="QUOTATION_AMENDMENT", requires_history_adjustment=True)
    history.scope = "all"
    history.save(update_fields=["scope"])
    decision = decide(c, kind="QUOTATION_AMENDMENT", requires_history_adjustment=True)
    assert [row["user_id"] for row in decision["candidates"]] == [c.reviewer.pk]


def test_required_overrides_bypass_and_freezes_exact_published_version(case):
    c = case
    grant_operation(c.owner, "annotation.bypass_quotation_review")
    publish(c)
    decision = decide(c, has_bypass=True)
    assert decision["direct"] is False
    assert decision["policy_version_id"] is not None
    publish(c, version=1, mode="AUTHORIZED_BYPASS", person_ids=[])
    task = task_for(c, decision)
    assert task.quotation_policy_version_id == decision["policy_version_id"]
    assert task.routing_version_id is None
    assert task.assignments.get(version=1).candidates[0]["user_id"] == c.reviewer.pk
    assert services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    assert not services.quotation_task_review_allowed(c.admin, task, owner_person_id=c.owner.pk)


def test_default_policy_preserves_legacy_gate_without_granting_candidates(case):
    c = case
    result = decide(c)
    assert result == dict(
        kind="ORDINARY_QUOTATION",
        mode="AUTHORIZED_BYPASS",
        direct=False,
        policy_version_id=None,
        candidates=[],
    )
    task = task_for(c, result)
    assert task.assignment_version == 0
    assert services.quotation_task_review_allowed(c.admin, task, owner_person_id=c.owner.pk)
    assert services.quotation_policy_detail(c.admin, "ORDINARY_QUOTATION")["configured"] is False


def test_bypass_requires_current_permission_even_if_caller_claims_it(case):
    c = case
    publish(c, mode="AUTHORIZED_BYPASS")
    grant_operation(c.owner, "annotation.bypass_quotation_review")
    assert decide(c, has_bypass=True)["direct"]
    grant_operation(c.owner, "annotation.bypass_quotation_review", effect="deny")
    assert not decide(c, has_bypass=True)["direct"]
    assert not decide(c, has_bypass=False)["direct"]


def test_bypass_mode_can_be_published_empty_but_non_direct_submission_blocks(case):
    c = case
    publish(c, mode="AUTHORIZED_BYPASS", person_ids=[])
    with pytest.raises(HttpError, match="有效候选人"):
        decide(c)
    grant_operation(c.owner, "annotation.bypass_quotation_review")
    assert decide(c, has_bypass=True)["direct"]


def test_no_finishable_candidate_and_initiator_self_review_block(case):
    c = case
    with pytest.raises(HttpError):
        publish(c, person_ids=[])
    for op in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(c.owner, "annotation." + op)
    publish(c, person_ids=[c.owner.pk])
    with pytest.raises(HttpError, match="有效候选人"):
        decide(c)


@pytest.mark.parametrize("op", ["view_project", "view_quotation"])
def test_candidate_explicit_denies_and_object_self_scope_apply(case, op):
    c = case
    publish(c)
    grant_operation(c.person, "annotation." + op, "self", effect="deny")
    # The reviewer owns this target, so explicit self deny must win over all allow.
    with pytest.raises(HttpError):
        services.quotation_policy_decision(
            c.submitter, "ORDINARY_QUOTATION", c.person.pk, for_submission=True
        )
    assert decide(c)["candidates"][0]["user_id"] == c.reviewer.pk


def test_preview_token_cannot_change_mode_sources_reason_or_version(case):
    c = case
    data = policy_data(c)
    token = services.preview_quotation_policy(c.admin, "ORDINARY_QUOTATION", data)["preview_token"]
    for change in ({"mode": "AUTHORIZED_BYPASS"}, {"person_ids": []}, {"reason": "篡改原因"}):
        with pytest.raises(HttpError):
            services.save_quotation_policy(
                c.admin, "ORDINARY_QUOTATION", data | change | {"preview_token": token}
            )
    publish(c)
    with pytest.raises(HttpError):
        services.save_quotation_policy(
            c.admin, "ORDINARY_QUOTATION", data | {"preview_token": token}
        )


def test_permission_or_identity_change_after_preview_blocks_publication(case):
    c = case
    data = policy_data(c)
    token = services.preview_quotation_policy(c.admin, "ORDINARY_QUOTATION", data)["preview_token"]
    LoginGrant.objects.filter(user=c.reviewer).update(is_active=False)
    with pytest.raises(HttpError):
        services.save_quotation_policy(
            c.admin, "ORDINARY_QUOTATION", data | {"preview_token": token}
        )


def test_frozen_membership_is_closed_and_live_source_is_rechecked(case, settings):
    from modules.hr.models import EmploymentAssignment

    c = case
    publish(
        c, person_ids=[], departments=[dict(id=c.person.organization_id, include_descendants=False)]
    )
    task = task_for(c, decide(c))
    newcomer, person = create_ready_actor(settings, suffix="policy-newcomer")
    EmploymentAssignment.objects.filter(person=person).update(organization=c.person.organization)
    for op in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(person, "annotation." + op)
    assert not services.quotation_task_review_allowed(newcomer, task, owner_person_id=c.owner.pk)
    EmploymentAssignment.objects.filter(person=c.person).update(organization=person.organization)
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)


def test_frozen_reviewer_loses_access_on_identity_permission_or_unknown_action(case):
    c = case
    publish(c)
    task = task_for(c, decide(c))
    assert not services.quotation_task_review_allowed(
        c.reviewer, task, owner_person_id=c.owner.pk, decision="DELETE"
    )
    grant_operation(c.person, "annotation.review_quotation", effect="deny")
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    PermissionScope.objects.filter(person=c.person, effect="deny").delete()
    LoginGrant.objects.filter(user=c.reviewer).update(is_active=False)
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)


def test_child_candidate_needs_both_application_action_and_quotation_action(case):
    c = case
    grant_operation(c.person, "annotation.view_application", "assigned")
    grant_operation(c.person, "annotation.return_application", "assigned")
    with pytest.raises(HttpError):
        publish(c, "SUBPROJECT_INITIAL")
    grant_operation(c.person, "annotation.approve_application", "assigned")
    publish(c, "SUBPROJECT_INITIAL")
    task = task_for(c, decide(c, "SUBPROJECT_INITIAL"))
    assert services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    assert services.quotation_task_review_allowed(
        c.reviewer, task, owner_person_id=c.owner.pk, decision="RETURN"
    )
    grant_operation(c.person, "annotation.return_application", "assigned", effect="deny")
    assert services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    assert not services.quotation_task_review_allowed(
        c.reviewer, task, owner_person_id=c.owner.pk, decision="RETURN"
    )
    grant_operation(c.person, "annotation.review_quotation", effect="deny")
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)


def test_amendment_uses_separate_review_and_bypass_permissions(case):
    c = case
    with pytest.raises(HttpError):
        publish(c, "QUOTATION_AMENDMENT")
    grant_operation(c.person, "annotation.review_quotation_amendment")
    publish(c, "QUOTATION_AMENDMENT", mode="AUTHORIZED_BYPASS")
    grant_operation(c.owner, "annotation.bypass_quotation_review")
    assert not decide(c, "QUOTATION_AMENDMENT", has_bypass=True)["direct"]
    grant_operation(c.owner, "annotation.apply_quotation_amendment")
    assert decide(c, "QUOTATION_AMENDMENT", has_bypass=True)["direct"]


def test_configuration_requires_authority_and_active_superuser(case):
    c = case
    with pytest.raises(PermissionDenied):
        services.quotation_policy_list(c.submitter)
    c.admin.is_active = False
    c.admin.save()
    with pytest.raises(PermissionDenied):
        services.quotation_policy_list(c.admin)


def test_strict_policy_api_rejects_unprivileged_and_unknown_fields(case, client):
    from modules.iam.models import FeishuIdentity

    c = case
    client.force_login(c.submitter)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=c.submitter).pk
    session["iam_auth_version"] = c.submitter.auth_version
    session.save()
    assert client.get("/api/v1/approvals/quotation-policies").status_code == 403
    c.submitter.is_superuser = True
    c.submitter.save()
    assert client.get("/api/v1/approvals/quotation-policies").status_code == 200
    assert (
        client.post(
            "/api/v1/approvals/quotation-policies/ORDINARY_QUOTATION/preview",
            policy_data(c) | {"enabled": True},
            content_type="application/json",
        ).status_code
        == 422
    )


def test_reassignable_quotation_tasks_list_and_versioned_live_authority(case, settings):
    c = case
    publish(c)
    task = task_for(c, decide(c))
    listing = services.reassignable_project_tasks(c.admin)
    assert listing["count"] == 1
    assert listing["items"][0]["id"] == task.pk
    assert listing["items"][0]["routing_mode"] == "QUOTATION_POLICY"
    assert listing["items"][0]["quotation_policy_kind"] == "ORDINARY_QUOTATION"
    replacement, person = create_ready_actor(settings, suffix="policy-replacement")
    for op in ("view_project", "view_quotation", "review_quotation"):
        grant_operation(person, "annotation." + op)
    data = dict(version=1, person_ids=[person.pk], departments=[], reason="替换审批人")
    preview = services.preview_project_reassignment(c.admin, task.pk, data)
    grant_operation(person, "annotation.review_quotation", effect="deny")
    with pytest.raises(HttpError):
        services.save_project_reassignment(
            c.admin, task.pk, data | {"preview_token": preview["preview_token"]}
        )
    PermissionScope.objects.filter(person=person, effect="deny").delete()
    preview = services.preview_project_reassignment(c.admin, task.pk, data)
    saved = services.save_project_reassignment(
        c.admin, task.pk, data | {"preview_token": preview["preview_token"]}
    )
    assert saved["assignment_version"] == 2
    task.refresh_from_db()
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    assert services.quotation_task_review_allowed(replacement, task, owner_person_id=c.owner.pk)
    assert task.assignments.get(version=1).candidates[0]["user_id"] == c.reviewer.pk
    with pytest.raises(HttpError):
        services.save_project_reassignment(
            c.admin, task.pk, data | {"preview_token": preview["preview_token"]}
        )
    task.instance.current_round = 2
    task.instance.save()
    assert services.reassignable_project_tasks(c.admin)["count"] == 0
    with pytest.raises(HttpError):
        services.preview_project_reassignment(c.admin, task.pk, data | {"version": 2})


def test_reassign_permission_does_not_grant_quote_task_read_access(case):
    c = case
    publish(c)
    task = task_for(c, decide(c))
    grant_operation(c.owner, "approval.reassign_project_approval")
    assert not services.quotation_task_assignment_metadata(c.submitter, task)["can_reassign"]
    assert services.reassignable_project_tasks(c.submitter)["count"] == 0
    data = dict(version=1, person_ids=[c.person.pk], departments=[], reason="转派")
    with pytest.raises(PermissionDenied):
        services.preview_project_reassignment(c.submitter, task.pk, data)
    for op in ("view_project", "view_quotation"):
        grant_operation(c.owner, "annotation." + op, "self")
    assert services.reassignable_project_tasks(c.submitter)["count"] == 1
    preview = services.preview_project_reassignment(c.submitter, task.pk, data)
    grant_operation(c.owner, "annotation.view_quotation", "self", effect="deny")
    assert services.reassignable_project_tasks(c.submitter)["count"] == 0
    with pytest.raises(PermissionDenied):
        services.save_project_reassignment(
            c.submitter, task.pk, data | {"preview_token": preview["preview_token"]}
        )


def test_unconfigured_child_cannot_invent_an_assigned_application_grant(case):
    c = case
    for op in ("view_application", "approve_application"):
        grant_operation(c.person, "annotation." + op, "assigned")
    with pytest.raises(HttpError):
        decide(c, "SUBPROJECT_INITIAL")


def test_configured_decision_and_review_require_a_concrete_owner(case):
    c = case
    publish(c)
    with pytest.raises(HttpError):
        services.quotation_policy_decision(
            c.submitter, "ORDINARY_QUOTATION", None, for_submission=True
        )
    task = task_for(c, decide(c))
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=None)


@pytest.mark.parametrize(
    "kind", ["ORDINARY_QUOTATION", "SUBPROJECT_INITIAL", "QUOTATION_AMENDMENT"]
)
def test_task_gate_binds_actual_kind_owner_round_and_business_status(case, kind):
    c = case
    for op in (
        "view_application",
        "approve_application",
        "return_application",
        "review_quotation_amendment",
    ):
        grant_operation(c.person, "annotation." + op)
    publish(c, kind)
    task = task_for(c, decide(c, kind))
    assert services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.person.pk)
    task.round = 2
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)
    task.round = 1
    task.instance.object_type = "wrong"
    assert not services.quotation_task_review_allowed(c.reviewer, task, owner_person_id=c.owner.pk)


def test_disabled_policy_source_blocks_submission_capability_without_breaking_reads(case):
    from modules.organization.models import Organization

    c = case
    publish(
        c, person_ids=[], departments=[dict(id=c.person.organization_id, include_descendants=False)]
    )
    Organization.objects.filter(pk=c.person.organization_id).update(status="INACTIVE")
    projection = services.quotation_policy_projection(c.submitter)
    capability = services.quotation_policy_capability(projection, "ORDINARY_QUOTATION", c.owner.pk)
    assert capability["blocked_reason"] and not capability["direct"]


def test_legacy_ordinary_candidate_retains_existing_review_qualification(case):
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(HttpError):
        publish(case)
    grant_operation(case.person, "annotation.manage_all_projects")
    assert publish(case)["configured"]
