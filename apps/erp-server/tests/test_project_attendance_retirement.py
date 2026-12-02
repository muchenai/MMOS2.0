"""Exercise the irreversible migration against a private PostgreSQL schema on a test DB."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.db import OperationalError, connections, transaction
from django.db.migrations.exceptions import IrreversibleError
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from modules.annotation.migrations._attendance_retirement import (
    APPROVAL_TYPE,
    APPROVALS,
    BASE_TARGETS,
    LEGACY,
    MODERN,
    OBJECT_TYPE,
    RetirementSnapshot,
    source_digest,
)
from modules.annotation.migrations._attendance_retirement_archive import (
    ARCHIVE_ENV,
    KEY_ENV,
    RetirementError,
    canonical,
    checked_archive,
)

pytestmark = pytest.mark.django_db(databases="__all__")

FINAL = ("annotation", "0164_retire_project_attendance")
MIGRATION = import_module("modules.annotation.migrations.0164_retire_project_attendance")
WHEN = datetime(2026, 10, 3, 11, 59, 58, 123456, tzinfo=UTC)
MONTH = date(2026, 9, 1)


def test_frozen_digest_matches_compatibility_preflight():
    submission = SimpleNamespace(
        pk=11,
        actor_id=21,
        project_id=31,
        month=MONTH,
        submitted_at=WHEN,
        late=True,
        roster_snapshot=[{"roles": ["PM"], "person_key": "person:17"}],
    )
    row = SimpleNamespace(
        submission=submission,
        person_key="person:41",
        employee_no="fixture",
        name="样例",
        role="QC",
        ordinal=7,
        values={"days": "2"},
        raw_values={"days": "2.00"},
        source_record_key="key",
    )
    source = SimpleNamespace(
        pk=51,
        project_id=31,
        month=MONTH,
        person_key=row.person_key,
        role=row.role,
        row_id=61,
        row=row,
        values={"days": "2", "wage": "5"},
        effective_at=WHEN + timedelta(days=1),
    )
    # Independently generated with the exact preflight at 85557431.
    assert (
        source_digest(source, {})
        == "ca0bb75901a0796b8eff4c4a819e7cfbc26e18ce66f207182105df354ecca994"
    )


def install_predecessor(connection):
    loader = MigrationExecutor(None).loader
    previous = [n for n in loader.graph.leaf_nodes() if FINAL not in loader.graph.forwards_plan(n)]
    targets = [*previous, *BASE_TARGETS]
    state = loader.project_state(targets)
    dependencies = set()

    def include(model):
        if model in dependencies or model._meta.auto_created:
            return
        dependencies.add(model)
        for field in (*model._meta.local_fields, *model._meta.local_many_to_many):
            if field.is_relation:
                include(field.related_model)
                if field.many_to_many:
                    include(field.remote_field.through)

    for app, names in {
        "annotation": (*LEGACY, *MODERN),
        "approval": APPROVALS,
        "audit": ("BusinessOperation",),
        "iam": ("RoleProfile", "PermissionScope"),
    }.items():
        for name in names:
            include(state.apps.get_model(app, name))
    # The normal pytest database already installed the full graph including 0163.
    # Materialize just the touched predecessor models and their real FK constraints
    # in a second schema. All subsequent operations run through MigrationExecutor.
    with connection.schema_editor() as editor:
        for model in sorted(dependencies, key=lambda m: m._meta.label):
            editor.create_model(model)
        immutable = import_module("modules.audit.migrations.0005_business_operation_immutable")
        immutable.Migration.operations[0].database_forwards("audit", editor, state, state)
    recorder = MigrationRecorder(connection)
    recorder.ensure_schema()
    applied = {ancestor for node in targets for ancestor in loader.graph.forwards_plan(node)}
    recorder.migration_qs.bulk_create(
        [recorder.Migration(app=app, name=name) for app, name in sorted(applied)]
    )
    return state


@pytest.fixture(scope="module")
def previous_release(django_db_setup, django_db_blocker):
    # Never take an installed final database backwards or write to its public tables.
    with django_db_blocker.unblock():
        primary = connections["default"]
        assert primary.vendor == "postgresql" and primary.settings_dict["NAME"].startswith("test_")
        schema = f"test_att_retire_{uuid4().hex}"
        alias = schema
        with primary.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
        config = deepcopy(primary.settings_dict)
        config["OPTIONS"]["options"] = f"-c search_path={schema}"
        connections.databases[alias] = config
        connection = connections[alias]
        try:
            yield connection, install_predecessor(connection)
        finally:
            connection.close()
            del connections[alias]
            del connections.databases[alias]
            with primary.cursor() as cursor:
                cursor.execute(f'DROP SCHEMA "{schema}" CASCADE')


@pytest.fixture
def case(previous_release, tmp_path, monkeypatch):
    connection, state = previous_release
    snapshot = RetirementSnapshot(state.apps, connection)
    key = tmp_path / "key"
    key.write_bytes(Fernet.generate_key())
    archive = tmp_path / "archive.bin"
    monkeypatch.setenv(ARCHIVE_ENV, str(archive))
    monkeypatch.setenv(KEY_ENV, str(key))
    tables = {state.apps.get_model("annotation", name)._meta.db_table for name in LEGACY}

    def seal():
        snapshot.lock()
        snapshot.require_settled()
        return checked_archive(archive, key, snapshot.sections, create=True)

    def migrate():
        return MigrationExecutor(connection).migrate([FINAL], state=state.clone())

    def fingerprint():
        result = []
        for name in LEGACY:
            records = snapshot.query(name).order_by("pk").values()
            result.append(hashlib.sha256(canonical(list(records))).digest())
        return result

    def blocked(reason):
        before = fingerprint()
        with pytest.raises(RetirementError, match=reason):
            migrate()
        assert FINAL not in MigrationExecutor(connection).loader.applied_migrations
        assert tables <= set(connection.introspection.table_names())
        assert fingerprint() == before

    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        yield SimpleNamespace(
            connection=connection,
            snapshot=snapshot,
            query=snapshot.query,
            key=key,
            archive=archive,
            seal=seal,
            migrate=migrate,
            blocked=blocked,
            tables=tables,
        )
        transaction.set_rollback(True, using=connection.alias)


@pytest.fixture
def history(case):
    q = case.query
    actor = q("User", "iam").create(username="source-operator")
    maintainer = q("User", "iam").create(username="import-operator")
    people = q("Person", "hr")
    owner = people.create(name="Synthetic owner", employee_no="archive-owner")
    person = people.create(name="Synthetic person", employee_no="archive-employee")
    project = q("Project").create(
        project_code="ARCHIVE",
        project_name="Synthetic project",
        customer=q("Customer").create(customer_name="Synthetic customer"),
    )
    batch = q("AttendanceBatch").create(
        actor=actor,
        month=MONTH,
        created_at=WHEN,
        confirmed_at=WHEN,
        read_status="SUCCEEDED",
        idempotency_key=uuid4(),
        intent={},
    )
    q("AttendanceBatchRow").create(
        batch=batch, source_row=9, project=project, raw_values={"note": "private source marker"}
    )
    submission = q("MonthlyAttendanceSubmission").create(
        batch=batch,
        project=project,
        month=MONTH,
        actor=actor,
        submitted_at=WHEN,
        late=True,
        source_kind="ONLINE",
        intent={},
        idempotency_key=uuid4(),
        read_status="SUCCEEDED",
        approval_status="APPROVED",
        roster_snapshot=[{"roles": ["PM"], "person_key": f"person:{owner.pk}"}],
    )
    row = q("MonthlyAttendanceRow").create(
        submission=submission,
        ordinal=7,
        source_record_key="private source key",
        person_key=f"person:{person.pk}",
        employee_no=person.employee_no,
        name="Original name",
        role="QC",
        raw_values={"attendance_days": "2.00"},
        values={"attendance_days": "2"},
    )
    source = q("EffectiveMonthlyAttendance").create(
        project=project,
        month=MONTH,
        person_key=row.person_key,
        role=row.role,
        row=row,
        values={**row.values, "wage_days": "5"},
        effective_at=WHEN + timedelta(days=1),
    )
    month = q("AttendanceMonth").create(owner_pm=owner, month=MONTH)
    digest = source_digest(source, {})
    change = q("AttendanceMonthChange").create(
        month=month,
        actor=actor,
        submitted_at=WHEN,
        late=True,
        kind="MIGRATION",
        status="APPLIED",
        idempotency_key=uuid4(),
        source_snapshot={"legacy_effective_id": source.pk, "source_digest": digest},
        intent={"legacy_effective_id": source.pk, "owner_pm_id": owner.pk},
        valid_count=1,
        dispatch_status="DISPATCHED",
        finished_at=source.effective_at,
    )
    original = q("AttendanceMonthRow").create(
        change=change,
        ordinal=row.ordinal,
        project=project,
        person=person,
        employee_no=row.employee_no,
        name=row.name,
        role=row.role,
        values=row.values,
        raw_values=row.raw_values,
        scope_snapshot={"legacy_effective_id": source.pk, "assigned_by_id": maintainer.pk},
        source_record_key=row.source_record_key,
    )
    target = q("AttendanceMonthEffective").create(
        month=month,
        project=project,
        person=person,
        row=original,
        values=source.values,
        submitted_at=WHEN,
        effective_at=source.effective_at,
    )
    mapping = q("AttendanceLegacyMapping").create(
        legacy_effective=source, month_effective=target, source_digest=digest, actor=maintainer
    )
    return SimpleNamespace(**locals())


def amend(f, *, remove=False, kind="ROW_EDIT"):
    at = WHEN + timedelta(days=f.target.version + 2)
    change = f.q("AttendanceMonthChange").create(
        month=f.month,
        actor=f.maintainer,
        submitted_at=at,
        finished_at=at,
        kind="ONLINE" if remove else kind,
        status="APPLIED",
        idempotency_key=uuid4(),
    )
    row = f.q("AttendanceMonthRow").create(
        change=change,
        ordinal=1,
        project=f.project,
        person=f.person,
        action="REMOVE" if remove else "UPSERT",
        values=f.target.values if remove else {"attendance_days": "3"},
        expected_effective_id=f.target.pk,
        expected_effective_version=f.target.version,
    )
    f.target.row, f.target.submitted_at, f.target.effective_at = row, at, at
    f.target.is_removed, f.target.version, f.target.values = (
        remove,
        f.target.version + 1,
        row.values,
    )
    f.target.save(using=f.case.connection.alias)
    return row


def test_empty_install_without_archive_creates_permissions_and_cannot_reverse(case, monkeypatch):
    monkeypatch.delenv(ARCHIVE_ENV)
    monkeypatch.delenv(KEY_ENV)
    state = case.migrate()
    assert case.tables.isdisjoint(case.connection.introspection.table_names())
    assert not {m.__name__ for m in state.apps.get_app_config("annotation").get_models()} & set(
        LEGACY
    )
    codes = (
        case.query("Permission", "auth")
        .filter(content_type__app_label="annotation", content_type__model="attendancemonth")
        .values_list("codename", flat=True)
    )
    assert set(dict(MIGRATION.TRANSFERRED_PERMISSIONS)) <= set(codes)
    with pytest.raises(IrreversibleError):
        MigrationExecutor(case.connection).migrate([BASE_TARGETS[0]])
    assert case.tables.isdisjoint(case.connection.introspection.table_names())


def test_complete_archive_contains_receipts_closed_approvals_and_immutable_audit(case, history):
    f = history
    rejected = f.q("MonthlyAttendanceSubmission").create(
        project=f.project,
        month=MONTH,
        actor=f.actor,
        submitted_at=WHEN,
        source_kind="MANUAL",
        kind="EDIT",
        intent={},
        idempotency_key=uuid4(),
        read_status="SUCCEEDED",
        approval_status="REJECTED",
        edited_from=f.row,
        review_reason="private rejection reason",
    )
    f.q("MonthlyAttendanceRow").create(
        submission=rejected, ordinal=1, replaces=f.row, errors=["historical error"]
    )
    instance = f.q("ApprovalInstance", "approval").create(
        approval_type=APPROVAL_TYPE, object_type=OBJECT_TYPE, object_id=rejected.pk, status="RETURN"
    )
    task = f.q("ApprovalTask", "approval").create(instance=instance, status="RETURN", round=1)
    action = f.q("ApprovalAction", "approval").create(
        instance=instance, actor=f.actor, status="RETURN", reason=rejected.review_reason
    )
    audit = f.q("BusinessOperation", "audit").create(
        object_type=OBJECT_TYPE,
        object_id=rejected.pk,
        action="monthly_attendance.review",
        reason=rejected.review_reason,
    )
    count = case.seal()
    encrypted = case.archive.read_bytes()
    assert b"private" not in encrypted and b"sha256" not in encrypted
    assert case.seal() == count and case.archive.read_bytes() == encrypted
    box = Fernet(case.key.read_bytes())
    sections = {}
    for token in encrypted.splitlines():
        name, record = json.loads(box.decrypt(token))
        sections.setdefault(name, []).append(record)
    receipt = sections["ImportReceipt"][0]
    assert (
        receipt["legacy_batch_id"],
        receipt["legacy_submission_id"],
        receipt["legacy_row_id"],
        receipt["legacy_effective_id"],
        receipt["month_effective_id"],
    ) == (f.batch.pk, f.submission.pk, f.row.pk, f.source.pk, f.target.pk)
    assert (
        receipt["migration_change"]["id"] == f.change.pk
        and receipt["migration_row"]["id"] == f.original.pk
    )
    manifest = sections.pop("manifest")[0]["sections"]
    for name, entries in sections.items():
        digest = hashlib.sha256(
            b"".join(canonical([name, record]) + b"\n" for record in entries)
        ).hexdigest()
        assert manifest[name] == {"count": len(entries), "sha256": digest}
    assert sections["MonthlyAttendanceSubmission"][-1]["edited_from_id"] == f.row.pk
    assert sections["ApprovalAction"][0]["reason"] == rejected.review_reason
    assert sections["EffectiveMonthlyAttendance"][0]["values"] != receipt["migration_row"]["values"]
    case.migrate()
    assert case.tables.isdisjoint(case.connection.introspection.table_names())
    assert f.q("AttendanceMonthEffective").get(pk=f.target.pk).values == f.source.values
    assert f.q("ApprovalTask", "approval").get(pk=task.pk).instance_id == instance.pk
    assert f.q("ApprovalAction", "approval").get(pk=action.pk).reason == rejected.review_reason
    assert f.q("BusinessOperation", "audit").get(pk=audit.pk).reason == rejected.review_reason


def test_history_without_any_effectives_still_needs_matching_archive_and_can_retry(case):
    q = case.query
    actor = q("User", "iam").create(username="historical-only")
    batch = q("AttendanceBatch").create(
        actor=actor,
        month=MONTH,
        created_at=WHEN,
        read_status="FAILED",
        idempotency_key=uuid4(),
        intent={},
        error_code="initial",
    )
    case.blocked("archive_file_required")
    counts = case.seal()
    assert counts["ImportReceipt"] == 0 and counts["AttendanceBatch"] == 1
    q("AttendanceBatch").filter(pk=batch.pk).update(error_code="altered")
    case.blocked("archive_mismatch")
    with pytest.raises(RetirementError, match="archive_mismatch"):
        case.seal()
    q("AttendanceBatch").filter(pk=batch.pk).update(error_code="initial")
    case.migrate()


@pytest.mark.parametrize("mutation", ["byte", "truncate", "append", "wrong_key"])
def test_unreadable_archive_rolls_back_and_can_retry(case, history, mutation):
    case.seal()
    saved, key = case.archive.read_bytes(), case.key.read_bytes()
    if mutation == "wrong_key":
        case.key.write_bytes(Fernet.generate_key())
    else:
        damaged = {"byte": b"X" + saved[1:], "truncate": saved[:-20], "append": saved + b"extra"}
        case.archive.write_bytes(damaged[mutation])
    case.blocked("archive_(mismatch|authentication_failed)")
    case.archive.write_bytes(saved)
    case.key.write_bytes(key)
    case.migrate()


@pytest.mark.parametrize(
    "stage", ["submission", "review", "batch", "orphan_instance", "orphan_task", "detached_task"]
)
def test_unfinished_business_blocks_with_or_without_existing_submissions(case, history, stage):
    f = history
    case.seal()
    if stage == "submission":
        f.q("MonthlyAttendanceSubmission").update(read_status="RUNNING")
    elif stage == "review":
        f.q("MonthlyAttendanceSubmission").update(approval_status="PENDING_REVIEW")
    elif stage == "batch":
        f.q("AttendanceBatch").update(confirmed_at=None)
    elif stage == "detached_task":
        f.q("ApprovalTask", "approval").create(
            status="PENDING", details={"approval_type": APPROVAL_TYPE}
        )
    else:
        instance = f.q("ApprovalInstance", "approval").create(
            approval_type=APPROVAL_TYPE,
            object_type=OBJECT_TYPE,
            object_id=f.submission.pk + 1,
            status="PENDING" if stage == "orphan_instance" else "APPROVE",
        )
        if stage == "orphan_task":
            f.q("ApprovalTask", "approval").create(instance=instance, status="PENDING")
    case.blocked("retirement_open_")


@pytest.mark.parametrize("legacy_identity", ["external", "second_role"])
def test_unrepresentable_effective_is_not_archived_as_inactive(case, history, legacy_identity):
    f = history
    external = legacy_identity == "external"
    key = "external:17" if external else f.row.person_key
    submission = f.q("MonthlyAttendanceSubmission").create(
        project=f.project,
        month=MONTH,
        actor=f.actor,
        submitted_at=WHEN,
        late=False,
        source_kind="ROSTER",
        intent={},
        idempotency_key=uuid4(),
        read_status="SUCCEEDED",
        approval_status="NOT_REQUIRED",
        finished_at=WHEN,
    )
    row = f.q("MonthlyAttendanceRow").create(
        submission=submission,
        ordinal=1,
        person_key=key,
        employee_no="" if external else f.row.employee_no,
        role="ANNOTATOR",
        updated=True,
        effective_at=WHEN,
        values={"attendance_days": "1"},
    )
    f.q("EffectiveMonthlyAttendance").create(
        project=f.project,
        month=MONTH,
        person_key=key,
        role=row.role,
        row=row,
        values=row.values,
        effective_at=WHEN,
    )
    with pytest.raises(RetirementError, match="retirement_unmapped_effective"):
        case.seal()
    assert not case.archive.exists()
    case.blocked("archive_file_required")


def test_detached_pending_task_requires_identifiable_business_type(case):
    tasks = case.query("ApprovalTask", "approval")
    unknown = tasks.create(
        status="PENDING", details={"snapshot": {"project_id": 9, "month": "2026-09", "version": 1}}
    )
    other = tasks.create(
        status="PENDING", details={"snapshot": {"approval_type": "PM_MONTH_ATTENDANCE"}}
    )
    case.blocked(f"retirement_open_unclassified_approval_task id={unknown.pk}")
    tasks.filter(pk=unknown.pk).update(details={"approval_type": "PROJECT_QUOTATION"})
    case.migrate()
    assert tasks.filter(pk__in=[unknown.pk, other.pk], status="PENDING").count() == 2


def test_pending_orphan_instance_in_otherwise_empty_old_database_blocks(case):
    case.query("ApprovalInstance", "approval").create(
        approval_type=APPROVAL_TYPE, object_id=999, status="PENDING"
    )
    case.blocked("open_approval_instance")


@pytest.mark.parametrize(
    "mutation",
    ["unmapped", "source_drift", "target_reuse", "missing_change", "duplicate_change", "extra_row"],
)
def test_compatibility_archive_refuses_incomplete_or_ambiguous_import(case, history, mutation):
    f = history
    if mutation == "unmapped":
        f.q("AttendanceLegacyMapping").all().delete()
    elif mutation == "source_drift":
        f.q("MonthlyAttendanceSubmission").update(roster_snapshot=[])
    elif mutation == "target_reuse":
        other = f.q("MonthlyAttendanceRow").create(submission=f.submission, ordinal=8, role="OTHER")
        source = f.q("EffectiveMonthlyAttendance").create(
            project=f.project,
            month=MONTH,
            person_key=f.row.person_key,
            role=other.role,
            row=other,
            effective_at=WHEN,
        )
        f.q("AttendanceLegacyMapping").create(
            legacy_effective=source,
            month_effective=f.target,
            actor=f.maintainer,
            source_digest=source_digest(source, {}),
        )
    elif mutation == "missing_change":
        f.q("AttendanceMonthChange").update(kind="ONLINE")
    elif mutation == "duplicate_change":
        f.change.pk = None
        f.change.idempotency_key = uuid4()
        f.change.save(using=case.connection.alias)
    else:
        f.q("AttendanceMonthRow").create(change=f.change, ordinal=2)
    with pytest.raises(RetirementError):
        case.seal()
    assert not case.archive.exists()
    case.blocked("archive_file_required")


@pytest.mark.parametrize(
    "mutation",
    [
        "status",
        "owner",
        "actor",
        "time",
        "role",
        "candidate_values",
        "raw_values",
        "assignment",
        "effective_values",
        "person",
    ],
)
def test_final_migration_rechecks_import_against_original_source(case, history, mutation):
    f = history
    case.seal()
    if mutation == "status":
        f.q("AttendanceMonthChange").update(status="FAILED")
    elif mutation == "owner":
        f.q("AttendanceMonth").update(owner_pm_id=f.person.pk)
    elif mutation == "actor":
        f.q("AttendanceMonthChange").update(actor_id=f.maintainer.pk)
    elif mutation == "time":
        f.q("AttendanceMonthChange").update(
            finished_at=f.source.effective_at + timedelta(microseconds=1)
        )
    elif mutation == "role":
        f.q("AttendanceMonthRow").update(role="OTHER")
    elif mutation == "candidate_values":
        f.q("AttendanceMonthRow").update(values=f.source.values)
    elif mutation == "raw_values":
        f.q("AttendanceMonthRow").update(raw_values={})
    elif mutation == "assignment":
        f.q("AttendanceMonthRow").update(
            scope_snapshot={"legacy_effective_id": f.source.pk, "assigned_by_id": f.actor.pk}
        )
    elif mutation == "effective_values":
        f.q("AttendanceMonthEffective").update(values=f.row.values)
    else:
        f.q("AttendanceMonthEffective").update(person_id=f.owner.pk)
    case.blocked("retirement_import_")


@pytest.mark.parametrize("remove", [False, True])
def test_amendments_before_and_after_archiving_keep_original_receipt(case, history, remove):
    f = history
    amend(f)
    case.seal()
    amended = amend(f, remove=remove)
    case.migrate()
    current = f.q("AttendanceMonthEffective").get(pk=f.target.pk)
    assert current.is_removed == remove and current.version == 3 and current.row_id == amended.pk
    assert f.q("AttendanceMonthRow").get(pk=f.original.pk).values == f.row.values


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_id",
        "version_gap",
        "broken_link",
        "status",
        "current_values",
        "removed_flag",
        "backdated",
        "remove_values",
        "lost_original",
    ],
)
def test_invalid_amendment_evidence_cannot_authorize_dropping_history(case, history, mutation):
    f = history
    case.seal()
    first = amend(f)
    last = amend(f, remove=True)
    if mutation == "wrong_id":
        f.q("AttendanceMonthRow").filter(pk=last.pk).update(expected_effective_id=f.target.pk + 1)
    elif mutation == "version_gap":
        f.q("AttendanceMonthRow").filter(pk=first.pk).update(expected_effective_version=0)
    elif mutation == "broken_link":
        f.q("AttendanceMonthRow").filter(pk=first.pk).update(person_id=f.owner.pk)
    elif mutation == "status":
        f.q("AttendanceMonthChange").filter(pk=last.change_id).update(status="REJECTED")
    elif mutation == "current_values":
        f.q("AttendanceMonthEffective").update(values=f.source.values)
    elif mutation == "removed_flag":
        f.q("AttendanceMonthEffective").update(is_removed=False)
    elif mutation == "backdated":
        f.q("AttendanceMonthChange").filter(pk=first.change_id).update(
            submitted_at=WHEN - timedelta(days=1)
        )
    elif mutation == "remove_values":
        f.q("AttendanceMonthRow").filter(pk=last.pk).update(values=f.source.values)
        f.q("AttendanceMonthEffective").update(values=f.source.values)
    else:
        f.q("AttendanceMonthRow").filter(pk=f.original.pk).delete()
    case.blocked("retirement_(current_effective|effective_version_chain|unique_import_row)")


@pytest.mark.parametrize("next_action", ["REMOVE", "ROW_EDIT", "ROSTER"])
def test_only_native_republication_can_restore_a_removed_target(case, history, next_action):
    case.seal()
    amend(history, remove=True)
    amended = amend(history, remove=next_action == "REMOVE", kind=next_action)
    if next_action == "ROSTER":
        case.migrate()
        current = case.query("AttendanceMonthEffective").get(pk=history.target.pk)
        assert current.row_id == amended.pk and not current.is_removed
    else:
        case.blocked("retirement_effective_version_chain_broken")


def test_partial_ddl_failure_restores_fields_tables_and_permissions(case, history, monkeypatch):
    case.seal()
    old = case.query("ContentType", "contenttypes").create(
        app_label="annotation", model="monthlyattendancesubmission"
    )
    permissions = case.query("Permission", "auth")
    kept = permissions.create(content_type=old, codename="view_monthly_attendance", name="legacy")
    editor_class = case.connection.SchemaEditorClass
    delete_model = editor_class.delete_model
    dropped = []

    def interrupt(editor, model):
        if model._meta.model_name == "monthlyattendancesubmission":
            raise RetirementError("test_interrupted_after_three_drops")
        delete_model(editor, model)
        dropped.append(model._meta.model_name)

    with monkeypatch.context() as patch:
        patch.setattr(editor_class, "delete_model", interrupt)
        case.blocked("test_interrupted_after_three_drops")
    assert dropped == [
        "attendancelegacymapping",
        "effectivemonthlyattendance",
        "monthlyattendancerow",
    ]
    assert permissions.get(pk=kept.pk).content_type_id == old.pk
    assert (
        case.query("MonthlyAttendanceSubmission").get(pk=history.submission.pk).edited_from_id
        is None
    )
    case.migrate()


def test_permissions_keep_primary_keys_user_group_role_and_scopes(case, history):
    q = case.query
    old_ct = q("ContentType", "contenttypes").get_or_create(
        app_label="annotation", model="monthlyattendancesubmission"
    )[0]
    group = q("Group", "auth").create(name="Historical role")
    role = q("RoleProfile", "iam").create(group=group)
    original_ids = {}
    for code, name in MIGRATION.TRANSFERRED_PERMISSIONS:
        permission = q("Permission", "auth").create(content_type=old_ct, codename=code, name=name)
        history.actor.user_permissions.add(permission)
        group.permissions.add(permission)
        role.permissions.add(permission)
        q("PermissionScope", "iam").create(
            permission=permission, person=history.person, scope="self"
        )
        original_ids[code] = permission.pk
    case.seal()
    case.migrate()
    permissions = q("Permission", "auth").filter(
        content_type__app_label="annotation",
        content_type__model="attendancemonth",
        codename__in=original_ids,
    )
    assert dict(permissions.values_list("codename", "pk")) == original_ids
    for relation in (history.actor.user_permissions, group.permissions, role.permissions):
        assert set(relation.using(case.connection.alias).values_list("pk", flat=True)) == set(
            original_ids.values()
        )
    scopes = q("PermissionScope", "iam").filter(person=history.person, scope="self")
    assert set(scopes.values_list("permission_id", flat=True)) == set(original_ids.values())


def test_permission_conflict_rolls_back_earlier_transfers_and_all_six_tables(case, history):
    q = case.query
    content_types = q("ContentType", "contenttypes")
    old = content_types.get_or_create(app_label="annotation", model="monthlyattendancesubmission")[
        0
    ]
    new = content_types.get_or_create(app_label="annotation", model="attendancemonth")[0]
    permissions = q("Permission", "auth")
    first, conflict = "view_monthly_attendance", "review_monthly_attendance"
    kept = permissions.create(content_type=old, codename=first, name="first")
    permissions.create(content_type=old, codename=conflict, name="old")
    duplicate = permissions.create(content_type=new, codename=conflict, name="duplicate")
    case.seal()
    case.blocked("permission_conflict")
    assert permissions.get(pk=kept.pk).content_type_id == old.pk
    duplicate.delete(using=case.connection.alias)
    case.migrate()
    assert permissions.get(pk=kept.pk).content_type_id == new.pk


def test_writers_excluded_between_verification_and_drop(case, history, monkeypatch):
    case.seal()
    check = MIGRATION.checked_archive
    tables = [
        history.submission._meta.db_table,
        history.target._meta.db_table,
        case.query("ApprovalTask", "approval").model._meta.db_table,
    ]

    def attempt_write(table):
        other = connections[case.connection.alias]
        try:
            with (
                pytest.raises(OperationalError) as error,
                transaction.atomic(using=other.alias),
                other.cursor() as cursor,
            ):
                cursor.execute("SET LOCAL lock_timeout = '150ms'")
                cursor.execute(f'UPDATE "{table}" SET id=id WHERE id=%s', [history.submission.pk])
            return error.value.__cause__.sqlstate
        finally:
            other.close()

    def check_while_writing(*args):
        result = check(*args)
        with ThreadPoolExecutor(max_workers=3) as pool:
            assert list(pool.map(attempt_write, tables)) == ["55P03"] * len(tables)
        return result

    monkeypatch.setattr(MIGRATION, "checked_archive", check_while_writing)
    case.migrate()
