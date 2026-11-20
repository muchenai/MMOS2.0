import json
from datetime import UTC, datetime

import httpx
import pytest

from modules.integration.use_cases.onboarding_candidate_preflight import (
    check_onboarding_candidate_source,
)


def test_candidate_preflight_uses_beijing_day_and_keeps_duplicates_for_review(settings):
    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["verified-tenant"]
    settings.FEISHU_ONBOARDING_CANDIDATE_SOURCE = {
        "tenant_key": "verified-tenant",
        "base_id": "base",
        "table_id": "table",
        "view_id": "view",
        "fields": {
            "recruitment_number": "number",
            "arrival_date": "arrival",
            "role": "role",
            "first_day_status": "status",
        },
    }
    boundary = datetime(2026, 11, 16, 16, tzinfo=UTC)
    timestamp = int(boundary.timestamp() * 1000)
    fields = [
        {"field_id": "number", "field_name": "招聘入职编号", "type": 1},
        {"field_id": "arrival", "field_name": "人员到岗日期", "type": 5},
        {
            "field_id": "role",
            "field_name": "应聘岗位",
            "type": 3,
            "property": {"options": [{"name": "工程师"}, {"name": "兼职"}]},
        },
        {"field_id": "status", "field_name": "第一天状态", "type": 3},
    ]

    def row(key, *, number=None, arrival=timestamp, role="工程师", status="培训中"):
        return {
            "record_id": key,
            "fields": {
                "招聘入职编号": number,
                "人员到岗日期": arrival,
                "第一天状态": status,
                "应聘岗位": role,
            },
        }

    rows = [
        row("rec1", number=[{"type": "text", "text": "001"}]),
        row("rec2", number="001"),
        row("rec3"),
        row("rec4", role="兼职", number="002"),
        row("rec5", role=None, number="003"),
        row("rec6", arrival=timestamp - 1, number="004"),
        row("rec7", status="通过", number="005"),
    ]
    tenant = "verified-tenant"

    def read(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            assert json.loads(request.content)["app_id"] == "sample-hr"
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "sample-token"})
        if request.url.path.endswith("/tenant/query"):
            data = {"tenant": {"tenant_key": tenant}}
        elif request.url.path.endswith("/fields"):
            assert request.url.params["view_id"] == "view"
            data = {"items": fields, "has_more": False}
        else:
            assert request.url.path.endswith("/records/search")
            assert json.loads(request.content) == {
                "view_id": "view",
                "field_names": [field["field_name"] for field in fields],
            }
            data = {"items": rows, "has_more": False}
        return httpx.Response(200, json={"code": 0, "data": data})

    transport = httpx.MockTransport(read)
    assert check_onboarding_candidate_source(transport=transport, started_at=boundary) == {
        "state": "validated",
        "business_date": "2026-11-17",
        "records": 7,
        "eligible": 5,
        "internal": 3,
        "external": 1,
        "needs_review": 1,
        "missing_numbers": 1,
        "duplicate_numbers_in_view": 1,
    }
    tenant = "other-tenant"
    with pytest.raises(ValueError, match="candidate_tenant_invalid"):
        check_onboarding_candidate_source(transport=transport, started_at=boundary)
