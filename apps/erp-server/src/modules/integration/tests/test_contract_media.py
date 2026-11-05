import json
from types import SimpleNamespace

import httpx
import pytest

from modules.integration.feishu import contract_client as module


def client(monkeypatch, handler):
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="app", app_secret="secret")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))
    result = module.ContractClient(
        SimpleNamespace(
            app_id="app", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
        ),
        transport=httpx.MockTransport(handler),
    )
    result._token = "test"
    return result


def test_media_download_uses_native_context_and_returns_bounded_bytes(monkeypatch):
    def handler(request):
        assert request.url.path == "/open-apis/drive/v1/medias/file/download"
        assert json.loads(request.url.params["extra"]) == {
            "bitablePerm": {"tableId": "table", "attachments": {"field": {"record": ["file"]}}}
        }
        return httpx.Response(200, content=b"data")

    instance = client(monkeypatch, handler)
    assert hasattr(instance, "download_attachment"), "bounded media download missing"
    assert instance.download_attachment("file", "field", "record", max_bytes=8) == b"data"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302, headers={"Location": "https://evil.invalid"}),
        httpx.Response(200, content=b"123456789"),
    ],
)
def test_media_rejects_redirect_or_oversized_body(monkeypatch, response):
    instance = client(monkeypatch, lambda _: response)
    assert hasattr(instance, "download_attachment"), "bounded media download missing"
    with pytest.raises(module.ContractClientError):
        instance.download_attachment("file", "field", "record", max_bytes=8)
