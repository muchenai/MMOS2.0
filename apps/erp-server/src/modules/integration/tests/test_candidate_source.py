import json
from hashlib import sha256

import httpx
import pytest

from modules.integration import services
from modules.integration.feishu.candidate_reader import CANDIDATE_TYPES
from modules.integration.use_cases.candidate_sync_config import current_candidate_sync_config


@pytest.fixture
def configured(settings):
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "test-only"
    settings.FEISHU_CANDIDATE_SYNC_SOURCE = {
        "tenant_key": "test-tenant",
        "base_id": "base-test",
        "table_id": "table-test",
        "fields": {key: "fld-" + key for key in CANDIDATE_TYPES},
        "internal_roles": ["工程师"],
        "mapping_version": 2,
    }
    return current_candidate_sync_config()


def transport(calls):
    def endpoint(request):
        path = request.url.path
        calls.append((request.method, path))
        if path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        if path.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": "test-tenant"}}
        elif path.endswith("/fields"):
            data = {
                "has_more": False,
                "items": [
                    {
                        "field_id": "fld-" + key,
                        "field_name": key,
                        "type": kind,
                        "property": {
                            "options": [
                                {"name": value}
                                for value in ["兼职", "工程师", "培训中", "全职", "兼职劳务"]
                            ]
                        },
                    }
                    for key, kind in CANDIDATE_TYPES.items()
                ],
            }
        elif path.endswith("/batch_get"):
            assert json.loads(request.content)["record_ids"] == ["rec-history"]
            data = {
                "records": [
                    {
                        "record_id": "rec-history",
                        "fields": {
                            "name": "测试候选人",
                            "school": "测试大学",
                            "first_day_status": "通过",
                            "resume_attachment": [
                                {
                                    "file_token": "file-test",
                                    "name": "resume.pdf",
                                    "type": "pdf",
                                    "size": 4,
                                }
                            ],
                        },
                    }
                ]
            }
        else:
            assert path.endswith("/file-test/download")
            extra = json.loads(request.url.params["extra"])
            assert extra["bitablePerm"]["attachments"] == {
                "fld-resume_attachment": {"rec-history": ["file-test"]}
            }
            return httpx.Response(200, content=b"test")
        return httpx.Response(200, json={"code": 0, "data": data})

    return httpx.MockTransport(endpoint)


def test_known_historical_record_uses_one_record_read(configured):
    calls = []
    result = services.read_candidate_source(
        configured.source, "rec-history", transport=transport(calls)
    )
    assert result["snapshot"]["school"] == "测试大学"
    assert result["snapshot"]["first_day_status"] == "通过"
    assert len(result["snapshot"]) == 66
    assert len([path for _, path in calls if path.endswith("/batch_get")]) == 1
    assert all("/search" not in path for _, path in calls)


def test_source_identity_is_checked_before_read_and_attachment_uses_source_context(configured):
    calls = []
    with pytest.raises(ValueError, match="candidate_configuration_changed"):
        services.read_candidate_source("other-source", "rec-history", transport=transport(calls))
    assert not calls
    key = sha256(b"file-test").hexdigest()
    file = services.read_candidate_attachment(
        configured.source, "rec-history", "resume_attachment", key, transport=transport(calls)
    )
    assert file == {"content": b"test", "name": "resume.pdf"}
    with pytest.raises(ValueError, match="candidate_attachment_unavailable"):
        services.read_candidate_attachment(
            configured.source, "rec-history", "resume_attachment", "a" * 64, transport=transport([])
        )


def test_schema_cache_reuses_fields_and_clears_when_reset(configured):
    services.clear_candidate_schema_cache()
    calls = []
    first = services.read_candidate_source(
        configured.source, "rec-history", transport=transport(calls), use_schema_cache=True
    )
    second = services.read_candidate_source(
        configured.source, "rec-history", transport=transport(calls), use_schema_cache=True
    )
    assert first["snapshot"]["school"] == "测试大学"
    assert second["snapshot"]["school"] == "测试大学"
    assert len([path for _, path in calls if path.endswith("/fields")]) == 1
    assert len([path for _, path in calls if path.endswith("/batch_get")]) == 2

    services.clear_candidate_schema_cache()
    services.read_candidate_source(
        configured.source, "rec-history", transport=transport(calls), use_schema_cache=True
    )
    assert len([path for _, path in calls if path.endswith("/fields")]) == 2


def test_live_read_timeout_degrades_to_candidate_source_unavailable(configured):
    services.clear_candidate_schema_cache()
    base_transport = transport([])

    def timeout_handler(request):
        if request.url.path.endswith("/batch_get"):
            raise httpx.ReadTimeout("timed out", request=request)
        return base_transport.handle_request(request)

    with pytest.raises(ValueError, match="candidate_source_unavailable"):
        services.read_candidate_source(
            configured.source,
            "rec-history",
            transport=httpx.MockTransport(timeout_handler),
            timeout=0.5,
        )
