"""Bounded, metadata-only observations; never run a business command to diagnose it."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import require_permission_diagnosis

from .access import visible_projects
from .applications import visible_applications

OPERATIONS = {
    "application.approve": "application",
    "application.return": "application",
    "quotation.submit": "project",
    "project_cost.view": "project",
}

LABELS = {
    "identity.subject_unavailable": "被诊断账号不存在、已停用或不能交互登录",
    "approval.self_review_forbidden": "提交人不能自审",
    "approval.review_qualification_not_met": "当前审批资格或候选条件不满足",
    "approval.quotation_composite_not_allowed": "立项与报价组合审批条件不满足",
    "permission.application_operation_not_allowed": "当前申请查看与操作权限或范围不满足",
    "permission.view_project": "项目查看权限或范围不满足",
    "permission.view_quotation": "报价查看权限或范围不满足",
    "permission.change_quotation": "报价编辑提交权限或范围不满足",
    "permission.quotation_responsibility": "项目报价职责不满足",
    "identity.quotation_assignment": "报价职责要求有效的公司任职",
    "approval.quotation_policy_blocked": "当前报价审批策略没有可用候选人",
    "business.quotation_not_draft": "当前报价不是可提交草稿",
    "business.quotation_not_returned": "当前报价不符合退回重报条件",
    "business.quotation_record_exists": "当前已有报价记录",
    "business.quotation_legacy_project": "历史项目尚未接入当前报价流程",
    "concurrency.application_version": "执行时重新核对申请版本",
    "input.review_payload": "执行时校验审批输入及退回原因",
    "business.project_construction": "通过前完整校验建项资料与业务条件",
    "concurrency.review_idempotency": "执行时校验审批幂等键",
    "input.quotation_payload": "执行时校验报价请求参数",
    "input.quotation_price_and_material": "执行时校验价格与材料",
    "business.quotation_source_revision": "执行时重新核对报价来源修订",
    "concurrency.quotation_version": "执行时重新核对报价版本",
    "concurrency.quotation_idempotency": "执行时校验报价幂等键",
    "approval.quotation_live_candidates": "提交时重新核对有效审批候选人",
    "business.quotation_current_record": "提交时重新核对当前报价记录",
}


def safe_label(value, fallback):
    return " ".join(value.split())[:160] if isinstance(value, str) and value.strip() else fallback


def object_label(obj, object_type):
    name = obj.snapshot.get("project_name") if object_type == "application" else obj.project_name
    kind = "立项申请" if object_type == "application" else "项目"
    return f"{kind} #{obj.pk} · {safe_label(name, '未命名')}"


def check(key, layer, allowed, label, *, reason=None, blocking=True, detail=""):
    return {
        "key": key,
        "layer": layer,
        "state": "pass" if allowed else "fail",
        "reason_code": reason or key,
        "label": label,
        "detail": detail,
        "blocking": blocking,
    }


def decision_checks(decision, key, label):
    if decision.allowed:
        return [check(key, "permission", True, label)]
    return [
        check(
            key if len(decision.reason_codes) == 1 else f"{key}.{index}",
            "identity"
            if reason.startswith("identity.")
            else "business"
            if reason.startswith(("business.", "approval."))
            else "permission",
            False,
            LABELS.get(reason, label),
            reason=reason,
        )
        for index, reason in enumerate(decision.reason_codes)
    ]


def pending_checks(result, codes):
    for code in dict.fromkeys(codes):
        result["pending_checks"].append(code)
        result["checks"].append(
            {
                "key": "pending." + code,
                "layer": "input",
                "state": "pending",
                "reason_code": code,
                "label": LABELS.get(code, "执行时重新校验业务条件"),
                "detail": "本次只读诊断不执行提交。",
                "blocking": True,
            }
        )


def permission_diagnosis_options(evaluator, *, object_type, search="", offset=0, limit=20):
    evaluator = require_permission_diagnosis(evaluator)
    if (
        object_type not in {"application", "project"}
        or type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 50
        or not isinstance(search, str)
        or len(search) > 200
    ):
        raise HttpError(422, "诊断候选参数无效")
    try:
        if object_type == "application":
            rows = visible_applications(evaluator, search=search.strip())
        else:
            rows = visible_projects(evaluator)
            if search.strip():
                rows = rows.filter(
                    Q(project_name__icontains=search.strip())
                    | Q(project_code__icontains=search.strip())
                )
    except PermissionDenied:
        return {"count": 0, "items": []}
    total = rows.count()
    page = rows.order_by("-pk")[offset : offset + limit]
    result = {
        "count": total,
        "items": [{"id": obj.pk, "label": object_label(obj, object_type)} for obj in page],
    }
    require_permission_diagnosis(evaluator)
    return result


def permission_diagnosis_facts(evaluator, subject, *, object_type, object_id, operation):
    evaluator = require_permission_diagnosis(evaluator)
    if (
        operation not in OPERATIONS
        or OPERATIONS[operation] != object_type
        or type(object_id) is not int
        or object_id <= 0
    ):
        raise HttpError(422, "不支持的诊断对象或操作")
    try:
        rows = (
            visible_applications(evaluator)
            if object_type == "application"
            else visible_projects(evaluator)
        )
        obj = get_object_or_404(rows, pk=object_id)
    except PermissionDenied:
        raise Http404 from None
    subject = (
        get_user_model().objects.filter(pk=subject.pk).first() if subject is not None else None
    )
    usable = bool(subject and subject.is_active and not subject.is_integration_principal)
    result = {
        "object_label": object_label(obj, object_type),
        "object_version": obj.version,
        "owner_person_id": obj.responsible_pm_id if object_type == "application" else obj.pm_id,
        "assigned": False,
        "permission_codes": [],
        "checks": [],
        "field_access": [],
        "pending_checks": [],
        "versions": [{"kind": object_type, "id": obj.pk, "version": obj.version}],
        "qualified": False,
        "entry": None,
        "submission_mode": None,
    }
    if not usable:
        result["checks"].append(
            check(
                "identity.subject_unavailable",
                "identity",
                False,
                LABELS["identity.subject_unavailable"],
            )
        )
    if object_type == "application":
        from .permission_diagnosis_application import application_facts

        # A disabled user's ID still identifies their historical frozen membership.
        # The identity failure above remains blocking; the domain skips live action
        # qualification for unusable users while retaining the read-only history.
        application_facts(evaluator, subject, obj, operation, result)
    elif operation == "quotation.submit":
        from .permission_diagnosis_quotation import quotation_facts

        quotation_facts(evaluator, subject if usable else None, obj, result)
    else:
        from .permission_diagnosis_cost import cost_facts

        cost_facts(subject if usable else None, obj, result)
    result["qualified"] = usable and not any(
        row["state"] == "fail" and row["blocking"] for row in result["checks"]
    )
    require_permission_diagnosis(evaluator)
    return result
