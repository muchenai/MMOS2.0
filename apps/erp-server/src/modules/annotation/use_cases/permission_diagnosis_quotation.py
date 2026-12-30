"""Current quotation entry and qualification without evaluating submission payloads."""

from modules.approval import services as approvals
from modules.iam.services import business_permissions_enabled

from ..models import ProjectQuote
from .permission_diagnosis import check, decision_checks, pending_checks
from .quotation_decisions import (
    ELIGIBILITY_MESSAGES,
    quotation_direct_decision,
    quotation_eligibility_decision,
    quotation_operation_decision,
)
from .quotation_queries import quotation_authorization, source_for_project


def quotation_facts(evaluator, subject, project, result):
    codes = ["view_project", "view_quotation", "change_quotation"]
    if project.flow_revision >= 7:
        codes += (
            ["perform_project_quotation"]
            if business_permissions_enabled()
            else [
                "assign_application_pm",
                "direct_create_project",
            ]
        )
    else:
        codes.append("bypass_quotation_review")
    result["permission_codes"] = ["annotation." + code for code in codes]
    quote = (
        ProjectQuote.objects.filter(project=project, is_legacy=False)
        .only("id", "version", "status", "round", "trial_result_revision_id")
        .order_by("-round")
        .first()
    )
    entry = (
        "create"
        if quote is None
        else "requote"
        if quote.status in {"RETURNED", "TERMINATED"}
        else "submit"
    )
    result["entry"] = entry
    if quote:
        result["versions"].append({"kind": "quotation", "id": quote.pk, "version": quote.version})
    source = source_for_project(project)
    if source["trial_result_revision_id"]:
        result["versions"].append(
            {
                "kind": "trial_result_revision",
                "id": source["trial_result_revision_id"],
                "version": source["trial_result_revision"],
            }
        )
    eligible = quotation_eligibility_decision(project, source)
    result["checks"].append(
        check(
            "business.quotation_source",
            "business",
            eligible.allowed,
            "当前项目与报价来源符合条件"
            if eligible.allowed
            else ELIGIBILITY_MESSAGES[eligible.reason_codes[0]],
            reason="business.quotation_source_allowed"
            if eligible.allowed
            else eligible.reason_codes[0],
        )
    )
    if quote and entry == "submit":
        result["checks"].append(
            check(
                "business.quotation_source_revision",
                "business",
                quote.trial_result_revision_id == source["trial_result_revision_id"],
                "草稿与当前试标来源修订一致",
            )
        )
    if not subject:
        return
    authority = quotation_authorization(subject)
    decision = quotation_operation_decision(
        subject, project, entry, quote, authorization=authority, source=source
    )
    result["checks"].extend(
        decision_checks(decision, "permission.quotation_submit", "当前报价提交资格")
    )
    direct = quotation_direct_decision(subject, project, authorization=authority)
    result["submission_mode"] = "direct" if direct.allowed else "review"
    if project.flow_revision < 7:
        policy = approvals.quotation_policy_capability(
            authority["quotation_policies"],
            "ORDINARY_QUOTATION",
            project.pm_id,
            has_bypass=direct.allowed,
        )
        result["checks"].append(
            check(
                "approval.quotation_policy",
                "business",
                not bool(policy["blocked_reason"]),
                "当前报价提交策略",
                reason="approval.quotation_policy_blocked"
                if policy["blocked_reason"]
                else "approval.quotation_policy_allowed",
            )
        )
        if policy["policy_version_id"]:
            result["versions"].extend(
                approvals.quotation_permission_diagnosis_versions(
                    evaluator,
                    policy_version_ids=[policy["policy_version_id"]],
                )
            )
    pending_checks(result, decision.pending_checks)
    # No signing check: signing is maintained independently in the current flow.
