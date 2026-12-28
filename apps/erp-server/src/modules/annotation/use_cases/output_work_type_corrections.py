"""Preview, correct and reverse historical detail rows one project at a time."""

import hashlib
import json
from collections import defaultdict
from copy import copy
from dataclasses import replace
from datetime import date, timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import (
    OperatingWeeklyReport,
    OutputWorkTypeCorrection,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputSyncJob,
)
from .operations.aggregation import quality_headcount
from .operations.sources import load_report_sources
from .output_type_rejections import TYPE_REJECTION_STALE, rejected_fact_ids_for_facts
from .output_work_type_links import LinkConflict, apply_links, plan_links
from .output_work_types import (
    WORK_TYPE_RENAMES,
    has_work_type_conflict,
    work_type_business_key,
    work_type_fingerprint,
    work_type_group,
)


class CorrectionError(ValueError):
    """A command precondition failed. No batch should be applied."""


def _signature(data):
    encoded = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _state(facts, context):
    # Include unchanged siblings, all manual bindings, raw evidence and last_job.
    # Only a digest goes into the journal, never the raw rows.
    return _signature(
        [
            context,
            [[getattr(f, field.attname) for field in f._meta.concrete_fields] for f in facts],
        ]
    )


def _changes(facts):
    """BASE IDs stay stable. Sheets/files share the sync's singleton and m2 rules."""
    if has_work_type_conflict(facts):
        raise LinkConflict("改名后明细重复")
    multiline = len(facts) > 1 or any(f.source_record_key.startswith("m2:") for f in facts)
    changes = []
    for f in facts:
        work = WORK_TYPE_RENAMES.get(f.work_type, f.work_type)
        business = work_type_business_key(f)
        key = f.source_record_key
        if f.last_job.frozen_source.get("locator", {}).get("kind") in {"SHEETS", "FILE"}:
            key = "m2:" + work_type_fingerprint(f) if multiline else business
        if (work, key) == (f.work_type, f.source_record_key):
            continue
        changes.append(
            {
                "id": f.pk,
                "before": [f.work_type, f.source_record_key, f.business_key],
                "after": [work, key, business],
                "had_type": "工作类型" in f.normalized_fields,
                "normalized_type": f.normalized_fields.get("工作类型"),
            }
        )
    return changes


def _write(facts, changes, *, reverse=False):
    by_id = {f.pk: f for f in facts}
    rows = []
    for change in changes:
        f = by_id[change["id"]]
        f.work_type, f.source_record_key, f.business_key = change["before" if reverse else "after"]
        if reverse and not change["had_type"]:
            f.normalized_fields.pop("工作类型", None)
        else:
            f.normalized_fields["工作类型"] = change["normalized_type"] if reverse else f.work_type
        f.updated_at = timezone.now()
        rows.append(f)
    ProjectOutputFact.objects.bulk_update(
        rows, ["work_type", "source_record_key", "business_key", "normalized_fields", "updated_at"]
    )


def _describe(facts):
    first = facts[0]
    return {
        "source": first.logical_source_id,
        "date": first.work_date.isoformat(),
        "rows": [
            {
                "id": f.pk,
                "key": f.source_record_key,
                "from": f.work_type,
                "to": WORK_TYPE_RENAMES.get(f.work_type, f.work_type),
            }
            for f in facts
        ],
        "hours": str(sum(f.attendance_hours or 0 for f in facts)),
        "quantity": str(sum(f.output_quantity or 0 for f in facts)),
    }


def _quality_inputs(project, week):
    report = OperatingWeeklyReport(project=project, week_start=week)
    return [
        row
        for row in load_report_sources(report)["inputs"]
        if TYPE_REJECTION_STALE not in row.issues
    ]


def _count(rows):
    value = quality_headcount(rows).value
    return int(value) if value is not None else None


def _quality_impact(project, changes, facts):
    # Respect the report's active source, exclusions, Friday cutoff and per-kind deduplication.
    weeks = {
        f.work_date - timedelta(days=(f.work_date.weekday() - 4) % 7)
        for f in facts
        if f.pk in changes and f.work_type == "助理"
    }
    result = []
    for week in sorted(weeks):
        before = _quality_inputs(project, week)
        after = [
            replace(row, work_type=changes[row.source_id]) if row.source_id in changes else row
            for row in before
        ]
        result.append(
            {"week_start": week.isoformat(), "before": _count(before), "after": _count(after)}
        )
    return result


def _plan(groups, context, lock):
    candidates, conflicts = [], []
    original, proposed = [], []
    for rows in groups.values():
        if not any(f.work_type in WORK_TYPE_RENAMES for f in rows):
            continue
        info = _describe(rows)
        try:
            changes = _changes(rows)
            replacements = {c["id"]: tuple(c["after"][:2]) for c in changes}
            links = plan_links(rows, replacements, lock=lock)
        except LinkConflict as error:
            conflicts.append({**info, "reason": str(error)})
            continue
        version = _signature([_state(rows, context), links, changes])
        candidates.append((rows, changes, replacements, info, version))
        by_id = {f.pk: f for f in rows}
        for change in changes:
            current = by_id[change["id"]]
            revised = copy(current)
            revised.work_type, revised.source_record_key, revised.business_key = change["after"]
            original.append(current)
            proposed.append(revised)
    # A keyed sync error masks an older fact. A rename must neither orphan
    # that error nor make it apply to another row. Compare both key sets.
    rejected = rejected_fact_ids_for_facts(original) | rejected_fact_ids_for_facts(proposed)
    pending = []
    for candidate in candidates:
        rows, _, _, info, _ = candidate
        if any(f.pk in rejected for f in rows):
            conflicts.append({**info, "reason": "存在待处理的同步行错误"})
        else:
            pending.append(candidate)
    return pending, conflicts


def _restore(actor, project, batch_id, groups, context):
    journal = (
        OutputWorkTypeCorrection.objects.select_for_update()
        .filter(project=project, batch_id=batch_id)
        .order_by("-pk")
    )
    if not journal.exists():
        raise CorrectionError("未找到该项目的修正批次")
    indexed = {f.pk: group for group in groups.values() for f in group}
    restored, conflicts, failures = [], [], []
    for entry in journal.filter(reverted_at=None):
        ids = [change["id"] for change in entry.changes]
        rows = indexed.get(ids[0])
        try:
            with transaction.atomic():
                if not rows or _state(rows, context) != entry.applied_state:
                    raise LinkConflict("记录或来源已变化")
                apply_links(entry.links, rollback=True)
                _write(rows, entry.changes, reverse=True)
                entry.reverted_by = actor
                entry.reverted_at = timezone.now()
                entry.save(update_fields=["reverted_by", "reverted_at"])
        except LinkConflict as error:
            conflicts.append({"ids": ids, "reason": str(error)})
        except IntegrityError:
            failures.append({"ids": ids, "reason": "恢复时数据约束冲突"})
        else:
            restored.extend(ids)
    return {
        "batch": str(batch_id),
        "restored": restored,
        "conflicts": conflicts,
        "failed": failures,
    }


@transaction.atomic
def correct_output_work_types(actor, project_id, *, expected=None, rollback=None):
    """No writes without a matching preview digest or an explicit journal batch ID."""
    if not actor.is_active or actor.is_integration_principal or not actor.is_superuser:
        raise PermissionDenied("历史产出修正需要有效的系统管理员账号")
    if expected is not None and rollback is not None:
        raise CorrectionError("修正和回退不能同时执行")
    write = expected is not None or rollback is not None
    projects = Project.objects.select_for_update() if write else Project.objects
    project = projects.filter(pk=project_id).first()
    if project is None:
        raise CorrectionError("项目不存在")
    jobs = ProjectOutputSyncJob.objects.filter(project=project)
    if jobs.filter(status__in=["QUEUED", "PENDING_APPROVAL", "RUNNING"]).exists():
        raise CorrectionError("项目存在进行中的同步，请结束后重新预检")
    config = (
        ProjectOutputConfiguration.objects.filter(project=project)
        .values_list("version", "logical_source_id")
        .first()
    )
    context = (project.pk, config, jobs.aggregate(last_error=Max("row_errors__pk")))
    query = (
        ProjectOutputFact.objects.filter(
            project=project,
            record_kind="DETAIL",
            work_type__in=(*WORK_TYPE_RENAMES, *WORK_TYPE_RENAMES.values()),
        )
        .select_related("last_job")
        .order_by("pk")
    )
    if write:
        query = query.select_for_update(of=("self",))
    groups = defaultdict(list)
    for fact in query:
        groups[fact.logical_source_id, work_type_group(fact)].append(fact)
    if rollback is not None:
        result = _restore(actor, project, rollback, groups, context)
    else:
        pending, conflicts = _plan(groups, context, write)
        targets = {c["id"]: c["after"][0] for _, changes, _, _, _ in pending for c in changes}
        impact = _quality_impact(project, targets, query)
        fingerprint = _signature([context, [item[-1] for item in pending], conflicts, impact])
        result = {
            "project_id": project.pk,
            "fingerprint": fingerprint,
            "quality_by_week": impact,
            "conflicts": conflicts,
            "failed": [],
        }
        if expected is None:
            return {**result, "pending": [item[3] for item in pending]}
        if expected != fingerprint:
            raise CorrectionError("预检结果已变化，请重新预检")
        batch_id = uuid4()
        result["applied"] = []
        for rows, changes, replacements, info, _ in pending:
            try:
                with transaction.atomic():
                    # Earlier groups may have changed the same participation labels.
                    links = plan_links(rows, replacements, lock=True)
                    apply_links(links)
                    _write(rows, changes)
                    OutputWorkTypeCorrection.objects.create(
                        batch_id=batch_id,
                        project=project,
                        actor=actor,
                        changes=changes,
                        links=links,
                        applied_state=_state(rows, context),
                    )
            except LinkConflict as error:
                conflicts.append({**info, "reason": str(error)})
            except IntegrityError:
                result["failed"].append({**info, "reason": "写入时数据约束冲突"})
            else:
                result["applied"].append(info)
        result["batch"] = str(batch_id) if result["applied"] else None
        for item in impact:
            week = date.fromisoformat(item["week_start"])
            item["after"] = _count(_quality_inputs(project, week))

    record_business_operation(
        actor=actor,
        action="output_work_types.rollback" if rollback else "output_work_types.apply",
        object_type="output_work_types",
        object_id=project.pk,
        after={
            "batch": result["batch"],
            "applied_groups": len(result.get("applied", [])),
            "restored_rows": len(result.get("restored", [])),
            "conflict_groups": len(result["conflicts"]),
            "failed_groups": len(result["failed"]),
        },
    )
    return result
