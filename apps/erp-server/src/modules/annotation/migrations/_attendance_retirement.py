"""Frozen historical ORM checks for the permanent retirement of project attendance."""

import hashlib
from collections import defaultdict

from django.db.models import Count, Q
from django.db.models.fields.json import KT
from django.db.models.functions import Concat

from ._attendance_retirement_archive import RetirementError, canonical

BASE_TARGETS = (
    ("annotation", "0163_merge_cost_preview_histories"),
    ("approval", "0006_quotationapprovalpolicy_and_more"),
    ("audit", "0007_businessoperation_client_source_and_more"),
    ("auth", "0012_alter_user_first_name_max_length"),
    ("contenttypes", "0002_remove_content_type_name"),
)
LEGACY = (
    "AttendanceBatch",
    "AttendanceBatchRow",
    "MonthlyAttendanceSubmission",
    "MonthlyAttendanceRow",
    "EffectiveMonthlyAttendance",
    "AttendanceLegacyMapping",
)
MODERN = (
    "AttendanceMonth",
    "AttendanceMonthChange",
    "AttendanceMonthRow",
    "AttendanceMonthEffective",
)
APPROVALS = ("ApprovalInstance", "ApprovalTask", "ApprovalAction")
APPROVAL_TYPE = "PROJECT_MONTHLY_ATTENDANCE"
OBJECT_TYPE = "monthly_attendance_submission"
OPEN_APPROVAL = ("ACTIVE", "PENDING", "PENDING_REVIEW")
NATIVE_KINDS = ("ONLINE", "ROW_EDIT", "ROSTER")


def source_digest(source, roster_digests):
    """Exact preflight/import digest at 85557431, including microsecond precision."""
    row, submission = source.row, source.row.submission
    if submission.pk not in roster_digests:
        roster_digests[submission.pk] = hashlib.sha256(
            canonical(submission.roster_snapshot)
        ).hexdigest()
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
            "owner_evidence_digest": roster_digests[submission.pk],
        },
    }
    return hashlib.sha256(canonical(payload)).hexdigest()


def _model_record(instance):
    return {
        field.attname: getattr(instance, field.attname) for field in instance._meta.concrete_fields
    }


def _pages(query):
    # Writers are excluded. Close each database cursor before yielding any rows,
    # including when a failed archive comparison rolls back a caller's savepoint.
    ordered = query.order_by("pk")
    remaining = ordered
    while page := list(remaining[:256]):
        yield page
        remaining = ordered.filter(pk__gt=page[-1].pk)


def _require(condition, code):
    if not condition:
        raise RetirementError(code)


def _receipt(mapping, row, roster_digests):
    source, target = mapping.legacy_effective, mapping.month_effective
    old_row, submission = source.row, source.row.submission
    change, month = row.change, target.month
    digest = source_digest(source, roster_digests)
    _require(mapping.source_digest == digest, "retirement_source_digest_changed")
    _require(
        submission.project_id == source.project_id == target.project_id == row.project_id
        and submission.month == source.month == month.month
        and target.department_id is None
        and row.department_id is None
        and row.person_id == target.person_id
        and old_row.person_key == source.person_key == f"person:{target.person_id}"
        and old_row.role == source.role == row.role
        and old_row.employee_no.strip(),
        "retirement_import_identity_mismatch",
    )
    _require(
        change.month_id == target.month_id
        and change.actor_id == submission.actor_id
        and change.kind == "MIGRATION"
        and change.status == "APPLIED"
        and change.version == 1
        and change.approval_type == "PM_MONTH_ATTENDANCE"
        and change.valid_count == 1
        and change.error_count == 0
        and change.dispatch_status == "DISPATCHED"
        and change.submitted_at == submission.submitted_at
        and change.late == submission.late
        and change.finished_at == source.effective_at
        and canonical(change.source_snapshot)
        == canonical({"legacy_effective_id": source.pk, "source_digest": digest})
        and canonical(change.intent)
        == canonical({"legacy_effective_id": source.pk, "owner_pm_id": month.owner_pm_id}),
        "retirement_import_change_mismatch",
    )
    _require(
        row.ordinal == old_row.ordinal
        and row.employee_no == old_row.employee_no
        and row.name == old_row.name
        and row.source_record_key == old_row.source_record_key
        and canonical(row.raw_values) == canonical(old_row.raw_values)
        and canonical(row.values) == canonical(old_row.values)
        and row.errors == []
        and row.action == "UPSERT"
        and row.expected_effective_id is None
        and row.expected_effective_version is None
        and mapping.actor_id is not None
        and canonical(row.scope_snapshot)
        == canonical({"legacy_effective_id": source.pk, "assigned_by_id": mapping.actor_id}),
        "retirement_import_row_mismatch",
    )
    return {
        "mapping_id": mapping.pk,
        "source_digest": digest,
        "legacy_submission_id": submission.pk,
        "legacy_batch_id": submission.batch_id,
        "legacy_row_id": old_row.pk,
        "legacy_effective_id": source.pk,
        "owner_pm_id": month.owner_pm_id,
        "month_id": month.pk,
        "month_effective_id": target.pk,
        "migration_change": _model_record(change),
        "migration_row": _model_record(row),
    }


def _order(row):
    return row.change.submitted_at, row.change.finished_at, row.pk


def _verify_current(source, target, original, history):
    if target.version == 1:
        _require(
            target.row_id == original.pk
            and not target.is_removed
            and canonical(target.values) == canonical(source.values)
            and target.submitted_at == original.change.submitted_at
            and target.effective_at == source.effective_at,
            "retirement_import_effective_mismatch",
        )
        return

    # Native publication advances the same effective ID exactly one version and
    # never goes backwards in (submitted_at, effective_at, row_id). A stale local
    # change can be APPLIED while its row was skipped. Keep compatible predecessors
    # per version instead of counting APPLIED rows as successful replacements.
    current = target.row
    _require(
        target.version > 1
        and current.expected_effective_version == target.version - 1
        and current.expected_effective_id == target.pk
        and current.change.status == "APPLIED"
        and current.change.submitted_at == target.submitted_at
        and current.change.finished_at == target.effective_at
        and (current.action == "REMOVE") == target.is_removed
        and canonical(current.values) == canonical(target.values),
        "retirement_current_effective_mismatch",
    )
    by_version = defaultdict(list)
    for row in history:
        if (
            row.change.month_id == target.month_id
            and row.project_id == target.project_id
            and row.department_id is None
            and row.person_id == target.person_id
            and row.change.kind in NATIVE_KINDS
            and row.change.finished_at is not None
            and row.errors == []
            and (row.action == "UPSERT" or row.action == "REMOVE" and row.change.kind == "ONLINE")
        ):
            by_version[row.expected_effective_version].append(row)
    predecessors = [(_order(original), canonical(source.values), False)]
    for version in range(1, target.version):
        next_steps = []
        for row in by_version.get(version, ()):
            if version == target.version - 1 and row.pk != current.pk:
                continue
            order, values, removing = _order(row), canonical(row.values), row.action == "REMOVE"
            if any(
                order > before
                and (not removing or values == prior_values)
                and (not removed or not removing and row.change.kind != "ROW_EDIT")
                for before, prior_values, removed in predecessors
            ):
                next_steps.append((order, values, removing))
        _require(next_steps, "retirement_effective_version_chain_broken")
        predecessors = next_steps


class RetirementSnapshot:
    def __init__(self, apps, connection):
        self.apps = apps
        self.connection = connection
        self.alias = connection.alias

    def query(self, name, app="annotation"):
        return self.apps.get_model(app, name).objects.using(self.alias)

    def _lock(self, cursor, models, mode):
        quote = self.connection.ops.quote_name
        tables = sorted(
            quote(self.apps.get_model(app, name)._meta.db_table) for app, name in models
        )
        cursor.execute(f"LOCK TABLE {', '.join(tables)} IN {mode} MODE")

    def lock(self, *, retiring=False):
        _require(
            self.connection.vendor == "postgresql" and self.connection.in_atomic_block,
            "retirement_requires_atomic_postgresql",
        )
        with self.connection.cursor() as cursor:
            self._lock(
                cursor,
                [("annotation", name) for name in LEGACY],
                "ACCESS EXCLUSIVE" if retiring else "SHARE",
            )
            self._lock(
                cursor,
                [
                    *(("annotation", name) for name in MODERN),
                    *(("approval", name) for name in APPROVALS),
                    ("audit", "BusinessOperation"),
                ],
                "SHARE",
            )
            if retiring:
                self._lock(
                    cursor,
                    [("auth", "Permission"), ("contenttypes", "ContentType")],
                    "SHARE ROW EXCLUSIVE",
                )

    def _approval_queries(self):
        marker = (
            Q(details__approval_type=APPROVAL_TYPE)
            | Q(details__object_type=OBJECT_TYPE)
            | Q(details__snapshot__approval_type=APPROVAL_TYPE)
            | Q(details__snapshot__object_type=OBJECT_TYPE)
        )
        instances = self.query("ApprovalInstance", "approval").filter(
            Q(approval_type=APPROVAL_TYPE) | Q(object_type=OBJECT_TYPE) | marker
        )
        associated = Q(instance_id__in=instances.values("pk")) | marker
        return (
            instances,
            self.query("ApprovalTask", "approval").filter(associated),
            self.query("ApprovalAction", "approval").filter(associated),
        )

    def open_items(self):
        instances, tasks, _ = self._approval_queries()
        # Legacy task snapshots normally carry project/month but no type. Once
        # detached, a pending task without any discriminator cannot be attributed.
        detached = (
            self.query("ApprovalTask", "approval")
            .filter(instance_id__isnull=True, status__in=("PENDING", "PENDING_REVIEW"))
            .alias(
                business_type=Concat(
                    KT("details__approval_type"),
                    KT("details__object_type"),
                    KT("details__snapshot__approval_type"),
                    KT("details__snapshot__object_type"),
                )
            )
            .filter(business_type="")
        )
        return {
            "submission": self.query("MonthlyAttendanceSubmission")
            .filter(Q(read_status__in=("QUEUED", "RUNNING")) | Q(approval_status="PENDING_REVIEW"))
            .values("id", "read_status", "approval_status"),
            "batch": self.query("AttendanceBatch")
            .filter(
                Q(read_status__in=("QUEUED", "RUNNING"))
                | Q(read_status="SUCCEEDED", confirmed_at__isnull=True)
            )
            .values("id", "read_status"),
            "approval_instance": instances.filter(status__in=OPEN_APPROVAL).values(
                "id", "status", "object_id"
            ),
            "approval_task": tasks.filter(status__in=OPEN_APPROVAL).values(
                "id", "status", "instance_id"
            ),
            "unclassified_approval_task": detached.values("id", "status", "instance_id"),
        }

    def require_settled(self):
        for name, pending in self.open_items().items():
            first = pending.order_by("pk").values_list("pk", flat=True).first()
            if first is not None:
                raise RetirementError(f"retirement_open_{name} id={first}")

    def _tables(self):
        for name in LEGACY:
            yield name, self.query(name)
        yield from zip(APPROVALS, self._approval_queries(), strict=True)
        yield (
            "BusinessOperation",
            self.query("BusinessOperation", "audit").filter(
                object_type__in=(OBJECT_TYPE, "attendance_batch")
            ),
        )

    def has_history(self):
        return (
            any(query.exists() for _, query in self._tables())
            or self.query("AttendanceMonthChange").filter(kind="MIGRATION").exists()
        )

    def _receipts(self):
        mappings = self.query("AttendanceLegacyMapping")
        total = mappings.count()
        _require(
            total == self.query("EffectiveMonthlyAttendance").count(),
            "retirement_unmapped_effective",
        )
        _require(
            not mappings.values("month_effective_id")
            .annotate(n=Count("pk"))
            .filter(n__gt=1)
            .exists(),
            "retirement_reused_effective_target",
        )
        imports = {}
        changes = (
            self.query("AttendanceMonthChange").filter(kind="MIGRATION").only("source_snapshot")
        )
        for page in _pages(changes):
            for change in page:
                snapshot = change.source_snapshot
                source_id = (
                    snapshot.get("legacy_effective_id") if isinstance(snapshot, dict) else None
                )
                _require(
                    type(source_id) is int and source_id > 0 and source_id not in imports,
                    "retirement_ambiguous_import_change",
                )
                imports[source_id] = change.pk
        _require(len(imports) == total, "retirement_import_change_count_mismatch")
        mappings = mappings.select_related(
            "legacy_effective__row__submission",
            "month_effective__month",
            "month_effective__row__change",
        ).order_by("pk")
        rows = self.query("AttendanceMonthRow").select_related("change")
        roster_digests = {}
        for batch in _pages(mappings):
            changes = [imports.get(mapping.legacy_effective_id) for mapping in batch]
            originals = defaultdict(list)
            for row in rows.filter(change_id__in=changes):
                originals[row.change_id].append(row)
            history = defaultdict(list)
            amended = [
                mapping.month_effective_id
                for mapping in batch
                if mapping.month_effective.version > 1
            ]
            for row in rows.filter(expected_effective_id__in=amended, change__status="APPLIED"):
                history[row.expected_effective_id].append(row)
            for mapping, change_id in zip(batch, changes, strict=True):
                candidates = originals[change_id]
                _require(len(candidates) == 1, "retirement_unique_import_row_required")
                original = candidates[0]
                receipt = _receipt(mapping, original, roster_digests)
                _verify_current(
                    mapping.legacy_effective,
                    mapping.month_effective,
                    original,
                    history[mapping.month_effective_id],
                )
                yield receipt

    def sections(self):
        for name, query in self._tables():
            yield name, (_model_record(record) for page in _pages(query) for record in page)
        yield "ImportReceipt", self._receipts()
