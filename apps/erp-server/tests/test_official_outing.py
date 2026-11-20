"""Reuse the company definition without a pilot applicant, pilot code, or fixed approver."""

import json
from uuid import uuid4

import httpx
import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.iam.models import FeishuIdentity
from modules.integration import services
from modules.integration.feishu.outing import OUTING_CODE, OUTING_TYPE
from modules.integration.feishu.outing_pilot import FeishuOutingPilotClient
from modules.integration.models import FeishuOutingTestRequest
from modules.integration.use_cases import outing_pilot, outing_submission
from test_hr_display import allow, event, roster  # noqa: F401 -- fixture
from test_outing_approval import DRAFT, _mapping, official, outing_roster  # noqa: F401 -- fixture
from test_outing_pilot import _definition
from test_sync_queries import sync_roster  # noqa: F401 -- fixture

pytestmark = pytest.mark.django_db
URL = "/api/v1/integrations/feishu/outing-approvals/requests"
ACTOR = "ou_test_submitter"
APPROVER = "ou_test_from_template"
CHOICE = "choose-manager"


@pytest.fixture
def formal(request, settings, monkeypatch):
    r, config = request.getfixturevalue("official")
    settings.FEISHU_OUTING_TEST = {}
    settings.FEISHU_OUTING_SUBMIT_ENABLED = True
    allow(r, approval_scope="department", people_scope="department")
    FeishuIdentity.objects.filter(user=r.actor).update(open_id="ou_login_identity")
    _mapping(r, config, r.person, ACTOR)
    _mapping(r, config, r.outsider, APPROVER)
    monkeypatch.setattr(outing_pilot, "_queue", lambda _pk: None)
    return r, config


def post(client, route, data=None):
    return client.post(route, data or {}, content_type="application/json")


def test_official_submission_permission_is_independent_and_switch_is_required(formal, settings):
    r, _ = formal
    assert r.client.get(URL).json() == {"enabled": False, "items": []}
    assert post(r.client, URL + "/preview", DRAFT).status_code == 403
    grant_operation(r.person, outing_submission.OPERATION, "self")
    assert r.client.get(URL).json()["enabled"]
    settings.FEISHU_OUTING_SUBMIT_ENABLED = False
    assert post(r.client, URL + "/preview", DRAFT).status_code == 409


@pytest.mark.parametrize("needs_choice, decision", [(False, "APPROVED"), (True, "REJECTED")])
def test_existing_outing_template_controls_route_and_result(
    formal, monkeypatch, needs_choice, decision
):
    r, config = formal
    grant_operation(r.person, outing_submission.OPERATION, "self")
    assert r.client.get(URL).json()["enabled"]
    definition = _definition()
    definition.update(
        approval_name="外出申请",
        is_external=None,
        viewers=[{"type": "TENANT"}],
        node_list=[
            {"node_id": "automatic-manager", "need_approver": False},
            {
                "node_id": CHOICE,
                "need_approver": True,
                "approver_chosen_multi": False,
                "approver_chosen_range": [{"approver_range_type": 0}],
            },
        ],
    )
    form = json.loads(definition["form"])
    form[0]["option"]["unitMap"] = {OUTING_TYPE: "HOUR"}
    form[0]["value"][0]["option"] = [{"value": OUTING_TYPE, "text": "因公外出"}]
    definition["form"] = json.dumps(form)
    creates = []
    let = {"status": "PENDING", "changed": False}

    def transport(request):
        def ok(data):
            return httpx.Response(200, json={"code": 0, "data": data})

        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if "/approvals/" in request.url.path:
            assert request.url.path.endswith("/" + OUTING_CODE)
            return ok(definition)
        if request.url.path.endswith("/preview"):
            data = json.loads(request.content)
            assert data["user_id"] == ACTOR and data["approval_code"] == OUTING_CODE
            chosen = needs_choice != let["changed"]
            return ok(
                {
                    "preview_nodes": [
                        {
                            "node_id": CHOICE if chosen else "automatic-manager",
                            "is_approver_type_free": chosen,
                            "node_name": "主管",
                        }
                    ]
                }
            )
        if request.method == "GET":
            if not creates:
                return httpx.Response(400, json={"code": 1390003})
            assert request.url.path.endswith("/" + creates[0]["uuid"])
            return ok(
                {
                    "uuid": creates[0]["uuid"],
                    "approval_code": OUTING_CODE,
                    "instance_code": "official-outing",
                    "open_id": ACTOR,
                    "status": let["status"],
                    "reverted": False,
                    "serial_number": "OUTING-123",
                    "task_list": [{"open_id": APPROVER}, {"open_id": "ou_other_template_manager"}],
                }
            )
        creates.append(json.loads(request.content))
        raise httpx.ReadTimeout("synthetic create response lost", request=request)

    adapter = FeishuOutingPilotClient(httpx.MockTransport(transport), app_id=config.app_id)
    monkeypatch.setattr(outing_pilot, "FeishuOutingPilotClient", lambda **_: adapter)
    first = post(r.client, URL + "/preview", DRAFT)
    assert first.status_code == 200
    choices = {}
    if needs_choice:
        assert first.json()["nodes"] == [{"key": CHOICE, "name": "主管", "selected_name": None}]
        assert first.json()["preview_token"] is None
        bad = post(
            r.client, URL + "/preview", {**DRAFT, "approver_numbers": {CHOICE: "nonexistent"}}
        )
        assert bad.status_code == 422
        choices = {CHOICE: r.outsider.employee_no}
    else:
        assert first.json()["nodes"] == [] and first.json()["preview_token"]
    preview = post(r.client, URL + "/preview", {**DRAFT, "approver_numbers": choices})
    assert preview.status_code == 200
    token = preview.json()["preview_token"]
    assert token
    payload = {
        **DRAFT,
        "request_id": str(uuid4()),
        "approver_numbers": choices,
        "preview_token": token,
    }
    assert post(r.client, URL, {**payload, "reason": "事由变更"}).status_code == 409
    response = post(r.client, URL, payload)
    assert response.status_code == 200
    receipt = response.json()
    assert receipt["state"] == "QUEUED" and receipt["instance_code"] is None
    assert post(r.client, URL, payload).json() == receipt
    assert FeishuOutingTestRequest.objects.count() == 1
    blocked = post(r.client, URL, {**payload, "request_id": str(uuid4())}).json()
    let["changed"] = True
    services.advance_outing_test(blocked["id"], client=adapter)
    assert not creates and FeishuOutingTestRequest.objects.get(pk=blocked["id"]).state == "BLOCKED"
    let["changed"] = False
    services.advance_outing_test(receipt["id"], client=adapter)
    assert len(creates) == 1 and creates[0]["approval_code"] == OUTING_CODE
    assert creates[0]["open_id"] == ACTOR
    assert creates[0].get("node_approver_open_id_list") == (
        [{"key": CHOICE, "value": [APPROVER]}] if needs_choice else None
    )
    assert post(r.client, f"{URL}/{receipt['id']}/refresh").status_code == 200
    services.advance_outing_test(receipt["id"], client=adapter)
    assert len(creates) == 1
    row = FeishuOutingTestRequest.objects.get(pk=receipt["id"])
    assert row.upstream_serial_number == "OUTING-123"
    let["status"] = decision
    received = event(
        r,
        config=config,
        app_id=config.app_id,
        instance="official-outing",
        approval_code=OUTING_CODE,
        version=200,
    )
    outing_pilot.record_outing_test_event(received)
    row.refresh_from_db()
    assert row.due_at <= timezone.now()
    services.advance_outing_test(receipt["id"], client=adapter)
    row.refresh_from_db()
    assert row.upstream_status == decision
    assert str(row.request_uuid) == creates[0]["uuid"]
