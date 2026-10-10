import pytest
from django.test import Client

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity
from modules.iam.services import provision_access
from modules.integration.models import IntegrationSyncBatch
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    settings.SESSION_COOKIE_SECURE = False
    grant = provision_access(
        tenant_key="tenant-a", employee_no="ADMIN", display_name="管理员", administrator=True
    )
    identity = FeishuIdentity.objects.create(
        user=grant.user,
        app_id="cli-test",
        tenant_key="tenant-a",
        open_id="ou-admin",
        employee_no="ADMIN",
    )
    client = Client()
    client.force_login(grant.user)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = grant.user.auth_version
    session.save()
    return client


def test_assignment_api_returns_history_and_current_person_fields(admin_client):
    department = Organization.objects.create(organization_code="D1", organization_name="研发部")
    position = Position.objects.create(
        position_code="P1", position_name="工程师", organization=department
    )
    person = Person.objects.create(employee_no="E1", name="张三")
    response = admin_client.post(
        f"/api/v1/hr/people/{person.pk}/assignments",
        {"organization_id": department.pk, "position_id": position.pk, "reason": "首次任职"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["organization_id"] == department.pk
    history = admin_client.get(f"/api/v1/hr/people/{person.pk}/assignments")
    assert history.status_code == 200, history.content
    assert history.json()["items"][0]["organization_name"] == "研发部"
    people = admin_client.get("/api/v1/hr/people")
    assert people.status_code == 200, people.content
    assert people.json()["items"][0]["position_id"] == position.pk
    assert people.json()["items"][0]["position_name"] == "工程师"


def test_directory_preview_api_serializes_review_items(admin_client):
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="INITIAL",
        tenant_key="tenant-a",
        details={
            "scope": {"complete": True, "department_ids": ["D1"], "user_ids": []},
            "summary": {"missing": 1},
            "departments": [
                {
                    "external_id": "od-1",
                    "name": "研发部",
                    "parent_external_id": "0",
                    "classification": "NEW",
                    "organization_id": None,
                    "decision": "CREATE",
                }
            ],
            "items": [
                {
                    "open_id": "ou-1",
                    "employee_no": "",
                    "name": "无工号",
                    "status": "ACTIVE",
                    "department_ids": ["od-1"],
                    "job_title": "工程师",
                    "classification": "MISSING",
                    "person_id": None,
                    "decision": "REVIEW",
                    "chosen_department_id": None,
                    "chosen_position_id": None,
                    "chosen_position_name": None,
                }
            ],
        },
    )
    response = admin_client.get(f"/api/v1/integrations/feishu/directory/batches/{batch.pk}")
    assert response.status_code == 200, response.content
    assert response.json()["summary"]["missing"] == 1
    assert response.json()["items"][0]["decision"] == "REVIEW"


def test_legacy_partial_master_updates_preserve_omitted_status_and_parent(admin_client):
    parent = Organization.objects.create(organization_code="parent", organization_name="parent")
    department = Organization.objects.create(
        organization_code="inactive", organization_name="before", parent=parent, status="INACTIVE"
    )
    person = Person.objects.create(employee_no="partial", name="before", status="INACTIVE")
    response = admin_client.patch(
        f"/api/v1/organization/departments/{department.pk}",
        {"organization_name": "changed"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert (response.json()["parent_id"], response.json()["status"]) == (parent.pk, "INACTIVE")
    response = admin_client.patch(
        f"/api/v1/hr/people/{person.pk}",
        {"name": "changed"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert (response.json()["employee_no"], response.json()["status"]) == ("partial", "INACTIVE")
