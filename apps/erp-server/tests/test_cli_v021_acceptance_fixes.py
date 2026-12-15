"""Regression tests for CLI 0.2.1 full acceptance fixes (P1 500s & 422 detail passthrough)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from tests.test_cli_auth import BASE, post

from erp_server.cli import format_validation_errors, sanitize_validation_hint
from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation.cli import BillingPage
from modules.annotation.cli_schemas import CliBillingRequestOut, CliProjectHistory
from modules.annotation.models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceEvent,
    ProjectInitiationRequest,
    ProjectStatusHistory,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from test_granular_settlement import grant

ASSISTANT = "/api/v1/assistant/commands"
PLANS = "/api/v1/assistant/plans"


def _configure_cli_settings(settings):
    from django.core.cache import cache

    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "test-app"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant-test"]
    settings.MMOS_CLI_INSTANCE_ID = "test-instance"
    cache.clear()


def _pair_with_scopes(client, browser, scopes):
    device = post(
        client, BASE + "/device-requests", {"device_name": "FixVerify-PC", "scopes": scopes}
    ).json()["data"]
    path = f"{BASE}/device-requests/{device['id']}"
    consent = post(browser, path + "/consent", {"approved": True, "scopes": scopes})
    assert consent.status_code == 200, consent.content
    tokens = post(client, path + "/token", {"device_secret": device["device_secret"]}).json()[
        "data"
    ]
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def _login_browser(actor):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    browser = Client()
    browser.force_login(actor)
    session = browser.session
    identity = FeishuIdentity.objects.filter(user=actor).first()
    if identity is None:
        identity = FeishuIdentity.objects.create(
            user=actor,
            tenant_key="tenant-test",
            open_id=f"ou-{actor.pk}-{uuid4().hex[:8]}",
            union_id=f"on-{actor.pk}-{uuid4().hex[:8]}",
            employee_no=actor.employee_no or f"EMP-{actor.pk}",
        )
    session["iam_identity_id"] = identity.pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return browser


def test_validation_hint_helpers_preserve_safe_details_and_strip_tracebacks():
    assert (
        sanitize_validation_hint("  客户层仅维护统一名称和签单策略\n停用请在公司主体中办理  ")
        == "客户层仅维护统一名称和签单策略 停用请在公司主体中办理"
    )
    assert sanitize_validation_hint("Traceback (most recent call last):\n  File ...") == (
        "Request rejected"
    )
    assert sanitize_validation_hint("   ") == "Request rejected"
    long_msg = "错" * 400
    bounded = sanitize_validation_hint(long_msg)
    assert len(bounded) == 300
    assert bounded.endswith("...")

    formatted = format_validation_errors(
        [
            {
                "loc": ("body", "params", "status"),
                "msg": "Extra inputs are not permitted",
                "input": "TOP-SECRET-VALUE",
            },
            {
                "loc": ("ends_on",),
                "msg": "Value error, 无固定期限不能同时填写截止日期",
                "input": "2026-12-31",
            },
        ]
    )
    assert "status: Extra inputs are not permitted" in formatted
    assert "ends_on: 无固定期限不能同时填写截止日期" in formatted
    assert "TOP-SECRET-VALUE" not in formatted
    assert "Value error," not in formatted


def test_cli_project_history_schema_handles_dict_evidence_null_actors_and_legacy_dates():
    now = timezone.now()
    payload = {
        "project_origin": "HISTORICAL_IMPORT",
        "historical_import_metadata": {
            "batch_id": 12,
            "row_key": "recABC123",
            "source_url": "https://feishu.example.com/base/1",
            "source_label": "历史主库",
            "original_project_code": "OLD-001",
        },
        "statuses": [
            {
                "changed_by_name": "系统/未认证",
                "history_id": 1,
                "from_status": "PAUSED",
                "to_status": "OPERATING",
                "changed_by_id": None,
                "changed_at": now,
                "reason": "维护后出现有效业务产出，自动恢复",
            }
        ],
        "operations": [
            {
                "actor_name": "管理员",
                "id": 10,
                "actor_id": 1,
                "action": "project.delivery",
                "before": {"status": "QUOTING", "started_on": "", "version": 1},
                "after": {
                    "status": "WAITING_START",
                    "version": 2,
                    "evidence": {"quote_id": 99},
                },
                "reason": "报价通过",
                "created_at": now,
            },
            {
                "actor_name": "管理员",
                "id": 11,
                "actor_id": 1,
                "action": "project.startup_link",
                "before": {"evidence": {"kind": "MANAGEMENT", "submitted": False}},
                "after": {"evidence": {"kind": "MANAGEMENT", "submitted": True}},
                "reason": "提交启动资料",
                "created_at": now,
            },
            {
                "actor_name": "系统/未认证",
                "id": 12,
                "actor_id": None,
                "action": "project.output_recovery",
                "before": {"status": "PAUSED", "version": 3},
                "after": {
                    "status": "OPERATING",
                    "version": 4,
                    "evidence": {
                        "business_date": "2026-12-01",
                        "fact_ids": [101, 102],
                        "facts": [
                            {
                                "id": 101,
                                "source_record_key": "row-1",
                                "job_id": 5,
                                "output_quantity": "10",
                                "effective_quantity": "9",
                            }
                        ],
                        "logical_source_id": "src-1",
                        "error_code": "",
                        "maintenance_event_id": 77,
                    },
                },
                "reason": "有效业务产出恢复",
                "created_at": now,
            },
            {
                "actor_name": "管理员",
                "id": 13,
                "actor_id": 1,
                "action": "settlement.invoice_created",
                "before": {},
                "after": {
                    "record_id": 50,
                    "record_type": "SettlementInvoice",
                    "version": 1,
                    "status": "ISSUED",
                    "evidence": {"group_id": None, "billing_application_id": 8},
                },
                "reason": "",
                "created_at": now,
            },
            {
                "actor_name": "管理员",
                "id": 14,
                "actor_id": 1,
                "action": "project.signing_reconciled",
                "before": {"version": 1, "state": "SIGNED"},
                "after": {"version": 2, "state": "INVALIDATED", "evidence": "legacy-string"},
                "reason": "历史凭证核对",
                "created_at": now,
            },
        ],
        "application": {
            "id": 5,
            "actor_id": None,
            "actor_name": "系统/未认证",
            "created_at": now,
            "source": "ERP_WEB",
            "status": "APPROVED",
            "version": 1,
            "snapshot": {"project_name": "历史项目", "started_on": "", "ended_on": None},
            "reviews": [
                {
                    "decision": "APPROVED",
                    "reason": "通过",
                    "reviewer_id": 2,
                    "reviewer_name": "审核人",
                    "round": 1,
                    "decided_at": now.isoformat(),
                }
            ],
        },
    }
    dumped = CliProjectHistory.model_validate(payload).model_dump(mode="json")
    assert dumped["operations"][0]["after"]["evidence"] == {"quote_id": 99}
    assert dumped["operations"][1]["after"]["evidence"] == {"kind": "MANAGEMENT", "submitted": True}
    assert dumped["operations"][2]["actor_id"] is None
    assert dumped["operations"][2]["after"]["evidence"]["maintenance_event_id"] == 77
    assert dumped["operations"][3]["after"]["evidence"] == {
        "group_id": None,
        "billing_application_id": 8,
    }
    assert dumped["operations"][4]["after"]["evidence"] == "legacy-string"
    assert dumped["application"]["actor_id"] is None


def test_cli_billing_request_schema_accepts_hidden_and_masked_finance_fields():
    now = timezone.now()
    page = BillingPage.model_validate(
        {
            "count": 1,
            "has_more": False,
            "next_offset": None,
            "summary": {},
            "field_access": {
                "taxpayer_id": {"read": "masked", "editable": False, "exportable": False},
                "pm_name": {"read": "hidden", "editable": False, "exportable": False},
            },
            "items": [
                CliBillingRequestOut.model_validate(
                    {
                        "id": 1,
                        "field_access": {
                            "taxpayer_id": {
                                "read": "masked",
                                "editable": False,
                                "exportable": False,
                            },
                            "pm_name": {"read": "hidden", "editable": False, "exportable": False},
                        },
                        "invoice_facts": {
                            "billing_request_id": 1,
                            "batch_id": None,
                            "project_code": "PRJ-001",
                            "project_name": None,
                            "acceptance_no": None,
                            "amount": None,
                            "current_target_amount": None,
                            "customer_name": "客户A",
                            "taxpayer_id": "**************1234",
                            "pm_name": None,
                            "status": "PENDING",
                        },
                        "batch_id": None,
                        "project_id": None,
                        "customer_id": 10,
                        "customer_name": "客户A",
                        "customer_full_name": None,
                        "taxpayer_id": "**************1234",
                        "invoice_project_name": None,
                        "tax_classification_code": None,
                        "payment_terms_days": None,
                        "pm_name": None,
                        "project_code": "PRJ-001",
                        "project_name": None,
                        "acceptance_no": None,
                        "amount": None,
                        "current_target_amount": None,
                        "is_final": None,
                        "period_start": None,
                        "period_end": None,
                        "approved_at": None,
                        "evidence_file_id": None,
                        "status": None,
                        "invoice_status": None,
                        "receipt_status": None,
                        "can_complete_zero": False,
                        "created_at": now,
                        "completed_at": None,
                    }
                )
            ],
        }
    ).model_dump(mode="json")
    assert page["items"][0]["taxpayer_id"] == "**************1234"
    assert page["items"][0]["pm_name"] is None
    assert page["items"][0]["amount"] is None
    assert page["items"][0]["invoice_facts"]["pm_name"] is None


@pytest.mark.django_db
def test_settlement_billing_requests_succeeds_for_finance_role_and_admin(settings, client):
    _configure_cli_settings(settings)
    ctx = create_settlement_context(settings)
    now = timezone.now()
    batch = AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=2,
        title="第二期验收",
        delivery_scope="首期交付",
        amount=Decimal("1200.00"),
        is_final=False,
        status="ACCEPTED",
        workflow_version=2,
        acceptance_no="YS260001",
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        recorded_by=ctx.actor,
        approved_by=ctx.actor,
        approved_at=now,
        effective_at=now,
    )
    source_event = AcceptanceEvent.objects.create(
        batch=batch,
        action="APPROVE",
        recorded_by=ctx.actor,
    )
    req = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project=ctx.project,
        customer=ctx.project.customer,
        pm=ctx.person,
        source_event=source_event,
        project_code=ctx.project.project_code,
        project_name=ctx.project.project_name,
        customer_name=ctx.project.customer.customer_name,
        customer_full_name="测试科技有限公司",
        taxpayer_id="91110108MA01234567",
        invoice_project_name="*信息技术服务*数据标注服务",
        tax_classification_code="3040201",
        pm_name=ctx.person.name,
        acceptance_no=batch.acceptance_no,
        amount=Decimal("1200.00"),
        current_target_amount=Decimal("1200.00"),
        is_final=False,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        approved_at=now,
        status="PENDING",
        created_by=ctx.actor,
    )

    # Simulate Finance role (non-superuser): workspace + settlement invoice view + partial invoice
    # field permissions (taxpayer_id masked, pm_name/is_final/approved_at/customer_full_name/
    # receipt_status hidden -> FinanceProjection outputs None / masked text).
    grant(ctx, "view_settlement_invoice")
    grant_operation(ctx.person, "iam.access_finance")
    for field_name in (
        "project_name",
        "project_code",
        "customer_name",
        "acceptance_no",
        "amount",
        "status",
    ):
        grant_operation(ctx.person, FINANCE_FIELDS["invoice"][field_name].code("view"))
    grant_operation(ctx.person, FINANCE_FIELDS["invoice"]["taxpayer_id"].code("mask"))

    browser = _login_browser(ctx.actor)
    headers = _pair_with_scopes(client, browser, ["settlement:read"])

    resp = post(
        client,
        f"{ASSISTANT}/settlement.billing-requests/invoke",
        {"params": {"limit": 5}, "operation_revision": "1"},
        **headers,
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["ok"] is True
    assert body["data"]["count"] == 1
    item = body["data"]["items"][0]
    assert item["id"] == req.pk
    assert item["project_name"] == ctx.project.project_name
    assert item["amount"] == "1200.00"
    assert item["status"] == "PENDING"
    assert item["taxpayer_id"] == "*" * 14 + "4567"
    assert item["pm_name"] is None
    assert item["customer_full_name"] is None
    assert item["is_final"] is None
    assert item["approved_at"] is None
    assert item["receipt_status"] is None
    assert item["field_access"]["pm_name"]["read"] == "hidden"
    assert item["field_access"]["taxpayer_id"]["read"] == "masked"

    # Single-record query with invoice_facts populated must serialize cleanly under Finance role
    detail_resp = post(
        client,
        f"{ASSISTANT}/settlement.billing-requests/invoke",
        {"params": {"billing_request_id": req.pk, "limit": 5}, "operation_revision": "1"},
        **headers,
    )
    assert detail_resp.status_code == 200, detail_resp.content
    detail_item = detail_resp.json()["data"]["items"][0]
    assert detail_item["invoice_facts"]["billing_request_id"] == req.pk
    assert detail_item["invoice_facts"]["pm_name"] is None
    assert detail_item["invoice_facts"]["taxpayer_id"] == "*" * 14 + "4567"

    # Admin (superuser) continues to receive full unmasked fields
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    admin_resp = post(
        client,
        f"{ASSISTANT}/settlement.billing-requests/invoke",
        {"params": {"limit": 5}, "operation_revision": "1"},
        **headers,
    )
    assert admin_resp.status_code == 200, admin_resp.content
    admin_item = admin_resp.json()["data"]["items"][0]
    assert admin_item["pm_name"] == ctx.person.name
    assert admin_item["customer_full_name"] == "测试科技有限公司"
    assert admin_item["taxpayer_id"] == "91110108MA01234567"
    assert admin_item["is_final"] is False


@pytest.mark.django_db
def test_project_history_cli_invoke_matches_web_on_real_history_records(settings, client):
    _configure_cli_settings(settings)
    ctx = create_settlement_context(settings)
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])

    ctx.project.save(update_fields=["updated_at"])

    ProjectStatusHistory.objects.create(
        project=ctx.project,
        from_status="QUOTING",
        to_status="WAITING_START",
        changed_by_id=ctx.actor.pk,
        reason="报价通过",
    )
    ProjectStatusHistory.objects.create(
        project=ctx.project,
        from_status="PAUSED",
        to_status="OPERATING",
        changed_by_id=None,
        reason="维护后出现有效业务产出，自动恢复",
    )
    BusinessOperation.objects.create(
        actor=ctx.actor,
        action="project.delivery",
        object_type="project",
        object_id=ctx.project.pk,
        before={"status": "QUOTING", "started_on": "", "version": 1},
        after={"status": "WAITING_START", "version": 2, "evidence": {"quote_id": 42}},
        reason="报价通过",
    )
    BusinessOperation.objects.create(
        actor=ctx.actor,
        action="project.startup_link",
        object_type="project",
        object_id=ctx.project.pk,
        before={"evidence": {"kind": "MANAGEMENT", "submitted": False}},
        after={"evidence": {"kind": "MANAGEMENT", "submitted": True}},
        reason="提交启动资料",
    )
    BusinessOperation.objects.create(
        actor=None,
        action="project.output_recovery",
        object_type="project",
        object_id=ctx.project.pk,
        before={"status": "PAUSED", "version": 2},
        after={
            "status": "OPERATING",
            "version": 3,
            "evidence": {
                "business_date": "2026-12-01",
                "fact_ids": [10],
                "facts": [
                    {
                        "id": 10,
                        "source_record_key": "r-10",
                        "job_id": 3,
                        "output_quantity": "15",
                        "effective_quantity": "15",
                    }
                ],
                "logical_source_id": "src-x",
                "error_code": "",
                "maintenance_event_id": 9,
            },
        },
        reason="有效业务产出恢复",
    )
    ProjectInitiationRequest.objects.create(
        project=ctx.project,
        requirement=ctx.project.requirement,
        responsible_pm=ctx.person,
        actor=ctx.actor,
        status="APPROVED",
        version=1,
        snapshot={"project_name": ctx.project.project_name, "started_on": ""},
        details={
            "review_history": [
                {
                    "decision": "APPROVED",
                    "reason": "同意立项",
                    "reviewer_id": ctx.actor.pk,
                    "round": 1,
                    "decided_at": timezone.now().isoformat(),
                }
            ]
        },
    )

    browser = _login_browser(ctx.actor)
    headers = _pair_with_scopes(client, browser, ["project:read"])

    web_resp = browser.get(f"/api/v1/annotation-projects/projects/{ctx.project.pk}/history")
    assert web_resp.status_code == 200, web_resp.content
    web_data = web_resp.json()

    cli_resp = post(
        client,
        f"{ASSISTANT}/project.history/invoke",
        {"params": {"id": ctx.project.pk}, "operation_revision": "1"},
        **headers,
    )
    assert cli_resp.status_code == 200, cli_resp.content
    cli_body = cli_resp.json()
    assert cli_body["ok"] is True
    cli_data = cli_body["data"]

    assert cli_data["project_origin"] == web_data["project_origin"] == "NATIVE"
    assert cli_data["historical_import_metadata"] == web_data["historical_import_metadata"]
    assert len(cli_data["statuses"]) == len(web_data["statuses"]) == 2
    assert len(cli_data["operations"]) == len(web_data["operations"]) == 3
    assert cli_data["operations"][0]["after"]["evidence"] == {"quote_id": 42}
    assert cli_data["operations"][1]["after"]["evidence"] == {
        "kind": "MANAGEMENT",
        "submitted": True,
    }
    assert cli_data["operations"][2]["actor_id"] is None
    assert cli_data["operations"][2]["after"]["evidence"]["maintenance_event_id"] == 9
    assert cli_data["application"]["actor_id"] == ctx.actor.pk
    assert cli_data["application"]["reviews"][0]["decision"] == "APPROVED"

    # Also test a HISTORICAL_IMPORT project with historical_import_metadata
    from modules.annotation.models import Project

    historical_project = Project.objects.create(
        project_code="HIST-CLI-001",
        project_name="历史导入测试项目",
        project_origin="HISTORICAL_IMPORT",
        historical_import_metadata={
            "batch_id": 7,
            "row_key": "rec-history-1",
            "source_url": "https://feishu.example.com/base/proj",
            "source_label": "项目主库",
            "original_project_code": "OLD-HIST-001",
        },
        customer=ctx.project.customer,
        pm=ctx.person,
        is_legacy=False,
        status="OPERATING",
    )
    hist_resp = post(
        client,
        f"{ASSISTANT}/project.history/invoke",
        {"params": {"id": historical_project.pk}, "operation_revision": "1"},
        **headers,
    )
    assert hist_resp.status_code == 200, hist_resp.content
    assert hist_resp.json()["data"]["project_origin"] == "HISTORICAL_IMPORT"
    assert hist_resp.json()["data"]["historical_import_metadata"]["batch_id"] == 7


@pytest.mark.django_db
def test_cli_422_passthrough_for_business_errors_and_schema_validation(settings, client):
    _configure_cli_settings(settings)
    settings.HR_ONBOARDING_ENABLED = True
    ctx = create_settlement_context(settings)
    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    browser = _login_browser(ctx.actor)
    headers = _pair_with_scopes(
        client,
        browser,
        ["customer:write", "hr:contract:write", "project:read", "requirement:unpublish"],
    )

    # 1. customer.create with forbidden status field -> Chinese business error hint preserved
    resp_status = post(
        client,
        f"{ASSISTANT}/customer.create/invoke",
        {
            "params": {
                "customer_name": "测试422客户A",
                "project_prefix": "TST422A",
                "status": "INACTIVE",
            },
            "operation_revision": "1",
            "idempotency_key": "cust-422-status",
        },
        **headers,
    )
    assert resp_status.status_code == 422, resp_status.content
    err_status = resp_status.json()["error"]
    assert err_status["code"] == "INVALID_PARAMS"
    assert err_status["hint"] == "客户层仅维护统一名称和签单策略，停用请在公司主体中办理"

    # 2. customer.create with forbidden legacy finance field -> Chinese business hint preserved
    resp_tax = post(
        client,
        f"{ASSISTANT}/customer.create/invoke",
        {
            "params": {
                "customer_name": "测试422客户B",
                "project_prefix": "TST422B",
                "taxpayer_id": "91110108MA01234567",
            },
            "operation_revision": "1",
            "idempotency_key": "cust-422-tax",
        },
        **headers,
    )
    assert resp_tax.status_code == 422, resp_tax.content
    err_tax = resp_tax.json()["error"]
    assert err_tax["code"] == "INVALID_PARAMS"
    assert err_tax["hint"] == "公司全称、税号及开票资料请在公司主体中维护"

    # 3. hr.historical-contract.create with invalid PDF -> Chinese business error hint preserved
    person = Person.objects.first() or ctx.person
    bad_pdf = SimpleUploadedFile(
        "fake.pdf", b"not-a-valid-pdf-file", content_type="application/pdf"
    )
    resp_pdf = client.post(
        f"{ASSISTANT}/hr.historical-contract.create/upload",
        data={
            "params_json": json.dumps(
                {
                    "person_id": person.pk,
                    "request_key": str(uuid4()),
                    "reason": "补录纸质合同",
                    "contract_number": "HT-422-001",
                    "contract_type": "LABOR",
                    "contract_form": "NEW",
                    "affiliation": "COMPANY",
                    "term_type": "fixed",
                    "starts_on": "2026-01-01",
                    "ends_on": "2027-01-01",
                }
            ),
            "idempotency_key": "hc-422-invalid-pdf",
            "operation_revision": "1",
            "file": bad_pdf,
        },
        **headers,
    )
    assert resp_pdf.status_code == 422, resp_pdf.content
    err_pdf = resp_pdf.json()["error"]
    assert err_pdf["code"] == "INVALID_PARAMS"
    assert err_pdf["hint"] == "请上传有效的合同 PDF，文件大小上限为 10 MB"
    assert "Traceback" not in err_pdf["hint"]

    # 4. Schema validation error on /invoke -> field name & reason preserved without echoing input
    resp_schema = post(
        client,
        f"{ASSISTANT}/project.get/invoke",
        {
            "params": {"id": 1, "forbidden_secret_field": "SENSITIVE-TOKEN-999"},
            "operation_revision": "1",
        },
        **headers,
    )
    assert resp_schema.status_code == 422, resp_schema.content
    err_schema = resp_schema.json()["error"]
    assert err_schema["code"] == "INVALID_PARAMS"
    assert "forbidden_secret_field" in err_schema["hint"]
    assert err_schema["hint"] != "Request rejected"
    assert "SENSITIVE-TOKEN-999" not in err_schema["hint"]
    assert "Traceback" not in err_schema["hint"]

    # 5. Schema validation error on /plans -> field name & reason preserved
    resp_plan = post(
        client,
        PLANS,
        {
            "command_id": "requirement.unpublish",
            "operation_revision": "1",
            "params": {"id": "not-an-int"},
        },
        **headers,
    )
    assert resp_plan.status_code == 422, resp_plan.content
    err_plan = resp_plan.json()["error"]
    assert err_plan["code"] == "INVALID_PARAMS"
    assert "id" in err_plan["hint"]
    assert err_plan["hint"] != "Request rejected"

    # 6. Defensive guard: 422 HttpError containing a traceback is never leaked verbatim
    from ninja.errors import HttpError

    with patch(
        "modules.annotation.services.project_detail",
        side_effect=HttpError(422, "Traceback (most recent call last):\nsecret"),
    ):
        resp_tb = post(
            client,
            f"{ASSISTANT}/project.get/invoke",
            {"params": {"id": ctx.project.pk}, "operation_revision": "1"},
            **headers,
        )
    assert resp_tb.status_code == 422
    assert resp_tb.json()["error"]["code"] == "INVALID_PARAMS"
    assert resp_tb.json()["error"]["hint"] == "Request rejected"
