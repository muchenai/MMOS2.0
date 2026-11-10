"""One invoice header per approved group; project totals derive from allocations."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.iam.services import require_finance_workspace
from modules.organization.services import lock_structure_mutation

from ..invoice_money import invoice_detail_values
from ..models import AcceptanceBatch, AcceptanceBillingRequest
from ..models.acceptance_groups import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceGroupHandoff,
)
from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementInvoice,
    SettlementReceivable,
)
from ..settlement_schemas import SettlementGroupInvoiceCreate
from .access import check_url, project_for_actor, visible_projects
from .billing_closure import financial_status_allowed
from .finance_projection import require_payload
from .settlement_access import operation_allowed, operation_rows, require_operation

ZERO = Decimal("0.00")


def group_invoice_rows(
    actor, *, authorization, permission_code="annotation.view_settlement_invoice"
):
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        permission_code,
        "pm_id",
        authorization=authorization,
    )
    members = AcceptanceApprovalMember.objects.filter(group_id=OuterRef("group_id"))
    forbidden = members.exclude(batch__project_id__in=projects.values("pk"))
    return SettlementInvoice.objects.alias(
        _has_members=Exists(members), _hidden_members=Exists(forbidden)
    ).filter(
        Q(project_id__in=projects.values("pk"))
        | Q(group_id__isnull=False, _has_members=True, _hidden_members=False)
    )


def group_projects(group):
    return {member.batch.project_id: member.batch.project for member in group.members.all()}


def can_reverse_group_invoice(actor, invoice, *, authorization):
    return all(
        financial_status_allowed(project)
        and operation_allowed(
            actor, project, "annotation.reverse_settlement_invoice", authorization=authorization
        )
        for project in group_projects(invoice.group).values()
    )


def _lock_group(actor, group_id, operation):
    group = get_object_or_404(AcceptanceApprovalGroup, pk=group_id)
    project_ids = sorted(set(group.members.values_list("batch__project_id", flat=True)))
    if not project_ids:
        raise HttpError(409, "验收组没有有效分项")
    for project_id in project_ids:
        project = project_for_actor(actor, project_id, lock=True)
        require_operation(actor, project, "annotation.view_settlement_invoice")
        require_operation(actor, project, operation)
        if not financial_status_allowed(project):
            raise HttpError(409, "组内项目当前不允许财务处理")
    batches = {
        batch.pk: batch
        for batch in AcceptanceBatch.objects.select_for_update()
        .filter(approval_group_member__group=group)
        .order_by("pk")
    }
    group = AcceptanceApprovalGroup.objects.select_for_update().get(pk=group_id)
    handoff = get_object_or_404(AcceptanceGroupHandoff.objects.select_for_update(), group=group)
    return group, handoff, batches


def sync_group_invoice_work(group_id):
    from .acceptance_group_handoff import group_work_evidence

    handoff = AcceptanceGroupHandoff.objects.select_for_update().filter(group_id=group_id).first()
    if not handoff or not handoff.finance_work_item_id:
        return
    members = AcceptanceApprovalMember.objects.filter(group_id=group_id)
    requests = AcceptanceBillingRequest.objects.filter(
        batch__approval_group_member__group_id=group_id
    )
    complete = (
        requests.count() == members.count() and not requests.exclude(status="COMPLETED").exists()
    )
    item = handoff.finance_work_item
    target = "DONE" if complete else "OPEN"
    fields = ["evidence"]
    item.evidence = group_work_evidence(handoff.group)
    if item.status != target:
        item.status = target
        item.completed_at = timezone.now() if complete else None
        fields.extend(["status", "completed_at"])
    item.save(update_fields=fields)


def create_group_invoice(actor, data):
    from modules.integration.services import prepare_file_reference

    from .settlements import _actor, _invoice_write_result, _replay

    actor = _actor(actor)
    require_finance_workspace(actor)
    payload = validated(SettlementGroupInvoiceCreate, data)
    payload["invoice_no"] = payload["invoice_no"].strip()
    if not payload["invoice_no"] or not payload["idempotency_key"].strip():
        raise HttpError(422, "发票号码和请求标识不能为空")
    # Keep existing group-wide permission and replay rules ahead of remote IO.
    with transaction.atomic():
        lock_structure_mutation()
        _group, _handoff, batches = _lock_group(
            actor,
            payload["group_id"],
            "annotation.create_settlement_invoice",
        )
        require_payload(
            actor,
            "invoice",
            data,
            owners=tuple(batch.project.pm_id for batch in batches.values()),
            protocol=("group_id", "batch_id"),
        )
        if payload["issued_on"] > timezone.localdate():
            raise HttpError(422, "开票日期不能晚于今天")
        if payload["evidence_url"]:
            check_url(payload["evidence_url"])
        replay = _replay(SettlementInvoice, actor, payload)
        if replay:
            return _invoice_write_result(actor, replay)
        owner = batches.get(payload["allocations"][0]["batch_id"])
        if owner is None:
            raise HttpError(422, "发票分项不属于本验收组")
    prepared = prepare_file_reference(
        actor,
        payload["invoice_file_id"],
        project_id=owner.project_id,
        purpose="INVOICE",
    )
    return _create_group_invoice(actor, data, prepared=prepared)


@transaction.atomic
def _create_group_invoice(actor, data, *, prepared):
    from .acceptance_billing import _complete_zero_request, sync_billing_completion
    from .settlements import _actor, _audit, _hash, _invoice_write_result, _replay

    actor = _actor(actor)
    require_finance_workspace(actor)
    payload = validated(SettlementGroupInvoiceCreate, data)
    payload["invoice_no"] = payload["invoice_no"].strip()
    if not payload["invoice_no"] or not payload["idempotency_key"].strip():
        raise HttpError(422, "发票号码和请求标识不能为空")
    lock_structure_mutation()
    group, handoff, batches = _lock_group(
        actor, payload["group_id"], "annotation.create_settlement_invoice"
    )
    context = require_finance_workspace(actor)
    require_payload(
        actor,
        "invoice",
        data,
        owners=tuple(batch.project.pm_id for batch in batches.values()),
        protocol=("group_id", "batch_id"),
        context=context,
    )
    if payload["issued_on"] > timezone.localdate():
        raise HttpError(422, "开票日期不能晚于今天")
    if payload["evidence_url"]:
        check_url(payload["evidence_url"])
    replay = _replay(SettlementInvoice, actor, payload)
    if replay:
        return _invoice_write_result(actor, replay, finance_context=context)
    from .acceptance_company import (
        billing_company_values,
        require_billing_company,
        require_frozen_company,
        require_invoice_company,
    )
    from .customer_companies import company_snapshot

    company = require_invoice_company(group)
    for batch in batches.values():
        if require_frozen_company(batch, batch.project).pk != company.pk:
            raise HttpError(409, "验收组公司主体冲突，请先完成来源核对")
    if handoff.status != "READY":
        raise HttpError(409, "验收组尚未完成财务交接")
    requests = {
        row.batch_id: row
        for row in AcceptanceBillingRequest.objects.select_for_update()
        .filter(batch_id__in=batches)
        .order_by("pk")
    }
    if set(requests) != set(batches) or any(
        batch.status != "ACCEPTED" for batch in batches.values()
    ):
        raise HttpError(409, "验收或开票事项不完整")
    for request in requests.values():
        require_billing_company(request, expected_company=company)
    targets = {
        key: row.current_target_amount if row.current_target_amount is not None else row.amount
        for key, row in requests.items()
    }
    if any(value < 0 for value in targets.values()):
        raise HttpError(409, "验收组应开票金额异常，请先核对")
    positive = {key: value for key, value in targets.items() if value > 0}
    lines = payload["allocations"]
    if not positive or sum(targets.values(), ZERO) != payload["amount"]:
        raise HttpError(422, "票面金额须等于验收组当前应开票合计；零金额组请选择无需开票")
    if len({line["batch_id"] for line in lines}) != len(lines) or {
        line["batch_id"] for line in lines
    } != set(positive):
        raise HttpError(422, "须完整关联验收组全部正金额分项，不可重复或遗漏")
    if any(line["amount"] != positive[line["batch_id"]] for line in lines):
        raise HttpError(422, "每条分项须等于该验收当前应开票金额")
    if sum((line["amount"] for line in lines), ZERO) != payload["amount"]:
        raise HttpError(422, "发票分配合计必须等于票面金额")
    buyer_fields = (
        "customer_full_name",
        "taxpayer_id",
        "invoice_project_name",
        "tax_classification_code",
    )
    buyer_snapshots = {}
    for line in lines:
        buyer_snapshots[line["batch_id"]] = {
            key: line[key].strip()
            if line.get(key) is not None
            else billing_company_values(company)[key].strip()
            for key in buyer_fields
        }
        for key in ("customer_full_name", "taxpayer_id"):
            if not buyer_snapshots[line["batch_id"]][key]:
                raise HttpError(422, "请补录购买方名称和税号后确认开票")
    buyers = {
        (snapshot["customer_full_name"], snapshot["taxpayer_id"])
        for snapshot in buyer_snapshots.values()
    }
    if len(buyers) != 1:
        raise HttpError(422, "同一张发票的购买方名称和税号须一致")
    if SettlementInvoice.objects.filter(group=group, status="ISSUED").exists():
        raise HttpError(409, "本验收组已开票")
    if SettlementInvoice.objects.filter(invoice_no=payload["invoice_no"]).exists():
        raise HttpError(409, "发票号码已登记")
    if InvoiceAllocation.objects.filter(batch_id__in=batches, invoice__status="ISSUED").exists():
        raise HttpError(409, "组内验收已有生效发票，请先核对或更正")
    from modules.integration.services import validate_file_reference

    owner = batches[lines[0]["batch_id"]]
    invoice_file = validate_file_reference(
        actor,
        payload["invoice_file_id"],
        project_id=owner.project_id,
        purpose="INVOICE",
        write=True,
        prepared=prepared,
    )
    if SettlementInvoice.objects.filter(invoice_file=invoice_file, status="ISSUED").exists():
        raise HttpError(409, "该发票文件已关联有效发票，请核对")
    terms = company.payment_terms_days
    try:
        due_date = payload["issued_on"] + timedelta(days=terms) if terms is not None else None
    except OverflowError:
        raise HttpError(422, "客户账期超出日期范围，请核对客户资料") from None
    try:
        details = invoice_detail_values(payload)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from None
    row = SettlementInvoice.objects.create(
        group=group,
        company=company,
        company_snapshot=company_snapshot(company),
        project=None,
        actor=actor,
        request_hash=_hash(payload),
        invoice_file=invoice_file,
        **details,
        confirmed_by=actor,
        confirmed_at=timezone.now(),
        **{
            key: payload[key]
            for key in ("invoice_no", "issued_on", "amount", "evidence_url", "idempotency_key")
        },
    )
    for line in lines:
        batch = batches[line["batch_id"]]
        allocation = InvoiceAllocation.objects.create(
            invoice=row,
            batch=batch,
            amount=line["amount"],
            **buyer_snapshots[batch.pk],
        )
        SettlementReceivable.objects.create(
            project_id=batch.project_id,
            batch=batch,
            invoice_allocation=allocation,
            amount=line["amount"],
            due_date=due_date,
        )
        sync_billing_completion(batch)
    for key, target in targets.items():
        if target == 0 and requests[key].status != "COMPLETED":
            _complete_zero_request(
                actor,
                requests[key],
                project=batches[key].project,
                reason="同组发票完成，零金额验收无需开票",
            )
    sync_group_invoice_work(group.pk)
    _audit(actor, row, "settlement.invoice_created")
    from .stage_invoice_lifecycle import sync_stage_invoice_status

    for project_id in sorted({batch.project_id for batch in batches.values()}):
        sync_stage_invoice_status(actor, project_id)
    return _invoice_write_result(actor, row, finance_context=context)


@transaction.atomic
def reverse_group_invoice(actor, invoice_id, data):
    from .acceptance_billing import sync_billing_completion
    from .settlements import _invoice_write_result, _reverse_document

    lock_structure_mutation()
    pointer = get_object_or_404(SettlementInvoice, pk=invoice_id, group__isnull=False)
    group, _, batches = _lock_group(
        actor, pointer.group_id, "annotation.reverse_settlement_invoice"
    )
    require_payload(
        actor,
        "invoice",
        data,
        owners=tuple(batch.project.pm_id for batch in batches.values()),
        aliases={"evidence_url": "reversal_evidence_url"},
    )
    row = SettlementInvoice.objects.select_for_update().get(pk=pointer.pk)
    if ReceiptAllocation.objects.filter(
        receivable__invoice_allocation__invoice=row, status="POSTED", receipt__status="POSTED"
    ).exists():
        raise HttpError(409, "请先冲销关联回款分配")
    _reverse_document(actor, row, data)
    for batch in batches.values():
        sync_billing_completion(batch)
    sync_group_invoice_work(group.pk)
    from .stage_invoice_lifecycle import sync_stage_invoice_status

    for project_id in sorted({batch.project_id for batch in batches.values()}):
        sync_stage_invoice_status(actor, project_id)
    return _invoice_write_result(actor, row)
