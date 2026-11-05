"""Private file projection and download with current project authorization."""

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import ProjectIncentiveAttachment, ProjectIncentiveJob, ProjectIncentiveSource
from .file_locations import get_file_storage
from .file_previews import inspect_preview, preview_response


def sync_summary(source_id, instance_code, generation=None):
    job = ProjectIncentiveJob.objects.filter(
        source_id=source_id,
        instance_code=instance_code,
        generation=generation
        if generation is not None
        else ProjectIncentiveSource.objects.filter(pk=source_id).values("generation")[:1],
    ).first()
    return _summary(job)


def sync_summaries(identities):
    if not identities:
        return {}
    query = Q(pk__in=[])
    for source_id, generation, instance_code in identities:
        query |= Q(source_id=source_id, generation=generation, instance_code=instance_code)
    jobs = {
        (job.source_id, job.generation, job.instance_code): job
        for job in ProjectIncentiveJob.objects.filter(query)
    }
    return {identity: _summary(jobs.get(identity)) for identity in identities}


def _summary(job):
    if job is None:
        return {"sync_status": "PENDING", "sync_reason": "等待来源核验"}
    if job.error_code == "attachment_partial":
        return {"sync_status": "PARTIAL", "sync_reason": "部分附件未归档，请检查同步任务"}
    if job.state == "FAILED":
        return {"sync_status": "FAILED", "sync_reason": "来源读取失败，保留此前资料"}
    if job.state == "SUCCEEDED":
        return {"sync_status": "COMPLETE", "sync_reason": ""}
    return {"sync_status": "PENDING", "sync_reason": "等待同步或恢复"}


def _rows(identity):
    source = ProjectIncentiveSource.objects.filter(
        pk=identity["source_id"],
        app_id=identity["app_id"],
        tenant_key=identity["tenant_key"],
        approval_code=identity["approval_code"],
        company_id=identity["company_id"],
    ).first()
    if source is None:
        raise HttpError(409, "project_incentive_source_changed")
    return ProjectIncentiveAttachment.objects.filter(
        source=source,
        generation=identity["generation"],
        instance_code=identity["instance_code"],
        current=True,
    )


def attachment_metadata(actor, plan_id):
    from modules.annotation.services import authorize_project_incentive_attachment

    identity = authorize_project_incentive_attachment(actor, plan_id)
    rows = _rows(identity)
    try:
        authorize_project_incentive_attachment(actor, plan_id, sensitive=True)
    except PermissionDenied:
        rows = rows.filter(group="rules")
    return [
        {
            "id": row.pk,
            "group": row.group,
            "name": row.name,
            "size": row.size,
            "status": row.status,
            "download_url": (
                f"/api/v1/integrations/project-incentives/plans/{plan_id}/attachments/{row.pk}"
            )
            if row.status == "READY"
            else None,
        }
        for row in rows.order_by("group", "pk")
    ]


def _authorized_attachment(actor, plan_id, attachment_id):
    from modules.annotation.services import authorize_project_incentive_attachment

    identity = authorize_project_incentive_attachment(actor, plan_id)
    row = _rows(identity).filter(pk=attachment_id).first()
    if row is None:
        raise HttpError(404, "project_incentive_attachment_not_found")
    if row.group != "rules":
        authorize_project_incentive_attachment(actor, plan_id, sensitive=True)
    if row.status != "READY" or not row.storage_key:
        raise HttpError(409, "project_incentive_attachment_unavailable")
    return identity, row


def _recheck(actor, plan_id, identity, row):
    from modules.annotation.services import authorize_project_incentive_attachment

    current_identity = authorize_project_incentive_attachment(
        actor, plan_id, sensitive=row.group != "rules"
    )
    if (
        current_identity != identity
        or not _rows(current_identity)
        .filter(
            pk=row.pk,
            status="READY",
            checksum=row.checksum,
            storage_key=row.storage_key,
            size=row.size,
            storage_backend=row.storage_backend,
            storage_location=row.storage_location,
            group=row.group,
            name=row.name,
        )
        .exists()
    ):
        raise HttpError(409, "project_incentive_attachment_changed")


def _open(row):
    try:
        return get_file_storage(row).open(row.storage_key, "rb")
    except Exception:
        raise HttpError(409, "project_incentive_attachment_unavailable") from None


def _preview(actor, plan_id, attachment_id):
    identity, row = _authorized_attachment(actor, plan_id, attachment_id)
    with _open(row) as stream:
        data, info = inspect_preview(stream, name=row.name, size=row.size)
    _recheck(actor, plan_id, identity, row)
    return row, data, info


def _audit_preview(actor, plan_id, row, action):
    record_business_operation(
        actor=actor,
        action=action,
        object_type="project_incentive_attachment",
        object_id=row.pk,
        after={"plan_id": plan_id, "group": row.group, "size": row.size},
    )


def attachment_info(actor, plan_id, attachment_id):
    row, _data, info = _preview(actor, plan_id, attachment_id)
    _audit_preview(actor, plan_id, row, "file.info_read")
    return info


def download_file(actor, plan_id, attachment_id, *, preview=False):
    if preview:
        row, data, info = _preview(actor, plan_id, attachment_id)
        response = preview_response(data, info)
        _audit_preview(actor, plan_id, row, "file.previewed")
        return response
    identity, row = _authorized_attachment(actor, plan_id, attachment_id)
    stream = _open(row)
    try:
        _recheck(actor, plan_id, identity, row)
    except Exception:
        stream.close()
        raise
    response = FileResponse(
        stream, as_attachment=True, filename=row.name, content_type="application/octet-stream"
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
