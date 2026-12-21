"""Lease a durable job, read outside locks, then atomically publish source facts."""

from dataclasses import replace
from datetime import date, timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from modules.integration import services as integration
from modules.integration.models import FileObject

from ..models import (
    Project,
    ProjectOutputConfiguration,
    ProjectOutputError,
    ProjectOutputFact,
    ProjectOutputRevision,
    ProjectOutputSyncJob,
)
from .output_access import output_fact_project
from .output_diagnostics import empty_diagnostics, row_diagnostics, summarize_rows
from .output_mapping import map_snapshot
from .output_normalization import (
    error_record_key,
    has_project_rows,
    json_value,
    prepare,
    project_name_identity,
)
from .output_source_validation import validate_output_snapshot
from .output_trial_scope import is_trial_project
from .output_type_rejections import TYPE_REJECTION_CODES

TERMINAL = {"SUCCEEDED", "PARTIAL", "FAILED", "REJECTED", "CANCELED"}
LEASE_SECONDS = 600
MAX_ATTEMPTS = 4
RETRYABLE_ERRORS = frozenset(
    {"feishu_unavailable", "feishu_rate_limited", "sync_failed", "calculated_source_changed"}
)
SAFE_SOURCE_ERRORS = frozenset(
    {
        "permission_denied",
        "source_permission_denied",
        "feishu_unavailable",
        "feishu_app_not_configured",
        "feishu_credentials_invalid",
        "feishu_rate_limited",
        "feishu_rejected",
        "upstream_invalid",
        "file_unavailable",
        "sheet_not_found",
        "table_not_found",
        "view_not_found",
        "unsupported_source",
        "invalid_headers",
        "output_headers_not_found",
        "ambiguous_output_headers",
        "empty_output_file",
        "invalid_field_mapping",
        "source_too_large",
        "incomplete_pagination",
        "invalid_record_batch",
        "worksheet_not_found",
        "worksheet_selection_required",
        "invalid_output_headers",
        "missing_project_name_column",
        "project_name_not_found",
        "project_name_changed",
        "missing_work_type_column",
        "project_output_scope_changed",
        "unsupported_source_formula",
        "source_formula_not_expanded",
        "calculated_source_incomplete",
        "calculated_source_changed",
        "row_reconciliation_unverified",
        "external_identity_reconciliation_required",
    }
)


def result(job):
    return {
        k: getattr(job, k)
        for k in (
            "processed_count",
            "error_count",
            "updated_count",
            "deleted_count",
            "status",
            "error_code",
            "deletion_status",
        )
    }


def source_current(job, config):
    return bool(
        config
        and config.source_status == "CONFIGURED"
        and config.version == job.source_version
        and config.logical_source_id == job.logical_source_id
    )


def authorize(job):
    if job.actor_id:
        output_fact_project(job.actor, job.project_id, sync=True)
    elif job.trigger != "SCHEDULED":
        raise PermissionDenied
    from .output_requests import authorize_execution

    authorize_execution(job)


def read_source(job, *, original=False):
    source = job.frozen_source
    if source["kind"] == "FILE":
        file = FileObject.objects.filter(
            pk=source["file_id"],
            project_id=job.project_id,
            checksum=source["file_checksum"],
            purpose="OUTPUT",
            status="READY",
        ).first()
        if not file:
            raise integration.ProjectTableSourceError("file_unavailable")
        snapshot = integration.inspect_project_output_file(
            file.storage_key,
            file.original_name,
            sheet_name=source["sheet_name"],
            field_mapping=source.get("field_mapping", {}),
            file_id=file.pk,
        )
    else:
        snapshot = integration.read_project_table_source(
            integration.ProjectTableLocator(**source["locator"]),
            original_table=original,
            field_mapping=source.get("field_mapping", {}),
        )
    return snapshot


def record_schema(job, token, **evidence):
    """Fence evidence exactly like fact publication; old workers cannot replace it."""
    attempts = [dict(item) for item in job.schema_attempts]
    attempts[-1].update(evidence)
    accepted = ProjectOutputSyncJob.objects.filter(
        pk=job.pk,
        status="RUNNING",
        lease_token=token,
        lease_expires_at__gt=timezone.now(),
        version=job.version,
    ).update(
        schema_attempts=attempts,
        diagnostics={**job.diagnostics, **evidence.get("diagnostics", {})},
    )
    if not accepted:
        return False
    job.schema_attempts = attempts
    job.diagnostics = {**job.diagnostics, **evidence.get("diagnostics", {})}
    return True


def fail(job_id, token, code, *, expected_version):
    with transaction.atomic():
        initial = ProjectOutputSyncJob.objects.get(pk=job_id)
        Project.objects.select_for_update().get(pk=initial.project_id)
        job = ProjectOutputSyncJob.objects.select_for_update().get(pk=job_id)
        if (
            job.status != "RUNNING"
            or job.lease_token != token
            or job.version != expected_version
            or not job.lease_expires_at
            or job.lease_expires_at <= timezone.now()
        ):
            return result(job)
        retry = (
            code in RETRYABLE_ERRORS
            and job.attempt < MAX_ATTEMPTS
            and job.dispatch_attempt < MAX_ATTEMPTS
        )
        # Decide retry before releasing the project's unique active reservation.
        job.status = "QUEUED" if retry else "FAILED"
        job.error_code = code
        job.finished_at = None if retry else timezone.now()
        job.lease_token = ""
        job.lease_expires_at = None
        job.version += 1
        if job.schema_attempts:
            job.schema_attempts[-1].update(error_code=code)
            if job.schema_attempts[-1]["status"] != "VALIDATED":
                job.schema_attempts[-1]["status"] = "FAILED"
        job.save(
            update_fields=[
                "status",
                "error_code",
                "finished_at",
                "lease_token",
                "lease_expires_at",
                "version",
                "schema_attempts",
            ]
        )
        return result(job)


def execute_output_sync(job_id):
    token = uuid4().hex
    with transaction.atomic():
        initial = ProjectOutputSyncJob.objects.get(pk=job_id)
        Project.objects.select_for_update().get(pk=initial.project_id)
        job = (
            ProjectOutputSyncJob.objects.select_for_update(of=("self",))
            .select_related("actor", "project")
            .get(pk=job_id)
        )
        if job.status in TERMINAL or job.status == "PENDING_APPROVAL":
            return result(job)
        if (
            job.status == "RUNNING"
            and job.lease_expires_at
            and job.lease_expires_at > timezone.now()
        ):
            return result(job)
        config = ProjectOutputConfiguration.objects.filter(project_id=job.project_id).first()
        if job.status == "QUEUED" and job.started_at is None and not source_current(job, config):
            job.status = "CANCELED"
            job.error_code = "source_changed"
            job.finished_at = timezone.now()
            job.save()
            return result(job)
        if job.attempt >= MAX_ATTEMPTS:
            job.status = "FAILED"
            job.error_code = "retry_exhausted"
            job.finished_at = timezone.now()
            job.lease_token = ""
            job.lease_expires_at = None
            job.save()
            return result(job)
        try:
            authorize(job)
        except PermissionDenied:
            job.status = "FAILED"
            job.error_code = "permission_denied"
            job.finished_at = timezone.now()
            job.save()
            return result(job)
        job.status = "RUNNING"
        job.diagnostics = empty_diagnostics()
        if "person_type_registry" not in job.frozen_source:
            from .output_person_type_registry import registry_snapshot

            job.frozen_source = {**job.frozen_source, "person_type_registry": registry_snapshot()}
        job.attempt += 1
        job.version += 1
        job.lease_token = token
        job.lease_expires_at = timezone.now() + timedelta(seconds=LEASE_SECONDS)
        job.started_at = job.started_at or timezone.now()
        job.schema_attempts = [
            *job.schema_attempts[-(MAX_ATTEMPTS - 1) :],
            dict(
                attempt=job.attempt,
                started_at=timezone.now().isoformat(),
                status="READING",
                field_mapping=job.frozen_source.get("field_mapping", {}),
                actual_columns=None,
                mapped_columns=None,
                missing_columns=None,
                error_code="",
            ),
        ]
        job.save()
    try:
        snapshot = read_source(job)
        if not record_schema(
            job,
            token,
            actual_columns=list(snapshot.headers),
            read_mode=snapshot.read_mode,
            source_revision=snapshot.revision,
            diagnostics={
                **empty_diagnostics("CAPTURED"),
                "source_row_count": len(snapshot.rows),
            },
        ):
            return result(ProjectOutputSyncJob.objects.get(pk=job_id))
        if not snapshot.complete or snapshot.errors or snapshot.scope not in {"SOURCE", "FILE"}:
            code = next(
                (code for code in snapshot.errors if code in SAFE_SOURCE_ERRORS),
                "incomplete_source",
            )
            return fail(job_id, token, code, expected_version=job.version)
        kind = job.frozen_source["locator"]["kind"]
        snapshot = map_snapshot(snapshot, job.frozen_source.get("field_mapping", {}))
        if not record_schema(
            job,
            token,
            mapped_columns=list(snapshot.headers),
            missing_columns=list(snapshot.missing_columns),
        ):
            return result(ProjectOutputSyncJob.objects.get(pk=job_id))
        validate_output_snapshot(snapshot, kind, project=job.project)
        if not record_schema(
            job,
            token,
            status="VALIDATED",
            mapped_columns=list(snapshot.headers),
            missing_columns=list(snapshot.missing_columns),
        ):
            return result(ProjectOutputSyncJob.objects.get(pk=job_id))
        existing = {
            r.source_record_key: r
            for r in ProjectOutputFact.objects.filter(
                project_id=job.project_id, logical_source_id=job.logical_source_id
            )
        }
        valid, errors = prepare(
            job.project,
            snapshot,
            kind,
            existing,
            registry=job.frozen_source["person_type_registry"],
        )
        skipped = len(snapshot.rows) - len(valid) - len(errors)
        if (
            snapshot.rows
            and not valid
            and not errors
            and not (is_trial_project(job.project) and has_project_rows(job.project, snapshot))
        ):
            if not record_schema(
                job,
                token,
                diagnostics=summarize_rows(job, snapshot, valid, [], []),
            ):
                return result(ProjectOutputSyncJob.objects.get(pk=job_id))
            raise integration.ProjectTableSourceError("project_name_not_found")
        evidence = {
            "kind": kind,
            "keys": [key for _, _, key, _ in valid],
            # A project filter is not proof that a record disappeared from the
            # whole sheet. Preserve history instead of deleting filtered rows.
            "valid": not errors and not skipped and snapshot.deletion_verified,
            "complete": True,
            "scope": snapshot.scope,
        }
        if kind == "BASE":
            # Only explicit original-table absent IDs or records observed moving out of
            # this project / trial scope prove removal; forbidden IDs remain unresolved.
            from .output_normalization import (
                RowError,
                project_row_matches,
                trial_row_matches,
            )

            moved_out_keys = []
            for row in snapshot.rows:
                rkey = row.record_key
                if not rkey or rkey not in existing:
                    continue
                try:
                    if not project_row_matches(job.project, row) or not trial_row_matches(
                        job.project, row
                    ):
                        moved_out_keys.append(rkey)
                except RowError:
                    pass
            moved_out_set = set(moved_out_keys)
            try:
                candidates = [
                    key
                    for key, fact in existing.items()
                    if job.date_from <= fact.work_date <= job.date_to
                ]
                proof = integration.verify_project_table_records(
                    integration.ProjectTableLocator(**job.frozen_source["locator"]), candidates
                )
                rejected_keys = {row.record_key for _, row, _ in errors}
                absent = sorted(
                    (set(proof.absent_record_ids) | (moved_out_set & set(candidates)))
                    - rejected_keys
                )
                evidence = {
                    "kind": kind,
                    "absent_keys": absent,
                    "moved_out_keys": sorted(moved_out_set - rejected_keys),
                    "unresolved_keys": sorted(set(proof.unresolved_record_ids) | rejected_keys),
                    "valid": True,
                    "complete": True,
                    "scope": "ORIGINAL_TABLE",
                }
            except integration.ProjectTableSourceError:
                evidence = {"kind": kind, "valid": False}
        evidence["trial_only"] = is_trial_project(job.project)
        evidence["project_name"] = project_name_identity(job.project.project_name)
        with transaction.atomic():
            Project.objects.select_for_update(no_key=True).get(pk=job.project_id)
            current = (
                ProjectOutputSyncJob.objects.select_for_update(of=("self",))
                .select_related("actor", "project")
                .get(pk=job_id)
            )
            if (
                current.status != "RUNNING"
                or current.lease_token != token
                or current.version != job.version
                or not current.lease_expires_at
                or current.lease_expires_at <= timezone.now()
            ):
                return result(current)
            authorize(current)
            if project_name_identity(current.project.project_name) != evidence["project_name"]:
                raise integration.ProjectTableSourceError("project_name_changed")
            if is_trial_project(current.project) != evidence["trial_only"]:
                raise integration.ProjectTableSourceError("project_output_scope_changed")
            ProjectOutputError.objects.filter(job=current).delete()
            effective_raw = (
                current.frozen_source.get("sync_effective_from")
                if isinstance(current.frozen_source, dict)
                else None
            )
            effective_from = (
                date.fromisoformat(effective_raw)
                if isinstance(effective_raw, str) and effective_raw
                else None
            )
            effective_start = (
                max(current.date_from, effective_from) if effective_from else current.date_from
            )
            scoped_errors = []
            rejected_keys = set()
            diagnostic_details = []
            for index, row, code in errors:
                # Unknown dates are errors. Identifiable out-of-window rows stay outside.
                from .output_normalization import RowError, work_date

                try:
                    day = work_date(row.values.get("日期"), source_kind=kind)
                except RowError:
                    day = None
                if day is None or effective_start <= day <= current.date_to:
                    scoped_errors.append((index, row, code))
                    rejected_key = error_record_key(current.project, row, kind)
                    rejected_keys.add(rejected_key)
                    if (
                        not rejected_key
                        and kind == "SHEETS"
                        and code in TYPE_REJECTION_CODES
                        and row.values.get("工号")
                    ):
                        # A conflicting type can hide an otherwise identifiable employee.
                        # Check presence only. Keep the original rejection and its lineage.
                        identity = replace(
                            row, values={**row.values, "人员类型": "", "外部人员类型": ""}
                        )
                        rejected_keys.add(error_record_key(current.project, identity, kind))
                    detail = row_diagnostics(row, code, kind)
                    diagnostic_details.append(detail)
                    ProjectOutputError.objects.create(
                        job=current,
                        row_index=row.source_row if row.source_row is not None else index,
                        source_record_key=rejected_key,
                        code=code,
                        diagnostic_detail=detail,
                        raw_fields={
                            k: json_value(v)
                            for k, v in row.values.items()
                            if k in integration.OUTPUT_COLUMNS
                        },
                        missing_columns=list(snapshot.missing_columns),
                    )
            updated = 0
            accepted_count = 0
            from .output_effective_quantity import OutputAcceptanceScope, effective_value

            acceptance_scope = OutputAcceptanceScope([current.project_id])
            from .external_output_identity import claim_legacy_source_identity_keys
            from .output_record_reconciliation import reconcile_sheet_records

            scoped_valid = [
                entry
                for entry in valid
                if effective_from is None or entry[3]["work_date"] >= effective_from
            ]
            if any(
                effective_start <= fields["work_date"] <= current.date_to
                for _, _, _, fields in scoped_valid
            ):
                claim_legacy_source_identity_keys(
                    current.project, logical_source_id=current.logical_source_id
                )
            reconcile_sheet_records(
                current,
                snapshot,
                scoped_valid,
                rejected_keys,
                evidence,
                effective_from=effective_from,
            )
            for _, row, key, fields in scoped_valid:
                if not effective_start <= fields["work_date"] <= current.date_to:
                    continue
                accepted_count += 1
                fact = (
                    ProjectOutputFact.objects.filter(
                        project=current.project,
                        logical_source_id=current.logical_source_id,
                        source_record_key=key,
                    )
                    .select_related("last_job")
                    .first()
                )
                if fact and fact.last_job.requested_at > current.requested_at:
                    continue
                if fact and kind != "BASE":
                    # Missing source columns preserve previously captured optional values.
                    fields["raw_fields"] = {**fact.raw_fields, **fields["raw_fields"]}
                    fields["normalized_fields"] = {
                        **fact.normalized_fields,
                        **fields["normalized_fields"],
                    }
                    for field, column in (
                        ("person_name", "姓名"),
                        ("person_type", "人员类型"),
                        ("confirmation_status", "确认状态"),
                    ):
                        if column not in row.values:
                            fields[field] = getattr(fact, field)
                fields["effective_quantity"], effective_basis = effective_value(
                    fields.get("output_quantity") if "产出量" in snapshot.headers else None,
                    fields.get("effective_quantity"),
                    accepted=acceptance_scope.accepted(current.project_id, fields["work_date"]),
                    column_missing="有效产出量" in snapshot.missing_columns,
                )
                before = fact.normalized_fields if fact else {}
                incoming_person_id = (
                    fields["person"].pk if fields.get("person") is not None else None
                )
                changed = (
                    not fact
                    or before != fields["normalized_fields"]
                    or fact.parent_record_key != fields["parent_record_key"]
                    or fact.record_kind != fields["record_kind"]
                    or fact.person_type_snapshot != fields.get("person_type_snapshot", {})
                    or fact.effective_quantity != fields["effective_quantity"]
                    or fact.person_id != incoming_person_id
                    or fact.person_key != fields["person_key"]
                    or fact.business_key != fields["business_key"]
                )
                if not changed:
                    fact.last_job = current
                    fact.source_version = current.source_version
                    fact.missing_columns = list(snapshot.missing_columns)
                    fact.raw_fields = fields["raw_fields"]
                    fact.save(
                        update_fields=[
                            "last_job",
                            "source_version",
                            "missing_columns",
                            "raw_fields",
                        ]
                    )
                    continue
                if fact is None:
                    fact = ProjectOutputFact(
                        project=current.project,
                        logical_source_id=current.logical_source_id,
                        source_record_key=key,
                    )
                elif changed:
                    from .personnel_reconciliation import capture_output

                    capture_output(fact)
                for field, value in fields.items():
                    setattr(fact, field, value)
                fact.source_version = current.source_version
                fact.last_job = current
                fact.missing_columns = list(snapshot.missing_columns)
                fact.save()
                ProjectOutputRevision.objects.create(
                    fact=fact,
                    job=current,
                    before={
                        **before,
                        "person_type_snapshot": existing.get(key).person_type_snapshot
                        if existing.get(key)
                        else {},
                    },
                    after={
                        **fields["normalized_fields"],
                        "business_effective_quantity": str(fields["effective_quantity"])
                        if fields["effective_quantity"] is not None
                        else None,
                        "effective_quantity_basis": effective_basis,
                        "person_type_snapshot": fact.person_type_snapshot,
                    },
                )
                updated += 1
            current.diagnostics = summarize_rows(
                current, snapshot, valid, scoped_errors, diagnostic_details
            )
            current.processed_count = accepted_count + len(scoped_errors)
            current.error_count = len(scoped_errors)
            current.updated_count = updated
            current.deletion_evidence = evidence
            current.status = (
                "PARTIAL"
                if scoped_errors and accepted_count
                else "FAILED"
                if scoped_errors
                else "SUCCEEDED"
            )
            current.error_code = "row_errors" if scoped_errors else ""
            current.finished_at = timezone.now()
            current.lease_token = ""
            current.lease_expires_at = None
            current.save()
            from .output_participation import merge_output_participation
            from .project_output_activity import enqueue_project_output_check

            if current.status in {"SUCCEEDED", "PARTIAL"}:
                from .personnel_reconciliation import capture_project_output

                capture_project_output(current.project_id, job_id=current.pk)
                merge_output_participation(current.project, job=current, apply=True)
                from .external_output_identity import merge_external_output_participation

                merge_external_output_participation(current.project, job=current, apply=True)
            enqueue_project_output_check(current)
        from .output_deletion import verify_output_source_deletions

        verify_output_source_deletions(job_id)
        return result(ProjectOutputSyncJob.objects.get(pk=job_id))
    except PermissionDenied:
        return fail(job_id, token, "permission_denied", expected_version=job.version)
    except integration.ProjectTableSourceError as error:
        code = str(error)
        schema_evidence = {}
        if error.read_mode:
            schema_evidence["read_mode"] = error.read_mode
        if error.missing_columns:
            schema_evidence["missing_columns"] = list(error.missing_columns)
        if schema_evidence:
            record_schema(job, token, **schema_evidence)
        return fail(
            job_id,
            token,
            code if code in SAFE_SOURCE_ERRORS else "source_unavailable",
            expected_version=job.version,
        )
    except Exception:
        return fail(job_id, token, "sync_failed", expected_version=job.version)
