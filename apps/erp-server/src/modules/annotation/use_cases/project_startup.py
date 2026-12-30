"""Persist each link first; retry work completion/startup without resubmitting facts."""

import hashlib
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    project_has_permission,
)

from ..models import Project, ProjectQuote
from ..models.project_flow import (
    ProjectFlowCommand,
    ProjectFlowEvent,
    ProjectStartupLink,
    ProjectWorkItem,
)
from ..startup_schemas import StartupLinkInput
from .access import check_version, project_for_actor
from .member_permissions import member_allows
from .output_binding import (
    effective_output,
    output_link_projection,
    validated_output_configurations,
)
from .project_attendance_evidence import latest_project_attendance_url
from .project_read_authorization import ProjectReadAuthorization
from .project_work_items import (
    MANAGEMENT_PENDING_STATES,
    ensure_startup_work_items,
    management_document,
    sync_management_work,
    valid_management_url,
)
from .quotation_timing import DEFERRED, effective_quote, effective_quotes


def _management_permission(actor, project, *, authorization=None):
    person_id = authorization.person_id if authorization else active_person_id(actor)
    if (
        not person_id
        or project.pm_id is None
        or not actor.is_active
        or actor.is_integration_principal
    ):
        return False
    if person_id != project.pm_id:
        if authorization:
            return "management_link" in authorization.member_permissions_for_project(
                actor, project.pk
            )
        return member_allows(actor, project, "management_link")
    granular = authorization.granular if authorization else business_permissions_enabled()
    permitted = authorization.has_permission if authorization else project_has_permission
    permission = "annotation.edit_project_basics" if granular else "annotation.change_project"
    if (
        granular
        and project.quotation_timing
        and permitted(actor, "annotation.update_project_progress", owner_person_id=project.pm_id)
    ):
        return True
    return permitted(actor, permission, owner_person_id=project.pm_id)


def _can_submit(actor, project, *, recovery=False, authorization=None):
    states = MANAGEMENT_PENDING_STATES | {"WAITING_START"}
    if recovery:
        # Failure recovery belongs to the PM, not every document editor.
        states |= {"WAITING_QUOTE", "QUOTING"}
        if active_person_id(actor) != project.pm_id:
            return False
    return (
        project.flow_revision >= 1
        and project.status in states
        and _management_permission(actor, project, authorization=authorization)
    )


def _missing(project):
    quote = effective_quote(project)
    missing = [] if quote or project.quotation_timing == DEFERRED else ["QUOTATION"]
    if not effective_output(project):
        missing.append("OUTPUT")
    return missing


def _projection(actor, project):
    from .output_sources import output_allowed

    auth = ProjectReadAuthorization(actor)
    independent = auth.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    )
    can_submit = _can_submit(actor, project, authorization=auth)
    can_view_output = output_allowed(actor, project, authorization=auth)
    can_manage_output = output_allowed(actor, project, write=True, authorization=auth)
    if not independent and not (can_submit or can_view_output):
        raise PermissionDenied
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
        if kind == "MANAGEMENT" and (independent or can_submit)
    }
    if can_view_output:
        output = output_link_projection(project, links.get("OUTPUT"))
        if output:
            projected_links["OUTPUT"] = output
    return {
        "management_document_url": management_document(project, links.get("MANAGEMENT"))
        if independent or can_submit
        else "",
        "latest_attendance_url": latest_project_attendance_url(actor, project.pk)
        if independent
        else "",
        "project_id": project.pk,
        "project_version": project.version,
        "flow_revision": project.flow_revision,
        "project_status": project.status,
        "first_started_at": project.first_started_at,
        "links": projected_links,
        "can_submit_management": can_submit,
        "can_view_output": can_view_output,
        "can_manage_output": can_manage_output,
        "quotation_deferred": project.quotation_timing == DEFERRED,
        "has_effective_quote": bool(effective_quote(project)),
        "missing_conditions": _missing(project) if project.flow_revision == 7 else [],
        "progression_status": event.status if event else "PENDING",
        "can_submit": can_submit,
        "can_retry": bool(
            event and event.status == "FAILED" and _can_submit(actor, project, recovery=True)
        ),
    }


def project_startup(actor, project_id):
    return _projection(actor, project_for_actor(actor, project_id, include_members=True))


def reset_project_startup_event(project, actor):
    ProjectFlowEvent.objects.update_or_create(
        source_key=f"startup:{project.pk}",
        defaults={
            "project": project,
            "actor": actor,
            "kind": "STARTUP",
            "status": "PENDING",
            "attempts": 0,
            "error_code": "",
            "processed_at": None,
        },
    )


def mark_project_waiting_start(actor, project, quote, reason):
    """Persist the quote first; transition and dispatch failures remain recoverable."""
    from .delivery import _transition

    if project.flow_revision != 7 or quote.project_id != project.pk or quote.status != "SUCCEEDED":
        raise HttpError(409, "报价完成事实与项目不一致")
    if project.status not in {"WAITING_QUOTE", "QUOTING", "WAITING_START"}:
        raise HttpError(409, "当前项目不能进入待启动")
    reset_project_startup_event(project, actor)
    try:
        with transaction.atomic():
            if project.status != "WAITING_START":
                _transition(actor, project, "WAITING_START", reason, {"quote_id": quote.pk})
            from ..services import sync_project_quotation_work

            sync_project_quotation_work(project)
            # Actionable work must exist even while the asynchronous worker is offline.
            ensure_startup_work_items(project)
    except Exception:
        project.refresh_from_db()
        ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").update(
            status="FAILED", error_code="QUOTATION_STARTUP_TRANSITION_FAILED"
        )
    enqueue_project_startup(project.pk)


@transaction.atomic
def evaluate_project_startup(project_id, *, completed_wait=False):
    from .delivery import _transition

    project = Project.objects.select_for_update().select_related("customer").get(pk=project_id)
    if project.flow_revision != 7:
        return False
    event = ProjectFlowEvent.objects.filter(source_key=f"startup:{project.pk}").first()
    if completed_wait and (
        project.status != "WAITING_START" or event is None or event.status != "COMPLETE"
    ):
        return False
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
    if project.quotation_timing:
        from ..services import sync_project_quotation_work

        sync_project_quotation_work(project)
    if quote and quote.submitted_by_id:
        from ..models.notifications import ProjectNotification

        ProjectNotification.objects.get_or_create(
            source_key=f"quote-ready:{project.pk}",
            defaults={
                "project": project,
                "actor_id": quote.submitted_by_id,
                "event": "QUOTE_READY",
                "reason": ("报价已完成。产出表校验通过后自动启动，签单由PMO独立跟进。"),
            },
        )
    started = False
    if project.status == "WAITING_START" and not _missing(project):
        actor = event.actor if event and event.actor_id else effective_output(project).updated_by
        if project.first_started_at is None:
            project.first_started_at = timezone.now()
            project.save(update_fields=["first_started_at"])
        _transition(
            actor, project, "OPERATING", "报价条件已满足，产出表校验通过", {"flow_revision": 7}
        )
        started = True
    if project.status in MANAGEMENT_PENDING_STATES:
        sync_management_work(project)
    if event:
        event.status = "COMPLETE"
        event.error_code = ""
        event.attempts = 0
        event.processed_at = timezone.now()
        event.save(update_fields=["status", "error_code", "attempts", "processed_at"])
    return started


def _advance(project_id, *, completed_wait=False):
    try:
        evaluate_project_startup(project_id, completed_wait=completed_wait)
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
    batch_size = 100
    # Older workers completed the evaluation while leaving a management-link task
    # open. Only revisit those waits once the remaining prerequisites are satisfied.
    management_waits = ProjectWorkItem.objects.filter(
        Q(project__quotation_timing=DEFERRED)
        | Q(project_id__in=effective_quotes().values("project_id")),
        kind="STARTUP_MANAGEMENT",
        status="OPEN",
        project__is_legacy=False,
        project__flow_revision=7,
        project__status="WAITING_START",
        project__first_started_at__isnull=True,
        project__pm_id__isnull=False,
        project_id__in=validated_output_configurations().values("project_id"),
    )
    # Deferred trials used to evaluate startup inline without recording an event.
    # Persist the missing event first so failures share the normal retry budget.
    with transaction.atomic():
        missing = (
            Project.objects.select_for_update(skip_locked=True)
            .filter(pk__in=management_waits.values("project_id"))
            .exclude(projectflowevent__kind="STARTUP")
            .order_by("pk")
            .values_list("pk", flat=True)[:batch_size]
        )
        ProjectFlowEvent.objects.bulk_create(
            [
                ProjectFlowEvent(project_id=pk, kind="STARTUP", source_key=f"startup:{pk}")
                for pk in missing
            ],
            ignore_conflicts=True,
        )
    events = list(
        ProjectFlowEvent.objects.filter(
            Q(status__in=["PENDING", "FAILED"])
            | Q(
                kind="STARTUP",
                status="COMPLETE",
                project_id__in=management_waits.values("project_id"),
            ),
            kind__in=["STARTUP", "TRIAL_REVIEW"],
            attempts__lt=max_attempts,
        )
        .order_by("id")
        .values("project_id", "kind", "payload", "status")[:batch_size]
    )
    for event in events:
        if event["kind"] == "STARTUP":
            _advance(event["project_id"], completed_wait=event["status"] == "COMPLETE")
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


def persist_management_link(actor, project, url, *, save_project=True):
    """Caller owns authorization, project lock and the enclosing transaction."""
    _, created = ProjectStartupLink.objects.update_or_create(
        project=project,
        kind="MANAGEMENT",
        defaults={"url": url, "submitted_by": actor, "submitted_at": timezone.now()},
    )
    project.management_document_url = url
    if save_project:
        project.version += 1
        project.save(update_fields=["management_document_url", "version", "updated_at"])
    sync_management_work(project)
    record_business_operation(
        actor=actor,
        action="project.startup_link",
        object_type="project",
        object_id=project.pk,
        before={"evidence": {"kind": "MANAGEMENT", "submitted": not created}},
        after={"evidence": {"kind": "MANAGEMENT", "submitted": True}},
        reason="提交启动资料",
    )


def submit_project_startup_link(actor, project_id, data):
    data = validated(StartupLinkInput, data)
    url = data["url"].strip()
    key = data["idempotency_key"].strip()
    if not url or not key:
        raise HttpError(422, "请填写有效链接和请求标识")
    if not valid_management_url(url):
        raise HttpError(422, "请填写有效管理文档链接")
    digest = hashlib.sha256(
        json.dumps({"kind": data["kind"], "url": url}, sort_keys=True).encode()
    ).hexdigest()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        raise PermissionDenied
    with transaction.atomic():
        project = project_for_actor(actor, project_id, lock=True, include_members=True)
        if data["kind"] == "OUTPUT":
            from .output_sources import output_allowed

            if not output_allowed(actor, project, write=True):
                raise PermissionDenied
        elif not _can_submit(actor, project):
            if not _management_permission(actor, project):
                raise PermissionDenied
            raise HttpError(409, "当前项目不允许提交启动资料")
        command = ProjectFlowCommand.objects.filter(
            project=project, actor=actor, operation="STARTUP_LINK", key=key
        ).first()
        if command:
            if command.payload_hash != digest:
                raise HttpError(409, "请求标识已用于其他资料，请刷新重试")
        else:
            if data["kind"] == "OUTPUT":
                raise HttpError(422, "请通过产出表配置选择子表、校验字段并保存来源")
            check_version(project, data["version"])
            persist_management_link(actor, project, url)
            ProjectFlowCommand.objects.create(
                project=project, actor=actor, operation="STARTUP_LINK", key=key, payload_hash=digest
            )
        if not command and project.flow_revision == 7 and project.status == "WAITING_START":
            reset_project_startup_event(project, actor)
            enqueue_project_startup(project.pk)
    # Post-start maintenance must not replay startup events or quote notifications.
    if project.status == "WAITING_START":
        _advance(project.pk)
    project.refresh_from_db()
    return _projection(actor, project)
