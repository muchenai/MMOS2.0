import json
import logging

import httpx

from modules.integration.feishu.table_client import FeishuTableClient


def test_table_reader_reuses_token_only_within_instance(settings):
    settings.FEISHU_PROJECT_APP_ID = "app"
    settings.FEISHU_PROJECT_APP_SECRET = "secret"
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if "tenant_access_token" in request.url.path:
            return httpx.Response(
                200, json={"code": 0, "tenant_access_token": "token", "expire": 7200}
            )
        return httpx.Response(200, json={"code": 0, "data": {"items": []}})

    client = FeishuTableClient(httpx.MockTransport(handle))
    client.get("sheets/v3/test")
    client.get("sheets/v3/test")
    assert sum("tenant_access_token" in p for p in calls) == 1
    FeishuTableClient(httpx.MockTransport(handle)).get("sheets/v3/test")
    assert sum("tenant_access_token" in p for p in calls) == 2


def test_table_timing_excludes_credentials_and_document_content(settings, caplog):
    settings.FEISHU_PROJECT_APP_ID = "private-app"
    settings.FEISHU_PROJECT_APP_SECRET = "private-secret"
    settings.QUERY_OBSERVATION_ENABLED = True

    def handle(request):
        if "tenant_access_token" in request.url.path:
            return httpx.Response(
                200, json={"tenant_access_token": "private-token", "expire": 7200}
            )
        return httpx.Response(200, json={"data": {"name": "private-name"}})

    logger = logging.getLogger("erp_server.query_observation")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.INFO, logger=logger.name):
            FeishuTableClient(httpx.MockTransport(handle)).get("sheets/v3/private-document")
    finally:
        logger.removeHandler(caplog.handler)
    rows = [json.loads(r.message) for r in caplog.records if "feishu_table_timing" in r.message]
    assert {r["phase"] for r in rows} == {"tenant_token", "table_read"}
    assert all(r["duration_ms"] >= 0 for r in rows)
    assert "private-" not in caplog.text
