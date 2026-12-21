"""2.19 试标失败登记、补证、确认与冲回。调用方先锁项目再锁试标。"""

import hashlib
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.approval import services as approval
from modules.audit.services import record_business_operation
from modules.hr import services as hr
from modules.organization.services import lock_structure_mutation

from ..models import ProjectTrial, ProjectTrialResultRevision, ProjectWorkItem
from ..models.notifications import ProjectNotification
from ..models.project_flow import ProjectFlowCommand
from ..schemas import TrialFailureDecision
from .access import check_url, project_for_actor
from .output_binding import effective_output
from .project_read_authorization import ProjectReadAuthorization
from .quotation_timing import DEFERRED
from .trial_output import binding_snapshot, ensure_trial_output_work

EXTERNAL = "EXTERNAL_NO_REVIEW"
INTERNAL = "INTERNAL_NEED_REVIEW"
CONFIRM = "TRIAL_FAILURE_CONFIRM"

REASONS = {
    "CLIENT_INTERNAL_DECIDED": ("客户内定标", EXTERNAL, "CLIENT"),
    "CLIENT_CANCELLED": ("客户取消需求", EXTERNAL, "CLIENT"),
    "CLIENT_TARGET_PRICE_LOW": ("客户目标价过低", EXTERNAL, "CLIENT"),
    "CLIENT_RULE_SCOPE_CHANGE": ("客户规则/范围重大变更", EXTERNAL, "CLIENT"),
    "OTHER_EXTERNAL": ("其他外部原因", EXTERNAL, "CLIENT"),
    "SELF_QUALITY_FAIL": ("质量未达标", INTERNAL, "DELIVERY"),
    "SELF_EFFICIENCY_DELAY": ("效率不足或试标交付逾期", INTERNAL, "DELIVERY"),
    "SELF_PERSONNEL_MISMATCH": ("人员能力不匹配", INTERNAL, "HR_RECRUITMENT"),
    "SELF_TOOL_TECH_FAILURE": ("我方工具 / 平台 / 技术对接故障", INTERNAL, "TECH_TOOL"),
    "SELF_PM_COMM_RISK": ("项目管理 / 客户沟通 / 风险应对不足", INTERNAL, "DELIVERY"),
    "OTHER_INTERNAL": ("其他内部原因", INTERNAL, "DELIVERY"),
}
RESPONSIBILITIES = {
    "CLIENT": "客户侧",
    "BUSINESS": "商务 / 客户增长侧",
    "DELIVERY": "项目交付侧（PM / 执行团队）",
    "HR_RECRUITMENT": "招聘 / 人力侧",
    "TECH_TOOL": "技术 / 工具侧",
    "JOINT": "多方共同责任",
}
FACTS = (
    "failure_flow",
    "failure_category",
    "failure_reason_code",
    "responsibility_code",
    "failure_description",
    "evidence_text",
    "evidence_url",
    "confirmation_round",
    "failure_revision",
)


def current_failure_flow():
    flow = settings.TRIAL_FAILURE_FLOW
    if flow not in {"TRANSITION", "FULL"}:
        raise ImproperlyConfigured("TRIAL_FAILURE_FLOW 必须为 TRANSITION 或 FULL")
    return flow


def failure_facts(row):
    return {field: getattr(row, field) for field in FACTS}


def trial_failure_review_allowed(actor, project, *, authorization=None):
    auth = authorization or ProjectReadAuthorization(actor)
    codes = (
        ("view_project", "view_trial", "approve_application")
        if auth.granular
        else (
            "view_project",
            "manage_all_projects",
        )
    )
    return bool(
        actor.is_active
        and auth.reviewer_eligible
        and auth.person_id != project.pm_id
        and all(
            auth.has_permission(actor, "annotation." + code, owner_person_id=project.pm_id)
            for code in codes
        )
    )


def is_returned(trial):
    return trial.status == "RETROSPECTIVE" and trial.failure_category == EXTERNAL


def validate_failure(trial, payload):
    code = payload["failure_reason_code"]
    if code not in REASONS or payload["responsibility_code"] not in RESPONSIBILITIES:
        raise HttpError(422, "请选择有效的失败原因和责任方")
    if code.startswith("OTHER_") and not payload["failure_description"].strip():
        raise HttpError(422, "其他原因必须补充说明")
    if any(
        payload[key] for key in ("retrospective_content", "lessons_learned", "improvement_actions")
    ):
        raise HttpError(422, "请使用本次试标的佐证或复盘链接")
    category = REASONS[code][1]
    evidence = payload["evidence_text"].strip()
    url = payload["evidence_url"].strip()
    material = payload["material_url"].strip()
    check_url(url)
    check_url(material)
    if category == INTERNAL:
        if evidence or url:
            raise HttpError(422, "内部原因请使用复盘链接")
        return "ENDED" if material else "RETROSPECTIVE"
    if material:
        raise HttpError(422, "外部原因请使用佐证链接")
    if is_returned(trial) and (
        not (url or evidence) or (evidence, url) == (trial.evidence_text, trial.evidence_url)
    ):
        raise HttpError(422, "外因驳回后请补充新的佐证说明或链接")
    return (
        "ENDED"
        if (trial.failure_flow or current_failure_flow()) == "TRANSITION"
        else "TRIAL_FAILURE_REVIEW"
    )


def success_target(project):
    return "WAITING_START" if project.quotation_timing == DEFERRED else "WAITING_QUOTE"


def _snapshot(trial):
    return {
        **failure_facts(trial),
        "status": trial.status,
        "version": trial.version,
        "result": trial.result,
        "failure_reason": trial.failure_reason,
        "responsibility": trial.responsibility,
        "material_url": trial.material_url,
        "first_result_at": trial.first_result_at,
    }


def _apply(actor, project, trial, *, before, target, action, reason, at, output):
    from .trials import _audit_trial, _transition_project, _trial_result

    trial.status = {
        "ENDED": "FAILED",
        "TRIAL_FAILURE_REVIEW": "PENDING_PMO_CONFIRM",
        "RETROSPECTIVE": "RETROSPECTIVE",
        "TRIAL": "IN_PROGRESS",
    }[target]
    trial.version += 1
    trial.retrospective_completed_at = at if target == "ENDED" else None
    if target == "TRIAL_FAILURE_REVIEW":
        trial.confirmation_round += 1
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=trial.result_revisions.count() + 1,
        result="FAILURE",
        failure_reason=trial.failure_reason,
        responsibility=trial.responsibility,
        material_url=trial.material_url,
        reason=reason,
        recorded_by=actor,
        recorded_at=at,
        action=action,
        output_binding=output,
        **failure_facts(trial),
    )
    if target == "TRIAL":
        # 冲回保留在不可变修订中，仅清空当前有效事实。审批轮次不能重用。
        for field in (*FACTS, "failure_reason", "responsibility", "material_url", "result"):
            if field not in {"confirmation_round", "failure_revision"}:
                setattr(trial, field, "")
        trial.first_result_at = trial.failure_revision = None
    trial.save()
    if project.status != target:
        _transition_project(
            actor,
            project,
            target,
            reason=reason or "试标失败处理",
            action="project.trial_result_recorded",
            ended_at=trial.retrospective_completed_at,
        )
    trial.project = project
    ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW", status="OPEN").update(
        status="DONE", completed_at=at
    )
    if target == "TRIAL_FAILURE_REVIEW":
        approval.open_business_task(
            approval_type=CONFIRM,
            object_type="project_trial",
            object_id=trial.pk,
            initiator_id=actor.pk,
            round=trial.confirmation_round,
            snapshot={
                "trial_id": trial.pk,
                "project_id": project.pk,
                "project_name": project.project_name,
                "project_code": project.project_code,
                "customer_name": project.customer.customer_name,
                "pm_id": project.pm_id,
                "pm_name": project.pm.name,
                "version": trial.version,
                "failure_reason": trial.failure_reason,
                "responsibility": trial.responsibility,
                "failure_revision": trial.failure_revision,
            },
        )
    elif target == "RETROSPECTIVE":
        ProjectWorkItem.objects.create(
            project=project,
            kind="TRIAL_REVIEW",
            source_key=f"trial-review:{trial.pk}:{revision.revision}",
            assignee_id=project.pm_id,
            title="补充试标外因佐证" if trial.failure_category == EXTERNAL else "补全试标复盘链接",
            evidence={
                "trial_id": trial.pk,
                "trial_version": trial.version,
                "revision": revision.revision,
            },
        )
    elif target == "ENDED":
        hr.terminate_project_recruitment_requests(project_id=project.pk, trial_id=trial.pk)
        if trial.failure_category == INTERNAL:
            ProjectNotification.objects.get_or_create(
                source_key=f"trial-failed:{trial.pk}:{revision.pk}",
                defaults={
                    "project": project,
                    "actor": actor,
                    "event": "PROJECT_TRIAL_FAILED",
                    "reason": "内部原因试标失败，复盘已完成",
                },
            )
    elif target == "TRIAL":
        ensure_trial_output_work(trial)
    _audit_trial(
        actor, trial, action=f"trial.failure_{action.lower()}", before=before, reason=reason
    )
    if action in {"REGISTERED", "WITHDRAWN"}:
        # 审计保存归属依据，金额用原始凭证逐日查算，迟到数据仍归原期间。
        transfer = action == "REGISTERED"
        record_business_operation(
            actor=None,
            action="trial.cost_transferred" if transfer else "trial.cost_reversed",
            object_type="project_trial",
            object_id=trial.pk,
            before={"status": "PROJECT" if transfer else "COMPANY"},
            after={
                "status": "COMPANY" if transfer else "PROJECT",
                "project_id": project.pk,
                "pm_id": project.pm_id,
                "started_at": trial.started_at,
                "first_result_at": at if transfer else before["first_result_at"],
                "revision_id": revision.pk,
                "failure_revision": revision.failure_revision,
                "round": revision.confirmation_round,
            },
        )
    return _trial_result(trial, actor)


def apply_failure(actor, project, trial, payload, *, completing):
    from .trials import _check_trial_version, validate_trial_result

    before, at = _snapshot(trial), timezone.now()
    if completing:
        _check_trial_version(trial, payload["version"])
        if (
            trial.status != "RETROSPECTIVE"
            or project.status != "RETROSPECTIVE"
            or trial.failure_category != INTERNAL
        ):
            raise HttpError(409, "仅可补录待复盘的内部原因")
        if any(
            payload.get(k) for k in ("failure_reason", "responsibility", "retrospective_content")
        ):
            raise HttpError(422, "复盘时仅能补充复盘链接")
        material = (payload.get("material_url") or "").strip()
        if not material:
            raise HttpError(422, "请填写复盘链接")
        check_url(material)
        trial.material_url = material
        target, action, reason = "ENDED", "REVIEWED", "补齐试标失败复盘"
        output = trial.result_revisions.get(revision=trial.failure_revision).output_binding
    else:
        target = validate_trial_result(project, trial, payload)
        if is_returned(trial):
            if ProjectReadAuthorization(actor).person_id != project.pm_id:
                raise PermissionDenied
            action, reason = "RESUBMITTED", "驳回后重新登记"
        else:
            action, reason = "REGISTERED", "登记试标失败"
            trial.failure_flow = current_failure_flow()
            trial.failure_revision = trial.result_revisions.count() + 1
            trial.first_result_at = at
        trial.result = "FAILURE"
        trial.failure_reason_code = payload["failure_reason_code"]
        trial.responsibility_code = payload["responsibility_code"]
        trial.failure_reason, trial.failure_category, _ = REASONS[trial.failure_reason_code]
        trial.responsibility = RESPONSIBILITIES[trial.responsibility_code]
        for field in ("failure_description", "evidence_text", "evidence_url", "material_url"):
            setattr(trial, field, payload[field].strip())
        output = binding_snapshot(effective_output(project))
    if (
        before["status"] == "RETROSPECTIVE"
        and not ProjectWorkItem.objects.select_for_update()
        .filter(
            project=project,
            kind="TRIAL_REVIEW",
            status="OPEN",
            evidence__trial_id=trial.pk,
            evidence__trial_version=trial.version,
        )
        .exists()
    ):
        raise HttpError(409, "试标复盘待办已变更，请刷新")
    return _apply(
        actor,
        project,
        trial,
        before=before,
        target=target,
        action=action,
        reason=reason,
        at=at,
        output=output,
    )


@transaction.atomic
def trial_failure_decision(actor, trial_id, data):
    from .trials import _check_trial_version, _trial_result, require_trial_view, trial_operation

    lock_structure_mutation()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if not actor:
        raise PermissionDenied
    payload = validated(TrialFailureDecision, data)
    decision, reason = payload["decision"], payload["reason"].strip()
    project_id = get_object_or_404(ProjectTrial.objects.only("project_id"), pk=trial_id).project_id
    project = project_for_actor(actor, project_id, lock=True)
    trial = get_object_or_404(
        ProjectTrial.objects.select_for_update(), pk=trial_id, project=project
    )
    trial.project = project
    auth = ProjectReadAuthorization(actor)
    require_trial_view(actor, project, authorization=auth)
    if decision == "WITHDRAW":
        if auth.person_id != project.pm_id or not trial_operation(
            actor, project, "record_trial_failure", authorization=auth
        ):
            raise PermissionDenied
        target, action = "TRIAL", "WITHDRAWN"
    else:
        if not trial_failure_review_allowed(actor, project, authorization=auth):
            raise PermissionDenied
        if decision == "RETURN" and not reason:
            raise HttpError(422, "驳回必须填写原因")
        target, action = (
            ("ENDED", "APPROVED") if decision == "APPROVE" else ("RETROSPECTIVE", "RETURNED")
        )
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    command, created = ProjectFlowCommand.objects.get_or_create(
        project=project,
        actor=actor,
        operation=CONFIRM,
        key=payload["idempotency_key"],
        defaults={"payload_hash": digest},
    )
    if not created:
        if command.payload_hash != digest:
            raise HttpError(409, "请求标识已用于其他试标决定")
        return _trial_result(trial, actor)
    _check_trial_version(trial, payload["version"])
    task = approval.current_business_task(approval_type=CONFIRM, object_id=trial.pk, lock=True)
    if (
        trial.status != "PENDING_PMO_CONFIRM"
        or project.status != "TRIAL_FAILURE_REVIEW"
        or not task
        or task.status != "PENDING"
        or task.round != trial.confirmation_round
        or task.details["snapshot"]["version"] != trial.version
    ):
        raise HttpError(409, "外因审批已变更，请刷新")
    if decision != "WITHDRAW" and actor.pk == task.initiator_id:
        raise PermissionDenied
    at = timezone.now()
    approval.record_business_review(
        approval_type=CONFIRM,
        object_type="project_trial",
        object_id=trial.pk,
        actor_id=actor.pk,
        decision=decision,
        reason=reason,
        version=trial.version,
        round=trial.confirmation_round,
        decided_at=at,
    )
    approval.finish_business_task(
        approval_type=CONFIRM,
        object_id=trial.pk,
        actor_id=actor.pk,
        status=decision,
        at=at,
        round=trial.confirmation_round,
    )
    return _apply(
        actor,
        project,
        trial,
        before=_snapshot(trial),
        target=target,
        action=action,
        reason=reason,
        at=at,
        output=trial.result_revisions.order_by("-revision").first().output_binding,
    )
