"""组织只读响应暴露明确公司归属和版本，未知归属不能伪装已回填。"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from tests import test_organization_assignment_api as assignment_api

from modules.audit.models import BusinessOperation
from modules.organization.models import Organization, Position
from modules.organization.services import save_company, save_department, save_position
from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

pytestmark = pytest.mark.django_db
_client = pytest.fixture(name="_admin_client")(assignment_api.admin_client.__wrapped__)


def test_organization_lists_return_explicit_company_and_version(_admin_client):
    from tests.granular_helpers import activate_granular_permissions

    from modules.iam.models import LoginGrant

    activate_granular_permissions()
    actor = LoginGrant.objects.get(tenant_key="tenant-a", employee_no="ADMIN").user
    company = save_company(actor, CompanyCommand("重庆沐晨人工智能科技有限公司"))
    department = save_department(actor, DepartmentCommand("数据部", company.pk, company.pk))
    position = save_position(actor, PositionCommand("工程师", company.pk))
    for path, identifier, row in [
        ("departments", "organization_id", department),
        ("positions", "position_id", position),
    ]:
        response = _admin_client.get("/api/v1/organization/" + path)
        assert response.status_code == 200, response.content
        data = next(item for item in response.json() if item[identifier] == row.pk)
        assert data["company_id"] == company.pk
        assert data["company_name"] == "重庆沐晨人工智能科技有限公司"
        assert data["version"] == row.version
        if path == "positions":
            assert data["organization_id"] is None  # 公司职位没有旧部门外键仍能序列化。


def test_organization_query_does_not_infer_company_or_repair_legacy_rows(_admin_client):
    department = Organization.objects.create(organization_code="D", organization_name="公司总部")
    position = Position.objects.create(
        position_code="P", position_name="工程师", organization=department
    )
    before = BusinessOperation.objects.count()
    for path in ["departments", "positions"]:
        response = _admin_client.get("/api/v1/organization/" + path)
        assert response.status_code == 200, response.content
        assert response.json()[0]["company_id"] is None
        assert response.json()[0]["company_name"] is None
    department.refresh_from_db()
    position.refresh_from_db()
    assert department.company_id is None and position.company_id is None
    assert BusinessOperation.objects.count() == before


@pytest.mark.parametrize("path", ["departments", "positions"])
def test_organization_company_names_do_not_query_per_row(_admin_client, path):
    company = Organization.objects.create(
        organization_code="C", organization_name="公司", organization_type="COMPANY"
    )

    def add(index):
        if path == "departments":
            Organization.objects.create(
                organization_code=f"D-{index}",
                organization_name=f"部门{index}",
                company=company,
                parent=company,
            )
        else:
            Position.objects.create(
                position_code=f"P-{index}", position_name=f"职位{index}", company=company
            )

    add(0)
    with CaptureQueriesContext(connection) as first:
        response = _admin_client.get("/api/v1/organization/" + path)
        assert response.status_code == 200, response.content
        assert response.json()[0]["company_name"] == "公司"
    for index in range(1, 21):
        add(index)
    with CaptureQueriesContext(connection) as expanded:
        response = _admin_client.get("/api/v1/organization/" + path)
        assert response.status_code == 200, response.content
        assert len(response.json()) == 21
        assert all(row["company_name"] == "公司" for row in response.json())
    assert len(expanded) == len(first)
