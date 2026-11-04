import importlib
import json
from types import SimpleNamespace

import httpx
import pytest


def _client():
    try:
        return importlib.import_module("modules.integration.feishu.contract_client")
    except ModuleNotFoundError as exc:
        if exc.name == "modules.integration.feishu.contract_client":
            pytest.fail("finance contract client missing")
        raise


def test_finance_client_projects_native_names_and_decimal(monkeypatch):
    client_module = _client()
    monkeypatch.setattr(
        client_module,
        "business_app",
        lambda domain: (
            SimpleNamespace(app_id="finance", app_secret="synthetic")
            if domain == "finance"
            else pytest.fail("unexpected app")
        ),
    )
    monkeypatch.setattr(
        client_module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"])
    )
    seen = []

    def handle(request):
        seen.append(request)
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic_token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [{"field_id": "a", "field_name": "Amount", "type": 2}],
                        "has_more": False,
                    },
                },
            )
        assert request.url.path.endswith("/records/search")
        assert json.loads(request.content) == {"view_id": "view", "field_names": ["Amount"]}
        return httpx.Response(
            200,
            text='{"code":0,"data":{"items":[{"record_id":"r1","fields":{"Amount":0.123456789123,"Other":"discard"}}],"has_more":false}}',
        )

    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    client = client_module.ContractClient(source, transport=httpx.MockTransport(handle))
    schema = client.metadata({"合同总金额": "a"})
    pages = list(client.records({"合同总金额": "a"}, schema))
    assert pages == [[("r1", {"合同总金额": "0.123456789123"})]]
    assert len(seen) == 4


def test_finance_client_rejects_app_mismatch_without_network(monkeypatch):
    client_module = _client()
    monkeypatch.setattr(
        client_module,
        "business_app",
        lambda _: SimpleNamespace(app_id="other", app_secret="synthetic"),
    )
    monkeypatch.setattr(
        client_module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"])
    )
    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    with pytest.raises(ValueError, match="contract_app_invalid"):
        client_module.ContractClient(
            source, transport=httpx.MockTransport(lambda _: pytest.fail("network used"))
        )


@pytest.mark.parametrize(
    "pagination",
    [
        [{"items": [], "has_more": "yes"}],
        [{"items": [], "has_more": True}],
        [
            {"items": [], "has_more": True, "page_token": "same"},
            {"items": [], "has_more": True, "page_token": "same"},
        ],
    ],
)
def test_strict_pagination_rejects_invalid_continuation(monkeypatch, pagination):
    module = _client()
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="finance", app_secret="s")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))
    pages = iter(pagination)

    def handle(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        return httpx.Response(200, json={"code": 0, "data": next(pages)})

    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    client = module.ContractClient(source, transport=httpx.MockTransport(handle))
    with pytest.raises(ValueError, match="contract_pagination_invalid"):
        client.metadata({"合同名称": "a"})


def test_metadata_timeout_is_safe_and_finite(monkeypatch):
    module = _client()
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="finance", app_secret="s")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))
    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )

    def handle(request):
        raise httpx.ReadTimeout("synthetic secret", request=request)

    client = module.ContractClient(source, transport=httpx.MockTransport(handle))
    with pytest.raises(ValueError, match="contract_source_unavailable") as error:
        client.metadata({"合同名称": "a"})
    assert "synthetic secret" not in str(error.value)
    assert error.value.__cause__ is None


def test_metadata_record_cap_is_enforced(monkeypatch):
    module = _client()
    monkeypatch.setattr(module, "_MAX_RECORDS", 1)
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="finance", app_secret="s")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))

    def handle(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [
                        {"field_id": "a", "field_name": "Name", "type": 1},
                        {"field_id": "b", "field_name": "Other", "type": 1},
                    ],
                    "has_more": False,
                },
            },
        )

    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    client = module.ContractClient(source, transport=httpx.MockTransport(handle))
    with pytest.raises(ValueError, match="contract_source_limit"):
        client.metadata({"合同名称": "a"})


def test_excluded_monthly_names_are_rejected_before_record_request(monkeypatch):
    module = _client()
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="finance", app_secret="s")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))
    requests = []

    def handle(request):
        requests.append(request.url.path)
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "items": [{"field_id": "a", "field_name": "2026-08费用", "type": 2}],
                    "has_more": False,
                },
            },
        )

    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    client = module.ContractClient(source, transport=httpx.MockTransport(handle))
    with pytest.raises(ValueError, match="contract_metadata_invalid"):
        client.metadata({"合同总金额": "a"})
    assert not any(path.endswith("/records/search") for path in requests)


def test_native_formula_text_and_decimal_through_json_client(monkeypatch):
    module = _client()
    monkeypatch.setattr(
        module, "business_app", lambda _: SimpleNamespace(app_id="finance", app_secret="s")
    )
    monkeypatch.setattr(module, "settings", SimpleNamespace(FEISHU_ALLOWED_TENANT_KEYS=["tenant"]))

    def handle(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "field_id": "f1",
                                "field_name": "F1",
                                "type": 20,
                                "property": {"type": 2},
                            },
                            {
                                "field_id": "f2",
                                "field_name": "F2",
                                "type": 20,
                                "property": {"type": 1},
                            },
                        ],
                        "has_more": False,
                    },
                },
            )
        return httpx.Response(
            200,
            text=(
                '{"code":0,"data":{"items":[{"record_id":"r1","fields":'
                '{"F1":{"type":2,"value":[1.25]},"F2":{"type":1,"value":'
                '[{"type":"text","text":"hello"},{"type":"text","text":" world"}]}}}],'
                '"has_more":false}}'
            ),
        )

    source = SimpleNamespace(
        app_id="finance", tenant_key="tenant", base_id="base", table_id="table", view_id="view"
    )
    client = module.ContractClient(source, transport=httpx.MockTransport(handle))
    mapping = {"合同月数": "f1", "预算科目": "f2"}
    schema = client.metadata(mapping)
    assert list(client.records(mapping, schema)) == [
        [("r1", {"合同月数": ["1.25"], "预算科目": "hello world"})]
    ]
