"""Recruitment adapter tests use only in-memory HTTP transports."""

import json
from types import SimpleNamespace

import httpx
import pytest

from modules.integration.feishu.recruitment_client import (
    FeishuRecruitmentClient,
    RecruitmentDeliveryError,
)
from modules.integration.use_cases import recruitment_delivery as delivery

TOKEN = "8ca3b7cc-267e-48ec-9c47-74d2e84d1027"
HR_FIELD = {
    "field_id": "fldklnKdsO",
    "field_name": "新HR名称",
    "type": 3,
    "property": {"options": [{"name": "张三"}]},
}
SYNC_FIELD = {
    "field_id": "fldaUWJ5FF",
    "field_name": "已同步",
    "type": 3,
    "property": {"options": [{"name": "是"}]},
}
FIELDS = {"新HR名称": "张三", "已同步": "是"}


@pytest.fixture(autouse=True)
def config(settings):
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = True
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "secret"
    settings.FEISHU_RECRUITMENT_TENANT_KEY = "tenant"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]


def transport(write_response=None, read_response=None, metadata=None):
    calls = []

    def handle(request):
        calls.append(request)
        if "tenant_access_token" in str(request.url):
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
                        "items": metadata
                        if metadata is not None
                        else [
                            HR_FIELD,
                            SYNC_FIELD,
                            {"field_id": "fldU4ZpYnR", "field_name": "需求提报ID", "type": 1005},
                        ],
                        "has_more": False,
                    },
                },
            )
        if request.method in ("POST", "PUT"):
            if isinstance(write_response, Exception):
                raise write_response
            return write_response or httpx.Response(
                200, json={"code": 0, "data": {"record": {"record_id": "rec123"}}}
            )
        return read_response or httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "record": {"record_id": "rec123", "fields": {**FIELDS, "需求提报ID": "REQ-123"}}
                },
            },
        )

    return httpx.MockTransport(handle), calls


def test_write_timeout_is_unknown():
    mock, calls = transport(write_response=httpx.ReadTimeout("timeout"))
    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)
    assert result.value.unknown
    assert len([r for r in calls if r.method == "POST" and r.url.path.endswith("/records")]) == 1


def test_disabled_never_calls_network(settings):
    settings.FEISHU_RECRUITMENT_WRITE_ENABLED = False

    def handle(request):
        pytest.fail("network called")

    with pytest.raises(RecruitmentDeliveryError, match="回写开关"):
        FeishuRecruitmentClient(httpx.MockTransport(handle)).send({}, client_token="")


def test_create_exact_payload_token_and_readback():
    mock, calls = transport()
    result = FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)
    write = next(r for r in calls if r.url.path.endswith("/records"))
    assert json.loads(write.content) == {"fields": FIELDS}
    assert write.url.params["client_token"] == TOKEN
    assert write.url.params["user_id_type"] == "user_id"
    assert result == {"record_id": "rec123", "external_number": "REQ-123"}


def test_create_accepts_explicit_request_id_text_and_numeric_readback():
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    headcount_id = dict((key, field_id) for key, field_id, _ in DEFINITIONS)["headcount"]
    metadata = [
        HR_FIELD,
        SYNC_FIELD,
        {"field_id": "fldU4ZpYnR", "field_name": "需求提报ID", "type": 1},
        {"field_id": headcount_id, "field_name": "人数", "type": 2},
    ]
    fields = {**FIELDS, "需求提报ID": "458", "人数": 1}
    read = httpx.Response(
        200,
        json={
            "code": 0,
            "data": {
                "record": {
                    "record_id": "rec123",
                    "fields": {**FIELDS, "需求提报ID": "458", "人数": "1"},
                }
            },
        },
    )
    mock, _ = transport(metadata=metadata, read_response=read)

    result = FeishuRecruitmentClient(mock).send(fields, client_token=TOKEN)

    assert result == {"record_id": "rec123", "external_number": "458"}


def test_prepare_maps_request_id_for_text_number_field(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    snapshot = {
        "form": {},
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "项目经理"},
        "position": {"name": "AI Agent 质量工程师"},
        "ownership": {"type": "PROJECT", "name": "cc"},
        "work_locations": [],
        "test_reviewers": [],
        "submitted_at": "2026-11-11T09:30:00+08:00",
    }
    values = {
        "applicant": [{"id": "u1"}],
        "department": "项目经理",
        "position": ["AI Agent 质量工程师"],
        "ownership": "cc",
        "work_locations": [],
        "test_reviewers": [],
        "hr": "张三",
        "synchronized": "是",
        "submitted_at": snapshot["submitted_at"],
    }
    metadata = []
    for key, field_id, expected_type in DEFINITIONS:
        actual_type = 1 if key in {"department", "work_locations", "ownership"} else expected_type
        field = {"field_id": field_id, "field_name": "当前" + key, "type": actual_type}
        if actual_type in (3, 4):
            selected = values.get(key, [])
            selected = selected if isinstance(selected, list) else [selected]
            field["property"] = {"options": [{"name": value} for value in selected]}
        metadata.append(field)
    metadata.append({"field_id": "fldU4ZpYnR", "field_name": "需求提报ID", "type": 1})
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: metadata)
    monkeypatch.setattr(
        delivery,
        "_person",
        lambda person_id, **kwargs: SimpleNamespace(
            user_id=f"u{person_id}", person=SimpleNamespace(name="张三")
        ),
    )

    result = delivery.prepare_recruitment_delivery(
        snapshot,
        3,
        recruitment_request_id=458,
        hr_snapshot={"id": 3, "name": "张三", "employee_no": "E3"},
    )

    assert result["需求提报ID"] == "458"


@pytest.mark.parametrize(
    "returned",
    [
        "https://example.com/test",
        {"link": "https://example.com/test", "text": "招聘笔试题"},
        [{"type": "url", "link": "https://example.com/test", "text": "招聘笔试题"}],
    ],
)
def test_url_styled_text_field_is_accepted(returned):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    written_test_id = dict((key, field_id) for key, field_id, _ in DEFINITIONS)["written_test"]
    fields = {**FIELDS, "笔试链接": "https://example.com/test"}
    metadata = [
        HR_FIELD,
        SYNC_FIELD,
        {"field_id": written_test_id, "field_name": "笔试链接", "type": 15},
        {"field_id": "fldU4ZpYnR", "field_name": "需求提报ID", "type": 1005},
    ]
    read = httpx.Response(
        200,
        json={
            "code": 0,
            "data": {
                "record": {
                    "record_id": "rec123",
                    "fields": {**fields, "笔试链接": returned, "需求提报ID": "REQ-123"},
                }
            },
        },
    )
    mock, calls = transport(metadata=metadata, read_response=read)

    client = FeishuRecruitmentClient(mock)
    result = client.send(fields, client_token=TOKEN)

    assert result["record_id"] == "rec123"
    write = next(request for request in calls if request.url.path.endswith("/records"))
    assert json.loads(write.content)["fields"]["笔试链接"] == {
        "link": "https://example.com/test",
        "text": "https://example.com/test",
    }
    assert client.verify(fields, record_id="rec123") == result


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (
            "https://example.com/test",
            {"link": "https://example.com/other", "text": "https://example.com/test"},
        ),
        (
            "https://example.com/test",
            [
                {
                    "type": "url",
                    "link": "https://example.com/other",
                    "text": "https://example.com/test",
                }
            ],
        ),
        ("部门", [{"type": "url", "link": "https://example.com/test", "text": "部门"}]),
        ("https://example.com/test", [{"type": "text", "text": "https://example.com/test"}]),
    ],
)
def test_url_readback_rejects_only_matching_display_text(expected, actual):
    metadata = [
        {"field_id": "fldOt8YEyy", "field_name": "笔试链接", "type": 15},
        {"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005},
    ]
    record = {"record_id": "rec123", "fields": {"笔试链接": actual, "编号": "REQ-123"}}
    response = httpx.Response(200, json={"code": 0, "data": {"record": record}})
    mock, calls = transport(metadata=metadata, read_response=response)
    with pytest.raises(RecruitmentDeliveryError) as error:
        FeishuRecruitmentClient(mock).verify({"笔试链接": expected}, record_id="rec123")
    assert error.value.code == "readback_mismatch"
    assert not any(request.url.path.endswith("/records") for request in calls)


@pytest.mark.parametrize("kind", [1, 15])
def test_legacy_department_plain_text_requires_plain_text(kind):
    metadata = [
        {"field_id": "fldS5TeF5t", "field_name": "归属部门", "type": kind},
        {"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005},
    ]
    fields = {"归属部门": "部门"}
    for actual, matches in (
        ([{"type": "text", "text": "部门"}], True),
        ([{"type": "url", "text": "部门", "link": "https://example.com/other"}], False),
    ):
        record = {"record_id": "rec123", "fields": {"编号": "REQ-123", "归属部门": actual}}
        read = httpx.Response(200, json={"code": 0, "data": {"record": record}})
        mock, _ = transport(metadata=metadata, read_response=read)
        client = FeishuRecruitmentClient(mock)
        if matches:
            assert client.verify(fields, record_id="rec123")["external_number"] == "REQ-123"
        else:
            with pytest.raises(RecruitmentDeliveryError, match="回读值"):
                client.verify(fields, record_id="rec123")


def test_unrecognized_url_field_cannot_verify_a_previous_field_by_name():
    metadata = [
        {"field_id": "fldDifferent", "field_name": "笔试链接", "type": 15},
        {"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005},
    ]
    url = "https://example.com/test"
    record = {
        "record_id": "rec123",
        "fields": {"编号": "1", "笔试链接": {"link": url, "text": "题"}},
    }
    read = httpx.Response(200, json={"code": 0, "data": {"record": record}})
    mock, _ = transport(metadata=metadata, read_response=read)
    with pytest.raises(RecruitmentDeliveryError, match="回读值"):
        FeishuRecruitmentClient(mock).verify({"笔试链接": url}, record_id="rec123")


@pytest.mark.parametrize(
    "bindings",
    [
        [],
        [("fldDifferent", 15)],
        [("fldOt8YEyy", 2)],
        [("fldDifferent", 15), ("fldOt8YEyy", 15)],
        [("fldOt8YEyy", 15), ("fldDifferent", 15)],
        [("fldOt8YEyy", 15), ("fldseciEHR", 15)],
    ],
)
def test_recovery_checks_field_identity_before_equal_strings(bindings):
    metadata = [
        {"field_name": "笔试链接", "field_id": field_id, "type": kind}
        for field_id, kind in bindings
    ] + [{"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}]
    fields = {"笔试链接": "https://example.com/test"}
    record = {"record_id": "rec123", "fields": {**fields, "编号": "1"}}
    read = httpx.Response(200, json={"code": 0, "data": {"record": record}})
    mock, calls = transport(metadata=metadata, read_response=read)
    with pytest.raises(RecruitmentDeliveryError, match="回读值") as exc:
        FeishuRecruitmentClient(mock).verify(fields, record_id="rec123")
    assert exc.value.record_id == "rec123"
    assert not any(r.method in ("POST", "PUT") and "/records" in r.url.path for r in calls)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, text="bad"),
        httpx.Response(200, json={"code": 0, "data": {}}),
    ],
)
def test_uncertain_write_is_never_retried(response):
    mock, calls = transport(write_response=response)
    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)
    assert result.value.unknown
    assert len([r for r in calls if r.url.path.endswith("/records")]) == 1


def test_readback_failure_retains_created_id():
    mock, _ = transport(read_response=httpx.Response(503))
    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)
    assert result.value.record_id == "rec123"
    assert result.value.unknown


def test_record_readback_uses_timeout_for_slow_bitable_endpoint(monkeypatch):
    import modules.integration.feishu.recruitment_client as recruitment_client

    original_client = httpx.Client

    def client_factory(*args, **kwargs):
        assert kwargs["timeout"] >= 30
        return original_client(*args, **kwargs)

    monkeypatch.setattr(recruitment_client.httpx, "Client", client_factory)
    mock, _ = transport()

    result = FeishuRecruitmentClient(mock).verify(FIELDS, record_id="rec123")

    assert result == {"record_id": "rec123", "external_number": "REQ-123"}


def test_update_targets_same_record():
    mock, calls = transport()
    FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, record_id="rec123")
    write = next(r for r in calls if r.method == "PUT")
    assert write.url.path.endswith("/records/rec123")
    assert "client_token" not in write.url.params


def test_removed_option_never_reaches_write():
    mock, calls = transport(metadata=[{**HR_FIELD, "property": {"options": []}}, SYNC_FIELD])
    with pytest.raises(RecruitmentDeliveryError, match="既有选项"):
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)
    assert not any(r.url.path.endswith("/records") for r in calls)


def test_update_cannot_write_business_fields():
    mock, _ = transport(
        metadata=[HR_FIELD, SYNC_FIELD, {"field_id": "fldGpqg331", "field_name": "年龄", "type": 1}]
    )
    with pytest.raises(RecruitmentDeliveryError, match="目标字段"):
        FeishuRecruitmentClient(mock).send({"年龄": "20"}, client_token=TOKEN, record_id="rec123")


def test_prepare_uses_current_field_names_and_frozen_hr(monkeypatch):
    monkeypatch.setattr(
        delivery,
        "_person",
        lambda *args, **kwargs: SimpleNamespace(person=SimpleNamespace(name="后来改名")),
    )
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: [HR_FIELD, SYNC_FIELD])
    assert (
        delivery.prepare_recruitment_delivery(
            {}, 1, update_only=True, hr_snapshot={"id": 1, "name": "张三", "employee_no": "E1"}
        )
        == FIELDS
    )


@pytest.mark.parametrize(
    ("single_type", "location_type", "location_value"),
    [(3, 4, ["线上", "驻场"]), (1, 1, "线上、驻场"), (15, 15, "线上、驻场")],
)
def test_create_and_verify_recruitment_field_variants(
    monkeypatch, single_type, location_type, location_value
):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    snapshot = {
        "form": {"written_test": "https://example.com/test"},
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "项目经理"},
        "position": {"name": "AI Agent 质量工程师"},
        "ownership": {"type": "PROJECT", "name": "cc"},
        "work_locations": [{"name": "线上"}, {"name": "驻场"}],
        "test_reviewers": [],
        "submitted_at": "2026-11-11T09:30:00+08:00",
    }
    values = {
        "department": "项目经理",
        "position": ["AI Agent 质量工程师"],
        "ownership": "cc",
        "work_locations": ["线上", "驻场"],
        "written_test": "https://example.com/test",
        "hr": "张三",
        "synchronized": "是",
    }
    types = {
        "department": single_type,
        "work_locations": location_type,
        "ownership": single_type,
        "written_test": 15,
    }
    metadata = []
    for key, field_id, expected_type in DEFINITIONS:
        actual_type = types.get(key, expected_type)
        field = {
            "field_id": field_id,
            "field_name": "当前" + key,
            "type": actual_type,
        }
        if actual_type in (3, 4):
            selected = values.get(key, [])
            selected = selected if isinstance(selected, list) else [selected]
            field["property"] = {"options": [{"name": value} for value in selected]}
        metadata.append(field)

    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: metadata)
    monkeypatch.setattr(
        delivery,
        "_person",
        lambda person_id, **kwargs: SimpleNamespace(
            user_id=f"u{person_id}", person=SimpleNamespace(name="张三")
        ),
    )

    result = delivery.prepare_recruitment_delivery(
        snapshot,
        3,
        hr_snapshot={"id": 3, "name": "张三", "employee_no": "E3"},
    )

    assert result["当前department"] == "项目经理"
    assert result["当前work_locations"] == location_value
    assert result["当前ownership"] == "cc"
    assert result["当前written_test"] == {
        "link": "https://example.com/test",
        "text": "https://example.com/test",
    }
    metadata.append({"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005})
    actual = {**result, "编号": "REQ-123"}
    if location_type == 4:
        actual["当前work_locations"] = ["驻场", "线上"]
    read = httpx.Response(
        200, json={"code": 0, "data": {"record": {"record_id": "rec123", "fields": actual}}}
    )
    mock, calls = transport(read_response=read)
    client = FeishuRecruitmentClient(mock)
    assert client.send(result, client_token=TOKEN) == client.verify(result, record_id="rec123")
    write = next(request for request in calls if request.url.path.endswith("/records"))
    assert json.loads(write.content)["fields"] == result


@pytest.mark.parametrize(
    ("field_id", "kind", "value", "error"),
    [
        ("fldS5TeF5t", 3, "未知选项", "option_mapping_missing"),
        ("fld74fnPMf", 4, ["线上", "未知选项"], "option_mapping_missing"),
        ("fldNKpXEOv", 3, "未知选项", "option_mapping_missing"),
        ("fldS5TeF5t", 4, ["线上"], "field_mapping_invalid"),
        ("fld74fnPMf", 3, "线上", "field_mapping_invalid"),
        ("fldNKpXEOv", 2, 1, "field_mapping_invalid"),
        ("fld74fnPMf", 1, ["线上"], "snapshot_invalid"),
    ],
)
def test_changed_recruitment_field_rejects_unapproved_values_before_write(
    field_id, kind, value, error
):
    field = {
        "field_id": field_id,
        "field_name": "招聘字段",
        "type": kind,
        "property": {"options": [{"name": "线上"}]},
    }
    number = {"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}
    mock, calls = transport(metadata=[field, number])
    with pytest.raises(RecruitmentDeliveryError) as exc:
        FeishuRecruitmentClient(mock).send({"招聘字段": value}, client_token=TOKEN)
    assert exc.value.code == error
    assert not any(r.url.path.endswith("/records") for r in calls)


def test_bad_tenant_blocks_before_identity_or_http(settings):
    settings.FEISHU_RECRUITMENT_TENANT_KEY = "other"
    with pytest.raises(RecruitmentDeliveryError, match="招聘回写租户"):
        delivery.prepare_recruitment_delivery({}, 1, update_only=True)


def test_live_tenant_mismatch_stops_before_metadata():
    calls = []

    def handle(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        return httpx.Response(200, json={"code": 0, "data": {"tenant": {"tenant_key": "wrong"}}})

    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(httpx.MockTransport(handle)).fields()
    assert result.value.code == "tenant_invalid"
    assert not any("bitable" in str(request.url) for request in calls)


def test_explicit_rejected_update_retains_id_and_is_known_failure():
    mock, _ = transport(write_response=httpx.Response(200, json={"code": 1254302}))
    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, record_id="rec123")
    assert result.value.record_id == "rec123"
    assert not result.value.unknown
    assert "1254302" in str(result.value)


def test_renamed_automatic_number_uses_field_id():
    metadata = [
        HR_FIELD,
        SYNC_FIELD,
        {"field_id": "fldU4ZpYnR", "field_name": "新版编号", "type": 1005},
    ]
    read = httpx.Response(
        200,
        json={
            "code": 0,
            "data": {"record": {"record_id": "rec123", "fields": {**FIELDS, "新版编号": "NEW-1"}}},
        },
    )
    mock, _ = transport(metadata=metadata, read_response=read)
    assert (
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN)["external_number"] == "NEW-1"
    )


def test_complete_create_maps_all_approved_fields(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    form = {
        "capability_direction": "AI",
        "project_overview": "https://example.com/概览",
        "priority": "高优-1级",
        "headcount": 3,
        "earliest_entry_date": "2026-11-11",
        "deadline": "2026-12-11",
        "employment_types": ["全职"],
        "age": "20岁以上",
        "currently_employed": "不限",
        "majors": ["不限"],
        "institution_levels": ["985"],
        "keywords": ["agent"],
        "gender": "不限",
        "job_hopping": "不限",
        "education": ["本科"],
        "experience": ["3-5 年", "3-5 年"],
        "written_test": "https://example.com/笔试",
        "test_answer": "答案文本",
        "byte_account": "马甲",
        "confidentiality": "L2",
        "network_security": "内网",
        "workplace_details": "驻场",
        "face_verification": "需要",
        "own_equipment": "电脑",
        "remarks": "其他要求",
    }
    snapshot = {
        "form": form,
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "智能产品方案部"},
        "position": {"name": "工程师"},
        "ownership": {"type": "DEPARTMENT", "name": "人才开发部"},
        "work_locations": [{"name": "线上"}],
        "test_reviewers": [{"id": 2}],
        "submitted_at": "2026-11-11T09:30:00+08:00",
    }
    values = {
        **form,
        "applicant": [{"id": "u1"}],
        "department": "AI产品与应用部",
        "position": ["工程师"],
        "ownership": "工程师",
        "work_locations": ["线上"],
        "test_reviewers": [{"id": "u2"}],
        "hr": "张三",
        "synchronized": "是",
        "submitted_at": snapshot["submitted_at"],
    }
    metadata = []
    for key, field_id, kind in DEFINITIONS:
        choices = values[key] if isinstance(values[key], list) else [values[key]]
        metadata.append(
            {
                "field_id": field_id,
                "field_name": "当前" + key,
                "type": kind,
                "property": {"options": [{"name": v} for v in choices]},
            }
        )
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: metadata)
    monkeypatch.setattr(
        delivery,
        "_person",
        lambda person_id, **kwargs: SimpleNamespace(
            user_id=f"u{person_id}", person=SimpleNamespace(name="张三")
        ),
    )
    result = delivery.prepare_recruitment_delivery(snapshot, 3)
    assert len(result) == 34
    assert result["当前applicant"] == [{"id": "u1"}]
    assert result["当前test_reviewers"] == [{"id": "u2"}]
    assert result["当前department"] == "AI产品与应用部"
    assert result["当前position"] == ["工程师"]
    assert result["当前ownership"] == "工程师"
    assert result["当前experience"] == ["3-5 年"]
    assert result["当前headcount"] == 3
    assert result["当前earliest_entry_date"] == 1794326400000
    assert result["当前project_overview"] == "https://example.com/概览"


def test_before_send_false_blocks_write_after_reads():
    mock, calls = transport()

    def stop():
        assert any(request.url.path.endswith("/fields") for request in calls)
        assert any(request.url.path.endswith("/tenant/query") for request in calls)
        return False

    with pytest.raises(RecruitmentDeliveryError) as result:
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, before_send=stop)
    assert result.value.code == "delivery_stopped"
    assert not result.value.unknown
    assert not any(request.url.path.endswith("/records") for request in calls)


def test_before_send_exception_propagates_without_write():
    mock, calls = transport()

    def fail():
        raise RuntimeError("eligibility check failed")

    with pytest.raises(RuntimeError, match="eligibility check failed"):
        FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, before_send=fail)
    assert not any(request.url.path.endswith("/records") for request in calls)


def test_before_send_runs_once_immediately_before_write():
    mock, calls = transport()
    callback_positions = []

    def allow():
        callback_positions.append(len(calls))
        return True

    FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, before_send=allow)
    assert len(callback_positions) == 1
    assert calls[callback_positions[0]].url.path.endswith("/records")
    assert calls[callback_positions[0]].method == "POST"


def test_persist_created_identity_before_any_readback():
    mock, calls = transport()
    persisted = []

    def persist(record_id):
        assert calls[-1].method == "POST"
        assert calls[-1].url.path.endswith("/records")
        persisted.append(record_id)

    result = FeishuRecruitmentClient(mock).send(FIELDS, client_token=TOKEN, on_written=persist)
    assert persisted == ["rec123"]
    assert result["record_id"] == "rec123"
    assert calls[-1].url.path.endswith("/records/rec123")


def test_prepare_291_operations_and_resubmit_clears_removed_fields(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    monkeypatch.setattr(
        delivery,
        "_person",
        lambda pid, frozen=None: SimpleNamespace(
            user_id=f"u{pid}", person=SimpleNamespace(name="张三")
        ),
    )
    meta = [
        {
            "field_id": field_id,
            "field_name": f"字段_{key}",
            "type": kind,
            "property": {
                "options": [
                    {"name": "否"},
                    {"name": "是"},
                    {"name": "驳回"},
                    {"name": "AI产品与应用部"},
                    {"name": "线上"},
                    {"name": "标注员"},
                    {"name": "项目A"},
                    {"name": "张三"},
                    {"name": "AI"},
                    {"name": "常规招聘"},
                    {"name": "全职"},
                    {"name": "不限"},
                    {"name": "L1"},
                ]
            },
        }
        for key, field_id, kind in DEFINITIONS
    ] + [{"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}]
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: meta)
    snapshot = {
        "form": {
            "capability_direction": "AI",
            "priority": "常规招聘",
            "headcount": 2,
            "earliest_entry_date": "2026-12-01",
            "deadline": "2026-12-31",
            "employment_types": ["全职"],
            "age": "不限",
            "currently_employed": "不限",
            "majors": ["不限"],
            "institution_levels": ["不限"],
            "keywords": ["不限"],
            "gender": "不限",
            "job_hopping": "不限",
            "education": ["不限"],
            "experience": ["不限"],
            "network_security": "",
            "byte_account": "",
        },
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "智能产品方案部"},
        "position": {"name": "标注员"},
        "ownership": {"type": "PROJECT", "name": "项目A"},
        "work_locations": [{"name": "线上"}],
        "test_reviewers": [],
        "submitted_at": "2026-12-01T09:00:00+08:00",
    }

    created = delivery.prepare_recruitment_delivery(snapshot, operation="CREATE")
    assert created["字段_synchronized"] == "否"
    assert "字段_hr" not in created
    assert created["字段_department"] == "AI产品与应用部"

    approved = delivery.prepare_recruitment_delivery(snapshot, operation="APPROVE")
    assert approved == {"字段_synchronized": "是"}

    rejected = delivery.prepare_recruitment_delivery(snapshot, operation="REJECT_FIELD")
    assert rejected == {"字段_synchronized": "驳回"}

    assigned = delivery.prepare_recruitment_delivery(
        snapshot, 3, operation="ASSIGN", hr_snapshot={"id": 3, "name": "张三"}
    )
    assert assigned == {"字段_hr": "张三"}

    reassigned = delivery.prepare_recruitment_delivery(
        snapshot, 3, operation="REASSIGN", hr_snapshot={"id": 3, "name": "张三"}
    )
    assert reassigned == {"字段_hr": "张三"}

    resubmitted = delivery.prepare_recruitment_delivery(snapshot, operation="RESUBMIT")
    assert resubmitted["字段_synchronized"] == "否"
    assert resubmitted["字段_network_security"] == ""
    assert resubmitted["字段_byte_account"] is None
    assert resubmitted["字段_test_reviewers"] == []

    # Resubmit send & verify allows clearing removed optional/conditional fields on same record
    read = httpx.Response(
        200,
        json={
            "code": 0,
            "data": {
                "record": {
                    "record_id": "rec123",
                    "fields": {
                        **resubmitted,
                        "字段_byte_account": None,
                        "编号": "REQ-1",
                    },
                }
            },
        },
    )
    mock, calls = transport(metadata=meta, read_response=read)
    outcome = FeishuRecruitmentClient(mock).send(
        resubmitted, client_token=TOKEN, record_id="rec123", allow_form_update=True
    )
    assert outcome == {"record_id": "rec123", "external_number": "REQ-1"}
    put_body = json.loads(next(r for r in calls if r.method == "PUT").content)["fields"]
    assert put_body["字段_byte_account"] is None
    assert put_body["字段_network_security"] == ""


def test_bitable_comment_posts_and_deduplicates_on_retry():
    comments_store = []

    def handle(request):
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/comments") and request.method == "POST":
            payload = json.loads(request.content)
            text = payload["reply_list"]["replies"][0]["content"]["elements"][0]["text_run"]["text"]
            cid = f"cmt-{len(comments_store) + 1}"
            comments_store.append(
                {
                    "comment_id": cid,
                    "reply_list": {
                        "replies": [
                            {
                                "content": {
                                    "elements": [{"type": "text_run", "text_run": {"text": text}}]
                                }
                            }
                        ]
                    },
                }
            )
            return httpx.Response(200, json={"code": 0, "data": {"comment_id": cid}})
        if request.url.path.endswith("/comments") and request.method == "GET":
            return httpx.Response(
                200, json={"code": 0, "data": {"items": comments_store, "has_more": False}}
            )
        pytest.fail(f"Unexpected request {request.method} {request.url}")

    client = FeishuRecruitmentClient(httpx.MockTransport(handle))
    written = []
    first = client.send_comment(
        record_id="rec123", comment_text="请补充人员要求", on_written=written.append
    )
    assert first == {"record_id": "rec123", "comment_id": "cmt-1"}
    assert written == ["cmt-1"]

    # Retry with check_existing=True or existing_comment_id recovers without posting duplicate
    dedup = client.send_comment(
        record_id="rec123", comment_text="请补充人员要求", check_existing=True
    )
    assert dedup == {"record_id": "rec123", "comment_id": "cmt-1"}
    assert len(comments_store) == 1


def test_prepare_auto_syncs_missing_options_for_position_and_ownership(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    monkeypatch.setattr(
        delivery,
        "_person",
        lambda pid, frozen=None: SimpleNamespace(
            user_id=f"u{pid}", person=SimpleNamespace(name="张三")
        ),
    )
    synced_calls = []

    def fake_ensure(self, field_meta, missing):
        synced_calls.append((field_meta["field_id"], list(missing)))
        prop = field_meta.get("property") or {}
        return {
            **field_meta,
            "property": {
                **prop,
                "options": [*(prop.get("options") or []), *[{"name": m} for m in missing]],
            },
        }

    monkeypatch.setattr(FeishuRecruitmentClient, "ensure_field_options", fake_ensure)
    meta = [
        {
            "field_id": field_id,
            "field_name": key,
            "type": kind,
            "property": {
                "options": [
                    {"name": "否"},
                    {"name": "开发部"},
                    {"name": "线上"},
                    {"name": "AI"},
                    {"name": "常规招聘"},
                    {"name": "全职"},
                    {"name": "不限"},
                ]
            },
        }
        for key, field_id, kind in DEFINITIONS
    ] + [{"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}]
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: meta)
    snapshot = {
        "form": {
            "capability_direction": "AI",
            "priority": "常规招聘",
            "headcount": 1,
            "earliest_entry_date": "2026-12-01",
            "deadline": "2026-12-31",
            "employment_types": ["全职"],
            "age": "不限",
            "currently_employed": "不限",
            "majors": ["不限"],
            "institution_levels": ["不限"],
            "keywords": ["不限"],
            "gender": "不限",
            "job_hopping": "不限",
            "education": ["不限"],
            "experience": ["不限"],
        },
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "开发部"},
        "position": {"name": "新建立职能岗"},
        "ownership": {"type": "DEPARTMENT", "name": "开发部"},
        "work_locations": [{"name": "线上"}],
        "test_reviewers": [],
        "submitted_at": "2026-12-01T09:00:00+08:00",
    }
    prepared = delivery.prepare_recruitment_delivery(
        snapshot, operation="CREATE", sync_options=True
    )
    assert prepared["position"] == ["新建立职能岗"]
    assert prepared["ownership"] == "新建立职能岗"
    assert ("fld5jGsFex", ["新建立职能岗"]) in synced_calls
    assert ("fldNKpXEOv", ["新建立职能岗"]) in synced_calls


def test_prepare_create_with_assigned_hr_sets_synchronized_yes(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    monkeypatch.setattr(
        delivery,
        "_person",
        lambda pid, frozen=None: SimpleNamespace(
            user_id=f"u{pid}", person=SimpleNamespace(name="张三")
        ),
    )
    meta = [
        {
            "field_id": field_id,
            "field_name": f"字段_{key}",
            "type": kind,
            "property": {
                "options": [
                    {"name": "否"},
                    {"name": "是"},
                    {"name": "AI产品与应用部"},
                    {"name": "线上"},
                    {"name": "标注员"},
                    {"name": "张三"},
                    {"name": "AI"},
                    {"name": "常规招聘"},
                    {"name": "全职"},
                    {"name": "不限"},
                ]
            },
        }
        for key, field_id, kind in DEFINITIONS
    ] + [{"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}]
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: meta)
    snapshot = {
        "form": {
            "capability_direction": "AI",
            "priority": "常规招聘",
            "headcount": 1,
            "earliest_entry_date": "2026-12-01",
            "deadline": "2026-12-31",
            "employment_types": ["全职"],
            "age": "不限",
            "currently_employed": "不限",
            "majors": ["不限"],
            "institution_levels": ["不限"],
            "keywords": ["不限"],
            "gender": "不限",
            "job_hopping": "不限",
            "education": ["不限"],
            "experience": ["不限"],
        },
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": "智能产品方案部"},
        "position": {"name": "标注员"},
        "ownership": {"type": "DEPARTMENT", "name": "智能产品方案部"},
        "work_locations": [{"name": "线上"}],
        "test_reviewers": [],
        "submitted_at": "2026-12-01T09:00:00+08:00",
    }
    prepared = delivery.prepare_recruitment_delivery(
        snapshot, 3, operation="CREATE", hr_snapshot={"id": 3, "name": "张三"}
    )
    assert prepared["字段_hr"] == "张三"
    assert prepared["字段_synchronized"] == "是"


def test_bitable_comment_isolates_records_and_skips_prior_known_ids():
    comments_store = []

    def handle(request):
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/comments") and request.method == "GET":
            return httpx.Response(
                200, json={"code": 0, "data": {"items": comments_store, "has_more": False}}
            )
        if request.url.path.endswith("/comments") and request.method == "POST":
            body = json.loads(request.content)
            cid = f"cmt-{len(comments_store) + 1}"
            comments_store.append(
                {
                    "comment_id": cid,
                    "anchor": body["anchor"],
                    "reply_list": body["reply_list"],
                }
            )
            return httpx.Response(200, json={"code": 0, "data": {"comment_id": cid}})
        raise AssertionError(f"Unexpected call {request.method} {request.url}")

    client = FeishuRecruitmentClient(httpx.MockTransport(handle))
    first = client.send_comment(record_id="recA", comment_text="请补充人员要求")
    assert first == {"record_id": "recA", "comment_id": "cmt-1"}
    second_record = client.send_comment(
        record_id="recB", comment_text="请补充人员要求", check_existing=True
    )
    assert second_record == {"record_id": "recB", "comment_id": "cmt-2"}
    round_two_same_record = client.send_comment(
        record_id="recB",
        comment_text="请补充人员要求",
        check_existing=True,
        known_comment_ids=["cmt-2"],
    )
    assert round_two_same_record == {"record_id": "recB", "comment_id": "cmt-3"}
    assert len(comments_store) == 3


def test_ensure_field_options_preserves_all_existing_ids_names_and_property_keys():
    put_payloads = []
    field_meta = {
        "field_id": "fldNKpXEOv",
        "field_name": "归属项目/岗位",
        "type": 3,
        "property": {
            "read_only_flag": True,
            "options_type": 0,
            "options": [
                {"id": "opt1", "name": "视频caption标注项目", "color": 2, "extra_attr": "keep"},
                {"id": "opt2", "name": "视频Caption标注项目", "color": 4},
                {"id": "opt3", "name": "中文语音评测", "color": 1},
                {"id": "opt4", "name": "中文语音评测 ", "color": 3},
                {"id": "opt_empty", "name": "   ", "color": 1},
            ],
        },
    }

    def handle(request):
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields") and request.method == "GET":
            return httpx.Response(
                200, json={"code": 0, "data": {"items": [field_meta], "has_more": False}}
            )
        if request.url.path.endswith("/fields/fldNKpXEOv") and request.method == "PUT":
            body = json.loads(request.content)
            put_payloads.append(body)
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "field": {
                            "field_id": "fldNKpXEOv",
                            "field_name": "归属项目/岗位",
                            "type": 3,
                            "property": body["property"],
                        }
                    },
                },
            )
        raise AssertionError(f"Unexpected call {request.method} {request.url}")

    updated = FeishuRecruitmentClient(httpx.MockTransport(handle)).ensure_field_options(
        field_meta, ["  新项目Alpha  ", "新项目alpha", "   "]
    )
    assert len(put_payloads) == 1
    sent = put_payloads[0]
    assert sent["field_name"] == "归属项目/岗位"
    assert sent["type"] == 3
    # 完整保留 property 除 options 外的已有属性
    assert sent["property"]["read_only_flag"] is True
    assert sent["property"]["options_type"] == 0
    # 100% 原样保留所有历史选项的 id/name/color 及自定义属性，仅追加新选项
    assert sent["property"]["options"] == [
        {"id": "opt1", "name": "视频caption标注项目", "color": 2, "extra_attr": "keep"},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 4},
        {"id": "opt3", "name": "中文语音评测", "color": 1},
        {"id": "opt4", "name": "中文语音评测 ", "color": 3},
        {"id": "opt_empty", "name": "   ", "color": 1},
        {"name": "新项目Alpha"},
    ]
    assert updated["property"] == sent["property"]


def test_upstream_rejection_exposes_sanitized_feishu_msg_and_logs(caplog):
    long_tail = "x" * 220
    field_meta = {
        "field_id": "fldNKpXEOv",
        "field_name": "归属项目/岗位",
        "type": 3,
        "property": {"options": [{"id": "opt1", "name": "既有项", "color": 0}]},
    }

    def handle(request):
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields") and request.method == "GET":
            return httpx.Response(
                200, json={"code": 0, "data": {"items": [field_meta], "has_more": False}}
            )
        if request.url.path.endswith("/fields/fldNKpXEOv") and request.method == "PUT":
            return httpx.Response(
                400,
                json={
                    "code": 1254082,
                    "msg": (
                        f"SingleSelectFieldPropertyError\nBearer topsecret123 detail {long_tail}"
                    ),
                },
            )
        raise AssertionError(f"Unexpected call {request.method} {request.url}")

    with (
        caplog.at_level("WARNING", logger="modules.integration.feishu.recruitment_client"),
        pytest.raises(RecruitmentDeliveryError) as exc_info,
    ):
        FeishuRecruitmentClient(httpx.MockTransport(handle)).ensure_field_options(
            field_meta, ["新增项"]
        )
    err = exc_info.value
    assert err.code == "option_sync_failed"
    assert "1254082" in err.message
    assert "SingleSelectFieldPropertyError" in err.message
    assert "topsecret123" not in err.message
    assert "[REDACTED]" in err.message
    assert "\n" not in err.message
    # msg 截断在 160 字符以内
    detail_part = err.message.split("（", 1)[1].rsplit("）", 1)[0]
    assert len(detail_part) <= 160
    assert any(
        "1254082" in rec.message and "SingleSelectFieldPropertyError" in rec.message
        for rec in caplog.records
    )


def test_prepare_reuses_unique_strip_casefold_option_without_syncing(monkeypatch):
    from modules.integration.feishu.recruitment_fields import FIELDS as DEFINITIONS

    monkeypatch.setattr(
        delivery,
        "_person",
        lambda pid, frozen=None: SimpleNamespace(
            user_id=f"u{pid}", person=SimpleNamespace(name="张三")
        ),
    )
    ensure_called = []

    def fail_if_called(self, field_meta, missing):
        ensure_called.append((field_meta["field_id"], list(missing)))
        raise AssertionError(
            f"Should not call ensure_field_options: {field_meta['field_id']} {missing}"
        )

    monkeypatch.setattr(FeishuRecruitmentClient, "ensure_field_options", fail_if_called)

    def _options_for(field_id):
        if field_id == "fldNKpXEOv":
            return [{"id": "opt_own", "name": "AI-Project Alpha", "color": 1}]
        if field_id == "fld5jGsFex":
            return [{"id": "opt_pos", "name": "QA Lead", "color": 2}]
        return [
            {"name": "否"},
            {"name": "开发部"},
            {"name": "线上"},
            {"name": "AI"},
            {"name": "常规招聘"},
            {"name": "全职"},
            {"name": "不限"},
        ]

    meta = [
        {
            "field_id": field_id,
            "field_name": key,
            "type": kind,
            "property": {"options": _options_for(field_id)},
        }
        for key, field_id, kind in DEFINITIONS
    ] + [{"field_id": "fldU4ZpYnR", "field_name": "编号", "type": 1005}]
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: meta)
    snapshot = {
        "form": {
            "capability_direction": "ai ",
            "priority": "常规招聘",
            "headcount": 1,
            "earliest_entry_date": "2026-12-01",
            "deadline": "2026-12-31",
            "employment_types": ["全职"],
            "age": "不限",
            "currently_employed": "不限",
            "majors": ["不限"],
            "institution_levels": ["不限"],
            "keywords": ["不限"],
            "gender": "不限",
            "job_hopping": "不限",
            "education": ["不限"],
            "experience": ["不限"],
        },
        "applicant": {"id": 1, "employee_no": "E1"},
        "department": {"name": " 开发部 "},
        "position": {"name": "  qa lead  "},
        "ownership": {"type": "PROJECT", "name": "  ai-project alpha  "},
        "work_locations": [{"name": " 线上 "}],
        "test_reviewers": [],
        "submitted_at": "2026-12-01T09:00:00+08:00",
    }
    prepared = delivery.prepare_recruitment_delivery(
        snapshot, operation="CREATE", sync_options=True
    )
    assert ensure_called == []
    assert prepared["ownership"] == "AI-Project Alpha"
    assert prepared["position"] == ["QA Lead"]
    assert prepared["department"] == "开发部"
    assert prepared["capability_direction"] == "AI"
    assert prepared["work_locations"] == ["线上"]

    # 若飞书已有多个仅大小写不同的重名选项，按 strip().casefold() 非唯一命中，不盲目猜选
    meta_ambiguous = [
        (
            {
                **item,
                "property": {"options": [{"name": "Beta"}, {"name": "beta"}]},
            }
            if item["field_id"] == "fldNKpXEOv"
            else item
        )
        for item in meta
    ]
    monkeypatch.setattr(FeishuRecruitmentClient, "fields", lambda self: meta_ambiguous)
    snapshot_ambiguous = {
        **snapshot,
        "ownership": {"type": "PROJECT", "name": "BETA"},
    }
    with pytest.raises(RecruitmentDeliveryError) as exc_ambig:
        delivery.prepare_recruitment_delivery(
            snapshot_ambiguous, operation="CREATE", sync_options=False
        )
    assert exc_ambig.value.code == "option_mapping_missing"


def test_append_only_guard_blocks_put_when_existing_option_id_dropped_or_renamed(monkeypatch):
    from modules.integration.feishu import recruitment_client as rc_mod

    existing = [
        {"id": "opt1", "name": "视频caption标注项目", "color": 1},
        {"id": "opt2", "name": "视频Caption标注项目", "color": 2},
    ]

    # 1) 直接校验：丢失旧 id（即使总长度变大）必须抛 option_sync_failed
    with pytest.raises(RecruitmentDeliveryError) as missing_id_exc:
        rc_mod._assert_select_options_append_only(
            existing,
            [
                {"id": "opt1", "name": "视频caption标注项目", "color": 1},
                {"name": "新项1"},
                {"name": "新项2"},
            ],
            error_cls=RecruitmentDeliveryError,
            field_label="测试字段",
        )
    assert missing_id_exc.value.code == "option_sync_failed"
    assert "opt2" in missing_id_exc.value.message

    # 2) 直接校验：旧 id 被改名必须抛 option_sync_failed
    with pytest.raises(RecruitmentDeliveryError) as renamed_exc:
        rc_mod._assert_select_options_append_only(
            existing,
            [
                {"id": "opt1", "name": "视频caption标注项目", "color": 1},
                {"id": "opt2", "name": "视频Caption标注项目_改名", "color": 2},
                {"name": "新项1"},
            ],
            error_cls=RecruitmentDeliveryError,
            field_label="测试字段",
        )
    assert renamed_exc.value.code == "option_sync_failed"

    # 3) 端到端校验：ensure_field_options 构造异常缩水列表时直接阻断，发出 0 次 HTTP PUT
    put_calls = []
    field_meta = {
        "field_id": "fld5jGsFex",
        "field_name": "岗位名称",
        "type": 4,
        "property": {"options": list(existing)},
    }

    def handle(request):
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields") and request.method == "GET":
            return httpx.Response(
                200, json={"code": 0, "data": {"items": [field_meta], "has_more": False}}
            )
        if request.method == "PUT":
            put_calls.append(request)
            pytest.fail("PUT must be blocked by fail-closed append-only guard")
        raise AssertionError(f"Unexpected call {request.method} {request.url}")

    # 模拟异常清洗逻辑丢弃 opt2
    monkeypatch.setattr(
        rc_mod,
        "_clean_select_options",
        lambda orig, missing: ([orig[0], {"name": "新项1"}, {"name": "新项2"}], 2),
    )
    with pytest.raises(RecruitmentDeliveryError) as guard_exc:
        FeishuRecruitmentClient(httpx.MockTransport(handle)).ensure_field_options(
            field_meta, ["新项1"]
        )
    assert guard_exc.value.code == "option_sync_failed"
    assert put_calls == []


def test_ensure_field_options_refetches_inside_lock_and_skips_put_if_already_added():
    stale_meta = {
        "field_id": "fld5jGsFex",
        "field_name": "岗位名称",
        "type": 4,
        "property": {
            "options_type": 0,
            "options": [{"id": "opt_a", "name": "选项A", "color": 1}],
        },
    }
    remote_state = {
        "options": [
            {"id": "opt_a", "name": "选项A", "color": 1},
            {"id": "opt_b", "name": "选项B", "color": 2},
        ]
    }
    put_payloads = []
    get_fields_calls = 0

    def handle(request):
        nonlocal get_fields_calls
        if "tenant_access_token" in str(request.url):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "token"})
        if request.url.path.endswith("/tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "tenant"}}}
            )
        if request.url.path.endswith("/fields") and request.method == "GET":
            get_fields_calls += 1
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "items": [
                            {
                                "field_id": "fld5jGsFex",
                                "field_name": "岗位名称",
                                "type": 4,
                                "property": {
                                    "options_type": 0,
                                    "custom_flag": "keep_me",
                                    "options": list(remote_state["options"]),
                                },
                            }
                        ],
                        "has_more": False,
                    },
                },
            )
        if request.url.path.endswith("/fields/fld5jGsFex") and request.method == "PUT":
            body = json.loads(request.content)
            put_payloads.append(body)
            remote_state["options"] = list(body["property"]["options"])
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "field": {
                            "field_id": "fld5jGsFex",
                            "field_name": "岗位名称",
                            "type": 4,
                            "property": body["property"],
                        }
                    },
                },
            )
        raise AssertionError(f"Unexpected call {request.method} {request.url}")

    client = FeishuRecruitmentClient(httpx.MockTransport(handle))

    # 1) 快速路径：stale_meta 已包含「选项A」，不发 GET/PUT
    fast_res = client.ensure_field_options(stale_meta, ["选项A"])
    assert fast_res["property"]["options_type"] == 0
    assert get_fields_calls == 0
    assert put_payloads == []

    # 2) 传入过期 stale_meta（缺 B）追加 C -> 锁内重拉拿到 B，PUT 同时保留 A、B 与新 C
    updated = client.ensure_field_options(stale_meta, ["选项C"])
    assert get_fields_calls == 1
    assert len(put_payloads) == 1
    assert put_payloads[0]["property"]["custom_flag"] == "keep_me"
    assert put_payloads[0]["property"]["options"] == [
        {"id": "opt_a", "name": "选项A", "color": 1},
        {"id": "opt_b", "name": "选项B", "color": 2},
        {"name": "选项C"},
    ]
    assert updated["property"]["options"] == put_payloads[0]["property"]["options"]

    # 3) 再次传入过期 stale_meta（不含 C），锁内重拉发现 C 已存在 -> 跳过 PUT（0 新增写请求）
    res_skip = client.ensure_field_options(stale_meta, ["选项C"])
    assert get_fields_calls == 2
    assert len(put_payloads) == 1
    assert [opt["name"] for opt in res_skip["property"]["options"]] == ["选项A", "选项B", "选项C"]
