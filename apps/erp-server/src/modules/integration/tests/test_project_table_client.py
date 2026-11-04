import json

import httpx
import pytest

from modules.integration.dto.project_tables import ProjectTableSourceError
from modules.integration.feishu.table_client import FeishuTableClient


@pytest.fixture(autouse=True)
def explicit_apps(settings):
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "login-app", "login-secret"
    settings.FEISHU_HR_APP_ID, settings.FEISHU_HR_APP_SECRET = "hr-app", "hr-secret"
    settings.FEISHU_PROJECT_APP_ID, settings.FEISHU_PROJECT_APP_SECRET = (
        "project-app",
        "project-secret",
    )


@pytest.mark.parametrize("batch", [False, True])
def test_project_table_reads_use_only_project_credentials(batch):
    calls = []

    def transport(request):
        calls.append(request)
        if request.url.path.endswith("/internal"):
            assert json.loads(request.content) == {
                "app_id": "project-app",
                "app_secret": "project-secret",
            }
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "project-token"})
        assert request.headers["Authorization"] == "Bearer project-token"
        assert request.method == ("POST" if batch else "GET")
        if batch:
            assert json.loads(request.content) == {"record_ids": ["rec1"]}
        return httpx.Response(200, json={"code": 0, "data": {"items": [{"record_id": "rec1"}]}})

    client = FeishuTableClient(httpx.MockTransport(transport))
    result = (
        client.batch_get_records("base", "table", ["rec1"])
        if batch
        else client.get("sheets/v3/spreadsheets/doc/sheets/query")
    )
    assert result == {"items": [{"record_id": "rec1"}]}
    assert len(calls) == 2


@pytest.mark.parametrize("missing", ["FEISHU_PROJECT_APP_ID", "FEISHU_PROJECT_APP_SECRET"])
@pytest.mark.parametrize("batch", [False, True])
def test_project_table_missing_credentials_fail_closed_before_http(settings, missing, batch):
    setattr(settings, missing, "")
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(
            200, json={"code": 0, "tenant_access_token": "fallback-token", "data": {}}
        )

    client = FeishuTableClient(httpx.MockTransport(transport))
    with pytest.raises(ProjectTableSourceError, match="^feishu_app_not_configured$"):
        if batch:
            client.batch_get_records("base", "table", ["rec1"])
        else:
            client.get("sheets/v3/spreadsheets/doc/sheets/query")
    assert calls == []


@pytest.mark.parametrize(
    "stage,status,body,expected",
    [
        ("token", 200, {"code": 10003, "msg": "sensitive"}, "feishu_credentials_invalid"),
        ("token", 401, {}, "feishu_credentials_invalid"),
        ("read", 403, {}, "source_permission_denied"),
        ("read", 200, {"code": 99991672}, "source_permission_denied"),
        ("read", 429, {}, "feishu_rate_limited"),
        ("read", 200, {"code": 99991401}, "source_permission_denied"),
        ("read", 200, {"code": 99991400}, "feishu_rate_limited"),
        ("token", 429, {}, "feishu_rate_limited"),
        ("read", 503, {}, "feishu_unavailable"),
    ],
)
def test_table_errors_distinguish_configuration_authorization_and_transient(
    stage, status, body, expected
):
    def transport(request):
        if stage == "read" and request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        return httpx.Response(status, json=body)

    with pytest.raises(ProjectTableSourceError, match="^" + expected + "$"):
        FeishuTableClient(httpx.MockTransport(transport)).get(
            "sheets/v3/spreadsheets/doc/sheets/query"
        )


def test_table_network_timeout_is_retryable():
    def transport(request):
        raise httpx.ReadTimeout("sensitive-url-or-token")

    with pytest.raises(ProjectTableSourceError, match="^feishu_unavailable$"):
        FeishuTableClient(httpx.MockTransport(transport)).get(
            "sheets/v3/spreadsheets/doc/sheets/query"
        )
