import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from modules.integration.feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from modules.integration.feishu.outing import LEGACY_OUTING_CODES, OUTING_CODE

CODE = "852C591F-D3AB-44A3-B5ED-411136B5E9C7"


def test_creation_time_is_official_milliseconds_and_missing_stays_unknown(settings):
    payload = detail(start_time="1792368000123")
    client = adapter(settings, httpx.Response(200, json={"code": 0, "data": payload}), [])
    value = client.fetch_instance("synthetic-instance", CODE)
    assert value.start_time == datetime.fromtimestamp(1792368000.123, UTC)
    client = adapter(settings, httpx.Response(200, json={"code": 0, "data": detail()}), [])
    assert client.fetch_instance("synthetic-instance", CODE).start_time is None


def test_list_instances_is_paged_read_with_bounded_creation_window(settings):
    requests = []
    client = adapter(
        settings,
        httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "instance_code_list": ["synthetic-instance"],
                    "has_more": True,
                    "page_token": "next-page",
                },
            },
        ),
        requests,
    )
    start = datetime(2026, 10, 19, tzinfo=UTC)
    page = client.list_instances(
        CODE,
        start_time=start,
        end_time=start + timedelta(days=7),
        page_token="first-page",
        page_size=20,
    )
    assert page.instance_codes == ("synthetic-instance",)
    assert page.has_more and page.page_token == "next-page"
    request = requests[1]
    assert request.method == "GET" and request.url.path == "/open-apis/approval/v4/instances"
    assert request.url.params["start_time"] == str(int(start.timestamp() * 1000))
    assert request.url.params["page_token"] == "first-page"
    with pytest.raises(ApprovalReadError) as exc_info:
        client.list_instances(CODE, start_time=start, end_time=start + timedelta(days=7, seconds=1))
    assert exc_info.value.code == "approval_scan_bounds_invalid"
    assert len(requests) == 2


@pytest.mark.parametrize("code", (OUTING_CODE, *LEGACY_OUTING_CODES))
def test_hr_outing_definition_can_be_scanned_without_a_static_mapping(settings, code):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "hr-secret"
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "hr-token"})
        return httpx.Response(
            200,
            json={"code": 0, "data": {"instance_code_list": [], "has_more": False}},
        )

    client = FeishuApprovalClient(httpx.MockTransport(handle))
    end = datetime(2026, 10, 19, 10, tzinfo=UTC)
    page = client.list_instances(
        code,
        start_time=end - timedelta(hours=9),
        end_time=end,
        page_size=20,
    )
    assert page.instance_codes == ()
    assert len(requests) == 2


def test_hr_outing_display_reads_feishu_compact_out_group(settings):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "hr-secret"
    payload = detail()
    payload.update(
        approval_code=OUTING_CODE,
        form=json.dumps(
            [
                {
                    "id": "widgetOutGroup",
                    "type": "outGroup",
                    "value": {
                        "name": "因公外出",
                        "unit": "HOUR",
                        "start": "2026-10-19T09:00:00+08:00",
                        "end": "2026-10-19T10:30:00+08:00",
                        "interval": "1.5",
                        "reason": "外出拜访",
                        "image": None,
                        "timezoneOffset": -480,
                    },
                }
            ]
        ),
    )
    client = adapter(settings, httpx.Response(200, json={"code": 0, "data": payload}), [])
    result = client.fetch_display_metadata("synthetic-instance", OUTING_CODE)
    assert result.form_fields == {
        "start_at": "2026-10-19T09:00:00+08:00",
        "end_at": "2026-10-19T10:30:00+08:00",
        "duration_hours": "1.5",
        "reason": "外出拜访",
        "image_count": 0,
    }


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
    assert requests[1].url.params["nested_mutable_group"] == "false"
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


def test_explicit_nested_contact_survives_projection_without_private_siblings(settings):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS
    from modules.integration.feishu.approval_subject import resolve_approval_subject

    mapping = MAPPINGS["PROBATION_CONVERSION"]
    payload = detail()
    payload["approval_code"] = mapping.approval_code
    payload["form"] = json.dumps(
        [
            {
                "id": mapping.container_widget_ids[0],
                "type": "mutableGroup",
                "value": [
                    [
                        {
                            "id": mapping.subject_widget_id,
                            "type": "contact",
                            "open_ids": ["ou_employee"],
                            "value": [],
                        },
                        {"id": "private-unmapped", "type": "input", "value": "private-sibling"},
                    ]
                ],
            },
        ]
    )
    value = adapter(
        settings, httpx.Response(200, json={"code": 0, "data": payload}), []
    ).fetch_instance("synthetic-instance", mapping.approval_code)
    assert resolve_approval_subject(value).open_id == "ou_employee"
    assert "private-sibling" not in str(value.controls)


def test_duplicate_nested_subject_controls_are_not_collapsed(settings):
    from modules.integration.feishu.approval_field_mapping import MAPPINGS

    mapping = MAPPINGS["PROBATION_CONVERSION"]
    payload = detail()
    payload["approval_code"] = mapping.approval_code
    control = {"id": mapping.subject_widget_id, "type": "contact", "open_ids": ["ou_subject"]}
    payload["form"] = json.dumps(
        [
            {
                "id": mapping.container_widget_ids[0],
                "type": "mutableGroup",
                "value": [[control], [control]],
            },
        ]
    )
    with pytest.raises(ApprovalReadError):
        adapter(
            settings, httpx.Response(200, json={"code": 0, "data": payload}), []
        ).fetch_instance("synthetic-instance", mapping.approval_code)


@pytest.mark.parametrize("status,retryable", [(429, True), (503, True), (403, False)])
def test_approval_contact_distinguishes_transient_errors_from_denied_permissions(
    settings, status, retryable
):
    from modules.integration.feishu.approval_contact_client import FeishuApprovalContactClient

    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "cli_synthetic", "synthetic-secret"

    def handle(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic-token"})
        return httpx.Response(status, json={"code": 99991672, "msg": "private upstream detail"})

    with pytest.raises(ApprovalReadError) as failure:
        FeishuApprovalContactClient(httpx.MockTransport(handle)).fetch_contact(
            "ou_synthetic", user_id_type="open_id"
        )
    assert failure.value.retryable is retryable
    assert "private upstream detail" not in str(failure.value)


def test_unlisted_mutable_group_still_projects_wanted_subject_only():
    from modules.integration.feishu.approval_controls import project_approval_controls
    from modules.integration.feishu.approval_field_mapping import DISPLAY_MAPPINGS

    mapping = DISPLAY_MAPPINGS["SALARY_ADJUSTMENT"]
    controls = [
        {
            "id": "widget-copied-mutable-group",
            "type": "mutableGroup",
            "value": [
                {
                    "id": mapping.subject_widget_id,
                    "type": "contact",
                    "value": ["54gg34f3"],
                    "open_ids": ["ou_salary_emp"],
                },
                {"id": "private-salary-note", "type": "input", "value": "secret-pay"},
            ],
        }
    ]
    projected = project_approval_controls(controls, mapping)
    assert len(projected) == 1
    assert projected[0]["id"] == mapping.subject_widget_id
    assert "secret-pay" not in str(projected)
