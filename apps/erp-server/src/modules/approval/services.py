from django.db import transaction

from modules.approval.models import ApprovalAction, ApprovalInstance, ApprovalTask
from modules.approval.types import NormalizedApproval

from .cli import cli_operations as cli_operations
from .cli import cli_read as cli_read
from .use_cases.business_tasks import (
    TrialConfirmationConflict,
    current_business_task,
    finish_business_task,
    open_business_task,
    pending_trial_failure_ids,
    reassign_business_task,
    record_business_review,
    retire_trial_failure_confirmation,
)

__all__ = [
    "TrialConfirmationConflict",
    "retire_trial_failure_confirmation",
    "pending_trial_failure_ids",
    "current_business_task",
    "finish_business_task",
    "open_business_task",
    "reassign_business_task",
    "record_business_review",
    "record_approval_instance",
    "record_project_review",
    "open_project_task",
    "current_project_task",
    "current_project_tasks",
    "finish_project_task",
    "pending_inbox",
    "todos",
    "todo_count",
    "todo_count_summary",
    "todo_detail",
    "review_todo",
]


@transaction.atomic
def record_approval_instance(approval: NormalizedApproval) -> ApprovalInstance:
    instance, _ = ApprovalInstance.objects.update_or_create(
        details__instance_code=approval.instance_code,
        defaults={
            "status": approval.status,
            "approval_type": approval.approval_type,
            "details": {
                **approval.payload,
                "instance_code": approval.instance_code,
                "approval_type": approval.approval_type,
                "employee_no": approval.employee_no,
                "tenant_key": approval.tenant_key,
            },
        },
    )
    return instance


@transaction.atomic
def record_project_review(
    *,
    application_id: int,
    actor_id: int,
    decision: str,
    reason: str,
    version: int,
    round: int,
    decided_at,
) -> ApprovalInstance:
    """Record one fixed single-node project review and its immutable action."""
    instance = (
        ApprovalInstance.objects.select_for_update()
        .filter(
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
        )
        .first()
    )
    details = {
        "approval_type": "PROJECT_INITIATION",
        "application_id": application_id,
        "decision": decision,
        "reviewer_id": actor_id,
        "reason": reason,
        "version": version,
        "round": round,
    }
    if instance is None:
        instance = ApprovalInstance.objects.create(
            status=decision,
            details=details,
            approval_type="PROJECT_INITIATION",
            object_type="project_initiation_request",
            object_id=application_id,
            current_round=round,
            decided_at=decided_at,
        )
    else:
        instance.status = decision
        instance.details = details
        instance.current_round = round
        instance.decided_at = decided_at
        instance.save(
            update_fields=["status", "details", "current_round", "decided_at", "updated_at"]
        )
    ApprovalAction.objects.create(
        status=decision,
        details=details,
        instance=instance,
        actor_id=actor_id,
        decision=decision,
        reason=reason,
        round=round,
        application_version=version,
        decided_at=decided_at,
    )
    return instance


@transaction.atomic
def open_project_task(*, application_id, initiator_id, round, snapshot, quotation_decision=None):
    from modules.organization.services import lock_structure_mutation

    lock_structure_mutation()
    instance, _ = ApprovalInstance.objects.update_or_create(
        approval_type="PROJECT_INITIATION",
        object_type="project_initiation_request",
        object_id=application_id,
        defaults={"status": "PENDING", "current_round": round, "decided_at": None},
    )
    from django.db.models import Q
    from django.utils import timezone

    from modules.hr.models import EmploymentAssignment, Person
    from modules.iam.models import User
    from modules.iam.services import active_person_id

    user = User.objects.get(pk=initiator_id)
    person = Person.objects.filter(pk=active_person_id(user)).first()
    today = timezone.localdate()
    assignment = (
        EmploymentAssignment.objects.filter(
            person=person, status="ACTIVE", is_primary=True, effective_from__lte=today
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=today))
        .select_related("organization")
        .first()
        if person
        else None
    )
    snapshot = {
        **snapshot,
        "initiator_name": person.name if person else user.get_username(),
        "initiator_department": assignment.organization.organization_name if assignment else "",
    }
    task = ApprovalTask.objects.create(
        instance=instance,
        initiator_id=initiator_id,
        round=round,
        status="PENDING",
        details={"snapshot": snapshot},
    )
    from modules.annotation.models import ProjectInitiationRequest

    if quotation_decision is not None:
        return freeze_quotation_routing(task, quotation_decision)
    from .use_cases.progress import freeze

    return freeze(
        freeze_project_routing(task, ProjectInitiationRequest.objects.get(pk=application_id))
    )


def current_project_task(application_id):
    return (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_INITIATION", instance__object_id=application_id
        )
        .order_by("-round")
        .first()
    )


def project_permission_diagnosis(evaluator, subject, *, application_id, owner_person_id):
    from .use_cases.permission_diagnosis import project_permission_diagnosis as execute

    return execute(
        evaluator, subject, application_id=application_id, owner_person_id=owner_person_id
    )


def quotation_permission_diagnosis_versions(evaluator, *, policy_version_ids):
    from .use_cases.permission_diagnosis import quotation_permission_diagnosis_versions as execute

    return execute(evaluator, policy_version_ids=policy_version_ids)


def current_project_tasks(application_ids):
    """Latest fixed project task for each application in one read query."""
    ids = set(application_ids)
    if not ids:
        return {}
    tasks = (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_INITIATION", instance__object_id__in=ids
        )
        .select_related("instance", "quotation_policy_version__policy")
        .order_by("instance__object_id", "-round")
        .distinct("instance__object_id")
    )
    return {task.instance.object_id: task for task in tasks}


@transaction.atomic
def finish_project_task(*, application_id, actor_id, status, at):
    task = (
        ApprovalTask.objects.select_for_update()
        .filter(
            instance__approval_type="PROJECT_INITIATION",
            instance__object_id=application_id,
            status="PENDING",
        )
        .first()
    )
    if task:
        from modules.approval.use_cases.progress import finish

        finish(task, actor_id, status, at)
        ApprovalInstance.objects.filter(pk=task.instance_id).update(status=status, decided_at=at)
    return task


from .use_cases.business_tasks import business_task_ids  # noqa: E402
from .use_cases.todos import (  # noqa: E402
    pending_inbox,
    project_manager_todos,
    review_todo,
    todo_count,
    todo_count_summary,
    todo_detail,
    todos,
)

__all__ += ["project_manager_todos"]

__all__ += ["business_task_ids"]

from .use_cases.routing import (  # noqa: E402
    assigned_project_application_ids,
    configured_project_routing_types,
    freeze_project_routing,
    preview_project_reassignment,
    preview_project_routing,
    project_review_replay_allowed,
    project_routing_detail,
    project_routing_list,
    project_routing_options,
    project_task_candidate,
    project_task_review_allowed,
    reassignable_project_tasks,
    routing_for_submission,
    save_project_reassignment,
    save_project_routing,
    task_assignment_metadata,
)

__all__ += [
    "preview_project_routing",
    "save_project_routing",
    "project_routing_detail",
    "project_routing_list",
    "routing_for_submission",
    "project_task_candidate",
    "task_assignment_metadata",
    "project_routing_options",
    "preview_project_reassignment",
    "save_project_reassignment",
]

__all__ += ["reassignable_project_tasks"]

__all__ += ["project_task_review_allowed"]

__all__ += ["configured_project_routing_types", "assigned_project_application_ids"]

__all__ += ["project_review_replay_allowed"]

from .use_cases.quotation_policies import (  # noqa: E402
    preview_quotation_policy,
    quotation_policy_detail,
    quotation_policy_list,
    save_quotation_policy,
)
from .use_cases.quotation_routing import (  # noqa: E402
    freeze_quotation_routing,
    preview_quotation_reassignment,
    quotation_policy_capability,
    quotation_policy_decision,
    quotation_policy_projection,
    quotation_review_projection,
    quotation_task_access_projection,
    quotation_task_assignment_metadata,
    quotation_task_review_allowed,
    save_quotation_reassignment,
)

__all__ += [
    "quotation_policy_list",
    "quotation_policy_detail",
    "preview_quotation_policy",
    "save_quotation_policy",
    "quotation_policy_decision",
    "quotation_policy_projection",
    "quotation_policy_capability",
    "quotation_task_access_projection",
    "quotation_review_projection",
    "freeze_quotation_routing",
    "quotation_task_review_allowed",
    "quotation_task_assignment_metadata",
    "preview_quotation_reassignment",
    "save_quotation_reassignment",
]

from .cli_sensitive import (  # noqa: E402
    authorize_plan as cli_sensitive_authorize_plan,
)
from .cli_sensitive import (  # noqa: E402
    execute as cli_sensitive_execute,
)
from .cli_sensitive import (  # noqa: E402
    prepare as cli_sensitive_prepare,
)
from .cli_sensitive import (  # noqa: E402
    preview as cli_sensitive_preview,
)
from .cli_sensitive import (  # noqa: E402
    result as cli_sensitive_result,
)

__all__ += [
    "cli_sensitive_authorize_plan",
    "cli_sensitive_preview",
    "cli_sensitive_prepare",
    "cli_sensitive_execute",
    "cli_sensitive_result",
]


def approval_progress(actor, *, kind, object_id):
    from .use_cases.todos import approval_progress as query

    return query(actor, kind=kind, object_id=object_id)


def reconcile_approval_progress(*, apply=False):
    from .use_cases.progress import reconcile_approval_progress as execute

    return execute(apply=apply)
