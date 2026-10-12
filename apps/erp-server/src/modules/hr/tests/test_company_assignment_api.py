"""真实 Session HTTP 任职闭环，捕获旧 DTO、预览绕过和重放版本错误。"""

import pytest
from django.test import Client
from tests import test_organization_assignment_api as old_api

from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, PersonnelChange
from modules.iam.models import LoginGrant
from modules.integration.models import IntegrationSyncBatch
from modules.organization.models import Organization

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
_client = pytest.fixture(name="admin_client")(old_api.admin_client.__wrapped__)
_roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)


def payload(r, **changes):
    return dict(
        company_id=r.company.pk,
        department_id=r.first.pk,
        position_id=r.position.pk,
        manager_id=r.manager.pk,
        expected_version=0,
        idempotency_key="http-1",
        reason="初次任职",
        **changes,
    )


def post(client, path, data):
    return client.post(path, data, content_type="application/json")


def preview(client, r, data):
    response = post(client, f"/api/v1/hr/people/{r.person.pk}/assignments/preview", data)
    assert response.status_code == 200, response.content
    return response.json()


def submit(client, r, data):
    result = preview(client, r, data)
    return post(
        client,
        f"/api/v1/hr/people/{r.person.pk}/assignments",
        {**data, "preview_token": result["preview_token"]},
    )


def test_preview_is_readonly_and_confirm_returns_receipt_version(admin_client, roster):
    r = roster
    before = BusinessOperation.objects.count()
    info = preview(admin_client, r, payload(r))
    assert info["before"] == dict(
        company_id=None, department_id=None, position_id=None, manager_id=None
    )
    assert info["after"]["department_id"] == r.first.pk
    assert not EmploymentAssignment.objects.exists()
    assert not PersonnelChange.objects.exists()
    assert BusinessOperation.objects.count() == before
    response = post(
        admin_client,
        f"/api/v1/hr/people/{r.person.pk}/assignments",
        {
            **payload(r),
            "preview_token": info["preview_token"],
        },
    )
    assert response.status_code == 200, response.content
    assert response.json()["result_version"] == 1
    assert response.json()["department_id"] == r.first.pk
    assert response.json()["company_id"] == r.company.pk
    assert EmploymentAssignment.objects.count() == 1
    assert PersonnelChange.objects.count() == 1


def test_replay_after_later_change_returns_original_result_version(admin_client, roster):
    r = roster
    data = payload(r)
    info = preview(admin_client, r, data)
    first = post(
        admin_client,
        f"/api/v1/hr/people/{r.person.pk}/assignments",
        {
            **data,
            "preview_token": info["preview_token"],
        },
    )
    assert first.status_code == 200, first.content
    later = {
        **data,
        "department_id": r.second.pk,
        "expected_version": 1,
        "idempotency_key": "http-2",
    }
    assert submit(admin_client, r, later).json()["result_version"] == 2
    replay = post(
        admin_client,
        f"/api/v1/hr/people/{r.person.pk}/assignments",
        {
            **data,
            "preview_token": "expired-retry",
        },
    )
    assert replay.status_code == 200, replay.content
    assert replay.json()["assignment_id"] == first.json()["assignment_id"]
    assert replay.json()["result_version"] == 1
    assert EmploymentAssignment.objects.count() == PersonnelChange.objects.count() == 2


@pytest.mark.parametrize("invalid", ["old", "missing_token", "forged_token", "bool_version"])
def test_invalid_submission_cannot_write(admin_client, roster, invalid):
    r = roster
    data = payload(r)
    expected = 422
    if invalid == "old":
        r.position.organization = r.first
        r.position.save(update_fields=["organization"])
        data = dict(organization_id=r.first.pk, position_id=r.position.pk, reason="绕过")
    elif invalid == "forged_token":
        data["preview_token"] = "forged"
        expected = 409
    elif invalid == "bool_version":
        data.update(expected_version=True, preview_token="forged")
    response = post(admin_client, f"/api/v1/hr/people/{r.person.pk}/assignments", data)
    assert response.status_code == expected, response.content
    assert not EmploymentAssignment.objects.exists()
    assert not PersonnelChange.objects.exists()
    r.person.refresh_from_db()
    assert r.person.assignment_version == 0 and r.person.organization_id is None


def test_options_use_person_company_and_do_not_filter_positions_by_department(admin_client, roster):
    r = roster
    response = admin_client.get("/api/v1/hr/assignment-options", {"person_id": r.person.pk})
    assert response.status_code == 200, response.content
    assert response.json()["company_id"] == r.company.pk
    assert response.json()["assignment_version"] == 0
    assert [row["id"] for row in response.json()["positions"]] == [r.position.pk]
    assert {row["id"] for row in response.json()["departments"]} == {r.first.pk, r.second.pk}
    searched = admin_client.get(
        "/api/v1/hr/assignment-options", {"person_id": r.person.pk, "search": "E-2"}
    )
    assert searched.json()["managers"][0]["employee_no"] == "E-2"
    assert admin_client.get("/api/v1/hr/assignment-options").status_code == 422


def test_history_returns_immutable_names_and_does_not_fill_unknown_history(admin_client, roster):
    r = roster
    assert submit(admin_client, r, payload(r)).status_code == 200
    Organization.objects.filter(pk=r.first.pk).update(organization_name="部门改名")
    response = admin_client.get(f"/api/v1/hr/people/{r.person.pk}/assignments")
    assert response.status_code == 200, response.content
    assert response.json()["items"][0]["department_name_snapshot"] == "数据部"


def test_existing_preview_cannot_bypass_revoked_operator(admin_client, roster):
    r = roster
    data = payload(r)
    info = preview(admin_client, r, data)
    actor = LoginGrant.objects.get(tenant_key="tenant-a", employee_no="ADMIN").user
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    response = post(
        admin_client,
        f"/api/v1/hr/people/{r.person.pk}/assignments",
        {
            **data,
            "preview_token": info["preview_token"],
        },
    )
    assert response.status_code == 403, response.content
    assert not EmploymentAssignment.objects.exists()


def test_assignment_endpoints_require_session(roster):
    r = roster
    response = post(Client(), f"/api/v1/hr/people/{r.person.pk}/assignments/preview", payload(r))
    assert response.status_code == 401


def test_assignment_write_requires_csrf_even_with_authenticated_session(admin_client, roster):
    client = Client(enforce_csrf_checks=True)
    client.cookies = admin_client.cookies
    response = post(
        client, f"/api/v1/hr/people/{roster.person.pk}/assignments/preview", payload(roster)
    )
    assert response.status_code == 403
    assert not EmploymentAssignment.objects.exists()
    assert not PersonnelChange.objects.exists()


def test_old_no_argument_directory_confirm_http_is_invalid_without_writing(admin_client, roster):
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a",
        mode="INITIAL",
        status="PREVIEW",
        details={"scope": {"complete": True}, "departments": [], "items": []},
    )
    response = post(
        admin_client, f"/api/v1/integrations/feishu/directory/batches/{batch.pk}/confirm", {}
    )
    assert response.status_code == 422, response.content
    missing = {error["loc"][-1] for error in response.json()["detail"]}
    assert missing == {"expected_version", "preview_digest", "idempotency_key"}
    batch.refresh_from_db()
    assert batch.status == "PREVIEW"
    assert not EmploymentAssignment.objects.exists()
    assert not PersonnelChange.objects.exists()
