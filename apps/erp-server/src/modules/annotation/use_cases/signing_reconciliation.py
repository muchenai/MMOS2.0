"""Explicit deployment reconciliation; dry runs never modify projects or signing."""

import json

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from modules.audit.services import record_business_operation
from modules.iam.services import user_display_names
from modules.integration import services as integration
from modules.organization.services import lock_structure_mutation

from ..models import Project, ProjectSigning, ProjectSigningRevision
from ..models.project_flow import ProjectStartupLink
from .project_read_authorization import ProjectReadAuthorization
from .project_signing_management import (
    ensure_project_signing,
    signing_snapshot,
    sync_project_signing_work,
)
from .project_startup import _missing, evaluate_project_startup


def _current_administrator(actor):
    current = (
        get_user_model().objects.filter(pk=actor.pk, is_active=True, is_superuser=True).first()
        if actor is not None
        else None
    )
    if (
        current is None
        or ProjectReadAuthorization(current).scopes.get("annotation.view_project") != "all"
    ):
        raise PermissionDenied("签单部署修复仅允许有效系统管理员执行")
    return current


def _signing_file_state(signing):
    if signing is None:
        return None
    file = signing.signing_file
    return (
        signing.pk,
        signing.version,
        signing.state,
        signing.signing_confirmed_at,
        signing.signing_file_id,
        (
            file.status,
            file.project_id,
            file.purpose,
            file.storage_key,
            file.checksum,
            file.storage_backend,
            file.storage_location,
        )
        if file
        else None,
    )


def reconcile_project_signing(*, actor=None, apply=False, project_id=None):
    if apply:
        actor = _current_administrator(actor)
    rows = Project.objects.filter(is_legacy=False).order_by("pk")
    if project_id is not None:
        rows = rows.filter(pk=project_id)
    report = {
        "applied": apply,
        "projects": 0,
        "missing_records": 0,
        "invalid_files": 0,
        "storage_unavailable": 0,
        "ready_to_start": 0,
        "started": 0,
        "items": [],
    }
    for project_id in rows.values_list("pk", flat=True).iterator():
        candidate = (
            ProjectSigning.objects.select_related("signing_file")
            .filter(project_id=project_id)
            .first()
        )
        candidate_state = _signing_file_state(candidate)
        object_exists = None
        probe_failed = False
        if candidate and candidate.state == "CONFIRMED" and candidate.signing_file_id:
            try:
                object_exists = integration.file_object_exists(candidate.signing_file_id)
            except Exception:
                probe_failed = True
        with transaction.atomic():
            if apply:
                lock_structure_mutation()
                actor = _current_administrator(actor)
            project = Project.objects.select_related("customer").get(pk=project_id)
            if apply:
                project = Project.objects.select_for_update().get(pk=project_id)
            signing = (
                ProjectSigning.objects.select_related("signing_file")
                .filter(project=project)
                .first()
            )
            report["projects"] += 1
            if _signing_file_state(signing) != candidate_state:
                # A concurrent signing/file-location edit invalidates the old probe.
                report["storage_unavailable"] += 1
                report["items"].append(
                    {
                        "project_id": project.pk,
                        "project_code": project.project_code,
                        "invalid_file": False,
                        "storage_unavailable": True,
                        "ready_to_start": False,
                    }
                )
                continue
            if signing is None:
                report["missing_records"] += 1
            invalid = False
            storage_error = False
            if signing and signing.state == "CONFIRMED":
                file = signing.signing_file
                invalid = not (
                    file
                    and file.project_id == project.pk
                    and file.purpose == "SIGNING"
                    and file.status == "READY"
                    and signing.signing_confirmed_at
                )
                if not invalid:
                    if probe_failed:
                        storage_error = True
                        report["storage_unavailable"] += 1
                    else:
                        invalid = not object_exists
                if invalid:
                    report["invalid_files"] += 1
            ready = (
                project.flow_revision == 7
                and project.status == "WAITING_START"
                and not _missing(
                    project,
                    {
                        link.kind: link
                        for link in ProjectStartupLink.objects.filter(project=project)
                    },
                )
            )
            if ready:
                report["ready_to_start"] += 1
            if apply:
                signing = ensure_project_signing(project)
                if invalid:
                    before = signing_snapshot(signing)
                    signing.state = "HISTORICAL"
                    signing.signing_file = None
                    signing.version += 1
                    signing.updated_by = actor
                    signing.save(
                        update_fields=[
                            "state",
                            "signing_file",
                            "version",
                            "updated_by",
                            "updated_at",
                        ]
                    )
                    ProjectSigningRevision.objects.create(
                        signing=signing,
                        version=signing.version,
                        action="INVALIDATED",
                        actor=actor,
                        actor_name=user_display_names([actor.pk])[actor.pk],
                        reason="部署核对发现签单凭证无效或存储对象缺失",
                        source_quote=signing.source_quote,
                        before=json.loads(json.dumps(before, cls=DjangoJSONEncoder)),
                        after=json.loads(
                            json.dumps(signing_snapshot(signing), cls=DjangoJSONEncoder)
                        ),
                    )
                    record_business_operation(
                        actor=actor,
                        action="project.signing_reconciled",
                        object_type="project",
                        object_id=project.pk,
                        before={"version": before["version"], "state": before["state"]},
                        after={"version": signing.version, "state": signing.state},
                        reason="历史凭证核对",
                    )
                sync_project_signing_work(project)
                if ready and evaluate_project_startup(project.pk):
                    report["started"] += 1
            if invalid or storage_error or ready:
                report["items"].append(
                    {
                        "project_id": project.pk,
                        "project_code": project.project_code,
                        "invalid_file": invalid,
                        "storage_unavailable": storage_error,
                        "ready_to_start": ready,
                    }
                )
    return report
