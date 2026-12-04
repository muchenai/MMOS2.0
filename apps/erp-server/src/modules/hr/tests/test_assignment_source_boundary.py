"""旧 JSON 导入不能成为第二条任职写入口。"""

import pytest
from ninja.errors import HttpError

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
