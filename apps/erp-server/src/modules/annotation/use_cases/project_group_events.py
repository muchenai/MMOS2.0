"""Project creation evidence and durable group delivery."""

import logging

from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from ..models import ProjectGroupApprovalEvent, SubprojectApprovalEvent
from ..project_roles import MULTI_ROLES, role_ids


def capture_group_submission(application, actor):
    from modules.integration.services import capture_project_group_audience

    try:
        with transaction.atomic():
            return capture_project_group_audience(
                actor=actor,
                include_initiator=not application.initiation_source,
                pm_id=application.responsible_pm_id,
                roles={
                    **{
                        f"{role}:{pk}": pk
                        for role in MULTI_ROLES
                        for pk in role_ids(application.snapshot, role)
                    },
                    **{
                        role: application.snapshot.get(role + "_id")
                        for role in ("deputy_pm", "mentor_pm")
                    },
                },
                customer_name=application.snapshot.get("customer_name", ""),
                project_name=application.snapshot.get("project_name", ""),
                main_project_name=application.parent.project_name if application.parent_id else "",
            )
    except Exception:
        # Integrations must not make a valid ERP submission fail. No exception
        # payload is persisted/logged: it can contain identity or credential data.
        return {"schema": 1, "error": "snapshot_capture_failed", "members": []}


def event_snapshot(application, project):
    submissions = application.details.get("submissions", [])
    frozen = submissions[-1].get("group_audience") if submissions else None
    return {
        "group_feature": 1,
        "application_id": application.pk,
        "approval_round": len(submissions),
        "project_id": project.pk,
        "project_code": project.project_code,
        "audience": frozen or {"error": "snapshot_missing"},
    }


def emit_effective_group_event(application, actor):
    """Freeze the final personnel. Direct creation has no review round."""
    project = application.project
    if not application.snapshot["auto_create_feishu_group"]:
        application.details["group_decision"] = "已取消自动建群"
        return
    number = len(application.details.get("submissions", []))
    snapshot = {
        **event_snapshot(application, project),
        "audience": capture_group_submission(application, actor),
        "initiation_method": application.details["initiation"]["method"],
    }
    event_data = dict(application=application, project=project, actor=actor, snapshot=snapshot)
    if application.project_type == "SUBPROJECT":
        event = SubprojectApprovalEvent.objects.create(
            **event_data,
            quote_id=application.details.get("confirmed_quote_id"),
        )
    else:
        event = ProjectGroupApprovalEvent.objects.create(**event_data, approval_round=number)
    application.details["approval_event_id"] = str(event.pk)
    application.details["group_decision"] = "自动建群"
    queue_group_event(application.project_type, application.pk, number)


def emit_ordinary_group_event(application, project, actor):
    event = ProjectGroupApprovalEvent.objects.create(
        application=application,
        project=project,
        actor=actor,
        approval_round=len(application.details.get("submissions", [])),
        snapshot=event_snapshot(application, project),
    )
    queue_group_event("ORDINARY", application.pk, event.approval_round)
    return event


def queue_group_event(kind, application_id, approval_round):
    from ..services import publish_project_group_approval

    def deliver():
        try:
            publish_project_group_approval(kind, application_id, approval_round)
        except Exception:
            logging.getLogger(__name__).warning(
                "Project group event delivery deferred application=%s", application_id
            )

    transaction.on_commit(deliver, robust=True)


def project_group_approval_proof(kind, application_id, approval_round):
    if kind not in {"ORDINARY", "SUBPROJECT"}:
        raise HttpError(409, "不存在有效建群审核事件")
    model = ProjectGroupApprovalEvent if kind == "ORDINARY" else SubprojectApprovalEvent
    event = (
        model.objects.filter(application_id=application_id)
        .select_related("application", "project")
        .first()
    )
    if not event or event.snapshot.get("group_feature") != 1:
        raise HttpError(409, "不存在有效建群审核事件")
    app = event.application
    if (
        event.snapshot.get("application_id") != app.pk
        or event.snapshot.get("project_id") != event.project_id
        or event.project.project_type != kind
        or app.project_type != kind
        or app.status != "APPROVED"
        or app.project_id != event.project_id
        or event.snapshot.get("approval_round") != approval_round
    ):
        raise HttpError(409, "建群审核事件不匹配")
    initiation = app.details.get("initiation", {})
    if (
        app.initiation_source
        and app.details.get("initiation_entry") == "PMO"
        and initiation.get("method") == event.snapshot.get("initiation_method") == "DIRECT"
        and initiation.get("basis")
        and initiation.get("actor_id") == event.actor_id == app.actor_id
        and app.snapshot.get("auto_create_feishu_group") is True
        and approval_round == 0
    ):
        return {"event_id": str(event.pk), **event.snapshot}
    if initiation.get("method") != "REVIEW" or event.actor_id == app.actor_id:
        raise HttpError(409, "建群审核事件不匹配")
    review = app.details.get("last_review", {})
    if (
        review.get("decision") != "APPROVED"
        or review.get("reviewer_id") != event.actor_id
        or review.get("round") != approval_round
    ):
        raise HttpError(409, "建群审核事件不匹配")
    return {"event_id": str(event.pk), **event.snapshot}


def publish_project_group_approval(kind, application_id, approval_round):
    from modules.integration.services import schedule_project_group_creation

    proof = project_group_approval_proof(kind, application_id, approval_round)
    model = ProjectGroupApprovalEvent if kind == "ORDINARY" else SubprojectApprovalEvent
    with transaction.atomic():
        event = model.objects.select_for_update().get(pk=proof["event_id"])
        if event.group_delivered_at or event.group_delivery_attempts >= 3:
            return None
        event.group_delivery_attempts += 1
        event.group_delivery_last_at = timezone.now()
        event.save(update_fields=["group_delivery_attempts", "group_delivery_last_at"])
    result = schedule_project_group_creation(kind, application_id, approval_round, proof)
    model.objects.filter(pk=event.pk).update(group_delivered_at=timezone.now())
    return result


def project_group_approval_candidates(*, limit=100):
    # Only explicit feature events; never scan old approved applications.
    rows = []
    for kind, model in (
        ("ORDINARY", ProjectGroupApprovalEvent),
        ("SUBPROJECT", SubprojectApprovalEvent),
    ):
        for event in (
            model.objects.filter(
                snapshot__group_feature=1,
                group_delivery_attempts__lt=3,
                group_delivered_at__isnull=True,
            )
            .exclude(project__projectgrouprequest__isnull=False)
            .order_by("created_at")[:limit]
        ):
            rows.append((kind, event.application_id, event.snapshot["approval_round"]))
    return rows[:limit]


def authorize_project_group_read(actor, project_id):
    from .access import project_for_actor

    project_for_actor(actor, project_id)


def project_group_undelivered_result(project_id):
    from ..models import ProjectInitiationRequest

    if ProjectInitiationRequest.objects.filter(
        project_id=project_id, details__group_decision="已取消自动建群"
    ).exists():
        return {
            "request_id": None,
            "state": None,
            "group_name": "",
            "chat_id": "",
            "reason": "已取消自动建群",
            "member_count": 0,
            "verified_member_count": 0,
            "owner_name": "",
        }
    for model in (ProjectGroupApprovalEvent, SubprojectApprovalEvent):
        event = model.objects.filter(project_id=project_id, snapshot__group_feature=1).first()
        if event:
            audience = event.snapshot.get("audience", {})
            parts = [
                audience.get("customer_name"),
                audience.get("main_project_name") or audience.get("project_name"),
                event.snapshot.get("project_code"),
            ]
            return {
                "request_id": None,
                "state": "FAILED" if event.group_delivery_attempts >= 3 else "PENDING",
                "group_name": " · ".join(parts)
                if all(isinstance(p, str) and p.strip() for p in parts)
                else "",
                "chat_id": "",
                "reason": "审核事件投递失败，尚未发起建群"
                if event.group_delivery_attempts >= 3
                else "审核已通过，等待建群任务投递",
                "member_count": len(audience.get("members", [])),
                "verified_member_count": 0,
                "owner_name": "",
            }
    return None
