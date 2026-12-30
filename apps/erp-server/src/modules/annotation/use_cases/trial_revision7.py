"""Owner-submitted trial failure evidence, with independent recoverable completion work."""

import hashlib
import json

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..models import Project, ProjectTrial, ProjectTrialResultRevision
from ..models.project_flow import ProjectFlowCommand, ProjectFlowEvent, ProjectWorkItem
from .access import check_url
from .trial_failures import apply_failure, prepare_legacy_review, success_target


def _review_work_title(trial):
    missing = []
    if not trial.responsibility.strip():
        missing.append("责任方")
    if not trial.material_url.strip():
        missing.append("复盘链接")
    return "补全试标" + "和".join(missing) if missing else "试标复盘资料已补齐"


@transaction.atomic
def reconcile_trial_review_titles(*, apply=False):
    """Explicit maintenance only: preview by default, never change workflow state."""
    changes = []
    pointers = (
        ProjectTrial.objects.filter(project__flow_revision=7, result="FAILURE", failure_flow="")
        .order_by("project_id", "pk")
        .values_list("pk", "project_id")
    )
    for trial_id, project_id in pointers:
        projects = Project.objects.select_for_update() if apply else Project.objects
        trials = ProjectTrial.objects.select_for_update() if apply else ProjectTrial.objects
        work_items = (
            ProjectWorkItem.objects.select_for_update() if apply else ProjectWorkItem.objects
        )
        project = projects.get(pk=project_id)
        trial = trials.get(pk=trial_id)
        if project.flow_revision != 7 or trial.result != "FAILURE":
            continue
        item = work_items.filter(
            project=project, kind="TRIAL_REVIEW", source_key=f"trial-review:{trial.pk}"
        ).first()
        title = _review_work_title(trial)
        if item is None or item.title == title:
            continue
        changes.append(
            {"work_item_id": item.pk, "trial_id": trial.pk, "before": item.title, "after": title}
        )
        if apply:
            item.title = title
            item.save(update_fields=["title"])
    return changes


@transaction.atomic
def sync_trial_review_work(trial_id):
    pointer = ProjectTrial.objects.only("project_id").get(pk=trial_id)
    project = Project.objects.select_for_update().get(pk=pointer.project_id)
    trial = ProjectTrial.objects.select_for_update().get(pk=trial_id)
    if project.flow_revision != 7 or trial.result != "FAILURE" or trial.failure_flow:
        return
    if project.status == "CLOSED":
        # A late retry must not recreate a retired trial todo after a manual close.
        ProjectFlowEvent.objects.filter(source_key=f"trial-review:{trial.pk}").update(
            status="COMPLETE", error_code="", processed_at=timezone.now()
        )
        return
    complete = trial.status == "FAILED" and bool(trial.responsibility and trial.material_url)
    item, _ = ProjectWorkItem.objects.get_or_create(
        source_key=f"trial-review:{trial.pk}",
        defaults={
            "project": project,
            "kind": "TRIAL_REVIEW",
            "assignee_id": project.pm_id,
            "title": _review_work_title(trial),
        },
    )
    item.assignee_id = project.pm_id
    item.title = _review_work_title(trial)
    item.status = "DONE" if complete else "OPEN"
    item.completed_at = trial.retrospective_completed_at if complete else None
    item.evidence = {"trial_id": trial.pk, "trial_version": trial.version}
    item.save(update_fields=["assignee", "title", "status", "completed_at", "evidence"])
    ProjectFlowEvent.objects.filter(source_key=f"trial-review:{trial.pk}").update(
        status="COMPLETE", error_code="", attempts=0, processed_at=timezone.now()
    )


def advance_trial_review(trial_id):
    from django.db.models import F

    try:
        sync_trial_review_work(trial_id)
    except Exception:
        ProjectFlowEvent.objects.filter(source_key=f"trial-review:{trial_id}").update(
            status="FAILED", error_code="TRIAL_WORK_UPDATE_FAILED", attempts=F("attempts") + 1
        )


def retry_trial_review_work(actor, trial_id):
    from django.contrib.auth import get_user_model
    from django.core.exceptions import PermissionDenied

    from .trials import _locked_trial_for_actor, _trial_result

    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    with transaction.atomic():
        project, trial = _locked_trial_for_actor(actor, trial_id, "complete_trial_retrospective")
        if project.flow_revision != 7 or trial.result != "FAILURE" or trial.failure_flow:
            raise HttpError(409, "当前试标没有可修复的复盘事项")
    advance_trial_review(trial.pk)
    return _trial_result(trial, actor)


def _enqueue_trial_review(trial_id):
    def deliver():
        from ..tasks import advance_trial_review_task

        try:
            advance_trial_review_task.delay(trial_id)
        except Exception:
            ProjectFlowEvent.objects.filter(
                source_key=f"trial-review:{trial_id}", status__in=["PENDING", "FAILED"]
            ).update(status="FAILED", error_code="TRIAL_WORK_DISPATCH_FAILED")

    transaction.on_commit(deliver, robust=True)


def save_trial_result(actor, project, trial, payload, *, completing=False):
    from .trials import _audit_trial, _check_trial_version, _transition_project, _trial_result

    operation = "TRIAL_REVIEW" if completing else "TRIAL_RESULT"
    content = {key: value for key, value in payload.items() if key != "idempotency_key"}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    key = (payload.get("idempotency_key") or "").strip() or digest
    command = ProjectFlowCommand.objects.filter(
        project=project, actor=actor, operation=operation, key=key
    ).first()
    if command:
        if command.payload_hash != digest:
            raise HttpError(409, "请求标识已用于其他试标内容")
        if trial.result == "SUCCESS":
            from ..services import sync_project_quotation_work

            sync_project_quotation_work(project)
        advance_trial_review(trial.pk)
        trial.project = project
        return _trial_result(trial, actor)
    if (completing and trial.failure_flow) or (not completing and payload["result"] == "FAILURE"):
        result = apply_failure(actor, project, trial, payload, completing=completing)
        ProjectFlowCommand.objects.create(
            project=project, actor=actor, operation=operation, key=key, payload_hash=digest
        )
        return result
    fill_note = ""
    if completing:
        _check_trial_version(trial, payload["version"])
        if (
            trial.status != "RETROSPECTIVE"
            or trial.result != "FAILURE"
            or project.status != "RETROSPECTIVE"
        ):
            raise HttpError(409, "当前试标没有待补全的失败复盘")
        result = trial.result
        before, fill_note = prepare_legacy_review(trial, payload)
        reason = f"补全失败复盘（{fill_note}）" if fill_note else "补全失败复盘"
        previous = trial.result_revisions.order_by("-revision").first()
        output = previous.output_binding if previous else {}
        if payload.get("material_url") is not None:
            trial.material_url = payload["material_url"].strip()
        check_url(trial.material_url)
        # 仅历史登记使用无分组的复盘规则。
        if trial.responsibility.strip() and trial.material_url:
            trial.status = "FAILED"
            trial.retrospective_completed_at = timezone.now()
            target = "ENDED"
        else:
            trial.status = "RETROSPECTIVE"
            trial.retrospective_completed_at = None
            target = "RETROSPECTIVE"
    else:
        from .output_binding import effective_output
        from .trial_output import binding_snapshot
        from .trials import validate_trial_result

        validate_trial_result(project, trial, payload)
        result = payload["result"]
        before = {"status": trial.status, "result": trial.result, "version": trial.version}
        reason = "登记试标结果"
        output = binding_snapshot(effective_output(project))
        trial.status = "SUCCEEDED"
        target = success_target(project)
    trial.result = result
    trial.first_result_at = trial.first_result_at or timezone.now()
    trial.version += 1
    trial.save()
    ProjectTrialResultRevision.objects.create(
        trial=trial,
        revision=trial.result_revisions.count() + 1,
        result=result,
        failure_reason=trial.failure_reason,
        responsibility=trial.responsibility,
        material_url=trial.material_url,
        recorded_by=actor,
        recorded_at=timezone.now(),
        action="REVIEWED" if completing else "",
        reason=reason,
        output_binding=output,
    )
    if project.status != target:
        _transition_project(
            actor,
            project,
            target,
            reason="试标结果及复盘资料更新",
            action="project.trial_result_recorded",
            ended_at=trial.retrospective_completed_at if target == "ENDED" else None,
        )
    if target == "WAITING_START":
        from .project_startup import evaluate_project_startup

        evaluate_project_startup(project.pk)
        project.refresh_from_db()
    trial.project = project
    _audit_trial(
        actor,
        trial,
        action="trial.failure_reviewed" if completing else "trial.result_recorded",
        before=before,
        reason=fill_note,
    )
    ProjectFlowCommand.objects.create(
        project=project, actor=actor, operation=operation, key=key, payload_hash=digest
    )
    if completing:
        from modules.hr import services as hr_services

        hr_services.terminate_project_recruitment_requests(project_id=project.pk, trial_id=trial.pk)
        ProjectFlowEvent.objects.update_or_create(
            source_key=f"trial-review:{trial.pk}",
            defaults={
                "project": project,
                "actor": actor,
                "kind": "TRIAL_REVIEW",
                "payload": {"trial_id": trial.pk},
                "status": "PENDING",
                "attempts": 0,
            },
        )
        # Isolate a work projection failure in its savepoint; preserve the result transaction.
        advance_trial_review(trial.pk)
        _enqueue_trial_review(trial.pk)
    trial.project = project
    return _trial_result(trial, actor)
