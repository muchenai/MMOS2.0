"""人员目录查询契约：明确公司任职、异常提示，不猜测或修补事实。"""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from tests import test_organization_assignment_api as assignment_api
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.models import LoginGrant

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
    elif kind == "inactive_position":
        r.position.status = "INACTIVE"
        r.position.save(update_fields=["status"])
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
