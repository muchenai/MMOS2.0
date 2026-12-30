from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    attach_user_names,
    user_display_names,
)

from ..acceptance_schemas import (
    AcceptanceCreate,
    AcceptanceUpdate,
)
from ..company_snapshots import basic_company_display, public_company_snapshots
from ..models.acceptance import AcceptanceBatch, AcceptanceEvent
from ..models.acceptance import AcceptanceStatus as S
from .acceptance_read import AcceptanceReadProjection, acceptance_read_rows
from .acceptance_tax import can_correct_tax, submitter_ids, tax_snapshot
from .access import visible_projects
from .company_history import historical_company_display
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows


def _actor(actor):
    user = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied
    return user


def _snapshot(batch, *, company_facts=None):
    company_id, company_snapshot = historical_company_display(batch, facts=company_facts)
    snapshot = {
        **tax_snapshot(batch),
        "company_id": company_id,
        "company_snapshot": basic_company_display(company_snapshot),
        "sequence": batch.sequence,
        "title": batch.title,
        "delivery_scope": batch.delivery_scope,
        "amount": str(batch.amount),
        "material_url": batch.material_url,
        "is_final": batch.is_final,
        "status": batch.status,
        "version": batch.version,
        "submission_number": batch.submission_number,
        "evidence_url": batch.evidence_url,
        "confirmed_on": batch.confirmed_on.isoformat() if batch.confirmed_on else None,
    }
    if batch.workflow_version == 2:
        snapshot.update(
            acceptance_no=batch.acceptance_no,
            period_start=batch.period_start.isoformat() if batch.period_start else None,
            period_end=batch.period_end.isoformat() if batch.period_end else None,
            quantity_description=batch.quantity_description,
            evidence_file_id=batch.evidence_file_id,
            acceptance_file_id=batch.acceptance_file_id,
            acceptance_url=batch.acceptance_url,
            remarks=batch.remarks,
        )
    return snapshot


def _submitted_values(events):
    """取最近一次提交的申请值，供有历史查看权的用户对照审核结果。"""
    submit = next((event for event in reversed(events) if event.action == "SUBMIT"), None)
    if submit is None:
        return None
    after = submit.after
    return {
        "submission_number": after.get("submission_number"),
        "submitted_at": submit.recorded_at,
        "submitted_by_id": submit.recorded_by_id,
        "period_start": after.get("period_start"),
        "period_end": after.get("period_end"),
        "quantity_description": after.get("quantity_description") or "",
        "amount": after.get("amount"),
        "tax_basis": after.get("tax_basis"),
        "tax_amount": after.get("tax_amount"),
    }


def _invoiced(batch):
    from ..models.settlement import InvoiceAllocation

    return (
        InvoiceAllocation.objects.filter(batch=batch, invoice__status="ISSUED").aggregate(
            total=Sum("amount")
        )["total"]
        or 0
    )


def _result(actor, batch, *, names=None, created=False, projection=None):
    from .acceptance_read import acceptance_amount_vetoes, redact_acceptance_originals

    authorization = projection.authorization if projection else ProjectReadAuthorization(actor)
    result = _batch_result(
        actor, batch, authorization, names=names, created=created, projection=projection
    )
    result["can_correct_tax"] = can_correct_tax(actor, batch, authorization=authorization)
    return redact_acceptance_originals(
        result, acceptance_amount_vetoes(batch.project, authorization)
    )


def _batch_result(actor, batch, authorization, *, names=None, created=False, projection=None):

    def allowed(code):
        from .acceptance_eligibility import delegated_acceptance_action

        if delegated_acceptance_action(
            actor,
            batch.project,
            code.removeprefix("annotation."),
            batch=batch,
            authorization=authorization,
        ):
            return True
        if batch.project.flow_revision >= 7 and code in {
            "annotation.edit_acceptance",
            "annotation.submit_acceptance",
            "annotation.withdraw_acceptance",
        }:
            person_id = authorization.person_id if authorization else active_person_id(actor)
            if person_id != batch.project.pm_id:
                return False
        return operation_allowed(actor, batch.project, code, authorization=authorization)

    revisions = list(batch.events.all())
    if projection:
        names = projection.names
    if names is None:
        names = user_display_names(
            [batch.recorded_by_id] + [row.recorded_by_id for row in revisions]
        )
    events = attach_user_names(
        [
            {
                key: public_company_snapshots(getattr(row, key))
                for key in (
                    "id",
                    "action",
                    "reason",
                    "before",
                    "after",
                    "recorded_by_id",
                    "recorded_at",
                )
            }
            for row in revisions
        ],
        id_field="recorded_by_id",
        name_field="recorded_by_name",
        names=names,
    )
    if batch.workflow_version == 2:
        from .acceptance_billing import batch_finance_status
        from .acceptance_v2 import acceptance_source

        editable = batch.project.status in {
            "OPERATING",
            "PAUSED",
            "DELIVERY_COMPLETED",
        }
        if batch.project.flow_revision >= 7:
            from .acceptance_eligibility import REV7_CREATION_STATES

            editable = batch.project.status in REV7_CREATION_STATES
        if batch.project.status == "CLOSED":
            from .acceptance_eligibility import creation_status_allowed

            editable = batch.submission_number > 0 or (
                batch._can_supplement_acceptance
                if hasattr(batch, "_can_supplement_acceptance")
                else creation_status_allowed(batch.project)
            )
        if batch.project.is_legacy:
            editable = False
        approve = editable and allowed("annotation.approve_acceptance")
        returnable = editable and allowed("annotation.return_acceptance")
        if authorization and not authorization.granular and not authorization.reviewer_eligible:
            approve = returnable = False
        review_todo_id = None
        if (
            (approve or returnable)
            and batch.status == S.SUBMITTED
            and actor.pk not in submitter_ids(batch, revisions)
        ):
            if projection:
                review_todo_id = projection.review_tasks.get(batch.pk)
            else:
                from modules.approval.services import current_business_task

                task = current_business_task(approval_type="PROJECT_ACCEPTANCE", object_id=batch.pk)
                review_todo_id = task.pk if task and task.status == "PENDING" else None
        history = not created and allowed("annotation.view_acceptance_history")
        request = getattr(batch, "billing_request", None)
        invoice_status, receipt_status = (
            projection.finance_status(batch, request)
            if projection
            else batch_finance_status(batch, request)
        )
        can_read_invoice = allowed("annotation.view_settlement_invoice")
        can_read_receipt = allowed("annotation.view_settlement_receipt")
        if not can_read_invoice:
            invoice_status = "HIDDEN"
        if not can_read_receipt:
            receipt_status = "HIDDEN"
        source = (
            projection.source(batch.project) if projection else acceptance_source(batch.project)
        )
        from .acceptance_eligibility import allowed_acceptance_quote

        if not allowed_acceptance_quote(
            actor,
            batch.project,
            authorization,
            standing=operation_allowed(
                actor, batch.project, "annotation.view_acceptance", authorization=authorization
            ),
        ):
            source = {**source, "unit_price": None, "pricing_method": None}
        return _snapshot(batch, company_facts=projection.company_facts if projection else None) | {
            "flow_revision": batch.project.flow_revision,
            "review_todo_id": review_todo_id,
            "approval_group_id": getattr(
                getattr(batch, "approval_group_member", None), "group_id", None
            ),
            "acceptance_id": batch.pk,
            "project_id": batch.project_id,
            "project_code": batch.project.project_code,
            "project_name": batch.project.project_name,
            "project_status": batch.project.status,
            "source": source,
            "recorded_by_id": batch.recorded_by_id,
            "recorded_by_name": names.get(batch.recorded_by_id, "姓名未维护"),
            "created_at": batch.created_at,
            "updated_at": batch.updated_at,
            "can_edit": editable
            and batch.status in {S.DRAFT, S.NEEDS_CHANGES, S.WITHDRAWN}
            and allowed("annotation.edit_acceptance"),
            "can_submit": editable
            and batch.status in {S.DRAFT, S.NEEDS_CHANGES, S.WITHDRAWN}
            and allowed("annotation.submit_acceptance"),
            "can_approve": approve and review_todo_id is not None,
            "can_return": returnable and review_todo_id is not None,
            "can_review": review_todo_id is not None,
            "can_customer_return": False,
            "can_view_history": history,
            "can_confirm": False,
            "can_void": False,
            "can_withdraw": editable
            and allowed("annotation.withdraw_acceptance")
            and batch.status == S.SUBMITTED
            and batch.submitted_by_id == actor.pk,
            "can_retry_billing": False,
            "workflow_version": 2,
            "acceptance_no": batch.acceptance_no,
            "period_start": batch.period_start,
            "period_end": batch.period_end,
            "quantity_description": batch.quantity_description,
            "evidence_file_id": batch.evidence_file_id,
            "acceptance_file_id": batch.acceptance_file_id,
            "evidence_file_name": batch.evidence_file.original_name
            if batch.evidence_file_id
            else "",
            "acceptance_file_name": batch.acceptance_file.original_name
            if batch.acceptance_file_id
            else "",
            "acceptance_url": batch.acceptance_url,
            "remarks": batch.remarks,
            "submitted_by_id": batch.submitted_by_id,
            "submitted_at": batch.submitted_at,
            "submitted_values": _submitted_values(revisions) if history else None,
            "approved_by_id": batch.approved_by_id,
            "approved_at": batch.approved_at,
            "effective_at": batch.effective_at,
            "billing_error_code": batch.billing_error_code,
            "billing_request_status": request.status if request and can_read_invoice else None,
            "invoice_status": invoice_status,
            "receipt_status": receipt_status,
            "revisions": events if history else [],
        }
    # Historical V1 batches remain readable for ledgers and audit history, never writable.
    can_view_history = not created and allowed("annotation.view_acceptance_history")
    return _snapshot(batch, company_facts=projection.company_facts if projection else None) | {
        "acceptance_id": batch.pk,
        "project_id": batch.project_id,
        "project_code": batch.project.project_code,
        "project_name": batch.project.project_name,
        "project_status": batch.project.status,
        "recorded_by_id": batch.recorded_by_id,
        "recorded_by_name": names.get(batch.recorded_by_id, "姓名未维护"),
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
        "workflow_version": 1,
        "can_edit": False,
        "can_submit": False,
        "can_approve": False,
        "can_return": False,
        "can_review": False,
        "can_confirm": False,
        "can_customer_return": False,
        "can_void": False,
        "can_view_history": can_view_history,
        "revisions": events if can_view_history else [],
    }


def _readable_batches(actor, authorization):
    member_ids = [
        pk for pk, keys in authorization.member_permissions(actor).items() if "acceptance" in keys
    ]
    try:
        rows = AcceptanceBatch.objects.filter(
            project__in=visible_projects(actor, authorization=authorization)
        )
        rows = operation_rows(
            actor, rows, "annotation.view_acceptance", "project__pm_id", authorization=authorization
        )
    except PermissionDenied:
        if not member_ids:
            raise
        rows = AcceptanceBatch.objects.none()
    if member_ids:
        rows |= AcceptanceBatch.objects.filter(recorded_by=actor, project_id__in=member_ids)
    return rows


def acceptance_list(
    actor, *, search="", project_id=None, status=None, stage="ALL", offset=0, limit=50
):
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    rows = _readable_batches(actor, authorization)
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    if search.strip():
        rows = rows.filter(
            Q(title__icontains=search.strip())
            | Q(project__project_name__icontains=search.strip())
            | Q(project__project_code__icontains=search.strip())
            | Q(acceptance_no__icontains=search.strip())
            | Q(project__customer__customer_name__icontains=search.strip())
            | Q(project__pm__name__icontains=search.strip())
        )
    summary = dict(
        rows.order_by().values("status").annotate(total=Count("pk")).values_list("status", "total")
    )
    summary["ALL"] = sum(summary.values())
    stages = {
        "ALL": None,
        "REVIEW": [S.SUBMITTED, S.INTERNAL_APPROVED, S.PROCESSING],
        "CHANGES": [S.DRAFT, S.NEEDS_CHANGES, S.WITHDRAWN],
        "ACCEPTED": [S.ACCEPTED],
    }
    if stage not in stages:
        raise HttpError(422, "验收分组不合法")
    if stages[stage] is not None:
        rows = rows.filter(status__in=stages[stage])
    if status is not None:
        if status not in S.values:
            raise HttpError(422, "验收状态不合法")
        rows = rows.filter(status=status)
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    page = list(acceptance_read_rows(rows).order_by("-id")[offset : offset + limit])
    projection = AcceptanceReadProjection(page, authorization)
    return {
        "count": rows.count(),
        "summary": summary,
        "items": [_result(actor, row, projection=projection) for row in page],
    }


def acceptance_detail(actor, acceptance_id, *, authorization=None):
    actor = _actor(actor)
    if not isinstance(authorization, ProjectReadAuthorization):
        authorization = ProjectReadAuthorization(actor, snapshot=authorization)
    try:
        rows = _readable_batches(actor, authorization)
    except PermissionDenied:
        rows = AcceptanceBatch.objects.none()
    batch = get_object_or_404(acceptance_read_rows(rows), pk=acceptance_id)
    return _result(actor, batch, projection=AcceptanceReadProjection([batch], authorization))


def _reject_legacy_v1_batch(actor, acceptance_id):
    legacy = (
        AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=1)
        .only("project_id")
        .first()
    )
    if legacy is None:
        return
    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    try:
        rows = _readable_batches(actor, authorization)
    except PermissionDenied:
        rows = AcceptanceBatch.objects.none()
    get_object_or_404(rows, pk=acceptance_id)
    raise HttpError(409, "历史 V1 验收批次已只读，不支持修改或操作")


def _event(actor, batch, action, before, reason="", after_extra=None):
    after = _snapshot(batch)
    if batch.project.status == "CLOSED" and action in {"CREATE", "SUBMIT", "APPROVE"}:
        closure = getattr(batch.project, "manual_closure", None)
        if closure:
            from .quotation_timing import effective_quotes

            quote = (
                effective_quotes()
                .filter(project=batch.project, is_legacy=False)
                .order_by("-round")
                .first()
            )
            after.update(manual_closure_id=closure.pk, quote_id=quote.pk if quote else None)
    AcceptanceEvent.objects.create(
        batch=batch,
        action=action,
        before=before,
        after=after | (after_extra or {}),
        reason=reason,
        recorded_by=actor,
    )
    record_business_operation(
        actor=actor,
        action=f"acceptance.{action.lower()}",
        object_type="acceptance_batch",
        object_id=batch.pk,
        before=before,
        after=after,
        reason=reason,
    )


def _write_result(actor, batch, *, created=False):
    # Reload read facts and permission state after the mutation, never before its locks.
    authorization = ProjectReadAuthorization(actor)
    batch = acceptance_read_rows(AcceptanceBatch.objects.all()).get(pk=batch.pk)
    projection = AcceptanceReadProjection([batch], authorization)
    return _result(actor, batch, created=created, projection=projection)


@transaction.atomic
def acceptance_create(actor, data):
    actor = _actor(actor)
    data = validated(AcceptanceCreate, data)
    workflow_version = data.pop("workflow_version", None)
    if workflow_version == 1:
        raise HttpError(409, "旧版 V1 验收流程已下线，请使用新版验收")
    from .acceptance_v2 import acceptance_create_v2

    return acceptance_create_v2(actor, data)


@transaction.atomic
def acceptance_update(actor, acceptance_id, data):
    data = validated(AcceptanceUpdate, data)
    _reject_legacy_v1_batch(actor, acceptance_id)
    from .acceptance_v2 import acceptance_update_v2

    return acceptance_update_v2(actor, acceptance_id, data)


def _validate_edit_amount(batch, amount, invoiced):
    from ..models import QuotationAdjustment

    open_adjustment = QuotationAdjustment.objects.filter(batch=batch, status="OPEN").exists()
    changed = amount != batch.amount
    if changed and open_adjustment:
        raise HttpError(409, "存在未完成的报价差额，请通过报价修订修改验收金额")
    if amount < invoiced and (changed or not open_adjustment):
        raise HttpError(409, "验收金额不能低于已开票分摊金额")


@transaction.atomic
def acceptance_submit(actor, acceptance_id, data):
    _reject_legacy_v1_batch(actor, acceptance_id)
    from .acceptance_v2 import acceptance_submit_v2

    return acceptance_submit_v2(actor, acceptance_id, data)


@transaction.atomic
def acceptance_review(actor, acceptance_id, data):
    _reject_legacy_v1_batch(actor, acceptance_id)
    from .acceptance_v2 import acceptance_review_v2

    return acceptance_review_v2(actor, acceptance_id, data)
