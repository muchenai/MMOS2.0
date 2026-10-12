import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, User, UserPersonLink
from modules.iam.services import sync_directory_accounts
from modules.integration.models import IntegrationSyncBatch
from modules.integration.services import confirm_directory_accounts
from modules.organization.models import FeishuDepartmentMapping, Organization, Position

pytestmark = pytest.mark.django_db


@pytest.fixture
def administrator(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    user = User.objects.create_user(username="administrator", is_superuser=True)
    LoginGrant.objects.create(
        user=user, tenant_key="tenant", employee_no="ADMIN", display_name="Admin"
    )
    identity = FeishuIdentity.objects.create(
        user=user, app_id="test-app", tenant_key="tenant", open_id="ou-admin", employee_no="ADMIN"
    )
    return user, identity


def row(employee_no, open_id, *, status="ACTIVE"):
    return {"employee_no": employee_no, "open_id": open_id, "name": employee_no, "status": status}


def test_unique_directory_identity_creates_account_and_person_link(administrator):
    actor, _ = administrator
    person = Person.objects.create(employee_no="E1", name="Employee")
    result = sync_directory_accounts(
        actor, tenant_key="tenant", app_id="test-app", records=[row("E1", "ou-e1")]
    )
    assert result == {"accounts_created": 1, "identities_bound": 1, "people_linked": 1, "ready": 1}
    grant = LoginGrant.objects.get(employee_no="E1")
    assert not grant.user.has_usable_password()
    assert not grant.user.is_superuser
    assert FeishuIdentity.objects.get(open_id="ou-e1").user_id == grant.user_id
    assert UserPersonLink.objects.get(person=person).user_id == grant.user_id
    repeated = sync_directory_accounts(
        actor, tenant_key="tenant", app_id="test-app", records=[row("E1", "ou-e1")]
    )
    assert repeated == {"ready": 1}


def test_ambiguous_and_disabled_records_never_take_over(administrator):
    actor, _ = administrator
    Person.objects.create(employee_no="DUP", name="Duplicate")
    Person.objects.create(employee_no="OFF", name="Disabled")
    Person.objects.create(employee_no="E1", name="Employee")
    disabled_user = User.objects.create_user(username="disabled", is_active=False)
    LoginGrant.objects.create(
        user=disabled_user,
        tenant_key="tenant",
        employee_no="OFF",
        display_name="Disabled",
        is_active=False,
    )
    result = sync_directory_accounts(
        actor,
        tenant_key="tenant",
        app_id="test-app",
        records=[row("DUP", "ou-a"), row("DUP", "ou-b"), row("OFF", "ou-off"), row("E1", "ou-e1")],
    )
    assert result["conflict"] == 2
    assert result["disabled"] == 1
    assert not LoginGrant.objects.filter(employee_no="DUP").exists()
    assert not UserPersonLink.objects.filter(user=disabled_user).exists()


def test_ordinary_user_cannot_provision_directory_accounts(administrator):
    user = User.objects.create_user(username="ordinary")
    Person.objects.create(employee_no="E1", name="Employee")
    with pytest.raises(PermissionDenied):
        sync_directory_accounts(
            user, tenant_key="tenant", app_id="test-app", records=[row("E1", "ou-e1")]
        )
    assert not LoginGrant.objects.filter(employee_no="E1").exists()


def test_legacy_batch_endpoint_cannot_provision_without_new_confirmation(administrator):
    actor, identity = administrator
    Person.objects.create(employee_no="E1", name="Employee")
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="DIFF",
        tenant_key="tenant",
        details={
            "scope": {"complete": True},
            "summary": {},
            "departments": [],
            "items": [
                {
                    **row("E1", "ou-e1"),
                    "department_ids": [],
                    "job_title": "",
                    "classification": "MATCH",
                    "person_id": None,
                    "decision": "SKIP",
                    "chosen_department_id": None,
                    "chosen_position_id": None,
                    "chosen_position_name": None,
                },
            ],
        },
    )
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    path = f"/api/v1/integrations/feishu/directory/batches/{batch.pk}/accounts"
    response = client.post(path)
    assert response.status_code == 400, response.content
    assert client.post(path, data={}, content_type="application/json").status_code == 422
    assert not UserPersonLink.objects.exists()
    batch.refresh_from_db()
    assert "account_sync" not in batch.details


def test_account_sync_does_not_import_new_person_or_infer_assignment(administrator):
    actor, _ = administrator
    department = Organization.objects.create(organization_code="D1", organization_name="PMO")
    Position.objects.create(position_code="P1", position_name="Manager", organization=department)
    FeishuDepartmentMapping.objects.create(
        tenant_key="tenant", external_id="od-pmo", organization=department
    )
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="DIFF",
        tenant_key="tenant",
        details={
            "scope": {"complete": True},
            "items": [
                {
                    **row("E2", "ou-e2"),
                    "classification": "NEW",
                    "decision": "IMPORT",
                    "department_ids": ["od-pmo"],
                    "job_title": "Manager",
                }
            ],
        },
    )
    with pytest.raises(HttpError) as denied:
        confirm_directory_accounts(actor, batch.pk)
    assert denied.value.status_code == 503
    batch.refresh_from_db()
    assert "account_sync" not in batch.details
    assert not Person.objects.filter(employee_no="E2").exists()
    assert not LoginGrant.objects.filter(employee_no="E2").exists()


def test_review_items_do_not_receive_accounts(administrator):
    actor, _ = administrator
    Person.objects.create(employee_no="E1", name="Employee")
    Person.objects.create(employee_no="E2", name="Employee 2")
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="DIFF",
        tenant_key="tenant",
        details={
            "scope": {"complete": True},
            "items": [
                {**row("E1", "ou-e1"), "classification": "CONFLICT", "decision": "REVIEW"},
                {**row("E2", "ou-e2"), "classification": "UNASSIGNED", "decision": "SKIP"},
            ],
        },
    )
    with pytest.raises(HttpError) as denied:
        confirm_directory_accounts(actor, batch.pk)
    assert denied.value.status_code == 503
    batch.refresh_from_db()
    assert "account_sync" not in batch.details
    assert not LoginGrant.objects.filter(employee_no__in=["E1", "E2"]).exists()


def test_initial_preview_cannot_open_accounts_before_review(administrator):
    actor, _ = administrator
    Person.objects.create(employee_no="E1", name="Employee")
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="INITIAL",
        tenant_key="tenant",
        details={
            "scope": {"complete": True},
            "items": [
                {**row("E1", "ou-e1"), "classification": "MATCH", "decision": "SKIP"},
            ],
        },
    )
    with pytest.raises(HttpError):
        confirm_directory_accounts(actor, batch.pk)
    assert not LoginGrant.objects.filter(employee_no="E1").exists()


def test_new_person_without_position_requires_separate_hr_import(administrator):
    actor, _ = administrator
    department = Organization.objects.create(organization_code="D1", organization_name="PMO")
    FeishuDepartmentMapping.objects.create(
        tenant_key="tenant", external_id="od-pmo", organization=department
    )
    batch = IntegrationSyncBatch.objects.create(
        status="PREVIEW",
        mode="DIFF",
        tenant_key="tenant",
        details={
            "scope": {"complete": True},
            "items": [
                {
                    **row("E3", "ou-e3"),
                    "classification": "NEW",
                    "decision": "IMPORT",
                    "department_ids": ["od-pmo"],
                    "job_title": "Unknown role",
                },
            ],
        },
    )
    with pytest.raises(HttpError) as denied:
        confirm_directory_accounts(actor, batch.pk)
    assert denied.value.status_code == 503
    batch.refresh_from_db()
    assert "account_sync" not in batch.details
    assert not Person.objects.filter(employee_no="E3").exists()
    assert not LoginGrant.objects.filter(employee_no="E3").exists()
