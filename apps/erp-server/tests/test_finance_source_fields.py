"""Financial source reads never disclose denied copies or stale original bytes."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services as annotation
from modules.iam.finance_field_catalog import FINANCE_FIELDS
from modules.integration import services as integration
from modules.integration.models import FinanceApprovalRecord
from modules.payroll import services as payroll
from test_contract_projection import source as source
from test_finance_approval_records import APP, DEFINITIONS, TENANT
from test_finance_approval_records import config as config
from test_finance_approval_records import configure as configure

pytestmark = pytest.mark.django_db


def actor_for(settings, company, *codes):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    settings.FEISHU_ALLOWED_TENANT_KEYS = [*settings.FEISHU_ALLOWED_TENANT_KEYS, TENANT]
    person.company = company
    person.save(update_fields=["company"])
    for code in codes:
        grant_operation(person, code)
    return actor, person


def fields(person, resource):
    grant_operation(person, "iam.access_finance")
    for field in FINANCE_FIELDS[resource].values():
        for action in field.actions:
            grant_operation(person, field.code(action))


def contract(source):
    from modules.integration.services import contract_field_status

    return annotation.apply_contract_source_row(
        source.pk,
        "field-row",
        1,
        {
            "合同名称": "safe",
            "合同总金额": "98765.43",
            "AI提取结果": "98765.43",
            "合同主要条款（付款周期/单价/计价方式/付款周期及方式等）": "98765.43",
        },
        contract_field_status(source.field_mapping),
    )


def test_contract_workspace_then_hidden_copies(settings, source):
    actor, person = actor_for(settings, source.company, "annotation.view_contracts")
    row = contract(source)
    with pytest.raises(PermissionDenied):
        annotation.get_contract(actor, row.pk)
    fields(person, "contract")
    grant_operation(person, "iam.fin_contract_amount_view", effect="deny")
    body = annotation.get_contract(actor, row.pk)
    assert "98765.43" not in json.dumps(body, default=str)
    assert body["field_access"]["amount"]["read"] == "hidden"
    assert body["source_entry_url"] is None
    assert annotation.list_contracts(actor)["items"][0]["amount"] is None


def approval(config, *, widgets=False):
    return FinanceApprovalRecord.objects.create(
        config=config,
        app_id=APP,
        tenant_key=TENANT,
        approval_type="EXPENSE_CLAIM",
        source_approval_code=DEFINITIONS["EXPENSE_CLAIM"],
        source_instance_code="instance-fields",
        approved_amount=Decimal("98765.43"),
        currency="CNY",
        application={
            "serial_number": "safe",
            "requested_amount": "98765.43",
            "payment_details": [{"amount": "98765.43", "reason": "98765.43"}],
            **({"fields": [{"value": {"nested": ["PRIVATE-WIDGET"]}}]} if widgets else {}),
        },
    )


def test_approval_canonical_projection_discards_arbitrary_json(settings, config):
    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    row = approval(config, widgets=True)
    for key in ("requested_amount", "approved_amount", "payment_amount"):
        grant_operation(person, f"iam.fin_finance_approval_{key}_view", effect="deny")
    body = integration.finance_approval_detail(actor, row.pk)
    encoded = json.dumps(body, default=str)
    assert "PRIVATE-WIDGET" not in encoded
    assert "98765.43" not in encoded
    assert body["application"]["source_fields_status"] == "unavailable"
    assert body["field_access"]["approved_amount"]["read"] == "hidden"


def test_approval_original_rechecks_field_after_fetch(settings, config, monkeypatch):
    from modules.integration.use_cases import finance_approval_downloads as downloads
    from test_finance_source_review import normalized_record

    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    row, src = normalized_record(settings, config)
    fetched = []

    def fetch(*args, **kwargs):
        fetched.append(True)
        grant_operation(person, "iam.fin_finance_approval_attachments_export", effect="deny")
        return src

    monkeypatch.setattr(downloads.FeishuFinanceApprovalClient, "fetch_instance", fetch)
    monkeypatch.setattr(downloads, "download_attachment_bytes", lambda value: b"secret")
    with pytest.raises(PermissionDenied):
        integration.finance_approval_attachment(actor, row.pk, 0)
    assert fetched == [True]


def test_position_cost_hidden_exact_rates_and_raw_resolver_preserved(settings, config):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, person = actor_for(settings, config.company, "payroll.view_position_costs")
    fields(person, "position_cost")
    position = Position.objects.create(
        position_code="field-cost", position_name="cost", company=config.company
    )
    PositionCostVersion.objects.create(
        position=position,
        position_name=position.position_name,
        effective_month=date(2026, 1, 1),
        daily_cost=Decimal("98765.43"),
        source_reference="98765.43",
    )
    grant_operation(person, "iam.fin_position_cost_daily_cost_view", effect="deny")
    body = payroll.list_position_costs(actor, mode="history")
    assert "98765.43" not in json.dumps(body, default=str)
    assert body["items"][0]["hourly_cost"] is None
    assert body["field_access"]["daily_cost"]["read"] == "hidden"
    assert not payroll.can_manage_position_costs(actor)
    raw = payroll.resolve_position_cost(
        business_month=date(2026, 2, 1),
        position_id=position.pk,
        company_id=config.company_id,
    )
    assert raw.daily_cost == Decimal("98765.43")


def test_position_cost_create_checks_fields_before_write(settings, config):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, person = actor_for(
        settings, config.company, "payroll.view_position_costs", "payroll.create_position_costs"
    )
    fields(person, "position_cost")
    Position.objects.create(
        position_code="field-create", position_name="cost", company=config.company
    )
    grant_operation(person, "iam.fin_position_cost_daily_cost_edit", effect="deny")
    with pytest.raises(PermissionDenied):
        payroll.create_position_cost(
            actor, position_name="cost", effective_month="2026-01", daily_cost="10.00"
        )
    assert not PositionCostVersion.objects.exists()


def test_invoice_original_rechecks_after_storage_open(settings, monkeypatch):
    from io import BytesIO

    from granular_settlement_helpers import create_settlement_context
    from modules.integration.models import FileObject
    from modules.integration.use_cases import controlled_files

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    fields(ctx.person, "invoice")
    row = FileObject.objects.create(
        status="READY",
        project=ctx.project,
        uploader=ctx.actor,
        purpose="INVOICE",
        storage_key="uploads/field-invoice.png",
        size=6,
        checksum="a" * 64,
        original_name="invoice.png",
        content_type="image/png",
    )
    stream = BytesIO(b"secret")

    def open_file(*args):
        grant_operation(ctx.person, "iam.fin_invoice_invoice_file_export", effect="deny")
        return stream

    monkeypatch.setattr(
        controlled_files,
        "get_file_storage",
        lambda row: SimpleNamespace(exists=lambda key: True, open=open_file),
    )
    with pytest.raises(PermissionDenied):
        integration.download_file(ctx.actor, row.pk)
    assert stream.closed


def test_quotation_resolution_gate_preserves_project_list(settings):
    from granular_settlement_helpers import create_settlement_context

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_quotation")
    grant_operation(ctx.person, "annotation.resolve_quotation_adjustment")
    assert annotation.quotation_adjustments(ctx.actor, ctx.project.pk)["count"] == 0
    with pytest.raises(PermissionDenied):
        annotation.quotation_adjustment_resolution_context(ctx.actor, 999999)


def test_resolution_fields_are_independent_from_ordinary_receipt_edits():
    from modules.annotation.use_cases.quotation_finance_access import COMMON, INPUTS

    receipt = FINANCE_FIELDS["receipt"]
    ordinary = ("reference", "reason")
    ordinary_edits = {
        receipt[key].code("edit") for key in ordinary if "edit" in receipt[key].actions
    }
    for key in ("method", "receipt", "target_project", "evidence_url", "reference", "reason"):
        field = receipt.get("resolution_" + key)
        assert field is not None
        assert "edit" in field.actions
        # Ordinary receipt grants never unlock or gate a resolution field.
        assert field.code("edit") not in ordinary_edits
        assert not set(ordinary) & set(field.dependencies)
    # Resolution payloads are authorized only through their own resolution_* fields.
    assert not set(ordinary) & set(COMMON)
    assert not set(ordinary) & set(INPUTS.values())
    # The receipt reference stays an immutable source fact.
    assert "edit" not in receipt["reference"].actions
    # Cash corrections edit the ordinary receipt reason (78094087), never the resolution one.
    assert "edit" in receipt["reason"].actions
    assert not any(dep.startswith("resolution_") for dep in receipt["reason"].dependencies)


def test_cost_history_and_import_original_obey_current_field_rights(settings, config, monkeypatch):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostImportArchive

    actor, person = actor_for(
        settings,
        config.company,
        "payroll.view_position_costs",
        "payroll.create_position_costs",
        "payroll.import_position_costs",
    )
    fields(person, "position_cost")
    position = Position.objects.create(
        position_code="history-cost", position_name="cost", company=config.company
    )
    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_commands._handoff_position_cost_changes",
        lambda ids: None,
    )
    payroll.create_position_cost(
        actor,
        position_name=position.position_name,
        effective_month="2026-01",
        daily_cost="98765.43",
    )
    archive = PositionCostImportArchive.objects.create(
        actor=actor, company=config.company, status="SOURCE", content_checksum="a" * 64
    )
    grant_operation(person, "iam.fin_position_cost_daily_cost_view", effect="deny")
    history = payroll.list_position_cost_changes(actor)
    assert "98765.43" not in json.dumps(history, default=str)
    assert history["items"][0]["commands"][0]["daily_cost"] is None
    assert history["items"][0]["after"][0]["daily_cost"] is None
    with pytest.raises(PermissionDenied):
        payroll.position_cost_import_file_access(
            actor, archive.pk, purpose="POSITION_COST_IMPORT_SOURCE"
        )


def test_unknown_approval_widget_blocks_original_even_with_all_registered_grants(settings, config):
    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    row = approval(config, widgets=True)
    row.attachments = [
        {
            "status": "CONTROLLED",
            "source_reference": "urlsha256-synthetic",
            "source_field_id": "file",
        }
    ]
    row.save()
    assert integration.finance_approval_detail(actor, row.pk)["attachments"] == []
    with pytest.raises(PermissionDenied):
        integration.finance_approval_attachment(actor, row.pk, 0)


def test_approval_job_cannot_copy_hidden_source_status(settings, config):
    from test_finance_approval_records import observe

    actor, person = actor_for(settings, config.company, "integration.view_finance_approval")
    fields(person, "finance_approval")
    job = observe()
    grant_operation(person, "iam.fin_finance_approval_source_status_view", effect="deny")
    body = integration.finance_approval_detail(actor, job.record_id)
    assert body["jobs"][0]["event_status"] is None


def test_cost_http_hidden_slots_and_empty_form_metadata(settings, config, client):
    from modules.iam.models import FeishuIdentity

    actor, person = actor_for(settings, config.company, "payroll.view_position_costs")
    fields(person, "position_cost")
    grant_operation(person, "iam.fin_position_cost_position_name_view", effect="deny")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get("/api/v1/payroll/position-costs")
    assert response.status_code == 200
    assert response.json()["field_access"]["position_name"]["read"] == "hidden"
    capabilities = annotation.capabilities(actor)
    assert capabilities["finance_fields"]["position_cost"]["daily_cost"]["editable"]


@pytest.mark.parametrize("endpoint", ["info", "preview", "download"])
def test_invoice_old_file_url_is_denied_for_all_byte_routes(settings, client, endpoint):
    from granular_settlement_helpers import create_settlement_context
    from modules.integration.models import FileObject
    from test_contract_api import login

    ctx = create_settlement_context(settings)
    grant_operation(ctx.person, "annotation.view_settlement_invoice")
    fields(ctx.person, "invoice")
    row = FileObject.objects.create(
        status="READY",
        project=ctx.project,
        uploader=ctx.actor,
        purpose="INVOICE",
        storage_key="uploads/old-field-invoice.png",
        size=6,
        checksum="a" * 64,
        original_name="invoice.png",
        content_type="image/png",
    )
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    login(client, ctx.actor)
    assert client.get(f"/api/v1/integrations/files/{row.pk}/{endpoint}").status_code == 403


def test_contract_historical_original_hidden_and_direct_preview_denied(settings, source, client):
    from modules.integration.models import ContractAttachment
    from test_contract_api import login
    from test_contract_attachments import project

    actor, person = actor_for(settings, source.company, "annotation.view_contracts")
    fields(person, "contract")
    row = project(source)
    attachment = ContractAttachment.objects.get()
    attachment.status = "READY"
    attachment.current = False
    attachment.storage_key = "contract-attachments/synthetic.pdf"
    attachment.save()
    grant_operation(person, "iam.fin_contract_terms_view", effect="deny")
    assert annotation.get_contract(actor, row.pk)["attachments"] == []
    login(client, actor)
    url = f"/api/v1/annotation-projects/contracts/{row.pk}/attachments/{attachment.pk}"
    assert client.get(url).status_code == 403
    assert client.get(url + "?preview=true").status_code == 403


def test_finance_resolution_history_projects_identity_and_original_links(settings):
    from granular_settlement_helpers import create_settlement_context
    from modules.annotation.models import ProjectQuote, QuotationAdjustment, QuotationAmendment
    from modules.annotation.models.quotation_amendments import QuotationAdjustmentResolution
    from test_granular_settlement import facts

    ctx = create_settlement_context(settings)
    _, _, receipt, _ = facts(ctx)
    for code in ("view_quotation", "resolve_quotation_adjustment"):
        grant_operation(ctx.person, "annotation." + code)
    fields(ctx.person, "invoice")
    fields(ctx.person, "receipt")
    quote = ProjectQuote.objects.create(project=ctx.project)
    amendment = QuotationAmendment.objects.create(
        project=ctx.project,
        quote=quote,
        base_version=1,
        before={},
        after={},
        actor=ctx.actor,
        idempotency_key="fields",
        preview_fingerprint="a" * 64,
        request_hash="b" * 64,
        reason="synthetic",
    )
    adjustment = QuotationAdjustment.objects.create(
        project=ctx.project, batch=ctx.batch, amendment=amendment, before={}, target_amount="79.00"
    )
    QuotationAdjustmentResolution.objects.create(
        adjustment=adjustment,
        method="REFUND",
        amount="1.00",
        receipt=receipt,
        evidence_url="https://example.com/private-original",
        reference="synthetic-refund",
        reason="synthetic",
        actor=ctx.actor,
        idempotency_key="synthetic-refund",
        request_hash="c" * 64,
        facts={},
    )
    assert annotation.quotation_adjustment_resolution_context(ctx.actor, adjustment.pk)[
        "available_methods"
    ] == ["RECONCILE"]
    grant_operation(ctx.person, "iam.fin_receipt_resolution_receipt_view", effect="deny")
    grant_operation(ctx.person, "iam.fin_receipt_resolution_evidence_url_export", effect="deny")
    body = annotation.quotation_adjustment_resolution_context(ctx.actor, adjustment.pk)
    assert body["adjustment"]["resolutions"][0]["receipt_id"] is None
    assert body["adjustment"]["resolutions"][0]["evidence_url"] is None
    grant_operation(ctx.person, "iam.access_finance", effect="deny")
    project_body = annotation.quotation_adjustments(ctx.actor, ctx.project.pk)
    assert project_body["items"][0]["target_amount"] == Decimal("79.00")
    assert project_body["items"][0]["resolutions"][0]["receipt_id"] == receipt.pk


def test_cost_apply_rechecks_field_rights_after_locked_preparation(settings, config, monkeypatch):
    from uuid import uuid4

    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion
    from modules.payroll.use_cases import position_cost_commands

    actor, person = actor_for(
        settings, config.company, "payroll.view_position_costs", "payroll.create_position_costs"
    )
    fields(person, "position_cost")
    position = Position.objects.create(
        position_code="lock-cost", position_name="cost", company=config.company
    )
    commands = [
        {
            "position_id": position.pk,
            "operation": "CREATE",
            "month": "2026-01",
            "mode": "FORWARD",
            "daily_cost": "10.00",
            "expected_version": 0,
        }
    ]
    preview = payroll.preview_position_cost_batch(actor, commands)
    original = position_cost_commands._prepare

    def revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        if kwargs.get("lock"):
            grant_operation(person, "iam.fin_position_cost_daily_cost_edit", effect="deny")
        return result

    monkeypatch.setattr(position_cost_commands, "_prepare", revoke)
    with pytest.raises(PermissionDenied):
        payroll.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
        )
    assert not PositionCostVersion.objects.exists()


def test_receipt_original_does_not_require_unrelated_resolution_fields(settings, config):
    from modules.iam.services import finance_field_access

    actor, person = actor_for(settings, config.company)
    fields(person, "receipt")
    for key in FINANCE_FIELDS["receipt"]:
        if key.startswith("resolution_"):
            grant_operation(person, f"iam.fin_receipt_{key}_view", effect="deny")
    access = finance_field_access(actor, "receipt", owner_person_id=person.pk)
    assert access["evidence_url"]["exportable"]
    assert access["reversal_evidence_url"]["exportable"]


def test_cost_hidden_name_does_not_control_page_order(settings, config):
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostVersion

    actor, person = actor_for(settings, config.company, "payroll.view_position_costs")
    fields(person, "position_cost")
    ids = []
    for name in ("Z-hidden", "A-hidden"):
        position = Position.objects.create(
            position_code=name, position_name=name, company=config.company
        )
        row = PositionCostVersion.objects.create(
            position=position,
            position_name=name,
            effective_month=date(2026, 1, 1),
            daily_cost=Decimal("1.00"),
        )
        ids.append(row.pk)
    grant_operation(person, "iam.fin_position_cost_position_name_view", effect="deny")
    assert payroll.list_position_costs(actor, mode="history", limit=1)["items"][0]["id"] == ids[0]
