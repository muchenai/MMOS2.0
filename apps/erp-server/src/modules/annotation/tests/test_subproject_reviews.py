from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import Project, ProjectQuote, ProjectTrial
from modules.approval import services as approval_services
from modules.approval.models import ApprovalAction, ApprovalTask

from . import test_subproject_applications as foundation_tests

subproject_fixture = foundation_tests.subproject_fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def review_fixture(subproject_fixture, settings):
    f = subproject_fixture
    reviewer, reviewer_person = create_ready_actor(settings, suffix="child-reviewer")
    reviewer.is_superuser = True
    reviewer.save()
    for op in ("submit_application", "withdraw_application"):
        grant_operation(f.person, "annotation." + op, "self")
    f.pa_person.employment_status = "EMPLOYED"
    f.pa_person.save()

    def draft(**extra):
        return f.save(
            project_name="新运行子项目",
            quotation={"pricing_method": "计件", "unit_price": "2.125000"},
            **extra,
        )

    def submit(application=None, **extra):
        application = application or draft()
        return services.submit_subproject_application(
            f.creator,
            application["id"],
            {"version": application["version"], "idempotency_key": str(uuid4()), **extra},
        )

    def approve(application, actor=reviewer, **extra):
        return services.review_subproject_application(
            actor,
            application["id"],
            {
                "version": application["version"],
                "decision": "APPROVE",
                "idempotency_key": str(uuid4()),
                **extra,
            },
        )

    def legacy_submit(application=None):
        """Prepare a genuine pre-policy frozen task; never use the new submit writer."""
        from modules.annotation.models import ProjectInitiationRequest

        application = application or draft()
        row = ProjectInitiationRequest.objects.get(pk=application["id"])
        for key in ("quotation_policy_flow", "quotation_composite", "quotation_policy"):
            row.details.pop(key, None)
        submissions = row.details.get("submissions", [])
        number = len(submissions) + 1
        row.details["submissions"] = [
            *submissions,
            {
                "round": number,
                "snapshot": row.snapshot.copy(),
                "quotation": row.quotation,
                "inheritance_snapshot": row.inheritance_snapshot,
            },
        ]
        row.status = "SUBMITTED"
        row.version += 1
        row.save()
        approval_services.open_project_task(
            application_id=row.pk,
            initiator_id=row.actor_id,
            round=number,
            snapshot={**row.snapshot, "quotation": row.quotation, "application_id": row.pk},
        )
        return services.application_detail(f.creator, row.pk)

    def amendment_policy(*, mode="REQUIRED", version=0):
        grant_operation(f.person, "annotation.review_quotation_amendment")
        data = dict(
            version=version,
            mode=mode,
            person_ids=[f.person.pk],
            departments=[],
            reason="报价修改测试",
        )
        preview = approval_services.preview_quotation_policy(reviewer, "QUOTATION_AMENDMENT", data)
        return approval_services.save_quotation_policy(
            reviewer, "QUOTATION_AMENDMENT", data | {"preview_token": preview["preview_token"]}
        )

    return SimpleNamespace(
        **vars(f),
        reviewer=reviewer,
        reviewer_person=reviewer_person,
        draft=draft,
        submit=submit,
        approve=approve,
        legacy_submit=legacy_submit,
        amendment_policy=amendment_policy,
    )


def test_child_detail_reads_current_parent_name_but_preserves_submitted_evidence(review_fixture):
    from modules.annotation.models import ProjectInitiationRequest

    f = review_fixture
    submitted = f.submit()
    frozen = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    before = frozen.snapshot.copy()
    inheritance = frozen.inheritance_snapshot.copy()
    task = ApprovalTask.objects.get(pk=submitted["todo_id"])
    task_before = task.details.copy()
    Project.objects.filter(pk=f.parent.pk).update(project_name="主项目新名称")
    detail = services.application_detail(f.creator, submitted["id"])
    assert detail["parent_name"] == "主项目新名称"
    frozen.refresh_from_db()
    task.refresh_from_db()
    assert frozen.snapshot == before
    assert frozen.inheritance_snapshot == inheritance
    assert task.details == task_before
    assert frozen.snapshot["main_project_name"] == "主项目"


def test_one_review_creates_operating_child_without_trial_or_quote_todo(review_fixture):
    f = review_fixture
    assert hasattr(services, "submit_subproject_application"), (
        "dedicated child submission is absent"
    )
    submitted = f.submit()
    assert submitted["status"] == "SUBMITTED"
    assert ApprovalTask.objects.filter(status="PENDING").count() == 1
    result = f.approve(submitted)
    project = Project.objects.get(pk=result["project_id"])
    assert (project.status, project.pm_id, project.project_type) == (
        "OPERATING",
        f.person.pk,
        "SUBPROJECT",
    )
    assert project.requirement_id is None and not project.is_legacy
    assert project.commercial_workflow_version == 2
    assert not ProjectTrial.objects.filter(project=project).exists()
    quote = ProjectQuote.objects.get(project=project)
    assert (quote.status, quote.source, quote.source_application_id) == (
        "SUCCEEDED",
        "SUBPROJECT",
        submitted["id"],
    )
    assert quote.trial_result_revision_id is None
    assert str(quote.unit_price) == "2.125000" and quote.currency == "CNY"
    assert result["approval_event_id"] and result["confirmed_quote_id"] == quote.pk
    assert not ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()
    assert project.status_history.get().to_status == "OPERATING"


@pytest.mark.parametrize("decision", ["APPROVE", "RETURN"])
def test_configured_child_handled_decision_history(review_fixture, decision):
    from modules.approval.api import TodoDetail
    from modules.iam.models import PermissionScope

    f = review_fixture
    data = {
        "version": 0,
        "enabled": True,
        "person_ids": [f.reviewer_person.pk],
        "departments": [],
        "reason": "配置子项目审批",
    }
    preview = approval_services.preview_project_routing(f.reviewer, "SUBPROJECT", data)
    approval_services.save_project_routing(
        f.reviewer, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
    )
    submitted = f.legacy_submit()
    task = ApprovalTask.objects.get(pk=submitted["todo_id"])
    reason = "子" * 1000
    services.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": decision,
            "reason": reason,
            "idempotency_key": str(uuid4()),
        },
        task_id=task.pk,
    )
    action = ApprovalAction.objects.get(instance=task.instance, round=task.round)
    detail = approval_services.todo_detail(f.reviewer, task.pk)
    assert detail["application"] is None
    assert detail["review_history"] == [
        {
            "round": task.round,
            "decision": "APPROVED" if decision == "APPROVE" else "RETURNED",
            "reviewer_id": f.reviewer.pk,
            "reviewer_name": f.reviewer_person.name,
            "reason": reason,
            "decided_at": action.decided_at,
        }
    ]
    # Stored older records may exceed today's write limit; serialization must preserve them.
    action.reason = "旧" * 1501
    action.save(update_fields=["reason"])
    serialized = TodoDetail(**approval_services.todo_detail(f.reviewer, task.pk)).model_dump()
    assert serialized["review_history"][0]["reason"] == action.reason
    assert serialized["submitted_snapshot"] == task.details["snapshot"]
    # This assertion uses the initiating user's existing view authority, not a new grant.
    initiated = approval_services.todo_detail(f.creator, task.pk)
    assert initiated["review_history"][0]["reason"] == action.reason
    assert initiated["application"] is None
    assert not PermissionScope.objects.filter(
        person=f.person, permission__codename="approve_application"
    ).exists()


def test_configured_child_old_history_after_edit_resubmit_and_another_decision(
    review_fixture, settings
):
    f = review_fixture
    data = {
        "version": 0,
        "enabled": True,
        "person_ids": [f.reviewer_person.pk],
        "departments": [],
        "reason": "第一轮审核人",
    }
    preview = approval_services.preview_project_routing(f.reviewer, "SUBPROJECT", data)
    approval_services.save_project_routing(
        f.reviewer, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
    )
    submitted = f.legacy_submit()
    old = ApprovalTask.objects.get(pk=submitted["todo_id"])
    returned = services.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "第一轮可见原因",
            "idempotency_key": str(uuid4()),
        },
        task_id=old.pk,
    )
    next_user, next_person = create_ready_actor(settings, suffix="history-second-reviewer")
    next_user.is_superuser = True
    next_user.save()
    data |= {"version": 1, "person_ids": [next_person.pk], "reason": "下一轮审核人"}
    preview = approval_services.preview_project_routing(f.reviewer, "SUBPROJECT", data)
    approval_services.save_project_routing(
        f.reviewer, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
    )
    edited = f.save(
        application_id=returned["id"],
        version=returned["version"],
        project_name="下一轮私有新名称",
        quotation={"pricing_method": "计件", "unit_price": "3.125000"},
        idempotency_key="history-edit",
    )
    resubmitted = f.legacy_submit(edited)
    with pytest.raises(PermissionDenied):
        approval_services.todo_detail(f.reviewer, resubmitted["todo_id"])
    services.review_subproject_application(
        next_user,
        resubmitted["id"],
        {
            "version": resubmitted["version"],
            "decision": "APPROVE",
            "reason": "下一轮私有新原因",
            "idempotency_key": str(uuid4()),
        },
        task_id=resubmitted["todo_id"],
    )
    detail = approval_services.todo_detail(f.reviewer, old.pk)
    assert detail["application"] is None
    assert detail["submitted_snapshot"] == old.details["snapshot"]
    assert detail["submitted_snapshot"]["project_name"] == "新运行子项目"
    assert [row["reason"] for row in detail["review_history"]] == ["第一轮可见原因"]


def test_approval_replay_is_stable_and_conflicting_key_rejected(review_fixture):
    f = review_fixture
    submitted = f.submit()
    key = str(uuid4())
    result = f.approve(submitted, idempotency_key=key)
    replay = f.approve(submitted, idempotency_key=key)
    assert (replay["project_id"], replay["approval_event_id"]) == (
        result["project_id"],
        result["approval_event_id"],
    )
    assert Project.objects.filter(project_type="SUBPROJECT").count() == 1
    assert ApprovalAction.objects.count() == 1
    with pytest.raises(HttpError) as error:
        services.review_subproject_application(
            f.reviewer,
            submitted["id"],
            {
                "version": submitted["version"],
                "decision": "RETURN",
                "reason": "冲突",
                "idempotency_key": key,
            },
        )
    assert error.value.status_code == 409


def test_withdraw_closes_task_and_original_creator_can_resubmit(review_fixture):
    f = review_fixture
    submitted = f.submit()
    withdrawn = services.withdraw_subproject_application(
        f.creator,
        submitted["id"],
        {
            "version": submitted["version"],
            "idempotency_key": str(uuid4()),
            "reason": "  计划调整，补充资料  ",
        },
    )
    assert withdrawn["status"] == "WITHDRAWN"
    assert withdrawn["withdrawal_history"][0]["reason"] == "计划调整，补充资料"
    assert withdrawn["can_edit"] and withdrawn["can_submit"]
    assert services.application_candidates(f.creator)["items"][0]["status"] == "WITHDRAWN"
    assert ApprovalTask.objects.get().status == "CANCELLED"
    with pytest.raises(HttpError):
        f.approve(submitted)
    resubmitted = f.submit(withdrawn)
    assert ApprovalTask.objects.filter(status="PENDING").count() == 1
    assert f.approve(resubmitted)["project_id"]


def test_submit_rechecks_parent_preview(review_fixture):
    f = review_fixture
    draft = f.draft()
    Project.objects.filter(pk=f.parent.pk).update(remarks="主项目已变更")
    with pytest.raises(HttpError) as error:
        f.submit(draft)
    assert error.value.status_code == 409
    assert not ApprovalTask.objects.exists()


def test_missing_ordinary_fields_do_not_block_child(review_fixture):
    f = review_fixture
    Project.objects.filter(pk=f.parent.pk).update(started_on=None, business_type="")
    result = f.approve(f.submit())
    project = Project.objects.get(pk=result["project_id"])
    assert project.started_on is None and project.business_type == ""


def test_pa_and_self_review_denied(review_fixture):
    f = review_fixture
    draft = f.draft()
    with pytest.raises(PermissionDenied):
        services.submit_subproject_application(
            f.pa, draft["id"], {"version": draft["version"], "idempotency_key": str(uuid4())}
        )
    submitted = f.submit(draft)
    with pytest.raises(PermissionDenied):
        f.approve(submitted, actor=f.pa)
    f.creator.is_superuser = True
    f.creator.save()
    with pytest.raises(PermissionDenied):
        f.approve(submitted, actor=f.creator)


def test_todo_dispatches_child_and_return_requires_reason(review_fixture):
    f = review_fixture
    submitted = f.submit()
    task = approval_services.current_project_task(submitted["id"])
    detail = approval_services.todo_detail(f.reviewer, task.pk)
    assert detail["application"]["project_type"] == "SUBPROJECT"
    assert detail["submitted_snapshot"]["quotation"]["unit_price"] == "2.125000"
    data = {
        "version": submitted["version"],
        "decision": "RETURN",
        "reason": "",
        "idempotency_key": str(uuid4()),
    }
    with pytest.raises(HttpError) as error:
        approval_services.review_todo(f.reviewer, task.pk, data)
    assert error.value.status_code == 422
    data["reason"] = "请调整报价"
    assert approval_services.review_todo(f.reviewer, task.pk, data)["status"] == "RETURNED"
    assert not ProjectQuote.objects.exists()


@pytest.mark.parametrize("invalid", ["parent", "creator", "link"])
def test_invalidated_identity_preserves_pending_and_return_remains_available(
    review_fixture, invalid
):
    from modules.iam.models import UserPersonLink

    f = review_fixture
    submitted = f.submit()
    if invalid == "parent":
        Project.objects.filter(pk=f.parent.pk).update(status="VOIDED")
    elif invalid == "creator":
        f.creator.is_active = False
        f.creator.save()
    elif invalid == "link":
        UserPersonLink.objects.filter(user=f.creator).delete()
    with pytest.raises(HttpError) as error:
        f.approve(submitted)
    assert error.value.status_code == 409
    assert ApprovalTask.objects.get().status == "PENDING"
    assert not ProjectQuote.objects.exists()
    result = services.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "修正失效资料",
            "idempotency_key": str(uuid4()),
        },
    )
    assert result["status"] == "RETURNED"


def test_submitted_application_keeps_inactive_customer(review_fixture):
    from copy import deepcopy

    from modules.annotation.models import ProjectInitiationRequest

    f = review_fixture
    submitted = f.submit()
    row = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    snapshot = deepcopy(row.snapshot)
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    approved = f.approve(submitted)
    project = Project.objects.get(pk=approved["project_id"])
    row.refresh_from_db()
    f.customer.refresh_from_db()
    assert project.customer_id == f.customer.pk
    assert row.snapshot == snapshot
    assert f.customer.status == "INACTIVE"
    assert not ApprovalTask.objects.filter(status="PENDING").exists()


def test_draft_cannot_first_submit_inactive_customer(review_fixture):
    from modules.annotation.models import ProjectInitiationRequest

    f = review_fixture
    draft = f.draft()
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    with pytest.raises(HttpError, match="客户已停用") as error:
        f.submit(draft)
    assert error.value.status_code == 409
    assert ProjectInitiationRequest.objects.get(pk=draft["id"]).status == "EDITING"
    assert not ApprovalTask.objects.exists()


@pytest.mark.parametrize("explicit", [False, True])
def test_new_draft_cannot_select_inactive_customer(review_fixture, explicit):
    from modules.annotation.models import ProjectInitiationRequest

    f = review_fixture
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    fields = {"project_fields": {"customer_id": f.customer.pk}} if explicit else {}
    with pytest.raises(HttpError, match="客户已停用"):
        f.draft(**fields)
    assert not ProjectInitiationRequest.objects.filter(project_type="SUBPROJECT").exists()


def test_customer_options_exclude_inactive_customer(review_fixture):
    f = review_fixture
    assert any(
        row["id"] == f.customer.pk
        for row in services.subproject_field_options(f.creator, "customers")["items"]
    )
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    result = services.subproject_field_options(
        f.creator, "customers", search=f.customer.customer_name
    )
    assert all(row["id"] != f.customer.pk for row in result["items"])


def test_draft_cannot_switch_to_inactive_customer(review_fixture):
    from modules.annotation.models import Customer, ProjectInitiationRequest

    f = review_fixture
    draft = f.draft()
    inactive = Customer.objects.create(
        customer_code="OFF-CANDIDATE",
        customer_name="停用候选客户",
        project_prefix="OFF",
        status="INACTIVE",
    )
    with pytest.raises(HttpError, match="客户已停用"):
        f.save(
            application_id=draft["id"],
            version=draft["version"],
            idempotency_key=str(uuid4()),
            project_fields={"customer_id": inactive.pk},
        )
    row = ProjectInitiationRequest.objects.get(pk=draft["id"])
    assert row.snapshot["customer_id"] == f.customer.pk
    assert row.version == draft["version"]


def test_saved_subproject_retains_pa_who_left_after_submission(review_fixture):
    f = review_fixture
    submitted = f.submit()
    f.pa_person.employment_status = "LEFT"
    f.pa_person.save()
    result = f.approve(submitted)
    project = Project.objects.get(pk=result["project_id"])
    assert list(project.role_assignments.filter(role="PA").values_list("person_id", flat=True)) == [
        f.pa_person.pk
    ]


def test_new_submission_rejects_lost_identity_without_rewriting_parent_snapshot(review_fixture):
    from modules.iam.models import FeishuIdentity

    f = review_fixture
    submitted = f.submit()
    Project.objects.filter(pk=f.parent.pk).update(remarks="后改备注", pm=f.person)
    f.parent.role_assignments.filter(role="PA").delete()
    FeishuIdentity.objects.filter(user=f.creator).delete()
    f.grant.delete()
    with pytest.raises(HttpError) as error:
        f.approve(submitted)
    assert error.value.status_code == 409
    assert not Project.objects.filter(project_type="SUBPROJECT").exists()
    task = ApprovalTask.objects.get(pk=submitted["todo_id"])
    assert task.status == "PENDING"
    assert task.details["snapshot"]["remarks"] == "继承备注"
    assert task.details["snapshot"]["pa_ids"] == [f.pa_person.pk]


@pytest.mark.parametrize(
    "quotation",
    [
        None,
        {"pricing_method": "计件", "unit_price": "0"},
        {"pricing_method": None, "unit_price": "1"},
    ],
)
def test_incomplete_price_cannot_submit(review_fixture, quotation):
    f = review_fixture
    draft = f.save(project_name="无有效报价", quotation=quotation)
    with pytest.raises(HttpError) as error:
        f.submit(draft)
    assert error.value.status_code == 422
    assert not ApprovalTask.objects.exists()


def test_shared_command_uuid_cannot_be_reused_for_another_application(review_fixture):
    f = review_fixture
    key = str(uuid4())
    first = f.submit(idempotency_key=key)
    other = f.draft(idempotency_key="second")
    with pytest.raises(HttpError) as error:
        f.submit(other, idempotency_key=key)
    assert error.value.status_code == 409
    assert ApprovalTask.objects.count() == 1
    assert first["id"] != other["id"]


def test_rollback_does_not_publish_or_leave_child_facts(
    review_fixture, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation.models import SubprojectApprovalEvent
    from modules.annotation.use_cases import subproject_reviews

    f = review_fixture
    submitted = f.submit()

    def fail(*args, **kwargs):
        raise RuntimeError("rollback after project/quote/event creation")

    monkeypatch.setattr(subproject_reviews.approvals, "record_project_review", fail)
    with django_capture_on_commit_callbacks(execute=True) as callbacks, pytest.raises(RuntimeError):
        f.approve(submitted)
    assert not callbacks
    assert not SubprojectApprovalEvent.objects.exists()
    assert not Project.objects.filter(project_type="SUBPROJECT").exists()
    assert not ProjectQuote.objects.exists()
    assert ApprovalTask.objects.get().status == "PENDING"


def test_success_event_is_persisted_before_dispatch_and_failure_does_not_fail_approval(
    review_fixture, django_capture_on_commit_callbacks
):
    from modules.annotation.models import SubprojectApprovalEvent
    from modules.annotation.use_cases.subproject_reviews import subproject_approved

    f = review_fixture
    submitted = f.submit()
    seen = []

    def receiver(sender, event_id, **kwargs):
        event = SubprojectApprovalEvent.objects.get(pk=event_id)
        seen.append((str(event.pk), event.project.status, event.quote.status))
        raise RuntimeError("future external subscriber unavailable")

    subproject_approved.connect(receiver, weak=False)
    try:
        with django_capture_on_commit_callbacks(execute=True):
            result = f.approve(submitted)
            assert seen == []
        assert seen == [(result["approval_event_id"], "OPERATING", "SUCCEEDED")]
        assert Project.objects.get(pk=result["project_id"]).status == "OPERATING"
    finally:
        subproject_approved.disconnect(receiver)


def _threaded_commands(calls):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    barrier = Barrier(len(calls))

    def invoke(call):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return ("ok", call())
            except HttpError as error:
                return ("conflict", error.status_code)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(invoke, calls))


@pytest.mark.django_db(transaction=True)
def test_concurrent_approvals_same_key_create_one_child_and_event(review_fixture):
    from modules.annotation.models import SubprojectApprovalEvent

    f = review_fixture
    submitted = f.submit()
    key = str(uuid4())
    results = _threaded_commands(
        [
            lambda: f.approve(submitted, idempotency_key=key),
            lambda: f.approve(submitted, idempotency_key=key),
        ]
    )
    assert [status for status, _ in results] == ["ok", "ok"]
    assert len({row["project_id"] for _, row in results}) == 1
    assert SubprojectApprovalEvent.objects.count() == 1
    assert ProjectQuote.objects.count() == 1
    assert ApprovalAction.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_approve_withdraw_has_one_atomic_winner(review_fixture):
    f = review_fixture
    submitted = f.submit()

    def withdraw():
        return services.withdraw_subproject_application(
            f.creator,
            submitted["id"],
            {
                "version": submitted["version"],
                "idempotency_key": str(uuid4()),
                "reason": "重新核对资料",
            },
        )

    results = _threaded_commands([lambda: f.approve(submitted), withdraw])
    assert sorted(status for status, _ in results) == ["conflict", "ok"]
    assert [value for status, value in results if status == "conflict"] == [409]
    winner = next(value for status, value in results if status == "ok")
    assert ApprovalTask.objects.get().status in {"APPROVED", "CANCELLED"}
    assert ProjectQuote.objects.count() == int(winner["status"] == "APPROVED")


@pytest.mark.django_db(transaction=True)
def test_concurrent_shared_uuid_on_different_applications_returns_409(review_fixture):
    f = review_fixture
    first = f.draft()
    second = f.draft(idempotency_key="another-app")
    key = str(uuid4())
    results = _threaded_commands(
        [
            lambda: f.submit(first, idempotency_key=key),
            lambda: f.submit(second, idempotency_key=key),
        ]
    )
    assert sorted(status for status, _ in results) == ["conflict", "ok"]
    assert [value for status, value in results if status == "conflict"] == [409]
    assert ApprovalTask.objects.count() == 1


def test_reviewer_current_action_scope_is_required_beyond_pmo_role(review_fixture):
    from django.contrib.auth.models import Group, Permission
    from tests.granular_helpers import grant_operation

    from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy, RoleProfile

    f = review_fixture
    submitted = f.submit()
    role = RoleProfile.objects.create(group=Group.objects.create(name="child-policy-role"))
    ProjectAuthorizationPolicy.objects.update_or_create(
        pk=1, defaults={"department": f.reviewer_person.organization, "role": role}
    )
    AuthorizationBinding.objects.create(
        role=role, person=f.reviewer_person, target_type="person", reason="explicit reviewer"
    )
    f.reviewer.is_superuser = False
    f.reviewer.save()
    for code in ("manage_all_projects", "view_project", "view_quotation", "review_quotation"):
        f.reviewer.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename=code)
        )
        grant_operation(f.reviewer_person, "annotation." + code, "all")
    grant_operation(f.reviewer_person, "annotation.view_application", "all")
    approval_grant = grant_operation(f.reviewer_person, "annotation.approve_application", "self")
    command_key = str(uuid4())
    if f.mode == "GRANULAR":
        with pytest.raises(PermissionDenied):
            f.approve(submitted, idempotency_key=command_key)
        approval_grant.scope = "all"
        approval_grant.save()
    result = f.approve(submitted, idempotency_key=command_key)
    assert result["status"] == "APPROVED"
    if f.mode == "GRANULAR":
        approval_grant.delete()
        with pytest.raises(PermissionDenied):
            f.approve(submitted, idempotency_key=command_key)


def test_withdrawal_history_is_distinct_from_review_and_survives_save(review_fixture):
    f = review_fixture
    submitted = f.submit()
    returned = services.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "PMO退回原因",
            "idempotency_key": str(uuid4()),
        },
    )
    resubmitted = f.submit(returned)
    withdrawn = services.withdraw_subproject_application(
        f.creator,
        submitted["id"],
        {
            "version": resubmitted["version"],
            "reason": "创建人主动撤回",
            "idempotency_key": str(uuid4()),
        },
    )
    assert withdrawn["review_history"][0]["reason"] == "PMO退回原因"
    assert withdrawn["withdrawal_history"][0]["reason"] == "创建人主动撤回"
    assert withdrawn["status"] == "WITHDRAWN"
    saved = f.save(
        application_id=withdrawn["id"],
        version=withdrawn["version"],
        idempotency_key="reopen-withdrawn",
    )
    assert saved["status"] == "EDITING"
    assert saved["review_history"] == withdrawn["review_history"]
    assert saved["withdrawal_history"] == withdrawn["withdrawal_history"]
    assert ApprovalTask.objects.filter(status="PENDING").count() == 0
    final_submit = f.submit(saved)
    assert ApprovalTask.objects.filter(status="PENDING").get().round == 3
    assert f.approve(final_submit)["status"] == "APPROVED"


@pytest.mark.parametrize("surface", ["service", "http"])
@pytest.mark.parametrize(
    "reason_payload",
    [{}, {"reason": ""}, {"reason": " \t\n "}, {"reason": None}, {"reason": "x" * 1001}],
    ids=["missing", "empty", "whitespace", "null", "overlong"],
)
def test_invalid_withdraw_reason_has_no_business_side_effects(
    review_fixture, surface, reason_payload
):
    from django.test import Client

    from modules.annotation.models import ProjectInitiationRequest, SubprojectCommand
    from modules.audit.models import BusinessOperation
    from modules.iam.models import FeishuIdentity

    f = review_fixture
    submitted = f.submit()
    key = str(uuid4())
    payload = {"version": submitted["version"], "idempotency_key": key, **reason_payload}

    def facts():
        return {
            "application": ProjectInitiationRequest.objects.filter(pk=submitted["id"])
            .values()
            .get(),
            "tasks": list(
                ApprovalTask.objects.filter(instance__object_id=submitted["id"])
                .order_by("pk")
                .values()
            ),
            "receipts": list(
                SubprojectCommand.objects.filter(application_id=submitted["id"])
                .order_by("pk")
                .values()
            ),
            "audits": list(BusinessOperation.objects.order_by("pk").values()),
        }

    before = facts()
    assert before["application"]["status"] == "SUBMITTED"
    assert before["tasks"][0]["status"] == "PENDING"
    if surface == "service":
        with pytest.raises(HttpError) as error:
            services.withdraw_subproject_application(f.creator, submitted["id"], payload)
        assert error.value.status_code == 422
    else:
        client = Client()
        client.force_login(f.creator)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.creator).pk
        session["iam_auth_version"] = f.creator.auth_version
        session.save()
        response = client.post(
            f"/api/v1/annotation-projects/subprojects/applications/{submitted['id']}/withdraw",
            payload,
            content_type="application/json",
        )
        assert response.status_code == 422, response.content
    assert facts() == before
    assert not SubprojectCommand.objects.filter(actor=f.creator, key=key).exists()


@pytest.mark.parametrize("name", ["新运行子项目", "\t新运行子项目\u3000"])
def test_child_approval_name_conflict_preserves_pending_application(review_fixture, name):
    f = review_fixture
    submitted = f.submit()
    Project.objects.create(project_code="NAME-TAKEN", project_name=name, customer=f.customer)
    with pytest.raises(HttpError) as error:
        f.approve(submitted)
    assert error.value.status_code == 409
    assert error.value.message == "项目名称已存在，请使用其他名称"
    from modules.annotation.models import ProjectInitiationRequest

    row = ProjectInitiationRequest.objects.get(pk=submitted["id"])
    assert row.status == "SUBMITTED" and row.project_id is None
    assert ApprovalTask.objects.get().status == "PENDING"
    assert not ProjectQuote.objects.exists()
    assert not ApprovalAction.objects.exists()


def test_child_approval_normalizes_project_name(review_fixture):
    f = review_fixture
    draft = f.save(
        project_name="\x85新运行子项目\u3000",
        quotation={"pricing_method": "计件", "unit_price": "2.125000"},
    )
    result = f.approve(f.submit(draft))
    assert Project.objects.get(pk=result["project_id"]).project_name == "新运行子项目"


def test_assigned_only_configured_approve_replays_frozen_response(review_fixture, settings):
    from modules.iam.models import BusinessPermissionCutover, PermissionScope

    f = review_fixture
    if not BusinessPermissionCutover.objects.filter(pk=1, mode="GRANULAR").exists():
        pytest.skip("assigned scope belongs to granular authorization")
    reviewer, person = create_ready_actor(settings, suffix="routed-approve-retry")
    for op in ("view_application", "approve_application"):
        grant_operation(person, "annotation." + op, "assigned")
    data = {
        "version": 0,
        "enabled": True,
        "person_ids": [person.pk],
        "departments": [],
        "reason": "配置重放验证",
    }
    preview = approval_services.preview_project_routing(f.reviewer, "SUBPROJECT", data)
    approval_services.save_project_routing(
        f.reviewer, "SUBPROJECT", data | {"preview_token": preview["preview_token"]}
    )
    submitted = f.legacy_submit()
    key = str(uuid4())
    payload = {"version": submitted["version"], "decision": "APPROVE", "idempotency_key": key}
    first = services.review_subproject_application(
        reviewer, submitted["id"], payload, task_id=submitted["todo_id"]
    )
    assert (
        services.review_subproject_application(
            reviewer, submitted["id"], payload, task_id=submitted["todo_id"]
        )
        == first
    )
    assert Project.objects.filter(project_type="SUBPROJECT").count() == 1
    assert ApprovalAction.objects.count() == 1
    with pytest.raises(HttpError):
        services.review_subproject_application(
            reviewer, submitted["id"], payload | {"reason": "changed"}, task_id=submitted["todo_id"]
        )
    with pytest.raises(HttpError):
        services.review_subproject_application(
            reviewer, submitted["id"], payload, task_id=submitted["todo_id"] + 999
        )
    PermissionScope.objects.filter(
        person=person, permission__codename="approve_application"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.review_subproject_application(
            reviewer, submitted["id"], payload, task_id=submitted["todo_id"]
        )


def test_reviewer_reads_only_frozen_classification(review_fixture):
    from modules.annotation.models import ProjectInitiationRequest

    f = review_fixture
    application = f.legacy_submit()
    frozen = ProjectInitiationRequest.objects.get(pk=application["id"])
    frozen.inheritance_snapshot["snapshot"]["security_level"] = "L2"
    frozen.inheritance_snapshot["snapshot"]["private_secret"] = "hidden"
    frozen.snapshot["security_level"] = "L3"
    frozen.save()
    result = services.application_detail(f.reviewer, frozen.pk)
    assert result["inheritance_snapshot"]["snapshot"]["security_level"] == "L2"
    assert result["snapshot"]["security_level"] == "L3"
    assert "private_secret" not in result["inheritance_snapshot"]["snapshot"]


def test_project_viewer_cannot_read_frozen_classification(review_fixture, settings):
    from modules.annotation.models import ProjectInitiationRequest
    from modules.annotation.use_cases.applications import _application_result

    f = review_fixture
    application = f.legacy_submit()
    viewer, person = create_ready_actor(settings, suffix="classification-viewer")
    grant_operation(person, "annotation.view_project", "all")
    frozen = ProjectInitiationRequest.objects.get(pk=application["id"])
    result = _application_result(frozen, viewer)
    assert result["can_review"] is False
    assert result["inheritance_snapshot"] == {}
