"""Policy integration exercises real business objects and existing scoped identities."""

from uuid import uuid4

import pytest
from tests.test_pmo_project_initiation import (  # noqa: F401
    BASE,
    child_payload,
    grant,
    ok,
    post,
)
from tests.test_pmo_project_initiation import case as pmo_case

from modules.annotation.models import Project, ProjectInitiationRequest, ProjectQuote
from modules.approval import services as approvals
from modules.approval.models import ApprovalTask
from modules.iam.models import PermissionScope, User

pytestmark = pytest.mark.django_db
case = pmo_case


def prepare(f, *, mode="REQUIRED", kind="SUBPROJECT_INITIAL"):
    # Legacy reviewer eligibility follows the configured department and role.
    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy

    policy = ProjectAuthorizationPolicy.objects.get(pk=1)
    AuthorizationBinding.objects.create(
        role=policy.role, person=f.other.person, target_type="person", reason="test reviewer"
    )
    EmploymentAssignment.objects.filter(person=f.other.person).update(
        organization=policy.department
    )
    for code in (
        "view_quotation",
        "change_quotation",
        "bypass_quotation_review",
        "submit_application",
    ):
        grant(f.pmo.user, f.pmo.person, code)
    for code in (
        "view_project",
        "view_application",
        "approve_application",
        "return_application",
        "view_quotation",
        "review_quotation",
        "review_quotation_amendment",
        "manage_all_projects",
    ):
        grant(f.other.user, f.other.person, code)
    admin = User.objects.create(username="flow-config", is_superuser=True)
    data = dict(
        version=0, mode=mode, person_ids=[f.other.person.pk], departments=[], reason="流程验证"
    )
    token = approvals.preview_quotation_policy(admin, kind, data)["preview_token"]
    return approvals.save_quotation_policy(admin, kind, data | {"preview_token": token})


def test_old_pm_create_grant_cannot_save_new_child(case):
    f = case
    payload = child_payload(f, pm_id=f.pm.person.pk)
    response = post(f.pm.client, "subprojects/applications", payload)
    assert response.status_code == 403
    assert not ProjectInitiationRequest.objects.exists()


def test_required_child_submission_is_one_composite_task_until_approval(case):
    f = case
    prepare(f)
    PermissionScope.objects.filter(
        person=f.pm.person, permission__codename="create_subproject"
    ).delete()
    f.pm.user.user_permissions.remove(
        *f.pm.user.user_permissions.filter(codename="create_subproject")
    )
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    assert app["can_submit"] and not app["can_direct_initiate"]
    command = dict(version=app["version"], idempotency_key=str(uuid4()))
    denied = post(f.pmo.client, f"subprojects/applications/{app['id']}/direct-initiate", command)
    assert denied.status_code == 409
    submitted = ok(post(f.pmo.client, f"subprojects/applications/{app['id']}/submit", command))
    assert submitted["status"] == "SUBMITTED" and submitted["project_id"] is None
    assert not Project.objects.filter(project_type="SUBPROJECT").exists()
    assert not ProjectQuote.objects.exists()
    task = ApprovalTask.objects.get()
    assert task.instance.approval_type == "PROJECT_INITIATION"
    assert task.quotation_policy_version_id and task.routing_version_id is None
    assert approvals.todo_count(f.pmo.user)["count"] == 0
    assert approvals.todo_count(f.other.user)["count"] == 1
    review_command = dict(
        version=submitted["version"], decision="APPROVE", idempotency_key=str(uuid4())
    )
    result = ok(
        post(f.other.client, f"subprojects/applications/{app['id']}/review", review_command)
    )
    assert (
        ok(post(f.other.client, f"subprojects/applications/{app['id']}/review", review_command))
        == result
    )
    quote = ProjectQuote.objects.get(source_application_id=app["id"])
    assert quote.project_id == result["project_id"] and quote.source == "SUBPROJECT"
    assert quote.status == "SUCCEEDED" and quote.project.pm_id == f.pm.person.pk


def test_pending_composite_cannot_convert_after_policy_relaxes(case):
    f = case
    prepare(f)
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    submitted = ok(
        post(
            f.pmo.client,
            f"subprojects/applications/{app['id']}/submit",
            dict(version=app["version"], idempotency_key=str(uuid4())),
        )
    )
    admin = User.objects.get(username="flow-config")
    data = dict(
        version=1, mode="AUTHORIZED_BYPASS", person_ids=[], departments=[], reason="允许独立免审"
    )
    token = approvals.preview_quotation_policy(admin, "SUBPROJECT_INITIAL", data)["preview_token"]
    approvals.save_quotation_policy(admin, "SUBPROJECT_INITIAL", data | {"preview_token": token})
    assert (
        post(
            f.pmo.client,
            f"subprojects/applications/{app['id']}/direct-initiate",
            dict(version=submitted["version"], idempotency_key=str(uuid4())),
        ).status_code
        == 409
    )
    assert not ProjectQuote.objects.exists()
    assert ApprovalTask.objects.get().status == "PENDING"


def test_legacy_pm_child_remains_readable_withdrawable_and_reviewable(case):
    from modules.annotation import services
    from modules.annotation.subproject_queries import inheritance

    f = case
    preview = inheritance(f.parent)
    snapshot = preview["snapshot"] | dict(project_name="旧 PM 子项目", pm_id=f.pm.person.pk)
    row = ProjectInitiationRequest.objects.create(
        actor=f.pm.user,
        responsible_pm=f.pm.person,
        project_type="SUBPROJECT",
        parent=f.parent,
        parent_version=f.parent.version,
        snapshot=snapshot,
        inheritance_snapshot=preview,
        quotation=dict(pricing_method="计件", unit_price="1"),
        status="EDITING",
        details=dict(entry_source="CREATE", initiation_entry="PM"),
        idempotency_key=str(uuid4()),
    )
    detail = services.application_detail(f.pm.user, row.pk)
    assert not detail["can_edit"] and not detail["can_submit"] and detail["can_withdraw"]
    assert (
        post(
            f.pm.client,
            f"subprojects/applications/{row.pk}/submit",
            dict(version=row.version, idempotency_key=str(uuid4())),
        ).status_code
        == 403
    )
    row.status = "SUBMITTED"
    row.details["submissions"] = [dict(round=1, snapshot=snapshot, quotation=row.quotation)]
    row.save()
    approvals.open_project_task(
        application_id=row.pk, initiator_id=f.pm.user.pk, round=1, snapshot=snapshot
    )
    returned = services.review_subproject_application(
        f.pmo.user,
        row.pk,
        dict(
            version=row.version, decision="RETURN", reason="补充材料", idempotency_key=str(uuid4())
        ),
    )
    assert returned["status"] == "RETURNED"
    assert (
        services.withdraw_subproject_application(
            f.pm.user,
            row.pk,
            dict(
                version=returned["version"], reason="由 PMO 重新发起", idempotency_key=str(uuid4())
            ),
        )["status"]
        == "WITHDRAWN"
    )


def test_child_direct_requires_independent_quote_bypass(case):
    f = case
    prepare(f, mode="AUTHORIZED_BYPASS")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    response = post(
        f.pmo.client,
        f"subprojects/applications/{app['id']}/direct-initiate",
        dict(version=app["version"], idempotency_key=str(uuid4())),
    )
    assert response.status_code == 409
    assert not ProjectQuote.objects.exists()


def test_child_draft_rechecks_quote_write_scope(case):
    f = case
    prepare(f)
    payload = child_payload(f, pm_id=f.pm.person.pk)
    app = ok(post(f.pmo.client, "subprojects/applications", payload))
    grant(f.pmo.user, f.pmo.person, "view_quotation")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="change_quotation"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="change_quotation")
    )
    assert post(f.pmo.client, "subprojects/applications", payload).status_code == 403
    assert (
        post(
            f.pmo.client,
            f"subprojects/applications/{app['id']}/submit",
            dict(version=app["version"], idempotency_key=str(uuid4())),
        ).status_code
        == 403
    )


def ordinary_quote(f):
    from django.utils import timezone

    from modules.annotation.models import ProjectTrial, ProjectTrialResultRevision

    f.parent.status = "WAITING_QUOTE"
    f.parent.commercial_workflow_version = 2
    f.parent.save()
    trial = ProjectTrial.objects.create(project=f.parent, status="SUCCEEDED", result="SUCCESS")
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=1,
        result="SUCCESS",
        recorded_by=f.pmo.user,
        recorded_at=timezone.now(),
    )
    return dict(
        project_id=f.parent.pk,
        pricing_method="计件",
        unit_price="2",
        submit=True,
        idempotency_key=str(uuid4()),
    )


def test_required_ordinary_quote_freezes_policy_and_excludes_outside_reviewer(case):
    from modules.annotation import services

    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    payload = ordinary_quote(f)
    result = services.quotation_create(f.pmo.user, payload)
    assert result["status"] == "SUBMITTED"
    task = ApprovalTask.objects.get()
    assert task.quotation_policy_version_id
    assert result["quotation_policy"]["mode"] == "REQUIRED"
    assert not services.quotation_context(f.pmo.user, f.parent.pk)["capabilities"][
        "can_submit_directly"
    ]
    for code in ("view_project", "view_quotation", "review_quotation", "manage_all_projects"):
        grant(f.pm.user, f.pm.person, code)
    assert approvals.todo_count(f.pm.user)["count"] == 0
    assert not services.quotation_detail(f.pm.user, result["quote_id"])["capabilities"][
        "can_review"
    ]
    from django.core.exceptions import PermissionDenied

    with pytest.raises(PermissionDenied):
        services.quotation_review(
            f.pm.user, result["quote_id"], dict(version=result["version"], decision="APPROVE")
        )
    assert (
        services.quotation_review(
            f.other.user, result["quote_id"], dict(version=result["version"], decision="APPROVE")
        )["status"]
        == "SUCCEEDED"
    )


def test_required_amendment_rejects_direct_and_requires_request_permission(case):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.annotation import services

    f = case
    prepare(f, kind="QUOTATION_AMENDMENT")
    quote = services.quotation_create(f.pmo.user, ordinary_quote(f))
    grant(f.pmo.user, f.pmo.person, "apply_quotation_amendment")
    payload = dict(
        version=quote["version"],
        pricing_method="计件",
        unit_price="3",
        reason="修改价格",
        history=[],
    )
    preview = services.quotation_amendment_preview(f.pmo.user, f.parent.pk, payload)
    command = payload | dict(
        preview_fingerprint=preview["fingerprint"], idempotency_key=str(uuid4()), direct=True
    )
    with pytest.raises(HttpError):
        services.quotation_amendment_submit(f.pmo.user, f.parent.pk, command)
    with pytest.raises(PermissionDenied):
        services.quotation_amendment_submit(f.pmo.user, f.parent.pk, command | {"direct": False})
    grant(f.pmo.user, f.pmo.person, "request_quotation_amendment")
    row = services.quotation_amendment_submit(f.pmo.user, f.parent.pk, command | {"direct": False})
    assert row["status"] == "SUBMITTED"
    assert ApprovalTask.objects.get().quotation_policy_version_id
    assert row["quotation_policy"]["mode"] == "REQUIRED"


def test_existing_child_route_requires_explicit_quote_policy_before_new_review(case):
    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    admin = User.objects.get(username="flow-config")
    data = dict(
        version=0, enabled=True, person_ids=[f.other.person.pk], departments=[], reason="原立项策略"
    )
    token = approvals.preview_project_routing(admin, "SUBPROJECT", data)["preview_token"]
    approvals.save_project_routing(admin, "SUBPROJECT", data | {"preview_token": token})
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    assert not app["can_submit"]
    assert app["submission_policy"]["blocked_reason"]
    response = post(
        f.pmo.client,
        f"subprojects/applications/{app['id']}/submit",
        dict(version=app["version"], idempotency_key=str(uuid4())),
    )
    assert response.status_code == 409
    assert not ApprovalTask.objects.exists()
    grant(f.pmo.user, f.pmo.person, "bypass_quotation_review")
    result = ok(
        post(
            f.pmo.client,
            f"subprojects/applications/{app['id']}/direct-initiate",
            dict(version=app["version"], idempotency_key=str(uuid4())),
        )
    )
    assert result["status"] == "APPROVED" and not ApprovalTask.objects.exists()


def test_configured_quotation_list_query_growth_is_bounded(case):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import ProjectTrial, ProjectTrialResultRevision

    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    services.quotation_create(f.pmo.user, ordinary_quote(f))
    with CaptureQueriesContext(connection) as one:
        assert services.quotations(f.other.user)["count"] == 1
    with CaptureQueriesContext(connection) as one_todos:
        assert approvals.todos(f.other.user)["count"] == 1
    for i in range(4):
        project = Project.objects.create(
            project_code=f"PERF-{i}",
            project_name=f"报价性能 {i}",
            pm=f.pm.person,
            customer=f.parent.customer,
            requirement=f.parent.requirement,
            status="WAITING_QUOTE",
            commercial_workflow_version=2,
            is_legacy=False,
        )
        trial = ProjectTrial.objects.create(project=project, status="SUCCEEDED", result="SUCCESS")
        ProjectTrialResultRevision.objects.create(
            trial=trial,
            revision=1,
            result="SUCCESS",
            recorded_by=f.pmo.user,
            recorded_at=timezone.now(),
        )
        services.quotation_create(
            f.pmo.user,
            dict(
                project_id=project.pk,
                pricing_method="计件",
                unit_price="2",
                submit=True,
                idempotency_key=str(uuid4()),
            ),
        )
    with CaptureQueriesContext(connection) as many:
        result = services.quotations(f.other.user)
    assert result["count"] == 5
    assert all(row["capabilities"]["can_review"] for row in result["items"])
    assert len(many) <= len(one) + 2
    with CaptureQueriesContext(connection) as many_todos:
        assert approvals.todos(f.other.user)["count"] == 5
    assert len(many_todos) <= len(one_todos) + 2


def test_no_live_candidate_disables_submission_and_rolls_back_write(case):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.iam.models import LoginGrant

    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    payload = ordinary_quote(f)
    draft = services.quotation_create(f.pmo.user, payload | {"submit": False})
    LoginGrant.objects.filter(user=f.other.user).update(is_active=False)
    context = services.quotation_context(f.pmo.user, f.parent.pk)
    assert not context["capabilities"]["can_submit"]
    assert context["capabilities"]["submission_policy"]["blocked_reason"]
    with pytest.raises(HttpError):
        services.quotation_submit(
            f.pmo.user,
            draft["quote_id"],
            dict(version=draft["version"], idempotency_key="no-reviewer"),
        )
    quote = ProjectQuote.objects.get(pk=draft["quote_id"])
    assert quote.status == "DRAFT" and quote.version == draft["version"]
    assert not ApprovalTask.objects.exists()


def test_unconfigured_composite_todos_require_current_quote_review(case):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation

    from modules.annotation import services

    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    submitted = services.submit_subproject_application(
        f.pmo.user, app["id"], dict(version=app["version"], idempotency_key=str(uuid4()))
    )
    task = ApprovalTask.objects.get()
    assert task.quotation_policy_version_id is None
    assert approvals.todo_count(f.other.user)["count"] == 1
    grant_operation(f.other.person, "annotation.review_quotation", effect="deny")
    assert approvals.todo_count(f.other.user)["count"] == 0
    assert approvals.todos(f.other.user)["count"] == 0
    with pytest.raises(PermissionDenied):
        approvals.todo_detail(f.other.user, task.pk)
    with pytest.raises(PermissionDenied):
        services.review_subproject_application(
            f.other.user,
            app["id"],
            dict(
                version=submitted["version"],
                decision="RETURN",
                reason="退回",
                idempotency_key=str(uuid4()),
            ),
        )


def test_default_policy_submission_rejects_unlinked_reviewer(case):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.iam.models import UserPersonLink

    f = case
    prepare(f, kind="SUBPROJECT_INITIAL")
    UserPersonLink.objects.filter(user=f.other.user).delete()
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    with pytest.raises(HttpError):
        services.quotation_create(f.pmo.user, ordinary_quote(f))
    assert not ProjectQuote.objects.exists()


def test_child_application_read_does_not_grant_inline_quote_read(case):
    from tests.granular_helpers import grant_operation

    f = case
    prepare(f)
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    grant_operation(f.pmo.person, "annotation.view_quotation", effect="deny")
    detail = ok(f.pmo.client.get(BASE + f"applications/{app['id']}"))
    assert detail["quotation"] is None
    assert detail["can_view_quotation"] is False
    assert not detail["can_edit"] and not detail["can_submit"] and not detail["can_direct_initiate"]


def test_child_submit_direct_replays_one_project_and_quote(case):
    from modules.annotation import services

    f = case
    prepare(f, mode="AUTHORIZED_BYPASS")
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    command = dict(version=app["version"], idempotency_key=str(uuid4()))
    result = services.submit_subproject_application(f.pmo.user, app["id"], command)
    assert (
        services.submit_subproject_application(f.pmo.user, app["id"], command)["project_id"]
        == result["project_id"]
    )
    assert (
        ProjectQuote.objects.count() == 1
        and Project.objects.filter(project_type="SUBPROJECT").count() == 1
    )


@pytest.mark.parametrize("configured", [True, False])
def test_configured_amendment_todo_keeps_independent_history_authority(case, configured):
    from ninja.errors import HttpError
    from tests.granular_helpers import grant_operation

    from modules.annotation import services
    from modules.annotation.models import AcceptanceBatch, QuotationAmendment

    f = case
    prepare(f, kind="QUOTATION_AMENDMENT" if configured else "SUBPROJECT_INITIAL")
    quote = services.quotation_create(f.pmo.user, ordinary_quote(f))
    for code in ("request_quotation_amendment", "adjust_quotation_history"):
        grant(f.pmo.user, f.pmo.person, code)
    batch = AcceptanceBatch.objects.create(
        project=f.parent,
        sequence=1,
        title="历史批次",
        delivery_scope="一批",
        amount="10",
        recorded_by=f.pmo.user,
    )
    data = dict(
        version=quote["version"],
        pricing_method="计件",
        unit_price="3",
        reason="历史差额",
        history=[dict(batch_id=batch.pk, target_amount="12")],
    )
    preview = services.quotation_amendment_preview(f.pmo.user, f.parent.pk, data)
    command = data | dict(
        preview_fingerprint=preview["fingerprint"], idempotency_key=str(uuid4()), direct=False
    )
    with pytest.raises(HttpError, match="没有可通过审批的有效候选人"):
        services.quotation_amendment_submit(f.pmo.user, f.parent.pk, command)
    assert not QuotationAmendment.objects.exists()
    assert not ApprovalTask.objects.exists()
    batch.refresh_from_db()
    assert batch.amount == 10
    assert ProjectQuote.objects.get(pk=quote["quote_id"]).version == quote["version"]
    grant(f.other.user, f.other.person, "adjust_quotation_history")
    services.quotation_amendment_submit(f.pmo.user, f.parent.pk, command)
    assert approvals.todo_count(f.other.user)["count"] == 1
    grant_operation(f.other.person, "annotation.adjust_quotation_history", effect="deny")
    assert approvals.todo_count(f.other.user)["count"] == 0
    if configured:
        task = ApprovalTask.objects.get()
        with pytest.raises(HttpError, match="没有可通过审批的有效候选人"):
            approvals.preview_project_reassignment(
                User.objects.get(username="flow-config"),
                task.pk,
                dict(
                    version=task.assignment_version,
                    person_ids=[f.other.person.pk],
                    departments=[],
                    reason="重新选择历史调整审核人",
                ),
            )


@pytest.mark.parametrize("corruption", ["cancelled_instance", "wrong_initiator"])
def test_default_composite_review_rejects_invalid_task_binding(case, corruption):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services

    f = case
    prepare(f, kind="ORDINARY_QUOTATION")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    app = services.save_subproject_application(f.pmo.user, child_payload(f, pm_id=f.pm.person.pk))
    submitted = services.submit_subproject_application(
        f.pmo.user, app["id"], dict(version=app["version"], idempotency_key=str(uuid4()))
    )
    task = ApprovalTask.objects.get()
    assert task.quotation_policy_version_id is None
    if corruption == "cancelled_instance":
        task.instance.status = "CANCELLED"
        task.instance.save(update_fields=["status"])
    else:
        task.initiator = f.pm.user
        task.save(update_fields=["initiator"])
    assert approvals.todo_count(f.other.user)["count"] == 0
    assert not services.application_detail(f.other.user, app["id"])["can_review"]
    with pytest.raises(PermissionDenied):
        services.review_subproject_application(
            f.other.user,
            app["id"],
            dict(
                version=submitted["version"],
                decision="RETURN",
                reason="退回",
                idempotency_key=str(uuid4()),
            ),
        )
    assert ProjectInitiationRequest.objects.get(pk=app["id"]).status == "SUBMITTED"


@pytest.mark.parametrize("configured", [True, False])
@pytest.mark.parametrize("can_read_frozen_owner", [True, False])
def test_handled_child_uses_frozen_owner_for_detail_and_replay(
    case, configured, can_read_frozen_owner
):
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation

    from modules.annotation import services

    f = case
    prepare(f, kind="SUBPROJECT_INITIAL" if configured else "ORDINARY_QUOTATION")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    app = services.save_subproject_application(
        f.pmo.user, child_payload(f, pm_id=f.other.person.pk)
    )
    submitted = services.submit_subproject_application(
        f.pmo.user, app["id"], dict(version=app["version"], idempotency_key=str(uuid4()))
    )
    task = ApprovalTask.objects.get()
    command = dict(
        version=submitted["version"],
        decision="RETURN",
        reason="变更负责人",
        idempotency_key=str(uuid4()),
    )
    returned = services.review_subproject_application(f.other.user, app["id"], command)
    services.save_subproject_application(
        f.pmo.user,
        child_payload(
            f, pm_id=f.pm.person.pk, application_id=app["id"], version=returned["version"]
        ),
    )
    if can_read_frozen_owner:
        PermissionScope.objects.filter(
            person=f.other.person, permission__codename="view_quotation", effect="allow"
        ).update(scope="self")
        f.other.user.user_permissions.remove(
            *f.other.user.user_permissions.filter(codename="view_quotation")
        )
    else:
        grant_operation(f.other.person, "annotation.view_quotation", "self", effect="deny")
    if can_read_frozen_owner:
        detail = approvals.todo_detail(f.other.user, task.pk)
        assert detail["application"] is None
        assert detail["submitted_snapshot"]["pm_id"] == f.other.person.pk
        replay = services.review_subproject_application(f.other.user, app["id"], command)
        assert replay["version"] == returned["version"]
        assert replay["responsible_pm_id"] == f.other.person.pk
    else:
        with pytest.raises(PermissionDenied):
            approvals.todo_detail(f.other.user, task.pk)
        with pytest.raises(PermissionDenied):
            services.review_subproject_application(f.other.user, app["id"], command)


def test_handled_child_round_keeps_frozen_detail_after_resubmission(case):
    from modules.annotation import services

    f = case
    prepare(f)
    app = ok(post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk)))
    submitted = services.submit_subproject_application(
        f.pmo.user, app["id"], dict(version=app["version"], idempotency_key=str(uuid4()))
    )
    task = ApprovalTask.objects.get()
    returned = services.review_subproject_application(
        f.other.user,
        app["id"],
        dict(
            version=submitted["version"],
            decision="RETURN",
            reason="补充说明",
            idempotency_key=str(uuid4()),
        ),
    )
    services.submit_subproject_application(
        f.pmo.user, app["id"], dict(version=returned["version"], idempotency_key=str(uuid4()))
    )
    assert approvals.todos(f.other.user, tab="HANDLED")["count"] == 1
    detail = approvals.todo_detail(f.other.user, task.pk)
    assert detail["round"] == 1 and detail["application"] is None
    assert detail["submitted_snapshot"]["quotation"]["unit_price"] == "1.25"


def test_child_create_scope_is_evaluated_at_selected_pm_not_initiator(case):
    from tests.granular_helpers import grant_operation

    f = case
    prepare(f)
    grant_operation(f.pmo.person, "annotation.create_subproject", "self", effect="deny")
    other_owner = ok(
        post(f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pm.person.pk))
    )
    assert other_owner["responsible_pm_id"] == f.pm.person.pk
    response = post(
        f.pmo.client, "subprojects/applications", child_payload(f, pm_id=f.pmo.person.pk)
    )
    assert response.status_code == 403


def test_unconfigured_quote_task_stale_round_is_hidden_from_all_read_actions(case):
    from modules.annotation import services

    f = case
    prepare(f, kind="SUBPROJECT_INITIAL")
    PermissionScope.objects.filter(
        person=f.pmo.person, permission__codename="bypass_quotation_review"
    ).delete()
    f.pmo.user.user_permissions.remove(
        *f.pmo.user.user_permissions.filter(codename="bypass_quotation_review")
    )
    row = services.quotation_create(f.pmo.user, ordinary_quote(f))
    task = ApprovalTask.objects.get()
    assert task.quotation_policy_version_id is None
    task.instance.current_round = 2
    task.instance.save()
    assert not services.quotation_detail(f.other.user, row["quote_id"])["capabilities"][
        "can_review"
    ]
    assert approvals.todo_count(f.other.user)["count"] == 0
