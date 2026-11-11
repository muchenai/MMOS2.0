"""Real source shapes and existing independent finance paths survive refinement."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services as annotation
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.integration import services as integration
from modules.integration.models import FinanceApprovalRecord
from modules.payroll import services as payroll
from test_finance_approval_records import APP, DEFINITIONS, TENANT
from test_finance_approval_records import config as config
from test_finance_approval_records import configure as configure
from test_finance_source_fields import actor_for, fields

pytestmark = pytest.mark.django_db


def normalized_record(settings, config, *, project=False):
    from modules.integration.use_cases.finance_approval_source import (
        normalize_finance_approval_source,
    )
    from test_finance_approval_normalization import (
        mapping,
        project_mapping,
        project_payment_source,
        source,
    )

    kind = "PROJECT_PAYMENT" if project else "EXPENSE_CLAIM"
    mapping = project_mapping() if project else mapping()
    mapping["approval_code"] = DEFINITIONS[kind]
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {kind: mapping}
    src = project_payment_source() if project else source()
    controls = json.loads(src.form_json)
    controls[-1]["value"] = ["https://files.feishu.cn/review-original?signature=synthetic"]
    src = replace(src, app_id=APP, approval_code=DEFINITIONS[kind], form_json=json.dumps(controls))
    facts = normalize_finance_approval_source(src, mapping)
    row = FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type=kind,
        source_approval_code=src.approval_code,
        source_instance_code=src.instance_code,
        **facts,
    )
    return row, src


@pytest.mark.parametrize("project", [False, True])
def test_normalized_configured_controls_keep_original_and_integer_lines(
    settings, config, monkeypatch, project
):
    from modules.integration.use_cases import finance_approval_downloads as downloads

    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    row, src = normalized_record(settings, config, project=project)
    body = integration.finance_approval_detail(actor, row.pk)
    assert body["attachments"][0]["download_path"]
    assert "fields" not in body["application"]
    if project:
        from modules.integration.dto.finance_approval_records import FinanceApprovalDetailOut

        assert (
            FinanceApprovalDetailOut.model_validate(body)
            .application.payment_details[0]
            .source_line_no
            == 1
        )
    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", lambda *args: src)
    monkeypatch.setattr(downloads, "download_attachment_bytes", lambda value: b"original")
    response = integration.finance_approval_attachment(actor, row.pk, 0)
    assert b"".join(response.streaming_content) == b"original"
    response.file_to_stream.close()
    if project:
        grant_operation(person, "iam.fin_finance_approval_source_line_no_view", effect="deny")
        assert (
            integration.finance_approval_detail(actor, row.pk)["application"]["payment_details"][0][
                "source_line_no"
            ]
            is None
        )


@pytest.mark.parametrize("stage", ["stored", "fetched", "nested", "stored_shape", "fetched_shape"])
def test_unknown_control_ids_still_block_originals(settings, config, monkeypatch, stage):
    from modules.integration.use_cases import finance_approval_downloads as downloads

    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    row, src = normalized_record(settings, config, project=stage == "nested")
    unknown = {"id": "unconfigured", "name": "amount", "type": "input", "value": "PRIVATE-UNKNOWN"}
    if stage in {"stored", "stored_shape"}:
        if stage == "stored_shape":
            row.application["fields"][1]["value"] = {"nested": "PRIVATE-UNKNOWN"}
        else:
            row.application["fields"].append(unknown)
        row.save()
        assert integration.finance_approval_detail(actor, row.pk)["attachments"] == []
    else:
        controls = json.loads(src.form_json)
        if stage == "fetched_shape":
            controls[1]["value"] = {"nested": "PRIVATE-UNKNOWN"}
        elif stage == "nested":
            controls[1]["value"][0].append(unknown)
        else:
            controls.append(unknown)
        src = replace(src, form_json=json.dumps(controls))
    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", lambda *args: src)
    monkeypatch.setattr(
        downloads,
        "download_attachment_bytes",
        lambda value: pytest.fail("unknown content reached file read"),
    )
    with pytest.raises(PermissionDenied):
        integration.finance_approval_attachment(actor, row.pk, 0)


@pytest.mark.parametrize("stage", ["preview", "locked_apply"])
def test_manual_batch_create_requires_selected_position_edit(settings, config, monkeypatch, stage):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, person = actor_for(
        settings, config.company, "payroll.view_position_costs", "payroll.create_position_costs"
    )
    fields(person, "position_cost")
    position = Position.objects.create(
        position_code="batch-review", position_name="Review", company=config.company
    )
    command = dict(
        position_id=position.pk,
        operation="CREATE",
        month="2026-01",
        mode="FORWARD",
        daily_cost="20.00",
        expected_version=0,
    )
    if stage == "preview":
        grant_operation(person, "iam.fin_position_cost_position_name_edit", effect="deny")
        with pytest.raises(PermissionDenied):
            payroll.preview_position_cost_batch(actor, [command])
    else:
        from modules.payroll.use_cases import position_cost_commands

        preview = payroll.preview_position_cost_batch(actor, [command])
        original = position_cost_commands._prepare

        def revoke(*args, **kwargs):
            result = original(*args, **kwargs)
            if kwargs.get("lock"):
                grant_operation(person, "iam.fin_position_cost_position_name_edit", effect="deny")
            return result

        monkeypatch.setattr(position_cost_commands, "_prepare", revoke)
        with pytest.raises(PermissionDenied):
            payroll.apply_position_cost_batch(
                actor, [command], preview_digest=preview["digest"], idempotency_key=uuid4()
            )
    assert not PositionCostVersion.objects.exists()


def test_receipt_only_reader_keeps_unallocated_without_gross_cash(settings):
    from test_granular_settlement import facts

    ctx = create_settlement_context(settings)
    _, _, receipt, _ = facts(ctx)
    grant_operation(ctx.person, "annotation.view_settlement_receipt")
    fields(ctx.person, "receipt")
    grant_operation(ctx.person, "iam.fin_receipt_cash_amount_view", effect="deny")
    body = annotation.settlement_receipt_detail(ctx.actor, receipt.pk)
    assert Decimal(body["unallocated_amount"]) == Decimal("10.00")
    assert body["cash_amount"] is None


def test_resolve_only_reconcile_and_own_url_need_no_cash_or_ordinary_receipt_original(settings):
    from modules.annotation.models import ProjectQuote, QuotationAdjustment, QuotationAmendment
    from test_granular_settlement import facts

    ctx = create_settlement_context(settings)
    _, _, receipt, allocation = facts(ctx)
    receipt.amount = Decimal("80.00")
    receipt.save(update_fields=["amount"])
    allocation.amount = Decimal("80.00")
    allocation.save(update_fields=["amount"])
    for code in ("view_quotation", "resolve_quotation_adjustment"):
        grant_operation(ctx.person, "annotation." + code)
    fields(ctx.person, "receipt")
    grant_operation(ctx.person, "iam.fin_invoice_amount_view")
    for code in ("cash_amount_view", "evidence_url_view", "evidence_url_export"):
        grant_operation(ctx.person, "iam.fin_receipt_" + code, effect="deny")
    quote = ProjectQuote.objects.create(project=ctx.project)
    amendment = QuotationAmendment.objects.create(
        project=ctx.project,
        quote=quote,
        base_version=1,
        before={},
        after={},
        actor=ctx.actor,
        idempotency_key="review",
        preview_fingerprint="a" * 64,
        request_hash="b" * 64,
        reason="synthetic",
    )
    row = QuotationAdjustment.objects.create(
        project=ctx.project, batch=ctx.batch, amendment=amendment, before={}, target_amount="80.00"
    )
    body = annotation.quotation_adjustment_resolution_context(ctx.actor, row.pk)
    assert body["available_methods"] == ["RECONCILE"]
    result = annotation.quotation_adjustment_resolve(
        ctx.actor,
        row.pk,
        dict(
            version=1,
            method="RECONCILE",
            amount="0.00",
            evidence_url="https://example.com/resolution-only",
            reference="resolution-review",
            reason="checked",
            idempotency_key="resolution-review",
        ),
    )
    assert result["resolutions"][0]["evidence_url"] == "https://example.com/resolution-only"
    grant_operation(ctx.person, "iam.fin_receipt_resolution_evidence_url_export", effect="deny")
    assert (
        annotation.quotation_adjustment_resolution_context(ctx.actor, row.pk)["adjustment"][
            "resolutions"
        ][0]["evidence_url"]
        is None
    )


def test_invoice_only_original_does_not_grant_later_receipt_facts(settings, monkeypatch):
    from modules.integration.models import FileObject
    from modules.integration.use_cases import controlled_files
    from test_granular_settlement import facts

    ctx = create_settlement_context(settings)
    invoice, *_ = facts(ctx)
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    fields(ctx.person, "invoice")
    for key in ("received_amount", "outstanding_amount", "receipt_status"):
        grant_operation(ctx.person, "iam.fin_invoice_" + key + "_view", effect="deny")
    row = FileObject.objects.create(
        status="READY",
        project=ctx.project,
        uploader=ctx.actor,
        purpose="INVOICE",
        storage_key="uploads/invoice-review.png",
        size=8,
        checksum="a" * 64,
        original_name="invoice.png",
        content_type="image/png",
    )
    monkeypatch.setattr(
        controlled_files,
        "get_file_storage",
        lambda row: SimpleNamespace(
            exists=lambda key: True, open=lambda *args: BytesIO(b"original")
        ),
    )
    response = integration.download_file(ctx.actor, row.pk)
    assert b"".join(response.streaming_content) == b"original"
    response.file_to_stream.close()
    body = annotation.settlement_invoice_detail(ctx.actor, invoice.pk)
    assert all(
        body[key] is None for key in ("received_amount", "outstanding_amount", "receipt_status")
    )
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    with pytest.raises(PermissionDenied):
        integration.download_file(ctx.actor, row.pk)


def test_manual_update_delete_keep_their_narrow_edit_requirements(settings, config, monkeypatch):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, person = actor_for(
        settings,
        config.company,
        "payroll.view_position_costs",
        "payroll.change_position_costs",
        "payroll.delete_position_costs",
    )
    fields(person, "position_cost")
    position = Position.objects.create(
        position_code="narrow-review", position_name="Review", company=config.company
    )
    row = PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 1, 1),
        daily_cost=Decimal("10.00"),
    )
    grant_operation(person, "iam.fin_position_cost_position_name_edit", effect="deny")
    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_commands._handoff_position_cost_changes",
        lambda ids: None,
    )
    command = dict(
        position_id=position.pk,
        operation="UPDATE",
        month="2026-01",
        mode="FORWARD",
        daily_cost="20.00",
        expected_version=row.version,
    )
    preview = payroll.preview_position_cost_batch(actor, [command])
    result = payroll.apply_position_cost_batch(
        actor, [command], preview_digest=preview["digest"], idempotency_key=uuid4()
    )
    assert result["groups"][0]["status"] == "APPLIED"
    row.refresh_from_db()
    assert row.daily_cost == Decimal("20.00")
    grant_operation(person, "iam.fin_position_cost_daily_cost_edit", effect="deny")
    command.update(operation="DELETE", mode=None, daily_cost=None, expected_version=row.version)
    preview = payroll.preview_position_cost_batch(actor, [command])
    result = payroll.apply_position_cost_batch(
        actor, [command], preview_digest=preview["digest"], idempotency_key=uuid4()
    )
    assert result["groups"][0]["status"] == "APPLIED"
    row.refresh_from_db()
    assert row.deleted_at is not None


def test_original_dependencies_match_declared_contents_and_url_has_own_action():
    invoice = FINANCE_FIELDS["invoice"]
    assert set(invoice["invoice_file"].original_dependencies) == set(invoice) - {
        "invoice_file",
        "received_amount",
        "outstanding_amount",
        "receipt_status",
    }
    receipt = FINANCE_FIELDS["receipt"]
    assert receipt["unallocated_amount"].dependencies == ("amount",)
    assert receipt["resolution_evidence_url"].actions == ("view", "edit", "export")
    assert set(receipt["resolution_evidence_url"].original_dependencies) == {
        "amount",
        "resolution_method",
        "resolution_receipt",
        "resolution_target_project",
        "resolution_reference",
        "resolution_reason",
    }
    assert not set(receipt["evidence_url"].original_dependencies) & {
        key for key in receipt if key.startswith("resolution_")
    }
