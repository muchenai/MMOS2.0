"""Bounded project-scoped previews with atomic, stale-proof historical application."""

import hashlib
import json
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.services import business_permissions_enabled, project_authorization_summary

from ..models import (
    ExternalSourceIdentity,
    ExternalWorkSubject,
    OperatingWeeklyReport,
    OutputPersonTypeReclassification,
    OutputPersonTypeRegistry,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputRevision,
    ProjectOutputSyncJob,
)
from ..project_roles import operator_filter
from .output_access import VIEW
from .output_person_type_registry import registry_snapshot
from .output_person_type_settings import require_person_type_access
from .output_person_types import (
    build_person_type_snapshot,
    classify_output_person,
    source_field_value,
)

MAX_FACTS = 10000


def _projects(actor):
    require_person_type_access(actor, manage=True)
    granular = business_permissions_enabled()
    summary = project_authorization_summary(actor, granular=granular, permission_codes=(VIEW,))
    scopes = summary["scopes"]
    allowed = {scopes.get(VIEW, "none")}
    if not granular:
        if scopes.get("annotation.change_project", "none") != "none":
            allowed.add("self")
        allowed.add(scopes.get("annotation.manage_all_projects", "none"))
    from modules.iam.services import active_person_id

    own = operator_filter(active_person_id(actor))
    scopes_q = {"all": Q(), "self": own, "all_except_self": ~own}
    from .member_permissions import member_project_ids

    readable = (
        operator_filter(
            active_person_id(actor), pa_project_ids=member_project_ids(actor, "output_read")
        )
        if granular and "self" in allowed
        else own
    )
    selection = Q() if "all" in allowed else Q(pk__in=[])
    if "all" not in allowed:
        for scope in allowed:
            if scope in scopes_q:
                selection |= readable if scope == "self" else scopes_q[scope]
    rows = Project.objects.filter(selection)
    for scope in summary["denied_scopes"].get(VIEW, []):
        if scope == "all":
            return rows.none()
        if scope in scopes_q:
            rows = rows.exclude(scopes_q[scope])
    return rows


def output_person_type_reclassification_projects(actor, *, search="", offset=0, limit=20):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围无效")
    rows = (
        _projects(actor)
        .filter(
            Q(project_name__icontains=search.strip()) | Q(project_code__icontains=search.strip())
        )
        .order_by("pk")
    )
    return {
        "items": [
            {"id": p.pk, "name": p.project_name, "code": p.project_code}
            for p in rows[offset : offset + limit]
        ],
        "total": rows.count(),
    }


def _project(actor, project_id, *, lock=False):
    rows = _projects(actor)
    if lock:
        rows = rows.select_for_update()
    try:
        return rows.get(pk=project_id)
    except Project.DoesNotExist as error:
        raise PermissionDenied from error


def _collect(project, date_from, date_to, *, lock=False):
    configs = ProjectOutputConfiguration.objects
    if lock:
        configs = configs.select_for_update()
    config = configs.filter(project=project).first()
    if not config or config.source_status != "CONFIGURED":
        raise HttpError(409, "请先配置项目当前产出来源")
    if ProjectOutputSyncJob.objects.filter(
        project=project, status__in=["QUEUED", "RUNNING", "PENDING_APPROVAL"]
    ).exists():
        raise HttpError(409, "产出同步正在执行或等待审批，请稍后重做预览")
    facts = (
        ProjectOutputFact.objects.filter(
            project=project, logical_source_id=config.logical_source_id, record_kind="DETAIL"
        )
        .select_related("person")
        .order_by("pk")
    )
    if date_from:
        facts = facts.filter(work_date__gte=date_from)
    if date_to:
        facts = facts.filter(work_date__lte=date_to)
    if lock:
        facts = facts.select_for_update(of=("self",))
    facts = list(facts[: MAX_FACTS + 1])
    if len(facts) > MAX_FACTS:
        raise HttpError(422, "每次最多重新识别10000条，请缩小日期范围")
    mappings = ExternalSourceIdentity.objects.filter(project=project).order_by("pk")
    if lock:
        mappings = mappings.select_for_update()
    mappings = list(mappings)
    subject_ids = {m.external_subject_id for m in mappings} | {
        f.external_subject_id for f in facts if f.external_subject_id
    }
    subjects = ExternalWorkSubject.objects.filter(pk__in=subject_ids).order_by("pk")
    if lock:
        subjects = subjects.select_for_update()
    current_people = list(
        Person.objects.filter(employee_no__in={f.employee_no for f in facts if f.employee_no})
        .order_by("pk")
        .values_list("pk", "employee_no", "person_type")
    )
    evidence = {
        "config": {f.attname: getattr(config, f.attname) for f in config._meta.concrete_fields},
        "facts": [
            {
                **{field.attname: getattr(f, field.attname) for field in f._meta.concrete_fields},
                "master_type": f.person.person_type if f.person_id else None,
            }
            for f in facts
        ],
        "mappings": [
            [m.pk, m.logical_source_id, m.source_identity_key, m.external_subject_id, m.version]
            for m in mappings
        ],
        "subjects": [
            [s.pk, s.version, s.updated_at, s.identity_status, s.merged_into_id] for s in subjects
        ],
        "current_people": current_people,
    }
    fingerprint = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).hexdigest()
    return config, facts, fingerprint, {number for _, number, _ in current_people}


def _changes(facts, registry, current_numbers):
    items, updates = [], []
    changed, conflict = 0, 0
    for fact in facts:
        master = fact.person.person_type if fact.person_id else None
        before = classify_output_person(fact, master)
        after = build_person_type_snapshot(
            fact, registry, previous=fact, verified_person_type=master
        )
        if fact.person_id is None and fact.employee_no and fact.employee_no in current_numbers:
            # A newly claimed exact employee number requires source identity reconciliation.
            # Reclassification must not bind HR or clear the existing external manual subject.
            after = {**after, "source_kind": "unknown", "reason": "IDENTITY_CONFLICT"}
        can_apply = after["source_kind"] != "unknown"
        if after["source_kind"] == "external" and not after["billing_key"]:
            can_apply = False
            after["reason"] = "EXTERNAL_TYPE_UNRESOLVED"
        is_changed = can_apply and fact.person_type_snapshot != after
        conflict += not can_apply
        changed += is_changed
        if is_changed:
            updates.append((fact, after))
        items.append(
            {
                "fact_id": fact.pk,
                "person_name": fact.person_name,
                "work_date": fact.work_date.isoformat(),
                "source_type": fact.person_type,
                "source_external_type": source_field_value(fact, "外部人员类型") or "",
                "before_kind": before.kind,
                "after_kind": after["source_kind"],
                "type_name": after["type_name"],
                "reason": after["reason"],
                "can_apply": can_apply,
            }
        )
    return items, updates, changed, conflict


def _reports(project, updates):
    weeks = {
        fact.work_date - timedelta(days=(fact.work_date.weekday() - 4) % 7) for fact, _ in updates
    }
    return OperatingWeeklyReport.objects.filter(week_start__in=weeks, project=project)


def _impact_fingerprint(fingerprint, project, updates, *, lock=False):
    reports = _reports(project, updates).order_by("pk")
    if lock:
        reports = reports.select_for_update()
    evidence = list(reports.values_list("pk", "version", "desired_version", "calculation_version"))
    return hashlib.sha256(json.dumps([fingerprint, evidence]).encode()).hexdigest()


def _audit(actor, preview, action):
    record_business_operation(
        actor=actor,
        action=f"output_person_type_reclassification.{action}",
        object_type="output_type_reclassification",
        object_id=preview.project_id,
        after={
            "reclassification_id": str(preview.pk),
            "project_id": preview.project_id,
            "registry_version": preview.registry_snapshot["version"],
            "source_version": preview.source_version,
            "changed_count": preview.preview["changed_count"],
            "conflict_count": preview.preview["conflict_count"],
            "unchanged_count": preview.preview["unchanged_count"],
            "status": preview.status,
        },
    )


@transaction.atomic
def preview_output_person_type_reclassification(actor, *, project_id, date_from=None, date_to=None):
    if date_from and date_to and date_from > date_to:
        raise HttpError(422, "开始日期不得晚于结束日期")
    project = _project(actor, project_id, lock=True)
    OutputPersonTypeRegistry.objects.select_for_update().get(pk=1)
    registry = registry_snapshot()
    config, facts, fingerprint, current_numbers = _collect(project, date_from, date_to)
    items, updates, changed, conflict = _changes(facts, registry, current_numbers)
    fingerprint = _impact_fingerprint(fingerprint, project, updates)
    data = {
        "project_id": project.pk,
        "project_name": project.project_name,
        "registry_version": registry["version"],
        "total_count": len(facts),
        "changed_count": changed,
        "conflict_count": conflict,
        "unchanged_count": len(facts) - changed - conflict,
        "affected_report_count": _reports(project, updates).count(),
        "items": items[:100],
        "items_truncated": len(items) > 100,
    }
    preview = OutputPersonTypeReclassification.objects.create(
        actor=actor,
        project=project,
        date_from=date_from,
        date_to=date_to,
        registry_snapshot=registry,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        fingerprint=fingerprint,
        preview=data,
        expires_at=timezone.now() + timedelta(minutes=30),
    )
    _audit(actor, preview, "previewed")
    return {
        **data,
        "id": str(preview.pk),
        "status": preview.status,
        "expires_at": preview.expires_at,
    }


def confirm_output_person_type_reclassification(actor, preview_id, *, idempotency_key):
    try:
        with transaction.atomic():
            initial = get_object_or_404(OutputPersonTypeReclassification, pk=preview_id)
            project = _project(actor, initial.project_id, lock=True)
            preview = OutputPersonTypeReclassification.objects.select_for_update().get(
                pk=preview_id
            )
            if preview.actor_id != actor.pk:
                raise PermissionDenied
            if preview.status == "APPLIED":
                if str(preview.idempotency_key) == str(idempotency_key):
                    return preview.result
                raise HttpError(409, "该预览已确认")
            if preview.expires_at <= timezone.now():
                raise HttpError(409, "预览已过期，请重新预览")
            registry = OutputPersonTypeRegistry.objects.select_for_update().get(pk=1)
            if registry.version != preview.registry_snapshot["version"]:
                raise HttpError(409, "人员类型配置已变化，请重新预览")
            if OutputPersonTypeReclassification.objects.filter(
                idempotency_key=idempotency_key
            ).exists():
                raise HttpError(409, "幂等键已用于其他确认")
            config, facts, fingerprint, current_numbers = _collect(
                project, preview.date_from, preview.date_to, lock=True
            )
            _, updates, _, conflict = _changes(facts, preview.registry_snapshot, current_numbers)
            fingerprint = _impact_fingerprint(fingerprint, project, updates, lock=True)
            if (
                config.version != preview.source_version
                or config.logical_source_id != preview.logical_source_id
                or fingerprint != preview.fingerprint
            ):
                raise HttpError(409, "来源、产出记录或外部关联已变化，请重新预览")
            revisions = []
            now = timezone.now()
            for fact, after in updates:
                revisions.append(
                    ProjectOutputRevision(
                        fact=fact,
                        job_id=fact.last_job_id,
                        before={"person_type_snapshot": fact.person_type_snapshot},
                        after={
                            "person_type_snapshot": after,
                            "reclassification_id": str(preview.pk),
                        },
                    )
                )
                fact.person_type_snapshot = after
                fact.updated_at = now
            ProjectOutputFact.objects.bulk_update(
                [f for f, _ in updates], ["person_type_snapshot", "updated_at"], batch_size=500
            )
            ProjectOutputRevision.objects.bulk_create(revisions, batch_size=500)
            if updates:
                from modules.annotation import services

                from .external_output_identity import merge_external_output_participation

                merge_external_output_participation(
                    project, apply=True, fact_ids=[f.pk for f, _ in updates]
                )
                weeks = list(
                    _reports(project, updates).values_list("week_start", flat=True).distinct()
                )
                affected = services.invalidate_operating_sources(project.pk, week_starts=weeks)
            else:
                affected = 0
            preview.status = "APPLIED"
            preview.confirmed_at = now
            preview.idempotency_key = idempotency_key
            preview.result = {
                "id": str(preview.pk),
                "status": preview.status,
                "updated_count": len(updates),
                "conflict_count": conflict,
                "affected_report_count": affected,
            }
            preview.save(update_fields=["status", "confirmed_at", "idempotency_key", "result"])
            _audit(actor, preview, "applied")
            return preview.result
    except IntegrityError as error:
        raise HttpError(409, "确认冲突，请重新预览") from error
