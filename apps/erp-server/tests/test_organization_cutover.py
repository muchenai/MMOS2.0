"""飞书初始化、ERP 切换、回写与漂移检测的离线演练。"""

import pytest

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import LoginGrant, User
from modules.integration import services
from modules.integration.feishu.organization_client import DirectorySnapshot
from modules.organization.models import Organization


@pytest.mark.django_db
def test_import_cutover_push_and_reconcile_without_implicit_offboarding(settings, monkeypatch):
    settings.FEISHU_CLIENT_ID = "cutover-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["cutover-tenant"]
    actor = User.objects.create_user(username="cutover-admin", is_superuser=True)
    company = Organization.objects.create(
        organization_code="COMPANY", organization_name="总公司", organization_type="COMPANY"
    )
    snapshot = DirectorySnapshot(
        departments=(
            {
                "open_department_id": "od-hr",
                "department_id": "D-HR",
                "parent_department_id": "0",
                "name": "人事处",
            },
        ),
        job_titles=(),
        users=(
            {
                "open_id": "ou-1",
                "employee_no": "E-1",
                "name": "张三",
                "department_ids": ["od-hr"],
                "orders": [],
                "job_title": "",
                "status": "ACTIVE",
            },
        ),
        scope={"department_ids": ["D-HR"], "user_ids": []},
        snapshot_hash="a" * 64,
    )
    monkeypatch.setattr(
        "modules.integration.use_cases.organization_import.FeishuOrganizationClient.fetch_snapshot",
        lambda self: snapshot,
    )

    preview = services.preview_organization_import(actor, {"od-hr": company.pk}, snapshot=snapshot)
    services.execute_organization_import(actor, preview["batch_id"], preview["version"])
    services.execute_organization_import(actor, preview["batch_id"], preview["version"])
    assert EmploymentAssignment.objects.count() == 1
    assert not LoginGrant.objects.exists()
    services.activate_erp_source(actor, preview["batch_id"])

    department = Organization.objects.get(organization_name="人事处")
    department.organization_name = "人力资源部"
    department.save(update_fields=["organization_name"])
    push = services.preview_organization_push(actor)
    services.confirm_organization_push(actor, push["batch_id"], push["version"])

    class Feishu:
        name = "人事处"

        def get_department(self, external_id):
            return {
                "open_department_id": external_id,
                "name": self.name,
                "parent_department_id": "0",
            }

        def patch_department(self, external_id, payload):
            self.name = payload["name"]
            return self.get_department(external_id)

        def get_user(self, open_id):
            return {"open_id": open_id, "department_ids": ["od-hr"], "job_title": ""}

    feishu = Feishu()
    assert services.run_organization_push(push["batch_id"], client=feishu)["status"] == "SUCCESS"
    assert feishu.name == "人力资源部"

    feishu.name = "飞书侧改名"
    assert services.reconcile_organization(actor=actor, client=feishu)["conflicts"] == 1
    department.refresh_from_db()
    assert department.organization_name == "人力资源部"
    assert Person.objects.get(employee_no="E-1").status == "ACTIVE"
    assert EmploymentAssignment.objects.count() == 1
