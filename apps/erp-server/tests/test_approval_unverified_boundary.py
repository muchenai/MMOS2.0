"""所有旧 dict 入口均不能制造可信审批或写 HR，不能将发起人猜成受影响员工。"""

import pytest
from ninja.errors import HttpError

from modules.hr.models import Person, PersonnelChange, ProbationConversion
from modules.hr.services import apply_lifecycle_approval, apply_probation_approval
from modules.integration.models import IntegrationInboxEvent
from modules.integration.services import (
    apply_feishu_approval_instance,
    ingest_feishu_approval_event,
    mark_approval_event_processing,
    normalize_approval_instance,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("service", [apply_lifecycle_approval, apply_probation_approval])
def test_raw_hr_payload_cannot_apply_a_personnel_change(service):
    person = Person.objects.create(employee_no="BOUNDARY", name="合成人员", status="PROBATION")
    with pytest.raises(HttpError) as error:
        service(
            dict(
                approval_type="RESIGNATION",
                employee_no=person.employee_no,
                instance_code="unsafe",
                effective_date="2026-10-12",
                verified=True,
            )
        )
    assert error.value.status_code == 503
    person.refresh_from_db()
    assert person.status == "PROBATION"
    assert not PersonnelChange.objects.exists()
    assert not ProbationConversion.objects.exists()


@pytest.mark.parametrize(
    "service",
    [ingest_feishu_approval_event, normalize_approval_instance, apply_feishu_approval_instance],
)
def test_raw_integration_payload_cannot_mark_itself_verified(service):
    with pytest.raises(HttpError) as error:
        service(dict(event_id="unsafe", instance_code="unsafe", status="APPROVED", verified=True))
    assert error.value.status_code == 503
    assert not IntegrationInboxEvent.objects.exists()


def test_old_task_cannot_promote_unverified_inbox_event():
    event = IntegrationInboxEvent.objects.create(
        event_id="unsafe", status="RECEIVED", details={"verified": True}
    )
    with pytest.raises(HttpError) as error:
        mark_approval_event_processing(event.pk)
    assert error.value.status_code == 503
    event.refresh_from_db()
    assert event.status == "RECEIVED"


def test_configured_development_keys_cannot_open_incomplete_callback(client, settings):
    import time

    from test_approval_event_verifier import APP, KEY, TENANT, TOKEN, encrypted, envelope, headers

    settings.FEISHU_APPROVAL_APP_PROFILE = "legacy"
    settings.FEISHU_EVENT_ENCRYPT_KEY = KEY
    settings.FEISHU_EVENT_VERIFICATION_TOKEN = TOKEN
    settings.FEISHU_CLIENT_ID = APP
    settings.FEISHU_ALLOWED_TENANT_KEYS = [TENANT]
    # Sign with the current time so the request passes verification (300s skew) and
    # proves that keys alone, without an enabled ERP sync config, still cannot receive.
    now = int(time.time())
    value = envelope()
    value.update(ts=str(now))
    value["event"].update(operate_time=str(now * 1000))
    body = encrypted(value)
    response = client.post(
        "/api/v1/integrations/feishu/approval/events",
        data=body,
        content_type="application/json",
        headers=headers(body, timestamp=str(now)),
    )
    assert response.status_code == 503
    assert response.json() == {
        "code": "approval_callback_not_configured",
        "message": "审批接收配置尚未启用",
    }
    assert not IntegrationInboxEvent.objects.exists()
