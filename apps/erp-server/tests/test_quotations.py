from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from django.db import DatabaseError
from tests.test_project_review import _actor
from tests.test_project_trials import _approved_trial, _record_result

from modules.annotation.models import ProjectQuote, ProjectQuoteEvent, ProjectStatusHistory
from modules.approval.models import ApprovalAction, ApprovalTask

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/quotations"


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def setup_quote(*, success=True, legacy=False):
    pmo, pm, project, trial = _approved_trial(commercial_workflow_version=2)
    # New submissions validate that a live non-self reviewer exists. The historic
    # superuser fixture had session identity but no personnel/assignment identity.
    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import User, UserPersonLink
    from modules.organization.models import Organization, Position

    user = User.objects.get(pk=pmo.session["_auth_user_id"])
    department = Organization.objects.create(
        organization_code="quote-review", organization_name="报价审核"
    )
    position = Position.objects.create(
        position_code="quote-review", position_name="审核员", organization=department
    )
    reviewer = Person.objects.create(
        employee_no="REVIEW-PMO", name="报价审核员", organization=department, position=position
    )
    EmploymentAssignment.objects.create(
        person=reviewer,
        organization=department,
        position=position,
        effective_from=timezone.localdate(),
    )
    UserPersonLink.objects.create(user=user, person=reviewer, created_by=user)
    Permission.objects.get(
        content_type__app_label="annotation", codename="bypass_quotation_review"
    ).user_set.add(pmo.session["_auth_user_id"])
    from django.contrib.contenttypes.models import ContentType

    for codename in ("view_quotation", "change_quotation"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(ProjectQuote),
            codename=codename,
            defaults={"name": codename},
        )[0].user_set.add(pm.session["_auth_user_id"])
    if success:
        assert _record_result(pm, trial).status_code == 200
    project.refresh_from_db()
    if legacy:
        project.commercial_workflow_version = 1
        project.status = "QUOTING"
        project.save()
    payload = dict(
        project_id=project.pk,
        pricing_method="计件",
        unit_price="1.123456",
        project_plan="",
        theoretical_output="预计每月一批",
        submit=True,
        idempotency_key="first-quote",
    )
    return pmo, pm, project, trial, payload


def post(client, path, payload):
    return client.post(path, payload, content_type="application/json")


def create(pm, payload):
    result = post(pm, BASE, payload)
    assert result.status_code == 200, result.content
    return result.json()


def review(pmo, row, decision="APPROVE", reason=""):
    return post(
        pmo,
        f"{BASE}/{row['quote_id']}/review",
        dict(version=row["version"], decision=decision, reason=reason),
    )


def test_new_trial_success_lists_project_without_quote_and_context_is_read_only():
    _, pm, project, _, _ = setup_quote()
    assert project.status == "WAITING_QUOTE"
    assert project.commercial_workflow_version == 2
    response = pm.get(BASE)
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["quote_id"] is None
    assert response.json()["summary"]["WAITING_QUOTE"] == 1
    before = project.version
    context = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/quotation-context")
    assert context.status_code == 200, context.content
    assert context.json()["source"]["trial_result"] == "SUCCESS"
    project.refresh_from_db()
    assert project.version == before
    assert not ProjectQuote.objects.exists()


def test_create_submit_idempotency_frozen_snapshot_and_no_plan_establishment():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    replay = create(pm, payload)
    assert replay == row
    assert row["status"] == "SUBMITTED"
    assert row["unit_price"] == "1.123456"
    assert row["submitted_round_count"] == 1
    project.refresh_from_db()
    assert project.status == "QUOTING"
    assert post(pm, BASE, {**payload, "unit_price": "2"}).status_code == 409
    assert (
        pm.patch(
            f"{BASE}/{row['quote_id']}",
            {"version": row["version"], "unit_price": "3"},
            content_type="application/json",
        ).status_code
        == 409
    )
    task = ApprovalTask.objects.get(instance__approval_type="PROJECT_QUOTATION")
    assert task.details["snapshot"]["unit_price"] == "1.123456"
    result = review(pmo, row)
    assert result.status_code == 200, result.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert list(project.status_history.order_by("pk").values_list("to_status", flat=True))[-2:] == [
        "ESTABLISHED",
        "OPERATING",
    ]
    assert ApprovalAction.objects.filter(instance__approval_type="PROJECT_QUOTATION").count() == 1


def test_plan_waits_for_pm_start_and_legacy_establish_cannot_bypass():
    pmo, pm, project, _, payload = setup_quote()
    blocked = post(
        pmo,
        f"/api/v1/annotation-projects/projects/{project.pk}/delivery-action",
        dict(version=project.version, action="ESTABLISH", reason="禁止绕过"),
    )
    assert blocked.status_code == 409
    row = create(pm, {**payload, "project_plan": "十月执行"})
    assert review(pmo, row).status_code == 200
    project.refresh_from_db()
    assert project.status == "ESTABLISHED"
    started = post(
        pm,
        f"/api/v1/annotation-projects/projects/{project.pk}/delivery-action",
        dict(version=project.version, action="START", reason="PM开始"),
    )
    assert started.status_code == 200
    project.refresh_from_db()
    assert project.status == "OPERATING"


@pytest.mark.parametrize("unit_price", ["0", "-1", "1.1234567", "1000000000000"])
def test_price_validation_has_no_side_effects(unit_price):
    _, pm, _, _, payload = setup_quote()
    assert post(pm, BASE, {**payload, "unit_price": unit_price}).status_code == 422
    assert not ProjectQuote.objects.exists()


def test_unfinished_trial_cannot_quote():
    _, pm, _, _, payload = setup_quote(success=False)
    assert post(pm, BASE, payload).status_code == 409
    assert not ProjectQuote.objects.exists()
    assert not ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()


def test_four_returns_copy_new_round_keep_previous_frozen_and_versions():
    pmo, pm, project, _, payload = setup_quote()
    for number in range(1, 5):
        row = create(pm, {**payload, "idempotency_key": f"round-{number}"})
        assert row["round"] == number
        assert row["submitted_round_count"] == number
        assert review(pmo, row, "RETURN", " ").status_code == 422
        returned = review(pmo, row, "RETURN", "请修改价格")
        assert returned.status_code == 200, returned.content
        project.refresh_from_db()
        assert project.status == "WAITING_QUOTE"
        assert review(pmo, row, "RETURN", "冲突").status_code == 409
        assert (
            pm.patch(
                f"{BASE}/{row['quote_id']}",
                {"version": returned.json()["version"], "unit_price": "99"},
                content_type="application/json",
            ).status_code
            == 409
        )
    draft = create(pm, {**payload, "submit": False, "idempotency_key": "round-5"})
    assert draft["round"] == 5
    assert draft["previous_quote_id"] == row["quote_id"]
    assert draft["submitted_round_count"] == 4
    assert ProjectQuote.objects.filter(status="RETURNED", unit_price="1.123456").count() == 4


def test_draft_edit_submit_idempotency_and_self_review_denied():
    pmo, pm, _, _, payload = setup_quote()
    draft = create(pm, {**payload, "submit": False})
    updated = pm.patch(
        f"{BASE}/{draft['quote_id']}",
        {"version": draft["version"], "unit_price": "2.5"},
        content_type="application/json",
    )
    assert updated.status_code == 200, updated.content
    submission = dict(version=updated.json()["version"], idempotency_key="submit-draft")
    row = post(pmo, f"{BASE}/{draft['quote_id']}/submit", submission)
    assert row.status_code == 200, row.content
    assert post(pmo, f"{BASE}/{draft['quote_id']}/submit", submission).json() == row.json()
    assert review(pmo, row.json()).status_code == 403
    assert review(pm, row.json()).status_code == 403


def test_scope_and_reassignment_revoke_all_quote_access():
    _, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    stranger = _actor(
        "QUOTE-OTHER",
        permissions=(
            "annotation.view_project",
            "annotation.change_project",
            "annotation.view_quotation",
            "annotation.change_quotation",
        ),
    )
    assert stranger.get(BASE).json()["count"] == 0
    assert stranger.get(f"{BASE}/{row['quote_id']}").status_code == 404
    from modules.hr.models import Person

    project.pm = Person.objects.create(employee_no="NEW-QUOTE-PM", name="新PM")
    project.save()
    assert pm.get(f"{BASE}/{row['quote_id']}").status_code == 404
    assert post(pm, BASE, payload).status_code == 404


def test_legacy_candidate_upgrades_only_during_active_create():
    _, pm, project, _, payload = setup_quote(legacy=True)
    listing = pm.get(BASE, {"stage": "WAITING_QUOTE"})
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    assert listing.json()["summary"]["WAITING_QUOTE"] == 1
    assert (
        pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/quotation-context").status_code
        == 200
    )
    project.refresh_from_db()
    assert project.commercial_workflow_version == 1
    assert create(pm, payload)["status"] == "SUBMITTED"
    project.refresh_from_db()
    assert project.commercial_workflow_version == 2


def test_old_establishment_history_blocks_automatic_upgrade():
    _, pm, project, _, payload = setup_quote(legacy=True)
    ProjectStatusHistory.objects.create(
        project=project, from_status="QUOTING", to_status="ESTABLISHED"
    )
    assert post(pm, BASE, payload).status_code == 409
    assert not ProjectQuote.objects.exists()


def test_review_failure_rolls_back_quote_project_approval_and_events():
    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    event_count = ProjectQuoteEvent.objects.count()
    with (
        patch(
            "modules.annotation.use_cases.quotation_reviews.record_business_operation",
            side_effect=DatabaseError("test audit failure"),
        ),
        pytest.raises(DatabaseError),
    ):
        review(pmo, row)
    assert ProjectQuote.objects.get(pk=row["quote_id"]).status == "SUBMITTED"
    project.refresh_from_db()
    assert project.status == "QUOTING"
    assert ProjectQuoteEvent.objects.count() == event_count
    assert not ApprovalAction.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()


def test_quotation_todo_detail_and_review_use_current_project_scope():
    pmo, pm, _, _, payload = setup_quote()
    row = create(pm, payload)
    listing = pmo.get("/api/v1/approvals/todos").json()["items"]
    task = next(item for item in listing if item["type"] == "PROJECT_QUOTATION")
    assert task["quote_id"] == row["quote_id"]
    detail = pmo.get(f"/api/v1/approvals/todos/{task['id']}")
    assert detail.status_code == 200, detail.content
    assert detail.json()["quotation"]["quote_id"] == row["quote_id"]
    response = post(
        pmo,
        f"/api/v1/approvals/todos/{task['id']}/review",
        dict(version=row["version"], decision="APPROVE"),
    )
    assert response.status_code == 200, response.content


def test_submission_replays_frozen_response_after_review():
    pmo, pm, _, _, payload = setup_quote()
    draft = create(pm, {**payload, "submit": False})
    data = dict(version=draft["version"], idempotency_key="stable-response")
    submitted = post(pm, f"{BASE}/{draft['quote_id']}/submit", data).json()
    assert review(pmo, submitted).status_code == 200
    assert post(pm, f"{BASE}/{draft['quote_id']}/submit", data).json() == submitted
    assert create(pm, {**payload, "submit": False}) == draft


def test_copy_previous_fields_when_requote_payload_omits_them():
    pmo, pm, project, _, payload = setup_quote()
    first = create(
        pm, {**payload, "project_plan": "计划保留", "profit_url": "https://example.test/profit"}
    )
    assert review(pmo, first, "RETURN", "完善材料").status_code == 200
    draft = create(pm, {"project_id": project.pk, "submit": False, "idempotency_key": "copy"})
    assert draft["unit_price"] == "1.123456"
    assert draft["project_plan"] == "计划保留"
    assert draft["profit_url"] == "https://example.test/profit"
    assert draft["source"]["initiation_id"] is not None


def test_summary_does_not_depend_on_stage_or_page():
    _, pm, _, _, payload = setup_quote()
    create(pm, payload)
    response = pm.get(BASE, {"stage": "DRAFT", "limit": 1, "offset": 3})
    assert response.json()["count"] == 0
    assert response.json()["summary"]["SUBMITTED"] == 1
    assert pm.get(BASE, {"search": "不存在"}).json()["summary"]["SUBMITTED"] == 0


def test_quote_source_prevents_trial_correction():
    pmo, pm, _, trial, payload = setup_quote()
    create(pm, payload)
    trial.refresh_from_db()
    result = post(
        pmo,
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        dict(
            version=trial.version,
            result="FAILURE",
            reason="更正",
            failure_reason="原因",
            retrospective_content="复核内容",
        ),
    )
    assert result.status_code == 409, result.content


def test_wrong_project_profit_file_rejected_without_quote():
    from modules.integration.models import FileObject

    _, pm, _, _, payload = setup_quote()
    file = FileObject.objects.create(status="ACTIVE")
    response = post(pm, BASE, {**payload, "profit_file_id": file.pk})
    assert response.status_code == 404
    assert not ProjectQuote.objects.exists()


def test_list_database_queries_do_not_grow_per_v2_project():
    from django.contrib.auth import get_user_model
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from django.utils import timezone

    from modules.annotation import services
    from modules.annotation.models import Project, ProjectTrial, ProjectTrialResultRevision

    pmo, _, project, trial, _ = setup_quote()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        assert services.quotations(actor)["count"] == 1
    baseline = len(queries)
    for number in range(4):
        cloned = Project.objects.get(pk=project.pk)
        cloned.pk = None
        cloned.project_code = f"BATCH-QUOTE-{number}"
        cloned.project_name = cloned.project_code
        cloned.save()
        child_trial = ProjectTrial.objects.create(
            project=cloned, status="SUCCEEDED", result="SUCCESS"
        )
        ProjectTrialResultRevision.objects.create(
            trial=child_trial,
            revision=1,
            result="SUCCESS",
            recorded_by=actor,
            recorded_at=timezone.now(),
        )
    with CaptureQueriesContext(connection) as queries:
        assert services.quotations(actor)["count"] == 5
    assert len(queries) <= baseline + 3


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_creation_is_idempotent_and_only_one_active_quote(same_key):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.contrib.auth import get_user_model
    from django.db import connections
    from ninja.errors import HttpError

    from modules.annotation import services

    _, pm, _, _, payload = setup_quote()
    actor_id = pm.session["_auth_user_id"]
    barrier = Barrier(2)

    def attempt(number):
        try:
            actor = get_user_model().objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            result = services.quotation_create(
                actor,
                {
                    **payload,
                    "idempotency_key": "concurrent" if same_key else f"concurrent-{number}",
                },
            )
            return 200, result["quote_id"]
        except HttpError as error:
            return error.status_code, None
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sorted(status for status, _ in results) == ([200, 200] if same_key else [200, 409])
    assert ProjectQuote.objects.count() == 1
    assert ProjectQuoteEvent.objects.filter(action="SUBMIT").count() == 1
    assert ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").count() == 1


def test_explicit_pmo_template_quotation_grants_keep_all_scope():
    from django.contrib.auth.models import Group

    from modules.iam.models import User
    from modules.iam.services import initialize_project_roles, project_permission_scope

    initialize_project_roles()
    actor = User.objects.create(username="quote-template-pmo")
    actor.groups.add(Group.objects.get(name="ERP Project PMO"))
    assert project_permission_scope(actor, "annotation.view_quotation") == "all"
    assert project_permission_scope(actor, "annotation.change_quotation") == "all"


def test_actionable_stage_filters_all_actionable_states_before_pagination():
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    from modules.annotation.models import Project, ProjectTrial, ProjectTrialResultRevision

    pmo, pm, project, _, payload = setup_quote()
    actor = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    fixtures = [project]
    for number in range(4):
        cloned = Project.objects.get(pk=project.pk)
        cloned.pk = None
        cloned.project_code = f"ACTIONABLE-{number}"
        cloned.project_name = cloned.project_code
        cloned.save()
        trial = ProjectTrial.objects.create(project=cloned, result="SUCCESS", status="SUCCEEDED")
        ProjectTrialResultRevision.objects.create(
            trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
        )
        fixtures.append(cloned)
    create(
        pm,
        {
            **payload,
            "project_id": fixtures[1].pk,
            "idempotency_key": "action-draft",
            "submit": False,
        },
    )
    returned = create(
        pm, {**payload, "project_id": fixtures[2].pk, "idempotency_key": "action-return"}
    )
    assert review(pmo, returned, "RETURN", "补充").status_code == 200
    create(pm, {**payload, "project_id": fixtures[3].pk, "idempotency_key": "action-pending"})
    approved = create(
        pm, {**payload, "project_id": fixtures[4].pk, "idempotency_key": "action-success"}
    )
    assert review(pmo, approved).status_code == 200
    page = pm.get(BASE, {"stage": "ACTIONABLE", "offset": 1, "limit": 1})
    assert page.status_code == 200, page.content
    assert page.json()["count"] == 3
    assert len(page.json()["items"]) == 1
    assert page.json()["summary"] == {
        "WAITING_QUOTE": 1,
        "DRAFT": 1,
        "RETURNED": 1,
        "SUBMITTED": 1,
        "SUCCEEDED": 1,
        "LEGACY": 0,
    }
    all_rows = pm.get(BASE, {"stage": "ACTIONABLE"}).json()["items"]
    assert {item["stage"] for item in all_rows} == {"WAITING_QUOTE", "DRAFT", "RETURNED"}
    searched = pm.get(BASE, {"stage": "ACTIONABLE", "search": "ACTIONABLE-0"}).json()
    assert searched["count"] == 1
    assert searched["summary"]["DRAFT"] == 1
    assert searched["summary"]["SUBMITTED"] == 0


def test_quotation_todo_queries_do_not_grow_per_task():
    from django.contrib.auth import get_user_model
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from django.utils import timezone

    from modules.annotation import services as annotation_services
    from modules.annotation.models import Project, ProjectTrial, ProjectTrialResultRevision
    from modules.approval import services as approval_services

    pmo, pm, project, _, payload = setup_quote()
    row = create(pm, payload)
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    initiator = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    with CaptureQueriesContext(connection) as queries:
        listing = approval_services.todos(actor)
    assert listing["count"] == 1
    assert listing["items"][0]["can_review"] is True
    assert listing["items"][0]["quote_id"] == row["quote_id"]
    baseline = len(queries)
    for number in range(4):
        cloned = Project.objects.get(pk=project.pk)
        cloned.pk = None
        cloned.project_code = f"TODO-QUOTE-{number}"
        cloned.status = "WAITING_QUOTE"
        cloned.project_name = cloned.project_code
        cloned.save()
        trial = ProjectTrial.objects.create(project=cloned, result="SUCCESS", status="SUCCEEDED")
        ProjectTrialResultRevision.objects.create(
            trial=trial, revision=1, result="SUCCESS", recorded_by=actor, recorded_at=timezone.now()
        )
        annotation_services.quotation_create(
            initiator, {**payload, "project_id": cloned.pk, "idempotency_key": f"todo-{number}"}
        )
    with CaptureQueriesContext(connection) as queries:
        listing = approval_services.todos(actor)
    assert listing["count"] == 5
    assert all(item["can_review"] for item in listing["items"])
    assert len(queries) <= baseline + 3


@pytest.mark.parametrize("operation", ["create", "submit"])
def test_pre_subproject_quotation_replay_preserves_frozen_response(operation):
    pmo, pm, project, _, payload = setup_quote()
    if operation == "create":
        row = create(pm, payload)
        url, body, response_key = BASE, payload, "create_response"
    else:
        row = create(pm, {**payload, "submit": False})
        url = f"{BASE}/{row['quote_id']}/submit"
        body = {"version": row["version"], "idempotency_key": "historical-submit"}
        response_key = "submit_response"
        row = post(pm, url, body).json()
    quote = ProjectQuote.objects.get(pk=row["quote_id"])
    frozen = quote.details[response_key]
    for key in ("project_type", "source_type", "source_application_id"):
        frozen.pop(key)
    frozen["source"].pop("project_type")
    quote.save(update_fields=["details"])
    assert review(pmo, row).status_code == 200
    result = post(pm, url, body)
    assert result.status_code == 200, result.content
    replay = result.json()
    assert replay["status"] == "SUBMITTED"
    assert replay["version"] == row["version"]
    assert replay["project_type"] == replay["source_type"] == "ORDINARY"
    assert replay["source_application_id"] is None
    quote.refresh_from_db()
    assert quote.details[response_key] == frozen
    assert ProjectQuote.objects.count() == 1
