"""Test the outing read projection and the isolated local submission boundary."""

import json
from datetime import datetime
from uuid import uuid4

import httpx
import pytest

from modules.hr.models import PersonnelChange
from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.feishu.approval_client import FeishuApprovalClient
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.feishu.outing import OUTING_CODE, OUTING_TYPE, draft_outing_form
from modules.integration.models import (
    ApprovalDisplayMetadata,
    ApprovalExecutionJob,
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
)
from modules.integration.use_cases import outing_approval
from test_hr_display import allow, event, roster  # noqa: F401 -- fixture
from test_sync_queries import sync_roster  # noqa: F401 -- fixture dependency

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/outing-approvals"
DRAFT = {
    "outing_type": "BUSINESS_OUTING",
    "unit": "HOUR",
    "start_at": "2026-11-19T01:00:00Z",
    "end_at": "2026-11-19T02:30:00Z",
    "reason": "测试外出事由",
}


@pytest.fixture
def outing_roster(request):
    return request.getfixturevalue("roster")


@pytest.fixture
def official(outing_roster, settings):
    r = outing_roster
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "cli_outing_hr"
    settings.FEISHU_HR_APP_SECRET = "isolated-test"
    config = FeishuSyncConfig.objects.create(
        app_id=settings.FEISHU_HR_APP_ID,
        company=r.company,
        tenant=r.tenant,
        authority_mode="ERP",
        read_enabled=True,
        approval_enabled=True,
    )
    return r, config


def _mapping(r, config, person, open_id):
    return FeishuPersonMapping.objects.create(
        app_id=config.app_id,
        tenant=config.tenant,
        person=person,
        open_id=open_id,
        employee_no_snapshot=person.employee_no,
    )


def _event(r, config, instance, *, code=OUTING_CODE, version=100):
    return event(
        r,
        config=config,
        app_id=config.app_id,
        approval_code=code,
        instance=instance,
        version=version,
    )


def _adapter(
    config, instance, *, initiator="ou_visible", status="PENDING", form=None, http_status=200
):
    if form is None:
        fields, _ = draft_outing_form(
            {
                **DRAFT,
                "start_at": datetime.fromisoformat(DRAFT["start_at"]),
                "end_at": datetime.fromisoformat(DRAFT["end_at"]),
            }
        )
        fields[0]["value"].extend(
            [
                {"id": "widgetOutGroupUnit", "type": "radioV2", "value": "HOUR"},
                {"id": "widgetOutGroupInterval", "type": "radioV2", "value": "1.5"},
                {
                    "id": "widgetOutGroupImage",
                    "type": "image",
                    "value": ["do-not-expose-file-code"],
                },
                {"id": "otherPrivateWidget", "type": "input", "value": "do-not-expose-unknown"},
            ]
        )
        form = json.dumps(fields)

    def respond(request):
        if request.method == "POST":
            assert request.url.path.endswith("/tenant_access_token/internal")
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        assert request.url.path.endswith("/" + instance)
        return httpx.Response(
            http_status,
            json={
                "code": 0,
                "data": {
                    "approval_code": OUTING_CODE,
                    "instance_code": instance,
                    "open_id": initiator,
                    "status": status,
                    "reverted": False,
                    "serial_number": "TEST001",
                    "form": form,
                },
            },
        )

    return FeishuApprovalClient(httpx.MockTransport(respond), app_id=config.app_id)


def test_reads_deduplicates_and_limits_the_new_definition_to_authorized_people(official):
    r, config = official
    allow(r, approval_scope="department", people_scope="department")
    _mapping(r, config, r.person, "ou_visible")
    _mapping(r, config, r.outsider, "ou_other")
    one = _event(r, config, "visible")
    assert services.enrich_approval_display(one.pk, client=_adapter(config, "visible"))
    hidden = _event(r, config, "hidden")
    hidden_id = services.enrich_approval_display(
        hidden.pk, client=_adapter(config, "hidden", initiator="ou_other")
    )
    assert r.client.get(f"{BASE}/{hidden_id}").status_code == 404
    recent = _event(r, config, "visible", version=200)
    assert services.enrich_approval_display(one.pk, client=_adapter(config, "visible")) is None
    result_id = services.enrich_approval_display(
        recent.pk, client=_adapter(config, "visible", status="APPROVED")
    )
    assert (
        services.enrich_approval_display(recent.pk, client=_adapter(config, "visible")) == result_id
    )
    remote = _event(r, config, "remote", code="DB1DF768-960A-4931-8AD7-9B33C330B5CC")
    wrong = _event(r, r.config, "wrong-app")
    assert services.enrich_approval_display(remote.pk, client=_adapter(config, "remote")) is None
    assert services.enrich_approval_display(wrong.pk, client=_adapter(config, "wrong-app")) is None
    response = r.client.get(BASE)
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1 and data["items"][0]["id"] == result_id
    assert data["items"][0]["source"] == "FEISHU"
    # A repeated read preserves one projection and its latest verified detail.
    assert (
        ApprovalDisplayMetadata.objects.filter(config=config, instance_code="visible").count() == 1
    )
    services.enrich_approval_display(
        recent.pk, client=_adapter(config, "visible", status="APPROVED")
    )
    detail = r.client.get(f"{BASE}/{result_id}")
    assert detail.json()["feishu_status"] == "APPROVED"
    assert detail.json()["form"]["duration_hours"] == "1.5"
    assert detail.json()["form"]["image_count"] == 1
    assert b"do-not-expose" not in detail.content
    assert not PersonnelChange.objects.exists() and not ApprovalExecutionJob.objects.exists()
    assert OUTING_CODE not in {mapping.approval_code for mapping in MAPPINGS.values()}
    config.read_enabled = False
    config.save(update_fields=["read_enabled"])
    assert r.client.get(BASE).json()["feishu_configured"] is False
    assert r.client.get(f"{BASE}/{result_id}").status_code == 404


def test_pending_and_failed_read_never_appear_as_approval_success(official, monkeypatch):
    from granular_helpers import grant_operation
    from modules.integration.tasks import enrich_approval_display_task

    r, config = official
    allow(r)
    source = _event(r, config, "failure")
    assert r.client.get(BASE).json()["feishu_pending_reads"] is True
    # Malformed required form opts out of presenting any external status.
    services.enrich_approval_display(source.pk, client=_adapter(config, "failure", form="[]"))
    failed = r.client.get(BASE).json()["items"][0]
    assert (failed["status"], failed["feishu_status"]) == ("FAILED", None)
    assert r.client.post(f"{BASE}/{failed['id']}/retry-read").status_code == 403
    grant_operation(r.person, "integration.configure_hr_approvals")
    monkeypatch.setattr(enrich_approval_display_task, "delay", lambda _id: None)
    from django.db import transaction

    monkeypatch.setattr(transaction, "on_commit", lambda fn, **_: fn())
    assert r.client.post(f"{BASE}/{failed['id']}/retry-read").json() == {"accepted": True}
    assert r.client.get(f"{BASE}/{failed['id']}").json()["status"] == "NOT_READ"


@pytest.fixture
def local(outing_roster, settings):
    r = outing_roster
    settings.DEBUG = True
    settings.FEISHU_OUTING_LOCAL_ENABLED = True
    FeishuIdentity.objects.filter(user=r.actor).update(open_id="ou_test_login")
    sandbox = FeishuTenant.objects.create(tenant_key=outing_approval.LOCAL_APP, name="测试")
    config = FeishuSyncConfig.objects.create(
        app_id=outing_approval.LOCAL_APP, company=r.company, tenant=sandbox, read_enabled=True
    )
    return r, config


def test_local_preview_and_retry_use_bound_applicant_and_durable_key(local, monkeypatch):
    r, config = local
    allow(r, approval_scope="department", people_scope="department")
    assert r.client.get(BASE).json()["local_status"] == "IDENTITY_REQUIRED"
    payload = {**DRAFT, "request_id": str(uuid4())}
    path = f"{BASE}/local-submissions"
    assert r.client.post(path, payload, content_type="application/json").status_code == 409
    _mapping(r, config, r.person, "ou_local_visible")
    assert r.client.get(BASE).json()["local_status"] == "READY"

    def post(url, data):
        return r.client.post(url, data, content_type="application/json")

    preview = post(f"{BASE}/preview", DRAFT)
    assert preview.status_code == 200
    assert preview.json()["applicant"] == r.person.name
    assert preview.json()["duration_hours"] == "1.5"
    between = post(
        f"{BASE}/preview",
        {
            **DRAFT,
            "start_at": "2026-11-19T09:05:00+08:00",
            "end_at": "2026-11-19T10:31:00+08:00",
        },
    )
    assert between.json()["duration_hours"] == "2"
    assert post(path, {**payload, "start_at": "2026-11-19T09:01:00"}).status_code == 422
    assert post(f"{BASE}/preview", {**DRAFT, "unit": "DAY"}).status_code == 422
    assert post(f"{BASE}/preview", {**DRAFT, "end_at": DRAFT["start_at"]}).status_code == 422
    assert post(path, {**payload, "open_id": "ou_other"}).status_code == 422
    real_adapter = outing_approval._accept_local
    calls = []

    def flaky(config, request):
        calls.append(request)
        if len(calls) == 1:
            raise outing_approval.LocalOutingUnavailable
        real_adapter(config, request)

    monkeypatch.setattr(outing_approval, "_accept_local", flaky)
    failed = post(path, payload).json()
    assert failed["status"] == "LOCAL_FAILED" and failed["retryable"]
    ready = post(path, payload).json()
    assert ready["status"] == "LOCAL_RECORDED" and ready["id"] == failed["id"]
    assert post(path, payload).json() == ready and len(calls) == 2
    assert calls[0] == calls[1] and calls[0]["open_id"] == "ou_local_visible"
    subcontrols = calls[0]["form"][0]["value"]
    assert subcontrols[0]["value"] == OUTING_TYPE
    assert {widget["id"] for widget in subcontrols} == {
        "widgetOutGroupType",
        "widgetOutGroupStartTime",
        "widgetOutGroupEndTime",
        "widgetOutGroupReason",
    }
    assert post(path, {**payload, "reason": "不同事由"}).status_code == 409
    row = r.client.get(f"{BASE}/{ready['id']}").json()
    assert row["source"] == "LOCAL_TEST" and row["feishu_status"] is None
    assert row["form"]["reason"] == DRAFT["reason"]
    assert r.client.get(BASE).json()["count"] == 1


def test_without_grants_cannot_list_read_or_submit(outing_roster, client):
    assert client.get(BASE).status_code == 401
    assert outing_roster.client.get(BASE).status_code == 403
    assert outing_roster.client.get(f"{BASE}/1").status_code == 403
    assert (
        outing_roster.client.post(
            f"{BASE}/preview", DRAFT, content_type="application/json"
        ).status_code
        == 403
    )


def test_outing_page_supports_read_only_search_and_status_filters(official, settings):
    r, config = official
    settings.FEISHU_ALLOWED_TENANT_KEYS = [r.tenant.tenant_key]
    allow(r)
    mapping = _mapping(r, config, r.person, "ou_visible")
    e1 = event(
        r,
        instance="out-1",
        config=config,
        app_id=config.app_id,
        approval_code=OUTING_CODE,
        transport="API_POLL",
    )
    e2 = event(
        r,
        instance="out-2",
        config=config,
        app_id=config.app_id,
        approval_code=OUTING_CODE,
        transport="API_POLL",
    )
    ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="out-1",
        approval_code=OUTING_CODE,
        source_event=e1,
        source_event_version=e1.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        serial_number="OUT-20261207-01",
        outing_fields={
            "start_at": "2026-12-07T09:00:00+08:00",
            "end_at": "2026-12-07T11:00:00+08:00",
            "duration_hours": "2",
            "reason": "客户拜访",
            "image_count": 0,
            "feishu_status": "APPROVED",
        },
    )
    ApprovalDisplayMetadata.objects.create(
        config=config,
        config_version=config.version,
        instance_code="out-2",
        approval_code=OUTING_CODE,
        source_event=e2,
        source_event_version=e2.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="FAILED",
        serial_number="OUT-20261207-02",
    )

    by_search = r.client.get(BASE, {"q": "OUT-20261207-01"}).json()
    assert [row["serial_number"] for row in by_search["items"]] == ["OUT-20261207-01"]

    by_feishu = r.client.get(BASE, {"feishu_status": "APPROVED"}).json()
    assert [row["serial_number"] for row in by_feishu["items"]] == ["OUT-20261207-01"]

    by_read = r.client.get(BASE, {"status": "FAILED"}).json()
    assert [row["status"] for row in by_read["items"]] == ["FAILED"]
    assert by_read["items"][0]["serial_number"] is None
    assert r.client.get(BASE, {"q": "OUT-20261207-02"}).json()["items"] == []

    by_date_hit = r.client.get(
        BASE, {"occurred_from": "2026-12-07", "occurred_to": "2026-12-07"}
    ).json()
    assert [row["serial_number"] for row in by_date_hit["items"]] == ["OUT-20261207-01"]
    by_date_miss = r.client.get(
        BASE, {"occurred_from": "2026-12-08", "occurred_to": "2026-12-08"}
    ).json()
    assert by_date_miss["items"] == []
    assert (
        r.client.get(BASE, {"occurred_from": "2026-12-09", "occurred_to": "2026-12-08"}).status_code
        == 422
    )
