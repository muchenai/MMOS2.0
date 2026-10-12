import json

import httpx
import pytest

from modules.integration.feishu.approval_client import ApprovalReadError, FeishuApprovalClient

CODE = "852C591F-D3AB-44A3-B5ED-411136B5E9C7"


def detail(**override):
    return dict(
        instance_code="synthetic-instance",
        approval_code=CODE,
        status="APPROVED",
        reverted=False,
        open_id="ou_synthetic",
        user_id="separate-user-id",
        form=json.dumps(
            [dict(id="widget16510500562920001", type="date", value="2026-10-12T00:00:00+08:00")]
        ),
        **override,
    )


def adapter(settings, response, requests):
    settings.FEISHU_CLIENT_ID = "cli_synthetic"
    settings.FEISHU_CLIENT_SECRET = "synthetic-app-secret"

    def handle(request):
        requests.append(request)
        return (
            httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-access-token"})
            if len(requests) == 1
            else response
        )

    return FeishuApprovalClient(httpx.MockTransport(handle))


def test_reads_fixed_domain_with_explicit_open_id_type_and_minimal_projection(settings):
    requests = []
    payload = detail()
    payload.update(comment_list=[{"comment": "private-comment"}], files=[{"url": "private-url"}])
    value = adapter(
        settings, httpx.Response(200, json={"code": 0, "data": payload}), requests
    ).fetch_instance("synthetic-instance", CODE)
    assert requests[1].url.host == "open.feishu.cn"
    assert requests[1].url.params["user_id_type"] == "open_id"
    assert requests[1].headers["authorization"] == "Bearer synthetic-access-token"
    assert value.initiator_open_id == "ou_synthetic"
    assert "private-comment" not in repr(value)
    assert "private-url" not in repr(value)
    assert "2026-10-12" not in repr(value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("instance_code", "other-instance"),
        ("approval_code", "other-definition"),
        ("open_id", "user-id-is-not-open-id"),
        ("reverted", "false"),
        ("status", "unknown"),
        ("status", []),
        ("status", {}),
        ("form", "not-json"),
    ],
)
def test_mismatched_or_malformed_detail_is_not_evidence(settings, field, value):
    payload = detail()
    payload[field] = value
    with pytest.raises(ApprovalReadError):
        adapter(
            settings, httpx.Response(200, json={"code": 0, "data": payload}), []
        ).fetch_instance("synthetic-instance", CODE)


@pytest.mark.parametrize(
    "status,retryable", [(429, True), (500, True), (503, True), (403, False), (404, False)]
)
def test_only_network_and_rate_server_errors_are_retryable(settings, status, retryable):
    with pytest.raises(ApprovalReadError) as error:
        adapter(
            settings, httpx.Response(status, json={"msg": "sensitive-upstream"}), []
        ).fetch_instance("synthetic-instance", CODE)
    assert error.value.retryable is retryable
    assert "sensitive-upstream" not in str(error.value)


def test_read_timeout_is_retryable_without_inline_retry(settings):
    requests = []
    client = adapter(settings, httpx.Response(200, json={}), requests)
    original = client.transport

    def handle(request):
        if request.url.path.endswith("/synthetic-instance"):
            raise httpx.ReadTimeout("sensitive timeout", request=request)
        return original.handle_request(request)

    client.transport = httpx.MockTransport(handle)
    with pytest.raises(ApprovalReadError) as error:
        client.fetch_instance("synthetic-instance", CODE)
    assert error.value.retryable


def test_untrusted_url_not_used_as_instance_id(settings):
    requests = []
    with pytest.raises(ApprovalReadError):
        adapter(settings, httpx.Response(200, json={}), requests).fetch_instance(
            "https://example.invalid/secret", CODE
        )
    assert not requests


def test_invalid_unicode_form_is_a_controlled_read_error(settings):
    payload = detail()
    payload["form"] = "\ud800"
    response = httpx.Response(200, content=json.dumps({"code": 0, "data": payload}).encode())
    with pytest.raises(ApprovalReadError):
        adapter(settings, response, []).fetch_instance("synthetic-instance", CODE)
