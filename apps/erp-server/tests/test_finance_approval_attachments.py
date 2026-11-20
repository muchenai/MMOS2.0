import httpx
import pytest

from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
from modules.integration.feishu.finance_approval_attachments import (
    attachment_reference,
    download_attachment_bytes,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://files.feishu.cn/a",
        "https://127.0.0.1/a",
        "https://files.feishu.cn.evil.com/a",
        "https://evil.com/a",
        "https://user:password@files.feishu.cn/a",
        "https://files.feishu.cn:444/a",
    ],
)
def test_untrusted_attachment_url_fails_before_network(url):
    def fail(request):
        pytest.fail("untrusted URL reached network")

    with pytest.raises(FinanceApprovalSourceError):
        download_attachment_bytes(url, transport=httpx.MockTransport(fail))


def test_signed_url_is_redacted_and_token_refresh_keeps_locator():
    first = attachment_reference("https://files.feishu.cn/document/a?signature=secret")
    assert first.startswith("urlsha256-") and "secret" not in first
    assert first == attachment_reference("https://files.feishu.cn/document/a?signature=new")
    assert first != attachment_reference("https://files.feishu.cn/document/b?signature=new")


def test_cdn_host_refresh_keeps_attachment_locator():
    path = "/lark-approval-attachment/attachment/20261118/file.xlsx"
    assert attachment_reference(f"https://lf3-approval-sign.feishucdn.com{path}?sig=old") == (
        attachment_reference(f"https://lf6-approval-sign.feishucdn.com{path}?sig=new")
    )


def test_bounded_download_does_not_send_bot_credentials():
    def respond(request):
        assert "authorization" not in request.headers
        return httpx.Response(200, content=b"test-file")

    assert (
        download_attachment_bytes(
            "https://files.feishu.cn/a?signature=secret", transport=httpx.MockTransport(respond)
        )
        == b"test-file"
    )


@pytest.mark.parametrize("status", [302, 401, 403, 404, 410, 500])
def test_failure_never_returns_redirect_or_error_body(status):
    with pytest.raises(FinanceApprovalSourceError):
        download_attachment_bytes(
            "https://files.feishu.cn/a",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    status, headers={"Location": "http://127.0.0.1/"}, content=b"private error"
                )
            ),
        )


def test_oversized_download_fails(monkeypatch):
    monkeypatch.setattr(
        "modules.integration.feishu.finance_approval_attachments.MAX_ATTACHMENT_BYTES", 3
    )
    with pytest.raises(FinanceApprovalSourceError, match="too_large"):
        download_attachment_bytes(
            "https://files.feishu.cn/a",
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"1234")),
        )


@pytest.mark.parametrize("value", [None, 42, {}, []])
def test_malformed_attachment_reference_fails_closed(value):
    with pytest.raises(FinanceApprovalSourceError):
        attachment_reference(value)
