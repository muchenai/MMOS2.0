"""One invoice header per approved group; project totals derive from allocations."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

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
    SettlementInvoice,
)
from .access import project_for_actor
from .billing_closure import financial_status_allowed
from .finance_projection import require_payload
from .settlement_access import (
    operation_allowed,
    operation_rows,
    require_operation,
    settlement_project,
    settlement_projects,
)

ZERO = Decimal("0.00")


def group_invoice_rows(
    actor, *, authorization, permission_code="annotation.view_settlement_invoice"
):
    projects = operation_rows(
        actor,
        settlement_projects(actor, authorization=authorization),
        permission_code,
        "pm_id",
        authorization=authorization,
    )
    from ..models import BillingApplicationMember

    application_members = BillingApplicationMember.objects.filter(
        application_id=OuterRef("billing_application_id")
    )
    hidden_application_members = application_members.exclude(
        batch__project_id__in=projects.values("pk")
    )
    members = AcceptanceApprovalMember.objects.filter(group_id=OuterRef("group_id"))
    forbidden = members.exclude(batch__project_id__in=projects.values("pk"))
    return SettlementInvoice.objects.alias(
        _has_members=Exists(members),
        _hidden_members=Exists(forbidden),
        _has_application_members=Exists(application_members),
        _hidden_application_members=Exists(hidden_application_members),
    ).filter(
        Q(project_id__in=projects.values("pk"))
        | Q(group_id__isnull=False, _has_members=True, _hidden_members=False)
        | Q(
            billing_application_id__isnull=False,
            _has_application_members=True,
            _hidden_application_members=False,
        )
    )


def group_projects(group):
    return {member.batch.project_id: member.batch.project for member in group.members.all()}


def can_reverse_group_invoice(actor, invoice, *, authorization):
    return all(
        financial_status_allowed(project)
        and operation_allowed(
            actor, project, "annotation.reverse_settlement_invoice", authorization=authorization
        )
        for project in group_projects(
            invoice.group if invoice.group_id else invoice.billing_application
        ).values()
    )


def _lock_group(actor, group_id, operation, *, ledger=False):
    """``ledger`` marks an invoice-ledger action, which no longer requires 查看项目."""
    group = get_object_or_404(AcceptanceApprovalGroup, pk=group_id)
    project_ids = sorted(set(group.members.values_list("batch__project_id", flat=True)))
    if not project_ids:
        raise HttpError(409, "验收组没有有效分项")
    for project_id in project_ids:
        project = (
            settlement_project(actor, project_id, "annotation.view_settlement_invoice", lock=True)
            if ledger
            else project_for_actor(actor, project_id, lock=True)
        )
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
    if handoff.finance_work_item.status == "RETIRED":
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
    if complete and "status" in fields:
        from ..models.settlement import InvoiceAllocation
        from .project_work_items import record_shared_completion

        allocation = (
            InvoiceAllocation.objects.filter(
                batch__approval_group_member__group_id=group_id, invoice__status="ISSUED"
            )
            .select_related("invoice__actor")
            .order_by("-pk")
            .first()
        )
        latest = requests.order_by("-completed_at").first()
        record_shared_completion(
            item, latest.completed_by or (allocation.invoice.actor if allocation else None)
        )


def validate_group_invoice(group, handoff, batches, requests, payload):
    """Shared database-only checks for preview and the invoice write."""
    if handoff.status != "READY":
        raise HttpError(409, "验收组尚未完成财务交接")
    if set(requests) != set(batches) or any(
        batch.status != "ACCEPTED" for batch in batches.values()
    ):
        raise HttpError(409, "验收或开票事项不完整")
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
        billing = requests[line["batch_id"]]
        buyer_snapshots[line["batch_id"]] = {
            key: line[key].strip() if line.get(key) is not None else getattr(billing, key).strip()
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
    if not group.customer.status == "ACTIVE":
        raise HttpError(409, "客户已停用，不能再生成新的开票业务")
    terms = group.customer.payment_terms_days
    try:
        due_date = payload["issued_on"] + timedelta(days=terms) if terms is not None else None
    except OverflowError:
        raise HttpError(422, "客户账期超出日期范围，请核对客户资料") from None
    try:
        details = invoice_detail_values(payload)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from None
    return targets, buyer_snapshots, details, due_date


def create_group_invoice(actor, data):
    from .settlements import _actor

    require_finance_workspace(_actor(actor))
    raise HttpError(409, "旧验收组登记入口已停用，请由 PMO 安排开票申请")


@transaction.atomic
def reverse_group_invoice(actor, invoice_id, data):
    from .acceptance_billing import sync_billing_completion
    from .settlements import _invoice_write_result, _reverse_document

    lock_structure_mutation()
    pointer = get_object_or_404(SettlementInvoice, pk=invoice_id, group__isnull=False)
    group, _, batches = _lock_group(
        actor, pointer.group_id, "annotation.reverse_settlement_invoice", ledger=True
    )
    require_payload(
        actor,
        "invoice",
        data,
        owners=tuple(batch.project.pm_id for batch in batches.values()),
        aliases={"evidence_url": "reversal_evidence_url"},
    )
    row = SettlementInvoice.objects.select_for_update().get(pk=pointer.pk)
    _reverse_document(actor, row, data)
    for batch in batches.values():
        sync_billing_completion(batch)
    sync_group_invoice_work(group.pk)
    from .stage_invoice_lifecycle import sync_stage_invoice_status

    for project_id in sorted({batch.project_id for batch in batches.values()}):
        sync_stage_invoice_status(actor, project_id)
    return _invoice_write_result(actor, row)
