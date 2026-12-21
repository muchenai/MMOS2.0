import json

import httpx
import pytest

from modules.integration import services
from modules.integration.feishu.candidate_reader import CANDIDATE_TYPES
from modules.integration.use_cases.candidate_sync_config import current_candidate_sync_config

from .test_candidate_sync import verified_configuration as verified_configuration


def test_training_write_uses_only_confirmed_candidate_fields_and_preserves_zero(
    verified_configuration,
):
    verified_configuration.FEISHU_TRAINING_WRITE_ENABLED = True
    config = current_candidate_sync_config()
    writes = []

    def endpoint(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if path.endswith("tenant/query"):
            data = {"tenant": {"tenant_key": "test-tenant"}}
        elif path.endswith("/fields"):
            data = {
                "items": [
                    {"field_id": f"fld-{key}", "field_name": key, "type": value}
                    for key, value in CANDIDATE_TYPES.items()
                ],
                "has_more": False,
            }
        else:
            assert request.method == "PUT" and path.endswith("/records/recCandidate")
            writes.append(json.loads(request.content))
            data = {"record": {"record_id": "recCandidate"}}
        return httpx.Response(200, json={"code": 0, "data": data})

    services.write_candidate_training_source(
        config.source,
        "recCandidate",
        {"first_day_status": "淘汰", "training_result": "淘汰", "source_subsidy_days": "0"},
        transport=httpx.MockTransport(endpoint),
    )
    assert writes == [
        {
            "fields": {
                "first_day_status": "淘汰",
                "training_result": "淘汰",
                "source_subsidy_days": 0,
            }
        }
    ]
    services.write_candidate_training_source(
        config.source,
        "recCandidate",
        {"first_day_status": "培训中", "source_checkout_status": "已签退"},
        transport=httpx.MockTransport(endpoint),
    )
    assert writes[-1] == {
        "fields": {
            "first_day_status": "培训中",
            "source_checkout_status": "已签退",
        }
    }
    with pytest.raises(ValueError, match="training_mapping_unavailable"):
        services.write_candidate_training_source(
            config.source,
            "recCandidate",
            {"source_checkout_status": "未签退"},
            transport=httpx.MockTransport(endpoint),
        )
    verified_configuration.FEISHU_TRAINING_WRITE_ENABLED = False
    with pytest.raises(ValueError, match="training_write_disabled"):
        services.write_candidate_training_source(
            config.source,
            "recCandidate",
            {"first_day_status": "培训中"},
            transport=httpx.MockTransport(endpoint),
        )


def test_newcomer_oauth_reads_stable_subject_without_employee_directory(settings):
    settings.FEISHU_CLIENT_ID = "checkout-app"
    settings.FEISHU_CLIENT_SECRET = "synthetic"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["checkout-tenant"]
    paths = []

    def endpoint(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/oauth/token"):
            assert (
                json.loads(request.content)["redirect_uri"]
                == "https://erp.example/api/v1/hr/training-checkout/oauth/callback"
            )
            return httpx.Response(200, json={"code": 0, "access_token": "synthetic"})
        assert request.url.path.endswith("/user_info")
        return httpx.Response(
            200,
            json={"code": 0, "data": {"tenant_key": "checkout-tenant", "open_id": "ou_newcomer"}},
        )

    result = services.fetch_training_checkout_identity(
        "code",
        "verifier",
        "https://erp.example/api/v1/hr/training-checkout/oauth/callback",
        transport=httpx.MockTransport(endpoint),
    )
    assert result == {
        "app_id": "checkout-app",
        "tenant_key": "checkout-tenant",
        "open_id": "ou_newcomer",
    }
    assert len(paths) == 2
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["another-tenant"]
    with pytest.raises(ValueError):
        services.fetch_training_checkout_identity(
            "code",
            "verifier",
            "https://erp.example/api/v1/hr/training-checkout/oauth/callback",
            transport=httpx.MockTransport(endpoint),
        )


def test_recruitment_bot_uses_chat_id_and_stable_message_key(settings):
    settings.FEISHU_TRAINING_NOTIFICATIONS_ENABLED = True
    settings.FEISHU_TRAINING_RECRUITMENT_CHAT_ID = "oc_recruitment"
    settings.FEISHU_HR_APP_ID = "hr-bot"
    settings.FEISHU_HR_APP_SECRET = "synthetic"
    payloads = []

    def endpoint(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        assert request.url.params["receive_id_type"] == "chat_id"
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_synthetic"}})

    for _ in range(2):
        assert (
            services.send_training_notification(
                kind="recruitment",
                person_id=None,
                text="姓名 新人 | 需求项目 项目 | 项目负责人 PM | 招聘联络人 HR | 应聘岗位 工程师",
                message_key="recruitment:2026-11-27",
                transport=httpx.MockTransport(endpoint),
            )
            == "om_synthetic"
        )
    assert payloads[0]["receive_id"] == "oc_recruitment"
    assert payloads[0]["uuid"] == payloads[1]["uuid"]


def test_training_write_distinguishes_mapping_mismatch_from_upstream_failure(
    verified_configuration,
):
    verified_configuration.FEISHU_TRAINING_WRITE_ENABLED = True
    config = current_candidate_sync_config()

    def _base_fields():
        return {
            "items": [
                {"field_id": f"fld-{key}", "field_name": key, "type": value}
                for key, value in CANDIDATE_TYPES.items()
            ],
            "has_more": False,
        }

    # 1. Upstream PUT HTTP 400 / deleted record -> training_source_unavailable (bounded retry).
    def put_rejected(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if path.endswith("tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "test-tenant"}}}
            )
        if path.endswith("/fields"):
            return httpx.Response(200, json={"code": 0, "data": _base_fields()})
        return httpx.Response(400, json={"code": 1254043, "msg": "RecordIdNotFound"})

    with pytest.raises(ValueError, match="training_source_unavailable"):
        services.write_candidate_training_source(
            config.source,
            "recMissing",
            {"first_day_status": "培训中"},
            transport=httpx.MockTransport(put_rejected),
        )

    # 2. Upstream fields() HTTP 503 -> training_source_unavailable.
    def fields_unavailable(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if path.endswith("tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "test-tenant"}}}
            )
        return httpx.Response(503, json={"code": 999, "msg": "temporarily unavailable"})

    with pytest.raises(ValueError, match="training_source_unavailable"):
        services.write_candidate_training_source(
            config.source,
            "recCandidate",
            {"first_day_status": "培训中"},
            transport=httpx.MockTransport(fields_unavailable),
        )

    # 3. Genuine field metadata mismatch -> training_mapping_unavailable.
    def mapping_changed(request):
        path = request.url.path
        if path.endswith("tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "synthetic"})
        if path.endswith("tenant/query"):
            return httpx.Response(
                200, json={"code": 0, "data": {"tenant": {"tenant_key": "test-tenant"}}}
            )
        bad_fields = _base_fields()
        bad_fields["items"] = [
            item for item in bad_fields["items"] if item["field_id"] != "fld-first_day_status"
        ]
        return httpx.Response(200, json={"code": 0, "data": bad_fields})

    with pytest.raises(ValueError, match="training_mapping_unavailable"):
        services.write_candidate_training_source(
            config.source,
            "recCandidate",
            {"first_day_status": "培训中"},
            transport=httpx.MockTransport(mapping_changed),
        )
