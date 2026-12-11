"""Regression tests for HR candidate filtering, recruitment options, and phone normalization."""

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone

from modules.hr import services
from modules.hr.candidate_schemas import CandidatePageQuery
from modules.hr.models import Candidate, CandidateSourceRecord
from modules.hr.use_cases.recruitment_requests import FIXED_OPTIONS
from modules.hr.use_cases.training_checkouts import normalized_phone

pytestmark = pytest.mark.django_db


def test_recruitment_fixed_options_have_no_duplicates():
    for key, values in FIXED_OPTIONS.items():
        assert len(values) == len(set(values)), f"Duplicate option in FIXED_OPTIONS[{key!r}]"


def test_normalized_phone_handles_non_string_values():
    assert normalized_phone(13800138000) == "13800138000"
    assert normalized_phone(None) == ""
    assert normalized_phone("+86 138-0013-8000") == "13800138000"


def _formal_candidate(rec_id: str, details: dict) -> Candidate:
    candidate = Candidate.objects.create(
        source_key=f"feishu-candidate:reg:{rec_id}",
        status="ACTIVE",
        details=details,
    )
    CandidateSourceRecord.objects.create(
        candidate=candidate,
        source="a" * 64,
        record_id=rec_id,
        disposition="internal",
        snapshot=details,
        mapping_version=1,
        last_success_at=timezone.now(),
    )
    return candidate


def test_first_day_pending_filter_includes_project_v1_candidates_without_status(
    django_user_model, settings
):
    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_user(username="hr_filter_check")
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "view_candidate",
                "change_candidate",
                "correct_candidate_training",
                "manage_candidate_training_scope",
            ],
        )
    )

    c_none = _formal_candidate("rec-none", {"name": "新同步无状态", "training_flow": "project_v1"})
    c_empty = _formal_candidate(
        "rec-empty",
        {"name": "新同步空串", "training_flow": "project_v1", "first_day_status": ""},
    )
    c_waiting = _formal_candidate(
        "rec-waiting",
        {"name": "新同步待确定", "training_flow": "project_v1", "first_day_status": "待确定"},
    )
    _formal_candidate(
        "rec-training",
        {"name": "已签退培训中", "training_flow": "project_v1", "first_day_status": "培训中"},
    )
    _formal_candidate(
        "rec-passed",
        {"name": "已通过", "training_flow": "project_v1", "first_day_status": "通过"},
    )

    page = services.candidate_page(actor, query=CandidatePageQuery(first_day="pending"))
    ids = {item["id"] for item in page["items"]}
    assert ids == {c_none.pk, c_empty.pk, c_waiting.pk}


def test_people_page_strips_whitespace_in_search(django_user_model):
    from modules.hr.models import Person

    actor = django_user_model.objects.create_user(username="hr_people_search", is_staff=True)
    actor.user_permissions.add(
        *Permission.objects.filter(content_type__app_label="hr", codename="manage_people")
    )
    person = Person.objects.create(employee_no="MCE000999", name="张去空格")
    result = services.people_page(actor, search="  MCE000999  ")
    assert [item["person_id"] for item in result["items"]] == [person.pk]
    result_by_name = services.people_page(actor, search=" 张去空格 ")
    assert [item["person_id"] for item in result_by_name["items"]] == [person.pk]


def test_candidate_page_query_count_is_constant_across_page_size(django_user_model, settings):
    from datetime import date

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from modules.annotation.models import Customer, Project, ProjectRequirement
    from modules.hr.models import Person, ProjectTrainingEnrollment, TrainingCheckout
    from modules.organization.models import Organization

    settings.HR_ONBOARDING_ENABLED = True
    actor = django_user_model.objects.create_user(username="hr_query_budget")
    actor.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="hr",
            codename__in=[
                "view_candidate",
                "change_candidate",
                "correct_candidate_training",
                "manage_candidate_training_scope",
                "view_pendingonboarding",
                "add_pendingonboarding",
            ],
        )
    )
    company = Organization.objects.create(
        organization_code="PERF-CO",
        organization_name="性能测试公司",
        organization_type="COMPANY",
    )
    pm = Person.objects.create(employee_no="MCE900001", name="测试经理", company=company)
    customer = Customer.objects.create(customer_code="PERF-CUST", customer_name="性能客户")
    requirement = ProjectRequirement.objects.create(name="性能项目需求", customer=customer)
    project = Project.objects.create(
        project_code="PERF-PRJ",
        project_name="性能测试项目",
        customer=customer,
        requirement=requirement,
        pm=pm,
    )
    for idx in range(15):
        candidate = _formal_candidate(
            f"rec-perf-{idx}",
            {
                "name": f"性能候选人{idx}",
                "training_flow": "project_v1",
                "first_day_status": "培训中",
            },
        )
        candidate.training_project = project
        candidate.save(update_fields=["training_project"])
        checkout = TrainingCheckout.objects.create(
            identity_key=f"perf-identity-{idx}",
            identity_app_id="perf-app",
            identity_tenant="perf-tenant",
            identity_open_id=f"ou_perf_{idx}",
            name=f"性能候选人{idx}",
            phone=f"1380000{idx:04d}",
            training_location="重庆",
            intention=TrainingCheckout.Intention.PARTICIPATE,
            candidate=candidate,
            match_state=TrainingCheckout.MatchState.MATCHED,
            business_date=date(2026, 12, 3),
        )
        ProjectTrainingEnrollment.objects.create(
            candidate=candidate,
            checkout=checkout,
            project=project,
            company=company,
            locked_days=3,
            started_on=date(2026, 12, 3),
            deadline_on=date(2026, 12, 5),
        )

    actor_5 = django_user_model.objects.get(pk=actor.pk)
    with CaptureQueriesContext(connection) as q5:
        page5 = services.candidate_page(actor_5, query=CandidatePageQuery(page=1, page_size=5))
    actor_15 = django_user_model.objects.get(pk=actor.pk)
    with CaptureQueriesContext(connection) as q15:
        page15 = services.candidate_page(actor_15, query=CandidatePageQuery(page=1, page_size=15))

    assert len(page5["items"]) == 5
    assert len(page15["items"]) == 15
    assert len(q15) == len(q5), (
        f"Expected constant queries across page_size, got {len(q5)} vs {len(q15)}"
    )


@pytest.mark.django_db
def test_hr_maintenance_buttons_endpoints_and_permissions(settings, monkeypatch):
    from django.test import Client
    from tests.granular_helpers import activate_granular_permissions

    from modules.iam.models import FeishuIdentity
    from modules.iam.services import provision_access
    from modules.integration import services as integration_services
    from modules.integration.use_cases import attendance_approval_reads

    activate_granular_permissions()
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    settings.SESSION_COOKIE_SECURE = False
    settings.HR_ONBOARDING_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True

    def _session_client(employee_no: str, open_id: str, administrator: bool):
        grant = provision_access(
            tenant_key="tenant-a",
            employee_no=employee_no,
            display_name=employee_no,
            administrator=administrator,
        )
        identity = FeishuIdentity.objects.create(
            user=grant.user,
            app_id="cli-test",
            tenant_key="tenant-a",
            open_id=open_id,
            employee_no=employee_no,
        )
        c = Client()
        c.force_login(grant.user)
        session = c.session
        session["iam_identity_id"] = identity.pk
        session["iam_auth_version"] = grant.user.auth_version
        session.save()
        return c

    plain_client = _session_client("PLAIN-MAINT", "ou-plain-maint", administrator=False)
    admin_client = _session_client("ADMIN-MAINT", "ou-admin-maint", administrator=True)

    for url, body in (
        (
            "/api/v1/integrations/feishu/approvals/attendance-history/backfill",
            {"start_date": "2026-11-01", "through_date": "2026-11-30"},
        ),
        ("/api/v1/hr/onboarding-materials/offer-sources/sync", {}),
        (
            "/api/v1/hr/people/feishu-employment/sync",
            {"batch_key": "test-batch-1", "app_profile": "directory"},
        ),
        ("/api/v1/hr/work-experience/backfill", {"kind": "person"}),
        ("/api/v1/hr/people/feishu-source/attachments/backfill", {"apply": False}),
    ):
        resp = plain_client.post(url, data=body, content_type="application/json")
        assert resp.status_code == 403, f"Expected 403 for {url}, got {resp.status_code}"

    monkeypatch.setattr(
        attendance_approval_reads,
        "request_attendance_approval_history",
        lambda **kwargs: [101, 102],
    )
    resp = admin_client.post(
        "/api/v1/integrations/feishu/approvals/attendance-history/backfill",
        data={"start_date": "2026-11-01", "through_date": "2026-11-30"},
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json()["job_ids"] == [101, 102]
    assert resp.json()["queued_count"] == 2

    from modules.integration.use_cases import (
        hr_background_sync,
        onboarding_offer_sync,
        personnel_source,
    )

    settings.FEISHU_ONBOARDING_OFFER_SOURCE = {"table_id": "tbl_offer_test"}
    queued_bg_jobs = []
    monkeypatch.setattr(hr_background_sync, "_enqueue", queued_bg_jobs.append)
    monkeypatch.setattr(
        onboarding_offer_sync,
        "sync_onboarding_offer_sources",
        lambda **kwargs: {"state": "completed", "synced": 4, "needs_review": 1, "deactivated": 0},
    )
    resp = admin_client.post(
        "/api/v1/hr/onboarding-materials/offer-sources/sync",
        data={},
        content_type="application/json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["state"] == "queued"
    assert isinstance(body["job_id"], int)
    assert queued_bg_jobs == [body["job_id"]]

    hr_background_sync.run_hr_background_sync(body["job_id"])
    status_resp = admin_client.get(
        f"/api/v1/hr/onboarding-materials/offer-sources/sync/{body['job_id']}"
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["state"] == "completed"
    assert status_resp.json()["synced"] == 4
    assert status_resp.json()["needs_review"] == 1

    settings.FEISHU_PERSONNEL_SOURCE = {"fields": {"employee_no": "工号"}}
    monkeypatch.setattr(
        personnel_source,
        "sync_all_personnel_sources",
        lambda actor: {
            "state": "completed",
            "total_people": 10,
            "source_records": 12,
            "synced": 9,
            "unmatched": 1,
            "ambiguous": 0,
            "synced_at": None,
        },
    )
    resp = admin_client.post(
        "/api/v1/hr/people/feishu-source/sync",
        data={},
        content_type="application/json",
    )
    assert resp.status_code == 200
    p_body = resp.json()
    assert p_body["state"] == "queued"
    assert isinstance(p_body["job_id"], int)

    hr_background_sync.run_hr_background_sync(p_body["job_id"])
    p_status = admin_client.get(f"/api/v1/hr/people/feishu-source/sync/{p_body['job_id']}")
    assert p_status.status_code == 200
    assert p_status.json()["state"] == "completed"
    assert p_status.json()["synced"] == 9
    assert p_status.json()["total_people"] == 10

    monkeypatch.setattr(
        integration_services,
        "sync_feishu_employment",
        lambda actor, **kwargs: {
            "batch_key": kwargs["batch_key"],
            "app_id": "cli_test",
            "read_at": "2026-12-03T07:00:00+00:00",
            "digest": "abc123",
            "counts": {"EMPLOYED": 3},
            "updated": 0,
            "issues": [],
        },
    )
    resp = admin_client.post(
        "/api/v1/hr/people/feishu-employment/sync",
        data={"batch_key": "test-batch-2", "app_profile": "directory"},
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json()["digest"] == "abc123"

    monkeypatch.setattr(
        services,
        "backfill_work_experience_page",
        lambda **kwargs: {"scanned": 12, "scheduled": 5, "last_id": 88},
    )
    resp = admin_client.post(
        "/api/v1/hr/work-experience/backfill",
        data={"kind": "person", "page_size": 200, "max_pages": 2},
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "kind": "person",
        "pages": 1,
        "scanned": 12,
        "scheduled": 5,
        "last_id": 88,
        "has_more": False,
    }

    monkeypatch.setattr(
        integration_services,
        "backfill_personnel_attachment_archives",
        lambda **kwargs: {"matched": 9, "after_id": 42},
    )
    resp = admin_client.post(
        "/api/v1/hr/people/feishu-source/attachments/backfill",
        data={"apply": False, "limit": 200},
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json() == {"apply": False, "matched": 9, "after_id": 42, "has_more": False}


def test_ordinary_hr_candidate_page_avoids_correlated_subquery_and_resolves_intake(
    settings,
):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.hr.models import OnboardingMaterialIntake

    settings.HR_ONBOARDING_ENABLED = True
    settings.ONBOARDING_MATERIALS_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="ordinary-hr-candidates")
    for code in (
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
        "hr.assess_onboarding_candidates",
        "hr.view_onboarding_cases",
        "hr.review_onboarding_materials",
    ):
        grant_operation(person, code)

    candidates = [
        _formal_candidate(
            f"rec-ordinary-{idx}",
            {"name": f"普通人事候选人{idx}", "recruitment_number": f"REC-ORD-{idx}"},
        )
        for idx in range(2)
    ]
    OnboardingMaterialIntake.objects.create(
        candidate=candidates[0],
        recruitment_number="REC-ORD-0",
        token_digest=f"{0:064d}",
        issued_by=actor,
        submitted_at=timezone.now(),
    )

    with CaptureQueriesContext(connection) as first_capture:
        services.candidate_page(actor, query=CandidatePageQuery(page=1, page_size=20))

    for idx in range(2, 6):
        cand = _formal_candidate(
            f"rec-ordinary-{idx}",
            {"name": f"普通人事候选人{idx}", "recruitment_number": f"REC-ORD-{idx}"},
        )
        candidates.append(cand)
        if idx % 2 == 0:
            OnboardingMaterialIntake.objects.create(
                candidate=cand,
                recruitment_number=f"REC-ORD-{idx}",
                token_digest=f"{idx:064d}",
                issued_by=actor,
                submitted_at=timezone.now(),
            )

    with CaptureQueriesContext(connection) as captured:
        page = services.candidate_page(actor, query=CandidatePageQuery(page=1, page_size=20))
    sql_statements = [entry["sql"] for entry in captured]
    assert not any(
        "COUNT(*)" in sql and "onboardingmaterialintake" in sql.lower() for sql in sql_statements
    )
    assert len(sql_statements) == len(first_capture)
    assert page["total"] >= 6
    by_id = {item["id"]: item for item in page["items"]}
    assert by_id[candidates[0].pk]["material_intake_id"] is not None
    assert by_id[candidates[1].pk]["material_intake_id"] is None


def test_restart_contract_renewal_survives_broker_timeout_without_loading_hr_people(
    settings, monkeypatch, django_capture_on_commit_callbacks
):
    from tests.granular_helpers import grant_operation

    from modules.hr.tasks import deliver_renewal_notification_task
    from modules.hr.tests.test_contract_renewals import _actor, _renewal
    from modules.hr.use_cases import renewal_notifications

    settings.FEISHU_RENEWAL_NOTIFICATIONS_ENABLED = True
    actor, person = _actor(settings, suffix="renewal-broker-timeout")
    grant_operation(person, "hr.change_employmentcontract")
    record = _renewal(person, employee_opinion="同意续签", manager_decision="同意")

    monkeypatch.setattr(
        renewal_notifications,
        "_hr_people",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("_hr_people should not run")
        ),
    )
    monkeypatch.setattr(
        deliver_renewal_notification_task.app,
        "connection_for_write",
        lambda **kwargs: (_ for _ in ()).throw(TimeoutError("broker timeout")),
    )

    with django_capture_on_commit_callbacks(execute=True):
        result = services.restart_contract_renewal(actor, record.pk, "重发员工确认")
    assert result["round_no"] == 2
    assert result["stage"] == "待员工确认"


def test_historical_contract_changes_include_actor_name(settings):
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.hr.models import EmploymentContract

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="hist-actor-name")
    person.name = "历史合同一号人事"
    person.save(update_fields=["name"])
    for code in ("hr.view_people", "hr.view_employmentcontract", "hr.change_employmentcontract"):
        grant_operation(person, code)
    contract = EmploymentContract.objects.create(
        details={
            "source": "hr_historical_material",
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "contract_type": "劳动合同",
        }
    )
    services.set_historical_contract_deleted(
        actor, contract.pk, deleted=True, reason="测试作废", expected_revision=0
    )
    history = services.list_historical_contract_changes(actor, contract.pk, offset=0)
    assert history["items"][0]["actor_id"] == actor.pk
    assert history["items"][0]["actor_name"] == "历史合同一号人事"


def test_unknown_api_paths_return_json_404_even_with_debug_enabled(settings, client):
    settings.DEBUG = True
    for url in (
        "/api/v1/hr/contracts",
        "/api/v1/hr/onboarding-materials",
        "/api/v1/nonexistent-route",
        "/api/other",
    ):
        response = client.get(url)
        assert response.status_code == 404
        assert response["Content-Type"].startswith("application/json")
        assert response.json() == {"detail": "Not Found"}


def test_material_intake_form_excludes_duplicate_and_dirty_options():
    from modules.hr.material_intake_form import MaterialIntakeForm

    education_values = {str(k) for k, _ in MaterialIntakeForm.base_fields["education"].choices}
    english_values = {str(k) for k, _ in MaterialIntakeForm.base_fields["english"].choices}
    assert "硕士研究生" in education_values
    assert "研究生" not in education_values
    assert "英语四、六级 TOPIK5级 朝鲜语专四、专八" not in english_values


def test_material_submissions_exposes_offer_sync_availability(settings):
    from django.test import Client
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.iam.models import FeishuIdentity

    activate_granular_permissions()
    settings.ONBOARDING_MATERIALS_ENABLED = True
    actor, person = create_ready_actor(settings, suffix="offer-avail")
    grant_operation(person, "hr.review_onboarding_materials")
    identity = FeishuIdentity.objects.get(user=actor)
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = actor.auth_version
    session.save()

    settings.FEISHU_ONBOARDING_OFFER_SOURCE = {}
    empty = client.get("/api/v1/hr/onboarding-materials/submissions", {"status": "all"})
    assert empty.status_code == 200
    assert empty.json()["offer_sync_available"] is False

    settings.FEISHU_ONBOARDING_OFFER_SOURCE = {
        "tenant_key": "t1",
        "app_token": "app",
        "table_id": "tbl",
    }
    configured = client.get("/api/v1/hr/onboarding-materials/submissions", {"status": "all"})
    assert configured.status_code == 200
    assert configured.json()["offer_sync_available"] is True


def test_people_manager_filter_and_paginated_onboarding_endpoints(settings):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from ninja.errors import HttpError
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.hr.models import EmploymentContract, PendingOnboarding, Person
    from modules.organization.models import Organization

    activate_granular_permissions()
    actor, hr_person = create_ready_actor(settings, suffix="mgr-onb")
    for op in (
        "hr.view_people",
        "hr.view_onboarding_cases",
        "hr.view_onboarding_candidates",
        "hr.manage_onboarding_candidate_scope",
    ):
        grant_operation(hr_person, op)

    company = hr_person.company or Organization.objects.create(
        organization_code="COMP-REGR", organization_name="测试总司", organization_type="COMPANY"
    )
    mgr = Person.objects.create(
        name="张直属", employee_no="MGR001", company=company, employment_status="EMPLOYED"
    )
    sub = Person.objects.create(
        name="李下属",
        employee_no="SUB001",
        company=company,
        manager=mgr,
        employment_type="FULL_TIME",
        employment_status="EMPLOYED",
    )
    Person.objects.create(
        name="王无主管", employee_no="SUB002", company=company, employment_status="EMPLOYED"
    )

    page = services.people_page(actor, manager_id=mgr.pk, include_filter_options=True)
    assert [row["person_id"] for row in page["items"]] == [sub.pk]
    assert {item["id"] for item in page["filter_options"]["managers"]} == {mgr.pk}

    c1 = _formal_candidate(
        "onb-1",
        {
            "name": "李下属",
            "project": "标注项目甲",
            "recruitment_number": "REC-ONB-1",
            "local_training": {"day_1": {"outcome": "passed"}, "day_2": {"outcome": "passed"}},
        },
    )
    c2 = _formal_candidate(
        "onb-2",
        {
            "name": "赵二",
            "project": "标注项目乙",
            "recruitment_number": "REC-ONB-2",
            "local_training": {"day_1": {"outcome": "passed"}, "day_2": {"outcome": "passed"}},
        },
    )
    settings.HR_ONBOARDING_ENABLED = True
    ob1 = PendingOnboarding.objects.create(
        person=sub,
        status="ACTIVE",
        details={
            "local_training_candidate_id": c1.pk,
            "recruitment_number": "REC-ONB-1",
            "local_registered_at": "2026-12-01T09:00:00+08:00",
        },
    )
    PendingOnboarding.objects.create(
        status="ACTIVE",
        details={
            "local_training_candidate_id": c2.pk,
            "recruitment_number": "REC-ONB-2",
        },
    )
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        details={
            "source": "fadada_direct",
            "person_id": sub.pk,
            "onboarding_id": ob1.pk,
            "task_id": "task-onb-1",
            "formal_task_completed": True,
            "contract_type": "劳动合同",
            "signed_at": datetime(2026, 12, 3, 14, 0, tzinfo=ZoneInfo("Asia/Shanghai")).isoformat(),
        },
    )
    ob1.details["direct_contract_id"] = contract.pk
    ob1.save(update_fields=["details"])

    ob_page = services.list_local_onboarding_account_page(
        actor, page=1, page_size=1, project="标注项目甲", processing_status="已完成"
    )
    assert ob_page["total"] == 1
    assert ob_page["items"][0]["id"] == ob1.pk
    assert set(ob_page["filter_options"]["projects"]) >= {"标注项目甲", "标注项目乙"}

    c_page = services.list_local_onboarding_contract_page(
        actor,
        q="REC-ONB-1",
        contract_type="劳动合同",
        contract_status="signed",
        signed_from=date(2026, 12, 3),
        signed_to=date(2026, 12, 3),
    )
    assert c_page["total"] == 1
    assert c_page["items"][0]["contract_type"] == "劳动合同"
    with pytest.raises(HttpError):
        services.list_local_onboarding_contract_page(
            actor, signed_from=date(2026, 12, 5), signed_to=date(2026, 12, 3)
        )

    from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX

    Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}onb-copy-1",
        status="ACTIVE",
        details={"name": "拷贝候选人甲", "recruitment_number": "REC-COPY-1"},
    )
    Candidate.objects.create(
        source_key=f"{COPY_SOURCE_PREFIX}onb-copy-2",
        status="ACTIVE",
        details={"name": "拷贝候选人乙", "recruitment_number": "REC-COPY-2"},
    )
    assert [
        row["recruitment_number"]
        for row in services.local_training_candidates(actor, recruitment_number="REC-COPY-1")
    ] == ["REC-COPY-1"]


def test_on_duty_days_fallbacks_and_onboarding_probation_init(monkeypatch):
    from datetime import date

    from django.utils import timezone as dj_tz

    from modules.hr.models import Person
    from modules.hr.use_cases import people_queries
    from modules.integration.models import FeishuPersonnelSourceSnapshot

    monkeypatch.setattr(dj_tz, "localdate", lambda: date(2026, 12, 10))
    p_prob_start = Person.objects.create(
        name="试用兜底",
        employee_no="DUR-1",
        probation_start_date=date(2026, 12, 1),
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    p_left_snap = Person.objects.create(
        name="离职快照",
        employee_no="DUR-2",
        hire_date=date(2026, 11, 1),
        employment_status=Person.EmploymentStatus.LEFT,
    )
    p_left_missing = Person.objects.create(
        name="离职缺日期",
        employee_no="DUR-3",
        hire_date=date(2026, 11, 1),
        employment_status=Person.EmploymentStatus.LEFT,
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_left_snap,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot="DUR-2",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=dj_tz.now(),
        snapshot={"最后工作日": "2026-11-10"},
    )
    days = people_queries._on_duty_days([p_prob_start, p_left_snap, p_left_missing])
    assert days[p_prob_start.pk] == 10
    assert days[p_left_snap.pk] == 10
    assert days[p_left_missing.pk] is None


def test_hire_date_falls_back_to_probation_start_in_list_filter_detail_and_migration(settings):
    import importlib
    from datetime import date

    from django.apps import apps as django_apps
    from tests.granular_helpers import (
        activate_granular_permissions,
        create_ready_actor,
        grant_operation,
    )

    from modules.hr.models import Person

    activate_granular_permissions()
    actor, actor_person = create_ready_actor(settings, suffix="hire-fallback-hr")
    grant_operation(actor_person, "hr.view_people")

    fallback_person = Person.objects.create(
        name="肖顺样例",
        employee_no="MCE00000002-T",
        hire_date=None,
        probation_start_date=date(2024, 12, 23),
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    formal_person = Person.objects.create(
        name="正式入职样例",
        employee_no="MCE00000003-T",
        hire_date=date(2024, 11, 1),
        probation_start_date=date(2024, 12, 23),
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )

    page = services.people_page(actor, search="MCE0000000")
    by_id = {item["person_id"]: item for item in page["items"]}
    assert by_id[fallback_person.pk]["hire_date"] == date(2024, 12, 23)
    assert by_id[formal_person.pk]["hire_date"] == date(2024, 11, 1)

    filtered = services.people_page(
        actor,
        search="MCE0000000",
        hire_from=date(2024, 12, 1),
        hire_to=date(2024, 12, 31),
    )
    assert [item["person_id"] for item in filtered["items"]] == [fallback_person.pk]

    detail = services.person_detail(actor, fallback_person.pk)
    assert detail["hire_date"] == date(2024, 12, 23)
    assert detail["probation_start_date"] == date(2024, 12, 23)

    formal_detail = services.person_detail(actor, formal_person.pk)
    assert formal_detail["hire_date"] == date(2024, 11, 1)

    migration = importlib.import_module(
        "modules.hr.migrations.0077_backfill_hire_date_from_probation_start"
    )
    migration.backfill_hire_date_from_probation_start(django_apps, None)
    migration.backfill_hire_date_from_probation_start(django_apps, None)
    fallback_person.refresh_from_db()
    formal_person.refresh_from_db()
    assert fallback_person.hire_date == date(2024, 12, 23)
    assert formal_person.hire_date == date(2024, 11, 1)
