"""One command publishes edited documents together after external source validation."""

import hashlib
import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from ninja.errors import HttpError

from erp_server.business import validated

from ..models.project_flow import ProjectFlowCommand, ProjectFlowEvent
from ..startup_schemas import StartupDocumentsInput
from .access import check_version, project_for_actor
from .output_sources import output_allowed, save_output_source
from .project_startup import (
    _advance,
    _can_submit,
    _projection,
    enqueue_project_startup,
    persist_management_link,
)
from .project_work_items import valid_management_url


class _CompletedReplay(HttpError):
    """Internal transaction exit; caught by this command, never returned as an error."""

    def __init__(self):
        super().__init__(409, "该次保存已经完成")


def submit_project_startup_documents(actor, project_id, data):
    data = validated(StartupDocumentsInput, data)
    management = data["management_url"]
    if management is not None:
        management = management.strip()
        if not valid_management_url(management):
            raise HttpError(422, "请填写有效管理文档链接")
    output = data["output"]
    if management is None and output is None:
        raise HttpError(422, "没有需要保存的资料")
    if output and output["kind"] == "FEISHU" and not output["table_url"].strip():
        raise HttpError(422, "请填写产出表链接；停用来源请使用独立配置入口")
    key = data["idempotency_key"].strip()
    if not key:
        raise HttpError(422, "缺少请求标识")
    digest = hashlib.sha256(
        json.dumps(
            {"management_url": management, "output": output},
            sort_keys=True,
            cls=DjangoJSONEncoder,
        ).encode()
    ).hexdigest()
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None or actor.is_integration_principal:
        raise PermissionDenied

    def authorize(project):
        actor.refresh_from_db(fields=["is_active", "is_integration_principal"])
        if not actor.is_active or actor.is_integration_principal:
            raise PermissionDenied
        # Check present-day read and changed-field write scope, including on replay.
        project_for_actor(actor, project.pk, include_members=True)
        if management is not None and not _can_submit(actor, project):
            raise PermissionDenied
        if output is not None and not output_allowed(actor, project, write=True):
            raise PermissionDenied

    def existing(project):
        command = ProjectFlowCommand.objects.filter(
            project=project,
            actor=actor,
            operation="STARTUP_DOCUMENTS",
            key=key,
        ).first()
        if command and command.payload_hash != digest:
            raise HttpError(409, "请求标识已用于其他资料，请重新确认后保存")
        return command

    def project_for_update():
        # Preserve the original write-side lock order: authority, then project.
        project = project_for_actor(actor, project_id, lock=True, no_key=True, include_members=True)
        authorize(project)
        if existing(project):
            raise _CompletedReplay()
        check_version(project, data["version"])
        return project

    def persist(project):
        if management is not None:
            persist_management_link(actor, project, management)
        ProjectFlowCommand.objects.create(
            project=project,
            actor=actor,
            operation="STARTUP_DOCUMENTS",
            key=key,
            payload_hash=digest,
        )

    with transaction.atomic():
        project = project_for_actor(actor, project_id, lock=True, include_members=True)
        authorize(project)
        if existing(project):
            return _projection(actor, project)
        check_version(project, data["version"])
        if output is None:
            persist(project)
            if project.flow_revision == 7 and project.status == "WAITING_START":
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
    if output is not None:
        # The source service reserves a lease, performs IO without locks and invokes
        # these callbacks within its final transaction. Failure rolls back both facts.
        try:
            save_output_source(
                actor,
                project_id,
                output,
                _project_for_update=project_for_update,
                _before_publish=persist,
            )
        except _CompletedReplay:
            project.refresh_from_db()
            return _projection(actor, project)
    if project.status == "WAITING_START":
        _advance(project_id)
    project.refresh_from_db()
    return _projection(actor, project)
