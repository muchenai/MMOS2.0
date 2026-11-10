"""Application review observations, including approval-owned frozen routing facts."""

from modules.approval import services as approvals
from modules.iam.services import business_permissions_enabled

from .applications import application_operation, application_review_decision
from .permission_diagnosis import check, decision_checks, pending_checks


def application_facts(evaluator, subject, application, operation, result):
    granular = business_permissions_enabled()
    action = "approve_application" if operation == "application.approve" else "return_application"
    codes = (
        ["annotation.view_application", "annotation." + action]
        if granular
        else ["annotation.view_project", "annotation.manage_all_projects"]
    )
    approval = approvals.project_permission_diagnosis(
        evaluator,
        subject,
        application_id=application.pk,
        owner_person_id=application.responsible_pm_id,
    )
    if application.details.get("quotation_composite") or approval["quotation_policy"]:
        codes += [
            "annotation.view_project",
            "annotation.view_quotation",
            "annotation.review_quotation",
        ]
    result["permission_codes"] = list(dict.fromkeys(codes))
    result["assigned"] = approval["assigned"]
    result["versions"].extend(approval["versions"])
    checks = result["checks"]
    if subject and subject.is_active and not subject.is_integration_principal:
        decision = application_review_decision(subject, application, action)
        checks.extend(
            decision_checks(decision, "permission.application_review", "当前审批资格与操作授权")
        )
        permitted = application_operation(subject, application, action)
        checks.append(
            check(
                "scope.application_operation",
                "scope",
                permitted,
                "申请查看及操作权限范围",
                reason="permission.application_operation_not_allowed"
                if not permitted
                else "permission.application_operation_allowed",
            )
        )
    for key, label in (
        ("frozen_candidate", "提交时冻结候选名单"),
        ("current_candidate", "候选人当前身份与来源资格"),
    ):
        if approval[key] is not None:
            # This explains the pool; only the operation-specific shared decision
            # decides whether its qualification is required for this action.
            checks.append(
                check("approval." + key, "business", approval[key], label, blocking=False)
            )
    checks.append(
        check(
            "business.application_state",
            "business",
            application.status == "SUBMITTED" and application.project_id is None,
            "申请已提交且尚未建项",
        )
    )
    submissions = application.details.get("submissions", [])
    count = len(submissions) if isinstance(submissions, list) else 0
    checks.append(check("business.submission_snapshot", "business", count > 0, "存在提交轮次记录"))
    task_required = granular or application.project_type == "SUBPROJECT" or approval["exists"]
    task_valid = not task_required or bool(
        approval["exists"]
        and approval["pending"]
        and approval["object_matches"]
        and approval["round"] == count
        and approval["current_round"] == count
    )
    checks.append(
        check(
            "approval.task_state_and_round", "business", task_valid, "当前审批待办、对象及轮次一致"
        )
    )
    pending = ["concurrency.application_version", "input.review_payload"]
    if action == "approve_application":
        pending.append("business.project_construction")
    if application.project_type == "SUBPROJECT":
        pending.append("concurrency.review_idempotency")
    pending_checks(result, pending)
