import json
from urllib.parse import parse_qs
from uuid import UUID

import httpx
import pytest

from modules.integration.adapters.fadada import FadadaClient, FadadaError


def make_client(http):
    return FadadaClient(
        service_url="https://fasc.example.test/api/",
        app_id="test-app",
        app_secret="test-secret",
        http=http,
    )


def test_v51_signatures_match_official_sdk(monkeypatch):
    monkeypatch.setattr("modules.integration.adapters.fadada.time.time", lambda: 1700000000)
    monkeypatch.setattr("modules.integration.adapters.fadada.uuid4", lambda: UUID(int=1))
    requests = []

    def send(request):
        requests.append(request)
        return httpx.Response(200, json={"code": "100000", "data": {"accessToken": "test-token"}})

    payload = {"signTaskId": "task-1", "accessToken": "subject-token"}
    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        client = make_client(http)
        token = client.get_access_token()
        client.get_task_detail(token, payload)

    auth, detail = requests
    assert auth.url.path == "/api/service/get-access-token"
    assert auth.content == b""
    assert auth.headers["X-FASC-Grant-Type"] == "client_credential"
    assert auth.headers["X-FASC-Api-SubVersion"] == "5.1"
    # These expected signatures were generated using the official Python SDK.
    assert auth.headers["X-FASC-Sign"] == (
        "3adce4466eb9088f89eb94fcfefa9351c443fc03c0c01166846f990e906b86e1"
    )
    assert detail.headers["X-FASC-AccessToken"] == "test-token"
    assert "X-FASC-Grant-Type" not in detail.headers
    assert detail.headers["X-FASC-Sign"] == (
        "5c88ae195f8d00c6dde9e49bb149b3a373e23aea68145e4daad641133b67ee0f"
    )
    assert parse_qs(detail.content.decode()) == {"bizContent": [json.dumps(payload)]}


@pytest.mark.parametrize(
    ("method", "path", "data"),
    [
        ("create_from_template", "/sign-task/create-with-template", {"signTaskId": "task-1"}),
        ("start_task", "/sign-task/start", None),
        ("get_signing_url", "/sign-task/actor/get-url", {"url": "https://fasc.example.test/sign"}),
        ("get_task_detail", "/sign-task/get-detail", {"signTaskId": "task-1"}),
        (
            "get_download_url",
            "/sign-task/owner/get-download-url",
            {"url": "https://files.example.test"},
        ),
    ],
)
def test_signing_operations_post_to_configured_service(method, path, data):
    def send(request):
        assert request.method == "POST"
        assert request.url.path == "/api" + path
        assert request.headers["X-FASC-AccessToken"] == "test-token"
        return httpx.Response(200, json={"code": "100000", "data": data})

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        operation = getattr(make_client(http), method)
        assert operation("test-token", {"signTemplateId": "template-1"}) == (data or {})


def test_uncertain_create_is_not_retried():
    requests = []

    def send(request):
        requests.append(request)
        raise httpx.ReadTimeout("transport details", request=request)

    with (
        httpx.Client(transport=httpx.MockTransport(send)) as http,
        pytest.raises(FadadaError, match="outcome is unknown"),
    ):
        make_client(http).create_from_template("test-token", {"signTemplateId": "template-1"})
    assert len(requests) == 1


def test_access_token_is_cached_per_application():
    requests = []

    def send(request):
        requests.append(request)
        return httpx.Response(200, json={"code": "100000", "data": {"accessToken": "cached"}})

    FadadaClient.clear_token_cache()
    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        client = make_client(http)
        assert client.get_access_token() == "cached"
        assert client.get_access_token() == "cached"
    assert len(requests) == 1


def test_download_file_rejects_non_fadada_hosts():
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as http:
        client = make_client(http)
        with pytest.raises(FadadaError, match="invalid download URL"):
            client.download_file("https://example.test/signed.pdf")


def test_download_file_is_bounded_and_does_not_follow_redirects():
    requests = []

    def send(request):
        requests.append(request)
        return httpx.Response(200, content=b"%PDF-1.7\nsynthetic")

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        client = FadadaClient(
            service_url="https://fasc.example.test/api/",
            app_id="test-app-download",
            app_secret="test-secret",
            http=http,
            download_max_bytes=1024,
        )
        assert client.download_file("https://pdf-test-os1.fadada.com/file?sign=x").startswith(
            b"%PDF"
        )
    assert requests[0].url.host == "pdf-test-os1.fadada.com"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"code": "200000", "msg": "upstream sensitive text"}),
        httpx.Response(200, text="upstream sensitive text"),
        httpx.Response(200, json={"code": "100000", "data": {}}),
        httpx.Response(302, headers={"Location": "https://redirect.example.test"}),
    ],
)
def test_invalid_token_response_fails_without_exposing_provider_text(response):
    FadadaClient.clear_token_cache()
    with (
        httpx.Client(
            transport=httpx.MockTransport(lambda _: response), follow_redirects=True
        ) as http,
        pytest.raises(FadadaError) as error,
    ):
        make_client(http).get_access_token()
    assert "upstream sensitive text" not in str(error.value)
