from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from ninja.errors import HttpError

from modules.annotation import services
from modules.annotation.models import Project, ProjectQuote
from modules.iam.models import FeishuIdentity

from . import test_subproject_applications as foundation_tests
from . import test_subproject_reviews as review_tests

subproject_fixture = foundation_tests.subproject_fixture
review_fixture = review_tests.review_fixture

pytestmark = pytest.mark.django_db


def test_child_project_quote_history_and_overview_are_readable(review_fixture):
    f = review_fixture
    result = f.approve(f.submit())
    actor = f.reviewer
    project_id = result["project_id"]
    detail = services.project_detail(actor, project_id)
    assert detail["project_type"] == "SUBPROJECT"
    assert detail["requirement_id"] is None and detail["requirement_name"] == ""
    assert detail["requirement_code"] is None
    assert detail["can_view_trial"] is False
    assert detail["non_applicable_stages"] == ["REQUIREMENT", "TRIAL", "QUOTATION_REVIEW"]
    assert services.project_history(actor, project_id)["application"]["id"] == result["id"]
    assert services.projects(actor)["count"] == 1
    assert services.project_overview(actor)["items"][0]["project_type"] == "SUBPROJECT"
    context = services.quotation_context(actor, project_id)
    assert context["source"]["requirement_id"] is None
    assert context["latest_quote"]["source_type"] == "SUBPROJECT"
    assert context["latest_quote"]["source_application_id"] == result["id"]
    for code in ("can_create", "can_edit", "can_submit", "can_review", "can_requote"):
        assert context["capabilities"][code] is False
    assert context["capabilities"]["can_request_amendment"] is True
    assert context["capabilities"]["can_apply_amendment"] is True
    assert services.quotations(actor)["summary"]["SUCCEEDED"] == 1
    assert services.acceptance_project_options(actor)["items"][0]["id"] == project_id
    assert services.project_settlement_summary(actor, project_id)


def test_child_http_contracts_handle_null_requirement_and_todo(review_fixture):
    f = review_fixture
    draft = f.draft()
    client = Client()
    client.force_login(f.creator)
    identity = FeishuIdentity.objects.get(user=f.creator)
    session = client.session
    session["feishu_identity_id"] = identity.pk
    session.save()
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = f.creator.auth_version
    session.save()
    response = client.post(
        f"/api/v1/annotation-projects/subprojects/applications/{draft['id']}/submit",
        {"version": draft["version"], "idempotency_key": str(uuid4())},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content


@pytest.mark.parametrize("operation", ["create", "update", "submit", "review"])
def test_first_round_child_quote_write_paths_are_fenced(review_fixture, operation):
    f = review_fixture
    result = f.approve(f.submit())
    quote = ProjectQuote.objects.get(project_id=result["project_id"])
    actor = f.reviewer
    data = {"version": quote.version, "idempotency_key": str(uuid4())}
    with pytest.raises(HttpError) as error:
        if operation == "create":
            services.quotation_create(
                actor, {"project_id": quote.project_id, "idempotency_key": str(uuid4())}
            )
        elif operation == "update":
            services.quotation_update(
                actor, quote.pk, {"version": quote.version, "unit_price": "4"}
            )
        elif operation == "submit":
            services.quotation_submit(actor, quote.pk, data)
        else:
            services.quotation_review(
                actor, quote.pk, {"version": quote.version, "decision": "APPROVE"}
            )
    assert error.value.status_code == 409
    quote.refresh_from_db()
    assert quote.unit_price == Decimal("2.125000") and quote.status == "SUCCEEDED"


@pytest.mark.parametrize("transport", ["service", "http"])
@pytest.mark.parametrize("operation", ["context", "history", "preview", "request", "direct"])
def test_child_quote_amendments_preserve_initial_approval_and_selective_history(
    review_fixture, operation, transport
):
    from copy import deepcopy

    from tests.granular_helpers import grant_operation

    from modules.annotation.models import (
        AcceptanceBatch,
        ProjectInitiationRequest,
        QuotationAmendment,
    )

    f = review_fixture
    result = f.approve(f.submit())
    quote = ProjectQuote.objects.get(project_id=result["project_id"])
    application = ProjectInitiationRequest.objects.get(pk=result["id"])
    original = deepcopy((application.quotation, application.details, application.snapshot))
    if operation == "request":
        grant_operation(f.person, "annotation.adjust_quotation_history", "self")
        f.amendment_policy()
    batch = services.acceptance_create(
        f.reviewer,
        {
            "project_id": quote.project_id,
            "title": "子项目原验收",
            "amount": "100.00",
            "idempotency_key": "child-original",
        },
    )
    payload = {
        "version": quote.version,
        "pricing_method": "计件",
        "unit_price": "3.500000",
        "reason": "客户确认子项目新价格，原立项审批事实保留",
        "history": [{"batch_id": batch["acceptance_id"], "target_amount": "80.00"}],
    }
    suffix = {
        "context": "quotation-amendment-context",
        "history": "quotation-history-candidates",
        "preview": "quotation-amendments/preview",
        "request": "quotation-amendments",
        "direct": "quotation-amendments",
    }[operation]
    if operation in {"request", "direct"}:
        payload |= {
            "preview_fingerprint": "0" * 64,
            "idempotency_key": str(uuid4()),
            "direct": operation == "direct",
        }
    if transport == "http":
        client = Client()
        client.force_login(f.reviewer)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.reviewer).pk
        session["iam_auth_version"] = f.reviewer.auth_version
        session.save()
        path = f"/api/v1/annotation-projects/projects/{quote.project_id}/{suffix}"
        if operation in {"request", "direct"}:
            preview = client.post(
                f"/api/v1/annotation-projects/projects/{quote.project_id}/quotation-amendments/preview",
                {
                    key: value
                    for key, value in payload.items()
                    if key not in {"preview_fingerprint", "idempotency_key", "direct"}
                },
                content_type="application/json",
            )
            assert preview.status_code == 200, preview.content
            payload["preview_fingerprint"] = preview.json()["fingerprint"]
        response = (
            client.get(path)
            if operation in {"context", "history"}
            else client.post(path, payload, content_type="application/json")
        )
        assert response.status_code == 200, response.content
        result_data = response.json()
    else:
        if operation == "context":
            result_data = services.quotation_amendment_context(f.reviewer, quote.project_id)
        elif operation == "history":
            result_data = services.quotation_history_candidates(f.reviewer, quote.project_id)
        elif operation == "preview":
            result_data = services.quotation_amendment_preview(
                f.reviewer, quote.project_id, payload
            )
        else:
            preview_data = {
                key: value
                for key, value in payload.items()
                if key not in {"preview_fingerprint", "idempotency_key", "direct"}
            }
            payload["preview_fingerprint"] = services.quotation_amendment_preview(
                f.reviewer, quote.project_id, preview_data
            )["fingerprint"]
            result_data = services.quotation_amendment_submit(f.reviewer, quote.project_id, payload)
    before_version = quote.version
    quote.refresh_from_db()
    applied = operation == "direct"
    assert quote.unit_price == Decimal("3.500000" if applied else "2.125000")
    assert quote.version == before_version + int(applied)
    assert AcceptanceBatch.objects.get(pk=batch["acceptance_id"]).amount == Decimal(
        "80.00" if applied else "100.00"
    )
    if operation in {"request", "direct"}:
        assert result_data["status"] == ("APPLIED" if applied else "SUBMITTED")
        assert QuotationAmendment.objects.count() == 1
    else:
        assert not QuotationAmendment.objects.exists()
    application.refresh_from_db()
    assert (application.quotation, application.details, application.snapshot) == original
    assert quote.source == "SUBPROJECT" and quote.source_application_id == application.pk


def test_ordinary_quote_still_requires_trial_and_child_source_requires_application(review_fixture):
    f = review_fixture
    result = f.approve(f.submit())
    quote = ProjectQuote.objects.get(project_id=result["project_id"])
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.filter(pk=quote.pk).update(source="ORDINARY", source_application=None)
    with pytest.raises(IntegrityError), transaction.atomic():
        ProjectQuote.objects.filter(pk=quote.pk).update(source_application=None)


def test_child_draft_is_findable_without_requirement_pool_permission(review_fixture):
    f = review_fixture
    draft = f.draft()
    page = services.application_candidates(f.creator, offset=0, limit=1)
    assert page["count"] == 1
    assert page["items"][0]["application_id"] == draft["id"]
    assert page["items"][0]["project_type"] == "SUBPROJECT"
    submitted = f.submit(draft)
    assert services.applications(f.reviewer, stage="PENDING")["count"] == 1
    f.approve(submitted)
    assert services.applications(f.reviewer, stage="APPROVED")["count"] == 1


def test_child_accepted_quote_is_source_for_new_acceptance(review_fixture):
    from modules.annotation.use_cases.acceptance_v2 import acceptance_source

    f = review_fixture
    result = f.approve(f.submit())
    project = Project.objects.get(pk=result["project_id"])
    source = acceptance_source(project)
    assert (source["pricing_method"], source["unit_price"], source["currency"]) == (
        "计件",
        "2.125000",
        "CNY",
    )
    acceptance = services.acceptance_create(
        f.reviewer,
        {
            "project_id": project.pk,
            "title": "子项目首期",
            "is_final": False,
            "amount": "12.50",
            "idempotency_key": "child-first",
        },
    )
    assert acceptance["source"]["unit_price"] == "2.125000"


def test_child_application_read_budget_is_bounded(review_fixture):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    f = review_fixture
    f.draft()
    with CaptureQueriesContext(connection) as queries:
        assert services.applications(f.creator)["count"] == 1
    baseline = len(queries)
    for number in range(8):
        f.draft(idempotency_key=f"budget-{number}")
    with CaptureQueriesContext(connection) as queries:
        rows = services.applications(f.creator)
    assert rows["count"] == 9
    assert all(item["can_submit"] for item in rows["items"])
    assert len(queries) <= baseline + 2, (baseline, len(queries))


def test_child_http_review_quote_project_and_null_read_contracts(review_fixture):
    f = review_fixture
    submitted = f.submit()
    client = Client()
    client.force_login(f.reviewer)
    identity = FeishuIdentity.objects.get(user=f.reviewer)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = f.reviewer.auth_version
    session.save()
    task_id = submitted["todo_id"]
    response = client.get(f"/api/v1/approvals/todos/{task_id}")
    assert response.status_code == 200, response.content
    assert response.json()["application"]["requirement_id"] is None
    key = str(uuid4())
    response = client.post(
        f"/api/v1/approvals/todos/{task_id}/review",
        {"version": submitted["version"], "decision": "APPROVE", "idempotency_key": key},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["project_type"] == "SUBPROJECT" and result["approval_event_id"]
    base = "/api/v1/annotation-projects"
    for endpoint in [
        f"/projects/{result['project_id']}",
        f"/projects/{result['project_id']}/history",
        f"/projects/{result['project_id']}/quotation-context",
        f"/quotations/{result['confirmed_quote_id']}",
        "/projects",
        "/quotations",
        "/projects/overview",
    ]:
        response = client.get(base + endpoint)
        assert response.status_code == 200, (endpoint, response.content)
    response = client.post(
        f"/api/v1/approvals/todos/{task_id}/review",
        {"version": submitted["version"], "decision": "APPROVE", "idempotency_key": key},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["approval_event_id"] == result["approval_event_id"]


def test_preflight_accepts_typed_child_while_reporting_legacy_unresolved_parent(review_fixture):
    f = review_fixture
    result = f.approve(f.submit())
    report = services.project_v1_preflight()
    issue_ids = {
        row_id
        for issue in report["issues"]
        if issue["table"] == "project" and issue["issue"] == "legacy_project_backfill"
        for row_id in issue["ids"]
    }
    assert result["project_id"] not in issue_ids
    assert f.parent.pk in issue_ids


def test_withdrawn_child_is_findable_and_reopenable_through_real_session_http(review_fixture):
    f = review_fixture
    draft = f.draft()
    client = Client(raise_request_exception=False)
    client.force_login(f.creator)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.creator).pk
    session["iam_auth_version"] = f.creator.auth_version
    session.save()
    base = "/api/v1/annotation-projects"
    response = client.post(
        f"{base}/subprojects/applications/{draft['id']}/submit",
        {"version": draft["version"], "idempotency_key": str(uuid4())},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    submitted = response.json()
    response = client.post(
        f"{base}/subprojects/applications/{draft['id']}/withdraw",
        {
            "version": submitted["version"],
            "idempotency_key": str(uuid4()),
            "reason": "补充资料后重提",
        },
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    withdrawn = response.json()
    assert withdrawn["status"] == "WITHDRAWN"
    query = {"search": "新运行子项目", "offset": 0, "limit": 1}
    response = client.get(f"{base}/applications/candidates", query)
    assert response.status_code == 200, response.content
    candidates = response.json()
    assert candidates["count"] == 1
    assert len(candidates["items"]) == 1
    assert candidates["items"][0] == {
        "kind": "APPLICATION",
        "project_type": "SUBPROJECT",
        "parent_id": f.parent.pk,
        "row_key": f"APPLICATION:{draft['id']}",
        "requirement_id": None,
        "requirement_code": None,
        "application_id": draft["id"],
        "project_code": None,
        "project_name": "新运行子项目",
        "customer_name": "主项目客户",
        "pm_name": "测试人员",
        "task_type": "标注",
        "status": "WITHDRAWN",
        "updated_at": withdrawn["updated_at"],
    }
    response = client.get(f"{base}/applications/{draft['id']}")
    assert response.status_code == 200, response.content
    reopened = response.json()
    assert reopened["can_edit"] and reopened["can_submit"]
    assert reopened["quotation"]["unit_price"] == "2.125000"
    response = client.post(
        f"{base}/subprojects/applications/{draft['id']}/submit",
        {"version": reopened["version"], "idempotency_key": str(uuid4())},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["todo_id"] != submitted["todo_id"]
    assert client.get(f"{base}/applications/candidates", query).json()["count"] == 0


@pytest.mark.parametrize("pmo,denied", [(False, False), (False, True), (True, False), (True, True)])
@pytest.mark.parametrize("composite", [True, False])
def test_returned_child_todo_preserves_legacy_detail_or_composite_snapshot(
    review_fixture, pmo, denied, composite
):
    from django.contrib.auth.models import Permission
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import attach_company_fixture, grant_operation

    from modules.approval import services as approvals

    f = review_fixture
    submitted = f.submit() if composite else f.legacy_submit()
    services.review_subproject_application(
        f.reviewer,
        submitted["id"],
        {
            "version": submitted["version"],
            "decision": "RETURN",
            "reason": "补资料",
            "idempotency_key": str(uuid4()),
        },
    )
    if pmo:
        attach_company_fixture(f.person)
        for code in ("direct_create_project", "assign_application_pm", "manage_all_projects"):
            f.creator.user_permissions.add(
                Permission.objects.get(content_type__app_label="annotation", codename=code)
            )
            grant_operation(f.person, "annotation." + code, "all")
        grant_operation(f.person, "annotation.view_application", "all")
        grant_operation(f.person, "annotation.edit_application", "all")
        grant_operation(f.person, "annotation.bypass_quotation_review", "all")
    if denied:
        grant_operation(f.person, "annotation.create_subproject", "all", effect="deny")
    direct = services.application_detail(f.creator, submitted["id"])
    with CaptureQueriesContext(connection) as queries:
        detail = approvals.todo_detail(f.creator, submitted["todo_id"])
        todo = detail["application"]
    keys = (
        "can_edit",
        "can_submit",
        "can_direct_initiate",
        "can_assign_pm",
        "can_convert_to_direct",
    )
    if composite:
        assert todo is None
        assert detail["submitted_snapshot"]["quotation"]["unit_price"] == "2.125000"
    else:
        assert {key: todo[key] for key in keys} == {key: direct[key] for key in keys}
    assert direct["can_edit"] is (not denied)
    assert direct["can_submit"] is (not pmo and not denied)
    assert direct["can_direct_initiate"] is (pmo and not denied)
    assert direct["can_assign_pm"] is (not denied)
    assert len(queries) <= 70, len(queries)
    if pmo:
        grant_operation(f.person, "annotation.assign_application_pm", "all", effect="deny")
        assert not services.application_detail(f.creator, submitted["id"])["can_assign_pm"]
        todo = approvals.todo_detail(f.creator, submitted["todo_id"])["application"]
        assert todo is None if composite else not todo["can_assign_pm"]
