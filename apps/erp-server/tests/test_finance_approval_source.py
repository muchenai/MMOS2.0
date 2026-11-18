"""Finance source reads must remain independent of HR/login and cash posting."""

import json

import httpx
import pytest

from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
from modules.integration.feishu.finance_approval_client import FeishuFinanceApprovalClient

DEFINITION = "definition-expense"
INSTANCE = "instance-expense"


@pytest.fixture(autouse=True)
def finance_credentials(settings):
    settings.FEISHU_FINANCE_APP_ID = "cli_finance"
    settings.FEISHU_FINANCE_APP_SECRET = "finance-secret"
    settings.FEISHU_CLIENT_ID = "cli_login"
    settings.FEISHU_CLIENT_SECRET = "login-secret"
    settings.FEISHU_HR_APP_ID = "cli_hr"
    settings.FEISHU_HR_APP_SECRET = "hr-secret"


def source_body(**changes):
    body = {
        "approval_code": DEFINITION,
        "instance_code": INSTANCE,
        "status": "PENDING",
        "reverted": False,
        "serial_number": "202610280001",
        "form": json.dumps(
            [
                {"id": "money", "type": "amount", "value": "12.30"},
                {"id": "account", "type": "textarea", "value": "private-account-data"},
            ]
        ),
    }
    return {**body, **changes}


def client_for(body=None, *, result=None, status=200, definitions=None):
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url.host == "open.feishu.cn"
        if request.url.path.endswith("tenant_access_token/internal"):
            assert json.loads(request.content) == {
                "app_id": "cli_finance",
                "app_secret": "finance-secret",
            }
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "private-token"})
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer private-token"
        return httpx.Response(
            status,
            json=result if result is not None else {"code": 0, "data": body or source_body()},
        )

    return FeishuFinanceApprovalClient(
        definitions=definitions if definitions is not None else {"EXPENSE_CLAIM": DEFINITION},
        transport=httpx.MockTransport(handle),
    ), requests


def test_finance_read_retains_uninterpreted_source_and_uses_only_finance_credentials():
    client, requests = client_for()
    row = client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert row.app_id == "cli_finance"
    assert row.approval_type == "EXPENSE_CLAIM"
    assert row.approval_code == DEFINITION
    assert row.instance_code == INSTANCE
    assert row.status == "PENDING"
    assert row.reverted is False
    assert row.serial_number == "202610280001"
    assert json.loads(row.form_json)[0]["value"] == "12.30"
    assert "private-account-data" not in repr(row)
    assert "private-token" not in repr(row)
    assert len(requests) == 2
    assert not hasattr(row, "approved_amount")
    assert not hasattr(row, "paid_amount")


@pytest.mark.parametrize("status", ["PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"])
def test_source_conclusion_is_preserved_without_interpreting_payment(status):
    client, _ = client_for(source_body(status=status, reverted=True))
    row = client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert row.status == status and row.reverted is True


@pytest.mark.parametrize("approval_type", ["PROJECT_PAYMENT", "CORPORATE_PAYMENT", "UNKNOWN"])
def test_unconfigured_definition_fails_before_network(approval_type):
    client, requests = client_for()
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_not_configured"):
        client.fetch_instance(approval_type, INSTANCE)
    assert requests == []


@pytest.mark.parametrize("key", ["FEISHU_FINANCE_APP_ID", "FEISHU_FINANCE_APP_SECRET"])
def test_missing_finance_credentials_never_fall_back_to_login_or_hr(settings, key):
    setattr(settings, key, "")
    client, requests = client_for()
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_not_configured"):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert requests == []


@pytest.mark.parametrize(
    "definitions",
    [
        {"UNKNOWN": DEFINITION},
        {"EXPENSE_CLAIM": "../unexpected"},
        {"EXPENSE_CLAIM": DEFINITION, "LOAN_REQUEST": DEFINITION},
        {"EXPENSE_CLAIM": None},
        [],
    ],
)
def test_invalid_definition_configuration_is_rejected(definitions):
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_config_invalid"):
        client_for(definitions=definitions)


@pytest.mark.parametrize("instance", ["../secret", "https://example.com", "", None])
def test_invalid_instance_identifier_fails_before_network(instance):
    client, requests = client_for()
    with pytest.raises(FinanceApprovalSourceError):
        client.fetch_instance("EXPENSE_CLAIM", instance)
    assert requests == []


@pytest.mark.parametrize(
    "changes",
    [
        {"approval_code": "other-definition"},
        {"instance_code": "other-instance"},
        {"status": "SUCCESS"},
        {"status": None},
        {"status": []},
        {"reverted": "false"},
        {"form": []},
        {"form": "invalid-json"},
        {"form": "{}"},
        {"form": '["not-an-object"]'},
        {"form": '[{"id":"x"},{"id":"x"}]'},
        {"form": '[{"id":"x","id":"y"}]'},
        {"form": '[{"value":"missing-id"}]'},
        {"form": '[{"id":123}]'},
        {"form": '[{"id":"x"}]'},
        {"form": '[{"id":"x","type":12}]'},
        {"form": '[{"id":"x","value":{"key":1,"key":2}}]'},
        {"form": json.dumps([{"id": f"x{i}", "type": "input"} for i in range(501)])},
        {"form": " " * 262145},
        {"serial_number": ["not-a-string"]},
    ],
)
def test_invalid_or_incomplete_source_is_not_reported_as_success(changes):
    client, _ = client_for(source_body(**changes))
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_source_invalid"):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)


def test_missing_reverted_does_not_default_to_false():
    body = source_body()
    del body["reverted"]
    client, _ = client_for(body)
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_source_invalid"):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)


@pytest.mark.parametrize(("status", "retryable"), [(429, True), (503, True), (401, False)])
def test_http_errors_are_classified_without_leaking_upstream_body(status, retryable):
    client, _ = client_for(status=status, result={"code": 1234, "msg": "private-upstream-data"})
    with pytest.raises(FinanceApprovalSourceError) as error:
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert error.value.retryable is retryable
    assert "private" not in str(error.value)
    assert "private" not in repr(error.value)


def test_network_errors_are_retryable_and_sanitized():
    def unavailable(request):
        raise httpx.ReadTimeout("private-token private-upstream-data", request=request)

    client = FeishuFinanceApprovalClient(
        definitions={"EXPENSE_CLAIM": DEFINITION}, transport=httpx.MockTransport(unavailable)
    )
    with pytest.raises(FinanceApprovalSourceError) as error:
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert error.value.retryable
    assert "private" not in str(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize("result", [{"code": True}, {"code": "0"}, {"code": 0}, []])
def test_malformed_response_envelopes_are_rejected(result):
    client, _ = client_for(result=result)
    with pytest.raises(FinanceApprovalSourceError):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)


def test_response_body_size_is_bounded():
    def handle(request):
        return httpx.Response(200, content=b"x" * 1048577)

    client = FeishuFinanceApprovalClient(
        definitions={"EXPENSE_CLAIM": DEFINITION}, transport=httpx.MockTransport(handle)
    )
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_source_invalid"):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)


def test_service_exposes_only_a_read_only_source_boundary(monkeypatch):
    from modules.integration import services
    from modules.integration.use_cases import finance_approval_source

    client, requests = client_for()
    monkeypatch.setattr(finance_approval_source, "FeishuFinanceApprovalClient", lambda **_: client)
    result = services.read_finance_approval_source(
        definitions={"EXPENSE_CLAIM": DEFINITION},
        approval_type="EXPENSE_CLAIM",
        instance_code=INSTANCE,
    )
    assert result.instance_code == INSTANCE
    assert len(requests) == 2


@pytest.mark.parametrize("token", ["private-token\nunsafe", "private-token 闈濧SCII", "", None])
def test_malformed_token_is_rejected_without_leaking_value(token):
    def handle(request):
        return httpx.Response(200, json={"code": 0, "tenant_access_token": token})

    client = FeishuFinanceApprovalClient(
        definitions={"EXPENSE_CLAIM": DEFINITION}, transport=httpx.MockTransport(handle)
    )
    with pytest.raises(FinanceApprovalSourceError):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)


def test_external_redirect_is_never_followed():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://example.com/secret"})

    client = FeishuFinanceApprovalClient(
        definitions={"EXPENSE_CLAIM": DEFINITION}, transport=httpx.MockTransport(handle)
    )
    with pytest.raises(FinanceApprovalSourceError, match="finance_approval_rejected"):
        client.fetch_instance("EXPENSE_CLAIM", INSTANCE)
    assert len(requests) == 1
    assert requests[0].url.host == "open.feishu.cn"


def test_applicant_uses_top_level_open_id_and_never_name_or_user_id():
    client, _ = client_for(source_body(open_id="ou_trusted", user_id="employee-code"))
    assert client.fetch_instance("EXPENSE_CLAIM", INSTANCE).applicant_open_id == "ou_trusted"
    client, _ = client_for(source_body(user_id="employee-code", user_name="寮犱笁"))
    assert client.fetch_instance("EXPENSE_CLAIM", INSTANCE).applicant_open_id == ""


def test_project_payment_preserves_unknown_source_status():
    client, _ = client_for(
        source_body(status="SOURCE_NEW_STATE"), definitions={"PROJECT_PAYMENT": DEFINITION}
    )
    assert client.fetch_instance("PROJECT_PAYMENT", INSTANCE).status == "SOURCE_NEW_STATE"


def test_query_history_omits_time_filters_and_includes_revoked_instances():
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        assert request.method == "POST" and request.url.path.endswith("/instances/query")
        assert json.loads(request.content) == {
            "approval_code": DEFINITION,
            "with_revoked_instance": True,
        }
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_list": [
                        {"approval": {"code": DEFINITION}, "instance": {"code": INSTANCE}}
                    ],
                    "has_more": False,
                },
            },
        )

    client = FeishuFinanceApprovalClient(
        definitions={"PROJECT_PAYMENT": DEFINITION}, transport=httpx.MockTransport(handle)
    )
    page = client.query_instances("PROJECT_PAYMENT")
    assert page.instance_codes == (INSTANCE,) and not page.has_more


def test_source_preserves_actual_source_approval_time():
    client, _ = client_for(
        source_body(start_time="1609459200000", end_time="1609545600000"),
        definitions={"PROJECT_PAYMENT": DEFINITION},
    )
    source = client.fetch_instance("PROJECT_PAYMENT", INSTANCE)
    assert source.start_time == 1609459200000 and source.end_time == 1609545600000


def test_query_status_preserves_verified_lowercase_as_canonical():
    def handle(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_list": [
                        {
                            "approval": {"code": DEFINITION},
                            "instance": {"code": INSTANCE, "status": "approved"},
                        }
                    ],
                    "has_more": False,
                },
            },
        )

    client = FeishuFinanceApprovalClient(
        definitions={"PROJECT_PAYMENT": DEFINITION}, transport=httpx.MockTransport(handle)
    )
    assert client.query_instances("PROJECT_PAYMENT").instance_statuses == ("APPROVED",)
