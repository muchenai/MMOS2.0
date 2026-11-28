from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, Exists, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    business_permissions_enabled,
    project_has_permission,
)

from ..delivery_schemas import DeliveryAction
from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceStatus,
    ProjectQuote,
    ProjectStatusHistory,
)
from ..models.settlement import (
    InvoiceAllocation,
    ReceiptAllocation,
    SettlementReceipt,
    SettlementReceivable,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from ..project_status import ProjectStatus as PS
from .acceptance_eligibility import allowed_acceptance_quote, can_create_acceptance
from .acceptance_read import (
    AcceptanceReadProjection,
    acceptance_amount_vetoes,
    acceptance_read_rows,
    redact_acceptance_originals,
)
from .acceptances import _result as acceptance_result
from .access import (
    check_url,
    check_version,
    manages_projects,
    project_for_actor,
    project_snapshot,
    visible_projects,
)
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows, require_operation

ZERO = Decimal("0.00")
PENDING = [
    AcceptanceStatus.SUBMITTED,
    AcceptanceStatus.INTERNAL_APPROVED,
    AcceptanceStatus.NEEDS_CHANGES,
]
DELIVERY_PERMISSION_CODES = {
    "PAUSE": "annotation.pause_project_execution",
    "RESUME": "annotation.resume_project_execution",
    "UPDATE_PLAN": "annotation.update_project_execution_plan",
    "ESTABLISH": "annotation.establish_project",
    "START": "annotation.start_project_execution",
    "FINAL_REVIEW": "annotation.request_final_acceptance",
    "REOPEN": "annotation.reopen_project_execution",
    "SETTLE": "annotation.start_project_settlement",
    "CLOSE": "annotation.close_project",
}


def finance_project_filter(actor, *, authorization=None):
    return read_project_filter(
        actor, "annotation.view_settlement_summary", authorization=authorization
    )


def read_project_filter(actor, code, *, authorization=None):
    try:
        rows = operation_rows(
            actor,
            visible_projects(actor, authorization=authorization),
            code,
            "pm_id",
            authorization=authorization,
        )
    except PermissionDenied:
        return Q(pk__in=[])
    return Q(pk__in=rows.values("pk"))


def _sum(query, group):
    field = DecimalField(max_digits=18, decimal_places=2)
    values = query.order_by().values(group).annotate(total=Sum("amount")).values("total")
    return Coalesce(Subquery(values, output_field=field), Value(ZERO), output_field=field)


def annotated_progress(rows):
    from ..models import QuotationAdjustment, QuotationAdjustmentResolution

    outgoing = QuotationAdjustmentResolution.objects.filter(receipt__project_id=OuterRef("pk"))
    pending_adjustments = QuotationAdjustment.objects.filter(
        project_id=OuterRef("pk"), status="OPEN"
    )
    batches = AcceptanceBatch.objects.filter(project_id=OuterRef("pk")).exclude(status="VOIDED")
    invoices = InvoiceAllocation.objects.filter(
        batch__project_id=OuterRef("pk"), invoice__status="ISSUED"
    )
    allocated = ReceiptAllocation.objects.filter(
        receivable__project_id=OuterRef("pk"),
        status="POSTED",
        receipt__status="POSTED",
        receivable__invoice_allocation__invoice__status="ISSUED",
    )
    receivables = SettlementReceivable.objects.filter(
        project_id=OuterRef("pk"),
        invoice_allocation__invoice__status="ISSUED",
        due_date__lt=timezone.localdate(),
    )
    overdue_paid = allocated.filter(receivable__due_date__lt=timezone.localdate())
    receipts = SettlementReceipt.objects.filter(project_id=OuterRef("pk"), status="POSTED")
    return rows.annotate(
        settlement_declared=_sum(batches, "project_id"),
        settlement_accepted=_sum(batches.filter(status="ACCEPTED"), "project_id"),
        settlement_invoiced=_sum(invoices, "batch__project_id"),
        settlement_received=_sum(allocated, "receivable__project_id"),
        settlement_cash=_sum(receipts, "project_id") - _sum(outgoing, "receipt__project_id"),
        quotation_adjustment_pending=Exists(pending_adjustments),
        settlement_overdue_due=_sum(receivables, "project_id"),
        settlement_overdue_paid=_sum(overdue_paid, "receivable__project_id"),
    ).prefetch_related("acceptance_batches")


def _invoice_status(declared, invoiced):
    return (
        "NOT_APPLICABLE"
        if not declared
        else "UNINVOICED"
        if not invoiced
        else "INVOICED"
        if invoiced >= declared
        else "PARTIAL"
    )


def _receipt_status(invoiced, received):
    return (
        "NOT_APPLICABLE"
        if not invoiced
        else "UNPAID"
        if not received
        else "PAID"
        if received >= invoiced
        else "PARTIAL"
    )


def acceptance_label(batches):
    active = [b for b in batches if b.status != "VOIDED"]
    if not active:
        return "尚无验收批次"
    labels = {
        "DRAFT": "草稿",
        "SUBMITTED": "待内部审核",
        "INTERNAL_APPROVED": "待客户确认",
        "NEEDS_CHANGES": "待整改",
    }
    pending = [f"第{b.sequence}期{labels[b.status]}" for b in active if b.status in labels]
    accepted = sum(b.status == "ACCEPTED" for b in active)
    return "；".join(pending + [f"已通过{accepted}期"])


def project_progress(actor, project, *, authorization=None):
    if not hasattr(project, "settlement_declared"):
        project = annotated_progress(type(project).objects.filter(pk=project.pk)).get()
    batches = list(project.acceptance_batches.all())
    can_read = operation_allowed(
        actor, project, "annotation.view_settlement_summary", authorization=authorization
    )
    can_acceptance = operation_allowed(
        actor, project, "annotation.view_acceptance", authorization=authorization
    )
    can_invoice = operation_allowed(
        actor, project, "annotation.view_settlement_invoice", authorization=authorization
    )
    can_receipt = operation_allowed(
        actor, project, "annotation.view_settlement_receipt", authorization=authorization
    )
    can_receivable = operation_allowed(
        actor, project, "annotation.view_settlement_receivable", authorization=authorization
    )
    if project.commercial_workflow_version == 2:
        billing = AcceptanceBillingRequest.objects.filter(project_id=project.pk)
        invoice_status = (
            "PENDING"
            if (
                project._billing_pending
                if hasattr(project, "_billing_pending")
                else billing.filter(status="PENDING").exists()
            )
            else "COMPLETED"
            if (project._billing_any if hasattr(project, "_billing_any") else billing.exists())
            else "PARTIAL"
            if project.settlement_invoiced
            else "NOT_APPLICABLE"
        )
    else:
        invoice_status = (
            _invoice_status(project.settlement_declared, project.settlement_invoiced)
            if can_invoice
            else "HIDDEN"
        )
    return {
        "acceptance_summary": acceptance_label(sorted(batches, key=lambda b: b.sequence))
        if can_acceptance
        else "不可见",
        "invoice_status": (
            "ADJUSTMENT_PENDING"
            if project.quotation_adjustment_pending
            and (project.commercial_workflow_version != 2 or invoice_status != "COMPLETED")
            else invoice_status
        )
        if can_invoice
        else "HIDDEN",
        "receipt_status": (
            "ADJUSTMENT_PENDING"
            if project.quotation_adjustment_pending
            else _receipt_status(project.settlement_invoiced, project.settlement_received)
        )
        if can_receipt
        else "HIDDEN",
        "overdue_amount": max(
            ZERO, project.settlement_overdue_due - project.settlement_overdue_paid
        )
        if can_read and can_receipt and can_receivable
        else None,
    }


def lifecycle_actions(actor, project, *, authorization=None):
    if project.flow_revision >= 7:
        from .project_maintenance import maintenance_actions

        return maintenance_actions(actor, project, authorization=authorization)
    granular = authorization.granular if authorization else business_permissions_enabled()
    permitted = authorization.has_permission if authorization else project_has_permission
    manager = manages_projects(actor, authorization=authorization) if not granular else False
    legacy_editable = permitted(actor, "annotation.change_project", owner_person_id=project.pm_id)
    if not granular and not legacy_editable:
        return []
    actions = {
        PS.QUOTING: ["ESTABLISH"]
        if project.commercial_workflow_version == 1 and (granular or manager)
        else [],
        PS.ESTABLISHED: ["START"],
        PS.OPERATING: ["FINAL_REVIEW"],
        PS.ACCEPTING: ["REOPEN", "SETTLE"] if granular or manager else ["REOPEN"],
        PS.SETTLING: ["CLOSE"] if granular or manager else [],
    }
    if project.commercial_workflow_version == 2:
        actions[PS.ESTABLISHED] = ["START", "UPDATE_PLAN"]
        actions[PS.OPERATING] = ["PAUSE"]
        actions[PS.PAUSED] = ["RESUME"]
    return (
        []
        if project.is_legacy
        else [
            action
            for action in actions.get(project.status, [])
            if not granular
            or (
                action in DELIVERY_PERMISSION_CODES
                and operation_allowed(
                    actor, project, DELIVERY_PERMISSION_CODES[action], authorization=authorization
                )
            )
        ]
    )


def execution_plan(project):
    if project.execution_plan:
        return project.execution_plan
    if project.commercial_workflow_version != 2:
        return ""
    if hasattr(project, "_approved_execution_plan"):
        return project._approved_execution_plan or ""
    return (
        ProjectQuote.objects.filter(project=project, status="SUCCEEDED", is_legacy=False)
        .order_by("-round")
        .values_list("project_plan", flat=True)
        .first()
        or ""
    )


def project_settlement_summary(actor, project_id, *, authorization=None):
    authorization = authorization if authorization is not None else ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    granular = authorization.granular
    can_read = operation_allowed(
        actor, project, "annotation.view_settlement_summary", authorization=authorization
    )
    if granular and not can_read:
        raise PermissionDenied
    blocked = acceptance_amount_vetoes(project, authorization)
    show_value = can_read and "view_operating_value" not in blocked
    show_invoice = can_read and "view_settlement_invoice" not in blocked
    show_receipt = can_read and "view_settlement_receipt" not in blocked
    project = annotated_progress(
        type(project).objects.filter(pk=project.pk).select_related("customer", "pm")
    ).get()
    progress = project_progress(actor, project, authorization=authorization)
    can_acceptance = operation_allowed(
        actor, project, "annotation.view_acceptance", authorization=authorization
    )
    can_invoice = operation_allowed(
        actor, project, "annotation.view_settlement_invoice", authorization=authorization
    )
    can_receipt = operation_allowed(
        actor, project, "annotation.view_settlement_receipt", authorization=authorization
    )
    can_receivable = operation_allowed(
        actor, project, "annotation.view_settlement_receivable", authorization=authorization
    )
    batches = list(acceptance_read_rows(project.acceptance_batches.all())) if can_acceptance else []
    for batch in batches:
        batch.project = project
    projection = AcceptanceReadProjection(batches, authorization, projects=[project])
    from .settlements import settlement_batch_totals

    totals = settlement_batch_totals(project) if can_read else {}
    result_batches = []
    for b in sorted(batches, key=lambda b: b.sequence):
        row = acceptance_result(actor, b, projection=projection)
        amounts = totals.get(b.pk, {})
        invoiced = Decimal(str(amounts.get("invoiced_amount", 0)))
        received = Decimal(str(amounts.get("received_amount", 0)))
        row.update(
            invoiced_amount=invoiced if show_invoice else None,
            received_amount=received if show_receipt else None,
            outstanding_amount=amounts.get("outstanding_amount", ZERO)
            if show_invoice and show_receipt
            else None,
            overdue_amount=amounts.get("overdue_amount", ZERO)
            if show_invoice and show_receipt and can_receipt and can_receivable
            else None,
        )
        if "view_operating_value" in blocked:
            row["amount"] = None
        if b.workflow_version == 1:
            row.update(
                invoice_status=_invoice_status(b.amount if b.status != "VOIDED" else ZERO, invoiced)
                if can_invoice and can_read
                else "HIDDEN",
                receipt_status=_receipt_status(invoiced, received)
                if can_receipt and can_read
                else "HIDDEN",
            )
        result_batches.append(redact_acceptance_originals(row, blocked))
    source = projection.source(project) if project.commercial_workflow_version == 2 else {}
    if source and not allowed_acceptance_quote(actor, project, authorization, standing=can_read):
        source = {**source, "unit_price": None, "pricing_method": None}
    if not (show_invoice and show_receipt):
        progress["overdue_amount"] = None
    return dict(
        project_id=project.pk,
        project_status=project.status,
        project_version=project.version,
        execution_plan=execution_plan(project) if not blocked else "",
        quotation_adjustment_pending=project.quotation_adjustment_pending if can_read else False,
        currency="CNY",
        can_view_finance=can_read,
        batches=result_batches,
        can_create_acceptance=can_create_acceptance(actor, project, authorization=authorization),
        lifecycle_actions=lifecycle_actions(actor, project, authorization=authorization),
        acceptance_source=source,
        accepted_amount=project.settlement_accepted if show_value else None,
        invoiced_amount=project.settlement_invoiced if show_invoice else None,
        received_amount=project.settlement_received if show_receipt else None,
        outstanding_amount=project.settlement_invoiced - project.settlement_received
        if show_invoice and show_receipt
        else None,
        unallocated_amount=project.settlement_cash - project.settlement_received
        if show_receipt
        else None,
        **progress,
    )


def _transition(actor, project, target, reason, evidence):
    before = project_snapshot(project)
    previous = project.status
    project.status = target
    project.version += 1
    if target == PS.OPERATING and not project.started_on:
        project.started_on = timezone.localdate()
    if target == PS.CLOSED:
        project.ended_on = project.ended_on or timezone.localdate()
    elif target == PS.DELIVERY_COMPLETED:
        project.ended_on = (
            None if project.commercial_workflow_version == 2 else timezone.localdate()
        )
    project.save(update_fields=["status", "version", "started_on", "ended_on", "updated_at"])
    from ..services import sync_project_signing_work

    sync_project_signing_work(project)
    history = ProjectStatusHistory.objects.create(
        project=project,
        from_status=previous,
        to_status=target,
        changed_by_id=actor.pk,
        reason=reason,
    )
    if target in TERMINAL_PROJECT_STATUSES:
        from ..services import end_project_members

        end_project_members(
            actor=actor,
            project_id=project.pk,
            effective_at=timezone.now(),
            source=f"project_status:{previous}->{target}",
        )
    if target == PS.CLOSED:
        if project.flow_revision >= 7:
            from .project_reminders import finish_terminal_execution_reminders

            finish_terminal_execution_reminders(project, history_id=history.pk)
        from modules.hr.services import handoff_project_onboarding_items

        handoff_project_onboarding_items(
            actor,
            project_id=project.pk,
            trigger="PROJECT_ENDED",
            previous_pm_id=project.pm_id,
        )
    record_business_operation(
        actor=actor,
        action="project.delivery",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project) | {"evidence": evidence},
        reason=reason,
    )


def reopen_after_final_rejection(actor, project, reason):
    if project.status == PS.ACCEPTING:
        _transition(actor, project, PS.OPERATING, reason, {"trigger": "final_acceptance_rejected"})


def _delivery_result(actor, project):
    # Created after mutation, never reused by a lock-side authorization check.
    authorization = ProjectReadAuthorization(actor)
    if not authorization.granular:
        return project_settlement_summary(actor, project.pk, authorization=authorization)
    return dict(
        project_id=project.pk,
        project_status=project.status,
        project_version=project.version,
        lifecycle_actions=lifecycle_actions(actor, project, authorization=authorization),
    )


def validate_delivery_action(actor, project, data):
    """Pure legacy authorization and transition rules shared by Web and CLI."""
    action = data["action"]
    if action not in DELIVERY_PERMISSION_CODES or project.flow_revision >= 7:
        raise HttpError(409, "当前版本不支持此交付动作")
    if action in {"PAUSE", "RESUME"} and not data["reason"].strip():
        data["reason"] = "项目暂停" if action == "PAUSE" else "项目恢复"
    if business_permissions_enabled():
        if action not in DELIVERY_PERMISSION_CODES:
            raise PermissionDenied
        require_operation(actor, project, DELIVERY_PERMISSION_CODES[action])
    elif not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if (
        not business_permissions_enabled()
        and action in {"ESTABLISH", "SETTLE", "CLOSE"}
        and not manages_projects(actor)
    ):
        raise PermissionDenied
    check_version(project, data["version"])
    if action not in lifecycle_actions(actor, project):
        raise HttpError(409, "当前项目状态不允许此操作")
    if action == "UPDATE_PLAN":
        plan = data["project_plan"].strip()
        if not plan:
            raise HttpError(422, "请填写执行计划")
        if plan == execution_plan(project):
            raise HttpError(409, "执行计划没有变化")
        return None
    batches = list(AcceptanceBatch.objects.filter(project=project).exclude(status="VOIDED"))
    if action == "ESTABLISH":
        for key in ("internal_approval_url", "customer_confirmation_url"):
            if not data[key]:
                raise HttpError(422, "请提供报价内部审核及客户确认资料链接")
            check_url(data[key])
        target = PS.ESTABLISHED
    elif action == "START":
        target = PS.OPERATING
    elif action == "PAUSE":
        target = PS.PAUSED
    elif action == "RESUME":
        target = PS.OPERATING
    elif action == "FINAL_REVIEW":
        if not data["scope_complete"]:
            raise HttpError(422, "请明确确认全部交付范围已提交")
        if any(b.workflow_version == 2 and b.status != "ACCEPTED" for b in batches):
            raise HttpError(409, "新版验收请在验收管理中完成审核，无需进入旧版最终验收流程")
        if not any(
            b.workflow_version == 1
            and b.is_final
            and b.status in {"SUBMITTED", "INTERNAL_APPROVED", "ACCEPTED"}
            for b in batches
        ):
            raise HttpError(409, "请先提交最终验收批次")
        if any(b.status in {"DRAFT", "NEEDS_CHANGES"} for b in batches):
            raise HttpError(409, "仍有草稿或待整改验收批次")
        target = PS.ACCEPTING
    elif action == "REOPEN":
        target = PS.OPERATING
    elif action == "SETTLE":
        from ..models import QuotationAdjustment

        if QuotationAdjustment.objects.filter(project=project, status="OPEN").exists():
            raise HttpError(409, "仍有未完成报价差额处理")
        if not any(b.is_final for b in batches) or any(b.status != "ACCEPTED" for b in batches):
            raise HttpError(409, "全部有效批次及最终验收须由客户确认通过")
        target = PS.SETTLING
    else:
        if not data["archive_url"]:
            raise HttpError(422, "请提供项目归档资料链接")
        check_url(data["archive_url"])
        if not any(b.is_final for b in batches) or any(b.status != "ACCEPTED" for b in batches):
            raise HttpError(409, "验收尚未全部完成")
        totals = annotated_progress(type(project).objects.filter(pk=project.pk)).get()
        if totals.quotation_adjustment_pending:
            raise HttpError(409, "仍有未完成报价差额处理")
        if totals.settlement_invoiced != totals.settlement_accepted:
            raise HttpError(409, "已确认验收金额尚未全部完成开票")
        if totals.settlement_received != totals.settlement_invoiced:
            raise HttpError(409, "仍存在未结清应收款")
        if totals.settlement_cash != totals.settlement_received:
            raise HttpError(409, "仍有到账款未分配，请完成分配或更正")
        target = PS.CLOSED
    return target


@transaction.atomic
def project_delivery_action(actor, project_id, data):
    data = validated(DeliveryAction, data)
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    project = project_for_actor(actor, project_id, lock=True)
    action = data["action"]
    if project.flow_revision >= 7:
        from .project_maintenance import record_project_maintenance

        return record_project_maintenance(actor, project_id, data)
    target = validate_delivery_action(actor, project, data)
    if action == "UPDATE_PLAN":
        plan = data["project_plan"].strip()
        previous_plan = execution_plan(project)
        before = project_snapshot(project) | {"evidence": {"execution_plan": previous_plan}}
        project.execution_plan = plan
        project.version += 1
        project.save(update_fields=["execution_plan", "version", "updated_at"])
        record_business_operation(
            actor=actor,
            action="project.delivery",
            object_type="project",
            object_id=project.pk,
            before=before,
            after=project_snapshot(project) | {"evidence": {"execution_plan": plan}},
            reason=data["reason"],
        )
        return _delivery_result(actor, project)
    _transition(
        actor,
        project,
        target,
        data["reason"],
        {
            k: data[k]
            for k in (
                "internal_approval_url",
                "customer_confirmation_url",
                "archive_url",
                "scope_complete",
            )
        },
    )
    if action in {"PAUSE", "RESUME"}:
        from ..services import record_project_notification

        record_project_notification(
            actor=actor, project_id=project.pk, event=action, reason=data["reason"]
        )
    return _delivery_result(actor, project)
