"""Read-only legacy inventory and explicitly assigned, reversible cutover copies."""

import hashlib
import json
import re
from collections import Counter
from uuid import uuid4

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from ninja.errors import HttpError

from modules.hr.models import Person

from ..attendance_month_access import MANAGE_SCOPE, require_operation
from ..models import (
    AttendanceBatch,
    AttendanceLegacyMapping,
    AttendanceMonth,
    AttendanceMonthChange,
    AttendanceMonthEffective,
    AttendanceMonthRow,
    EffectiveMonthlyAttendance,
    MonthlyAttendanceSubmission,
    Project,
)


def _active_submissions():
    return MonthlyAttendanceSubmission.objects.filter(
        Q(read_status__in=("QUEUED", "RUNNING")) | Q(approval_status="PENDING_REVIEW")
    )


def _active_batches():
    return AttendanceBatch.objects.filter(
        confirmed_at__isnull=True, read_status__in=("QUEUED", "RUNNING", "SUCCEEDED")
    )


def _legacy_sources():
    return EffectiveMonthlyAttendance.objects.select_related("row__submission", "project")


def _source_digest(source, *, evidence_cache=None):
    row, submission = source.row, source.row.submission
    evidence_cache = {} if evidence_cache is None else evidence_cache
    if submission.pk not in evidence_cache:
        evidence = json.dumps(
            submission.roster_snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        evidence_cache[submission.pk] = hashlib.sha256(evidence.encode("utf-8")).hexdigest()
    # This payload stays local: reports and errors expose its digest, never its
    # amount fields or raw source contents. Include every fact copied on import.
    payload = {
        "legacy_effective_id": source.pk,
        "project_id": source.project_id,
        "month": source.month.isoformat(),
        "person_key": source.person_key,
        "role": source.role,
        "row_id": source.row_id,
        "values": source.values,
        "effective_at": source.effective_at.isoformat(),
        "row": {
            "person_key": row.person_key,
            "employee_no": row.employee_no,
            "name": row.name,
            "role": row.role,
            "ordinal": row.ordinal,
            "values": row.values,
            "raw_values": row.raw_values,
            "source_record_key": row.source_record_key,
        },
        "submission": {
            "id": submission.pk,
            "actor_id": submission.actor_id,
            "project_id": submission.project_id,
            "month": submission.month.isoformat(),
            "submitted_at": submission.submitted_at.isoformat(),
            "late": submission.late,
            "owner_evidence_digest": evidence_cache[submission.pk],
        },
    }
    content = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _person_id(key):
    match = re.fullmatch(r"person:([1-9][0-9]*)", key) if isinstance(key, str) else None
    # HR keys are signed 64-bit database IDs; malformed historical strings must
    # produce an inventory issue rather than an integer overflow query failure.
    if not match or len(match[1]) > 19:
        return None
    value = int(match[1])
    return value if value <= 9223372036854775807 else None


def _identity_issues(source, people):
    person_id = _person_id(source.person_key)
    person = people.get(person_id)
    issues = []
    if person is None:
        issues.append("unresolved_person")
    elif not person.employee_no or not person.employee_no.strip():
        issues.append("person_missing_employee_no")
    if not source.row.employee_no.strip():
        issues.append("missing_employee_no")
    if source.row.person_key != source.person_key or source.row.role != source.role:
        issues.append("source_identity_mismatch")
    submission = source.row.submission
    if submission.project_id != source.project_id or submission.month != source.month:
        issues.append("source_target_mismatch")
    return person, issues


def attendance_month_migration_readiness():
    """No actor or cached decision: cutover readiness reflects live legacy facts."""
    unmapped = EffectiveMonthlyAttendance.objects.exclude(
        pk__in=AttendanceLegacyMapping.objects.values("legacy_effective_id")
    ).count()
    active = _active_submissions().count() + _active_batches().count()
    changed = 0
    evidence_cache = {}
    mappings = AttendanceLegacyMapping.objects.select_related("legacy_effective__row__submission")
    for mapping in mappings.iterator(chunk_size=1000):
        if (
            _source_digest(mapping.legacy_effective, evidence_cache=evidence_cache)
            != mapping.source_digest
        ):
            changed += 1
    return {
        "ready": unmapped == 0 and active == 0 and changed == 0,
        "unmapped_count": unmapped,
        "active_legacy_count": active,
        "changed_mapping_count": changed,
    }


def _historical_owner_ids(source):
    roster = source.row.submission.roster_snapshot
    if not isinstance(roster, list):
        return set()
    return {
        person_id
        for item in roster
        if isinstance(item, dict)
        and isinstance(item.get("roles"), list)
        and "PM" in item["roles"]
        and (person_id := _person_id(item.get("person_key"))) is not None
    }


@transaction.atomic
def preflight_attendance_month_legacy():
    """Safe operator inventory; no names, source payloads, or payroll amounts."""
    if connection.vendor == "postgresql" and not connection.savepoint_ids:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    sources = list(_legacy_sources().order_by("pk"))
    person_ids = {_person_id(source.person_key) for source in sources}
    historical_owners = {}
    for source in sources:
        if source.row.submission_id not in historical_owners:
            historical_owners[source.row.submission_id] = _historical_owner_ids(source)
    candidate_ids = set().union(*historical_owners.values())
    people = Person.objects.in_bulk((person_ids | candidate_ids) - {None})
    mappings = {
        item.legacy_effective_id: item
        for item in AttendanceLegacyMapping.objects.select_related("month_effective__month")
    }
    groups = Counter((source.project_id, source.month, source.person_key) for source in sources)
    rows = []
    evidence_cache = {}
    for source in sources:
        person, issues = _identity_issues(source, people)
        candidates = sorted(historical_owners[source.row.submission_id].intersection(people))
        if not candidates:
            issues.append("owner_requires_explicit_evidence")
        if groups[(source.project_id, source.month, source.person_key)] > 1:
            issues.append("potential_new_key_collision")
        digest = _source_digest(source, evidence_cache=evidence_cache)
        mapping = mappings.get(source.pk)
        if mapping and mapping.source_digest != digest:
            issues.append("mapped_source_changed")
        rows.append(
            {
                "legacy_effective_id": source.pk,
                "source_row_id": source.row_id,
                "source_submission_id": source.row.submission_id,
                "project_id": source.project_id,
                "month": source.month.isoformat(),
                "person_id": person.pk if person else None,
                "employee_no_present": bool(source.row.employee_no.strip()),
                "role": source.role,
                "owner_candidates": [
                    {"owner_pm_id": pk, "evidence": "submission_roster_pm"} for pk in candidates
                ],
                "current_project_pm_id": source.project.pm_id,
                "mapped_owner_pm_id": mapping.month_effective.month.owner_pm_id
                if mapping
                else None,
                "source_digest": digest,
                "issues": issues,
            }
        )
    return {
        **attendance_month_migration_readiness(),
        "rows": rows,
        "active_submissions": list(
            _active_submissions()
            .order_by("pk")
            .values("id", "project_id", "month", "read_status", "approval_status")
        ),
        "active_batches": list(
            _active_batches().order_by("pk").values("id", "month", "read_status")
        ),
    }


def _validate_assignments(assignments):
    if not isinstance(assignments, list) or not assignments:
        raise HttpError(422, "explicit_attendance_legacy_mapping_required")
    seen = set()
    for item in assignments:
        if (
            not isinstance(item, dict)
            or set(item) != {"legacy_effective_id", "owner_pm_id", "source_digest"}
            or any(
                type(item.get(key)) is not int or not 1 <= item[key] <= 9223372036854775807
                for key in ("legacy_effective_id", "owner_pm_id")
            )
            or not isinstance(item.get("source_digest"), str)
            or not re.fullmatch("[0-9a-f]{64}", item["source_digest"])
            or item["legacy_effective_id"] in seen
        ):
            raise HttpError(422, "invalid_attendance_legacy_mapping")
        seen.add(item["legacy_effective_id"])


def _planned_imports(assignments, sources, people, mappings):
    planned, seen = [], set()
    evidence_cache = {}
    for item in assignments:
        source = sources.get(item["legacy_effective_id"])
        owner = people.get(item["owner_pm_id"])
        if not source or not owner:
            raise HttpError(409, "attendance_legacy_source_or_owner_missing")
        if _source_digest(source, evidence_cache=evidence_cache) != item["source_digest"]:
            raise HttpError(409, "attendance_legacy_source_changed")
        person, issues = _identity_issues(source, people)
        if issues:
            raise HttpError(409, "attendance_legacy_identity_unresolved")
        key = (owner.pk, source.month, source.project_id, person.pk)
        if key in seen:
            raise HttpError(409, "attendance_legacy_new_key_collision")
        seen.add(key)
        mapping = mappings.get(source.pk)
        if mapping:
            target = mapping.month_effective
            target_key = (
                target.month.owner_pm_id,
                target.month.month,
                target.project_id,
                target.person_id,
            )
            if mapping.source_digest != item["source_digest"] or target_key != key:
                raise HttpError(409, "attendance_legacy_mapping_changed")
        planned.append((item, source, person, key, mapping))
    return planned


@transaction.atomic
def import_attendance_month_legacy(actor, assignments, dry_run=True):
    """Explicit copies only; old rows and identity/ownership data are never updated."""
    from modules.organization.services import lock_structure_mutation

    lock_structure_mutation()
    actor = require_operation(actor, MANAGE_SCOPE)
    if getattr(settings, "ATTENDANCE_MONTH_ENABLED", False):
        raise HttpError(409, "disable_attendance_month_before_legacy_import")
    if type(dry_run) is not bool:
        raise HttpError(422, "invalid_attendance_legacy_dry_run")
    _validate_assignments(assignments)
    ids = [item["legacy_effective_id"] for item in assignments]
    project_ids = EffectiveMonthlyAttendance.objects.filter(pk__in=ids).values("project_id")
    # Legacy writers take Project before submission/effective locks. Preserve that
    # order, sorting every lock set; v231 native writes are disabled during import.
    list(Project.objects.select_for_update().filter(pk__in=project_ids).order_by("pk"))
    if _active_submissions().exists() or _active_batches().exists():
        raise HttpError(409, "active_legacy_attendance_requires_resolution")
    sources = {
        source.pk: source
        for source in _legacy_sources()
        .select_for_update(of=("self",))
        .filter(pk__in=ids)
        .order_by("pk")
    }
    people = Person.objects.in_bulk(
        {item["owner_pm_id"] for item in assignments}
        | {_person_id(source.person_key) for source in sources.values()} - {None}
    )
    mappings = {
        mapping.legacy_effective_id: mapping
        for mapping in AttendanceLegacyMapping.objects.select_for_update(of=("self",))
        .select_related("month_effective__month")
        .filter(legacy_effective_id__in=ids)
        .order_by("pk")
    }
    planned = _planned_imports(assignments, sources, people, mappings)
    month_keys = sorted({(key[0], key[1]) for _, _, _, key, _ in planned})
    needed = {key[:2] for _, _, _, key, mapping in planned if not mapping}
    months = {}
    # Existing and absent months participate in the same order. Locking every
    # existing month first can invert that order when another import creates an
    # earlier month concurrently. Any later collision rolls back these copies.
    for month_key in month_keys:
        query = AttendanceMonth.objects.select_for_update()
        if not dry_run and month_key in needed:
            month, _ = query.get_or_create(owner_pm_id=month_key[0], month=month_key[1])
        else:
            month = query.filter(owner_pm_id=month_key[0], month=month_key[1]).first()
        if month:
            months[month_key] = month
    existing_targets = {
        (target.month.owner_pm_id, target.month.month, target.project_id, target.person_id): target
        for target in AttendanceMonthEffective.objects.select_for_update(of=("self",))
        .select_related("month")
        .filter(month__in=[month.pk for month in months.values()])
        .order_by("pk")
    }
    for _, _, _, key, mapping in planned:
        target = existing_targets.get(key)
        if target and (not mapping or target.pk != mapping.month_effective_id):
            raise HttpError(409, "attendance_legacy_new_key_collision")
    # No row/version is created until the complete mapping passes collision checks.
    items = []
    for item, source, person, key, mapping in planned:
        effective_id = mapping.month_effective_id if mapping else None
        if not dry_run and not mapping:
            month_key = key[:2]
            month = months[month_key]
            submission = source.row.submission
            change = AttendanceMonthChange.objects.create(
                month=month,
                actor_id=submission.actor_id,
                submitted_at=submission.submitted_at,
                late=submission.late,
                kind="MIGRATION",
                status="APPLIED",
                idempotency_key=uuid4(),
                source_snapshot={
                    "legacy_effective_id": source.pk,
                    "source_digest": item["source_digest"],
                },
                intent={"legacy_effective_id": source.pk, "owner_pm_id": key[0]},
                valid_count=1,
                dispatch_status="DISPATCHED",
                finished_at=source.effective_at,
            )
            row = AttendanceMonthRow.objects.create(
                change=change,
                ordinal=source.row.ordinal,
                project_id=source.project_id,
                person=person,
                employee_no=source.row.employee_no,
                name=source.row.name,
                role=source.role,
                values=source.row.values,
                raw_values=source.row.raw_values,
                scope_snapshot={"legacy_effective_id": source.pk, "assigned_by_id": actor.pk},
                source_record_key=source.row.source_record_key,
            )
            effective = AttendanceMonthEffective.objects.create(
                month=month,
                project_id=source.project_id,
                person=person,
                row=row,
                values=source.values,
                submitted_at=submission.submitted_at,
                effective_at=source.effective_at,
            )
            AttendanceLegacyMapping.objects.create(
                legacy_effective=source,
                month_effective=effective,
                source_digest=item["source_digest"],
                actor=actor,
            )
            effective_id = effective.pk
        items.append(
            {
                "legacy_effective_id": source.pk,
                "owner_pm_id": key[0],
                "month_effective_id": effective_id,
                "existing": bool(mapping),
            }
        )
    existing_count = sum(item["existing"] for item in items)
    return {
        "dry_run": dry_run,
        "imported_count": len(items) - existing_count,
        "existing_count": existing_count,
        "items": items,
    }
