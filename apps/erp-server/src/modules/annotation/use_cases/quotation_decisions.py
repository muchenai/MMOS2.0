"""Read-only quotation qualification, shared by projections and write-side guards.

These decisions are request-local observations, never submission credentials.
Commands still resolve live identity, source, material and approval routing under locks.
"""

from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    company_assignment_qualification,
    project_has_permission,
)

from ..decisions import ActionDecision
from ..models import ProjectQuote
from ..project_status import ProjectStatus

ELIGIBILITY_MESSAGES = {
    "business.quotation_subproject_source": "子项目须立项通过且处于待报价状态",
    "business.quotation_legacy_subproject": "子项目报价已随立项审核确认，不适用独立报价审批",
    "business.quotation_trial_source": "只有试标成功且有可核验修订记录的项目可以报价",
    "business.quotation_project_state": "当前项目状态不允许报价",
    "business.quotation_legacy_state": "历史项目须核验后接入报价流程",
    "business.quotation_legacy_history": "项目已有历史，请先核验历史",
    "business.quotation_unattributed_history": "存在无法可靠归属的历史报价，请先核验历史",
    "business.quotation_project_history": "项目已有立项、报价或财务历史，请先核验历史",
    "business.quotation_financial_history": "项目已有财务历史，请先核验历史",
}


def _denied(reason):
    return ActionDecision(False, (reason,))


def _scope_allows(scope, person_id, project):
    own = person_id == project.pm_id
    return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own


def quotation_responsibility_decision(actor, *, authorization=None, snapshot=None):
    """Preserve rev7's independently delegated responsibility and legacy fallback.

    ``snapshot`` is the caller's same-call ProjectReadAuthorization. It replaces the
    cutover, person and scope reads (and the legacy fallback's rebuild) only; the
    decision order and the live company-assignment check are unchanged.
    """
    if authorization is not None and "rev7_quote_manager" in authorization:
        # The summary has already checked current identity/assignment; do not infer
        # a more specific failure (expiry, deny, etc.) from this boolean snapshot.
        allowed = authorization["rev7_quote_manager"]
    elif snapshot.granular if snapshot is not None else business_permissions_enabled():
        if snapshot is not None:
            authorization = {"person_id": snapshot.person_id, "scopes": snapshot.scopes}
        person_id = (
            authorization.get("person_id") if authorization is not None else active_person_id(actor)
        )
        # The actor's own responsibility: a LEAVING actor keeps it until the access cutoff.
        if (
            not person_id
            or company_assignment_qualification(person_id, allow_leaving=True) != "VALID"
        ):
            return _denied("identity.quotation_assignment")
        allowed = (
            authorization["scopes"].get("annotation.perform_project_quotation") == "all"
            if authorization is not None
            else project_has_permission(actor, "annotation.perform_project_quotation")
        )
    else:
        from .pmo_initiation import pmo_initiation_allowed

        allowed = pmo_initiation_allowed(actor, authorization=snapshot)
    return ActionDecision(True) if allowed else _denied("permission.quotation_responsibility")


def quotation_write_decision(actor, project, *, authorization=None):
    """Write authority only; callers retain the existing project/quotation read guards."""
    allowed = (
        _scope_allows(authorization["write"], authorization["person_id"], project)
        if authorization is not None
        else project_has_permission(
            actor, "annotation.change_quotation", owner_person_id=project.pm_id
        )
    )
    if not allowed:
        return _denied("permission.change_quotation")
    if project.flow_revision >= 7:
        return quotation_responsibility_decision(actor, authorization=authorization)
    return ActionDecision(True)


def quotation_eligibility_decision(project, source, *, review=False):
    """Current project/source eligibility, without validating a command's input."""
    if project.project_type == "SUBPROJECT":
        if project.flow_revision >= 7:
            return (
                ActionDecision(True)
                if not review
                and project.status == "WAITING_QUOTE"
                and source["initiation_status"] == "APPROVED"
                else _denied("business.quotation_subproject_source")
            )
        return _denied("business.quotation_legacy_subproject")
    if (
        source["trial_result"] != "SUCCESS"
        or source["trial_status"] != "SUCCEEDED"
        or not source["trial_result_revision_id"]
    ):
        return _denied("business.quotation_trial_source")
    if project.commercial_workflow_version == 2:
        return (
            ActionDecision(True)
            if project.status == (ProjectStatus.QUOTING if review else ProjectStatus.WAITING_QUOTE)
            else _denied("business.quotation_project_state")
        )
    if project.status != ProjectStatus.QUOTING:
        return _denied("business.quotation_legacy_state")
    if hasattr(project, "_legacy_quotation_eligible"):
        return (
            ActionDecision(True)
            if project._legacy_quotation_eligible
            else _denied("business.quotation_legacy_history")
        )
    # Historical JSON has no trustworthy project relation. Keep the conservative
    # global check and the list's preloaded history result without guessing links.
    if ProjectQuote.objects.filter(is_legacy=True).exists():
        return _denied("business.quotation_unattributed_history")
    if (
        ProjectQuote.objects.filter(project=project).exists()
        or project.status_history.filter(to_status="ESTABLISHED").exists()
        or any(
            getattr(project, relation).exists()
            for relation in ("receivables", "invoices", "payment_plans", "acceptance_batches")
        )
    ):
        return _denied("business.quotation_project_history")
    from ..models.settlement import SettlementInvoice, SettlementReceipt

    if (
        SettlementInvoice.objects.filter(project=project).exists()
        or SettlementReceipt.objects.filter(project=project).exists()
    ):
        return _denied("business.quotation_financial_history")
    return ActionDecision(True)


def quotation_eligibility_reason(decision):
    """Chinese compatibility text and structured reasons share the same rule outcome."""
    return "" if decision.allowed else ELIGIBILITY_MESSAGES[decision.reason_codes[0]]


def quotation_direct_decision(actor, project, *, authorization):
    """Only direct-mode authority, NOT total project access or submission eligibility."""
    if project.flow_revision >= 7:
        responsibility = quotation_responsibility_decision(actor, authorization=authorization)
        if not responsibility.allowed:
            return responsibility
    elif (
        authorization.get("quotation_policies", {}).get("ORDINARY_QUOTATION", {}).get("mode")
        == "REQUIRED"
    ):
        return _denied("approval.quotation_review_required")
    for scope, reason in (
        (authorization["write"], "permission.change_quotation"),
        (
            authorization["scopes"].get("annotation.view_quotation", "none"),
            "permission.view_quotation",
        ),
    ):
        if not _scope_allows(scope, authorization["person_id"], project):
            return _denied(reason)
    if project.flow_revision < 7 and not _scope_allows(
        authorization["scopes"].get("annotation.bypass_quotation_review", "none"),
        authorization["person_id"],
        project,
    ):
        return _denied("permission.bypass_quotation_review")
    return ActionDecision(True)


def quotation_operation_decisions(actor, project, quote=None, *, authorization=None, source=None):
    """Create/edit/submit/requote button qualifications, not command validation.

    Evaluate shared inputs once; list callers pass their existing batch snapshot.
    The source entry lets the existing direct-mode capability reuse eligibility.
    """
    from modules.approval.services import quotation_policy_capability

    from .quotation_queries import quotation_authorization, source_for_project

    authority = authorization if authorization is not None else quotation_authorization(actor)
    actions = ("create", "edit", "submit", "requote")
    read = ActionDecision(True)
    if not actor.is_active:
        read = _denied("identity.inactive")
    else:
        for code in ("view_project", "view_quotation"):
            if not _scope_allows(
                authority["scopes"].get("annotation." + code, "none"),
                authority["person_id"],
                project,
            ):
                read = _denied("permission." + code)
                break
    if read.allowed and project.is_legacy:
        read = _denied("business.quotation_legacy_project")
    if not read.allowed:
        return dict.fromkeys((*actions, "source"), read)
    source = source if source is not None else source_for_project(project)
    eligible = quotation_eligibility_decision(project, source)
    write = quotation_write_decision(actor, project, authorization=authority)
    if not write.allowed or not eligible.allowed:
        return dict.fromkeys(actions, write if not write.allowed else eligible) | {
            "source": eligible
        }
    direct = quotation_direct_decision(actor, project, authorization=authority)
    policy = (
        None
        if project.flow_revision >= 7
        else quotation_policy_capability(
            authority.get("quotation_policies", {}),
            "ORDINARY_QUOTATION",
            project.pm_id,
            has_bypass=direct.allowed,
        )
    )
    pending = (
        "input.quotation_payload",
        "input.quotation_price_and_material",
        "business.quotation_source_revision",
        "concurrency.quotation_version",
    )
    submission_pending = pending + ("concurrency.quotation_idempotency",)
    if not direct.allowed:
        submission_pending += ("approval.quotation_live_candidates",)
    result = {"source": eligible}
    result["create"] = (
        ActionDecision(
            True, pending_checks=submission_pending + ("business.quotation_current_record",)
        )
        if quote is None
        else _denied("business.quotation_record_exists")
    )
    result["requote"] = (
        ActionDecision(
            True, pending_checks=submission_pending + ("business.quotation_current_record",)
        )
        if quote and quote.status == "RETURNED"
        else _denied("business.quotation_not_returned")
    )
    result["edit"] = (
        ActionDecision(True, pending_checks=pending)
        if quote and quote.status == "DRAFT"
        else _denied("business.quotation_not_draft")
    )
    result["submit"] = (
        _denied("business.quotation_not_draft")
        if not quote or quote.status != "DRAFT"
        else _denied("approval.quotation_policy_blocked")
        if policy is not None and policy["blocked_reason"]
        else ActionDecision(True, pending_checks=submission_pending)
    )
    return result


def quotation_operation_decision(
    actor, project, action, quote=None, *, authorization=None, source=None
):
    if action not in {"create", "edit", "submit", "requote"}:
        raise ValueError("Unknown quotation operation")
    return quotation_operation_decisions(
        actor, project, quote, authorization=authorization, source=source
    )[action]
