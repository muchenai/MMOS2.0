import httpx
import pytest

from modules.integration.feishu.contact_client import (
    FeishuContactClient,
    detect_user_id_type,
)
from modules.integration.feishu.oauth_client import FeishuError


@pytest.fixture
def settings_app(settings):
    settings.FEISHU_CLIENT_ID = "cli-test"
    settings.FEISHU_CLIENT_SECRET = "unit-test-secret"
    return settings


def transport_for(bodies, requests):
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=bodies[len(requests) - 1])

    return httpx.MockTransport(handler)


def contact_body(*, user_id="u-1", open_id="ou_1", union_id="on_1", employee_no="E-001"):
    return {
        "code": 0,
        "data": {
            "user": {
                "user_id": user_id,
                "open_id": open_id,
                "union_id": union_id,
                "employee_no": employee_no,
            }
        },
    }


@pytest.mark.parametrize(
    ("user_id", "expected"),
    [("ou_abc", "open_id"), ("on_abc", "union_id"), ("u-abc", "user_id")],
)
def test_detect_user_id_type(user_id, expected):
    assert detect_user_id_type(user_id) == expected


def test_fetch_contact_uses_tenant_token_and_returns_identity_fields(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body()],
            requests,
        )
    )
    contact = client.fetch_contact("ou_1")
    assert contact == {
        "user_id": "u-1",
        "open_id": "ou_1",
        "union_id": "on_1",
        "employee_no": "E-001",
    }
    assert requests[0].url.path.endswith("/auth/v3/tenant_access_token/internal")
    assert requests[1].url.params["user_id_type"] == "open_id"
    assert requests[1].headers["Authorization"] == "Bearer t-test"


def test_fetch_contact_uses_union_id_type(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(union_id="on_2")],
            requests,
        )
    )
    client.fetch_contact("on_2")
    assert requests[1].url.params["user_id_type"] == "union_id"


def test_fetch_contact_uses_user_id_type(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(user_id="emp-9")],
            requests,
        )
    )
    client.fetch_contact("emp-9")
    assert requests[1].url.params["user_id_type"] == "user_id"


def test_identity_conflict_when_returned_id_does_not_match(settings_app):
    requests = []
    client = FeishuContactClient(
        transport_for(
            [{"code": 0, "tenant_access_token": "t-test"}, contact_body(open_id="ou_other")],
            requests,
        )
    )
    with pytest.raises(FeishuError, match="identity_conflict"):
        client.fetch_contact("ou_1")


def test_missing_employee_no_is_returned_empty(settings_app):
    body = contact_body()
    del body["data"]["user"]["employee_no"]
    client = FeishuContactClient(
        transport_for([{"code": 0, "tenant_access_token": "t-test"}, body], [])
    )
    assert client.fetch_contact("ou_1")["employee_no"] == ""


def test_network_errors_do_not_expose_credentials(settings_app):
    def handler(request):
        raise httpx.ConnectError("sensitive-upstream-content", request=request)

    with pytest.raises(FeishuError) as error:
        FeishuContactClient(httpx.MockTransport(handler)).fetch_contact("ou_1")
    assert str(error.value) == "feishu_unavailable"
