from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import business_permissions_enabled

from ..acceptance_schemas import (
    AcceptanceAction,
    AcceptanceConfirm,
    AcceptanceCreate,
    AcceptanceReview,
    AcceptanceUpdate,
    AcceptanceVoid,
)
from ..models.acceptance import AcceptanceBatch, AcceptanceEvent
from ..models.acceptance import AcceptanceStatus as S
from ..project_status import ProjectStatus
from .access import check_url, project_for_actor, visible_projects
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


def _snapshot(batch):
    return {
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


def _invoiced(batch):
    from ..models.settlement import InvoiceAllocation

    return (
        InvoiceAllocation.objects.filter(batch=batch, invoice__status="ISSUED").aggregate(
            total=Sum("amount")
        )["total"]
        or 0
    )


def _result(actor, batch, *, created=False):
    operable = _operable(batch)
    can_approve = (
        operable
        and batch.status == S.SUBMITTED
        and operation_allowed(actor, batch.project, "annotation.approve_acceptance")
    )
    can_return = (
        operable
        and batch.status == S.SUBMITTED
        and operation_allowed(actor, batch.project, "annotation.return_acceptance")
    )
    can_view_history = not created and operation_allowed(
        actor, batch.project, "annotation.view_acceptance_history"
    )
    return _snapshot(batch) | {
        "acceptance_id": batch.pk,
        "project_id": batch.project_id,
        "project_code": batch.project.project_code,
        "project_name": batch.project.project_name,
        "project_status": batch.project.status,
        "recorded_by_id": batch.recorded_by_id,
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
        "can_edit": operable
        and batch.status in EDITABLE
        and operation_allowed(actor, batch.project, "annotation.edit_acceptance"),
        "can_submit": operable
        and batch.status in EDITABLE
        and operation_allowed(actor, batch.project, "annotation.submit_acceptance"),
        "can_approve": can_approve,
        "can_return": can_return,
        "can_review": can_approve or can_return,
        "can_confirm": operable
        and batch.status == S.INTERNAL_APPROVED
        and operation_allowed(actor, batch.project, "annotation.confirm_acceptance"),
        "can_customer_return": operable
        and batch.status == S.INTERNAL_APPROVED
        and operation_allowed(actor, batch.project, "annotation.return_customer_acceptance"),
        "can_void": operable
        and batch.status in EDITABLE
        and operation_allowed(actor, batch.project, "annotation.void_acceptance")
        and not _invoiced(batch),
        "can_view_history": can_view_history,
        "revisions": list(
            batch.events.values(
                "id", "action", "reason", "before", "after", "recorded_by_id", "recorded_at"
            )
        )
        if can_view_history
        else [],
    }


def acceptance_list(actor, *, search="", project_id=None, status=None, offset=0, limit=50):
    actor = _actor(actor)
    rows = AcceptanceBatch.objects.filter(project__in=visible_projects(actor)).select_related(
        "project"
    )
    rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    if status is not None:
        if status not in S.values:
            raise HttpError(422, "验收状态不合法")
        rows = rows.filter(status=status)
    if search.strip():
        rows = rows.filter(
            Q(title__icontains=search.strip())
            | Q(project__project_name__icontains=search.strip())
            | Q(project__project_code__icontains=search.strip())
        )
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    return {
        "count": rows.count(),
        "items": [_result(actor, row) for row in rows.order_by("-id")[offset : offset + limit]],
    }


def acceptance_detail(actor, acceptance_id):
    actor = _actor(actor)
    rows = AcceptanceBatch.objects.filter(project__in=visible_projects(actor)).select_related(
        "project"
    )
    try:
        rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
    except PermissionDenied:
        rows = rows.none()
    batch = get_object_or_404(rows, pk=acceptance_id)
    return _result(actor, batch)


def _locked(actor, acceptance_id, version, *, operation):
    pointer = get_object_or_404(AcceptanceBatch.objects.only("project_id"), pk=acceptance_id)
    try:
        project = project_for_actor(actor, pointer.project_id, lock=True)
    except (PermissionDenied, Http404):
        if not business_permissions_enabled():
            raise
        return get_object_or_404(AcceptanceBatch.objects.none(), pk=acceptance_id)
    rows = AcceptanceBatch.objects.filter(project=project)
    try:
        rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
    except PermissionDenied:
        rows = rows.none()
    batch = get_object_or_404(rows.select_for_update(), pk=acceptance_id)
    batch.project = project
    require_operation(actor, project, "annotation." + operation)
    if batch.version != version:
        raise HttpError(409, "验收记录已更新，请刷新后重试")
    if not _operable(batch):
        raise HttpError(409, "当前项目状态不可操作验收批次")
    return batch


def _event(actor, batch, action, before, reason=""):
    after = _snapshot(batch)
    AcceptanceEvent.objects.create(
        batch=batch, action=action, before=before, after=after, reason=reason, recorded_by=actor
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


def _save(actor, batch, action, before, reason=""):
    batch.version += 1
    batch.save()
    _event(actor, batch, action, before, reason)
    return _result(actor, batch)


@transaction.atomic
def acceptance_create(actor, data):
    actor = _actor(actor)
    data = validated(AcceptanceCreate, data)
    project = project_for_actor(actor, data.pop("project_id"), lock=True)
    require_operation(actor, project, "annotation.create_acceptance")
    check_url(data["material_url"])
    batch = AcceptanceBatch(project=project, recorded_by=actor, **data)
    if project.is_legacy or project.status != ProjectStatus.OPERATING:
        raise HttpError(409, "当前项目状态不可创建验收批次")
    batch.sequence = (
        AcceptanceBatch.objects.filter(project=project).aggregate(n=Max("sequence"))["n"] or 0
    ) + 1
    batch.save()
    _event(actor, batch, "CREATE", {})
    return _result(actor, batch, created=True)


@transaction.atomic
def acceptance_update(actor, acceptance_id, data):
    actor = _actor(actor)
    data = validated(AcceptanceUpdate, data)
    batch = _locked(actor, acceptance_id, data.pop("version"), operation="edit_acceptance")
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可修改")
    if batch.project.status == ProjectStatus.ACCEPTING and data["is_final"] != batch.is_final:
        raise HttpError(409, "最终验收期间不可变更最终批次标记，请先退回执行")
    check_url(data["material_url"])
    if data["amount"] < _invoiced(batch):
        raise HttpError(409, "验收金额不能低于已开票分摊金额")
    before = _snapshot(batch)
    for key, value in data.items():
        setattr(batch, key, value)
    if not _operable(batch):
        raise HttpError(409, "当前项目状态不允许普通验收批次")
    return _save(actor, batch, "UPDATE", before)


@transaction.atomic
def acceptance_submit(actor, acceptance_id, data):
    actor = _actor(actor)
    data = validated(AcceptanceAction, data)
    batch = _locked(actor, acceptance_id, data["version"], operation="submit_acceptance")
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可提交")
    before = _snapshot(batch)
    batch.status = S.SUBMITTED
    batch.submission_number += 1
    return _save(actor, batch, "SUBMIT", before)


@transaction.atomic
def acceptance_review(actor, acceptance_id, data):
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
    if not data["approve"] and not data["reason"]:
        raise HttpError(422, "退回必须填写原因")
    before = _snapshot(batch)
    batch.status = S.INTERNAL_APPROVED if data["approve"] else S.NEEDS_CHANGES
    if not data["approve"] and batch.is_final:
        from .delivery import reopen_after_final_rejection

        reopen_after_final_rejection(actor, batch.project, data["reason"])
    return _save(actor, batch, "APPROVE" if data["approve"] else "REJECT", before, data["reason"])


@transaction.atomic
def acceptance_confirm(actor, acceptance_id, data):
    actor = _actor(actor)
    data = validated(AcceptanceConfirm, data)
    batch = _locked(
        actor,
        acceptance_id,
        data["version"],
        operation=("confirm_acceptance" if data["accepted"] else "return_customer_acceptance"),
    )
    if batch.status != S.INTERNAL_APPROVED:
        raise HttpError(409, "当前验收状态不可记录客户确认")
    before = _snapshot(batch)
    if data["accepted"]:
        check_url(data["evidence_url"])
        if not data["evidence_url"] or not data["confirmed_on"]:
            raise HttpError(422, "客户验收必须填写证据链接和确认日期")
        if data["confirmed_on"] > timezone.localdate():
            raise HttpError(422, "客户确认日期不能在未来")
        batch.status = S.ACCEPTED
        batch.evidence_url = data["evidence_url"]
        batch.confirmed_on = data["confirmed_on"]
    else:
        if not data["reason"]:
            raise HttpError(422, "客户退回必须填写原因")
        batch.status = S.NEEDS_CHANGES
        if batch.is_final:
            from .delivery import reopen_after_final_rejection

            reopen_after_final_rejection(actor, batch.project, data["reason"])
    return _save(
        actor, batch, "CONFIRM" if data["accepted"] else "CUSTOMER_REJECT", before, data["reason"]
    )


@transaction.atomic
def acceptance_void(actor, acceptance_id, data):
    actor = _actor(actor)
    data = validated(AcceptanceVoid, data)
    batch = _locked(actor, acceptance_id, data["version"], operation="void_acceptance")
    if batch.status not in EDITABLE or _invoiced(batch):
        raise HttpError(409, "当前验收状态或已开票分摊不允许作废")
    before = _snapshot(batch)
    batch.status = S.VOIDED
    return _save(actor, batch, "VOID", before, data["reason"])
