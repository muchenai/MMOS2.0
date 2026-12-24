from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    attach_user_names,
    business_has_permission,
    business_permissions_enabled,
    project_has_permission,
)
from modules.organization.services import lock_structure_mutation

from ..models import (
    ProjectStatusHistory,
    ProjectTrial,
    ProjectTrialResultRevision,
    TrialResult,
    TrialStatus,
)
from ..project_status import (
    CURRENT_PROJECT_STATUS_VALUES,
    TERMINAL_PROJECT_STATUSES,
    ProjectStatus,
    can_transition_project_status,
)
from ..schemas import (
    TrialCorrection,
    TrialResultInput,
    TrialRetrospectiveComplete,
    TrialRetrospectiveStart,
)
from .access import (
    check_url,
    manages_projects,
    project_for_actor,
    project_snapshot,
    scoped_rows,
    visible_projects,
)
from .project_read_authorization import ProjectReadAuthorization
from .trial_failures import (
    current_failure_flow,
    failure_facts,
    is_returned,
    trial_failure_review_allowed,
    validate_failure,
)

TRIAL_KEYS = {"trial_read", "trial_pass", "trial_fail", "trial_review"}


def trial_operation(actor, project, operation, *, authorization=None):
    member_key = {
        "record_trial_result": "trial_pass",
        "record_trial_failure": "trial_fail",
        "start_trial_retrospective": "trial_review",
        "complete_trial_retrospective": "trial_review",
    }.get(operation)
    if member_key and not (project.flow_revision == 7 and operation == "start_trial_retrospective"):
        from .member_permissions import member_allows
        from .project_read_authorization import member_permissions_for_project

        delegated = (
            member_key in member_permissions_for_project(authorization, actor, project.pk)
            if authorization
            else member_allows(actor, project, member_key)
        )
        if delegated:
            if operation == "record_trial_failure" and project.flow_revision != 7:
                return trial_operation(
                    actor, project, "complete_trial_retrospective", authorization=authorization
                )
            return True
    if operation == "record_trial_failure":
        # The historical IAM result permission also required review authority for failure.
        return _independent_trial_operation(
            actor, project, "record_trial_result", authorization=authorization
        ) and trial_operation(
            actor, project, "complete_trial_retrospective", authorization=authorization
        )
    return _independent_trial_operation(actor, project, operation, authorization=authorization)


def _independent_trial_operation(actor, project, operation, *, authorization=None):
    if project.flow_revision == 7 and operation in {
        "record_trial_result",
        "complete_trial_retrospective",
        "start_trial_retrospective",
        "correct_trial_result",
    }:
        if operation in {"start_trial_retrospective", "correct_trial_result"}:
            return False
        person_id = (
            authorization.person_id if authorization is not None else active_person_id(actor)
        )
        if not actor.is_active or person_id != project.pm_id or project.pm_id is None:
            return False
    if authorization is not None:
        permitted = authorization.has_permission
        if authorization.granular:
            return all(
                permitted(actor, "annotation." + code, owner_person_id=project.pm_id)
                for code in ("view_project", "view_trial", operation)
            )
        return permitted(actor, "annotation.change_project", owner_person_id=project.pm_id) and (
            operation not in {"start_trial_retrospective", "correct_trial_result"}
            or authorization.manager
        )
    if business_permissions_enabled():
        return all(
            business_has_permission(actor, "annotation." + code, owner_person_id=project.pm_id)
            for code in ("view_project", "view_trial", operation)
        )
    return project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ) and (
        operation not in {"start_trial_retrospective", "correct_trial_result"}
        or manages_projects(actor)
    )


def require_trial_view(actor, project, *, authorization=None):
    authorization = authorization or ProjectReadAuthorization(actor)
    from .project_read_authorization import member_permissions_for_project

    if TRIAL_KEYS.intersection(member_permissions_for_project(authorization, actor, project.pk)):
        return
    if not authorization.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if authorization.granular and not authorization.has_permission(
        actor, "annotation.view_trial", owner_person_id=project.pm_id
    ):
        raise PermissionDenied


def _revision_result(revision):
    return {
        **failure_facts(revision),
        "action": revision.action,
        "responsibility": revision.responsibility,
        "revision": revision.revision,
        "result": revision.result,
        "failure_reason": revision.failure_reason,
        "lessons_learned": revision.lessons_learned,
        "improvement_actions": revision.improvement_actions,
        "material_url": revision.material_url,
        "is_correction": revision.is_correction,
        "reason": revision.reason,
        "recorded_by_id": revision.recorded_by_id,
        "recorded_at": revision.recorded_at,
    }


def _trial_result(trial, actor=None, *, authorization=None):
    from functools import partial

    if actor is not None and authorization is None:
        authorization = ProjectReadAuthorization(actor)
    operation = partial(trial_operation, authorization=authorization)
    permitted = authorization.has_permission if authorization else project_has_permission
    project = trial.project
    from ..models.project_flow import ProjectFlowEvent

    work = (
        ProjectFlowEvent.objects.filter(source_key=f"trial-review:{trial.pk}").first()
        if project.flow_revision == 7
        else None
    )
    can_change = bool(
        actor and permitted(actor, "annotation.change_project", owner_person_id=project.pm_id)
    )
    is_pmo = bool(actor and manages_projects(actor, authorization=authorization) and can_change)
    result = {
        **failure_facts(trial),
        "flow_revision": project.flow_revision,
        "responsibility": trial.responsibility,
        "work_update_status": work.status if work else "COMPLETE",
        "can_retry_work": bool(
            actor
            and work
            and work.status == "FAILED"
            and operation(actor, project, "complete_trial_retrospective")
        ),
        "can_record_failure": False,
        "can_correct_failure": False,
        "trial_id": trial.pk,
        "project_id": trial.project_id,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "project_status": project.status,
        "can_record_result": can_change
        and project.status == ProjectStatus.TRIAL
        and trial.status == TrialStatus.IN_PROGRESS,
        "can_start_retrospective": is_pmo
        and project.status == ProjectStatus.TRIAL_FAILED
        and trial.status == TrialStatus.RETROSPECTIVE,
        "can_complete_retrospective": can_change
        and project.status == ProjectStatus.RETROSPECTIVE
        and trial.status == TrialStatus.RETROSPECTIVE,
        "status": trial.status,
        "result": trial.result,
        "started_at": trial.started_at,
        "first_result_at": trial.first_result_at,
        "retrospective_completed_at": trial.retrospective_completed_at,
        "failure_reason": trial.failure_reason,
        "retrospective_content": trial.retrospective_content,
        "lessons_learned": trial.lessons_learned,
        "improvement_actions": trial.improvement_actions,
        "material_url": trial.material_url,
        "version": trial.version,
        "revisions": attach_user_names(
            [_revision_result(row) for row in trial.result_revisions.order_by("revision")],
            id_field="recorded_by_id",
            name_field="recorded_by_name",
        ),
    }
    if actor:
        result.update(
            can_record_result=trial.status == TrialStatus.IN_PROGRESS
            and project.status == ProjectStatus.TRIAL
            and operation(actor, project, "record_trial_result"),
            can_start_retrospective=trial.status == TrialStatus.RETROSPECTIVE
            and project.status == ProjectStatus.TRIAL_FAILED
            and operation(actor, project, "start_trial_retrospective"),
            can_complete_retrospective=trial.status == TrialStatus.RETROSPECTIVE
            and not is_returned(trial)
            and project.status == ProjectStatus.RETROSPECTIVE
            and operation(actor, project, "complete_trial_retrospective"),
            can_correct_result=trial.status in {TrialStatus.SUCCEEDED, TrialStatus.RETROSPECTIVE}
            and operation(actor, project, "correct_trial_result"),
        )
        can_review = operation(actor, project, "complete_trial_retrospective")
        result["can_record_failure"] = (
            trial.status == TrialStatus.IN_PROGRESS
            and project.status == ProjectStatus.TRIAL
            and operation(actor, project, "record_trial_failure")
        )
        owner = authorization.person_id == project.pm_id and project.pm_id is not None
        if trial.status == TrialStatus.PENDING_PMO_CONFIRM:
            result["can_withdraw_failure"] = owner and operation(
                actor, project, "record_trial_failure"
            )
            result["can_confirm_failure"] = (
                trial_failure_review_allowed(actor, project, authorization=authorization)
                and result["revisions"][-1]["recorded_by_id"] != actor.pk
            )
        result["can_resubmit_failure"] = (
            is_returned(trial) and owner and operation(actor, project, "record_trial_failure")
        )
        result["can_record_failure_review"] = (
            result["can_record_failure"] or result["can_resubmit_failure"]
        ) and can_review
        result["can_correct_failure"] = (
            result["can_correct_result"] and trial.result != TrialResult.FAILURE and can_review
        )
        result["can_request_recruitment"] = False
        for action in ("recommendation", "secondment"):
            result["can_request_" + action] = (
                project.status == ProjectStatus.TRIAL
                and trial.status == TrialStatus.IN_PROGRESS
                and operation(actor, project, "request_trial_" + action)
            )
    from .trial_output import trial_binding_capabilities

    result.update(trial_binding_capabilities(actor, trial, authorization=authorization))
    return result


def visible_trials(actor, authorization):
    rows = ProjectTrial.objects.filter(
        project__in=visible_projects(actor, authorization=authorization, include_members=True)
    )
    independent = scoped_rows(
        actor, rows, "annotation.view_project", "project__pm_id", authorization=authorization
    )
    if authorization.granular:
        independent = scoped_rows(
            actor,
            independent,
            "annotation.view_trial",
            "project__pm_id",
            authorization=authorization,
        )
    member_ids = [
        pk
        for pk, keys in authorization.member_permissions(actor).items()
        if TRIAL_KEYS.intersection(keys)
    ]
    return independent | rows.filter(project_id__in=member_ids)


def trial_task_scope(actor, *, authorization):
    """Use the same current project and trial grants as the trial list, including member grants."""
    auth = ProjectReadAuthorization(actor, snapshot=authorization)
    return visible_trials(actor, auth).values("pk")


def trial_readable_project_ids(actor, project_ids):
    """Project-level trial read check for audit redaction, even without a ProjectTrial row."""
    from ..models import Project

    if not project_ids:
        return set()
    auth = ProjectReadAuthorization(actor)
    if not auth.granular:
        return set(project_ids)
    member_ids = {
        pk for pk, keys in auth.member_permissions(actor).items() if TRIAL_KEYS.intersection(keys)
    }
    return {
        pk
        for pk, pm_id in Project.objects.filter(pk__in=project_ids).values_list("pk", "pm_id")
        if pk in member_ids
        or auth.has_permission(actor, "annotation.view_trial", owner_person_id=pm_id)
    }


def trials(
    actor,
    *,
    offset=0,
    limit=50,
    status=None,
    search="",
    customer_id=None,
    pm_id=None,
    project_status=None,
    started_from=None,
    started_to=None,
    updated_from=None,
    updated_to=None,
):
    if project_status is not None and project_status not in CURRENT_PROJECT_STATUS_VALUES:
        raise HttpError(422, "项目状态筛选不合法")
    from .output_binding import validated_output_configurations
    from .trial_output import trial_binding_capabilities

    authorization = ProjectReadAuthorization(actor)
    rows = (
        visible_trials(actor, authorization)
        .select_related("project")
        .prefetch_related("project__role_assignments")
        .order_by("-id")
    )
    if status is not None:
        if status not in TrialStatus.values:
            raise HttpError(422, "试标状态不合法")
        rows = rows.filter(status=status)
    if search.strip():
        rows = rows.filter(
            Q(project__project_code__icontains=search.strip())
            | Q(project__project_name__icontains=search.strip())
        )
    if customer_id is not None:
        rows = rows.filter(project__customer_id=customer_id)
    if pm_id is not None:
        rows = rows.filter(project__pm_id=pm_id)
    if project_status is not None:
        rows = rows.filter(project__status=project_status)
    for field, start, end in (
        ("started_at", started_from, started_to),
        ("updated_at", updated_from, updated_to),
    ):
        if start and end and start > end:
            raise HttpError(422, "开始日期不能晚于结束日期")
        if start:
            rows = rows.filter(**{field + "__date__gte": start})
        if end:
            rows = rows.filter(**{field + "__date__lte": end})
    page = list(rows[offset : offset + limit])
    bound = set(
        validated_output_configurations()
        .filter(project_id__in=[row.project_id for row in page])
        .values_list("project_id", flat=True)
    )
    for row in page:
        row.project._output_bound = row.project_id in bound
    return {
        "count": rows.count(),
        "items": [
            {
                **trial_binding_capabilities(actor, row, authorization=authorization),
                **failure_facts(row),
                "trial_id": row.pk,
                "project_id": row.project_id,
                "project_code": row.project.project_code,
                "project_name": row.project.project_name,
                "status": row.status,
                "project_status": row.project.status,
                "result": row.result,
                "started_at": row.started_at,
                "updated_at": row.updated_at,
                "version": row.version,
                "can_record_result": bool(
                    row.project.status == ProjectStatus.TRIAL
                    and row.status == TrialStatus.IN_PROGRESS
                    and trial_operation(
                        actor, row.project, "record_trial_result", authorization=authorization
                    )
                ),
                "can_complete_retrospective": bool(
                    row.project.status == ProjectStatus.RETROSPECTIVE
                    and row.status == TrialStatus.RETROSPECTIVE
                    and not is_returned(row)
                    and trial_operation(
                        actor,
                        row.project,
                        "complete_trial_retrospective",
                        authorization=authorization,
                    )
                ),
                "can_record_failure": bool(
                    row.project.status == ProjectStatus.TRIAL
                    and row.status == TrialStatus.IN_PROGRESS
                    and trial_operation(
                        actor, row.project, "record_trial_failure", authorization=authorization
                    )
                ),
                "can_record_failure_review": bool(
                    row.project.status == ProjectStatus.TRIAL
                    and row.status == TrialStatus.IN_PROGRESS
                    and trial_operation(
                        actor, row.project, "record_trial_failure", authorization=authorization
                    )
                    and trial_operation(
                        actor,
                        row.project,
                        "complete_trial_retrospective",
                        authorization=authorization,
                    )
                ),
                "failure_reason": row.failure_reason,
                "flow_revision": row.project.flow_revision,
                "responsibility": row.responsibility,
                "retrospective_content": row.retrospective_content,
                "material_url": row.material_url,
            }
            for row in page
        ],
    }


def trial_detail(actor, project_id):
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(
        actor, project_id, authorization=authorization, include_members=True
    )
    require_trial_view(actor, project, authorization=authorization)
    trial = get_object_or_404(ProjectTrial, project=project)
    return _trial_result(trial, actor, authorization=authorization)


def _locked_trial_for_actor(actor, trial_id, operation):
    pointer = get_object_or_404(
        ProjectTrial.objects.only("id", "project_id"), pk=trial_id, project__isnull=False
    )
    project = project_for_actor(actor, pointer.project_id, lock=True, include_members=True)
    if not trial_operation(actor, project, operation):
        raise PermissionDenied
    trial = get_object_or_404(
        ProjectTrial.objects.select_for_update(), pk=pointer.pk, project=project
    )
    # 审计和最终响应均使用同一加锁实例，避免第二次流转后读到缓存的复盘中状态。
    trial.project = project
    return project, trial


def authorize_result_material(actor, project, payload):
    if (
        project.flow_revision == 7
        and payload["result"] == TrialResult.FAILURE
        and any(
            (payload.get(field) or "").strip()
            for field in (
                "responsibility",
                "material_url",
                "retrospective_content",
                "lessons_learned",
                "improvement_actions",
            )
        )
        and not trial_operation(actor, project, "complete_trial_retrospective")
    ):
        raise PermissionDenied


def _check_trial_version(trial, version):
    if trial.version != version:
        raise HttpError(409, "试标记录已更新，请刷新后重试")


def _failure_material(payload):
    if not payload["failure_reason"].strip():
        raise HttpError(422, "请填写试标失败原因")
    fields = ("failure_reason", "lessons_learned", "improvement_actions")
    check_url(payload["material_url"])
    return {field: payload[field].strip() for field in fields} | {
        "material_url": payload["material_url"].strip()
    }


def _result_material(payload):
    if payload["result"] == TrialResult.FAILURE:
        return _failure_material(payload)
    return {
        "failure_reason": "",
        "lessons_learned": "",
        "improvement_actions": "",
        "material_url": "",
    }


def _transition_project(actor, project, to_status, *, reason, action, ended_at=None):
    if to_status in {ProjectStatus.RETROSPECTIVE, ProjectStatus.ENDED}:
        from ..models.settlement import SettlementInvoice, SettlementReceipt

        if (
            SettlementInvoice.objects.filter(project=project, status="ISSUED").exists()
            or SettlementReceipt.objects.filter(project=project, status="POSTED").exists()
        ):
            raise HttpError(409, "存在有效开票或到账记录，请先完成财务冲销后再退回复盘或结束项目")
    if not can_transition_project_status(project.status, to_status):
        raise HttpError(409, "当前项目状态不允许此试标操作")
    before = project_snapshot(project)
    from_status = project.status
    project.status = to_status
    if ended_at is not None:
        end_date = timezone.localdate(ended_at)
        project.ended_on = end_date
        if project.started_on and project.started_on > end_date:
            project.started_on = end_date
    project.version += 1
    project.save(update_fields=["status", "started_on", "ended_on", "version", "updated_at"])
    from ..services import sync_project_quotation_work, sync_project_signing_work

    sync_project_signing_work(project)
    sync_project_quotation_work(project)
    ProjectStatusHistory.objects.create(
        project=project,
        from_status=from_status,
        to_status=to_status,
        changed_by_id=actor.pk,
        reason=reason,
    )
    if to_status in TERMINAL_PROJECT_STATUSES:
        from ..services import end_project_members

        end_project_members(
            actor=actor,
            project_id=project.pk,
            effective_at=ended_at or timezone.now(),
            source=f"project_status:{from_status}->{to_status}",
        )
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
        reason=reason,
    )
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)


def _save_revision(actor, trial, *, occurred_at, material, reason, is_correction):
    return ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=trial.result_revisions.count() + 1,
        result=trial.result,
        **material,
        is_correction=is_correction,
        reason=reason,
        recorded_by=actor,
        recorded_at=occurred_at,
    )


def _audit_trial(actor, trial, *, action, before, reason=""):
    after = {
        **failure_facts(trial),
        "project_id": trial.project_id,
        "pm_id": trial.project.pm_id,
        "round": trial.confirmation_round,
        "status": trial.status,
        "result": trial.result,
        "first_result_at": trial.first_result_at,
        "retrospective_completed_at": trial.retrospective_completed_at,
        "failure_reason": trial.failure_reason,
        "responsibility": trial.responsibility,
        "retrospective_content": trial.retrospective_content,
        "lessons_learned": trial.lessons_learned,
        "improvement_actions": trial.improvement_actions,
        "material_url": trial.material_url,
        "version": trial.version,
    }
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project_trial",
        object_id=trial.pk,
        before=before,
        after=after,
        reason=reason,
    )


def validate_trial_result(project, trial, payload):
    """Pure result rules and effective evidence, shared by all result callers."""
    _check_trial_version(trial, payload["version"])
    returned = is_returned(trial) and payload["result"] == "FAILURE"
    if not returned and (trial.status != TrialStatus.IN_PROGRESS or trial.result):
        raise HttpError(409, "试标结果已经登记")
    if project.status != (ProjectStatus.RETROSPECTIVE if returned else ProjectStatus.TRIAL):
        raise HttpError(409, "项目不在试标中")
    if project.flow_revision == 7:
        from .output_binding import effective_output

        if not effective_output(project):
            raise HttpError(409, "请先保存并校验试标产出来源")
        if payload["result"] == TrialResult.FAILURE:
            if current_failure_flow():
                return validate_failure(trial, payload)
            reason = payload.get("failure_reason", trial.failure_reason)
            if not reason or not reason.strip():
                raise HttpError(422, "请填写试标失败原因")
            check_url(payload.get("material_url", trial.material_url))
    else:
        if (
            payload["result"] == TrialResult.FAILURE
            and not payload["retrospective_content"].strip()
        ):
            raise HttpError(422, "试标失败必须填写失败原因和失败复盘内容")
        _result_material(payload)


@transaction.atomic
def record_trial_result(actor, trial_id, data):
    lock_structure_mutation()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    payload = validated(TrialResultInput, data)
    operation = (
        "record_trial_failure"
        if payload["result"] == TrialResult.FAILURE
        else "record_trial_result"
    )
    project, trial = _locked_trial_for_actor(actor, trial_id, operation)
    authorize_result_material(actor, project, payload)
    if project.flow_revision == 7:
        from .trial_revision7 import save_trial_result

        return save_trial_result(actor, project, trial, payload)
    validate_trial_result(project, trial, payload)
    material = _result_material(payload)
    occurred_at = timezone.now()
    before = {"status": trial.status, "result": trial.result, "version": trial.version}
    trial.result = payload["result"]
    trial.status = (
        TrialStatus.SUCCEEDED
        if payload["result"] == TrialResult.SUCCESS
        else TrialStatus.RETROSPECTIVE
    )
    trial.first_result_at = occurred_at
    for field, value in material.items():
        setattr(trial, field, value)
    trial.retrospective_content = (
        payload["retrospective_content"] if payload["result"] == TrialResult.FAILURE else ""
    )
    trial.version += 1
    trial.save()
    _save_revision(
        actor,
        trial,
        occurred_at=occurred_at,
        material=material,
        reason="",
        is_correction=False,
    )
    target = (
        ProjectStatus.WAITING_QUOTE
        if payload["result"] == TrialResult.SUCCESS
        else ProjectStatus.RETROSPECTIVE
    )
    _transition_project(
        actor,
        project,
        target,
        reason="登记试标结果",
        action="project.trial_result_recorded",
    )
    _audit_trial(actor, trial, action="trial.result_recorded", before=before)
    if payload["result"] == TrialResult.FAILURE:
        _finish_failed_trial(actor, project, trial, payload, completed_at=occurred_at)
    return _trial_result(trial, actor)


@transaction.atomic
def start_trial_retrospective(actor, trial_id, data):
    lock_structure_mutation()
    payload = validated(TrialRetrospectiveStart, data)
    project, trial = _locked_trial_for_actor(actor, trial_id, "start_trial_retrospective")
    _check_trial_version(trial, payload["version"])
    if project.status != ProjectStatus.TRIAL_FAILED or (
        trial.status != TrialStatus.RETROSPECTIVE or trial.result != TrialResult.FAILURE
    ):
        raise HttpError(409, "只有试标失败项目可以进入复盘")
    before = {"status": trial.status, "result": trial.result, "version": trial.version}
    trial.version += 1
    trial.save(update_fields=["version", "updated_at"])
    _transition_project(
        actor,
        project,
        ProjectStatus.RETROSPECTIVE,
        reason="PMO开始失败复盘",
        action="project.trial_retrospective_started",
    )
    _audit_trial(actor, trial, action="trial.retrospective_started", before=before)
    return _trial_result(trial, actor)


@transaction.atomic
def complete_trial_retrospective(actor, trial_id, data):
    lock_structure_mutation()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    payload = validated(TrialRetrospectiveComplete, data)
    project, trial = _locked_trial_for_actor(actor, trial_id, "complete_trial_retrospective")
    if project.flow_revision == 7:
        from .trial_revision7 import save_trial_result

        return save_trial_result(actor, project, trial, payload, completing=True)
    if (
        not (payload.get("failure_reason") or "").strip()
        or not (payload.get("retrospective_content") or "").strip()
    ):
        raise HttpError(422, "试标失败必须填写失败原因和失败复盘内容")
    payload["material_url"] = payload.get("material_url") or ""
    _check_trial_version(trial, payload["version"])
    if trial.status != TrialStatus.RETROSPECTIVE or trial.result != TrialResult.FAILURE:
        raise HttpError(409, "当前试标没有待确认的失败复盘")
    if project.status != ProjectStatus.RETROSPECTIVE:
        raise HttpError(409, "项目尚未进入复盘")
    check_url(payload["material_url"])
    _finish_failed_trial(actor, project, trial, payload)
    return _trial_result(trial, actor)


def _finish_failed_trial(actor, project, trial, payload, *, completed_at=None):
    """Finish a validated review while the caller holds both rows in one transaction."""
    before = {"status": trial.status, "result": trial.result, "version": trial.version}
    trial.status = TrialStatus.FAILED
    completed_at = completed_at or timezone.now()
    trial.retrospective_completed_at = completed_at
    trial.failure_reason = payload["failure_reason"]
    trial.retrospective_content = payload["retrospective_content"]
    trial.material_url = payload["material_url"].strip()
    trial.version += 1
    trial.save(
        update_fields=[
            "status",
            "retrospective_completed_at",
            "failure_reason",
            "retrospective_content",
            "material_url",
            "version",
            "updated_at",
        ]
    )
    _transition_project(
        actor,
        project,
        ProjectStatus.ENDED,
        reason="提交失败复盘",
        action="project.trial_retrospective_completed",
        ended_at=completed_at,
    )
    _audit_trial(actor, trial, action="trial.retrospective_completed", before=before)
    from modules.hr import services as hr_services

    hr_services.terminate_project_recruitment_requests(project_id=project.pk, trial_id=trial.pk)


@transaction.atomic
def correct_trial_result(actor, trial_id, data):
    lock_structure_mutation()
    if not business_permissions_enabled() and not manages_projects(actor):
        raise PermissionDenied
    payload = validated(TrialCorrection, data)
    project, trial = _locked_trial_for_actor(actor, trial_id, "correct_trial_result")
    if payload["result"] == TrialResult.FAILURE and not payload["retrospective_content"].strip():
        raise HttpError(422, "试标失败必须填写失败原因和失败复盘内容")
    if payload["result"] == TrialResult.FAILURE and not trial_operation(
        actor, project, "complete_trial_retrospective"
    ):
        raise PermissionDenied
    _check_trial_version(trial, payload["version"])
    if trial.status not in {TrialStatus.SUCCEEDED, TrialStatus.RETROSPECTIVE}:
        raise HttpError(409, "当前试标结果不可更正")
    if trial.result == payload["result"]:
        raise HttpError(422, "更正结果必须与当前结果不同")
    from ..models import ProjectQuote

    if ProjectQuote.objects.filter(project=project).exists():
        raise HttpError(409, "存在报价事实，不能更正试标来源")
    material = _result_material(payload)
    occurred_at = timezone.now()
    before = {"status": trial.status, "result": trial.result, "version": trial.version}
    trial.result = payload["result"]
    trial.status = (
        TrialStatus.SUCCEEDED
        if payload["result"] == TrialResult.SUCCESS
        else TrialStatus.RETROSPECTIVE
    )
    for field, value in material.items():
        setattr(trial, field, value)
    trial.retrospective_content = (
        payload["retrospective_content"] if payload["result"] == TrialResult.FAILURE else ""
    )
    trial.version += 1
    trial.save()
    _save_revision(
        actor,
        trial,
        occurred_at=occurred_at,
        material=material,
        reason=payload["reason"],
        is_correction=True,
    )
    target = (
        ProjectStatus.WAITING_QUOTE
        if payload["result"] == TrialResult.SUCCESS
        else ProjectStatus.RETROSPECTIVE
    )
    _transition_project(
        actor,
        project,
        target,
        reason=payload["reason"],
        action="project.trial_result_corrected",
    )
    _audit_trial(
        actor,
        trial,
        action="trial.result_corrected",
        before=before,
        reason=payload["reason"],
    )
    if payload["result"] == TrialResult.FAILURE:
        _finish_failed_trial(actor, project, trial, payload, completed_at=occurred_at)
    return _trial_result(trial, actor)
