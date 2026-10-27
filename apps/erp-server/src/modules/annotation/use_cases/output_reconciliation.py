"""Read-only historical preflight. No Feishu calls, backfill, grants or project updates."""

from modules.integration import services as integration

from ..models import Project, ProjectOutputConfiguration
from ..models.project_flow import ProjectStartupLink


def _reference(url):
    try:
        return integration.project_table_source_reference(url)
    except integration.ProjectTableSourceError:
        return None


def reconcile_output_sources():
    configs = {row.project_id: row for row in ProjectOutputConfiguration.objects.all()}
    links = {row.project_id: row for row in ProjectStartupLink.objects.filter(kind="OUTPUT")}
    items = []
    for project in Project.objects.filter(pk__in=set(configs) | set(links)).order_by("pk"):
        config, link = configs.get(project.pk), links.get(project.pk)
        case = "CONFIG_ONLY" if not link else "STARTUP_ONLY" if not config else "CONFLICT"
        if config and link:
            if config.kind == "FILE":
                same = not link.url and bool(config.file_id)
            else:
                same = config.table_url == link.url or bool(
                    _reference(config.table_url)
                    and _reference(config.table_url) == _reference(link.url)
                )
            if same:
                case = "SAME_BINDING"
        missing = bool(
            link
            and link.url
            and not _reference(link.url)
            or config
            and config.kind == "FEISHU"
            and config.table_url
            and not _reference(config.table_url)
        )
        items.append(
            dict(
                project_id=project.pk,
                project_code=project.project_code,
                project_status=project.status,
                classification="MISSING_SELECTION" if missing else case,
                binding_case=case,
                source_status=config.source_status if config else "UNCONFIGURED",
                source_version=config.version if config else 0,
            )
        )
    return dict(count=len(items), items=items, applied=False)
