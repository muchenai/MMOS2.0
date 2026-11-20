"""Synthetic Feishu HTTP isolates creation, timeout reconciliation, and status updates."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from django.utils import timezone

from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.feishu.outing_pilot import FeishuOutingPilotClient, definition_fingerprint
from modules.integration.models import FeishuOutingTestRequest
from modules.integration.use_cases import outing_pilot
from test_hr_display import allow, roster  # noqa: F401 -- fixture dependency
from test_outing_approval import DRAFT, _mapping, official, outing_roster  # noqa: F401 -- fixture
from test_sync_queries import sync_roster  # noqa: F401 -- fixture dependency

pytestmark = pytest.mark.django_db
URL = "/api/v1/integrations/feishu/outing-approvals/test-requests"
CODE = "9B63AA18-2A53-421C-9049-DBAA0AC8032A"
A = "ou_test_outing_applicant"
B = "ou_test_outing_approver"
NODE = "test-node"
INSTANCE = "test-instance"
OPTION = "test-business-01"


def _definition():
    shapes = {
        "Type": "radioV2",
        "Unit": "radioV2",
        "StartTime": "date",
        "EndTime": "date",
        "Interval": "radioV2",
        "Reason": "textarea",
        "Image": "image",
    }
    widgets = [
        dict(id="widgetOutGroup" + key, type=kind, required=key != "Image")
        for key, kind in shapes.items()
    ]
    widgets[0]["option"] = [{"value": OPTION, "text": "因公外出"}]
    return {
        "approval_name": "【测试】外出审批",
        "status": "ACTIVE",
        "is_external": False,
        "viewers": [{"type": "USER", "id": A}],
        "node_list": [
            {
                "node_id": NODE,
                "node_type": "AND",
                "need_approver": True,
                "approver_chosen_multi": False,
                "approver_chosen_range": [
                    {"approver_range_type": 2, "approver_range_ids": [B]},
                ],
            }
        ],
        "form": json.dumps(
            [
                {
                    "id": "widgetOutGroup",
                    "type": "outGroup",
                    "value": widgets,
                    "option": {"unitMap": {OPTION: "HOUR"}},
                }
            ]
        ),
    }


@pytest.fixture
def pilot(request, settings):
    r, config = request.getfixturevalue("official")
    allow(r, approval_scope="department", people_scope="department")
    FeishuIdentity.objects.filter(user=r.actor).update(open_id="ou_pilot_login")
    _mapping(r, config, r.person, A)
    _mapping(r, config, r.outsider, B)
    definition = _definition()
    settings.FEISHU_OUTING_TEST = {
        "enabled": True,
        "approval_code": CODE,
        "applicant_person_id": r.person.pk,
        "approver_person_id": r.outsider.pk,
        "approver_node_id": NODE,
        "definition_sha256": definition_fingerprint(definition),
    }
    return r, config, definition


def send(r, path, data=None):
    return r.client.post(path, data or {}, content_type="application/json")


@pytest.mark.parametrize("decision", ["APPROVED", "REJECTED"])
def test_real_transport_checks_uuid_after_timeout_and_preserves_verified_status(
    pilot, monkeypatch, decision
):
    r, config, definition = pilot
    monkeypatch.setattr(outing_pilot, "_queue", lambda _pk: None)
    received = SimpleNamespace(dto=None, status="PENDING", paths=[])

    def transport(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if request.method == "GET" and "/approvals/" in request.url.path:
            assert request.url.path.endswith("/" + CODE)
            return httpx.Response(200, json={"code": 0, "data": definition})
        if request.method == "GET":
            received.paths.append(("lookup", request.url.path.rsplit("/", 1)[-1]))
            if received.dto is None:
                return httpx.Response(400, json={"code": 1390003})
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "uuid": received.dto["uuid"],
                        "approval_code": CODE,
                        "instance_code": INSTANCE,
                        "open_id": A,
                        "status": received.status,
                        "reverted": False,
                        "serial_number": "TEST-010",
                        "task_list": [{"id": "b-task", "open_id": B}],
                    },
                },
            )
        received.dto = json.loads(request.content)
        received.paths.append(("send", received.dto["uuid"]))
        raise httpx.ReadTimeout("simulated response loss", request=request)

    adapter = FeishuOutingPilotClient(httpx.MockTransport(transport), app_id=config.app_id)
    assert r.client.get(URL).json()["enabled"]
    preview = send(r, URL + "/preview", DRAFT)
    assert preview.json()["reason"].startswith("【测试】")
    payload = {**DRAFT, "request_id": str(uuid4())}
    assert send(r, URL, {**payload, "open_id": B}).status_code == 422
    accepted = send(r, URL, payload).json()
    assert accepted["state"] == "QUEUED" and accepted["instance_code"] is None
    assert send(r, URL, payload).json() == accepted
    assert send(r, URL, {**payload, "reason": "改用另一事由"}).status_code == 409
    assert FeishuOutingTestRequest.objects.count() == 1
    pk = accepted["id"]
    services.advance_outing_test(pk, client=adapter)
    row = FeishuOutingTestRequest.objects.get(pk=pk)
    assert row.state == "UNKNOWN" and row.send_attempts == 1
    assert received.dto["approval_code"] == CODE and received.dto["open_id"] == A
    assert received.dto["node_approver_open_id_list"] == [{"key": NODE, "value": [B]}]
    assert json.loads(received.dto["form"])[0]["value"][0]["value"] == OPTION
    assert send(r, f"{URL}/{pk}/refresh").status_code == 200
    services.advance_outing_test(pk, client=adapter)
    assert received.paths == [
        ("lookup", str(row.request_uuid)),
        ("send", str(row.request_uuid)),
        ("lookup", str(row.request_uuid)),
    ]
    item = r.client.get(URL).json()["items"][0]
    assert (item["instance_code"], item["feishu_status"], item["approver_seen"]) == (
        INSTANCE,
        "PENDING",
        True,
    )
    received.status = decision
    assert send(r, f"{URL}/{pk}/refresh").status_code == 200
    services.advance_outing_test(pk, client=adapter)
    assert r.client.get(URL).json()["items"][0]["feishu_status"] == decision

    from test_hr_display import event

    late = event(
        r, config=config, app_id=config.app_id, instance=INSTANCE, approval_code=CODE, version=200
    )
    older = event(
        r, config=config, app_id=config.app_id, instance=INSTANCE, approval_code=CODE, version=100
    )
    outing_pilot.record_outing_test_event(late)
    outing_pilot.record_outing_test_event(late)
    outing_pilot.record_outing_test_event(older)
    row.refresh_from_db()
    assert row.latest_event_version == 200 and row.due_at <= timezone.now()
    received.status = "PENDING"
    services.advance_outing_test(pk, client=adapter)
    assert r.client.get(URL).json()["items"][0]["feishu_status"] == decision
    assert sum(action == "send" for action, _ in received.paths) == 1


def test_unverified_or_revoked_pilot_never_sends(pilot, settings, monkeypatch):
    r, config, definition = pilot
    monkeypatch.setattr(outing_pilot, "_queue", lambda _pk: None)
    forged = {**definition, "viewers": [{"type": "TENANT"}]}
    calls = []

    def transport(request):
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if "/approvals/" in request.url.path:
            return httpx.Response(200, json={"code": 0, "data": forged})
        if request.method == "GET":
            return httpx.Response(400, json={"code": 1390003})
        pytest.fail("an invalid test definition must never be submitted")

    payload = {**DRAFT, "request_id": str(uuid4())}
    row_id = send(r, URL, payload).json()["id"]
    adapter = FeishuOutingPilotClient(httpx.MockTransport(transport), app_id=config.app_id)
    services.advance_outing_test(row_id, client=adapter)
    result = r.client.get(URL).json()["items"][0]
    assert result["state"] == "BLOCKED" and not result["can_refresh"]
    assert result["last_error_code"] == "outing_test_definition_not_verified"

    calls.clear()
    row_id = send(r, URL, {**payload, "request_id": str(uuid4())}).json()["id"]
    settings.FEISHU_OUTING_TEST = {
        **settings.FEISHU_OUTING_TEST,
        "applicant_person_id": r.outsider.pk,
        "approver_person_id": r.person.pk,
    }
    assert send(r, URL, payload).status_code == 403
    assert r.client.get(URL).json() == {"enabled": False, "items": []}
    services.advance_outing_test(row_id, client=adapter)
    assert not calls
    assert FeishuOutingTestRequest.objects.get(pk=row_id).state == "BLOCKED"
