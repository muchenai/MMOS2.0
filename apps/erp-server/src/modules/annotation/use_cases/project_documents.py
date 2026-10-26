"""Keep configured output and startup evidence in the same business transaction."""

from django.db import transaction
from django.utils import timezone

from ..models.project_flow import ProjectFlowEvent, ProjectStartupLink, ProjectWorkItem
from .project_startup import _advance


def sync_output_startup_evidence(actor, project, configuration):
    if project.flow_revision != 7:
        return
    ready = (
        configuration.kind == "FEISHU"
        and configuration.source_status == "CONFIGURED"
        and configuration.validated_at
        and configuration.table_url
    )
    if ready:
        ProjectStartupLink.objects.update_or_create(
            project=project,
            kind="OUTPUT",
            defaults={
                "url": configuration.table_url,
                "submitted_by": actor,
                "submitted_at": timezone.now(),
            },
        )
    else:
        ProjectStartupLink.objects.filter(project=project, kind="OUTPUT").delete()
        if project.status == "WAITING_START":
            ProjectWorkItem.objects.filter(source_key=f"startup:{project.pk}:OUTPUT").update(
                status="OPEN", completed_at=None, evidence={}
            )
    if project.status == "WAITING_START":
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
        transaction.on_commit(lambda: _advance(project.pk), robust=True)
