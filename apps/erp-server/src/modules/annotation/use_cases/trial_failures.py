"""试标失败登记与内部复盘。调用方先锁项目，再锁试标。"""

from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr import services as hr

from ..models import ProjectTrialResultRevision, ProjectWorkItem
from ..models.notifications import ProjectNotification
from .access import check_url
from .output_binding import effective_output
from .quotation_timing import DEFERRED
from .trial_output import binding_snapshot

EXTERNAL = "EXTERNAL_NO_REVIEW"
INTERNAL = "INTERNAL_NEED_REVIEW"
DIRECT = "DIRECT"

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


def failure_facts(row):
    return {field: getattr(row, field) for field in FACTS}


def validate_failure(payload):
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
    return "ENDED"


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


def prepare_legacy_review(trial, payload):
    """旧复盘只能补填未登记的事实，保留补填前快照供审计。"""
    before = _snapshot(trial)
    filled = []
    for field, label in (("failure_reason", "失败原因"), ("responsibility", "责任方")):
        value = payload.get(field)
        if value is None:
            continue
        value = value.strip()
        current = before[field].strip()
        if current and value != current:
            raise HttpError(422, "补交复盘不能修改已登记的失败原因或责任方")
        if not current and value:
            setattr(trial, field, value)
            filled.append(label)
    if not trial.failure_reason.strip():
        raise HttpError(422, "请填写试标失败原因")
    return before, "补填" + "、".join(filled) if filled else ""


def _apply(actor, project, trial, *, before, target, action, reason, at, output):
    from .trials import _audit_trial, _transition_project, _trial_result

    trial.status = {"ENDED": "FAILED", "RETROSPECTIVE": "RETROSPECTIVE"}[target]
    trial.version += 1
    trial.retrospective_completed_at = at if target == "ENDED" else None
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
    trial.save()
    if project.status != target:
        _transition_project(
            actor,
            project,
            target,
            reason=reason or "试标失败处理",
            action="project.trial_result_recorded",
            ended_at=trial.retrospective_completed_at,
            retire_confirmation=action == "EXTERNAL_CLOSED",
        )
    trial.project = project
    work = ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW", status="OPEN")
    if action == "EXTERNAL_CLOSED":
        work.filter(evidence__trial_id=trial.pk).update(status="RETIRED", completed_at=at)
    else:
        work.update(status="DONE", completed_at=at)
    if target == "RETROSPECTIVE":
        ProjectWorkItem.objects.create(
            project=project,
            kind="TRIAL_REVIEW",
            source_key=f"trial-review:{trial.pk}:{revision.revision}",
            assignee_id=project.pm_id,
            title="补全试标复盘链接",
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
    _audit_trial(
        actor, trial, action=f"trial.failure_{action.lower()}", before=before, reason=reason
    )
    if action == "REGISTERED":
        record_business_operation(
            actor=None,
            action="trial.cost_transferred",
            object_type="project_trial",
            object_id=trial.pk,
            before={"status": "PROJECT"},
            after={
                "status": "COMPANY",
                "project_id": project.pk,
                "pm_id": project.pm_id,
                "started_at": trial.started_at,
                "first_result_at": at,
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
        action, reason = "REGISTERED", "登记试标失败"
        trial.failure_flow = DIRECT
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
