"""Finance records one invoice for the exact, PMO-authorized application."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.iam.services import require_finance_fields, require_finance_workspace
from modules.integration.services import prepare_file_reference, validate_file_reference
from modules.organization.services import lock_structure_mutation

from ..invoice_money import invoice_detail_values
from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceivable,
)
from ..settlement_schemas import BillingApplicationInvoiceCreate
from .finance_projection import require_payload

BUYER_FIELDS = (
    "customer_full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
)


def validate_invoice_date(issued_on):
    if issued_on > timezone.localdate():
        raise HttpError(422, "开票日期不能晚于今天")


def require_available_invoice(invoice_no, file_id):
    if SettlementInvoice.objects.filter(invoice_no=invoice_no).exists():
        raise HttpError(409, "发票号码已登记")
    if SettlementInvoice.objects.filter(invoice_file_id=file_id, status="ISSUED").exists():
        raise HttpError(409, "该发票文件已关联有效发票，请核对")


def _payload(data):
    payload = validated(BillingApplicationInvoiceCreate, data)
    payload["invoice_no"] = payload["invoice_no"].strip()
    if not payload["invoice_no"] or not payload["idempotency_key"].strip():
        raise HttpError(422, "发票号码和请求标识不能为空")
    validate_invoice_date(payload["issued_on"])
    return payload


def _locked_input(actor, data, payload):
    from .billing_applications import lock_application, require_application_access

    lock_structure_mutation()
    application, members = lock_application(actor, payload["application_id"])
    require_application_access(actor, members, finance=True)
    context = require_finance_workspace(actor)
    require_payload(
        actor,
        "invoice",
        data,
        owners=tuple(member.batch.project.pm_id for member in members),
        protocol=("application_id",),
        context=context,
    )
    for owner in {member.batch.project.pm_id for member in members}:
        require_finance_fields(
            actor, "invoice", ("amount",), action="view", owner_person_id=owner, context=context
        )
    return application, members, context


def validate_invoice_application(application, members, version):
    from .billing_applications import validate_application_targets

    if application.version != version or application.status != "SUBMITTED":
        raise HttpError(409, "开票申请已变化、退回或已处理，请刷新")
    if application.total_amount <= 0:
        raise HttpError(422, "零金额申请请确认无需开票")
    validate_application_targets(application, members)


def create_billing_application_invoice(actor, data):
    from .settlements import _actor, _invoice_write_result, _replay

    actor = _actor(actor)
    require_finance_workspace(actor)
    payload = _payload(data)
    with transaction.atomic():
        application, members, context = _locked_input(actor, data, payload)
        replay = _replay(SettlementInvoice, actor, payload)
        if replay:
            return _invoice_write_result(actor, replay, finance_context=context)
        validate_invoice_application(application, members, payload["version"])
        project_id = members[0].batch.project_id
    prepared = prepare_file_reference(
        actor, payload["invoice_file_id"], project_id=project_id, purpose="INVOICE"
    )
    try:
        return _create(actor, data, prepared=prepared)
    except IntegrityError:
        raise HttpError(409, "发票号码或申请状态发生冲突，请刷新核对") from None


@transaction.atomic
def _create(actor, data, *, prepared):
    from .acceptance_billing import _complete_zero_request, sync_billing_completion
    from .billing_application_company import confirmed_values
    from .billing_applications import sync_application_completion
    from .settlements import _actor, _audit, _hash, _invoice_write_result, _replay
    from .stage_invoice_lifecycle import sync_stage_invoice_status

    actor = _actor(actor)
    payload = _payload(data)
    application, members, context = _locked_input(actor, data, payload)
    replay = _replay(SettlementInvoice, actor, payload)
    if replay:
        return _invoice_write_result(actor, replay, finance_context=context)
    validate_invoice_application(application, members, payload["version"])
    file = validate_file_reference(
        actor,
        payload["invoice_file_id"],
        project_id=members[0].batch.project_id,
        purpose="INVOICE",
        write=True,
        prepared=prepared,
    )
    require_available_invoice(payload["invoice_no"], file.pk)
    try:
        details = invoice_detail_values({**payload, "amount": application.total_amount})
    except ValueError as exc:
        raise HttpError(422, str(exc)) from None
    invoice = SettlementInvoice.objects.create(
        project=None,
        group=None,
        billing_application=application,
        company=application.company,
        company_snapshot=application.company_snapshot,
        actor=actor,
        amount=application.total_amount,
        invoice_no=payload["invoice_no"],
        issued_on=payload["issued_on"],
        evidence_url="",
        invoice_file=file,
        idempotency_key=payload["idempotency_key"],
        request_hash=_hash(payload),
        confirmed_by=actor,
        confirmed_at=timezone.now(),
        **details,
    )
    for member in members:
        if member.target_amount == 0:
            if member.billing_request.status != "COMPLETED":
                _complete_zero_request(
                    actor,
                    member.billing_request,
                    project=member.batch.project,
                    reason="同申请正金额批次开票完成，零金额批次无需开票",
                )
            continue
        terms = application.company_snapshot.get("payment_terms_days")
        try:
            due = payload["issued_on"] + timedelta(days=terms) if terms is not None else None
        except (OverflowError, TypeError):
            raise HttpError(422, "申请账期无效，请退回 PMO 核对") from None
        allocation = InvoiceAllocation.objects.create(
            invoice=invoice,
            batch=member.batch,
            amount=member.target_amount,
            **{key: confirmed_values(application)[key] for key in BUYER_FIELDS},
        )
        SettlementReceivable.objects.create(
            project=member.batch.project,
            batch=member.batch,
            invoice_allocation=allocation,
            amount=member.target_amount,
            due_date=due,
        )
        sync_billing_completion(member.batch)
    sync_application_completion(application)
    _audit(actor, invoice, "settlement.invoice_created")
    for project_id in sorted({member.batch.project_id for member in members}):
        sync_stage_invoice_status(actor, project_id)
    return _invoice_write_result(actor, invoice, finance_context=context)


@transaction.atomic
def reverse_billing_application_invoice(actor, invoice_id, data):
    from .acceptance_billing import _reopen_zero_request, sync_billing_completion
    from .billing_applications import lock_application, return_after_invoice_reversal
    from .settlements import _invoice_write_result, _reverse_document
    from .stage_invoice_lifecycle import sync_stage_invoice_status

    lock_structure_mutation()
    pointer = get_object_or_404(SettlementInvoice, pk=invoice_id, billing_application__isnull=False)
    application, members = lock_application(
        actor,
        pointer.billing_application_id,
        operation="annotation.reverse_settlement_invoice",
        ledger=True,
    )
    require_payload(
        actor,
        "invoice",
        data,
        owners=tuple(m.batch.project.pm_id for m in members),
        aliases={"evidence_url": "reversal_evidence_url"},
    )
    invoice = SettlementInvoice.objects.select_for_update().get(pk=pointer.pk)
    if ReceiptAllocation.objects.filter(
        receivable__invoice_allocation__invoice=invoice, status="POSTED", receipt__status="POSTED"
    ).exists():
        raise HttpError(409, "请先冲销关联回款分配")
    _reverse_document(actor, invoice, data)
    for member in members:
        if member.target_amount == 0 and member.billing_request.status == "COMPLETED":
            _reopen_zero_request(
                actor,
                member.billing_request,
                project=member.batch.project,
                reason="同申请正金额发票已冲销，零金额批次恢复待处理",
            )
        sync_billing_completion(member.batch)
    return_after_invoice_reversal(actor, application)
    for project_id in sorted({member.batch.project_id for member in members}):
        sync_stage_invoice_status(actor, project_id)
    return _invoice_write_result(actor, invoice)
