"""未经核验的审批和旧 JSON 导入不能成为第二条任职写入口。"""

import pytest
from ninja.errors import HttpError

from modules.approval.services import process_approval
from modules.approval.types import NormalizedApproval
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, PersonLifecycleHistory, PersonnelChange
from modules.integration.models import IntegrationSyncBatch
from modules.integration.services import confirm_directory_batch

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
_roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)


def counts():
    return tuple(
        model.objects.count()
        for model in (
            EmploymentAssignment,
            PersonnelChange,
            PersonLifecycleHistory,
            BusinessOperation,
        )
    )


@pytest.mark.parametrize("kind", ["POSITION_TRANSFER", "DEPARTMENT_TRANSFER"])
def test_unverified_approval_cannot_treat_external_number_as_local_id(roster, kind):
    r = roster
    assignments.change(r)
    # 构造外部数字碰巧等于有效本地 ID 的场景，而不是靠职位错配挡住危险入口。
    r.position.organization = r.second
    r.position.save(update_fields=["organization"])
    before = counts()
    approval = NormalizedApproval(
        instance_code="unverified-transfer",
        approval_type=kind,
        status="APPROVED",
        employee_no=r.person.employee_no,
        payload=dict(
            approval_type=kind,
            instance_code="unverified-transfer",
            employee_no=r.person.employee_no,
            organization_id=r.second.pk,
        ),
    )
    with pytest.raises(HttpError) as caught:
        process_approval(approval)
    assert caught.value.status_code == 503
    r.person.refresh_from_db()
    assert r.person.organization_id == r.first.pk
    assert counts() == before


def test_old_directory_confirmation_is_readonly_until_structured_import(roster, settings):
    r = roster
    settings.FEISHU_CLIENT_ID = "test-cli"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-a"]
    batch = IntegrationSyncBatch.objects.create(
        tenant_key="tenant-a",
        mode="INITIAL",
        status="PREVIEW",
        details={"scope": {"complete": True}, "departments": [], "items": []},
    )
    before = counts()
    with pytest.raises(HttpError) as caught:
        confirm_directory_batch(r.actor, batch.pk)
    assert caught.value.status_code == 503
    batch.refresh_from_db()
    assert batch.status == "PREVIEW"
    assert counts() == before
