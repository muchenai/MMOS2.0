"""Revision 7 same-customer approval commands and all-member scoped reads."""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import require_finance_workspace

from ..company_snapshots import basic_company_display, public_company_snapshots
from ..models import (
    AcceptanceApprovalGroup,
    AcceptanceApprovalMember,
    AcceptanceBatch,
    AcceptanceGroupHandoffAttempt,
    SettlementInvoice,
)
from .acceptance_company import CompanyReadFacts, resolved_company_facts
from .acceptance_v2 import _actor
from .access import visible_projects
from .finance_projection import FinanceProjection, require_search
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_allowed, operation_rows


def group_members(group, *, finance=False):
    rows = group.members.select_related("batch__project", "batch__billing_request")
    if finance:
        rows = rows.select_related("batch__project__mentor_pm")
    return list(rows)


def require_group_access(actor, members, *, finance=False, operation=None, authorization=None):
    authorization = authorization or ProjectReadAuthorization(actor)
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


class GroupReadProjection:
    def __init__(self, actor, groups, *, finance, authorization):
        members = list(
            AcceptanceApprovalMember.objects.filter(group__in=groups).select_related(
                "batch__project__mentor_pm", "batch__billing_request"
            )
        )
        if groups:
            require_group_access(actor, members, finance=finance, authorization=authorization)
        self.members = {}
        for member in members:
            self.members.setdefault(member.group_id, []).append(member)
        self.history = {}
        for attempt in (
            AcceptanceGroupHandoffAttempt.objects.filter(handoff__group__in=groups)
            .order_by("id")
            .values("handoff_id", "id", "status", "error_code", "attempted_at")
        ):
            handoff_id = attempt.pop("handoff_id")
            self.history.setdefault(handoff_id, []).append(attempt)
        self.company_facts = CompanyReadFacts(groups)


def group_out(actor, group, *, finance=False, include_invoice_facts=False, projection=None):
    members = (
        projection.members.get(group.pk, [])
        if projection
        else group_members(group, finance=finance)
    )
    if projection is None:
        require_group_access(actor, members, finance=finance)
    elif not members:
        raise PermissionDenied
    handoff = group.handoff
    company, company_snapshot = (
        projection.company_facts.resolve(group) if projection else resolved_company_facts(group)
    )
    company_status = company.status if company else None
    active_invoice = finance and (
        group._active_invoice if projection else group.invoices.filter(status="ISSUED").exists()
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
        "can_retry": False,
        "can_create_invoice": False,
        "can_complete_zero": False,
        "finance_status": finance_status,
        "invoice_facts": invoice_facts,
        "members": output,
        "history": projection.history.get(handoff.pk, [])
        if projection
        else list(
            handoff.history.order_by("id").values("id", "status", "error_code", "attempted_at")
        ),
    }


def _read_acceptance_group_detail(actor, group_id, *, finance=False):
    actor = _actor(actor)
    group = get_object_or_404(
        AcceptanceApprovalGroup.objects.select_related("handoff", "company"), pk=group_id
    )
    return group_out(actor, group, finance=finance, include_invoice_facts=finance)


def scoped_group_rows(actor, *, finance=False, operation=None, authorization=None):
    authorization = authorization or ProjectReadAuthorization(actor)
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
    authorization = ProjectReadAuthorization(actor)
    rows = (
        scoped_group_rows(actor, finance=finance, authorization=authorization)
        .select_related("handoff", "company")
        .annotate(
            _active_invoice=Exists(
                SettlementInvoice.objects.filter(group_id=OuterRef("pk"), status="ISSUED")
            )
        )
    )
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
    count = rows.count()
    page = list(rows[offset : offset + limit])
    projection = GroupReadProjection(actor, page, finance=finance, authorization=authorization)
    return {
        "count": count,
        "items": [group_out(actor, row, finance=finance, projection=projection) for row in page],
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
    _actor(actor)
    raise HttpError(409, "合并审批已停用，请分别审核验收，再由 PMO 提交开票申请")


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
