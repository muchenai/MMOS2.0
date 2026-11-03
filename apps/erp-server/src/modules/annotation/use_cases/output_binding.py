"""One effective binding for startup conditions, documents and work evidence."""

from ..models import ProjectOutputConfiguration
from ..models.project_flow import ProjectFlowEvent, ProjectStartupLink


def validated_output_configurations():
    return ProjectOutputConfiguration.objects.filter(
        source_status="CONFIGURED", validated_at__isnull=False
    ).exclude(logical_source_id="")


def effective_output(project):
    return validated_output_configurations().filter(project=project).first()


def output_link_projection(project, historical=None):
    config = ProjectOutputConfiguration.objects.filter(project=project).first()
    if config and not (config.version == 0 and config.source_status == "UNCONFIGURED"):
        return dict(
            url=config.table_url,
            submitted_by_id=config.updated_by_id,
            submitted_at=config.validated_at,
            validated=bool(effective_output(project)),
            source_kind=config.kind,
            file_name=config.file_name,
            source_version=config.version,
        )
    if historical:
        return dict(
            url=historical.url,
            submitted_by_id=historical.submitted_by_id,
            submitted_at=historical.submitted_at,
            validated=False,
            source_kind="HISTORICAL",
            file_name="",
            source_version=0,
        )
    return None


def publish_output_binding(actor, project, config):
    """Caller holds project lock and commits this alongside the validated config."""
    from ..models import ProjectTrial
    from .project_startup import enqueue_project_startup
    from .project_work_items import ensure_startup_work_items
    from .trial_output import ensure_output_repair_work, ensure_trial_output_work

    for trial in ProjectTrial.objects.filter(project=project, status="IN_PROGRESS", result=""):
        ensure_trial_output_work(trial)
    ensure_output_repair_work(project)

    if config.source_status == "CONFIGURED" and config.validated_at:
        ProjectStartupLink.objects.update_or_create(
            project=project,
            kind="OUTPUT",
            defaults=dict(
                url=config.table_url, submitted_by=actor, submitted_at=config.validated_at
            ),
        )
    if project.flow_revision != 7 or project.status != "WAITING_START":
        return
    if project.pm_id:
        ensure_startup_work_items(project)
    ProjectFlowEvent.objects.update_or_create(
        source_key=f"startup:{project.pk}",
        defaults=dict(
            project=project,
            actor=actor,
            kind="STARTUP",
            status="PENDING",
            attempts=0,
            processed_at=None,
            error_code="",
        ),
    )
    enqueue_project_startup(project.pk)


def output_work_evidence(config):
    return dict(
        configuration_id=config.pk,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
    )
