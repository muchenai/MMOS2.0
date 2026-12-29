"""Project signing lifecycle; authorization is shared with the controlled file boundary."""

import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import user_display_names
from modules.integration.services import prepare_file_reference, validate_file_reference
from modules.organization.services import lock_structure_mutation

from ..models import Project, ProjectSigning, ProjectSigningRevision
from ..models.project_flow import ProjectWorkItem
from ..project_status import TERMINAL_PROJECT_STATUSES
from ..signing_schemas import ProjectSigningUpdate
from .access import project_for_actor, visible_projects
from .project_read_authorization import ProjectReadAuthorization, member_permissions_for_project

VIEW = "annotation.view_project_signing"
MANAGE = "annotation.manage_project_signing"


def _owners(scope):
    return {"all": {"self", "other"}, "self": {"self"}, "all_except_self": {"other"}}.get(
        scope, set()
    )


def signing_scope_owners(actor, *, write=False, authorization=None):
    auth = authorization or ProjectReadAuthorization(actor)
    if not actor.is_active:
        return set()
    projects = _owners(auth.scopes.get("annotation.view_project", "none"))
    manage = _owners(auth.scopes.get(MANAGE, "none")) if auth.reviewer_eligible else set()
    if not auth.granular and auth.reviewer_eligible:
        manage |= _owners(auth.scopes.get("annotation.manage_all_projects", "none"))
    for denied in auth.denied_scopes.get(MANAGE, []):
        manage -= _owners(denied)
    for denied in auth.denied_scopes.get(VIEW, []):
        manage -= _owners(denied)
    if write:
        return projects & manage
    read = _owners(auth.scopes.get(VIEW, "none")) | manage
    if auth.person_id:
        read.add("self")
    for denied in auth.denied_scopes.get(VIEW, []):
        read -= _owners(denied)
    return projects & read


def can_manage_project_signing(actor, project=None, *, authorization=None):
    auth = authorization or ProjectReadAuthorization(actor)
    owners = signing_scope_owners(actor, write=True, authorization=auth)
    if project is None:
        return bool(owners)
    return ("self" if auth.person_id == project.pm_id else "other") in owners


def signing_projects(actor, *, write=False, authorization=None):
    auth = authorization or ProjectReadAuthorization(actor)
    owners = signing_scope_owners(actor, write=write, authorization=auth)
    rows = Project.objects.filter(is_legacy=False)
    if not owners:
        return rows.none()
    if "self" not in owners:
        rows = rows.exclude(pm_id=auth.person_id) if auth.person_id else rows
    if "other" not in owners:
        rows = rows.filter(pm_id=auth.person_id) if auth.person_id else rows.none()
    return rows


def signing_project(actor, project_id, *, write=False, lock=False):
    if lock:
        lock_structure_mutation()
    auth = ProjectReadAuthorization(actor)
    project = get_object_or_404(
        visible_projects(actor, authorization=auth).select_for_update()
        if lock
        else visible_projects(actor, authorization=auth),
        pk=project_id,
    )
    owners = signing_scope_owners(actor, write=write, authorization=auth)
    if ("self" if auth.person_id == project.pm_id else "other") not in owners:
        raise PermissionDenied
    return project


def ensure_project_signing(project):
    """Called by formal project creation; freeze the current customer policy exactly once."""
    if project.is_legacy:
        return None
    required = project.customer.requires_quotation_signing
    row, _ = ProjectSigning.objects.get_or_create(
        project=project,
        defaults={"required": required, "state": "PENDING" if required else "NOT_REQUIRED"},
    )
    _sync_work(project, row)
    return row


def sync_project_signing_work(project):
    if project.is_legacy:
        return None
    row = ProjectSigning.objects.filter(project=project).first()
    return _sync_work(project, row) if row else ensure_project_signing(project)


def _sync_work(project, row):
    terminal = project.status in TERMINAL_PROJECT_STATUSES
    historical_import_exempt = (
        project.project_origin == "HISTORICAL_IMPORT" and row.state == "HISTORICAL"
    )
    pending = (
        row.required and row.state != "CONFIRMED" and not terminal and not historical_import_exempt
    )
    source_key = f"project-signing:{project.pk}"
    item = ProjectWorkItem.objects.filter(source_key=source_key).first()
    if item is None and not pending:
        return None
    item, _ = ProjectWorkItem.objects.get_or_create(
        source_key=source_key,
        defaults={
            "project": project,
            "kind": "PROJECT_SIGNING",
            "audience": "PMO",
            "title": "维护项目签单",
        },
    )
    reason = (
        "PROJECT_TERMINAL"
        if terminal
        else "CONFIRMED"
        if row.state == "CONFIRMED"
        else "NOT_REQUIRED"
    )
    was_open = item.status == "OPEN"
    item.status = "OPEN" if pending else "DONE"
    item.completed_at = None if pending else item.completed_at or timezone.now()
    item.evidence = {"signing_id": row.pk, "version": row.version}
    if not pending:
        item.evidence["close_reason"] = reason
    item.save(update_fields=["status", "completed_at", "evidence"])
    if was_open and not pending:
        from .project_work_items import record_shared_completion

        record_shared_completion(item, None if terminal else row.updated_by)
    return item


def _name(actor):
    return user_display_names([actor.pk])[actor.pk] if actor else ""


def signing_snapshot(row, *, member_only=False):
    file = None if member_only else row.signing_file
    return {
        "required": row.required,
        "state": row.state,
        "version": row.version,
        "aidp_project_id": row.aidp_project_id,
        "aidp_subproject_id": row.aidp_subproject_id,
        "signing_confirmed_at": row.signing_confirmed_at,
        "signing_file_id": file.pk if file else None,
        "signing_file_name": file.original_name if file else "",
        "signing_file_content_type": file.content_type if file else "",
        "remarks": "" if member_only else row.remarks,
    }


def _result(actor, project, row, *, authorization=None, member_only=False):
    auth = authorization or ProjectReadAuthorization(actor)
    quote_read = not member_only and auth.has_permission(
        actor, "annotation.view_quotation", owner_person_id=project.pm_id
    )
    if row:
        # A project grant covers the current signing facts, never files or revision snapshots.
        snapshot = signing_snapshot(row, member_only=member_only)
        revisions = () if member_only else row.revisions.all()
        history = [
            {
                "id": rev.pk,
                "version": rev.version,
                "action": rev.action,
                "actor_name": rev.actor_name,
                "recorded_at": rev.recorded_at,
                "reason": rev.reason,
                "source_quote_id": rev.source_quote_id if quote_read else None,
                "before": rev.before,
                "after": rev.after,
            }
            for rev in revisions
        ]
    else:
        required = project.customer.requires_quotation_signing
        snapshot = {
            "required": required,
            "state": "PENDING" if required else "NOT_REQUIRED",
            "version": 1,
            "aidp_project_id": "",
            "aidp_subproject_id": "",
            "signing_confirmed_at": None,
            "signing_file_id": None,
            "signing_file_name": "",
            "signing_file_content_type": "",
            "remarks": "",
        }
        history = []
    return {
        **snapshot,
        "project_id": project.pk,
        "evidence_restricted": member_only,
        "updated_by_name": _name(row.updated_by) if row else "",
        "updated_at": row.updated_at if row else None,
        "can_manage": can_manage_project_signing(actor, project, authorization=auth),
        "can_view_quotation": quote_read,
        "history": history,
    }


def project_signing(actor, project_id):
    auth = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=auth, include_members=True)
    owner = "self" if auth.person_id == project.pm_id else "other"
    member_only = owner not in signing_scope_owners(actor, authorization=auth)
    if member_only and "signing_read" not in member_permissions_for_project(
        auth, actor, project_id
    ):
        raise PermissionDenied
    row = (
        ProjectSigning.objects.select_related("signing_file", "updated_by")
        .filter(project=project)
        .first()
    )
    return _result(actor, project, row, authorization=auth, member_only=member_only)


def _reevaluate_startup(actor, project):
    if project.flow_revision != 7 or project.status != "WAITING_START":
        return
    from ..models.project_flow import ProjectFlowEvent
    from .project_startup import enqueue_project_startup

    ProjectFlowEvent.objects.update_or_create(
        source_key=f"startup:{project.pk}",
        defaults={
            "project": project,
            "actor": actor,
            "kind": "STARTUP",
            "status": "PENDING",
            "attempts": 0,
            "error_code": "",
        },
    )
    enqueue_project_startup(project.pk)


def require_signing(required):
    if not required:
        raise HttpError(422, "本项目无需签单")


def validate_signing_change(state, version, payload):
    if version != payload["version"]:
        raise HttpError(409, "签单资料已更新，请刷新后重试")
    if state == "CONFIRMED" and not payload.get("reason"):
        raise HttpError(422, "修改已确认签单资料必须填写原因")


def update_project_signing(actor, project_id, data, *, prepared=None):
    payload = validated(ProjectSigningUpdate, data)
    digest = hashlib.sha256(
        json.dumps(payload, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    with transaction.atomic():
        project = signing_project(actor, project_id, write=True, lock=True)
        existing = ProjectSigning.objects.select_for_update().filter(project=project).first()
        require_signing(
            existing.required if existing else project.customer.requires_quotation_signing
        )
        receipt = (
            existing.revisions.filter(
                actor=actor, idempotency_key=payload["idempotency_key"]
            ).first()
            if existing
            else None
        )
        if receipt:
            if receipt.payload_hash != digest:
                raise HttpError(409, "请求标识已用于其他签单资料")
            _reevaluate_startup(actor, project)
            return _result(actor, project, existing)
    if prepared is None:
        prepared = prepare_file_reference(
            actor,
            payload["signing_file_id"],
            project_id=project_id,
            purpose="SIGNING",
        )
    with transaction.atomic():
        project = signing_project(actor, project_id, write=True, lock=True)
        row = ensure_project_signing(project)
        row = ProjectSigning.objects.select_for_update().get(pk=row.pk)
        require_signing(row.required)
        receipt = row.revisions.filter(
            actor=actor, idempotency_key=payload["idempotency_key"]
        ).first()
        if receipt:
            if receipt.payload_hash != digest:
                raise HttpError(409, "请求标识已用于其他签单资料")
            _reevaluate_startup(actor, project)
            return _result(actor, project, row)
        validate_signing_change(row.state, row.version, payload)
        file = validate_file_reference(
            actor,
            payload["signing_file_id"],
            project_id=project.pk,
            purpose="SIGNING",
            prepared=prepared,
        )
        before = signing_snapshot(row)
        action = "UPDATED" if row.state == "CONFIRMED" else "CONFIRMED"
        for field in ("aidp_project_id", "aidp_subproject_id", "signing_confirmed_at", "remarks"):
            setattr(row, field, payload[field])
        row.signing_file = file
        row.state = "CONFIRMED"
        row.version += 1
        row.updated_by = actor
        row.save()
        row.refresh_from_db()
        after = signing_snapshot(row)

        def serialize(value):
            return json.loads(json.dumps(value, cls=DjangoJSONEncoder))

        ProjectSigningRevision.objects.create(
            signing=row,
            version=row.version,
            action=action,
            actor=actor,
            actor_name=_name(actor),
            reason=payload["reason"],
            before=serialize(before),
            after=serialize(after),
            idempotency_key=payload["idempotency_key"],
            payload_hash=digest,
        )
        record_business_operation(
            actor=actor,
            action="project_signing.saved",
            object_type="project_signing",
            object_id=row.pk,
            before=before,
            after=after,
            reason=payload["reason"],
        )
        _sync_work(project, row)
        _reevaluate_startup(actor, project)
    return _result(actor, project, row)


def signing_todo_rows(actor, *, status="OPEN", authorization=None):
    projects = signing_projects(actor, write=True, authorization=authorization)
    rows = ProjectWorkItem.objects.filter(
        project__in=projects, kind="PROJECT_SIGNING", audience="PMO"
    )
    if status == "OPEN":
        return (
            rows.filter(status="OPEN", project__signing__required=True)
            .exclude(project__status__in=TERMINAL_PROJECT_STATUSES)
            .exclude(project__signing__state="CONFIRMED")
        )
    cancelled = Q(evidence__close_reason="PROJECT_TERMINAL")
    return rows.filter(status="DONE").filter(cancelled if status == "CANCELLED" else ~cancelled)


def signing_todo_count(actor, *, authorization=None):
    auth = ProjectReadAuthorization(actor, snapshot=authorization)
    return signing_todo_rows(actor, authorization=auth).count()


def signing_todos(actor, *, status="OPEN", search="", offset=0, limit=20):
    if status not in {"OPEN", "DONE", "CANCELLED"}:
        raise HttpError(422, "签单待办状态无效")
    rows = (
        signing_todo_rows(actor, status=status)
        .select_related("project__customer", "project__pm")
        .order_by("-id")
    )
    term = search.strip()
    if term:
        rows = rows.filter(
            Q(project__project_name__icontains=term)
            | Q(project__project_code__icontains=term)
            | Q(project__customer__customer_name__icontains=term)
            | Q(project__pm__name__icontains=term)
        )
    return {
        "count": rows.count(),
        "items": [
            {
                "id": row.pk,
                "project_id": row.project_id,
                "project_code": row.project.project_code,
                "project_name": row.project.project_name,
                "customer_name": row.project.customer.customer_name,
                "pm_name": row.project.pm.name if row.project.pm else "",
                "created_at": row.created_at,
                "status": status,
                "target_url": f"/projects/{row.project_id}/signing",
            }
            for row in rows[offset : offset + limit]
        ],
    }
