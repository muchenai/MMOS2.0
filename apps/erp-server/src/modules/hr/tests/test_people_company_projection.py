"""人员目录查询契约：明确公司任职、异常提示，不猜测或修补事实。"""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_organization_assignment_api as assignment_api
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import (
    Candidate,
    EmploymentAssignment,
    OnboardingSigningReceipt,
    PendingOnboarding,
    Person,
    PersonnelChange,
)
from modules.iam.models import LoginGrant
from modules.organization.models import WorkLocation

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
_roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)
_client = pytest.fixture(name="_admin_client")(assignment_api.admin_client.__wrapped__)


def directory_row(client, person):
    response = client.get("/api/v1/hr/people", {"search": person.employee_no})
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    return response.json()["items"][0]


def test_people_http_returns_company_coordinates_version_and_qualification(_admin_client, roster):
    r = roster
    assignments.change(r)
    row = directory_row(_admin_client, r.person)
    assert row["current_company"] == {
        "id": r.company.pk,
        "name": "重庆沐晨人工智能科技有限公司",
        "code": r.company.organization_code,
    }
    assert row["current_department"] == {
        "id": r.first.pk,
        "name": "数据部",
        "code": r.first.organization_code,
    }
    assert row["current_position"] == {
        "id": r.position.pk,
        "name": "标注专员",
        "code": r.position.position_code,
    }
    assert row["assignment_version"] == 1
    assert row["assignment_status"] == "VALID" and row["assignment_issue"] is None
    assert row["position_name"] == "标注专员"
    # 列表不能泄露同步原文、权限解释或人员敏感档案。
    assert "payload" not in row and "operations_after" not in row


@pytest.mark.parametrize(
    "kind,want,issue",
    [
        ("unmapped", "COMPANY_UNCONFIRMED", "公司归属未确认"),
        ("future", "NO_CURRENT_ASSIGNMENT", "没有当前有效主任职"),
        ("projection", "PROJECTION_CONFLICT", "当前任职与人员资料不一致"),
        ("inactive_position", "STRUCTURE_INVALID", "公司、部门、职位或主管关系无效"),
        ("inactive_position_preserved", "VALID", None),
        ("left", "PERSON_INELIGIBLE", "人员状态不符合有效内部人员要求"),
        ("duplicate", "ASSIGNMENT_CONFLICT", "存在多个当前有效主任职"),
    ],
)
def test_people_http_reports_anomaly_without_repairing_records(
    _admin_client, roster, kind, want, issue
):
    r = roster
    assignment = assignments.change(r)
    if kind == "unmapped":
        Person.objects.filter(pk=r.person.pk).update(company_id=None)
    elif kind == "future":
        EmploymentAssignment.objects.filter(pk=assignment.pk).update(
            effective_from=timezone.localdate() + timedelta(days=1)
        )
    elif kind == "projection":
        Person.objects.filter(pk=r.person.pk).update(organization_id=r.second.pk)
    elif kind in {"inactive_position", "inactive_position_preserved"}:
        # 停用岗位只有在明确保留已有任职时，才继续通过资格判断。
        r.position.status = "INACTIVE"
        r.position.assignment_access_preserved = kind == "inactive_position_preserved"
        r.position.save(update_fields=["status", "assignment_access_preserved"])
    elif kind == "left":
        Person.objects.filter(pk=r.person.pk).update(employment_status="LEFT")
    else:
        # 唯一约束保护未结束主任职，但两条带未来结束日期的事实仍可能日期重叠。
        tomorrow = timezone.localdate() + timedelta(days=1)
        EmploymentAssignment.objects.filter(pk=assignment.pk).update(effective_to=tomorrow)
        EmploymentAssignment.objects.create(
            person=r.person,
            company=r.company,
            organization=r.first,
            position=r.position,
            manager=r.manager,
            effective_from=timezone.localdate(),
            effective_to=tomorrow,
        )
    before = list(Person.objects.order_by("pk").values())
    history = list(EmploymentAssignment.objects.order_by("pk").values())
    counts = (BusinessOperation.objects.count(), PersonnelChange.objects.count())
    row = directory_row(_admin_client, r.person)
    assert (row["assignment_status"], row["assignment_issue"]) == (want, issue)
    if kind == "unmapped":
        assert row["current_company"] is None  # 不从部门猜测公司。
    if kind == "projection":
        assert row["current_department"]["id"] == r.second.pk  # 展示原值并明确异常。
    assert list(Person.objects.order_by("pk").values()) == before
    assert list(EmploymentAssignment.objects.order_by("pk").values()) == history
    assert (BusinessOperation.objects.count(), PersonnelChange.objects.count()) == counts


def test_people_projection_uses_current_names_not_historical_snapshots(_admin_client, roster):
    r = roster
    assignment = assignments.change(r)
    r.first.organization_name = "新的部门名称"
    r.first.save(update_fields=["organization_name"])
    row = directory_row(_admin_client, r.person)
    assert row["current_department"]["name"] == "新的部门名称"
    assignment.refresh_from_db()
    assert assignment.department_name_snapshot == "数据部"


def test_people_projection_includes_verified_onboarding_contract_status(_admin_client, roster):
    onboarding = PendingOnboarding.objects.create(
        person=roster.person,
        details={"local_contract_status": "signed"},
    )
    assert directory_row(_admin_client, roster.person)["onboarding_contract_status"] == "SIGNED"
    onboarding.details = {"local_contract_status": "unsigned"}
    onboarding.save(update_fields=["details", "updated_at"])
    assert directory_row(_admin_client, roster.person)["onboarding_contract_status"] == "UNSIGNED"


def test_people_projection_calculates_on_duty_days_from_training_start(_admin_client, roster):
    candidate = Candidate.objects.create(
        source_key=f"on-duty-{roster.person.pk}",
        details={
            "arrival_date": "2026-11-01",
            "local_training": {"schedule": {"day_one": "2026-11-03"}},
        },
    )
    PendingOnboarding.objects.create(
        person=roster.person,
        details={"local_training_candidate_id": str(candidate.pk)},
    )
    row = directory_row(_admin_client, roster.person)
    assert row["on_duty_days"] == (timezone.localdate() - date(2026, 11, 3)).days + 1


def test_people_projection_does_not_guess_left_duration_without_last_working_date(
    _admin_client, roster
):
    Person.objects.filter(pk=roster.person.pk).update(employment_status="LEFT")
    row = directory_row(_admin_client, roster.person)
    assert row["on_duty_days"] is None


def test_people_projection_accepts_company_position_without_old_department(_admin_client, roster):
    r = roster
    assert r.position.organization_id is None
    assignments.change(r)
    assert directory_row(_admin_client, r.person)["assignment_status"] == "VALID"


def test_people_projection_preserves_search_order_count_and_pagination(roster):
    r = roster
    assignments.change(r)
    Person.objects.create(employee_no="DIR-0", name="无任职", company=r.company)
    later = Person.objects.create(employee_no="DIR-1", name="成员二", company=r.company)
    page = services.people_page(r.actor, search="成员", offset=1, limit=1)
    assert page["count"] == 2
    assert page["items"][0]["person_id"] == later.pk
    assert page["items"][0]["assignment_status"] == "NO_CURRENT_ASSIGNMENT"
    assert page["items"][0]["current_department"] is None


def test_people_projection_does_not_add_queries_per_row(_admin_client, roster):
    r = roster
    assignments.change(r)
    with CaptureQueriesContext(connection) as first:
        response = _admin_client.get("/api/v1/hr/people", {"search": "成员", "limit": 100})
        assert response.status_code == 200
        assert response.json()["items"][0]["assignment_status"] == "VALID"
    Person.objects.bulk_create(
        [Person(employee_no=f"DIR-{i}", name=f"成员-{i}", company=r.company) for i in range(50)]
    )
    with CaptureQueriesContext(connection) as expanded:
        response = _admin_client.get("/api/v1/hr/people", {"search": "成员", "limit": 100})
        assert response.status_code == 200
        assert response.json()["count"] == 51
        assert response.json()["items"][-1]["assignment_status"] == "NO_CURRENT_ASSIGNMENT"
    assert len(expanded) == len(first)


def test_people_projection_still_checks_immediate_view_permission(settings, roster):
    from django.core.exceptions import PermissionDenied

    actor, person = create_ready_actor(settings, suffix="people-projection")
    grant = grant_operation(person, "hr.view_people")
    page = services.people_page(actor)
    assert page["count"] > 0
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.people_page(actor)
    grant.is_active = True
    grant.save(update_fields=["is_active"])
    LoginGrant.objects.filter(user=actor).update(is_active=False)
    with pytest.raises(PermissionDenied):
        services.people_page(actor)


def test_people_projection_null_position_and_empty_page_are_explicit(_admin_client, roster):
    r = roster
    assignments.change(r, position_id=None, manager_id=None)
    row = directory_row(_admin_client, r.person)
    assert row["assignment_status"] == "VALID"
    assert row["current_position"] is None and row["position_name"] is None
    response = _admin_client.get("/api/v1/hr/people", {"search": "not-found"})
    assert response.status_code == 200
    assert response.json() == {"items": [], "count": 0}


def test_people_projection_does_not_cache_person_status_between_requests(_admin_client, roster):
    r = roster
    assignments.change(r)
    assert directory_row(_admin_client, r.person)["assignment_status"] == "VALID"
    Person.objects.filter(pk=r.person.pk).update(employment_status="LEFT")
    assert directory_row(_admin_client, r.person)["assignment_status"] == "PERSON_INELIGIBLE"


def test_people_projection_marks_changed_assignment_during_query(roster, monkeypatch):
    from modules.iam import services as iam

    r = roster
    assignments.change(r)
    original = iam.company_assignment_qualifications

    def change_between_reads(*args, **kwargs):
        assignments.change(
            r, department_id=r.second.pk, expected_version=1, idempotency_key="during-directory"
        )
        return original(*args, **kwargs)

    # 在真实列表与真实资格查询间执行真实任职事务；不替换资格计算结果。
    monkeypatch.setattr(iam, "company_assignment_qualifications", change_between_reads)
    page = services.people_page(r.actor, search="E-1")
    row = page["items"][0]
    assert row["assignment_version"] == 1 and row["current_department"]["id"] == r.first.pk
    assert row["assignment_status"] == "READ_CHANGED"
    assert row["assignment_issue"] == "读取期间任职资料发生变化，请重新查询"
    r.person.refresh_from_db()
    assert r.person.assignment_version == 2 and r.person.organization_id == r.second.pk


def test_people_list_filters_before_pagination_and_rejects_reversed_dates(_admin_client):
    wanted = Person.objects.create(
        employee_no="FILTER-1",
        name="筛选甲",
        employment_status="EMPLOYED",
        probation_status="PROBATION",
        hire_date="2026-11-01",
    )
    Person.objects.create(
        employee_no="FILTER-2",
        name="筛选乙",
        employment_status="EMPLOYED",
        probation_status="REGULAR",
        hire_date="2026-11-01",
    )
    Person.objects.create(
        employee_no="FILTER-3",
        name="筛选丙",
        employment_status="LEFT",
        probation_status="PROBATION",
        hire_date="2026-11-01",
    )
    Person.objects.create(
        employee_no="FILTER-4",
        name="筛选丁",
        employment_status="EMPLOYED",
        probation_status="PROBATION",
        hire_date="2026-10-31",
    )
    query = {
        "search": "FILTER-",
        "employment_status": "EMPLOYED",
        "probation_status": "PROBATION",
        "hire_from": "2026-11-01",
        "hire_to": "2026-11-01",
        "limit": 1,
    }
    response = _admin_client.get("/api/v1/hr/people", query)
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    assert [item["person_id"] for item in response.json()["items"]] == [wanted.pk]
    row = response.json()["items"][0]
    assert row["personnel_stage"] == "PROBATION"
    assert row["onboarding_contract_status"] is None

    query["hire_to"] = "2026-10-31"
    response = _admin_client.get("/api/v1/hr/people", query)
    assert response.status_code == 422, response.content


@pytest.mark.parametrize(
    ("employment_type", "probation_status", "expected"),
    [
        ("INTERN", "UNKNOWN", "INTERNSHIP"),
        ("劳务返聘", "UNKNOWN", "REEMPLOYED"),
        ("unconfirmed-source-value", "UNKNOWN", None),
    ],
)
def test_people_stage_uses_explicit_employment_type_without_guessing(
    _admin_client, employment_type, probation_status, expected
):
    person = Person.objects.create(
        employee_no=f"STAGE-{employment_type[:4]}",
        name="阶段人员",
        employment_type=employment_type,
        probation_status=probation_status,
        employment_status="EMPLOYED",
    )
    response = _admin_client.get("/api/v1/hr/people", {"search": person.employee_no, "limit": 1})
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["personnel_stage"] == expected
    filtered = _admin_client.get(
        "/api/v1/hr/people",
        {"search": person.employee_no, "personnel_stage": expected or "UNKNOWN"},
    )
    assert filtered.status_code == 200, filtered.content
    assert filtered.json()["count"] == 1


def test_people_unsigned_filter_matches_the_latest_displayed_status(_admin_client):
    from modules.hr.models import PendingOnboarding

    signed, unsigned, unknown = [
        Person.objects.create(employee_no=f"CONTRACT-FILTER-{i}", name=f"人员{i}") for i in range(3)
    ]
    PendingOnboarding.objects.create(person=signed, details={"local_contract_status": "unsigned"})
    PendingOnboarding.objects.create(person=signed, details={"local_contract_status": "signed"})
    PendingOnboarding.objects.create(
        person=unsigned, details={"direct_contract_status": "", "local_contract_status": "unsigned"}
    )
    PendingOnboarding.objects.create(person=unknown, details={"local_contract_status": "unknown"})
    response = _admin_client.get(
        "/api/v1/hr/people",
        {
            "search": "CONTRACT-FILTER-",
            "onboarding_contract_status": "UNSIGNED",
            "limit": 1,
        },
    )
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 1
    assert response.json()["items"][0]["person_id"] == unsigned.pk
    assert response.json()["items"][0]["onboarding_contract_status"] == "UNSIGNED"


def test_people_filter_and_projection_ignore_superseded_receipt(_admin_client):
    person = Person.objects.create(employee_no="ONBOARD-REISSUE", name="续办人员")
    case = PendingOnboarding.objects.create(person=person)
    facts = dict(
        onboarding=case,
        employee_no=person.employee_no,
        candidate_source_key="formal-reissued",
        recruitment_number="REC-TEST",
        observed_at=timezone.now(),
    )
    OnboardingSigningReceipt.objects.create(
        **facts,
        task_id="old",
        source_record_key="row-old",
        state="unsigned",
        superseded_at=timezone.now(),
    )
    filters = {"search": person.employee_no, "onboarding_contract_status": "UNSIGNED"}
    assert _admin_client.get("/api/v1/hr/people", filters).json()["count"] == 0
    receipt = OnboardingSigningReceipt.objects.create(
        **facts, task_id="current", source_record_key="row-current", state="unsigned"
    )
    result = _admin_client.get("/api/v1/hr/people", filters).json()
    assert result["count"] == 1
    assert result["items"][0]["onboarding_contract_status"] == "UNSIGNED"
    receipt.state = "signed"
    receipt.save(update_fields=["state"])
    assert _admin_client.get("/api/v1/hr/people", filters).json()["count"] == 0
    assert directory_row(_admin_client, person)["onboarding_contract_status"] == "SIGNED"


def test_people_filters_use_assignment_ids_and_keep_options_when_no_row_matches(
    _admin_client, roster
):
    r = roster
    assignments.change(r)
    location = WorkLocation.objects.create(
        name="筛选地点",
        code="LOC-FILTER",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=r.actor,
    )
    Person.objects.filter(pk=r.person.pk).update(work_location_ref=location)
    query = {
        "department_id": r.first.pk,
        "position_id": r.position.pk,
        "work_location_id": location.pk,
        "employment_type": "FULL_TIME",
        "include_filter_options": True,
        "limit": 1,
    }
    response = _admin_client.get("/api/v1/hr/people", query)
    assert response.status_code == 200, response.content
    payload = response.json()
    assert payload["count"] == 1
    assert payload["items"][0]["person_id"] == r.person.pk
    options = payload["filter_options"]
    assert [item["id"] for item in options["departments"]] == [r.first.pk]
    assert [item["id"] for item in options["positions"]] == [r.position.pk]
    assert [item["id"] for item in options["work_locations"]] == [location.pk]
    assert "FULL_TIME" in options["employment_types"]

    response = _admin_client.get("/api/v1/hr/people", {**query, "department_id": r.second.pk})
    assert response.status_code == 200, response.content
    assert response.json() == {"items": [], "count": 0, "filter_options": options}


def test_granular_people_routes_block_direct_creation_and_edit(_admin_client, roster):
    person = roster.person
    response = _admin_client.post(
        "/api/v1/hr/people",
        {"employee_no": "DIRECT-1", "name": "直接建档"},
        content_type="application/json",
    )
    assert response.status_code == 403, response.content
    assert not Person.objects.filter(employee_no="DIRECT-1").exists()

    response = _admin_client.patch(
        f"/api/v1/hr/people/{person.pk}",
        {"name": "直接更正", "status": "INACTIVE"},
        content_type="application/json",
    )
    assert response.status_code == 403, response.content
    person.refresh_from_db()
    assert person.name == "成员"
    assert person.status == "ACTIVE"


def test_historical_import_preserves_dates_audit_and_replay(_admin_client, roster, monkeypatch):
    from modules.hr.use_cases import historical_person

    r = roster
    data = {
        "employee_no": "MCE00000125",
        "name": "历史测试人员",
        "employment_type": "FULL_TIME",
        "company_id": r.company.pk,
        "department_id": r.first.pk,
        "position_id": r.position.pk,
        "hire_date": "2020-01-01",
        "assignment_date": "2021-03-05",
        "source_reference": "synthetic-archive-125",
        "account_evidence_reference": "synthetic-account-check-125",
        "confirmed_prelaunch_employment": True,
    }
    base = "/api/v1/hr/historical-people"
    response = _admin_client.post(base + "/preview", data, content_type="application/json")
    assert response.status_code == 409, response.content
    response = _admin_client.post(
        base, {**data, "preview_token": "unverified"}, content_type="application/json"
    )
    assert response.status_code == 409, response.content
    assert not Person.objects.filter(employee_no=data["employee_no"]).exists()
    # 模拟可信来源已接入，独立验证其后的事务及幂等行为。
    monkeypatch.setattr(historical_person, "historical_person_source_ready", lambda: True)
    response = _admin_client.post(base + "/preview", data, content_type="application/json")
    assert response.status_code == 200, response.content
    preview = response.json()
    assert preview["department"] == r.first.organization_name
    assert not Person.objects.filter(employee_no=data["employee_no"]).exists()
    body = {**data, "preview_token": preview["preview_token"]}
    response = _admin_client.post(
        base, {**body, "name": "改动预览"}, content_type="application/json"
    )
    assert response.status_code == 409, response.content
    response = _admin_client.post(base, body, content_type="application/json")
    assert response.status_code == 200, response.content
    result = response.json()
    person = Person.objects.get(pk=result["person_id"])
    assignment = EmploymentAssignment.objects.get(pk=result["assignment_id"])
    assert person.hire_date.isoformat() == data["hire_date"]
    assert person.employment_status == "EMPLOYED"
    assert assignment.effective_from.isoformat() == data["assignment_date"]
    event = BusinessOperation.objects.get(action="person.historical_imported", object_id=person.pk)
    assert event.after["source_reference"] == data["source_reference"]
    assert event.after["account_evidence_reference"] == data["account_evidence_reference"]
    assert _admin_client.post(base, body, content_type="application/json").json() == result

    body = {**data, "employee_no": "MCE00000126", "source_reference": "synthetic-archive-126"}
    preview = _admin_client.post(base + "/preview", body, content_type="application/json").json()
    body["preview_token"] = preview["preview_token"]

    def reject_audit(**kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(historical_person, "record_business_operation", reject_audit)
    with pytest.raises(RuntimeError, match="synthetic audit failure"):
        _admin_client.post(base, body, content_type="application/json")
    assert not Person.objects.filter(employee_no=body["employee_no"]).exists()


def test_pending_resignation_leaving_keeps_valid_assignment_until_cutoff(
    _admin_client, roster, django_user_model
):
    from modules.iam.models import IntegrationAuthorityGrant
    from modules.integration.models import (
        ApprovalEvidence,
        FeishuPersonMapping,
        FeishuSyncConfig,
        FeishuTenant,
        IntegrationInboxEvent,
    )

    r = roster
    assignments.change(r)
    company = r.company
    tenant = FeishuTenant.objects.create(tenant_key="leaving-tenant")
    config = FeishuSyncConfig.objects.create(app_id="cli-leaving", tenant=tenant, company=company)
    principal = django_user_model.objects.create_user(
        username="leaving-worker", is_integration_principal=True
    )
    now = timezone.now()
    authority = IntegrationAuthorityGrant.objects.create(
        principal=principal,
        app_id=config.app_id,
        tenant_key=tenant.tenant_key,
        company=company,
        operation="RESIGNATION",
        valid_until=now + timedelta(days=5),
    )
    pm = FeishuPersonMapping.objects.create(
        person=r.person,
        tenant=tenant,
        app_id=config.app_id,
        open_id="ou_leaving_1",
        employee_no_snapshot=r.person.employee_no,
    )
    event = IntegrationInboxEvent.objects.create(
        config=config,
        config_version=config.version,
        app_id=config.app_id,
        tenant=tenant,
        external_event_id="evt-leaving-1",
        instance_code="inst-leaving-1",
        approval_code="852C591F-D3AB-44A3-B5ED-411136B5E9C7",
        approval_status="APPROVED",
        event_id="feishu-http-signed:evt-leaving-1",
        event_key="evt-leaving-1",
        provider="FEISHU_APPROVAL_V1",
        transport="HTTP_SIGNED",
        status="PROCESSED",
        event_type="approval_instance",
        correlation_key="corr-leaving-1",
        event_version=1,
        payload_hash="hash-leaving-1",
        verified_at=now,
        occurred_at=now,
    )
    evidence = ApprovalEvidence.objects.create(
        event=event,
        person_mapping=pm,
        mapping_version=pm.version,
        authority=authority,
        authority_version=authority.version,
        person=r.person,
        assignment_version=r.person.assignment_version,
        change_type="RESIGNATION",
        approval_status="APPROVED",
        reverted=False,
        subject_source="SELF_APPLICANT",
        effective_at=now + timedelta(days=3),
        detail_digest="digest-leaving-1",
    )
    PersonnelChange.objects.create(
        person=r.person,
        source_event=event,
        approval_evidence=evidence,
        source_key="resignation-leaving-1",
        company=company,
        expected_version=r.person.assignment_version,
        change_type="RESIGNATION",
        status="WAITING",
        effective_at=now + timedelta(days=3),
        access_cutoff_at=now + timedelta(days=3),
    )
    Person.objects.filter(pk=r.person.pk).update(employment_status="LEAVING")

    row = directory_row(_admin_client, r.person)
    assert row["assignment_status"] == "VALID"
    assert row["assignment_issue"] is None
    detail = _admin_client.get(f"/api/v1/hr/people/{r.person.pk}")
    assert detail.status_code == 200
    assert detail.json()["assignment_status"] == "VALID"
