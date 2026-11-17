"""Persist each link first; retry work completion/startup without resubmitting facts."""

import hashlib
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
)

from ..models import Project, ProjectQuote, ProjectSigning
from ..models.project_flow import ProjectFlowCommand, ProjectFlowEvent, ProjectStartupLink
from ..startup_schemas import StartupLinkInput
from .access import check_url, check_version, project_for_actor
from .output_binding import effective_output, output_link_projection
from .project_work_items import ensure_startup_work_items


def _can_submit(actor, project, *, recovery=False, authorization=None):
    granular = authorization.granular if authorization else business_permissions_enabled()
    person_id = authorization.person_id if authorization else active_person_id(actor)
    permitted = authorization.has_permission if authorization else project_has_permission
    permission = "annotation.edit_project_basics" if granular else "annotation.change_project"
    # Stage acceptance does not stop execution or maintenance of its documents.
    states = {"WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED"}
    if recovery:
        states |= {"WAITING_QUOTE", "QUOTING"}
    return (
        actor.is_active
        and project.flow_revision >= 1
        and project.status in states
        and project.pm_id is not None
        and person_id == project.pm_id
        and permitted(actor, permission, owner_person_id=project.pm_id)
    )


def _missing(project, links):
    quote = (
        ProjectQuote.objects.filter(project=project, status="SUCCEEDED", is_legacy=False)
        .select_related("signing_file")
        .order_by("-round", "-id")
        .first()
    )
    missing = [] if quote else ["QUOTATION"]
    if "MANAGEMENT" not in links:
        missing.append("MANAGEMENT")
    if not effective_output(project):
        missing.append("OUTPUT")
    signing = ProjectSigning.objects.filter(project=project).first()
    required = signing.required if signing else project.customer.requires_quotation_signing
    if required and (signing is None or signing.state != "CONFIRMED"):
        missing.append("SIGNING")
    return missing


def _latest_attendance_url(actor, project):
    from ..attendance_access import VIEW, allowed, authorization
    from ..models import MonthlyAttendanceSubmission

    try:
        _, scopes, person = authorization(actor)
    except PermissionDenied:
        return ""
    if not allowed(project, scopes, person, VIEW):
        return ""
    row = (
        MonthlyAttendanceSubmission.objects.filter(project=project, source_kind="ONLINE")
        .order_by("-submitted_at", "-pk")
        .first()
    )
    return row.source_snapshot.get("url", "") if row else ""


def _projection(actor, project):
    links = {row.kind: row for row in ProjectStartupLink.objects.filter(project=project)}
    event = ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").first()
    projected_links = {
        kind: dict(
            url=row.url,
            submitted_by_id=row.submitted_by_id,
            submitted_at=row.submitted_at,
            validated=True,
        )
        for kind, row in links.items()
        if kind != "OUTPUT"
    }
    output = output_link_projection(project, links.get("OUTPUT"))
    if output:
        projected_links["OUTPUT"] = output
    from .output_sources import output_allowed

    can_manage_output = output_allowed(actor, project, write=True)
    return {
        "management_document_url": project.management_document_url,
        "latest_attendance_url": _latest_attendance_url(actor, project),
        "project_id": project.pk,
        "project_version": project.version,
        "flow_revision": project.flow_revision,
        "project_status": project.status,
        "first_started_at": project.first_started_at,
        "links": projected_links,
        "can_submit_management": _can_submit(actor, project),
        "can_view_output": output_allowed(actor, project),
        "can_manage_output": can_manage_output,
        "missing_conditions": _missing(project, links) if project.flow_revision == 7 else [],
        "progression_status": event.status if event else "PENDING",
        "can_submit": _can_submit(actor, project),
        "can_retry": bool(
            event and event.status == "FAILED" and _can_submit(actor, project, recovery=True)
        ),
    }


def project_startup(actor, project_id):
    return _projection(actor, project_for_actor(actor, project_id))


def mark_project_waiting_start(actor, project, quote, reason):
    """Persist the quote first; transition and dispatch failures remain recoverable."""
    from .delivery import _transition

    if project.flow_revision != 7 or quote.project_id != project.pk or quote.status != "SUCCEEDED":
        raise HttpError(409, "报价完成事实与项目不一致")
    if project.status not in {"WAITING_QUOTE", "QUOTING", "WAITING_START"}:
        raise HttpError(409, "当前项目不能进入待启动")
    ProjectFlowEvent.objects.update_or_create(
        source_key=f"startup:{project.pk}",
        defaults={
            "project": project,
            "actor": actor,
            "kind": "STARTUP",
            "status": "PENDING",
            "attempts": 0,
        },
    )
    try:
        with transaction.atomic():
            if project.status != "WAITING_START":
                _transition(actor, project, "WAITING_START", reason, {"quote_id": quote.pk})
            # Actionable work must exist even while the asynchronous worker is offline.
            ensure_startup_work_items(project)
    except Exception:
        project.refresh_from_db()
        ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").update(
            status="FAILED", error_code="QUOTATION_STARTUP_TRANSITION_FAILED"
        )
    enqueue_project_startup(project.pk)


@transaction.atomic
def evaluate_project_startup(project_id):
    from .delivery import _transition

    project = Project.objects.select_for_update().select_related("customer").get(pk=project_id)
    if project.flow_revision != 7:
        return False
    event = ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").first()
    quote = (
        ProjectQuote.objects.filter(project=project, status="SUCCEEDED", is_legacy=False)
        .order_by("-round")
        .first()
    )
    if project.status in {"WAITING_QUOTE", "QUOTING"} and event and event.actor_id and quote:
        _transition(
            event.actor,
            project,
            "WAITING_START",
            "恢复已完成报价的启动衔接",
            {"quote_id": quote.pk},
        )
    ensure_startup_work_items(project)
    if quote and quote.submitted_by_id:
        from ..models.notifications import ProjectNotification

        ProjectNotification.objects.get_or_create(
            source_key=f"quote-ready:{project.pk}",
            defaults={
                "project": project,
                "actor_id": quote.submitted_by_id,
                "event": "QUOTE_READY",
                "reason": (
                    "报价已完成。请提交项目管理表链接；试标产出来源沿用已保存配置，"
                    "签单由PMO独立跟进。"
                ),
            },
        )
    links = {row.kind: row for row in ProjectStartupLink.objects.filter(project=project)}
    started = False
    if project.status == "WAITING_START" and not _missing(project, links):
        actor = event.actor if event and event.actor_id else effective_output(project).updated_by
        if project.first_started_at is None:
            project.first_started_at = timezone.now()
            project.save(update_fields=["first_started_at"])
        _transition(
            actor, project, "OPERATING", "报价、双表及适用签单条件已满足", {"flow_revision": 7}
        )
        started = True
    if event:
        event.status = "COMPLETE"
        event.error_code = ""
        event.attempts = 0
        event.processed_at = timezone.now()
        event.save(update_fields=["status", "error_code", "attempts", "processed_at"])
    return started


def _advance(project_id):
    try:
        evaluate_project_startup(project_id)
    except Exception:
        # No exception payload: a dependency failure can include credentials or URLs.
        ProjectFlowEvent.objects.filter(source_key=f"startup:{project_id}").update(
            status="FAILED", error_code="STARTUP_PROGRESSION_FAILED", attempts=F("attempts") + 1
        )


def enqueue_project_startup(project_id):
    def deliver():
        from ..tasks import advance_project_startup_task

        try:
            advance_project_startup_task.delay(project_id)
        except Exception:
            # The persistent event is the recovery source when the broker is unavailable.
            ProjectFlowEvent.objects.filter(
                source_key=f"startup:{project_id}", status__in=["PENDING", "FAILED"]
            ).update(status="FAILED", error_code="STARTUP_DISPATCH_FAILED")

    transaction.on_commit(deliver, robust=True)


def recover_project_flow_events():
    from django.conf import settings

    max_attempts = getattr(settings, "PROJECT_FLOW_RETRY_ATTEMPTS", 3)
    events = list(
        ProjectFlowEvent.objects.filter(
            kind__in=["STARTUP", "TRIAL_REVIEW"],
            status__in=["PENDING", "FAILED"],
            attempts__lt=max_attempts,
        )
        .order_by("id")
        .values("project_id", "kind", "payload")[:100]
    )
    for event in events:
        if event["kind"] == "STARTUP":
            _advance(event["project_id"])
        else:
            from .trial_revision7 import advance_trial_review

            advance_trial_review(event["payload"]["trial_id"])
    return len(events)


def retry_project_startup(actor, project_id):
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    with transaction.atomic():
        project = project_for_actor(actor, project_id, lock=True)
        if not _can_submit(actor, project, recovery=True):
            raise PermissionDenied
    _advance(project.pk)
    project.refresh_from_db()
    return _projection(actor, project)


def persist_management_link(actor, project, url):
    """Caller owns authorization, project lock and the enclosing transaction."""
    previous = ProjectStartupLink.objects.filter(project=project, kind="MANAGEMENT").first()
    ProjectStartupLink.objects.update_or_create(
        project=project,
        kind="MANAGEMENT",
        defaults={"url": url, "submitted_by": actor, "submitted_at": timezone.now()},
    )
    project.management_document_url = url
    project.version += 1
    project.save(update_fields=["management_document_url", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="project.startup_link",
        object_type="project",
        object_id=project.pk,
        before={"evidence": {"kind": "MANAGEMENT", "submitted": previous is not None}},
        after={"evidence": {"kind": "MANAGEMENT", "submitted": True}},
        reason="提交启动资料",
    )


def submit_project_startup_link(actor, project_id, data):
    data = validated(StartupLinkInput, data)
    url = data["url"].strip()
    key = data["idempotency_key"].strip()
    if not url or not key:
        raise HttpError(422, "请填写有效链接和请求标识")
    check_url(url)
    digest = hashlib.sha256(
        json.dumps({"kind": data["kind"], "url": url}, sort_keys=True).encode()
    ).hexdigest()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    with transaction.atomic():
        project = project_for_actor(actor, project_id, lock=True)
        if active_person_id(actor) != project.pm_id or project.pm_id is None:
            raise PermissionDenied
        permission = (
            "annotation.edit_project_basics"
            if business_permissions_enabled()
            else "annotation.change_project"
        )
        if not project_has_permission(actor, permission, owner_person_id=project.pm_id):
            raise PermissionDenied
        command = ProjectFlowCommand.objects.filter(
            project=project, actor=actor, operation="STARTUP_LINK", key=key
        ).first()
        if command:
            if command.payload_hash != digest:
                raise HttpError(409, "请求标识已用于其他资料，请刷新重试")
        else:
            if data["kind"] == "OUTPUT":
                raise HttpError(422, "请通过产出表配置选择子表、校验字段并保存来源")
            if not _can_submit(actor, project):
                raise HttpError(409, "当前项目不允许提交启动资料")
            check_version(project, data["version"])
            persist_management_link(actor, project, url)
            ProjectFlowCommand.objects.create(
                project=project, actor=actor, operation="STARTUP_LINK", key=key, payload_hash=digest
            )
        if not command and project.flow_revision == 7:
            ProjectFlowEvent.objects.update_or_create(
                source_key=f"startup:{project.pk}",
                defaults={
                    "project": project,
                    "actor": actor,
                    "kind": "STARTUP",
                    "status": "PENDING",
                    "attempts": 0,
                },
            )
            enqueue_project_startup(project.pk)
    # Separate transaction: a failure here must not roll back a successful link submission.
    _advance(project.pk)
    project.refresh_from_db()
    return _projection(actor, project)
