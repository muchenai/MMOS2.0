from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    attach_user_names,
    business_permissions_enabled,
    user_display_names,
)

from ..acceptance_schemas import (
    AcceptanceAction,
    AcceptanceConfirm,
    AcceptanceCreate,
    AcceptanceInput,
    AcceptanceReview,
    AcceptanceUpdate,
    AcceptanceVoid,
)
from ..company_snapshots import basic_company_display, public_company_snapshots
from ..models.acceptance import AcceptanceBatch, AcceptanceEvent
from ..models.acceptance import AcceptanceStatus as S
from ..project_status import ProjectStatus
from .acceptance_company import freeze_company
from .acceptance_eligibility import creation_status_allowed
from .acceptance_read import AcceptanceReadProjection, acceptance_read_rows
from .acceptance_tax import can_correct_tax, review_tax, tax_snapshot, validate_tax
from .access import check_url, project_for_actor, visible_projects
from .company_history import historical_company_display
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows, require_operation

EDITABLE = {S.DRAFT, S.NEEDS_CHANGES}


def _actor(actor):
    user = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied
    return user


def _operable(batch):
    return not batch.project.is_legacy and batch.project.status in {
        ProjectStatus.OPERATING,
        ProjectStatus.ACCEPTING,
    }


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

            editable = batch.project.status in REV7_CREATION_STATES or (
                batch.project.status == "CLOSED" and batch.submission_number > 0
            )
        if batch.project.status == "CLOSED":
            editable = batch.submission_number > 0
        approve = editable and allowed("annotation.approve_acceptance")
        returnable = editable and allowed("annotation.return_acceptance")
        if authorization and not authorization.granular and not authorization.reviewer_eligible:
            approve = returnable = False
        review_todo_id = None
        if (
            (approve or returnable)
            and batch.status == S.SUBMITTED
            and batch.submitted_by_id != actor.pk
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
            "can_approve": approve
            and batch.status == S.SUBMITTED
            and batch.submitted_by_id != actor.pk,
            "can_return": returnable
            and batch.status == S.SUBMITTED
            and batch.submitted_by_id != actor.pk,
            "can_review": (approve or returnable)
            and batch.status == S.SUBMITTED
            and batch.submitted_by_id != actor.pk,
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
            "approved_by_id": batch.approved_by_id,
            "approved_at": batch.approved_at,
            "effective_at": batch.effective_at,
            "billing_error_code": batch.billing_error_code,
            "billing_request_status": request.status if request and can_read_invoice else None,
            "invoice_status": invoice_status,
            "receipt_status": receipt_status,
            "revisions": events if history else [],
        }
    operable = _operable(batch)
    reviewable = operable and batch.status == S.SUBMITTED and batch.submitted_by_id != actor.pk
    can_approve = reviewable and allowed("annotation.approve_acceptance")
    can_return = reviewable and allowed("annotation.return_acceptance")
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
        "can_edit": operable and batch.status in EDITABLE and allowed("annotation.edit_acceptance"),
        "can_submit": operable
        and batch.status in EDITABLE
        and allowed("annotation.submit_acceptance"),
        "can_approve": can_approve,
        "can_return": can_return,
        "can_review": can_approve or can_return,
        "can_confirm": operable
        and batch.status == S.INTERNAL_APPROVED
        and allowed("annotation.confirm_acceptance"),
        "can_customer_return": operable
        and batch.status == S.INTERNAL_APPROVED
        and allowed("annotation.return_customer_acceptance"),
        "can_void": operable
        and batch.status in EDITABLE
        and allowed("annotation.void_acceptance")
        and not (projection.invoiced.get(batch.pk, 0) if projection else _invoiced(batch)),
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


def _locked(actor, acceptance_id, version, *, operation, lock=True):
    pointer = get_object_or_404(AcceptanceBatch.objects.only("project_id"), pk=acceptance_id)
    try:
        from .acceptance_eligibility import MEMBER_ACCEPTANCE_ACTIONS, delegated_acceptance_action

        project = project_for_actor(
            actor,
            pointer.project_id,
            lock=lock,
            include_members=operation in MEMBER_ACCEPTANCE_ACTIONS,
        )
    except (PermissionDenied, Http404):
        if not business_permissions_enabled():
            raise
        return get_object_or_404(AcceptanceBatch.objects.none(), pk=acceptance_id)
    rows = AcceptanceBatch.objects.filter(project=project)
    delegated = delegated_acceptance_action(actor, project, operation)
    try:
        rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
    except PermissionDenied:
        rows = rows.none()
    if delegated:
        rows |= AcceptanceBatch.objects.filter(project=project, recorded_by=actor)
    batch = get_object_or_404(rows.select_for_update() if lock else rows, pk=acceptance_id)
    batch.project = project
    if not (delegated and batch.recorded_by_id == actor.pk):
        require_operation(actor, project, "annotation." + operation)
    if batch.version != version:
        raise HttpError(409, "验收记录已更新，请刷新后重试")
    if not _operable(batch):
        raise HttpError(409, "当前项目状态不可操作验收批次")
    return batch


def _event(actor, batch, action, before, reason="", after_extra=None):
    after = _snapshot(batch)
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


def _save(actor, batch, action, before, reason=""):
    batch.version += 1
    batch.save()
    from .operations.recalculation import invalidate_acceptance_output

    invalidate_acceptance_output(batch, before.get("status"))
    _event(actor, batch, action, before, reason)
    return _write_result(actor, batch)


@transaction.atomic
def acceptance_create(actor, data):
    actor = _actor(actor)
    data = validated(AcceptanceCreate, data)
    from .acceptance_eligibility import delegated_acceptance_action

    project = project_for_actor(actor, data.pop("project_id"), lock=True, include_members=True)
    if not delegated_acceptance_action(actor, project, "create_acceptance"):
        require_operation(actor, project, "annotation.create_acceptance")
    # New UI always requests the complete V2 form. Keep unversioned historical
    # clients compatible without discarding the fields of an explicit V2 request.
    if data["workflow_version"] == 2 or project.commercial_workflow_version == 2:
        from .acceptance_v2 import acceptance_create_v2

        data.pop("workflow_version", None)
        return acceptance_create_v2(actor, {"project_id": project.pk, **data})
    for key in (
        "workflow_version",
        "idempotency_key",
        "period_start",
        "period_end",
        "quantity_description",
        "evidence_file_id",
        "acceptance_file_id",
        "acceptance_url",
        "remarks",
    ):
        data.pop(key, None)
    if data["material_url"] is None:
        data.pop("material_url")
    data = validated(AcceptanceInput, data)
    if data["amount"] <= 0:
        raise HttpError(422, "验收金额必须大于零")
    validate_tax(data["tax_basis"], data["tax_amount"], data["amount"])
    check_url(data["material_url"])
    batch = AcceptanceBatch(project=project, recorded_by=actor, **data)
    freeze_company(batch)
    if not creation_status_allowed(project):
        raise HttpError(409, "当前项目状态不可创建验收批次")
    batch.sequence = (
        AcceptanceBatch.objects.filter(project=project).aggregate(n=Max("sequence"))["n"] or 0
    ) + 1
    batch.save()
    _event(actor, batch, "CREATE", {})
    return _write_result(actor, batch, created=True)


@transaction.atomic
def acceptance_update(actor, acceptance_id, data):
    from .acceptance_read import preserve_redacted_originals

    actor = _actor(actor)
    data = validated(AcceptanceUpdate, data)
    if AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=2).exists():
        from .acceptance_v2 import acceptance_update_v2

        return acceptance_update_v2(actor, acceptance_id, data)
    for key in (
        "period_start",
        "period_end",
        "quantity_description",
        "evidence_file_id",
        "acceptance_file_id",
        "acceptance_url",
        "remarks",
    ):
        data.pop(key, None)
    version = data.pop("version")
    if data["material_url"] is None:
        data.pop("material_url")
    data = validated(AcceptanceInput, data)
    data["version"] = version
    batch = _locked(actor, acceptance_id, data.pop("version"), operation="edit_acceptance")
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可修改")
    if batch.project.status == ProjectStatus.ACCEPTING and data["is_final"] != batch.is_final:
        raise HttpError(409, "最终验收期间不可变更最终批次标记，请先退回执行")
    if data["tax_basis"] is None and data["tax_amount"] is None:
        data["tax_basis"], data["tax_amount"] = batch.tax_basis, batch.tax_amount
    validate_tax(data["tax_basis"], data["tax_amount"], data["amount"])
    check_url(data["material_url"])
    _validate_edit_amount(batch, data["amount"], _invoiced(batch))
    preserve_redacted_originals(actor, batch, data)
    before = _snapshot(batch)
    for key, value in data.items():
        setattr(batch, key, value)
    batch.tax_confirmed_by = batch.tax_confirmed_at = None
    if not _operable(batch):
        raise HttpError(409, "当前项目状态不允许普通验收批次")
    return _save(actor, batch, "UPDATE", before)


def _validate_edit_amount(batch, amount, invoiced):
    from ..models import QuotationAdjustment

    open_adjustment = QuotationAdjustment.objects.filter(batch=batch, status="OPEN").exists()
    changed = amount != batch.amount
    if changed and open_adjustment:
        raise HttpError(409, "存在未完成的报价差额，请通过报价修订修改验收金额")
    if (
        batch.workflow_version == 1
        and amount <= 0
        and not (open_adjustment and batch.quotation_amended and not changed)
    ):
        raise HttpError(422, "验收金额必须大于零")
    if amount < invoiced and (changed or not open_adjustment):
        raise HttpError(409, "验收金额不能低于已开票分摊金额")


@transaction.atomic
def acceptance_submit(actor, acceptance_id, data):
    if AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=2).exists():
        from .acceptance_v2 import acceptance_submit_v2

        return acceptance_submit_v2(actor, acceptance_id, data)
    actor = _actor(actor)
    data = validated(AcceptanceAction, data)
    batch = _locked(actor, acceptance_id, data["version"], operation="submit_acceptance")
    freeze_company(batch)
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可提交")
    before = _snapshot(batch)
    batch.status = S.SUBMITTED
    batch.submission_number += 1
    batch.submitted_by = actor
    return _save(actor, batch, "SUBMIT", before)


@transaction.atomic
def acceptance_review(actor, acceptance_id, data):
    if AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=2).exists():
        from .acceptance_v2 import acceptance_review_v2

        return acceptance_review_v2(actor, acceptance_id, data)
    actor = _actor(actor)
    data = validated(AcceptanceReview, data)
    batch = _locked(
        actor,
        acceptance_id,
        data["version"],
        operation=("approve_acceptance" if data["approve"] else "return_acceptance"),
    )
    if batch.status != S.SUBMITTED:
        raise HttpError(409, "当前验收状态不可审核")
    if batch.submitted_by_id == actor.pk:
        raise PermissionDenied
    if not data["approve"] and not data["reason"]:
        raise HttpError(422, "退回必须填写原因")
    before = _snapshot(batch)
    if data["approve"]:
        batch.tax_basis, batch.tax_amount = review_tax(batch, data)
        batch.tax_confirmed_at = timezone.now()
        batch.tax_confirmed_by = actor
        _event(actor, batch, "TAX_CONFIRM", before)
    batch.status = S.INTERNAL_APPROVED if data["approve"] else S.NEEDS_CHANGES
    if not data["approve"] and batch.is_final:
        from .delivery import reopen_after_final_rejection

        reopen_after_final_rejection(actor, batch.project, data["reason"])
    return _save(actor, batch, "APPROVE" if data["approve"] else "REJECT", before, data["reason"])


def validate_customer_confirmation(batch, data):
    if batch.status != S.INTERNAL_APPROVED:
        raise HttpError(409, "当前验收状态不可记录客户确认")
    if data["accepted"]:
        check_url(data["evidence_url"])
        if not data["evidence_url"] or not data["confirmed_on"]:
            raise HttpError(422, "客户验收必须填写证据链接和确认日期")
        if data["confirmed_on"] > timezone.localdate():
            raise HttpError(422, "客户确认日期不能在未来")
    elif not data["reason"]:
        raise HttpError(422, "客户退回必须填写原因")


@transaction.atomic
def acceptance_confirm(actor, acceptance_id, data):
    if AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=2).exists():
        raise HttpError(409, "新版验收不需要客户确认")
    actor = _actor(actor)
    data = validated(AcceptanceConfirm, data)
    batch = _locked(
        actor,
        acceptance_id,
        data["version"],
        operation=("confirm_acceptance" if data["accepted"] else "return_customer_acceptance"),
    )
    validate_customer_confirmation(batch, data)
    before = _snapshot(batch)
    if data["accepted"]:
        batch.status = S.ACCEPTED
        batch.evidence_url = data["evidence_url"]
        batch.confirmed_on = data["confirmed_on"]
    else:
        batch.status = S.NEEDS_CHANGES
        if batch.is_final:
            from .delivery import reopen_after_final_rejection

            reopen_after_final_rejection(actor, batch.project, data["reason"])
    return _save(
        actor, batch, "CONFIRM" if data["accepted"] else "CUSTOMER_REJECT", before, data["reason"]
    )


@transaction.atomic
def acceptance_void(actor, acceptance_id, data):
    if AcceptanceBatch.objects.filter(pk=acceptance_id, workflow_version=2).exists():
        raise HttpError(409, "新版验收不支持作废")
    actor = _actor(actor)
    data = validated(AcceptanceVoid, data)
    batch = _locked(actor, acceptance_id, data["version"], operation="void_acceptance")
    if batch.status not in EDITABLE or _invoiced(batch):
        raise HttpError(409, "当前验收状态或已开票分摊不允许作废")
    before = _snapshot(batch)
    batch.status = S.VOIDED
    return _save(actor, batch, "VOID", before, data["reason"])
