from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import (
    current_business_task,
    finish_business_task,
    freeze_quotation_routing,
    open_business_task,
    quotation_policy_decision,
    quotation_task_review_allowed,
    record_business_review,
)
from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..models import AcceptanceBatch, AcceptanceEvent, QuotationAdjustment, QuotationAmendment
from ..models.billing_requests import AcceptanceBillingRequest
from ..models.settlement import InvoiceAllocation, ReceiptAllocation
from ..quotation_amendment_schemas import (
    QuotationAmendmentPreviewInput,
    QuotationAmendmentReview,
    QuotationAmendmentSubmit,
    QuotationAmendmentWithdraw,
)
from .quotation_amendment_queries import (
    APPROVED_BATCHES,
    EDITABLE_BATCHES,
    amendment_out,
    current_quote,
    require_current,
    require_permission,
)
from .quotation_cash import cash_by_receipt
from .quotation_queries import quotation_project
from .quotations import (
    check_quote_version,
    fingerprint,
    lock_idempotency,
    quote_snapshot,
    record_quote_event,
    serializable,
    validate_material,
)

FIELDS = (
    "pricing_method",
    "unit_price",
    "project_plan",
    "theoretical_output",
    "profit_file_id",
    "profit_url",
)
TYPE = "PROJECT_QUOTATION_AMENDMENT"


def history_impact(project, targets, *, lock=False):
    ids = [item["batch_id"] for item in targets]
    if len(ids) != len(set(ids)):
        raise HttpError(422, "历史批次不可重复")
    rows = AcceptanceBatch.objects.filter(project=project, pk__in=ids).order_by("pk")
    if lock:
        rows = rows.select_for_update()
    batches = {row.pk: row for row in rows}
    if len(batches) != len(ids):
        raise HttpError(404, "验收批次不存在")
    invoice_rows = InvoiceAllocation.objects.filter(batch_id__in=ids).order_by("pk")
    receipt_rows = ReceiptAllocation.objects.filter(receivable__batch_id__in=ids).order_by("pk")
    # Project locks serialize all finance writes. Include reversed facts and versions,
    # so replacing a same-value document still invalidates an approved preview.
    invoices = list(
        invoice_rows.values(
            "id", "batch_id", "amount", "invoice_id", "invoice__version", "invoice__status"
        )
    )
    receipts = list(
        receipt_rows.values(
            "id",
            "receivable__batch_id",
            "amount",
            "version",
            "status",
            "receipt_id",
            "receivable_id",
            "receipt__amount",
            "receipt__version",
            "receipt__status",
            "created_at",
            "reversed_at",
        )
    )
    requests = list(
        AcceptanceBillingRequest.objects.filter(batch_id__in=ids)
        .order_by("pk")
        .values("id", "batch_id", "amount", "current_target_amount", "status", "completed_at")
    )
    from ..models import QuotationAdjustmentResolution

    resolutions = list(
        QuotationAdjustmentResolution.objects.filter(
            receipt_id__in={line["receipt_id"] for line in receipts}
        )
        .order_by("pk")
        .values(
            "id",
            "method",
            "amount",
            "receipt_id",
            "target_receipt_id",
            "adjustment__batch_id",
            "created_at",
        )
    )
    impacts = []
    for item in sorted(targets, key=lambda item: item["batch_id"]):
        row = batches[item["batch_id"]]
        if row.status not in EDITABLE_BATCHES | APPROVED_BATCHES:
            raise HttpError(409, "审批中批次请先撤回；作废或未完成财务交接批次不可调整")
        target = Decimal(item["target_amount"])
        invoiced = sum(
            (
                line["amount"]
                for line in invoices
                if line["batch_id"] == row.pk and line["invoice__status"] == "ISSUED"
            ),
            Decimal("0.00"),
        )
        received = sum(
            (
                line["amount"]
                for line in receipts
                if line["receivable__batch_id"] == row.pk
                and line["status"] == line["receipt__status"] == "POSTED"
            ),
            Decimal("0.00"),
        )
        cash_basis = sum(cash_by_receipt(row.pk, receipts, resolutions).values(), Decimal("0.00"))
        impacts.append(
            dict(
                batch_id=row.pk,
                title=row.title,
                status=row.status,
                version=row.version,
                amount=row.amount,
                target_amount=target,
                difference=target - row.amount,
                invoiced_amount=invoiced,
                received_amount=received,
                cash_basis=cash_basis,
                invoice_difference=target - invoiced,
                receipt_difference=target - received,
            )
        )
    return impacts, dict(
        invoices=invoices, receipts=receipts, requests=requests, resolutions=resolutions
    )


def build_preview(actor, project, quote, payload, *, lock=False):
    require_current(project, quote)
    check_quote_version(quote, payload["version"])
    validate_material(actor, project, payload)
    if payload["history"]:
        require_permission(actor, project, "adjust_quotation_history")
    impacts, facts = history_impact(project, payload["history"], lock=lock)
    before = quote_snapshot(quote)
    after = {**before, **{field: payload[field] for field in FIELDS}}
    # Canonical decimal strings make JSON preview and stored approval hashes identical.
    after["unit_price"] = format(Decimal(payload["unit_price"]), ".6f")
    for item in impacts:
        for field in (
            "amount",
            "target_amount",
            "difference",
            "invoiced_amount",
            "received_amount",
            "invoice_difference",
            "receipt_difference",
            "cash_basis",
        ):
            item[field] = format(item[field], ".2f")
    result = serializable(dict(before=before, after=after, history=impacts))
    result["fingerprint"] = fingerprint(
        {
            **result,
            "facts": facts,
            "project_version": project.version,
            "project_status": project.status,
        }
    )
    return result


@transaction.atomic
def quotation_amendment_preview(actor, project_id, data):
    lock_structure_mutation()
    payload = validated(QuotationAmendmentPreviewInput, data)
    project = quotation_project(actor, project_id, lock=True)
    if project.flow_revision >= 7:
        from .quotation_queries import rev7_quote_manager

        if not rev7_quote_manager(actor):
            raise PermissionDenied
        require_permission(actor, project, "apply_quotation_amendment")
    quote = current_quote(project, lock=True)
    require_current(project, quote)
    from modules.iam.services import project_has_permission

    if not any(
        project_has_permission(actor, "annotation." + code, owner_person_id=project.pm_id)
        for code in ("request_quotation_amendment", "apply_quotation_amendment")
    ):
        raise PermissionDenied
    return build_preview(actor, project, quote, payload, lock=True)


def apply_amendment(actor, project, quote, row):
    from .acceptance_tax import tax_snapshot

    before = quote_snapshot(quote)
    for field in FIELDS:
        setattr(quote, field, row.after[field])
    quote.version += 1
    quote.updated_by = actor
    quote.save()
    # The quote keeps its submitted 报价人效; only the project's current value follows the
    # effective pricing method and is cleared when it leaves 计件.
    from .quoted_efficiency import release_quoted_efficiency

    release_quoted_efficiency(
        actor,
        project,
        previous_method=before["pricing_method"],
        current_method=quote.pricing_method,
    )
    for impact in row.history:
        batch = AcceptanceBatch.objects.select_for_update().get(
            pk=impact["batch_id"], project=project
        )
        previous = {
            **tax_snapshot(batch),
            "amount": format(batch.amount, ".2f"),
            "version": batch.version,
            "status": batch.status,
        }
        batch.amount = Decimal(impact["target_amount"])
        batch.quotation_amended = True
        batch.version += 1
        batch.updated_by = actor
        fields = ["amount", "quotation_amended", "version", "updated_by", "updated_at"]
        if batch.tax_basis == "INCLUSIVE" or (
            batch.tax_amount is not None and batch.tax_amount > batch.amount
        ):
            batch.tax_basis = batch.tax_amount = None
            batch.tax_confirmed_by = batch.tax_confirmed_at = None
            fields.extend(["tax_basis", "tax_amount", "tax_confirmed_by", "tax_confirmed_at"])
        batch.save(update_fields=fields)
        AcceptanceEvent.objects.create(
            batch=batch,
            action="QUOTATION_AMEND",
            before=previous,
            after={
                **tax_snapshot(batch),
                "amount": format(batch.amount, ".2f"),
                "version": batch.version,
                "amendment_id": row.pk,
            },
            reason=row.reason,
            recorded_by=actor,
        )
        if batch.status in APPROVED_BATCHES:
            # Original handover amount and approval source remain historical facts.
            request = (
                AcceptanceBillingRequest.objects.select_for_update().filter(batch=batch).first()
            )
            if request:
                request.current_target_amount = batch.amount
                request.status = "PENDING"
                request.completed_at = None
                request.completed_by = None
                request.save(
                    update_fields=[
                        "current_target_amount",
                        "status",
                        "completed_at",
                        "completed_by",
                    ]
                )
        QuotationAdjustment.objects.filter(batch=batch, status="OPEN").update(
            status="SUPERSEDED", version=F("version") + 1
        )
        if Decimal(impact["invoiced_amount"]) or Decimal(impact["cash_basis"]):
            QuotationAdjustment.objects.create(
                amendment=row,
                batch=batch,
                project=project,
                before=impact,
                target_amount=batch.amount,
            )
        from .acceptance_billing import sync_billing_completion

        sync_billing_completion(batch)
    from .billing_closure import sync_project_billing_closure

    sync_project_billing_closure(actor, project.pk)
    row.status = "APPLIED"
    row.decided_at = timezone.now()
    record_quote_event(actor, quote, "AMEND", before=before, reason=row.reason)


def audit_amendment(actor, row, action):
    record_business_operation(
        actor=actor,
        action="quotation_amendment." + action.lower(),
        object_type="quotation_amendment",
        object_id=row.pk,
        before={},
        after={
            "status": row.status,
            "version": row.version,
            "quote_id": row.quote_id,
            "quotation_policy": row.response_snapshot.get("quotation_policy"),
        },
        reason=row.reason,
    )


@transaction.atomic
def quotation_amendment_submit(actor, project_id, data):
    lock_structure_mutation()
    payload = validated(QuotationAmendmentSubmit, data)
    project = quotation_project(actor, project_id, lock=True)
    require_permission(
        actor,
        project,
        "apply_quotation_amendment" if payload["direct"] else "request_quotation_amendment",
    )
    if payload["history"]:
        require_permission(actor, project, "adjust_quotation_history")
    if project.flow_revision >= 7:
        from .quotation_queries import rev7_quote_manager

        if not rev7_quote_manager(actor):
            raise PermissionDenied
        require_permission(actor, project, "apply_quotation_amendment")
        if not payload["direct"]:
            raise HttpError(422, "新版项目由有权限的PMO直接确认报价更正")
    lock_idempotency(actor, payload["idempotency_key"], "amendment")
    digest = fingerprint({"project_id": project_id, **payload})
    previous = QuotationAmendment.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if previous:
        if previous.request_hash != digest:
            raise HttpError(409, "幂等键已用于其他修改")
        return previous.response_snapshot
    from modules.iam.services import project_has_permission

    policy = (
        {"direct": True}
        if project.flow_revision >= 7
        else quotation_policy_decision(
            actor,
            "QUOTATION_AMENDMENT",
            project.pm_id,
            has_bypass=project_has_permission(
                actor, "annotation.apply_quotation_amendment", owner_person_id=project.pm_id
            ),
            for_submission=True,
            requires_history_adjustment=bool(payload["history"]),
        )
    )
    if payload["direct"] and not policy["direct"]:
        raise HttpError(409, "当前报价策略要求审核，不能直接生效")
    if not policy["direct"]:
        require_permission(actor, project, "request_quotation_amendment")
    quote = current_quote(project, lock=True)
    impact = build_preview(actor, project, quote, payload, lock=True)
    if QuotationAmendment.objects.filter(project=project, status="SUBMITTED").exists():
        raise HttpError(409, "项目已有待审报价修改，请先审核或撤回")
    if payload["preview_fingerprint"] != impact["fingerprint"]:
        raise HttpError(409, "报价或验收票款事实已变化，请重新预览")
    row = QuotationAmendment.objects.create(
        project=project,
        quote=quote,
        base_version=quote.version,
        before=impact["before"],
        after=impact["after"],
        history=impact["history"],
        preview_fingerprint=impact["fingerprint"],
        reason=payload["reason"],
        actor=actor,
        idempotency_key=payload["idempotency_key"],
        request_hash=digest,
        response_snapshot={
            "quotation_policy": None
            if project.flow_revision >= 7
            else {key: value for key, value in policy.items() if key != "candidates"}
        },
    )
    if policy["direct"]:
        apply_amendment(actor, project, quote, row)
    else:
        task = open_business_task(
            approval_type=TYPE,
            object_type="quotation_amendment",
            object_id=row.pk,
            initiator_id=actor.pk,
            round=1,
            snapshot={
                **serializable(amendment_out(actor, row)),
                "project_name": project.project_name,
                "customer_name": project.customer.customer_name,
            },
        )
        freeze_quotation_routing(task, policy)
    audit_amendment(actor, row, "APPLY" if policy["direct"] else "SUBMIT")
    row.response_snapshot = serializable(amendment_out(actor, row))
    row.save()
    return row.response_snapshot


def locked_amendment(actor, amendment_id):
    pointer = get_object_or_404(QuotationAmendment, pk=amendment_id)
    project = quotation_project(actor, pointer.project_id, lock=True)
    quote = current_quote(project, lock=True)
    row = QuotationAmendment.objects.select_for_update().get(pk=amendment_id)
    return project, quote, row


@transaction.atomic
def quotation_amendment_review(actor, amendment_id, data, *, task_id=None):
    lock_structure_mutation()
    payload = validated(QuotationAmendmentReview, data)
    project, quote, row = locked_amendment(actor, amendment_id)
    require_permission(actor, project, "review_quotation_amendment")
    if row.actor_id == actor.pk:
        raise PermissionDenied
    if row.history:
        require_permission(actor, project, "adjust_quotation_history")
    require_current(project, quote)
    if row.version != payload["version"] or row.status != "SUBMITTED":
        raise HttpError(409, "修改申请已更新")
    task = current_business_task(approval_type=TYPE, object_id=row.pk, lock=True)
    if not task or task.status != "PENDING" or (task_id is not None and task.pk != task_id):
        raise HttpError(409, "审批待办已更新")
    if (
        task.round != 1
        or task.instance.object_type != "quotation_amendment"
        or task.instance.current_round != 1
    ):
        raise HttpError(409, "审批对象或轮次不匹配")
    if not quotation_task_review_allowed(
        actor, task, owner_person_id=project.pm_id, decision=payload["decision"]
    ):
        raise PermissionDenied
    if payload["decision"] == "RETURN":
        if not payload["reason"].strip():
            raise HttpError(422, "退回须填写原因")
        row.status = "RETURNED"
    else:
        initiator_project = quotation_project(row.actor, project.pk)
        require_permission(row.actor, initiator_project, "request_quotation_amendment")
        if row.history:
            require_permission(row.actor, initiator_project, "adjust_quotation_history")
        proposal = {field: row.after[field] for field in FIELDS} | {
            "version": row.base_version,
            "history": [
                {"batch_id": item["batch_id"], "target_amount": item["target_amount"]}
                for item in row.history
            ],
        }
        impact = build_preview(actor, project, quote, proposal, lock=True)
        if impact["fingerprint"] != row.preview_fingerprint:
            raise HttpError(409, "报价或验收票款事实已变化，请退回后重新预览提交")
        apply_amendment(actor, project, quote, row)
    row.version += 1
    row.reviewer = actor
    row.review_reason = payload["reason"].strip()
    row.decided_at = timezone.now()
    row.save()
    record_business_review(
        approval_type=TYPE,
        object_type="quotation_amendment",
        object_id=row.pk,
        actor_id=actor.pk,
        decision=payload["decision"],
        reason=row.review_reason,
        version=row.version,
        round=1,
        decided_at=row.decided_at,
    )
    finish_business_task(
        approval_type=TYPE,
        object_id=row.pk,
        actor_id=actor.pk,
        status=payload["decision"],
        at=row.decided_at,
    )
    audit_amendment(actor, row, payload["decision"])
    return amendment_out(actor, row)


@transaction.atomic
def quotation_amendment_withdraw(actor, amendment_id, data):
    lock_structure_mutation()
    payload = validated(QuotationAmendmentWithdraw, data)
    project, quote, row = locked_amendment(actor, amendment_id)
    require_permission(actor, project, "request_quotation_amendment")
    if row.actor_id != actor.pk:
        raise PermissionDenied
    require_current(project, quote)
    if row.status != "SUBMITTED" or row.version != payload["version"]:
        raise HttpError(409, "修改申请已更新")
    row.status = "WITHDRAWN"
    row.version += 1
    row.review_reason = payload["reason"]
    row.decided_at = timezone.now()
    row.save()
    finish_business_task(
        approval_type=TYPE,
        object_id=row.pk,
        actor_id=actor.pk,
        status="WITHDRAWN",
        at=row.decided_at,
    )
    audit_amendment(actor, row, "WITHDRAW")
    return amendment_out(actor, row)
