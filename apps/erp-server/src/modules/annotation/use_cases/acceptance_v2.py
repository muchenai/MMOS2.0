"""Commercial workflow V2 acceptance; V1 stays in acceptances.py."""

import re
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import (
    current_business_task,
    finish_business_task,
    open_business_task,
    record_business_review,
)
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
    project_reviewer_eligible,
)
from modules.integration.services import validate_file_reference

from ..acceptance_schemas import (
    AcceptanceAction,
    AcceptanceReview,
    AcceptanceV2Create,
    AcceptanceV2Update,
)
from ..models.acceptance import AcceptanceBatch
from ..models.acceptance import AcceptanceStatus as S
from .acceptance_billing import _allocated
from .acceptance_company import (
    freeze_company,
    resolved_company_facts,
)
from .acceptance_eligibility import (
    REV7_CREATION_STATES,
    creation_status_allowed,
    delegated_acceptance_action,
)
from .acceptance_numbering import next_acceptance_number
from .acceptance_tax import review_tax, tax_intent_hashes, tax_snapshot, validate_tax
from .acceptances import _event, _snapshot, _validate_edit_amount, _write_result
from .access import check_url, manages_projects, project_for_actor, visible_projects
from .customer_companies import basic_company_snapshot
from .quotations import lock_idempotency
from .settlement_access import operation_rows, require_operation

EDITABLE = {S.DRAFT, S.NEEDS_CHANGES, S.WITHDRAWN}
OPERABLE = {"OPERATING", "PAUSED", "DELIVERY_COMPLETED"}


def acceptance_source(project, *, quote=...):
    from ..models.quotations import ProjectQuote

    if quote is ...:
        quote = (
            ProjectQuote.objects.filter(project=project, status="SUCCEEDED", is_legacy=False)
            .order_by("-round")
            .first()
        )
    return {
        "project_id": project.pk,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_id": project.customer_id,
        "customer_name": project.customer.customer_name,
        "pm_id": project.pm_id,
        "pm_name": project.pm.name if project.pm else "",
        "pricing_method": quote.pricing_method if quote else None,
        "unit_price": str(quote.unit_price) if quote and quote.unit_price is not None else None,
        "currency": quote.currency if quote else "CNY",
    }


def acceptance_task_scope(actor, *, review, authorization=None):
    if authorization is not None:
        from ..models import Project
        from .project_read_authorization import ProjectReadAuthorization

        context = ProjectReadAuthorization(actor, snapshot=authorization)
        projects = Project.objects.filter(is_legacy=False)
        rows = AcceptanceBatch.objects.filter(project__in=projects, workflow_version=2)
        if context.granular:
            try:
                rows = operation_rows(
                    actor,
                    rows,
                    "annotation.view_acceptance",
                    "project__pm_id",
                    authorization=context,
                )
                if review:
                    from .delivery import read_project_filter

                    projects = projects.filter(
                        read_project_filter(
                            actor, "annotation.approve_acceptance", authorization=context
                        )
                        | read_project_filter(
                            actor, "annotation.return_acceptance", authorization=context
                        )
                    )
                    rows = rows.filter(project_id__in=projects.values("pk"))
                return rows.values("pk")
            except PermissionDenied:
                return rows.none().values("pk")
        projects = visible_projects(actor, authorization=context)
        if review and not (context.manager and context.reviewer_eligible):
            return rows.none().values("pk")
        return rows.filter(project__in=projects).values("pk")
    if business_permissions_enabled():
        from ..models import Project

        projects = Project.objects.filter(is_legacy=False)
        rows = AcceptanceBatch.objects.filter(project__in=projects, workflow_version=2)
        try:
            rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
            if review:
                from .delivery import read_project_filter

                projects = projects.filter(
                    read_project_filter(actor, "annotation.approve_acceptance")
                    | read_project_filter(actor, "annotation.return_acceptance")
                )
                rows = rows.filter(project_id__in=projects.values("pk"))
            return rows.values("pk")
        except PermissionDenied:
            return rows.none().values("pk")
    projects = visible_projects(actor)
    if review and not (manages_projects(actor) and project_reviewer_eligible(actor)):
        return AcceptanceBatch.objects.none().values("pk")
    return AcceptanceBatch.objects.filter(project__in=projects, workflow_version=2).values("pk")


def _actor(actor):
    user = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if user is None:
        raise PermissionDenied
    return user


def _authorize(actor, project, *, review=False, operation=None, batch=None):
    delegated = delegated_acceptance_action(actor, project, operation, batch=batch)
    if not delegated and (
        project.flow_revision >= 7
        and operation
        in {"create_acceptance", "edit_acceptance", "submit_acceptance", "withdraw_acceptance"}
        and active_person_id(actor) != project.pm_id
    ):
        raise PermissionDenied
    if not delegated and business_permissions_enabled():
        if operation is None:
            raise PermissionDenied
        require_operation(actor, project, "annotation." + operation)
    elif not delegated and not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if (
        not business_permissions_enabled()
        and review
        and not (manages_projects(actor) and project_reviewer_eligible(actor))
    ):
        raise PermissionDenied
    # The batch owns its acceptance workflow. An active V1 project can start a
    # full-form V2 batch without converting quotations or existing V1 batches.
    if project.is_legacy or project.commercial_workflow_version not in {1, 2}:
        raise HttpError(409, "当前项目不支持新版验收")


def _eligible(actor, project, *, review=False, operation=None, batch=None):
    _authorize(actor, project, review=review, operation=operation, batch=batch)
    if project.status not in (
        REV7_CREATION_STATES | {"CLOSED"} if project.flow_revision >= 7 else OPERABLE | {"CLOSED"}
    ):
        raise HttpError(409, "当前项目不支持新版验收")


def _locked(actor, acceptance_id, version, *, review=False, operation=None):
    from .member_permissions import member_allows

    actor = _actor(actor)
    pointer = get_object_or_404(AcceptanceBatch.objects.only("project_id"), pk=acceptance_id)
    try:
        project = project_for_actor(
            actor,
            pointer.project_id,
            lock=True,
            include_members=True,
        )
    except (PermissionDenied, Http404):
        if not business_permissions_enabled():
            raise
        return get_object_or_404(AcceptanceBatch.objects.none(), pk=acceptance_id)
    rows = AcceptanceBatch.objects.filter(project=project, workflow_version=2)
    member_readable = member_allows(actor, project, "acceptance")
    if business_permissions_enabled():
        try:
            rows = operation_rows(actor, rows, "annotation.view_acceptance", "project__pm_id")
        except PermissionDenied:
            rows = rows.none()
        if member_readable:
            rows |= AcceptanceBatch.objects.filter(
                project=project, workflow_version=2, recorded_by=actor
            )
    batch = get_object_or_404(rows.select_for_update(), pk=acceptance_id)
    batch.project = project
    _eligible(actor, project, review=review, operation=operation, batch=batch)
    if project.status == "CLOSED" and batch.submission_number < 1:
        raise HttpError(409, "项目已结束，未提交的草稿不可继续发起验收")
    if batch.version != version:
        raise HttpError(409, "验收记录已更新，请刷新后重试")
    if (
        project.status == "DELIVERY_COMPLETED"
        and batch.is_final
        and batch.status not in {S.PROCESSING, S.ACCEPTED}
    ):
        raise HttpError(409, "最终验收已经生效")
    return batch


def _files(actor, project_id, data):
    for key, purpose in (("evidence_file_id", "EVIDENCE"), ("acceptance_file_id", "ACCEPTANCE")):
        if data.get(key):
            row = validate_file_reference(actor, data[key], project_id=project_id, purpose=purpose)
            if purpose == "EVIDENCE" and not row.content_type.startswith("image/"):
                raise HttpError(422, "验收截图必须为图片")


def _validate(data, *, submit=False):
    if "amount" in data:
        validate_tax(data.get("tax_basis"), data.get("tax_amount"), data["amount"])
    quantity = data.get("quantity_description", "").strip()
    if quantity and (
        len(quantity) > 2000
        or re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", quantity) is None
        or Decimal(quantity) <= 0
    ):
        raise HttpError(422, "验收数据量必须是大于 0 的数字")
    if (
        data.get("period_start")
        and data.get("period_end")
        and data["period_end"] < data["period_start"]
    ):
        raise HttpError(422, "验收周期结束日期不能早于开始日期")
    if submit and (
        not data.get("period_start")
        or not data.get("period_end")
        or not data.get("evidence_file_id")
        or not data.get("quantity_description", "").strip()
    ):
        raise HttpError(422, "提交验收须填写周期、数据量描述并上传截图")
    check_url(data.get("material_url", ""))
    check_url(data.get("acceptance_url", ""))


def _save(actor, batch, action, before, reason="", after_extra=None):
    batch.updated_by = actor
    batch.version += 1
    batch.save()
    from .operations.recalculation import invalidate_acceptance_output

    invalidate_acceptance_output(batch, before.get("status"))
    _event(actor, batch, action, before, reason, after_extra=after_extra)
    return _write_result(actor, batch)


@transaction.atomic
def acceptance_create_v2(actor, data):
    actor = _actor(actor)
    data = validated(AcceptanceV2Create, data)
    key = data.pop("idempotency_key")
    # Hash the validated business intent, before generated numbering/title.
    data["amount"] = data["amount"].quantize(Decimal("0.01"))
    for field in ("title", "delivery_scope", "material_url"):
        data[field] = data[field] or ""
    # 历史创建请求的幂等指纹不含这两个可选字段。
    intent_hashes = tax_intent_hashes(
        {k: v for k, v in data.items() if v is not None or k not in {"tax_basis", "tax_amount"}}
    )
    project = project_for_actor(actor, data.pop("project_id"), lock=True, include_members=True)
    _authorize(actor, project, operation="create_acceptance")
    lock_idempotency(actor, key, "acceptance-create")
    existing = AcceptanceBatch.objects.filter(recorded_by=actor, creation_key=key).first()
    if existing is not None:
        if existing.creation_hash not in intent_hashes:
            raise HttpError(409, "创建键已用于其他验收内容")
        return _write_result(actor, existing)
    if not creation_status_allowed(project):
        raise HttpError(409, "业务已完成，不可新增验收批次")
    if (
        data["is_final"]
        and AcceptanceBatch.objects.filter(project=project, is_final=True)
        .exclude(status=S.VOIDED)
        .exists()
    ):
        raise HttpError(409, "项目已有最终验收批次")
    company = project.company
    _validate(data)
    _files(actor, project.pk, data)
    sequence = (
        AcceptanceBatch.objects.filter(project=project).aggregate(n=Max("sequence"))["n"] or 0
    ) + 1
    data["title"] = data["title"] or f"第 {sequence} 批验收"
    data["delivery_scope"] = data["delivery_scope"] or ""
    data["material_url"] = data["material_url"] or ""
    batch = AcceptanceBatch.objects.create(
        project=project,
        company=company,
        company_snapshot=basic_company_snapshot(company) if company else {},
        sequence=sequence,
        workflow_version=2,
        recorded_by=actor,
        updated_by=actor,
        creation_key=key,
        creation_hash=intent_hashes[0],
        **data,
    )
    _event(actor, batch, "CREATE", {})
    return _write_result(actor, batch)


@transaction.atomic
def acceptance_update_v2(actor, acceptance_id, data):
    from .acceptance_read import preserve_redacted_originals

    actor = _actor(actor)
    data = validated(AcceptanceV2Update, data)
    batch = _locked(actor, acceptance_id, data.pop("version"), operation="edit_acceptance")
    data.pop("project_id", None)
    # Fields removed from the compact form must not erase historical values.
    for key in ("title", "delivery_scope", "material_url"):
        if data[key] is None:
            data.pop(key)
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可修改")
    if data["tax_basis"] is None and data["tax_amount"] is None:
        data["tax_basis"], data["tax_amount"] = batch.tax_basis, batch.tax_amount
    _validate(data)
    _files(actor, batch.project_id, data)
    preserve_redacted_originals(actor, batch, data)
    _validate_edit_amount(batch, data["amount"], _allocated(batch))
    if (
        data["is_final"]
        and not batch.is_final
        and AcceptanceBatch.objects.filter(project=batch.project, is_final=True)
        .exclude(pk=batch.pk)
        .exclude(status=S.VOIDED)
        .exists()
    ):
        raise HttpError(409, "项目已有最终验收批次")
    before = _snapshot(batch)
    for key, value in data.items():
        setattr(batch, key, value)
    return _save(actor, batch, "UPDATE", before)


@transaction.atomic
def acceptance_submit_v2(actor, acceptance_id, data):
    actor = _actor(actor)
    payload = validated(AcceptanceAction, data)
    batch = _locked(actor, acceptance_id, payload["version"], operation="submit_acceptance")
    freeze_company(batch)
    if batch.status not in EDITABLE:
        raise HttpError(409, "当前验收状态不可提交")
    if batch.project.status == "DELIVERY_COMPLETED" and batch.is_final:
        raise HttpError(409, "最终验收已经生效")
    fields = {
        "period_start": batch.period_start,
        "period_end": batch.period_end,
        "evidence_file_id": batch.evidence_file_id,
        "quantity_description": batch.quantity_description,
    }
    _validate(fields, submit=True)
    validate_tax(batch.tax_basis, batch.tax_amount, batch.amount, required=True)
    _files(actor, batch.project_id, fields)
    before = _snapshot(batch)
    if not batch.acceptance_no:
        batch.acceptance_no = next_acceptance_number()
    batch.status = S.SUBMITTED
    batch.submission_number += 1
    batch.submitted_by = actor
    batch.submitted_at = timezone.now()
    result = _save(actor, batch, "SUBMIT", before)
    open_business_task(
        approval_type="PROJECT_ACCEPTANCE",
        object_type="acceptance_batch",
        object_id=batch.pk,
        initiator_id=actor.pk,
        round=batch.submission_number,
        snapshot={
            **tax_snapshot(batch),
            "project_id": batch.project_id,
            "project_name": batch.project.project_name,
            "customer_name": batch.project.customer.customer_name,
            "title": batch.title,
            "delivery_scope": batch.delivery_scope,
            "acceptance_no": batch.acceptance_no,
            "amount": str(batch.amount),
            "is_final": batch.is_final,
            "period_start": batch.period_start.isoformat(),
            "period_end": batch.period_end.isoformat(),
            "quantity_description": batch.quantity_description,
            "evidence_file_id": batch.evidence_file_id,
            "acceptance_file_id": batch.acceptance_file_id,
            "acceptance_url": batch.acceptance_url,
            "remarks": batch.remarks,
        },
    )
    return result


@transaction.atomic
def acceptance_withdraw_v2(actor, acceptance_id, data):
    actor = _actor(actor)
    payload = validated(AcceptanceAction, data)
    batch = _locked(actor, acceptance_id, payload["version"], operation="withdraw_acceptance")
    if batch.status != S.SUBMITTED or batch.submitted_by_id != actor.pk:
        raise HttpError(409, "仅提交人可撤回待审核验收")
    before = _snapshot(batch)
    batch.status = S.WITHDRAWN
    result = _save(actor, batch, "WITHDRAW", before)
    finish_business_task(
        approval_type="PROJECT_ACCEPTANCE",
        object_id=batch.pk,
        actor_id=actor.pk,
        status="WITHDRAWN",
        at=timezone.now(),
    )
    return result


def validate_acceptance_review(actor, batch, payload, task, *, task_id=None):
    if batch.status != S.SUBMITTED:
        raise HttpError(409, "当前验收状态不可审核")
    if batch.submitted_by_id == actor.pk:
        raise PermissionDenied
    if not task or task.status != "PENDING" or (task_id is not None and task.pk != task_id):
        raise HttpError(409, "审批待办已更新")
    reason = payload["reason"].strip()
    if not payload["approve"] and not reason:
        raise HttpError(422, "退回必须填写原因")
    start = payload["period_start"] or batch.period_start
    end = payload["period_end"] or batch.period_end
    _validate({"period_start": start, "period_end": end})
    if payload["approve"]:
        review_tax(batch, payload)
        if (
            batch.is_final
            and AcceptanceBatch.objects.filter(project=batch.project, workflow_version=1)
            .exclude(status__in={S.ACCEPTED, S.VOIDED})
            .exists()
        ):
            raise HttpError(409, "仍有旧版验收批次未完成，请先完成或作废后再通过最终验收")
    return reason, start, end, S.ACCEPTED if payload["approve"] else S.NEEDS_CHANGES


def acceptance_review_v2(actor, acceptance_id, data, *, task_id=None):
    actor = _actor(actor)
    payload = validated(AcceptanceReview, data)
    with transaction.atomic():
        batch = _locked(
            actor,
            acceptance_id,
            payload["version"],
            review=True,
            operation="approve_acceptance" if payload["approve"] else "return_acceptance",
        )
        task = current_business_task(
            approval_type="PROJECT_ACCEPTANCE", object_id=batch.pk, lock=True
        )
        reason, start, end, target_status = validate_acceptance_review(
            actor, batch, payload, task, task_id=task_id
        )
        before = _snapshot(batch)
        if payload["approve"]:
            approved_company, _ = resolved_company_facts(batch)
            batch.period_start = start
            batch.period_end = end
            batch.approved_by = actor
            batch.approved_at = timezone.now()
            batch.tax_basis, batch.tax_amount = review_tax(batch, payload)
            batch.tax_confirmed_by = actor
            batch.tax_confirmed_at = batch.approved_at
            _event(actor, batch, "TAX_CONFIRM", before)
            batch.effective_at = batch.approved_at
            if batch.is_final and batch.project.status != "CLOSED":
                from .delivery import _transition

                _transition(
                    actor,
                    batch.project,
                    "CLOSED",
                    "最终验收通过，项目结束",
                    {"acceptance_id": batch.pk},
                )
        batch.status = target_status
        billing_snapshot = None
        if payload["approve"]:
            billing_snapshot = {
                **tax_snapshot(batch),
                "project_id": batch.project_id,
                "customer_id": batch.project.customer_id,
                "company_id": approved_company.pk if approved_company else None,
                "company_snapshot": resolved_company_facts(batch)[1],
                "pm_id": batch.project.pm_id,
                "project_code": batch.project.project_code,
                "project_name": batch.project.project_name,
                "customer_name": batch.project.customer.customer_name,
                "pm_name": batch.project.pm.name,
                "acceptance_no": batch.acceptance_no,
                "amount": str(batch.amount),
                "is_final": batch.is_final,
                "period_start": batch.period_start.isoformat(),
                "period_end": batch.period_end.isoformat(),
                "approved_at": batch.approved_at.isoformat(),
                "evidence_file_id": batch.evidence_file_id,
                "approval_task_id": task.pk,
                "approval_instance_id": task.instance_id,
            }
        result = _save(
            actor,
            batch,
            "APPROVE" if payload["approve"] else "RETURN",
            before,
            reason,
            {"billing_snapshot": billing_snapshot, "billing_application_required": True}
            if billing_snapshot
            else None,
        )
        decision = "APPROVE" if payload["approve"] else "RETURN"
        record_business_review(
            approval_type="PROJECT_ACCEPTANCE",
            object_type="acceptance_batch",
            object_id=batch.pk,
            actor_id=actor.pk,
            decision=decision,
            reason=reason,
            version=batch.version,
            round=batch.submission_number,
            decided_at=timezone.now(),
        )
        finish_business_task(
            approval_type="PROJECT_ACCEPTANCE",
            object_id=batch.pk,
            actor_id=actor.pk,
            status=decision,
            at=timezone.now(),
        )
        if payload["approve"]:
            from modules.hr import services as hr_services

            from .billing_applications import ensure_billing_snapshot
            from .stage_invoice_lifecycle import sync_stage_invoice_status

            ensure_billing_snapshot(actor, batch)
            sync_stage_invoice_status(actor, batch.project_id)
            hr_services.terminate_project_recruitment_requests(project_id=batch.project_id)
            result = _write_result(actor, batch)
    return result


def acceptance_retry_billing_v2(actor, acceptance_id, data):
    _actor(actor)
    raise HttpError(409, "财务交接已改由 PMO 提交开票申请")
