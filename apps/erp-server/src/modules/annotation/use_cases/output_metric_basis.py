"""Metric-only configuration; never changes collection versions or queues."""

from django.db import transaction
from ninja.errors import HttpError

from ..models import ProjectOutputConfiguration, ProjectOutputConfigurationEvent
from .output_sources import _result, output_project


@transaction.atomic
def update_output_metric_basis(actor, project_id, data):
    project = output_project(actor, project_id, write=True, lock=True)
    row = ProjectOutputConfiguration.objects.filter(project=project).first()
    if row is None:
        raise HttpError(409, "请先保存产出来源")
    if row.metric_version != data["version"]:
        raise HttpError(409, "统计口径已更新，请刷新后重试")
    basis = data["quantity_basis"]
    if basis not in {"OUTPUT", "EFFECTIVE"}:
        raise HttpError(422, "产量统计口径无效")
    if row.quantity_basis != basis:
        before = {"quantity_basis": row.quantity_basis, "metric_version": row.metric_version}
        row.quantity_basis = basis
        row.metric_version += 1
        row.updated_by = actor
        row.save(update_fields=["quantity_basis", "metric_version", "updated_by", "updated_at"])
        ProjectOutputConfigurationEvent.objects.create(
            configuration=row,
            actor=actor,
            source_version=row.version,
            before_url=row.table_url,
            after_url=row.table_url,
            before_state=before,
            after_state={
                "quantity_basis": row.quantity_basis,
                "metric_version": row.metric_version,
            },
        )
    return _result(actor, project, row)
