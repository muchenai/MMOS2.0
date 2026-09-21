import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import ProjectTrial, TrialStatus
from ..project_status import ProjectStatus
from .access import manages_projects, project_for_actor


def require_trial_resource_editor(actor):
    if not manages_projects(actor) and not actor.has_perm("annotation.change_project"):
        raise PermissionDenied


def lock_active_trial(actor, trial_id):
    pointer = get_object_or_404(
        ProjectTrial.objects.only("id", "project_id"),
        pk=trial_id,
        project__isnull=False,
    )
    project = project_for_actor(actor, pointer.project_id, lock=True)
    trial = get_object_or_404(
        ProjectTrial.objects.select_for_update(),
        pk=pointer.pk,
        project=project,
    )
    if project.status != ProjectStatus.TRIAL or trial.status != TrialStatus.IN_PROGRESS:
        raise HttpError(409, "只有进行中的试标可以申请人员资源")
    return project, trial


def payload_fingerprint(payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def acquire_idempotency_lock(namespace, actor_id, idempotency_key):
    lock_key = int.from_bytes(
        hashlib.sha256(f"{namespace}:{actor_id}:{idempotency_key}".encode()).digest()[:8],
        signed=True,
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
