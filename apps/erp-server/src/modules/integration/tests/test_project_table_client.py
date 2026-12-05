import json
import logging

import httpx
import pytest

from modules.integration.dto.project_tables import ProjectTableSourceError
from modules.integration.feishu import table_client
from modules.integration.feishu.table_client import FeishuTableClient, _endpoint_label


@pytest.fixture(autouse=True)
def explicit_apps(settings):
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "login-app", "login-secret"
    settings.FEISHU_HR_APP_ID, settings.FEISHU_HR_APP_SECRET = "hr-app", "hr-secret"
    settings.FEISHU_PROJECT_APP_ID, settings.FEISHU_PROJECT_APP_SECRET = (
        "project-app",
        "project-secret",
    )


def _capture_table_warnings(caplog, fn):
    logger = logging.getLogger("modules.integration.feishu.table_client")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.WARNING, logger=logger.name):
            fn()
    finally:
        logger.removeHandler(caplog.handler)
    return [
        json.loads(record.getMessage()) for record in caplog.records if record.name == logger.name
    ]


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
    stage, status, body, expected, monkeypatch
):
    monkeypatch.setattr(table_client, "TRANSIENT_RETRY_DELAY_SECONDS", 0)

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


@pytest.mark.parametrize(
    "configured,expected",
    [
        (None, 30.0),
        (45, 45.0),
        ("60", 60.0),
        (1, 5.0),
        (999, 120.0),
        (True, 30.0),
        ("invalid", 30.0),
        (float("nan"), 30.0),
    ],
)
def test_table_client_read_timeout_setting_and_clamping(settings, configured, expected):
    if configured is None:
        if hasattr(settings, "FEISHU_TABLE_READ_TIMEOUT_SECONDS"):
            delattr(settings, "FEISHU_TABLE_READ_TIMEOUT_SECONDS")
    else:
        settings.FEISHU_TABLE_READ_TIMEOUT_SECONDS = configured

    timeout = FeishuTableClient()._timeout()
    assert timeout.connect == 10.0
    assert timeout.read == expected
    assert timeout.write == 10.0
    assert timeout.pool == 10.0
    assert FeishuTableClient._token_timeout().read == 10.0


def test_table_client_context_manager_reuses_and_closes_http_client(monkeypatch):
    built = []
    original_client = httpx.Client

    def spy_client(*args, **kwargs):
        instance = original_client(*args, **kwargs)
        built.append(instance)
        return instance

    monkeypatch.setattr(table_client.httpx, "Client", spy_client)

    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "token", "expire": 7200}
            )
        return httpx.Response(200, json={"code": 0, "data": {"items": []}})

    with FeishuTableClient(httpx.MockTransport(transport)) as client:
        client.get("bitable/v1/apps/doc1/tables")
        client.get("bitable/v1/apps/doc1/tables/tbl1/records")
        assert len(built) == 1
        assert not built[0].is_closed

    assert built[0].is_closed


def test_table_client_without_context_manager_closes_ephemeral_client(monkeypatch):
    built = []
    original_client = httpx.Client

    def spy_client(*args, **kwargs):
        instance = original_client(*args, **kwargs)
        built.append(instance)
        return instance

    monkeypatch.setattr(table_client.httpx, "Client", spy_client)

    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "token", "expire": 7200}
            )
        return httpx.Response(200, json={"code": 0, "data": {"items": []}})

    FeishuTableClient(httpx.MockTransport(transport)).get("bitable/v1/apps/doc1/tables")
    assert len(built) == 1
    assert built[0].is_closed


@pytest.mark.parametrize(
    "failure",
    [
        httpx.RemoteProtocolError("sensitive-connection-reset"),
        httpx.ConnectError("sensitive-connect-error"),
        httpx.ReadError("sensitive-read-error"),
        httpx.Response(502, json={"msg": "sensitive-gateway"}),
        httpx.Response(503, json={"msg": "sensitive-unavailable"}),
        httpx.Response(504, json={"msg": "sensitive-timeout"}),
    ],
)
def test_table_client_get_retries_once_on_fast_transient_failure_and_recovers(
    failure, monkeypatch, caplog
):
    monkeypatch.setattr(table_client, "TRANSIENT_RETRY_DELAY_SECONDS", 0)
    built = []
    original_client = httpx.Client

    def spy_client(*args, **kwargs):
        instance = original_client(*args, **kwargs)
        built.append(instance)
        return instance

    monkeypatch.setattr(table_client.httpx, "Client", spy_client)

    token_calls = 0
    read_calls = 0

    def transport(request):
        nonlocal token_calls, read_calls
        if request.url.path.endswith("/internal"):
            token_calls += 1
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "secret-tok", "expire": 7200}
            )
        read_calls += 1
        if read_calls == 1:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return httpx.Response(200, json={"code": 0, "data": {"items": [{"record_id": "rec1"}]}})

    result = {}

    def run():
        with FeishuTableClient(httpx.MockTransport(transport)) as client:
            result["data"] = client.get("bitable/v1/apps/docSecret/tables/tblSecret/records")

    logs = _capture_table_warnings(caplog, run)
    assert result["data"] == {"items": [{"record_id": "rec1"}]}
    assert token_calls == 1
    assert read_calls == 2
    assert len(built) == 2
    assert built[0].is_closed and built[1].is_closed
    assert len(logs) == 1
    assert logs[0]["event"] == "feishu_table_request_failed"
    assert logs[0]["endpoint"] == "bitable_records"
    assert logs[0]["attempt"] == 1
    assert logs[0]["will_retry"] is True
    assert "sensitive" not in caplog.text
    assert "docSecret" not in caplog.text
    assert "tblSecret" not in caplog.text
    assert "secret-tok" not in caplog.text


@pytest.mark.parametrize(
    "exc_cls",
    [httpx.ReadTimeout, httpx.ConnectTimeout],
)
def test_table_client_does_not_retry_timeout_in_client_and_logs_safely(exc_cls, caplog):
    read_calls = 0

    def transport(request):
        nonlocal read_calls
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "secret-tok", "expire": 7200}
            )
        read_calls += 1
        raise exc_cls("sensitive-url-or-token")

    def run():
        with pytest.raises(ProjectTableSourceError, match="^feishu_unavailable$"):
            FeishuTableClient(httpx.MockTransport(transport)).get(
                "bitable/v1/apps/docSecret/tables/tblSecret/records"
            )

    logs = _capture_table_warnings(caplog, run)
    assert read_calls == 1
    assert len(logs) == 1
    assert logs[0]["event"] == "feishu_table_request_failed"
    assert logs[0]["endpoint"] == "bitable_records"
    assert logs[0]["method"] == "GET"
    assert logs[0]["error_code"] == "feishu_unavailable"
    assert logs[0]["reason"] == "http_error"
    assert logs[0]["exception_type"] == exc_cls.__name__
    assert logs[0]["attempt"] == 1
    assert logs[0]["will_retry"] is False
    assert logs[0]["duration_ms"] >= 0
    for forbidden in ("sensitive", "docSecret", "tblSecret", "secret-tok", "project-secret"):
        assert forbidden not in caplog.text


def test_table_client_persistent_503_stops_after_one_retry_and_post_does_not_retry(
    monkeypatch, caplog
):
    monkeypatch.setattr(table_client, "TRANSIENT_RETRY_DELAY_SECONDS", 0)
    get_calls = 0

    def get_transport(request):
        nonlocal get_calls
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "secret-tok", "expire": 7200}
            )
        get_calls += 1
        return httpx.Response(503, json={"msg": "sensitive"})

    def run_get():
        with pytest.raises(ProjectTableSourceError, match="^feishu_unavailable$"):
            FeishuTableClient(httpx.MockTransport(get_transport)).get(
                "bitable/v1/apps/docSecret/tables/tblSecret/records"
            )

    logs = _capture_table_warnings(caplog, run_get)
    assert get_calls == 2
    assert [(row["attempt"], row["will_retry"], row["status_code"]) for row in logs] == [
        (1, True, 503),
        (2, False, 503),
    ]

    post_calls = 0

    def post_transport(request):
        nonlocal post_calls
        if request.url.path.endswith("/internal"):
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "secret-tok", "expire": 7200}
            )
        post_calls += 1
        return httpx.Response(503, json={"msg": "sensitive"})

    with pytest.raises(ProjectTableSourceError, match="^feishu_unavailable$"):
        FeishuTableClient(httpx.MockTransport(post_transport)).batch_get_records(
            "docSecret", "tblSecret", ["rec1"]
        )
    assert post_calls == 1


def test_table_client_api_error_log_records_code_without_leaking_upstream_message(caplog):
    def transport(request):
        if request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"code": 10003, "msg": "sensitive-app-secret-msg"})
        return httpx.Response(200, json={"code": 0, "data": {}})

    def run():
        with pytest.raises(ProjectTableSourceError, match="^feishu_credentials_invalid$"):
            FeishuTableClient(httpx.MockTransport(transport)).get(
                "sheets/v3/spreadsheets/docSecret/sheets/query"
            )

    logs = _capture_table_warnings(caplog, run)
    assert len(logs) == 1
    assert logs[0]["endpoint"] == "tenant_token"
    assert logs[0]["error_code"] == "feishu_credentials_invalid"
    assert logs[0]["reason"] == "api_code"
    assert logs[0]["feishu_code"] == 10003
    assert "sensitive" not in caplog.text
    assert "project-secret" not in caplog.text


@pytest.mark.parametrize(
    "url,expected",
    [
        (table_client.TENANT_TOKEN_URL, "tenant_token"),
        ("https://open.feishu.cn/open-apis/bitable/v1/apps/d1/tables", "bitable_tables"),
        ("https://open.feishu.cn/open-apis/bitable/v1/apps/d1/tables/t1/views", "bitable_views"),
        ("https://open.feishu.cn/open-apis/bitable/v1/apps/d1/tables/t1/fields", "bitable_fields"),
        (
            "https://open.feishu.cn/open-apis/bitable/v1/apps/d1/tables/t1/records?view_id=v1",
            "bitable_records",
        ),
        (
            "https://open.feishu.cn/open-apis/bitable/v1/apps/d1/tables/t1/records/batch_get",
            "bitable_records_batch_get",
        ),
        (
            "https://open.feishu.cn/open-apis/sheets/v3/spreadsheets/s1/sheets/query",
            "sheets_query",
        ),
        (
            "https://open.feishu.cn/open-apis/sheets/v2/spreadsheets/s1/values/sh1%21A1%3AZ10",
            "sheets_values",
        ),
        (
            "https://open.feishu.cn/open-apis/sheet_ai/v2/spreadsheets/s1/tools/invoke_read",
            "sheets_calculated_read",
        ),
        ("https://open.feishu.cn/open-apis/wiki/v2/spaces/get_node?token=w1", "wiki_get_node"),
        ("https://open.feishu.cn/open-apis/unknown/v1/secret-id", "other"),
    ],
)
def test_endpoint_label_allowlist(url, expected):
    assert _endpoint_label(url) == expected
