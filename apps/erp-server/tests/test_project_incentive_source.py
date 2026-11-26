import json
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec

import pytest


def test_project_incentive_adapter_exists():
    assert find_spec("modules.integration.feishu.project_incentive_client") is not None


def test_unknown_attachment_shape_fails_closed():
    from modules.integration.feishu.project_incentive_client import (
        ProjectIncentiveError,
        parse_attachment_control,
    )

    with pytest.raises(ProjectIncentiveError, match="attachment_shape_unconfirmed"):
        parse_attachment_control({"value": [{"url": "https://example.com/private"}]}, "rules")


def test_form_duplicate_ids_rejected():
    from modules.integration.feishu.project_incentive_client import (
        ProjectIncentiveError,
        parse_form,
    )

    with pytest.raises(ProjectIncentiveError, match="form_invalid"):
        parse_form(json.dumps([{"id": "x"}, {"id": "x"}]))


def test_signed_file_identity_does_not_change_on_signature_refresh(settings):
    from modules.integration.feishu.project_incentive_client import parse_attachment_control

    settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS = ["files.feishu.cn"]
    first = parse_attachment_control(
        {"value": ["https://files.feishu.cn/a?sign=one"], "ext": "a"}, "rules"
    )
    second = parse_attachment_control(
        {"value": ["https://files.feishu.cn/a?sign=two"], "ext": "a"}, "rules"
    )
    assert first[0]["identity"] == second[0]["identity"]


def test_attachment_url_host_and_redirect_target_fail_closed(settings):
    from modules.integration.feishu.project_incentive_client import (
        ProjectIncentiveError,
        parse_attachment_control,
    )

    settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS = ["files.feishu.cn"]
    for url in [
        "http://files.feishu.cn/a",
        "https://files.feishu.cn.evil.test/a",
        "https://127.0.0.1/a",
        "https://user:pass@files.feishu.cn/a",
    ]:
        with pytest.raises(ProjectIncentiveError):
            parse_attachment_control({"value": [url]}, "rules")


def instance_body(status="APPROVED", approval_code=None, **changes):
    from modules.integration.feishu.project_incentive_client import DEFINITION, WIDGETS

    values = {
        "project_name": "项目",
        "execution_date": "2026-11-04T00:00:00+08:00",
        "rules": [
            "https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/authcode/?code=rules"
        ],
        "financial": [
            "https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/authcode/?code=financial"
        ],
    }
    controls = [
        {"id": WIDGETS[key][0], "type": WIDGETS[key][1], "value": value, "ext": "same.csv"}
        for key, value in values.items()
    ]
    return {
        "instance_code": "instance-one",
        "approval_code": approval_code or DEFINITION,
        "status": status,
        "reverted": False,
        "serial_number": "SN-1",
        "end_time": 1793750400000,
        "form": json.dumps(controls),
        **changes,
    }


def test_real_confirmed_wire_shape_normalizes_date_and_optional_absence(settings):
    from modules.integration.feishu.project_incentive_client import normalize_instance

    row = normalize_instance(instance_body(), "instance-one")
    assert str(row["values"]["execution_date"]) == "2026-11-04"
    assert row["values"]["applicant_name"] == ""
    assert [file["group"] for file in row["attachments"]] == ["rules", "financial"]
    assert row["attachment_errors"] == []


def test_configured_approval_definition_is_used_for_instance_normalization(settings):
    from modules.integration.feishu.project_incentive_client import normalize_instance

    settings.PROJECT_INCENTIVE_APPROVAL_CODE = "TEST-DEFINITION"

    row = normalize_instance(
        instance_body(approval_code="TEST-DEFINITION"),
        "instance-one",
    )

    assert row["values"]["project_name"] == "项目"


def test_formal_approval_definition_is_rejected_when_test_definition_is_configured(settings):
    from modules.integration.feishu.project_incentive_client import (
        ProjectIncentiveError,
        normalize_instance,
    )

    settings.PROJECT_INCENTIVE_APPROVAL_CODE = "TEST-DEFINITION"

    with pytest.raises(ProjectIncentiveError, match="source_identity_invalid"):
        normalize_instance(instance_body(), "instance-one")


def test_feishu_instance_list_uses_configured_approval_definition(settings):
    import httpx

    from modules.integration.feishu.project_incentive_client import (
        FeishuProjectIncentiveClient,
    )

    settings.PROJECT_INCENTIVE_APPROVAL_CODE = "TEST-DEFINITION"
    settings.FEISHU_PROJECT_APP_ID = "project-app"
    settings.FEISHU_PROJECT_APP_SECRET = "project-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    source = type(
        "Source",
        (),
        {"app_id": "project-app", "tenant_key": "tenant", "approval_code": "TEST-DEFINITION"},
    )()
    requested = []

    def handle(request):
        if "tenant_access_token" in request.url.path:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/v2/tenant/query"):
            return httpx.Response(
                200,
                json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}},
            )
        requested.append(request.url.params["approval_code"])
        return httpx.Response(
            200,
            json={"code": 0, "data": {"instance_code_list": [], "has_more": False}},
        )

    client = FeishuProjectIncentiveClient(source, transport=httpx.MockTransport(handle))
    start = datetime(2026, 1, 1, tzinfo=UTC)
    client.list_instances(start, start + timedelta(hours=1))

    assert requested == ["TEST-DEFINITION"]


def test_source_reverted_never_parses_or_imports_files():
    from modules.integration.feishu.project_incentive_client import normalize_instance

    row = normalize_instance(instance_body(reverted=True), "instance-one")
    assert row["values"]["status"] == "REVERTED"
    assert row["attachments"] == []


def test_unknown_required_attachment_is_explicit_partial_not_false_success():
    from modules.integration.feishu.project_incentive_client import WIDGETS, normalize_instance

    body = instance_body()
    form = json.loads(body["form"])
    next(control for control in form if control["id"] == WIDGETS["rules"][0])["value"] = [
        {"token": "unknown"}
    ]
    body["form"] = json.dumps(form)
    row = normalize_instance(body, "instance-one")
    assert row["attachment_errors"] == [{"group": "rules", "code": "attachment_shape_unconfirmed"}]
    assert [file["group"] for file in row["attachments"]] == ["financial"]


def test_download_stream_limit_and_redirect_fail_closed(settings):
    import httpx

    from modules.integration.feishu.project_incentive_client import (
        ProjectIncentiveError,
        download_attachment,
    )

    settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS = ["files.feishu.cn"]
    settings.PROJECT_INCENTIVE_MAX_ATTACHMENT_BYTES = 4
    for response, code in [
        (httpx.Response(200, content=b"12345"), "attachment_operational_size_limit"),
        (httpx.Response(302, headers={"Location": "http://127.0.0.1/"}), "attachment_unavailable"),
    ]:
        with pytest.raises(ProjectIncentiveError, match=code):
            download_attachment(
                "https://files.feishu.cn/a",
                transport=httpx.MockTransport(lambda request, response=response: response),
            )


def test_project_app_credentials_tenant_and_definition_are_checked(settings):
    from types import SimpleNamespace

    import httpx

    from modules.integration.feishu.project_incentive_client import (
        DEFINITION,
        FeishuProjectIncentiveClient,
        ProjectIncentiveError,
    )

    settings.FEISHU_PROJECT_APP_ID = "project-app"
    settings.FEISHU_PROJECT_APP_SECRET = "project-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    source = SimpleNamespace(app_id="project-app", tenant_key="tenant", approval_code=DEFINITION)

    def handle(request):
        if "tenant_access_token" in request.url.path:
            assert json.loads(request.content) == {
                "app_id": "project-app",
                "app_secret": "project-secret",
            }
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        return httpx.Response(200, json={"code": 0, "data": {"tenant": {"tenant_key": "wrong"}}})

    client = FeishuProjectIncentiveClient(source, transport=httpx.MockTransport(handle))
    with pytest.raises(ProjectIncentiveError, match="tenant_mismatch"):
        client.fetch_instance("instance-one")


def test_download_total_deadline_handles_small_continuous_chunks(settings, monkeypatch):
    import httpx

    from modules.integration.feishu import project_incentive_client as adapter

    settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS = ["files.feishu.cn"]
    settings.PROJECT_INCENTIVE_ATTACHMENT_READ_SECONDS = 60
    clock = [0]
    monkeypatch.setattr(adapter.time, "monotonic", lambda: clock[0])

    class Trickle(httpx.SyncByteStream):
        def __iter__(self):
            clock[0] = 1
            yield b"a"
            clock[0] = 61
            yield b"b"

    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Trickle()))
    with pytest.raises(adapter.ProjectIncentiveError, match="attachment_unavailable"):
        adapter.download_attachment("https://files.feishu.cn/a", transport=transport)


def test_two_same_name_authcode_files_have_distinct_slot_identity(settings):
    from modules.integration.feishu.project_incentive_client import parse_attachment_control

    settings.PROJECT_INCENTIVE_ATTACHMENT_HOSTS = ["internal-api-drive-stream.feishu.cn"]
    prefix = "https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/authcode/"
    rows = parse_attachment_control(
        {"value": [prefix + "?code=a", prefix + "?code=b"], "ext": "'same.csv','same.csv'"}, "rules"
    )
    assert rows[0]["identity"] != rows[1]["identity"]
