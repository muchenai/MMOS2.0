"""组织真实 HTTP 不得再绕过公司归属和版本命令。"""

from uuid import uuid4

import pytest
from tests import test_organization_assignment_api as old_api
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.iam.models import AuthorizationRevision, LoginGrant
from modules.organization.models import Organization, Position
from modules.organization.services import save_company
from modules.organization.types import CompanyCommand

pytestmark = pytest.mark.django_db
_client = pytest.fixture(name="admin_client")(old_api.admin_client.__wrapped__)


@pytest.fixture
def company(admin_client):
    activate_granular_permissions()
    actor = LoginGrant.objects.get(tenant_key="tenant-a", employee_no="ADMIN").user
    return save_company(actor, CompanyCommand("重庆沐晨人工智能科技有限公司"))


def send(client, method, path, data):
    return getattr(client, method)(
        "/api/v1/organization/" + path, data, content_type="application/json"
    )


@pytest.mark.parametrize("kind", ["departments", "positions"])
def test_company_create_and_versioned_patch(admin_client, company, kind):
    data = {"name": "公司资源", "company_id": company.pk}
    if kind == "departments":
        data["parent_id"] = company.pk
    if kind == "positions":
        dep = send(
            admin_client,
            "post",
            "departments",
            dict(name="岗位部门", company_id=company.pk, parent_id=company.pk),
        ).json()
        data |= dict(
            department_id=dep["organization_id"],
            validity_mode="ALWAYS_ENABLED",
            idempotency_key=str(uuid4()),
        )
    response = send(admin_client, "post", kind, data)
    assert response.status_code == 200, response.content
    identifier = "organization_id" if kind == "departments" else "position_id"
    row = response.json()
    assert row["company_id"] == company.pk
    initial_version = row["version"]
    resource = (Organization if kind == "departments" else Position).objects.get(pk=row[identifier])
    stable_code = resource.organization_code if kind == "departments" else resource.position_code
    for version, status in [
        (None, 422),
        (True, 422),
        (initial_version + 5, 409),
        (initial_version, 200),
        (initial_version, 409),
    ]:
        payload = {"name": "修改", "company_id": company.pk}
        if version is not None:
            payload["expected_version"] = version
        result = send(admin_client, "patch", f"{kind}/{resource.pk}", payload)
        assert result.status_code == status, result.content
    resource.refresh_from_db()
    assert resource.version == initial_version + 1
    assert (
        resource.organization_code if kind == "departments" else resource.position_code
    ) == stable_code
    assert BusinessOperation.objects.filter(
        object_id=resource.pk,
        action=("department.updated" if kind == "departments" else "position.updated"),
    ).count() == (1 if kind == "departments" else 2)


@pytest.mark.parametrize("kind", ["departments", "positions"])
def test_old_payload_rejected_without_any_write(admin_client, company, kind):
    data = (
        {"organization_name": "绕过"}
        if kind == "departments"
        else {"position_name": "绕过", "organization_id": company.pk}
    )
    before = (
        Organization.objects.count(),
        Position.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    )
    response = send(admin_client, "post", kind, data)
    assert response.status_code == 422, response.content
    assert (
        Organization.objects.count(),
        Position.objects.count(),
        BusinessOperation.objects.count(),
        AuthorizationRevision.objects.get(pk=1).version,
    ) == before


def test_department_options_include_company_root_and_versions(admin_client, company):
    response = admin_client.get("/api/v1/organization/department-options")
    assert response.status_code == 200, response.content
    root = next(row for row in response.json() if row["id"] == company.pk)
    assert root == {
        "id": company.pk,
        "name": company.organization_name,
        "company_id": company.pk,
        "kind": "COMPANY",
        "version": 0,
    }


def test_department_filter_cannot_hide_company_positions(admin_client, company):
    department = Organization.objects.create(
        organization_code="D", organization_name="部门", company=company, parent=company
    )
    position = Position.objects.create(position_code="P", position_name="工程师", company=company)
    response = admin_client.get(f"/api/v1/organization/positions?organization_id={department.pk}")
    assert response.status_code == 200, response.content
    assert [row["position_id"] for row in response.json()] == [position.pk]


def test_patch_unknown_company_does_not_backfill(admin_client, company):
    old = Organization.objects.create(organization_code="old", organization_name="旧部门")
    response = send(
        admin_client,
        "patch",
        f"departments/{old.pk}",
        {"company_id": company.pk, "name": "新", "expected_version": 0},
    )
    assert response.status_code == 409, response.content
    old.refresh_from_db()
    assert old.company_id is None and old.organization_name == "旧部门"


@pytest.mark.parametrize("kind", ["departments", "positions"])
def test_company_write_requires_csrf_and_audit_failure_rolls_back(
    admin_client, company, kind, monkeypatch
):
    from django.test import Client

    from modules.audit import services as audit

    payload = {"company_id": company.pk, "name": "不能遗留半成品"}
    if kind == "departments":
        payload["parent_id"] = company.pk
    if kind == "positions":
        dep = send(
            admin_client,
            "post",
            "departments",
            dict(name="回滚测试部门", company_id=company.pk, parent_id=company.pk),
        ).json()
        payload |= dict(
            department_id=dep["organization_id"],
            validity_mode="ALWAYS_ENABLED",
            idempotency_key=str(uuid4()),
        )
    strict = Client(enforce_csrf_checks=True)
    strict.cookies = admin_client.cookies
    counts = (
        Organization.objects.count(),
        Position.objects.count(),
        BusinessOperation.objects.count(),
    )
    revision = AuthorizationRevision.objects.get(pk=1).version
    assert send(strict, "post", kind, payload).status_code == 403

    def fail_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record_business_operation", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        send(admin_client, "post", kind, payload)
    assert (
        Organization.objects.count(),
        Position.objects.count(),
        BusinessOperation.objects.count(),
    ) == counts
    assert AuthorizationRevision.objects.get(pk=1).version == revision
