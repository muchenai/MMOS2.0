"""Upgrade-only closure of external trial failures, before annotation 0178."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.approval import services as approval
from modules.organization.services import lock_structure_mutation

from ..models import Project, ProjectTrial, ProjectWorkItem
from .trial_failures import EXTERNAL, _apply, _snapshot
from .trials import check_trial_finance

WAITING = "TRIAL_FAILURE_REVIEW"
PENDING = "PENDING_PMO_CONFIRM"


def _candidate(project, trial):
    waiting = (project.status, trial.status) == (WAITING, PENDING)
    returned = project.status == trial.status == "RETROSPECTIVE"
    if (
        not (waiting or returned)
        or project.flow_revision != 7
        or trial.failure_category != EXTERNAL
        or trial.failure_flow != "FULL"
        or trial.result != "FAILURE"
        or not trial.first_result_at
        or not trial.failure_revision
        or not trial.confirmation_round
    ):
        raise HttpError(409, "项目状态与外因失败记录不一致")
    current = trial.result_revisions.order_by("-revision").first()
    if (
        not current
        or current.failure_revision != trial.failure_revision
        or current.confirmation_round != trial.confirmation_round
        or current.failure_category != EXTERNAL
        or current.action not in ({"REGISTERED", "RESUBMITTED"} if waiting else {"RETURNED"})
        or not trial.result_revisions.filter(
            revision=trial.failure_revision, action="REGISTERED", result="FAILURE"
        ).exists()
    ):
        raise HttpError(409, "未找到匹配的首次登记或当前失败修订")
    work = ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW", status="OPEN")
    if (
        waiting
        and work.exists()
        or returned
        and (
            work.count() != 1
            or not work.filter(
                evidence__trial_id=trial.pk, evidence__trial_version=trial.version
            ).exists()
        )
    ):
        raise HttpError(409, "补证待办与当前试标不一致")
    check_trial_finance(project)
    return current


@transaction.atomic
def _process(actor, project_id, *, apply):
    projects, trials = Project.objects, ProjectTrial.objects
    if apply:
        lock_structure_mutation()
        projects = projects.select_for_update()
        trials = trials.select_for_update()
    project = projects.get(pk=project_id)
    trial = trials.filter(project=project).first()
    if not trial:
        raise HttpError(409, "项目缺少试标记录")
    trial.project = project
    current = _candidate(project, trial)
    item = {"project_id": project_id, "trial_id": trial.pk, "status": trial.status}
    at = timezone.now()
    returned = trial.status == "RETROSPECTIVE"
    approval.retire_trial_failure_confirmation(
        trial_id=trial.pk,
        project_id=project.pk,
        round_number=trial.confirmation_round,
        # The return itself advanced the trial one version after the task was created.
        version=trial.version - 1 if returned else trial.version,
        returned=returned,
        actor_id=actor.pk,
        at=at,
        apply=apply,
    )
    if apply:
        _apply(
            actor,
            project,
            trial,
            before=_snapshot(trial),
            target="ENDED",
            action="EXTERNAL_CLOSED",
            reason="取消外因确认环节，按已登记的外因失败结束试标",
            at=at,
            output=current.output_binding,
        )
    return item


def close_external_trial_failures(*, actor, apply=False):
    if not actor.is_active or actor.is_integration_principal or not actor.is_superuser:
        raise PermissionDenied("需要有效的系统管理员账号")
    candidates = ProjectTrial.objects.filter(
        Q(status=PENDING)
        | Q(status="RETROSPECTIVE", failure_category=EXTERNAL)
        | Q(pk__in=approval.pending_trial_failure_ids())
    )
    project_ids = (
        Project.objects.filter(Q(status=WAITING) | Q(pk__in=candidates.values("project_id")))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    processed, issues = [], []
    for project_id in project_ids:
        try:
            processed.append(_process(actor, project_id, apply=apply))
        except (HttpError, approval.TrialConfirmationConflict) as exc:
            issues.append({"project_id": project_id, "reason": str(exc)})
    for trial_id in candidates.filter(project_id=None).values_list("pk", flat=True):
        issues.append({"trial_id": trial_id, "reason": "试标缺少项目"})
    for trial_id in approval.pending_trial_failure_ids().exclude(
        object_id__in=ProjectTrial.objects.values("pk")
    ):
        issues.append({"trial_id": trial_id, "reason": "审批缺少试标记录"})
    return {"closed" if apply else "pending": processed, "issues": issues}
