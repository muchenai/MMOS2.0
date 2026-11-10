"""Revision 7 same-customer approval commands and all-member scoped reads."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval.services import (
    current_business_task,
    finish_business_task,
    record_business_review,
)
from modules.iam.services import require_finance_workspace

from ..acceptance_schemas import AcceptanceGroupApprove
from ..company_snapshots import basic_company_display, public_company_snapshots
from ..models import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceBatch,
    AcceptanceGroupHandoff,
)
from .acceptance_company import require_frozen_company, resolved_company_facts
from .acceptance_v2 import _actor, _eligible
from .acceptances import _event, _snapshot
from .access import project_for_actor, visible_projects
from .finance_projection import FinanceProjection, require_search
from .project_read_authorization import ProjectReadAuthorization
from .quotations import fingerprint, lock_idempotency
from .settlement_access import operation_allowed, operation_rows


def group_members(group, *, finance=False):
    rows = group.members.select_related("batch__project", "batch__billing_request")
    if finance:
        rows = rows.select_related("batch__project__mentor_pm")
    return list(rows)


def require_group_access(actor, members, *, finance=False, operation=None):
    authorization = ProjectReadAuthorization(actor)
    projects = {member.batch.project_id: member.batch.project for member in members}
    visible = set(
        visible_projects(actor, authorization=authorization)
        .filter(pk__in=projects)
        .values_list("pk", flat=True)
    )
    permission = operation or (
        "annotation.view_settlement_invoice" if finance else "annotation.view_acceptance"
    )
    if (
        not projects
        or set(projects) != visible
        or any(
            not operation_allowed(actor, project, permission, authorization=authorization)
            for project in projects.values()
        )
    ):
        raise PermissionDenied
    return authorization


def group_out(actor, group, *, finance=False, include_invoice_facts=False):
    members = group_members(group, finance=finance)
    authorization = require_group_access(actor, members, finance=finance)
    handoff = group.handoff
    from .acceptance_company import resolved_company_facts

    company, company_snapshot = resolved_company_facts(group)
    company_status = company.status if company else None
    can_retry = all(
        operation_allowed(
            actor,
            member.batch.project,
            "annotation.retry_acceptance_billing",
            authorization=authorization,
        )
        for member in members
    )
    active_invoice = finance and group.invoices.filter(status="ISSUED").exists()
    can_invoice = (
        finance
        and not active_invoice
        and handoff.status == "READY"
        and all(
            operation_allowed(
                actor,
                member.batch.project,
                "annotation.create_settlement_invoice",
                authorization=authorization,
            )
            for member in members
        )
    )
    output = []
    target = Decimal("0.00")
    completed = True
    for member in members:
        request = getattr(member.batch, "billing_request", None)
        current = (
            request.current_target_amount
            if request and request.current_target_amount is not None
            else member.amount
        )
        target += current
        completed = completed and request is not None and request.status == "COMPLETED"
        output.append(
            {
                **public_company_snapshots(member.snapshot),
                "batch_id": member.batch_id,
                "amount": member.amount,
                "source_event_id": member.source_event_id,
                "current_target_amount": current if finance else None,
                # Responsibility display reads the current project, not the approval evidence.
                "mentor_pm_name": (
                    member.batch.project.mentor_pm.name if member.batch.project.mentor_pm_id else ""
                )
                if finance
                else None,
                **{
                    key: (getattr(request, key) if request else "") if finance else None
                    for key in (
                        "customer_full_name",
                        "taxpayer_id",
                        "invoice_project_name",
                        "tax_classification_code",
                    )
                },
            }
        )
    finance_status = None
    if finance:
        finance_status = (
            "COMPLETED" if completed else "ADJUSTMENT_PENDING" if active_invoice else "PENDING"
        )
    invoice_facts = None
    if finance and include_invoice_facts:
        from .acceptance_group_handoff import group_work_evidence

        invoice_facts = group_work_evidence(group)["members"]
    return {
        "id": group.pk,
        "company_current_status": company_status,
        "company_id": company.pk if company else None,
        "company_snapshot": basic_company_display(company_snapshot),
        "customer_id": group.customer_id,
        "customer_name": members[0].snapshot["customer_name"],
        "total_amount": group.total_amount,
        "current_target_amount": target if finance else None,
        "approved_by_id": group.approved_by_id,
        "approved_at": group.approved_at,
        "handoff_status": handoff.status,
        "error_code": handoff.error_code,
        "attempts": handoff.attempts,
        "can_retry": can_retry and handoff.status != "READY",
        "can_create_invoice": can_invoice
        and company_status == "ACTIVE"
        and not completed
        and target > 0,
        "can_complete_zero": can_invoice and not completed and target == 0,
        "finance_status": finance_status,
        "invoice_facts": invoice_facts,
        "members": output,
        "history": list(
            handoff.history.order_by("id").values("id", "status", "error_code", "attempted_at")
        ),
    }


def _read_acceptance_group_detail(actor, group_id, *, finance=False):
    actor = _actor(actor)
    group = get_object_or_404(
        AcceptanceApprovalGroup.objects.select_related("handoff", "company"), pk=group_id
    )
    return group_out(actor, group, finance=finance, include_invoice_facts=finance)


def scoped_group_rows(actor, *, finance=False, operation=None):
    authorization = ProjectReadAuthorization(actor)
    permission = operation or (
        "annotation.view_settlement_invoice" if finance else "annotation.view_acceptance"
    )
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        permission,
        "pm_id",
        authorization=authorization,
    )
    inaccessible = AcceptanceApprovalMember.objects.exclude(batch__project__in=projects).values(
        "group_id"
    )
    return AcceptanceApprovalGroup.objects.exclude(pk__in=inaccessible)


def _read_acceptance_groups(
    actor, *, finance=False, project_id=None, search="", offset=0, limit=20
):
    actor = _actor(actor)
    rows = scoped_group_rows(actor, finance=finance).select_related("handoff", "company")
    if finance:
        rows = rows.filter(handoff__status="READY")
    if project_id is not None:
        rows = rows.filter(members__batch__project_id=project_id)
    if search.strip():
        term = search.strip()
        rows = rows.filter(
            Q(members__snapshot__project_name__icontains=term)
            | Q(members__snapshot__customer_name__icontains=term)
            | Q(members__snapshot__acceptance_no__icontains=term)
        )
    rows = rows.distinct().order_by("-pk")
    return {
        "count": rows.count(),
        "items": [group_out(actor, row, finance=finance) for row in rows[offset : offset + limit]],
    }


def acceptance_group_candidates(
    actor, *, customer_id=None, company_id=None, search="", offset=0, limit=50
):
    from .acceptance_read import AcceptanceReadProjection, acceptance_read_rows
    from .acceptances import _result

    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    projects = visible_projects(actor, authorization=authorization)
    projects = operation_rows(
        actor, projects, "annotation.approve_acceptance", "pm_id", authorization=authorization
    )
    projects = operation_rows(
        actor, projects, "annotation.view_acceptance", "pm_id", authorization=authorization
    )
    rows = AcceptanceBatch.objects.filter(
        project__in=projects,
        project__flow_revision__gte=7,
        workflow_version=2,
        status="SUBMITTED",
        approval_group_member__isnull=True,
    ).exclude(submitted_by=actor)
    if customer_id is not None:
        rows = rows.filter(project__customer_id=customer_id)
    if company_id is not None:
        from .company_history import attributed_company_filter

        rows = rows.filter(attributed_company_filter(AcceptanceBatch, company_id))
    if search.strip():
        term = search.strip()
        rows = rows.filter(
            Q(project__customer__customer_name__icontains=term)
            | Q(project__project_name__icontains=term)
            | Q(acceptance_no__icontains=term)
        )
    count = rows.count()
    page = list(
        acceptance_read_rows(rows.order_by("project__customer_id", "pk"))[offset : offset + limit]
    )
    projection = AcceptanceReadProjection(page, authorization)
    return {"count": count, "items": [_result(actor, row, projection=projection) for row in page]}


def approve_acceptance_group(actor, data, *, task_id=None, single_period=None):
    actor = _actor(actor)
    data = validated(AcceptanceGroupApprove, data)
    items = sorted(data["items"], key=lambda item: item["acceptance_id"])
    ids = [item["acceptance_id"] for item in items]
    if len(set(ids)) != len(ids):
        raise HttpError(422, "不可重复选择同一验收")
    digest = fingerprint(
        {"items": items, "reason": data["reason"].strip(), "single_period": single_period}
    )
    with transaction.atomic():
        # Every competing path locks projects first, then batches, in primary-key order.
        pointers = list(AcceptanceBatch.objects.filter(pk__in=ids).values_list("pk", "project_id"))
        if len(pointers) != len(ids):
            raise Http404
        projects = {
            pk: project_for_actor(actor, pk, lock=True) for pk in sorted({p[1] for p in pointers})
        }
        for project in projects.values():
            _eligible(actor, project, review=True, operation="approve_acceptance")
            if project.flow_revision < 7:
                raise HttpError(409, "合并审批仅适用于新版项目流程")
        if len({project.customer_id for project in projects.values()}) != 1:
            raise HttpError(409, "仅同一客户的验收可合并通过")
        lock_idempotency(actor, data["idempotency_key"], "acceptance-group")
        existing = AcceptanceApprovalGroup.objects.filter(
            approved_by=actor, idempotency_key=data["idempotency_key"]
        ).first()
        if existing:
            if existing.request_hash != digest:
                raise HttpError(409, "请求键已用于其他审批内容")
            return group_out(actor, existing)
        batches = list(
            AcceptanceBatch.objects.select_for_update().filter(pk__in=ids).order_by("pk")
        )
        companies = {
            require_frozen_company(batch, projects[batch.project_id]).pk for batch in batches
        }
        if len(companies) != 1:
            raise HttpError(409, "仅同一公司主体的验收可合并通过")
        tasks = {}
        for item, batch in zip(items, batches, strict=True):
            batch.project = projects[batch.project_id]
            if (
                batch.workflow_version != 2
                or batch.version != item["version"]
                or batch.status != "SUBMITTED"
                or hasattr(batch, "approval_group_member")
            ):
                raise HttpError(409, "所选验收已更新，请刷新后重新选择")
            if batch.submitted_by_id == actor.pk:
                raise PermissionDenied
            if not batch.acceptance_no or not batch.period_start or not batch.period_end:
                raise HttpError(409, "验收提交事实不完整")
            task = current_business_task(
                approval_type="PROJECT_ACCEPTANCE", object_id=batch.pk, lock=True
            )
            if not task or task.status != "PENDING" or (task_id is not None and task.pk != task_id):
                raise HttpError(409, "审批待办已更新")
            tasks[batch.pk] = task
        before_snapshots = {batch.pk: _snapshot(batch) for batch in batches}
        if single_period:
            from .acceptance_v2 import _validate

            batch = batches[0]
            batch.period_start = single_period.get("period_start") or batch.period_start
            batch.period_end = single_period.get("period_end") or batch.period_end
            _validate({"period_start": batch.period_start, "period_end": batch.period_end})
        now = timezone.now()
        total = sum((batch.amount for batch in batches), Decimal("0.00"))
        if total > Decimal("9999999999999999.99"):
            raise HttpError(422, "合并金额超出支持范围")
        group = AcceptanceApprovalGroup.objects.create(
            customer_id=next(iter(projects.values())).customer_id,
            company_id=next(iter(companies)),
            company_snapshot=resolved_company_facts(batches[0])[1],
            total_amount=total,
            approved_by=actor,
            approved_at=now,
            idempotency_key=data["idempotency_key"],
            request_hash=digest,
        )
        for batch in batches:
            before = before_snapshots[batch.pk]
            batch.status = "ACCEPTED"
            batch.approved_by = actor
            batch.approved_at = now
            batch.effective_at = now
            batch.updated_by = actor
            batch.version += 1
            batch.save()
            snapshot = {
                **_snapshot(batch),
                "project_id": batch.project_id,
                "customer_id": batch.project.customer_id,
                "pm_id": batch.project.pm_id,
                "project_code": batch.project.project_code,
                "project_name": batch.project.project_name,
                "customer_name": batch.project.customer.customer_name,
                "pm_name": batch.project.pm.name,
                "approved_at": now.isoformat(),
                "approval_task_id": tasks[batch.pk].pk,
                "approval_instance_id": tasks[batch.pk].instance_id,
            }
            _event(
                actor,
                batch,
                "APPROVE",
                before,
                data["reason"].strip(),
                after_extra={"billing_snapshot": snapshot, "approval_group_id": group.pk},
            )
            event = batch.events.order_by("-id").first()
            AcceptanceApprovalMember.objects.create(
                group=group, batch=batch, amount=batch.amount, snapshot=snapshot, source_event=event
            )
            record_business_review(
                approval_type="PROJECT_ACCEPTANCE",
                object_type="acceptance_batch",
                object_id=batch.pk,
                actor_id=actor.pk,
                decision="APPROVE",
                reason=data["reason"].strip(),
                version=batch.version,
                round=batch.submission_number,
                decided_at=now,
            )
            finish_business_task(
                approval_type="PROJECT_ACCEPTANCE",
                object_id=batch.pk,
                actor_id=actor.pk,
                status="APPROVE",
                at=now,
            )
            if batch.is_final and batch.project.status != "CLOSED":
                from .delivery import _transition

                _transition(
                    actor,
                    batch.project,
                    "CLOSED",
                    "最终验收通过，项目结束",
                    {"acceptance_id": batch.pk, "approval_group_id": group.pk},
                )
        AcceptanceGroupHandoff.objects.create(group=group)
        from .acceptance_group_handoff import enqueue_group_handoff

        transaction.on_commit(lambda: enqueue_group_handoff(group.pk), robust=True)
    # Side effects never decide approval success. A persisted pending row survives broker loss.
    from .acceptance_group_handoff import process_group_handoff

    process_group_handoff(group.pk)
    return acceptance_group_detail(actor, group.pk)


def acceptance_group_detail(actor, group_id, *, finance=False):
    if not finance:
        return _read_acceptance_group_detail(actor, group_id)
    context = require_finance_workspace(actor)
    value = _read_acceptance_group_detail(actor, group_id, finance=True)
    return FinanceProjection(actor, context=context, value=value).result("invoice", value)


def acceptance_groups(actor, *, finance=False, project_id=None, search="", offset=0, limit=20):
    if not finance:
        return _read_acceptance_groups(
            actor, project_id=project_id, search=search, offset=offset, limit=limit
        )
    context = require_finance_workspace(actor)
    if search.strip():
        require_search(
            actor,
            "invoice",
            ("project_name", "customer_name", "acceptance_no"),
            project_id=project_id,
            context=context,
        )
    value = _read_acceptance_groups(
        actor, finance=True, project_id=project_id, search=search, offset=offset, limit=limit
    )
    return FinanceProjection(actor, context=context, value=value).result("invoice", value)
