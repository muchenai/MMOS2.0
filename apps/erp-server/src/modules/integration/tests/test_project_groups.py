from types import SimpleNamespace

import httpx
import pytest
from tests.granular_helpers import attach_company_fixture, grant_operation

from modules.annotation.tests import test_subproject_applications as foundation_tests
from modules.annotation.tests import test_subproject_reviews as review_tests
from modules.hr.models import EmploymentAssignment, Person
from modules.integration import services
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig, FeishuTenant
from modules.organization.models import Organization

subproject_fixture = foundation_tests.subproject_fixture
review_fixture = review_tests.review_fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def group_fixture(review_fixture, settings, monkeypatch):
    f = review_fixture
    grant_operation(f.person, "annotation.view_project", "self")
    settings.FEISHU_PROJECT_GROUPS_ENABLED = True
    # The same-app fixture is deliberate; distinct business apps are exercised below.
    settings.FEISHU_PROJECT_APP_ID = "granular-tests"
    settings.FEISHU_PROJECT_APP_SECRET = "synthetic-project-secret"
    company = attach_company_fixture(f.person)
    attach_company_fixture(f.pa_person)
    attach_company_fixture(f.reviewer_person)
    department = Organization.objects.create(
        organization_code="group-pmo", organization_name="PMO", company=company, parent=company
    )
    staff = Person.objects.create(
        employee_no="staff-no-login",
        name="PMO staff",
        company=company,
        organization=department,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=staff, company=company, organization=department, effective_from="2026-01-01"
    )
    f.person.employment_status = "EMPLOYED"
    f.person.save()
    f.reviewer_person.employment_status = "EMPLOYED"
    f.reviewer_person.save()
    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    sync = FeishuSyncConfig.objects.create(app_id="granular-tests", tenant=tenant, company=company)
    for person in (f.person, f.pa_person, f.reviewer_person, staff):
        FeishuPersonMapping.objects.create(
            app_id=sync.app_id,
            tenant=tenant,
            person=person,
            open_id=f"ou_{person.pk}",
            employee_no_snapshot=person.employee_no,
        )
    assert hasattr(services, "update_project_group_configuration"), (
        "project group configuration service is absent"
    )
    config = services.update_project_group_configuration(
        f.reviewer,
        sync.pk,
        {
            "version": 0,
            "idempotency_key": "initial",
            "enabled": True,
            "person_ids": [f.reviewer_person.pk],
            "department_ids": [department.pk],
        },
    )
    calls, name, members, owner = [], [], [], []
    member_statuses = {
        f"ou_{p.pk}": {"is_frozen": False, "is_resigned": False}
        for p in (f.person, f.pa_person, f.reviewer_person, staff)
    }

    def transport(request):
        import json

        calls.append(request)
        path = request.url.path
        if path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        if path == "/open-apis/contact/v3/users/batch":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {"open_id": oid, "status": member_statuses[oid]}
                            for oid in request.url.params.get_list("user_ids")
                            if oid in member_statuses
                        ]
                    },
                },
            )
        if request.method == "POST":
            data = json.loads(request.content)
            assert "owner_id" in data and data["owner_id"] not in data["user_id_list"]
            assert "set_bot_manager" not in request.url.params
            name[:] = [data["name"]]
            owner[:] = [data["owner_id"]]
            members[:] = [data["owner_id"], *data["user_id_list"]]
            return httpx.Response(200, json={"code": 0, "data": {"chat_id": "oc_test"}})
        if path.endswith("/is_in_chat"):
            data = {"is_in_chat": True}
        elif path.endswith("/members"):
            data = {
                "items": [
                    {"member_id_type": "open_id", "member_id": v, "tenant_key": "test-tenant"}
                    for v in members
                ],
                "has_more": False,
            }
        else:
            assert request.url.params.get("user_id_type") == "open_id"
            data = {
                "name": name[0],
                "owner_id": owner[0] if owner else "",
                "owner_id_type": "open_id",
                "chat_mode": "group",
                "chat_type": "private",
                "external": False,
                "tenant_key": "test-tenant",
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    real_enqueue = project_groups.enqueue_project_group
    monkeypatch.setattr(project_groups, "enqueue_project_group", lambda request_id: None)
    return SimpleNamespace(
        **vars(f),
        company=company,
        department=department,
        staff=staff,
        sync=sync,
        config=config,
        calls=calls,
        name=name,
        members=members,
        owner=owner,
        member_statuses=member_statuses,
        transport=transport,
        enqueue=real_enqueue,
    )


def test_duplicate_approval_delivery_creates_complete_group_once(group_fixture):
    f = group_fixture
    from modules.integration.models import ProjectGroupRequest

    approved = f.approve(f.submit())
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    first = services.schedule_project_group_creation(
        row.application_kind, row.application_id, row.approval_round, row.snapshot
    )
    assert first.request_id == row.pk
    services.execute_project_group_creation(row.pk)
    services.execute_project_group_creation(row.pk)
    result = services.project_group_result(f.creator, row.project_id)
    assert result["state"] == "SUCCEEDED"
    assert result["chat_id"] == "oc_test"
    assert result["group_name"] == f"主项目客户 · 主项目 · {approved['project_code']}"
    assert set(f.members) == {
        f"ou_{p.pk}" for p in (f.person, f.pa_person, f.reviewer_person, f.staff)
    }
    assert len([r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]) == 1
    assert "open_id" not in str(result)


def test_submission_freezes_members_and_missing_identity_fails_without_post(group_fixture):
    f = group_fixture
    from modules.integration.models import ProjectGroupRequest

    submitted = f.submit()
    FeishuPersonMapping.objects.filter(person=f.staff).delete()
    approved = f.approve(submitted)
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    services.execute_project_group_creation(row.pk)
    row.refresh_from_db()
    assert row.state == "FAILED"
    assert not f.calls
    assert services.project_group_result(f.creator, row.project_id)["reason"]


def test_pmo_person_without_current_assignment_is_not_silently_omitted(group_fixture):
    f = group_fixture
    EmploymentAssignment.objects.filter(person=f.staff).delete()
    approved = f.approve(f.submit())
    services.recover_project_group_deliveries()
    from modules.integration.models import ProjectGroupRequest

    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert row.state == "FAILED"
    assert row.reason_code == "department_ambiguous"
    assert not f.calls


def approved_request(f):
    from modules.integration.models import ProjectGroupRequest

    result = f.approve(f.submit())
    services.recover_project_group_deliveries()
    return ProjectGroupRequest.objects.get(project_id=result["project_id"])


@pytest.mark.parametrize("eventually_available", [True, False])
@pytest.mark.parametrize("direct_start", [True, False])
def test_transient_member_read_recovers_with_bounded_durable_deliveries(
    group_fixture, monkeypatch, eventually_available, direct_start
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration import tasks
    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)
    frozen = row.snapshot
    reads, delivered = [], []

    def transport(request):
        if request.url.path.endswith("/users/batch"):
            reads.append(request)
            if not eventually_available or len(reads) == 1:
                raise httpx.ConnectError("synthetic temporary failure", request=request)
        return f.transport(request)

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    monkeypatch.setattr(project_groups, "enqueue_project_group", f.enqueue)
    monkeypatch.setattr(tasks.execute_project_group_task, "delay", delivered.append)
    if direct_start:
        request_id = row.pk
    else:
        f.enqueue(row.pk)
        request_id = delivered.pop()
    assert services.execute_project_group_creation(request_id) == "PENDING"
    row.refresh_from_db()
    assert row.reason_code == "member_status_retry_pending"
    assert row.attempt_started_at is None and not row.chat_id
    assert row.lease_until is None and row.delivery_attempts == 1
    assert row.snapshot == frozen
    assert services.execute_project_group_creation(row.pk) == "PENDING"
    f.enqueue(row.pk)
    services.recover_project_group_deliveries()
    assert not delivered  # Keep the previous delivery timestamp; no immediate retry loop.
    assert len(reads) == 1

    for attempt in range(2, 4):
        row.delivery_at = timezone.now() - timedelta(minutes=6)
        row.save(update_fields=["delivery_at"])
        services.recover_project_group_deliveries()
        assert len(delivered) == 1
        state = services.execute_project_group_creation(delivered.pop())
        row.refresh_from_db()
        assert row.delivery_attempts == attempt
        if eventually_available:
            assert state == "SUCCEEDED"
            break
        assert state == ("PENDING" if attempt < 3 else "FAILED")

    services.recover_project_group_deliveries()
    assert not delivered
    creates = [r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]
    assert len(creates) == (1 if eventually_available else 0)
    if not eventually_available:
        assert row.reason_code == "member_status_retry_exhausted"
        assert row.attempt_started_at is None
        assert "重试上限" in services.project_group_result(f.creator, row.project_id)["reason"]


def test_legacy_member_read_failure_can_resume_before_create_only(group_fixture):
    from django.utils import timezone
    from ninja.errors import HttpError

    f = group_fixture
    row = approved_request(f)
    row.state, row.reason_code = "FAILED", "member_status_unavailable"
    row.save()
    assert services.resume_project_group_creation(row.pk) == "PENDING"
    row.refresh_from_db()
    row.state, row.reason_code, row.attempt_started_at = (
        "FAILED",
        "member_status_unavailable",
        timezone.now(),
    )
    row.save()
    with pytest.raises(HttpError):
        services.resume_project_group_creation(row.pk)
    assert not f.calls


def test_direct_maintenance_resumes_cannot_reuse_the_same_delivery_budget(group_fixture):
    from ninja.errors import HttpError

    f = group_fixture
    row = approved_request(f)
    del f.member_statuses[f"ou_{f.staff.pk}"]
    for attempt in range(1, 4):
        assert services.execute_project_group_creation(row.pk) == "FAILED"
        row.refresh_from_db()
        assert row.reason_code == "member_status_unavailable"
        assert row.delivery_attempts == attempt
        if attempt < 3:
            assert services.resume_project_group_creation(row.pk) == "PENDING"
    with pytest.raises(HttpError):
        services.resume_project_group_creation(row.pk)
    assert row.attempt_started_at is None and not row.chat_id
    assert not [r for r in f.calls if r.url.path.endswith("/chats")]


def test_expired_precreate_leases_cannot_repeat_member_reads_without_budget(
    group_fixture, monkeypatch
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.models import ProjectGroupRequest
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)

    def transport(request):
        response = f.transport(request)
        if request.url.path.endswith("/users/batch"):
            ProjectGroupRequest.objects.filter(pk=row.pk).update(
                lease_until=timezone.now() - timedelta(seconds=1)
            )
        return response

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    assert services.execute_project_group_creation(row.pk) == "RUNNING"
    for attempt in (2, 3):
        assert services.reconcile_project_group_results() == 1
        row.refresh_from_db()
        assert row.delivery_attempts == attempt
        assert row.state == "RUNNING" and row.attempt_started_at is None
    services.reconcile_project_group_results()
    row.refresh_from_db()
    assert row.state == "FAILED" and row.reason_code == "member_status_retry_exhausted"
    assert row.lease_until is None
    assert len([r for r in f.calls if r.url.path.endswith("/users/batch")]) == 3
    assert not [r for r in f.calls if r.url.path.endswith("/chats")]


def test_execution_excludes_feishu_inactive_members_without_rewriting_approval(group_fixture):
    f = group_fixture
    row = approved_request(f)
    original = row.snapshot
    f.member_statuses[f"ou_{f.staff.pk}"] = {"is_frozen": True, "is_resigned": True}
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    assert f"ou_{f.staff.pk}" not in f.members
    row.refresh_from_db()
    assert row.snapshot == original
    assert row.excluded_members == [
        {"person_id": f.staff.pk, "is_frozen": True, "is_resigned": True}
    ]
    result = services.project_group_result(f.creator, row.project_id)
    assert result["excluded_member_count"] == 1
    assert (
        result["member_count"]
        == result["verified_member_count"]
        == len(original["audience"]["members"]) - 1
    )


def test_missing_member_status_blocks_create_without_omitting_unknown_people(group_fixture):
    f = group_fixture
    row = approved_request(f)
    del f.member_statuses[f"ou_{f.staff.pk}"]
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    row.refresh_from_db()
    assert row.attempt_started_at is None
    assert not [r for r in f.calls if r.url.path.endswith("/chats")]


def test_all_inactive_members_never_creates_an_empty_group(group_fixture):
    f = group_fixture
    row = approved_request(f)
    for status in f.member_statuses.values():
        status["is_frozen"] = True
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    row.refresh_from_db()
    assert row.reason_code == "no_active_members"
    assert row.attempt_started_at is None
    assert not [r for r in f.calls if r.url.path.endswith("/chats")]


def test_known_rejection_resume_requires_explicit_operator_choice(group_fixture):
    from django.utils import timezone
    from ninja.errors import HttpError

    f = group_fixture
    row = approved_request(f)
    row.state, row.reason_code, row.attempt_started_at = (
        "FAILED",
        "upstream_rejected",
        timezone.now(),
    )
    row.save()
    with pytest.raises(HttpError):
        services.resume_project_group_creation(row.pk)
    assert (
        services.resume_project_group_creation(row.pk, allow_confirmed_rejection=True) == "PENDING"
    )
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"


def test_project_list_exposes_only_verified_group_link(group_fixture):
    from modules.annotation import services as annotation

    f = group_fixture
    row = approved_request(f)
    for state, chat_id, expected in [
        ("SUCCEEDED", "oc_test", "oc_test"),
        ("UNKNOWN", "oc_test", ""),
        ("FAILED", "", ""),
    ]:
        row.state, row.chat_id = state, chat_id
        row.save(update_fields=["state", "chat_id"])
        result = next(
            p for p in annotation.projects(f.creator)["items"] if p["project_id"] == row.project_id
        )
        assert result["project_group_state"] == state
        assert result["project_group_chat_id"] == expected


def test_disabled_group_can_resume_once_without_changing_frozen_members(group_fixture, settings):
    f = group_fixture
    row = approved_request(f)
    frozen = row.snapshot
    settings.FEISHU_PROJECT_GROUPS_ENABLED = False
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    settings.FEISHU_PROJECT_GROUPS_ENABLED = True
    assert services.resume_disabled_project_group_creation(row.pk) == "PENDING"
    assert services.resume_disabled_project_group_creation(row.pk) == "PENDING"
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    row.refresh_from_db()
    assert row.snapshot == frozen
    assert services.resume_disabled_project_group_creation(row.pk) == "SUCCEEDED"
    assert len([r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]) == 1


@pytest.mark.parametrize("change", ["unknown", "chat", "attempt", "identity", "disabled"])
def test_disabled_group_resume_rejects_unsafe_or_changed_requests(group_fixture, settings, change):
    from django.utils import timezone
    from ninja.errors import HttpError

    f = group_fixture
    row = approved_request(f)
    row.state, row.reason_code = "FAILED", "execution_disabled"
    if change == "unknown":
        row.state = "UNKNOWN"
    elif change == "chat":
        row.chat_id = "oc_observed"
    elif change == "attempt":
        row.attempt_started_at = timezone.now()
    elif change == "identity":
        FeishuPersonMapping.objects.filter(person=f.staff).delete()
    else:
        settings.FEISHU_PROJECT_GROUPS_ENABLED = False
    row.save()
    with pytest.raises(HttpError):
        services.resume_disabled_project_group_creation(row.pk)
    assert not f.calls


def test_timeout_never_creates_again_and_keeps_operating_approval(group_fixture, monkeypatch):
    from modules.annotation.models import Project, ProjectInitiationRequest
    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)
    attempts = []

    def timeout(request):
        if request.url.path.endswith("/chats"):
            attempts.append(request)
            raise httpx.ReadTimeout("private upstream message")
        return f.transport(request)

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(timeout)),
    )
    assert services.execute_project_group_creation(row.pk) == "UNKNOWN"
    services.execute_project_group_creation(row.pk)
    services.reconcile_project_group_results()
    assert len(attempts) == 1
    assert Project.objects.get(pk=row.project_id).status == "OPERATING"
    assert ProjectInitiationRequest.objects.get(pk=row.application_id).status == "APPROVED"


def test_known_chat_reconciles_only_get_and_success_is_immutable(group_fixture, monkeypatch):
    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)
    failed = [True]

    def transport(request):
        if (
            failed[0]
            and request.method == "GET"
            and request.url.path.startswith("/open-apis/im/v1/chats/")
        ):
            raise httpx.ReadTimeout("verification interrupted")
        return f.transport(request)

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    assert services.execute_project_group_creation(row.pk) == "UNKNOWN"
    row.refresh_from_db()
    assert row.chat_id == "oc_test"
    failed[0] = False
    services.reconcile_project_group_results()
    row.refresh_from_db()
    assert row.state == "SUCCEEDED"
    FeishuPersonMapping.objects.filter(person=f.staff).delete()
    services.execute_project_group_creation(row.pk)
    row.refresh_from_db()
    assert row.state == "SUCCEEDED"
    assert len([r for r in f.calls if r.url.path.endswith("/chats")]) == 1


def test_config_changes_after_submission_do_not_replace_frozen_audience(group_fixture):
    from modules.integration.models import ProjectGroupRequest

    f = group_fixture
    submitted = f.submit()
    services.update_project_group_configuration(
        f.reviewer,
        f.sync.pk,
        {
            "version": 1,
            "idempotency_key": "change",
            "enabled": True,
            "person_ids": [f.person.pk],
            "department_ids": [f.person.organization_id],
        },
    )
    EmploymentAssignment.objects.filter(person=f.staff).update(organization=f.person.organization)
    approved = f.approve(submitted)
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    assert set(f.members) == {
        f"ou_{p.pk}" for p in (f.person, f.pa_person, f.reviewer_person, f.staff)
    }


@pytest.mark.parametrize("fault", ["disabled", "offboard", "mapping_changed", "tenant", "app"])
def test_current_revocations_fail_without_http(group_fixture, settings, fault):
    f = group_fixture
    row = approved_request(f)
    if fault == "disabled":
        settings.FEISHU_PROJECT_GROUPS_ENABLED = False
    elif fault == "offboard":
        Person.objects.filter(pk=f.staff.pk).update(employment_status="LEFT")
    elif fault == "mapping_changed":
        FeishuPersonMapping.objects.filter(person=f.staff).update(version=2)
    elif fault == "tenant":
        settings.FEISHU_ALLOWED_TENANT_KEYS = []
    else:
        settings.FEISHU_PROJECT_APP_ID = "other-app"
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    assert not f.calls


def test_distinct_project_app_sync_works_without_login_or_hr_identity_reuse(
    group_fixture, settings
):
    import json

    f = group_fixture
    settings.FEISHU_PROJECT_APP_ID = "distinct-project-app"
    settings.FEISHU_HR_APP_ID = "distinct-hr-app"
    settings.FEISHU_HR_APP_SECRET = "synthetic-hr-secret"
    f.sync.app_id = "distinct-project-app"
    f.sync.save(update_fields=["app_id"])
    FeishuPersonMapping.objects.filter(app_id="granular-tests").update(
        app_id="distinct-project-app"
    )
    configs = services.project_group_configurations(f.reviewer)
    assert len(configs) == 1
    assert configs[0]["app_id"] == "distinct-project-app"
    row = approved_request(f)
    assert row.snapshot["audience"]["app_id"] == "distinct-project-app"
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    token_requests = [r for r in f.calls if r.url.path.endswith("/internal")]
    assert token_requests
    assert all(
        json.loads(r.content)
        == {"app_id": "distinct-project-app", "app_secret": "synthetic-project-secret"}
        for r in token_requests
    )


@pytest.mark.parametrize("fault", ["login_only", "missing_id", "missing_secret"])
def test_unavailable_project_app_config_is_controlled_and_never_posts(
    group_fixture, settings, fault
):
    from django.test import Client
    from ninja.errors import HttpError

    from modules.iam.models import FeishuIdentity

    f = group_fixture
    if fault == "login_only":
        settings.FEISHU_PROJECT_APP_ID = "different-project-app"
    elif fault == "missing_id":
        settings.FEISHU_PROJECT_APP_ID = ""
    else:
        settings.FEISHU_PROJECT_APP_SECRET = ""
    assert services.project_group_configurations(f.reviewer) == []
    with pytest.raises(HttpError) as error:
        services.project_group_configuration_options(f.reviewer, f.sync.pk)
    assert error.value.status_code == 422
    client = Client()
    client.force_login(f.reviewer)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.reviewer).pk
    session["iam_auth_version"] = f.reviewer.auth_version
    session.save()
    response = client.get(f"/api/v1/integrations/project-groups/configurations/{f.sync.pk}/options")
    assert response.status_code == 422, response.content
    row = approved_request(f)
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    assert not f.calls


def test_project_secret_removal_invalidates_frozen_audience_before_http(group_fixture, settings):
    f = group_fixture
    row = approved_request(f)
    settings.FEISHU_PROJECT_APP_SECRET = ""
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    row.refresh_from_db()
    assert row.reason_code == "configuration_invalid"
    assert row.attempt_started_at is None
    assert not f.calls


def test_login_only_person_mapping_cannot_supply_project_open_ids(group_fixture, settings):
    f = group_fixture
    settings.FEISHU_PROJECT_APP_ID = "distinct-project-app"
    f.sync.app_id = "distinct-project-app"
    f.sync.save(update_fields=["app_id"])
    row = approved_request(f)
    assert row.snapshot["audience"]["error"] == "identity_invalid"
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    assert not f.calls


def test_config_authorization_idempotency_version_and_no_review_escalation(group_fixture):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.audit.models import BusinessOperation
    from modules.iam.services import project_reviewer_eligible

    f = group_fixture
    with pytest.raises(PermissionDenied):
        services.project_group_configurations(f.creator)
    grant_operation(f.person, "integration.configure_project_groups")
    assert len(services.project_group_configurations(f.creator)) == 1
    from modules.annotation.services import capabilities

    assert capabilities(f.creator)["operations"]["integration.configure_project_groups"] is True
    assert not project_reviewer_eligible(f.creator)
    data = {
        "version": 1,
        "idempotency_key": "edit",
        "enabled": False,
        "person_ids": [f.reviewer_person.pk],
        "department_ids": [f.department.pk],
    }
    result = services.update_project_group_configuration(f.creator, f.sync.pk, data)
    assert services.update_project_group_configuration(f.creator, f.sync.pk, data) == result
    with pytest.raises(HttpError) as conflict:
        services.update_project_group_configuration(f.creator, f.sync.pk, {**data, "enabled": True})
    assert conflict.value.status_code == 409
    with pytest.raises(HttpError):
        services.update_project_group_configuration(
            f.creator, f.sync.pk, {**data, "idempotency_key": "stale"}
        )
    assert (
        BusinessOperation.objects.filter(action="project_group.configuration_updated").count() == 2
    )
    grant_operation(f.person, "integration.configure_project_groups", effect="deny")
    with pytest.raises(PermissionDenied):
        services.project_group_configuration_options(f.creator, f.sync.pk)


def test_result_scope_no_leaks_and_http_serializes_every_state(group_fixture):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    f = group_fixture
    row = approved_request(f)
    with pytest.raises((PermissionDenied, Http404)):
        services.project_group_result(f.other, row.project_id)
    client = Client()
    client.force_login(f.creator)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.creator).pk
    session["iam_auth_version"] = f.creator.auth_version
    session.save()
    path = f"/api/v1/integrations/project-groups/projects/{row.project_id}"
    for state in ("PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN"):
        row.state = state
        row.save(update_fields=["state"])
        response = client.get(path)
        assert response.status_code == 200, response.content
        assert response.json()["state"] == state
        assert set(response.json()) == {
            "request_id",
            "state",
            "group_name",
            "chat_id",
            "reason",
            "member_count",
            "verified_member_count",
            "excluded_member_count",
            "owner_name",
        }
        assert f.staff.employee_no not in response.content.decode()
    f.creator.is_active = False
    f.creator.save()
    assert client.get(path).status_code == 401


def test_event_payload_conflict_and_unapproved_snapshot_are_rejected(group_fixture):
    from ninja.errors import HttpError

    f = group_fixture
    row = approved_request(f)
    with pytest.raises(HttpError):
        services.schedule_project_group_creation(
            row.application_kind,
            row.application_id,
            row.approval_round,
            {**row.snapshot, "project_id": f.parent.pk},
        )
    with pytest.raises(HttpError):
        services.schedule_project_group_creation(
            "ORDINARY", row.application_id, row.approval_round, row.snapshot
        )
    with pytest.raises(HttpError):
        services.schedule_project_group_creation(
            row.application_kind, row.application_id, 2, row.snapshot
        )


def test_expired_attempt_without_chat_remains_unknown_forever(group_fixture):
    from datetime import timedelta

    from django.utils import timezone

    f = group_fixture
    row = approved_request(f)
    row.state, row.attempt_started_at, row.lease_until = (
        "RUNNING",
        timezone.now(),
        timezone.now() - timedelta(seconds=1),
    )
    row.save()
    services.reconcile_project_group_results()
    services.execute_project_group_creation(row.pk)
    row.refresh_from_db()
    assert row.state == "UNKNOWN"
    assert not f.calls


def test_configuration_http_scope_replay_options_and_revocation(group_fixture):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    f = group_fixture
    client = Client()
    client.force_login(f.creator)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.creator).pk
    session["iam_auth_version"] = f.creator.auth_version
    session.save()
    base = "/api/v1/integrations/project-groups/configurations"
    assert client.get(base).status_code == 403
    grant = grant_operation(f.person, "integration.configure_project_groups")
    assert client.get(base).status_code == 200
    options = client.get(f"{base}/{f.sync.pk}/options", {"search": "PMO"})
    assert options.status_code == 200
    assert options.json()["people"] == [{"id": f.staff.pk, "label": "PMO staff · staff-no-login"}]
    assert all(set(row) == {"id", "label"} for row in options.json()["departments"])
    payload = {
        "version": 1,
        "idempotency_key": "http",
        "enabled": False,
        "person_ids": [],
        "department_ids": [],
    }
    first = client.put(f"{base}/{f.sync.pk}", payload, content_type="application/json")
    assert first.status_code == 200, first.content
    assert (
        client.put(f"{base}/{f.sync.pk}", payload, content_type="application/json").json()
        == first.json()
    )
    assert (
        client.put(
            f"{base}/{f.sync.pk}",
            {**payload, "idempotency_key": "stale"},
            content_type="application/json",
        ).status_code
        == 409
    )
    grant.delete()
    assert client.get(base).status_code == 403
    FeishuIdentity.objects.filter(user=f.creator).update(is_active=False)
    assert client.get(base).status_code == 401


@pytest.mark.parametrize("fault", ["no_config", "blank_name", "too_many", "conflicting_employee"])
def test_incomplete_submission_audience_fails_whole_group(group_fixture, fault):
    from modules.annotation.models import ProjectInitiationRequest
    from modules.integration.models import ProjectGroupConfiguration, ProjectGroupRequest

    f = group_fixture
    if fault == "no_config":
        ProjectGroupConfiguration.objects.all().update(enabled=False)
    elif fault == "conflicting_employee":
        FeishuPersonMapping.objects.filter(person=f.staff).update(employee_no_snapshot="different")
    elif fault == "too_many":
        for i in range(48):
            person = Person.objects.create(
                employee_no=f"extra-{i}", name="Staff", company=f.company, organization=f.department
            )
            EmploymentAssignment.objects.create(
                person=person,
                company=f.company,
                organization=f.department,
                effective_from="2026-01-01",
            )
            FeishuPersonMapping.objects.create(
                app_id=f.sync.app_id,
                tenant=f.sync.tenant,
                person=person,
                open_id=f"ou_extra_{i}",
                employee_no_snapshot=person.employee_no,
            )
    draft = f.draft()
    if fault == "blank_name":
        app = ProjectInitiationRequest.objects.get(pk=draft["id"])
        app.snapshot["customer_name"] = ""
        app.save(update_fields=["snapshot"])
    approved = f.approve(f.submit(draft))
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert row.state == "FAILED"
    assert not f.calls


@pytest.mark.parametrize("later_publish_fails", [False, True])
def test_slow_worker_can_consume_accepted_delivery_once(
    group_fixture, monkeypatch, later_publish_fails
):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration import tasks
    from modules.integration.models import ProjectGroupRequest
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)
    delayed = []

    def dispatch(request_id):
        if delayed and later_publish_fails:
            raise ConnectionError
        delayed.append(request_id)

    monkeypatch.setattr(tasks.execute_project_group_task, "delay", dispatch)
    monkeypatch.setattr(project_groups, "enqueue_project_group", f.enqueue)
    f.enqueue(row.pk)
    for _ in range(3):
        ProjectGroupRequest.objects.filter(pk=row.pk).update(
            delivery_at=timezone.now() - timedelta(minutes=6)
        )
        services.recover_project_group_deliveries()
    row.refresh_from_db()
    assert row.state == "PENDING" and row.delivery_attempts == 3
    for request_id in delayed:
        assert services.execute_project_group_creation(request_id) == "SUCCEEDED"
    assert len([r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]) == 1


def test_queue_delivery_failure_is_bounded_before_create(group_fixture, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    from modules.integration import tasks
    from modules.integration.models import ProjectGroupRequest

    f = group_fixture
    row = approved_request(f)
    deliveries = []

    def fail(*args):
        deliveries.append(1)
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(tasks.execute_project_group_task, "delay", fail)
    for _ in range(5):
        f.enqueue(row.pk)
    row.refresh_from_db()
    assert row.delivery_attempts == 3 and row.delivery_error
    assert len(deliveries) == 3
    assert row.attempt_started_at is None
    ProjectGroupRequest.objects.filter(pk=row.pk).update(
        delivery_at=timezone.now() - timedelta(minutes=6)
    )
    services.recover_project_group_deliveries()
    row.refresh_from_db()
    assert row.state == "FAILED" and row.reason_code == "delivery_exhausted"
    services.execute_project_group_creation(row.pk)
    assert not f.calls


def test_fifty_unique_humans_allowed_with_duplicate_roles_and_customer_text_excluded(group_fixture):
    f = group_fixture
    from modules.annotation.models import Project

    # PA/QA/deputy/mentor may legitimately refer to the same person.
    Project.objects.filter(pk=f.parent.pk).update(
        deputy_pm=f.pa_person,
        mentor_pm=f.pa_person,
        customer_manager="not a person identity",
    )
    f.parent.role_assignments.create(role="QA", person=f.pa_person)
    for i in range(46):
        person = Person.objects.create(
            employee_no=f"limit-{i}", name="Staff", company=f.company, organization=f.department
        )
        EmploymentAssignment.objects.create(
            person=person, company=f.company, organization=f.department, effective_from="2026-01-01"
        )
        FeishuPersonMapping.objects.create(
            app_id=f.sync.app_id,
            tenant=f.sync.tenant,
            person=person,
            open_id=f"ou_limit_{i}",
            employee_no_snapshot=person.employee_no,
        )
    row = approved_request(f)
    for member in row.snapshot["audience"]["members"]:
        f.member_statuses.setdefault(member["open_id"], {"is_frozen": False, "is_resigned": False})
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    assert len(f.members) == len(set(f.members)) == 50


def test_new_configuration_permission_is_all_only_manual_and_never_auto_granted():
    from django.contrib.auth.models import Permission

    from modules.iam.models import PermissionScope, RoleProfile
    from modules.iam.permission_catalog import BUSINESS_CATALOG
    from modules.iam.use_cases.permission_conversion import converter_coverage

    code = "integration.configure_project_groups"
    assert BUSINESS_CATALOG[code].supported_scopes == ("all",)
    permission = Permission.objects.get(
        content_type__app_label="integration", codename="configure_project_groups"
    )
    assert not PermissionScope.objects.filter(permission=permission).exists()
    assert not RoleProfile.objects.filter(permissions=permission).exists()
    assert not permission.group_set.exists() and not permission.user_set.exists()
    coverage = converter_coverage()
    assert code in coverage["manual_only_operations"]
    assert code not in coverage["implemented_operations"]


def test_flexible_configuration_deduplicates_and_freezes_multiple_sources(group_fixture):
    f = group_fixture
    extra = Organization.objects.create(
        organization_code="extra-group",
        organization_name="交付部门",
        company=f.company,
        parent=f.company,
    )
    extra_staff = Person.objects.create(
        employee_no="EXTRA",
        name="交付成员",
        company=f.company,
        organization=extra,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=extra_staff, company=f.company, organization=extra, effective_from="2026-01-01"
    )
    FeishuPersonMapping.objects.create(
        app_id=f.sync.app_id,
        tenant=f.sync.tenant,
        person=extra_staff,
        open_id=f"ou_{extra_staff.pk}",
        employee_no_snapshot=extra_staff.employee_no,
    )
    f.member_statuses[f"ou_{extra_staff.pk}"] = {"is_frozen": False, "is_resigned": False}
    data = {
        "version": 1,
        "idempotency_key": "multi",
        "enabled": True,
        "person_ids": [f.reviewer_person.pk, f.staff.pk, f.staff.pk],
        "department_ids": [f.department.pk, extra.pk, extra.pk],
    }
    result = services.update_project_group_configuration(f.reviewer, f.sync.pk, data)
    assert result["person_ids"] == sorted({f.reviewer_person.pk, f.staff.pk})
    assert result["department_ids"] == sorted({f.department.pk, extra.pk})
    row = approved_request(f)
    original = row.snapshot
    assert original["audience"]["department_ids"] == result["department_ids"]
    assert extra_staff.pk in {m["person_id"] for m in original["audience"]["members"]}
    assert len(original["audience"]["members"]) == len(
        {m["person_id"] for m in original["audience"]["members"]}
    )
    services.update_project_group_configuration(
        f.reviewer,
        f.sync.pk,
        {**data, "version": 2, "idempotency_key": "clear", "person_ids": [], "department_ids": []},
    )
    row.refresh_from_db()
    assert row.snapshot == original
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"


@pytest.mark.parametrize("person_only", [True, False])
def test_optional_extra_sources_can_be_used_independently(group_fixture, person_only):
    f = group_fixture
    people = [f.reviewer_person.pk] if person_only else []
    departments = [] if person_only else [f.department.pk]
    data = {
        "version": 1,
        "idempotency_key": "independent",
        "enabled": True,
        "person_ids": people,
        "department_ids": departments,
    }
    services.update_project_group_configuration(f.reviewer, f.sync.pk, data)
    row = approved_request(f)
    ids = {m["person_id"] for m in row.snapshot["audience"]["members"]}
    assert (f.reviewer_person.pk in ids) == person_only
    assert (f.staff.pk in ids) != person_only


def test_extra_sources_can_be_empty_and_invalid_selection_is_atomic(group_fixture):
    from ninja.errors import HttpError

    f = group_fixture
    data = {
        "version": 1,
        "idempotency_key": "empty",
        "enabled": True,
        "person_ids": [],
        "department_ids": [],
    }
    result = services.update_project_group_configuration(f.reviewer, f.sync.pk, data)
    assert result["person_ids"] == result["department_ids"] == []
    for changes in ({"person_ids": [99999999]}, {"department_ids": [99999999]}):
        with pytest.raises(HttpError):
            services.update_project_group_configuration(
                f.reviewer,
                f.sync.pk,
                {**data, "version": 2, "idempotency_key": "invalid", **changes},
            )
    assert services.project_group_configurations(f.reviewer)[0]["version"] == 2
    row = approved_request(f)
    assert {m["person_id"] for m in row.snapshot["audience"]["members"]} == {
        f.person.pk,
        f.pa_person.pk,
    }


@pytest.mark.parametrize("field", ["person_ids", "department_ids"])
@pytest.mark.parametrize("values", [[0], [-1], [True], ["1"], list(range(1, 52))])
def test_selection_contract_rejects_invalid_ids_and_unbounded_lists(field, values):
    from pydantic import ValidationError

    from modules.integration.dto.project_groups import GroupConfigurationInput

    with pytest.raises(ValidationError):
        GroupConfigurationInput.model_validate(
            {
                "version": 0,
                "idempotency_key": "bad",
                "enabled": False,
                "person_ids": [],
                "department_ids": [],
                field: values,
            }
        )


def test_selection_rejects_foreign_and_inactive_targets_without_changing_configuration(
    group_fixture,
):
    from ninja.errors import HttpError

    f = group_fixture
    department = Organization.objects.create(
        organization_code="other", organization_name="其他部门"
    )
    person = Person.objects.create(employee_no="FOREIGN", name="其他公司人员")
    data = {
        "version": 1,
        "idempotency_key": "bad-target",
        "enabled": True,
        "person_ids": [],
        "department_ids": [],
    }
    for changes in ({"person_ids": [person.pk]}, {"department_ids": [department.pk]}):
        with pytest.raises(HttpError):
            services.update_project_group_configuration(f.reviewer, f.sync.pk, {**data, **changes})
    f.staff.status = "INACTIVE"
    f.staff.save()
    with pytest.raises(HttpError):
        services.update_project_group_configuration(
            f.reviewer, f.sync.pk, {**data, "person_ids": [f.staff.pk]}
        )
    result = services.project_group_configurations(f.reviewer)[0]
    assert result["person_ids"] == [f.reviewer_person.pk] and result["version"] == 1


def test_group_creation_assigns_pm_as_owner_verifies_owner_and_exposes_owner_name(group_fixture):
    import json

    f = group_fixture
    row = approved_request(f)
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    row.refresh_from_db()
    assert row.owner_person_id == f.person.pk
    assert f.owner == [f"ou_{f.person.pk}"]
    create_request = next(
        r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")
    )
    payload = json.loads(create_request.content)
    assert payload["owner_id"] == f"ou_{f.person.pk}"
    assert f"ou_{f.person.pk}" not in payload["user_id_list"]
    assert "set_bot_manager" not in create_request.url.params
    result = services.project_group_result(f.creator, row.project_id)
    assert result["owner_name"] == f.person.name
    assert "open_id" not in str(result)
    assert f.person.employee_no not in str(result)


@pytest.mark.parametrize("fault", ["wrong_owner", "missing_owner", "wrong_type"])
def test_owner_mismatch_or_missing_owner_fails_verification_without_recreate(
    group_fixture, monkeypatch, fault
):
    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)

    def transport(request):
        response = f.transport(request)
        if request.method == "GET" and request.url.path == "/open-apis/im/v1/chats/oc_test":
            body = response.json()
            if fault == "wrong_owner":
                body["data"]["owner_id"] = f"ou_{f.pa_person.pk}"
            elif fault == "missing_owner":
                body["data"].pop("owner_id", None)
            else:
                body["data"]["owner_id_type"] = "user_id"
            return httpx.Response(200, json=body)
        return response

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    assert services.execute_project_group_creation(row.pk) == "UNKNOWN"
    row.refresh_from_db()
    assert row.state == "UNKNOWN"
    assert row.reason_code == "verification_mismatch"
    assert row.chat_id == "oc_test"
    assert row.owner_person_id == f.person.pk
    result = services.project_group_result(f.creator, row.project_id)
    assert result["owner_name"] == ""
    assert len([r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]) == 1


def test_single_pm_member_group_sends_empty_user_id_list_and_verifies(group_fixture):
    import json

    f = group_fixture
    services.update_project_group_configuration(
        f.reviewer,
        f.sync.pk,
        {
            "version": 1,
            "idempotency_key": "solo-pm",
            "enabled": True,
            "person_ids": [],
            "department_ids": [],
        },
    )
    f.parent.role_assignments.all().delete()
    row = approved_request(f)
    assert [m["person_id"] for m in row.snapshot["audience"]["members"]] == [f.person.pk]
    assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
    create_request = next(
        r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")
    )
    payload = json.loads(create_request.content)
    assert payload["owner_id"] == f"ou_{f.person.pk}"
    assert payload["user_id_list"] == []
    assert f.members == [f"ou_{f.person.pk}"]
    result = services.project_group_result(f.creator, row.project_id)
    assert result["member_count"] == result["verified_member_count"] == 1
    assert result["owner_name"] == f.person.name


@pytest.mark.parametrize(
    "status",
    [
        {"is_frozen": True, "is_resigned": False},
        {"is_frozen": False, "is_resigned": True},
    ],
)
def test_inactive_pm_blocks_group_creation_before_post(group_fixture, status):
    f = group_fixture
    row = approved_request(f)
    f.member_statuses[f"ou_{f.person.pk}"] = status
    assert services.execute_project_group_creation(row.pk) == "FAILED"
    row.refresh_from_db()
    assert row.reason_code == "pm_inactive"
    assert row.attempt_started_at is None
    assert row.owner_person_id is None
    assert not row.chat_id
    assert not [r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]
    result = services.project_group_result(f.creator, row.project_id)
    assert "责任 PM" in result["reason"]
    assert result["owner_name"] == ""


def test_legacy_unknown_request_without_owner_person_id_reconciles_safely(
    group_fixture, monkeypatch
):
    from django.utils import timezone

    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = group_fixture
    row = approved_request(f)
    row.state = "UNKNOWN"
    row.chat_id = "oc_legacy"
    row.attempt_started_at = timezone.now()
    row.owner_person_id = None
    row.save(update_fields=["state", "chat_id", "attempt_started_at", "owner_person_id"])
    f.name[:] = [row.group_name]
    f.members[:] = [m["open_id"] for m in row.snapshot["audience"]["members"]]
    f.owner[:] = []

    def transport(request):
        response = f.transport(request)
        if request.method == "GET" and request.url.path == "/open-apis/im/v1/chats/oc_legacy":
            body = response.json()
            body["data"].pop("owner_id", None)
            body["data"].pop("owner_id_type", None)
            return httpx.Response(200, json=body)
        return response

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )
    assert services.reconcile_project_group_results() == 1
    row.refresh_from_db()
    assert row.state == "SUCCEEDED"
    assert row.owner_person_id is None
    assert services.project_group_result(f.creator, row.project_id)["owner_name"] == ""
    assert not [r for r in f.calls if r.method == "POST" and r.url.path.endswith("/chats")]


def test_automatic_members_catalog_matches_capture_roles_and_replays_legacy_command(group_fixture):
    from django.test import Client

    from modules.annotation.project_roles import MULTI_ROLES
    from modules.iam.models import FeishuIdentity
    from modules.integration.models import ProjectGroupConfigurationCommand

    f = group_fixture
    config = services.project_group_configurations(f.reviewer)[0]
    rules = {item["code"]: item for item in config["automatic_members"]}
    assert set(rules) == {"pm", *MULTI_ROLES.keys(), "deputy_pm", "mentor_pm", "initiator", "bot"}
    assert rules["pm"]["group_role"] == "OWNER" and rules["pm"]["required"] is True
    assert rules["initiator"]["required"] is True
    assert rules["bot"]["group_role"] == "BOT"

    data = {
        "version": 1,
        "idempotency_key": "legacy-replay",
        "enabled": True,
        "person_ids": [f.reviewer_person.pk],
        "department_ids": [f.department.pk],
    }
    services.update_project_group_configuration(f.reviewer, f.sync.pk, data)
    cmd = ProjectGroupConfigurationCommand.objects.get(actor=f.reviewer, key="legacy-replay")
    legacy_result = dict(cmd.result)
    legacy_result.pop("automatic_members", None)
    cmd.result = legacy_result
    cmd.save(update_fields=["result"])

    replayed = services.update_project_group_configuration(f.reviewer, f.sync.pk, data)
    assert [item["code"] for item in replayed["automatic_members"]] == [
        item["code"] for item in config["automatic_members"]
    ]

    client = Client()
    client.force_login(f.reviewer)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=f.reviewer).pk
    session["iam_auth_version"] = f.reviewer.auth_version
    session.save()
    response = client.put(
        f"/api/v1/integrations/project-groups/configurations/{f.sync.pk}",
        data,
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert [item["code"] for item in response.json()["automatic_members"]] == [
        item["code"] for item in config["automatic_members"]
    ]
