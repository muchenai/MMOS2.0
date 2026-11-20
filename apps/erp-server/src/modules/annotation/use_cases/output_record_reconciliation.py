"""Replace a present multiline group atomically; never infer whole-source deletion."""

from collections import defaultdict

from modules.integration import services as integration

from ..models import ProjectOutputConfiguration, ProjectOutputDeletionLog, ProjectOutputFact


def reconcile_multiline_records(job, snapshot, valid, errors, evidence):
    """Called inside the fenced publication transaction, before inserting new facts.

    The old singleton key may coexist only in history, never in current totals.
    Missing groups and unrelated projects remain subject to the separate deletion
    proof flow. Calculated/partial source reads are not replacement evidence.
    """
    if evidence["kind"] == "BASE":
        return
    groups = defaultdict(set)
    source_groups = set()
    source_keys = set()
    for _, _, key, fields in valid:
        source_groups.add(fields["business_key"])
        source_keys.add(key)
        if job.date_from <= fields["work_date"] <= job.date_to:
            groups[fields["business_key"]].add(key)
    if not groups:
        return
    all_existing = list(
        ProjectOutputFact.objects.filter(
            project_id=job.project_id,
            logical_source_id=job.logical_source_id,
        )
        .select_related("last_job", "external_identity")
        .order_by("pk")
    )
    multiline = {key for key, keys in groups.items() if any(k.startswith("m2:") for k in keys)}
    has_new_multiline = bool(multiline)
    # A date edit must not add new facts while leaving the old date outside the
    # requested window. Never delete outside that window: ask for a wider sync.
    if any(
        not job.date_from <= row.work_date <= job.date_to
        and (
            row.source_record_key.startswith("m2:")
            and row.source_record_key not in source_keys
            or has_new_multiline
            and row.business_key not in source_groups
        )
        for row in all_existing
    ):
        raise integration.ProjectTableSourceError("row_reconciliation_unverified")
    existing = [row for row in all_existing if job.date_from <= row.work_date <= job.date_to]
    multiline.update(r.business_key for r in existing if r.source_record_key.startswith("m2:"))
    retired = [
        row
        for row in existing
        if (row.business_key in multiline or has_new_multiline and row.business_key not in groups)
        and row.source_record_key not in groups.get(row.business_key, set())
    ]
    if not retired:
        return
    # Content fingerprints cannot identify a natural person after a selected-fact
    # split. Never retire its explicit binding and silently use the source default.
    if any(
        row.external_identity_id
        and row.external_subject_id
        and row.external_subject_id != row.external_identity.external_subject_id
        for row in retired
    ):
        raise integration.ProjectTableSourceError("external_identity_reconciliation_required")
    config = ProjectOutputConfiguration.objects.filter(project_id=job.project_id).first()
    if (
        errors
        or not snapshot.deletion_verified
        or snapshot.scope != "SOURCE"
        or snapshot.read_mode != "STANDARD"
        # A disappearing group (e.g. date/person edit) still needs the original
        # whole-source absence proof; project filtering alone cannot prove it.
        or any(row.business_key not in groups for row in retired)
        and not evidence.get("valid")
        # Missing columns are not explicit blanks. Fingerprint reconciliation
        # cannot reliably associate those rows, so keep the last safe snapshot.
        or any(
            row.normalized_fields.get(column) not in (None, "")
            for row in retired
            for column in snapshot.missing_columns
        )
        or not config
        or config.source_status != "CONFIGURED"
        or config.version != job.source_version
        or config.logical_source_id != job.logical_source_id
        or config.locator != job.frozen_source.get("locator")
        or any(row.last_job.requested_at > job.requested_at for row in existing)
    ):
        raise integration.ProjectTableSourceError("row_reconciliation_unverified")
    # Keep source/version/revision evidence even though retired facts no longer
    # contribute to current queries. This payload is not emitted to application logs.
    evidence["replaced_records"] = [
        {
            "id": row.pk,
            "source_record_key": row.source_record_key,
            "business_key": row.business_key,
            "last_job_id": row.last_job_id,
            "source_version": row.source_version,
            "external_subject_id": row.external_subject_id,
            "external_identity_id": row.external_identity_id,
            "normalized_fields": row.normalized_fields,
            "revisions": list(row.revisions.order_by("pk").values("job_id", "before", "after")),
        }
        for row in retired
    ]
    from .personnel_reconciliation import capture_withdrawals

    capture_withdrawals(retired, job, "REPLACED")
    ProjectOutputFact.objects.filter(pk__in=[row.pk for row in retired]).delete()
    ProjectOutputDeletionLog.objects.create(
        project_id=job.project_id,
        job=job,
        actor_id=job.actor_id,
        logical_source_id=job.logical_source_id,
        source_version=job.source_version,
        count=len(retired),
        reason="verified_multiline_replacement",
    )
    job.deleted_count += len(retired)
