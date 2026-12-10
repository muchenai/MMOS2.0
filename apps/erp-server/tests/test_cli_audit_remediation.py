"""Requirement-asserting regression tests for the MMOS CLI independent audit remediation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.cli_helpers import rehydrate_params
from modules.assistant.plans import projection
from modules.assistant.registry import (
    RESTRICTED_READ_SCOPES,
    all_command_specs,
    validate_registry_integrity,
)
from modules.assistant.services import command_manifest

pytest_plugins = ["tests.test_cli_auth"]


def _spec_by_id():
    return all_command_specs()


def test_registry_integrity_and_restricted_read_scope_isolation():
    validate_registry_integrity()
    doc = command_manifest()
    presets = {preset["name"]: set(preset["scopes"]) for preset in doc["scope_presets"]}
    expected_restricted = {
        "hr:bank-account:read",
        "hr:candidate:attachment:read",
        "hr:person:attachment:read",
        "hr:onboarding-material:sensitive:read",
        "hr:contract:original:read",
        "hr:renewal:original:read",
        "part-time-settlement:identity:read",
        "bank-import:source:read",
        "integration:finance-approval:attachment:read",
        "integration:project-incentive:attachment:read",
        "iam:authorization:preview",
    }
    assert expected_restricted.issubset(RESTRICTED_READ_SCOPES)
    for preset_name, scopes in presets.items():
        if preset_name == "all:read" or preset_name.endswith(":read-all"):
            leaked = scopes & expected_restricted
            assert not leaked, f"Preset {preset_name} leaked restricted scopes: {leaked}"

    specs = _spec_by_id()
    assert specs["part-time-settlement.line.remark"].scope == "part-time-settlement:identity:read"
    assert (
        specs["part-time-settlement.history.confirmation"].scope
        == "part-time-settlement:identity:read"
    )
    assert specs["hr.onboarding-contract.pdf"].scope == "hr:contract:original:read"
    assert specs["hr.onboarding-contract.export"].scope == "hr:contract:original:read"
    assert specs["hr.historical-contract.pdf"].scope == "hr:contract:original:read"
    assert specs["hr.historical-contract.export"].scope == "hr:contract:original:read"
    assert specs["hr.renewal.pdf"].scope == "hr:renewal:original:read"
    assert (
        specs["integration.finance-approval.attachment.download"].scope
        == "integration:finance-approval:attachment:read"
    )
    assert (
        specs["integration.project-incentive.attachment.download"].scope
        == "integration:project-incentive:attachment:read"
    )
    assert (
        specs["integration.project-incentive.attachment.preview"].scope
        == "integration:project-incentive:attachment:read"
    )
    assert specs["iam.authorization.preview"].scope == "iam:authorization:preview"
    assert specs["iam.authorization.delete-preview"].scope == "iam:authorization:preview"
    assert specs["org.calendar.annual.preview"].risk == "write"


def test_retired_and_local_debug_commands_are_not_enabled():
    specs = _spec_by_id()
    disabled_ids = (
        "project.create",
        "quotation.signing.confirm",
        "acceptance.group.approve",
        "hr.candidate.confirmations.list",
        "hr.candidate.confirmations.confirm",
        "hr.candidate.copy-supplement",
        "hr.onboarding.registration-options",
        "hr.onboarding.register",
        "integration.feishu.outing-approvals.preview",
        "integration.feishu.outing-approvals.local-submissions.create",
    )
    for cmd_id in disabled_ids:
        assert specs[cmd_id].availability == "not_enabled", f"{cmd_id} must be not_enabled"


def test_promoted_session_and_async_job_classifications():
    specs = _spec_by_id()
    session_ids = (
        "org.company.update",
        "org.department.update",
        "org.position.update",
        "org.calendar.batch-save",
        "hr.onboarding.company-account.request",
        "hr.onboarding-material.offer-sources.sync",
        "hr.onboarding-material.profile-corrections.create",
        "hr.candidate.project-assessment.submit",
        "hr.candidate.training.action",
        "integration.contract-source.sync",
        "integration.candidate-sync.create",
        "integration.feishu.approval-execution.retry",
    )
    for cmd_id in session_ids:
        assert specs[cmd_id].confirmation_mode == "session", f"{cmd_id} must require session"

    async_job_ids = (
        "hr.recruitment-request.retry",
        "hr.candidate.training-writeback.retry",
        "hr.renewal.signing",
        "hr.renewal.confirmer.assign",
        "hr.person.feishu-source.attachments.backfill",
        "hr.work-experience.backfill",
        "integration.feishu.directory.batches.create",
        "integration.feishu.directory.batches.confirm",
        "integration.feishu.approvals.attendance-backfill",
        "integration.feishu.approval-execution.retry",
        "integration.feishu.outing-approvals.retry-read",
        "integration.feishu.outing-approvals.requests.submit",
    )
    for cmd_id in async_job_ids:
        assert specs[cmd_id].async_mode == "job", f"{cmd_id} must declare async_mode=job"


def test_nested_money_schemas_reject_binary_floats():
    specs = _spec_by_id()
    with pytest.raises(ValidationError):
        specs["quotation.amendment.preview"].input_schema.model_validate(
            {
                "project_id": 1,
                "version": 1,
                "pricing_method": "计件",
                "unit_price": "10.00",
                "reason": "test",
                "history": [{"batch_id": 1, "target_amount": 12.34}],
            }
        )
    valid_amend = specs["quotation.amendment.preview"].input_schema.model_validate(
        {
            "project_id": 1,
            "version": 1,
            "pricing_method": "计件",
            "unit_price": "10.00",
            "reason": "test",
            "history": [{"batch_id": 1, "target_amount": "12.34"}],
        }
    )
    assert valid_amend.history[0].target_amount == Decimal("12.34")

    with pytest.raises(ValidationError):
        specs["subproject.application.save"].input_schema.model_validate(
            {
                "parent_id": 1,
                "parent_version": 1,
                "inheritance_token": "tok",
                "quotation": {"pricing_method": "计件", "unit_price": 9.99},
            }
        )


def test_approval_recruitment_kind_and_review_specs():
    from modules.approval import cli_sensitive as approval_cli_sensitive

    specs = _spec_by_id()
    assert approval_cli_sensitive.EXTENDED_KINDS["recruitment-request"][0] == "RECRUITMENT_REQUEST"
    for kind_cfg in approval_cli_sensitive.EXTENDED_KINDS.values():
        assert kind_cfg[1], "Every extended approval kind must specify a non-empty object_type"
    for cmd_id, spec in specs.items():
        if cmd_id.startswith("approval.") and (
            cmd_id.endswith(".approve") or cmd_id.endswith(".return")
        ):
            assert spec.idempotency_key_schema is not None


def test_plan_projection_redacts_sensitive_params_and_rehydrate_preserves_unset():
    from modules.hr.cli_people import MonthlyCostLabelSaveCliInput, PersonUpdateCliInput

    fake_plan = MagicMock()
    fake_plan.pk = uuid4()
    fake_plan.command_id = "hr.renewal.manual-complete"
    fake_plan.operation_revision = "1"
    fake_plan.status = "PENDING"
    fake_plan.expires_at = MagicMock(isoformat=lambda: "2026-12-10T12:00:00+00:00")
    fake_plan.canonical_params = {
        "renewal_id": 1,
        "salary_amount": "25000.00",
        "nested": {"identity_number": "110101199001011234", "account_number": "62220001"},
        "taxpayer_id": "91110000MA0000000X",
        "daily_cost": "800.00",
    }
    fake_plan.bindings = {"renewal_id": 1}
    fake_plan.impact = {"renewal_id": 1}

    projected = projection(fake_plan)
    assert projected["params"]["salary_amount"] == "***"
    assert projected["params"]["nested"]["identity_number"] == "***"
    assert projected["params"]["nested"]["account_number"] == "***"
    assert projected["params"]["taxpayer_id"] == "***"
    assert projected["params"]["daily_cost"] == "***"

    rehydrated_cost = rehydrate_params(
        MonthlyCostLabelSaveCliInput,
        {"person_id": 7, "month": "2026-12-01", "label": "CORE", "expected_version": 1},
    )
    assert isinstance(rehydrated_cost["month"], date)
    assert rehydrated_cost["month"] == date(2026, 12, 1)

    partial_update = rehydrate_params(
        PersonUpdateCliInput,
        {"person_id": 7, "name": "张三"},
    )
    assert partial_update == {"person_id": 7, "name": "张三"}


def test_hr_pii_redaction_and_read_only_materials_link_replay():
    from modules.hr.cli_onboarding_contracts import (
        _sanitize_renewal_detail,
    )
    from modules.hr.cli_onboarding_contracts import (
        handle_write_result as onboarding_write_result,
    )
    from modules.hr.cli_people import _sanitize_person_detail
    from modules.hr.cli_recruiting_training import (
        _sanitize_candidate_detail,
        _sanitize_checkout_page,
    )
    from modules.hr.cli_recruiting_training import (
        handle_write_result as recruiting_write_result,
    )

    person_clean = _sanitize_person_detail(
        {
            "person_id": 1,
            "name": "李四",
            "benefits": {
                "bank": {"account_number": "6222021234567890"},
                "bank_accounts": [{"account_number": "6222021234567890", "source": "HR"}],
                "benefits": {"social": "ok"},
            },
            "dossier": {
                "state": "AVAILABLE",
                "values": {
                    "gender": "男",
                    "phone": "13800138000",
                    "address": "北京市朝阳区",
                    "identity_number": "110101199001011234",
                    "identity_type": "ID_CARD",
                    "resume_supplement": "完整简历内容",
                    "school": "清华大学",
                },
            },
            "feishu_source": {
                "state": "AVAILABLE",
                "source": "feishu",
                "fields": [
                    {
                        "name": "基本薪资",
                        "field_id": "salary_base",
                        "value": "30000",
                        "redacted": False,
                    },
                    {"name": "工作城市", "field_id": "city", "value": "北京", "redacted": False},
                ],
            },
        }
    )
    assert person_clean["benefits"]["bank"] is None
    assert person_clean["benefits"]["bank_accounts"] is None
    assert person_clean["dossier"]["values"]["identity_number"] is None
    assert person_clean["dossier"]["values"]["phone"] is None
    assert person_clean["dossier"]["values"]["resume_supplement"] is None
    assert person_clean["dossier"]["values"]["school"] == "清华大学"
    assert person_clean["feishu_source"]["fields"][0]["value"] is None
    assert person_clean["feishu_source"]["fields"][0]["redacted"] is True
    assert person_clean["feishu_source"]["fields"][1]["value"] == "北京"

    cand_clean = _sanitize_candidate_detail(
        {
            "source": {"source_salary": "20k", "city": "上海"},
            "detail_groups": [
                {
                    "key": "basic",
                    "label": "基本",
                    "fields": [
                        {
                            "key": "source_intern_salary_check",
                            "label": "实习薪资",
                            "value": "200/天",
                            "source_value": "200/天",
                            "redacted": False,
                        }
                    ],
                }
            ],
        }
    )
    assert cand_clean["source"]["source_salary"] is None
    assert cand_clean["source"]["city"] == "上海"
    assert cand_clean["detail_groups"][0]["fields"][0]["value"] is None
    assert cand_clean["detail_groups"][0]["fields"][0]["redacted"] is True

    renewal_clean = _sanitize_renewal_detail(
        {
            "salary_amount": "18000.00",
            "signing_fields": [
                {"key": "monthly_salary", "label": "月薪", "value": "18000", "redacted": False},
                {"key": "position", "label": "岗位", "value": "标注师", "redacted": False},
            ],
        }
    )
    assert renewal_clean["salary_amount"] is None
    assert renewal_clean["signing_fields"][0]["value"] is None
    assert renewal_clean["signing_fields"][0]["redacted"] is True
    assert renewal_clean["signing_fields"][1]["value"] == "标注师"

    checkout_page = _sanitize_checkout_page({"items": [{"phone": "13800138000", "name": "王五"}]})
    assert checkout_page["items"][0]["phone"] == "138****8000"

    actor = MagicMock()
    with (
        patch("modules.hr.services.candidate_detail", return_value={"id": 5}) as mock_detail,
        patch("modules.hr.services.issue_material_link") as mock_issue,
    ):
        replayed = recruiting_write_result(
            actor,
            "hr.candidate.training.materials-link",
            {"candidate_id": 5, "expires_at": "2026-12-31T00:00:00+00:00"},
        )
        mock_detail.assert_called_once_with(actor, 5)
        mock_issue.assert_not_called()
        assert replayed["path"] == "[redacted-on-replay-reissue-if-needed]"

    with (
        patch("modules.hr.services.material_offer_sources", return_value=[]) as mock_sources,
        patch("modules.hr.services.issue_offer_material_link") as mock_offer_issue,
        patch("modules.hr.services.issue_manual_material_link") as mock_manual_issue,
    ):
        r1 = onboarding_write_result(
            actor,
            "hr.onboarding-material.offer-sources.link",
            {"source_id": 9, "expires_at": None},
        )
        r2 = onboarding_write_result(
            actor,
            "hr.onboarding-material.manual-link",
            {"manual": True, "expires_at": None},
        )
        assert mock_sources.call_count == 2
        mock_sources.assert_called_with(actor, search="")
        mock_offer_issue.assert_not_called()
        mock_manual_issue.assert_not_called()
        assert r1["path"] == "[redacted-on-replay-reissue-if-needed]"
        assert r2["path"] == "[redacted-on-replay-reissue-if-needed]"


def test_signature_and_replay_fixes_across_hr_integration_and_finance():
    from modules.annotation.cli_finance_extra import sensitive_result as finance_sensitive_result
    from modules.hr.cli_onboarding_contracts import (
        handle_sensitive_preview as onboarding_preview,
    )
    from modules.hr.cli_onboarding_contracts import (
        handle_sensitive_result as onboarding_result,
    )
    from modules.hr.cli_people import (
        handle_read as people_read,
    )
    from modules.hr.cli_people import (
        handle_write_result as people_write_result,
    )
    from modules.integration.cli_feishu import (
        handle_sensitive_preview as feishu_preview,
    )
    from modules.integration.cli_feishu import (
        handle_write_result as feishu_write_result,
    )

    actor = MagicMock()
    # 1. hr.person.historical-assignments.options wraps list into {items, count}
    with patch("modules.hr.services.historical_assignment_options", return_value=[{"id": 1}]):
        out = people_read(
            actor,
            "hr.person.historical-assignments.options",
            {"person_id": 1, "kind": "department"},
        )
        assert out == {"items": [{"id": 1}], "count": 1}

    # 2. hr.person.feishu-source.refresh replay raises 404 instead of mutating when missing
    with (
        patch("modules.hr.services.person_detail", return_value={"feishu_source": None}),
        patch("modules.hr.services.refresh_personnel_source") as mock_refresh,
    ):
        with pytest.raises(HttpError) as exc_info:
            people_write_result(actor, "hr.person.feishu-source.refresh", {"person_id": 1})
        assert exc_info.value.status_code == 404
        mock_refresh.assert_not_called()

    # 3. hr.historical-contract.delete preview/result passes offset=0
    with patch(
        "modules.hr.services.list_historical_contract_changes",
        return_value={"count": 1, "items": []},
    ) as mock_changes:
        onboarding_preview(
            actor,
            "hr.historical-contract.delete",
            {"contract_id": 12, "expected_revision": 1, "reason": "cleanup"},
        )
        onboarding_result(actor, "hr.historical-contract.delete", {"contract_id": 12})
        assert all(call.kwargs.get("offset") == 0 for call in mock_changes.call_args_list)

    # 4. integration.feishu.outing-approvals.sync write replay passes offset=0
    with patch("modules.integration.services.outing_page", return_value={"items": []}) as mock_page:
        snap = {"synced": 2}
        res = feishu_write_result(
            actor, "integration.feishu.outing-approvals.sync", {"snapshot": snap}
        )
        assert res == snap
        mock_page.assert_called_once_with(actor, offset=0, limit=1)

    # 5. integration.feishu.outing-approvals.requests.submit preview rejects unauthorized actor
    with (
        patch(
            "modules.integration.use_cases.outing_pilot._submission_context",
            side_effect=PermissionDenied,
        ),
        pytest.raises(PermissionDenied),
    ):
        feishu_preview(
            actor,
            "integration.feishu.outing-approvals.requests.submit",
            {
                "request_id": str(uuid4()),
                "outing_type": "BUSINESS_OUTING",
                "unit": "HOUR",
                "start_at": "2026-12-10T09:00:00+08:00",
                "end_at": "2026-12-10T18:00:00+08:00",
                "reason": "client visit",
                "approver_numbers": {"node_1": "E001"},
                "preview_token": "tok",
            },
        )

    # 6. annotation/cli_finance_extra sensitive_result imports reconciliation_out (no ImportError)
    with patch("modules.annotation.services.bank_account", return_value={"id": 1}):
        assert finance_sensitive_result(actor, "bank-account.update", {"account_id": 1}) == {
            "id": 1
        }


@pytest.mark.django_db
def test_iam_sensitive_plan_get_and_superuser_enforcement(client, employee):
    from django.contrib.auth import get_user_model
    from tests.test_cli_auth import BASE as AUTH_BASE
    from tests.test_cli_auth import pair, post

    user, browser = employee
    _, tokens = pair(client, browser, scopes=[_spec_by_id()["iam.authorization.delete"].scope])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}
    # Non-superuser must be blocked from creating iam.authorization.delete plan
    resp = post(
        client,
        "/api/v1/assistant/plans",
        {
            "command_id": "iam.authorization.delete",
            "operation_revision": "1",
            "params": {
                "kind": "binding",
                "id": 999,
                "reason": "cleanup",
                "preview_token": "tok",
            },
        },
        **headers,
    )
    assert resp.status_code == 403

    # Superuser can GET /plans/{id} without KeyError('result_reference')
    User = get_user_model()
    User.objects.filter(pk=user.pk).update(is_superuser=True, is_staff=True)
    user.refresh_from_db()
    with patch(
        "modules.iam.services.authorization_state",
        return_value={"revision": 3, "roles": [], "groups": []},
    ):
        created = post(
            client,
            "/api/v1/assistant/plans",
            {
                "command_id": "iam.authorization.delete",
                "operation_revision": "1",
                "params": {
                    "kind": "binding",
                    "id": 999,
                    "reason": "cleanup",
                    "preview_token": "tok",
                },
            },
            **headers,
        )
        assert created.status_code == 200, created.content
        plan_id = created.json()["data"]["id"]
        fetched = client.get(f"/api/v1/assistant/plans/{plan_id}", **headers)
        assert fetched.status_code == 200, fetched.content
        assert fetched.json()["data"]["impact"]["kind"] == "binding"
        assert fetched.json()["data"]["impact"]["id"] == 999

    # Revoking an already-revoked grant preserves historical revoked_at
    from modules.iam.models import CliGrant

    grant = CliGrant.objects.get(pk=tokens["grant_id"])
    r1 = browser.post(
        f"{AUTH_BASE}/grants/{grant.pk}/revoke", data="{}", content_type="application/json"
    )
    assert r1.status_code == 200
    grant.refresh_from_db()
    first_revoked_at = grant.revoked_at
    assert first_revoked_at is not None
    r2 = browser.post(f"{AUTH_BASE}/grants/revoke-all", data="{}", content_type="application/json")
    assert r2.status_code == 200
    grant.refresh_from_db()
    assert grant.revoked_at == first_revoked_at


@pytest.mark.django_db
def test_payroll_upload_atomic_idempotency_and_nested_durable_false(client, employee):
    from tests.test_cli_auth import pair

    user, browser = employee
    _, tokens = pair(
        client, browser, scopes=[_spec_by_id()["payroll.position-cost.import.upload"].scope]
    )
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}
    fake_receipt = {
        "archive_id": str(uuid4()),
        "original_file_id": 42,
        "original_name": "costs.csv",
        "field_access": {},
    }

    with (
        patch(
            "modules.payroll.services.upload_position_cost_import_file",
            return_value=fake_receipt,
        ) as mock_upload,
        patch(
            "modules.payroll.use_cases.position_cost_access.authorize", return_value=(user, None)
        ),
        patch("modules.payroll.use_cases.position_cost_projection.require_cost_input"),
    ):
        upload1 = SimpleUploadedFile(
            "costs.csv", b"position_name,daily_cost\nQA,500\n", content_type="text/csv"
        )
        r1 = client.post(
            "/api/v1/assistant/commands/payroll.position-cost.import.upload/upload",
            {
                "params_json": "{}",
                "idempotency_key": "upload-key-1",
                "operation_revision": "1",
                "file": upload1,
            },
            **headers,
        )
        assert r1.status_code == 200, r1.content
        assert mock_upload.call_count == 1
        assert mock_upload.call_args.kwargs.get("durable") is False

        # Replaying with identical file & key must NOT invoke domain upload a second time
        upload2 = SimpleUploadedFile(
            "costs.csv", b"position_name,daily_cost\nQA,500\n", content_type="text/csv"
        )
        r2 = client.post(
            "/api/v1/assistant/commands/payroll.position-cost.import.upload/upload",
            {
                "params_json": "{}",
                "idempotency_key": "upload-key-1",
                "operation_revision": "1",
                "file": upload2,
            },
            **headers,
        )
        assert r2.status_code == 200, r2.content
        assert mock_upload.call_count == 1

        # Replaying with different file content must conflict (409)
        upload3 = SimpleUploadedFile(
            "costs.csv", b"position_name,daily_cost\nQA,600\n", content_type="text/csv"
        )
        r3 = client.post(
            "/api/v1/assistant/commands/payroll.position-cost.import.upload/upload",
            {
                "params_json": "{}",
                "idempotency_key": "upload-key-1",
                "operation_revision": "1",
                "file": upload3,
            },
            **headers,
        )
        assert r3.status_code == 409

        # lookup_execution must report SUCCEEDED (never hardcoded NOT_OBSERVED)
        lookup = client.post(
            "/api/v1/assistant/executions/lookup",
            data='{"command_id":"payroll.position-cost.import.upload","idempotency_key":"upload-key-1"}',
            content_type="application/json",
            **headers,
        )
        assert lookup.status_code == 200, lookup.content
        assert lookup.json()["data"]["status"] == "SUCCEEDED"
        assert lookup.json()["data"]["result"]["original_file_id"] == 42

    # Verify payroll.position-cost.import passes durable=False inside outer transaction.atomic()
    from modules.payroll.cli import cli_sensitive_execute

    with patch(
        "modules.payroll.services.import_position_costs", return_value={"created": 1}
    ) as mock_imp:
        with transaction.atomic():
            cli_sensitive_execute(
                user,
                "payroll.position-cost.import",
                {"content": "a,b\n1,2\n", "preview_digest": "d" * 64},
                key="k-1",
                prepared=None,
            )
        assert mock_imp.call_args.kwargs.get("durable") is False


@pytest.mark.django_db
def test_failed_read_does_not_record_success_cli_command_audit_event(client, employee):
    from tests.test_cli_auth import pair, post

    from modules.audit.models import AuditEvent

    _, browser = employee
    _, tokens = pair(client, browser, scopes=["iam:authorization:read"])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"}
    before = AuditEvent.objects.filter(action="cli_command").count()
    with patch("modules.iam.services.cli_read", side_effect=PermissionDenied):
        resp = post(
            client,
            "/api/v1/assistant/commands/iam.authorization.state/invoke",
            {"params": {}, "operation_revision": "1"},
            **headers,
        )
    assert resp.status_code == 403
    after = AuditEvent.objects.filter(action="cli_command").count()
    assert after == before
