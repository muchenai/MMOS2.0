"""Revision7 maintenance facts survive delivery failures and never replace approval facts."""

import hashlib
import json
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, F, Value, When
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
)

from ..delivery_schemas import DeliveryAction
from ..models import (
    Project,
    ProjectFlowCommand,
    ProjectFlowEvent,
    ProjectNotification,
    ProjectWorkItem,
)
from .access import check_version, manages_projects, project_for_actor, project_operation
from .settlement_access import operation_allowed

BJ = ZoneInfo("Asia/Shanghai")
PERMISSIONS = {
    "PAUSE": "annotation.pause_project_execution",
    "RESUME": "annotation.resume_project_execution",
    "CONFIRM_OPERATING": "annotation.edit_project_basics",
}
TARGETS = {
    "PAUSE": "PAUSED",
    "RESUME": "OPERATING",
    "CONFIRM_OPERATING": "OPERATING",
}


def maintenance_allowed(actor, project, action, *, authorization=None):
    if not actor.is_active or project.is_legacy or action not in PERMISSIONS:
        return False
    if action == "CONFIRM_OPERATING" and project.flow_revision < 7:
        return False
    person_id = authorization.person_id if authorization else active_person_id(actor)
    own = project.pm_id is not None and person_id == project.pm_id
    granular = authorization.granular if authorization else business_permissions_enabled()
    if action == "RESUME" and not own:
        return False
    if action == "CONFIRM_OPERATING":
        if not own:
            return False
        code = PERMISSIONS[action] if granular else "annotation.change_project"
        permitted = authorization.has_permission if authorization else project_has_permission
        return permitted(actor, code, owner_person_id=project.pm_id)
    if not own:
        # PMO scope is a real scoped management capability, never a role display label.
        if granular:
            if not operation_allowed(
                actor, project, "annotation.view_project_notifications", authorization=authorization
            ):
                return False
        elif not manages_projects(actor, authorization=authorization):
            return False
    return operation_allowed(actor, project, PERMISSIONS[action], authorization=authorization)


def maintenance_actions(actor, project, *, authorization=None):
    if project.is_legacy:
        return []
    states = {
        "OPERATING": ["PAUSE", "CONFIRM_OPERATING"] if project.flow_revision >= 7 else ["PAUSE"],
        "STAGE_DELIVERED": ["PAUSE"],
        "PAUSED": ["RESUME"],
    }
    return [
        action
        for action in states.get(project.status, [])
        if maintenance_allowed(actor, project, action, authorization=authorization)
    ]


def finish_monthly_maintenance(project, evidence, *, now=None):
    now = now or timezone.now()
    month = now.astimezone(BJ).strftime("%Y-%m")
    ProjectWorkItem.objects.filter(
        source_key=f"maintenance:{project.pk}:{month}", status="OPEN"
    ).update(
        status="DONE",
        completed_at=now,
        evidence=evidence,
    )


def enqueue_maintenance_event(event_id):
    def dispatch():
        from ..tasks import process_project_maintenance_event_task

        try:
            process_project_maintenance_event_task.delay(event_id)
        except Exception:
            ProjectFlowEvent.objects.filter(pk=event_id, status__in=["PENDING", "FAILED"]).update(
                status="FAILED",
                error_code="MAINTENANCE_DISPATCH_FAILED",
            )

    transaction.on_commit(dispatch, robust=True)


@transaction.atomic
def record_project_maintenance(actor, project_id, data):
    from .delivery import _delivery_result, _transition

    data = validated(DeliveryAction, data)
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    project = project_for_actor(actor, project_id, lock=True)
    action = data["action"]
    if not maintenance_allowed(actor, project, action):
        raise PermissionDenied
    reason = data.get("reason", "").strip()
    if action == "PAUSE" and not reason:
        raise HttpError(422, "请填写暂停原因")
    key = data.get("idempotency_key", "").strip()
    if not key:
        raise HttpError(422, "请提供请求标识")
    digest = hashlib.sha256(
        json.dumps({"action": action, "reason": reason}, sort_keys=True).encode()
    ).hexdigest()
    command = ProjectFlowCommand.objects.filter(
        project=project, actor=actor, operation="MAINTENANCE", key=key
    ).first()
    if command:
        if command.payload_hash != digest:
            raise HttpError(409, "请求标识已用于其他维护操作")
        return _delivery_result(actor, project)
    check_version(project, data["version"])
    if action not in maintenance_actions(actor, project):
        raise HttpError(409, "当前项目状态不允许此操作")
    now = timezone.now()
    before = project.status
    target = TARGETS[action]
    if project.flow_revision >= 7 and action in {"RESUME", "CONFIRM_OPERATING"}:
        from .stage_invoice_lifecycle import outstanding_stage_acceptances

        if outstanding_stage_acceptances(project).exists():
            target = "STAGE_DELIVERED"
    _transition(
        actor,
        project,
        target,
        reason
        or {
            "RESUME": "项目恢复",
            "CONFIRM_OPERATING": "确认仍进行中",
        }[action],
        {"maintenance_action": action},
    )
    command = ProjectFlowCommand.objects.create(
        project=project, actor=actor, operation="MAINTENANCE", key=key, payload_hash=digest
    )
    event = ProjectFlowEvent.objects.create(
        project=project,
        actor=actor,
        kind="MAINTENANCE",
        source_key=f"maintenance-command:{command.pk}",
        status="COMPLETE",
        processed_at=now,
        payload={
            "action": action,
            "from_status": before,
            "to_status": target,
            "business_date": now.astimezone(BJ).date().isoformat(),
            "version": project.version,
            "reason": reason,
        },
    )
    work = ProjectFlowEvent.objects.create(
        project=project,
        actor=actor,
        kind="MAINTENANCE_WORK",
        source_key=f"maintenance-work:{event.pk}",
        payload={"maintenance_event_id": event.pk, "action": action},
    )
    process_project_maintenance_event(work.pk)
    enqueue_maintenance_event(work.pk)
    if action in {"PAUSE", "RESUME"}:
        notice = ProjectFlowEvent.objects.create(
            project=project,
            actor=actor,
            kind="MAINTENANCE_NOTICE",
            source_key=f"maintenance-notice:{event.pk}",
            payload={"action": action, "reason": reason, "maintenance_event_id": event.pk},
        )
        enqueue_maintenance_event(notice.pk)
    return _delivery_result(actor, project)


@transaction.atomic
def _process_event(event_id, *, force=False):
    initial = ProjectFlowEvent.objects.get(pk=event_id)
    Project.objects.select_for_update().get(pk=initial.project_id)
    event = ProjectFlowEvent.objects.select_for_update().get(pk=event_id)
    if event.status == "COMPLETE":
        return True
    if not force and event.attempts >= getattr(settings, "PROJECT_FLOW_RETRY_ATTEMPTS", 3):
        return False
    if event.kind == "MAINTENANCE_WORK":
        fact = ProjectFlowEvent.objects.select_related("project").get(
            pk=event.payload["maintenance_event_id"]
        )
        finish_monthly_maintenance(
            fact.project, {"maintenance_event_id": fact.pk}, now=fact.processed_at
        )
        if fact.payload["action"] == "PAUSE" and fact.project.status != "OPERATING":
            for item in ProjectWorkItem.objects.filter(
                project=fact.project,
                kind="OUTPUT_INACTIVITY",
                status="OPEN",
                created_at__lte=fact.created_at,
            ):
                item.status = "DONE"
                item.completed_at = timezone.now()
                item.evidence = {
                    **item.evidence,
                    "resolutions": [
                        *item.evidence.get("resolutions", []),
                        {"maintenance_event_id": fact.pk, "reason": "PROJECT_NOT_OPERATING"},
                    ],
                }
                item.save(update_fields=["status", "completed_at", "evidence"])
    elif event.kind == "MAINTENANCE_NOTICE":
        # Saved authorized fact: do not require today's permissions to deliver yesterday's notice.
        ProjectNotification.objects.create(
            project_id=event.project_id,
            actor_id=event.actor_id,
            event=event.payload["action"],
            reason=event.payload["reason"],
        )
    elif event.kind == "OUTPUT_CHECK":
        from .output_deletion import verify_output_source_deletions
        from .project_output_activity import restore_project_from_output

        verify_output_source_deletions(event.payload["job_id"])
        restore_project_from_output(event.project_id)
    else:
        raise ValueError("Unsupported maintenance event")
    event.status = "COMPLETE"
    event.error_code = ""
    event.processed_at = timezone.now()
    event.save(update_fields=["status", "error_code", "processed_at"])
    return True


def process_project_maintenance_event(event_id, *, force=False):
    try:
        return _process_event(event_id, force=force)
    except Exception:
        ProjectFlowEvent.objects.filter(pk=event_id).exclude(status="COMPLETE").update(
            status="FAILED", error_code="MAINTENANCE_PROCESSING_FAILED", attempts=F("attempts") + 1
        )
        return False


def recover_project_maintenance_events():
    ids = list(
        ProjectFlowEvent.objects.filter(
            kind__in=["MAINTENANCE_WORK", "MAINTENANCE_NOTICE", "OUTPUT_CHECK"],
            status__in=["PENDING", "FAILED"],
            attempts__lt=getattr(settings, "PROJECT_FLOW_RETRY_ATTEMPTS", 3),
        )
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    for event_id in ids:
        process_project_maintenance_event(event_id)
    return len(ids)


def project_maintenance_history(actor, project_id):
    project = project_for_actor(actor, project_id)
    if not project_operation(actor, project, "view_project_history"):
        raise PermissionDenied
    rows = list(
        ProjectFlowEvent.objects.filter(
            project=project,
            kind__in=[
                "MAINTENANCE",
                "OUTPUT_RECOVERY",
                "MAINTENANCE_WORK",
                "MAINTENANCE_NOTICE",
                "OUTPUT_CHECK",
            ],
        )
        .exclude(kind__in=["OUTPUT_CHECK", "MAINTENANCE_WORK"], status="COMPLETE")
        .select_related("actor")
        .order_by(Case(When(status="FAILED", then=Value(0)), default=Value(1)), "-pk")[:100]
    )
    return {
        "items": [
            {
                "id": row.pk,
                "kind": row.kind,
                "status": row.status,
                "error_code": row.error_code,
                "attempts": row.attempts,
                "created_at": row.created_at,
                "actor_name": row.actor.get_full_name() or row.actor.username
                if row.actor
                else "系统",
                "payload": {key: value for key, value in row.payload.items() if key != "facts"},
                "can_retry": _repair_allowed(actor, project, row) and row.status == "FAILED",
            }
            for row in rows
        ]
    }


def retry_project_maintenance_event(actor, project_id, event_id):
    from django.shortcuts import get_object_or_404

    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    with transaction.atomic():
        project = project_for_actor(actor, project_id, lock=True)
        event = get_object_or_404(
            ProjectFlowEvent,
            pk=event_id,
            project=project,
            kind__in=["MAINTENANCE_WORK", "MAINTENANCE_NOTICE", "OUTPUT_CHECK"],
        )
        if not _repair_allowed(actor, project, event) or not project_operation(
            actor, project, "view_project_history"
        ):
            raise PermissionDenied
        process_project_maintenance_event(event.pk, force=True)
    return project_maintenance_history(actor, project_id)


def _repair_allowed(actor, project, event):
    action = event.payload.get("action", "PAUSE")
    return maintenance_allowed(actor, project, action) or (
        active_person_id(actor) != project.pm_id and maintenance_allowed(actor, project, "PAUSE")
    )
