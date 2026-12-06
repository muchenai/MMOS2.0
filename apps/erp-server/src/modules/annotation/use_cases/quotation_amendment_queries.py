from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import authorization_read_scope, project_has_permission

from ..models import AcceptanceBatch, ProjectQuote, QuotationAmendment
from .quotation_queries import (
    amendment_source_valid,
    quotation_authorization,
    quotation_project,
    quotation_projects,
    quotation_result,
    rev7_quote_manager,
)

TERMINAL = {"CLOSED", "VOIDED", "CANCELLED", "ENDED"}
EDITABLE_BATCHES = {"DRAFT", "NEEDS_CHANGES", "WITHDRAWN"}
APPROVED_BATCHES = {"ACCEPTED"}


def require_permission(actor, project, code):
    if not project_has_permission(actor, "annotation." + code, owner_person_id=project.pm_id):
        raise PermissionDenied


def scope_allows(authorization, code, project):
    scope = authorization["scopes"].get("annotation." + code, "none")
    own = authorization["person_id"] == project.pm_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def finance_visibility(authorization, project):
    full = any(
        scope_allows(authorization, code, project)
        for code in ("adjust_quotation_history", "resolve_quotation_adjustment")
    )
    if not authorization["granular"]:
        full = full or scope_allows(authorization, "view_settlement", project)
    return (
        full or scope_allows(authorization, "view_settlement_invoice", project),
        full or scope_allows(authorization, "view_settlement_receipt", project),
    )


def capabilities(actor, project, *, row=None, authorization=None, pending=False):
    authorization = authorization or quotation_authorization(actor)
    active = project.status not in TERMINAL
    from modules.approval.services import quotation_review_projection

    if row and row.status == "SUBMITTED" and "amendment_reviews" not in authorization:
        authorization["amendment_reviews"] = quotation_review_projection(
            actor, "PROJECT_QUOTATION_AMENDMENT", [row.pk], authorization=authorization
        )
    history = scope_allows(authorization, "adjust_quotation_history", project)
    can_view = history or any(
        scope_allows(authorization, code, project)
        for code in (
            "view_settlement",
            "view_settlement_invoice",
            "view_settlement_receipt",
            "resolve_quotation_adjustment",
        )
    )
    from modules.approval.services import quotation_policy_capability

    policy = (
        None
        if project.flow_revision >= 7
        else quotation_policy_capability(
            authorization.get("quotation_policies", {}),
            "QUOTATION_AMENDMENT",
            project.pm_id,
            has_bypass=scope_allows(authorization, "apply_quotation_amendment", project),
        )
    )
    return dict(
        submission_policy=policy,
        can_request=project.flow_revision < 7
        and active
        and not policy["blocked_reason"]
        and not pending
        and scope_allows(authorization, "request_quotation_amendment", project),
        can_apply=active
        and (
            rev7_quote_manager(actor, authorization=authorization)
            if project.flow_revision >= 7
            else authorization.get("quotation_policies", {})
            .get("QUOTATION_AMENDMENT", {})
            .get("mode")
            != "REQUIRED"
        )
        and not pending
        and scope_allows(authorization, "apply_quotation_amendment", project),
        can_adjust_history=active and history,
        can_view_adjustments=can_view,
        can_review=bool(
            active
            and (not row or authorization.get("amendment_reviews", {}).get(row.pk, True))
            and row
            and row.status == "SUBMITTED"
            and row.actor_id != actor.pk
            and scope_allows(authorization, "review_quotation_amendment", project)
            and (not row.history or history)
        ),
        can_withdraw=bool(
            active
            and row
            and row.status == "SUBMITTED"
            and row.actor_id == actor.pk
            and scope_allows(authorization, "request_quotation_amendment", project)
        ),
    )


def require_amendment_source(project, quote=None):
    if not amendment_source_valid(project, quote):
        raise HttpError(409, "报价与项目的原始审批来源不匹配或立项尚未通过，不可修改")


def require_current(project, quote):
    require_amendment_source(project, quote)
    if project.status in TERMINAL:
        raise HttpError(409, "已关闭或终止项目不可修改报价")
    if quote is None or quote.status != "SUCCEEDED" or quote.is_legacy:
        raise HttpError(409, "仅当前已通过报价可修改")
    if ProjectQuote.objects.filter(
        project=project, is_legacy=False, round__gt=quote.round
    ).exists():
        raise HttpError(409, "仅当前报价可修改")


def current_quote(project, *, lock=False):
    rows = ProjectQuote.objects.filter(project=project, is_legacy=False).order_by("-round")
    if lock:
        rows = rows.select_for_update()
    return rows.first()


def amendment_out(actor, row, *, authorization=None):
    authorization = authorization or quotation_authorization(actor)
    caps = capabilities(actor, row.project, row=row, authorization=authorization)
    invoice, receipt = finance_visibility(authorization, row.project)
    hidden = ([] if invoice else ["invoiced_amount", "invoice_difference"]) + (
        [] if receipt else ["received_amount", "receipt_difference"]
    )
    history = [
        {
            **{key: value for key, value in item.items() if key != "cash_basis"},
            **{key: None for key in hidden},
        }
        for item in row.history
    ]
    return {
        name: getattr(row, name)
        for name in (
            "id",
            "project_id",
            "quote_id",
            "base_version",
            "version",
            "status",
            "before",
            "after",
            "history",
            "reason",
            "actor_id",
            "reviewer_id",
            "review_reason",
            "created_at",
            "decided_at",
        )
    } | {
        "history": history,
        "capabilities": caps,
        "quotation_policy": row.response_snapshot.get("quotation_policy"),
    }


@authorization_read_scope
def quotation_amendment_context(actor, project_id):
    authorization = quotation_authorization(actor)
    project = quotation_project(actor, project_id, authorization=authorization)
    quote = current_quote(project)
    require_current(project, quote)
    pending = QuotationAmendment.objects.filter(project=project, status="SUBMITTED").first()
    return dict(
        quotation=quotation_result(actor, quote, project, authorization=authorization),
        pending_amendment_id=pending.pk if pending else None,
        capabilities=capabilities(
            actor, project, pending=bool(pending), authorization=authorization
        ),
    )


def quotation_amendments(actor, project_id, *, offset=0, limit=50):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    project = quotation_project(actor, project_id)
    authorization = quotation_authorization(actor)
    rows = (
        QuotationAmendment.objects.filter(project=project).select_related("project").order_by("-pk")
    )
    count = rows.count()
    page = list(rows[offset : offset + limit])
    from modules.approval.services import quotation_review_projection

    authorization["amendment_reviews"] = quotation_review_projection(
        actor, "PROJECT_QUOTATION_AMENDMENT", [row.pk for row in page], authorization=authorization
    )
    return dict(
        count=count,
        items=[amendment_out(actor, row, authorization=authorization) for row in page],
    )


def quotation_amendment_detail(actor, amendment_id):
    row = get_object_or_404(QuotationAmendment.objects.select_related("project"), pk=amendment_id)
    quotation_project(actor, row.project_id)
    return amendment_out(actor, row)


def quotation_history_candidates(actor, project_id, *, offset=0, limit=50):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    project = quotation_project(actor, project_id)
    require_amendment_source(project, current_quote(project))
    require_permission(actor, project, "adjust_quotation_history")
    rows = AcceptanceBatch.objects.filter(project=project).order_by("-pk")
    return dict(
        count=rows.count(),
        items=[
            dict(
                batch_id=row.pk,
                title=row.title,
                status=row.status,
                version=row.version,
                amount=row.amount,
                selectable=row.status in EDITABLE_BATCHES | APPROVED_BATCHES,
                blocked_reason=""
                if row.status in EDITABLE_BATCHES | APPROVED_BATCHES
                else "审批中须先撤回；作废或未完成财务交接不可调整",
            )
            for row in rows[offset : offset + limit]
        ],
    )


def quotation_amendment_task_scope(actor, *, review=False, authorization=None):
    authorization = authorization or quotation_authorization(actor)
    try:
        projects = quotation_projects(actor, authorization=authorization)
        if review:
            projects = projects.filter(
                pk__in=quotation_projects(
                    actor, "annotation.review_quotation_amendment", authorization=authorization
                )
            )
        rows = QuotationAmendment.objects.filter(project__in=projects)
        if review:
            from django.db.models import Q

            history_projects = (
                quotation_projects(
                    actor, "annotation.adjust_quotation_history", authorization=authorization
                )
                if authorization["scopes"].get("annotation.adjust_quotation_history", "none")
                != "none"
                else projects.none()
            )
            rows = rows.filter(Q(history=[]) | Q(project__in=history_projects)).exclude(
                project__status__in=TERMINAL
            )
        return rows.values("pk")
    except PermissionDenied:
        return QuotationAmendment.objects.none().values("pk")
