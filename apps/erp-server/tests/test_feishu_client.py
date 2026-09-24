import json

import httpx
import pytest

from modules.integration.feishu.oauth_client import FeishuError, FeishuOAuthClient


@pytest.fixture
def upstream(settings):
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_CLIENT_SECRET = "unit-test-secret"
    settings.FEISHU_REDIRECT_URI = "https://erp.test/api/v1/iam/feishu/callback"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    return [
        {"code": 0, "access_token": "unit-test-token"},
        {"code": 0, "data": {"tenant_key": "tenant-test", "open_id": "open-test"}},
        {"code": 0, "tenant_access_token": "unit-test-tenant"},
        {
            "code": 0,
            "data": {
                "user": {
                    "open_id": "open-test",
                    "employee_no": "E001",
                    "user_id": "user-test",
                    "status": {
                        "is_activated": True,
                        "is_exited": False,
                        "is_resigned": False,
                        "is_frozen": False,
                    },
                }
            },
        },
    ]


def transport_for(bodies, requests):
    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=bodies[len(requests) - 1])

    return httpx.MockTransport(handler)


def test_exchange_uses_pkce_and_exact_identity_lookup(upstream):
    requests = []
    profile = FeishuOAuthClient(transport_for(upstream, requests)).fetch_profile(
        "code-test", "verifier-test"
    )
    assert profile.employee_no == "E001"
    assert profile.open_id == "open-test"
    payload = json.loads(requests[0].content)
    assert payload["code_verifier"] == "verifier-test"
    assert payload["redirect_uri"] == "https://erp.test/api/v1/iam/feishu/callback"
    assert requests[1].headers["Authorization"] == "Bearer unit-test-token"
    assert requests[3].url.params["user_id_type"] == "open_id"
    assert requests[3].headers["Authorization"] == "Bearer unit-test-tenant"


@pytest.mark.parametrize(
    "change,expected",
    [
        ("tenant", "tenant_denied"),
        ("employee", "identity_incomplete"),
        ("status_missing", "identity_incomplete"),
        ("open_id", "identity_conflict"),
        ("status", "account_inactive"),
        ("body", "feishu_rejected"),
    ],
)
def test_untrusted_upstream_data_fails_closed(upstream, change, expected):
    if change == "tenant":
        upstream[1]["data"]["tenant_key"] = "other-tenant"
    elif change == "employee":
        del upstream[3]["data"]["user"]["employee_no"]
    elif change == "status_missing":
        del upstream[3]["data"]["user"]["status"]
    elif change == "open_id":
        upstream[3]["data"]["user"]["open_id"] = "other-open"
    elif change == "status":
        upstream[3]["data"]["user"]["status"]["is_resigned"] = True
    else:
        upstream[0] = ["invalid"]
    requests = []
    with pytest.raises(FeishuError, match=expected):
        FeishuOAuthClient(transport_for(upstream, requests)).fetch_profile("code", "verifier")
    if change == "tenant":
        assert len(requests) == 2


def test_network_errors_do_not_expose_credentials(upstream):
    def handler(request):
        raise httpx.ConnectError("sensitive-upstream-content", request=request)

    with pytest.raises(FeishuError) as error:
        FeishuOAuthClient(httpx.MockTransport(handler)).fetch_profile(
            "secret-code", "secret-verifier"
        )
    assert str(error.value) == "feishu_unavailable"
