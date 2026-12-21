"""Destructive changes require frozen-source whole-table evidence and current configuration."""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from ..models import (
    Project,
    ProjectOutputConfiguration,
    ProjectOutputDeletionLog,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from .output_normalization import project_name_identity
from .output_sync import authorize, source_current
from .output_trial_scope import is_trial_project


def verify_output_source_deletions(job_id):
    with transaction.atomic():
        initial = ProjectOutputSyncJob.objects.get(pk=job_id)
        project = Project.objects.select_for_update(no_key=True).get(pk=initial.project_id)
        job = (
            ProjectOutputSyncJob.objects.select_for_update(of=("self",))
            .select_related("actor")
            .get(pk=job_id)
        )
        if job.deletion_status == "VERIFIED":
            return {"deleted_count": job.deleted_count, "deletion_status": job.deletion_status}
        config = ProjectOutputConfiguration.objects.filter(project_id=job.project_id).first()
        evidence = job.deletion_evidence
        eligible = bool(
            (
                job.status in {"SUCCEEDED", "PARTIAL"}
                or (
                    job.status == "FAILED"
                    and job.error_code == "row_errors"
                    and evidence.get("kind") == "BASE"
                )
            )
            and source_current(job, config)
            and evidence.get("trial_only", False) == is_trial_project(project)
            and evidence.get("valid")
            and evidence.get("complete")
            and evidence.get("kind") != "FILE"
            and evidence.get("scope") in {"SOURCE", "ORIGINAL_TABLE"}
            and (
                "project_name" not in evidence
                or evidence["project_name"] == project_name_identity(project.project_name)
            )
        )
        try:
            authorize(job)
        except PermissionDenied:
            eligible = False
        if not eligible:
            job.deletion_status = "PENDING_VERIFICATION"
            job.save(update_fields=["deletion_status"])
            return {"deleted_count": job.deleted_count, "deletion_status": job.deletion_status}
        from django.db.models import Q

        base_facts = ProjectOutputFact.objects.filter(
            project_id=job.project_id,
            logical_source_id=job.logical_source_id,
            last_job__requested_at__lte=job.requested_at,
        )
        if evidence["kind"] == "BASE":
            moved_out = evidence.get("moved_out_keys") or []
            facts = base_facts.filter(
                Q(
                    work_date__range=(job.date_from, job.date_to),
                    source_record_key__in=evidence["absent_keys"],
                )
                | Q(source_record_key__in=moved_out)
            )
        else:
            facts = base_facts.filter(work_date__range=(job.date_from, job.date_to)).exclude(
                source_record_key__in=evidence["keys"]
            )
        if evidence.get("trial_only"):
            facts = facts.filter(work_type="试标")
        count = facts.count()
        if count:
            keys = list(facts.values_list("source_record_key", flat=True))
            ProjectOutputError.objects.filter(
                job__project_id=job.project_id,
                job__logical_source_id=job.logical_source_id,
                source_record_key__in=keys,
            ).delete()
            from .personnel_reconciliation import capture_withdrawals

            capture_withdrawals(facts.select_related("person", "last_job"), job, "WITHDRAWN")
            facts.delete()
            ProjectOutputDeletionLog.objects.create(
                project_id=job.project_id,
                job=job,
                actor_id=job.actor_id,
                logical_source_id=job.logical_source_id,
                source_version=job.source_version,
                count=count,
                reason="confirmed_source_absence",
            )
        job.deleted_count += count
        job.deletion_status = (
            "PENDING_VERIFICATION" if evidence.get("unresolved_keys") else "VERIFIED"
        )
        job.save(update_fields=["deleted_count", "deletion_status"])
        if job.deletion_status == "VERIFIED":
            from .external_inactivity import end_inactive_external_members

            end_inactive_external_members(project, job)
        return {"deleted_count": job.deleted_count, "deletion_status": job.deletion_status}
