import json
from uuid import uuid4

import httpx
import pytest

from modules.integration.feishu.project_group_client import (
    FeishuProjectGroupClient,
    GroupClientError,
)


@pytest.fixture(autouse=True)
def explicit_apps(settings):
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "login-app", "login-secret"
    settings.FEISHU_HR_APP_ID, settings.FEISHU_HR_APP_SECRET = "hr-app", "hr-secret"
    settings.FEISHU_PROJECT_APP_ID, settings.FEISHU_PROJECT_APP_SECRET = (
        "project-app",
        "project-secret",
    )


@pytest.mark.parametrize("failure", ["connect", "timeout", "503", "429", "reject", "invalid"])
def test_member_status_distinguishes_transient_failures_without_retrying_http(failure):
    calls = []

    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        calls.append(request)
        if failure == "connect":
            raise httpx.ConnectError("synthetic transport failure", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if failure in {"503", "429"}:
            return httpx.Response(int(failure), text="synthetic unavailable response")
        if failure == "invalid":
            return httpx.Response(200, content=b"not json")
        return httpx.Response(403, json={"code": 99991672})

    with pytest.raises(GroupClientError) as error:
        FeishuProjectGroupClient(httpx.MockTransport(transport)).member_statuses(["ou_a"])
    assert error.value.code == "member_status_unavailable"
    assert error.value.uncertain is False
    assert error.value.retryable is (failure in {"connect", "timeout", "503", "429"})
    assert len(calls) == 1


@pytest.mark.parametrize("kind", ["complete", "missing", "duplicate", "unknown", "missing_status"])
def test_member_status_batch_requires_complete_typed_response(kind):
    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        assert request.method == "GET"
        assert request.url.path == "/open-apis/contact/v3/users/batch"
        assert request.url.params.get_list("user_ids") == ["ou_a", "ou_b"]
        items = [
            {"open_id": "ou_a", "status": {"is_frozen": False, "is_resigned": False}},
            {"open_id": "ou_b", "status": {"is_frozen": True, "is_resigned": True}},
        ]
        if kind == "missing":
            items.pop()
        elif kind == "duplicate":
            items[1] = items[0]
        elif kind == "unknown":
            items[1]["open_id"] = "ou_other"
        elif kind == "missing_status":
            items[1]["status"] = {}
        return httpx.Response(200, json={"code": 0, "data": {"items": items}})

    client = FeishuProjectGroupClient(httpx.MockTransport(transport))
    if kind == "complete":
        assert client.member_statuses(["ou_a", "ou_b"])["ou_b"] == {
            "is_frozen": True,
            "is_resigned": True,
        }
    else:
        with pytest.raises(GroupClientError):
            client.member_statuses(["ou_a", "ou_b"])


def test_wire_protocol_uses_stable_uuid_bot_owner_complete_untruncated_name(settings):
    request_id, name = str(uuid4()), "完整客户" * 25 + " · 主项目 · CODE"
    calls = []

    def transport(request):
        calls.append(request)
        if request.url.path.endswith("/internal"):
            assert json.loads(request.content) == {
                "app_id": "project-app",
                "app_secret": "project-secret",
            }
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        assert request.method == "POST"
        assert str(request.url).startswith("https://open.feishu.cn/open-apis/im/v1/chats?")
        assert dict(request.url.params) == {"uuid": request_id, "user_id_type": "open_id"}
        assert json.loads(request.content) == {
            "name": name,
            "owner_id": "ou_a",
            "user_id_list": ["ou_b"],
            "chat_mode": "group",
            "chat_type": "private",
            "group_message_type": "chat",
        }
        return httpx.Response(200, json={"code": 0, "data": {"chat_id": "oc_created"}})

    client = FeishuProjectGroupClient(httpx.MockTransport(transport))
    assert (
        client.create(
            request_id=request_id, name=name, open_ids=["ou_a", "ou_b"], owner_open_id="ou_a"
        )
        == "oc_created"
    )
    assert len(calls) == 2


@pytest.mark.parametrize("missing", ["FEISHU_PROJECT_APP_ID", "FEISHU_PROJECT_APP_SECRET"])
def test_missing_project_credentials_never_fall_back_or_call_http(settings, missing):
    setattr(settings, missing, "")
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "tenant_access_token": "fallback-token",
                "data": {"chat_id": "oc_wrong"},
            },
        )

    client = FeishuProjectGroupClient(httpx.MockTransport(transport))
    with pytest.raises(GroupClientError) as error:
        client.create(
            request_id=str(uuid4()),
            name="customer · project",
            open_ids=["ou_a"],
            owner_open_id="ou_a",
        )
    assert error.value.code == "configuration_invalid"
    assert error.value.uncertain is False
    assert calls == []


@pytest.mark.parametrize(
    ("outcome", "uncertain"),
    [
        ("timeout", True),
        ("500", True),
        ("invalid", True),
        ("creating", True),
        ("reject", False),
        ("missing_id", True),
        ("large", True),
    ],
)
def test_create_failure_classification_never_retries(outcome, uncertain, settings):
    calls = []

    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        calls.append(request)
        if outcome == "timeout":
            raise httpx.ReadTimeout("secret upstream body")
        if outcome == "500":
            return httpx.Response(503, text="secret upstream body")
        if outcome == "invalid":
            return httpx.Response(200, json={"data": {}})
        if outcome == "large":
            return httpx.Response(200, content=b"x" * 1_048_577)
        return httpx.Response(
            200,
            json={
                "code": 232068 if outcome == "creating" else 232025 if outcome == "reject" else 0,
                "data": {},
            },
        )

    with pytest.raises(GroupClientError) as error:
        FeishuProjectGroupClient(httpx.MockTransport(transport)).create(
            request_id=str(uuid4()),
            name="customer · project · code",
            open_ids=["ou_a"],
            owner_open_id="ou_a",
        )
    assert error.value.uncertain is uncertain
    assert "secret" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize("fault", [None, "foreign", "missing", "extra", "bot", "repeat", "name"])
def test_verification_reads_all_pages_and_bot_and_rejects_incomplete_group(fault):
    pages = []

    def transport(request):
        path = request.url.path
        if path.endswith("/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        assert request.method == "GET"
        if path.endswith("/is_in_chat"):
            data = {"is_in_chat": fault != "bot"}
        elif path.endswith("/members"):
            assert request.url.params["member_id_type"] == "open_id"
            token = request.url.params.get("page_token", "")
            pages.append(token)
            member = "ou_a" if not token or fault == "missing" else "ou_b"
            data = {
                "items": [
                    {
                        "member_id": member,
                        "member_id_type": "open_id",
                        "tenant_key": "foreign" if fault == "foreign" else "tenant",
                    }
                ],
                "has_more": not token or fault == "repeat",
                "page_token": "page2",
            }
            if fault == "extra":
                data["items"].append(
                    {
                        "member_id": "ou_intruder",
                        "member_id_type": "open_id",
                        "tenant_key": "tenant",
                    }
                )
        else:
            data = {
                "name": "wrong" if fault == "name" else "name",
                "tenant_key": "tenant",
                "external": False,
                "chat_type": "private",
                "chat_mode": "group",
            }
        return httpx.Response(200, json={"code": 0, "data": data})

    client = FeishuProjectGroupClient(httpx.MockTransport(transport))
    if fault:
        with pytest.raises(GroupClientError):
            client.verify(
                chat_id="oc_known", name="name", open_ids=["ou_a", "ou_b"], tenant_key="tenant"
            )
    else:
        assert client.verify(
            chat_id="oc_known", name="name", open_ids=["ou_a", "ou_b"], tenant_key="tenant"
        ) == ["ou_a", "ou_b"]
        assert pages == ["", "page2"]
