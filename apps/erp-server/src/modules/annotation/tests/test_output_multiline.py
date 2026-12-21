from datetime import date
from decimal import Decimal

import pytest
from django.db.models import Sum

from modules.annotation import models, services
from modules.annotation.use_cases import output_sources
from modules.integration.dto.project_tables import (
    OUTPUT_COLUMNS,
    ProjectTableRow,
    ProjectTableSnapshot,
)


def split_rows(f):
    return [
        f.row(出勤工时="4", 项目结算工时="4", 产出量="12", 子任务名称="金融质检", 备注=""),
        f.row(出勤工时="4", 项目结算工时="4", 产出量="1", 子任务名称="金融质检", 备注="支援"),
    ]


def totals():
    return models.ProjectOutputFact.objects.aggregate(
        hours=Sum("attendance_hours"), output=Sum("output_quantity")
    )


def test_same_person_day_split_rows_are_preserved_and_summed(sync_fixture):
    f = sync_fixture
    job = f.sync(split_rows(f))
    assert job.status == "SUCCEEDED" and job.error_count == 0
    assert models.ProjectOutputFact.objects.count() == 2
    assert models.ProjectOutputFact.objects.values("business_key").distinct().count() == 1
    assert totals() == {"hours": Decimal("8"), "output": Decimal("13")}
    assert (
        services.output_summary(f.actor, f.project.pk, {})["totals"]["output_quantity"]
        == "13.000000"
    )
    assert set(
        models.ProjectOutputFact.objects.values_list("normalized_fields__备注", flat=True)
    ) == {"", "支援"}


def test_multiline_replay_reordering_and_numeric_spelling_are_idempotent(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    original = list(
        models.ProjectOutputFact.objects.order_by("pk").values_list("pk", "source_record_key")
    )
    first, second = split_rows(f)
    replay = [second, ProjectTableRow("", {**first.values, "产出量": "12.00", "出勤工时": 4})]
    job = f.sync(replay)
    assert job.status == "SUCCEEDED" and job.updated_count == 0
    assert (
        list(models.ProjectOutputFact.objects.order_by("pk").values_list("pk", "source_record_key"))
        == original
    )
    assert totals()["hours"] == Decimal("8")


def test_distinct_remarks_allow_equal_numeric_rows(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(出勤工时="4", 备注="正常任务"), f.row(出勤工时="4", 备注="支援任务")])
    assert job.status == "SUCCEEDED" and models.ProjectOutputFact.objects.count() == 2


def test_distinct_blank_and_explicit_zero_rows_keep_source_identity(sync_fixture):
    f = sync_fixture
    rows = [f.row(出勤工时="4", 产出量=value, 有效产出量=value) for value in ("", "0")]
    assert f.sync(rows).status == "SUCCEEDED"
    assert totals() == {"hours": Decimal(8), "output": Decimal(0)}
    assert models.ProjectOutputFact.objects.filter(output_quantity=0).count() == 2
    replay = f.sync(rows[::-1])
    assert replay.status == "SUCCEEDED" and replay.updated_count == replay.deleted_count == 0


def test_identical_multiline_content_remains_blocked(sync_fixture):
    f = sync_fixture
    job = f.sync([f.row(产出量="12.00"), f.row(产出量=12)])
    assert job.error_count == 2 and not models.ProjectOutputFact.objects.exists()


def test_old_single_row_is_atomically_replaced_not_double_counted(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_deletion

    f = sync_fixture
    f.sync([f.row(出勤工时="8", 产出量="13")])
    old_id = models.ProjectOutputFact.objects.get().pk
    original = output_deletion.verify_output_source_deletions

    def verify(job_id):
        # Readers must never see the old 8-hour record plus two new 4-hour rows.
        assert totals()["hours"] == Decimal("8")
        assert models.ProjectOutputFact.objects.count() == 2
        return original(job_id)

    monkeypatch.setattr(output_deletion, "verify_output_source_deletions", verify)
    job = f.sync(split_rows(f))
    assert job.status == "SUCCEEDED"
    assert job.deletion_evidence["replaced_records"][0]["id"] == old_id
    assert job.deletion_evidence["replaced_records"][0]["revisions"]
    assert not models.ProjectOutputFact.objects.filter(pk=old_id).exists()


def test_edit_and_remove_split_member_does_not_leave_old_amount(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    first, second = split_rows(f)
    changed = ProjectTableRow("", {**second.values, "产出量": "2"})
    job = f.sync([first, changed])
    assert job.status == "SUCCEEDED" and models.ProjectOutputFact.objects.count() == 2
    assert totals()["output"] == Decimal("14")
    job = f.sync([first])
    assert job.status == "SUCCEEDED" and models.ProjectOutputFact.objects.count() == 1
    assert totals() == {"hours": Decimal("4"), "output": Decimal("12")}


def test_shared_sheet_other_projects_do_not_block_present_group_replacement(sync_fixture):
    f = sync_fixture
    f.sync([f.row(出勤工时="8", 产出量="13")])
    job = f.sync([*split_rows(f), f.row(项目名称="其他项目")])
    assert job.status == "SUCCEEDED" and totals()["hours"] == Decimal("8")
    assert models.ProjectOutputFact.objects.count() == 2


def test_unverified_source_cannot_replace_split_group(sync_fixture, monkeypatch):
    f = sync_fixture
    f.sync(split_rows(f))
    row = split_rows(f)[0]
    snapshot = ProjectTableSnapshot(
        tuple(OUTPUT_COLUMNS), (row,), True, "SOURCE", (), deletion_verified=False
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    job = f.job()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "FAILED" and job.error_code == "row_reconciliation_unverified"
    assert models.ProjectOutputFact.objects.count() == 2 and totals()["hours"] == Decimal("8")


def test_invalid_member_preserves_entire_existing_group(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    first, second = split_rows(f)
    job = f.sync([first, ProjectTableRow("", {**second.values, "产出量": "bad"})])
    assert job.error_count == 2 and job.updated_count == 0
    assert totals() == {"hours": Decimal("8"), "output": Decimal("13")}


def test_failed_replacement_rolls_back_new_and_retired_rows(sync_fixture, monkeypatch):
    f = sync_fixture
    f.sync([f.row(出勤工时="8", 产出量="13")])
    original = models.ProjectOutputFact.objects.get().pk

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic persistence failure")

    monkeypatch.setattr(models.ProjectOutputRevision.objects, "create", fail)
    job = f.sync(split_rows(f))
    assert job.status != "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get().pk == original
    assert totals() == {"hours": Decimal("8"), "output": Decimal("13")}


def test_base_ids_allow_distinct_rows_and_stay_stable_on_edit(sync_fixture, monkeypatch):
    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    from modules.integration import services as integration

    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )
    first, second = split_rows(f)
    rows = [ProjectTableRow("r1", first.values), ProjectTableRow("r2", second.values)]
    assert f.sync(rows).status == "SUCCEEDED"
    old = models.ProjectOutputFact.objects.get(source_record_key="r2").pk
    rows[1] = ProjectTableRow("r2", {**second.values, "产出量": "2"})
    assert f.sync(rows).status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get(source_record_key="r2").pk == old
    assert totals()["output"] == Decimal("14")


def test_multiline_missing_column_preserves_old_values_instead_of_replacing_with_null(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    rows = [
        ProjectTableRow("", {k: v for k, v in row.values.items() if k != "出勤工时"})
        for row in split_rows(f)
    ]
    job = f.sync(rows, headers=tuple(key for key in OUTPUT_COLUMNS if key != "出勤工时"))
    assert job.status == "FAILED" and job.error_code == "invalid_output_headers"
    assert totals() == {"hours": Decimal("8"), "output": Decimal("13")}


def test_conflicting_base_record_id_with_invalid_identity_never_overwrites(
    sync_fixture, monkeypatch
):
    from modules.integration import services as integration

    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base1", table_id="table1", view_id="view1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *a: integration.ProjectTableDeletionEvidence((), ()),
    )
    rows = [
        ProjectTableRow("r1", f.row().values),
        ProjectTableRow("r1", f.row(工号="invalid", 产出量="90").values),
    ]
    job = f.sync(rows)
    assert job.status == "FAILED" and job.updated_count == 0 and job.error_count == 2
    assert not models.ProjectOutputFact.objects.exists()


@pytest.mark.parametrize("partial", ["outside", "other_error", "shared"])
def test_singleton_date_move_without_absence_proof_does_not_double_count(
    sync_fixture, monkeypatch, partial
):
    f = sync_fixture
    f.sync([f.row()])
    rows = [f.row(日期="2026-10-11")]
    if partial == "other_error":
        rows.append(f.row(日期="2026-10-12", 产出量="bad"))
    elif partial == "shared":
        rows.append(f.row(项目名称="其他项目"))
    snapshot = ProjectTableSnapshot(
        tuple(OUTPUT_COLUMNS), tuple(rows), True, "SOURCE", (), deletion_verified=True
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    job = f.job()
    if partial == "outside":
        job.date_from = job.date_to = date(2026, 10, 11)
        job.save()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "FAILED" and job.error_code == "row_reconciliation_unverified"
    assert models.ProjectOutputFact.objects.get().work_date == date(2026, 10, 10)
    assert totals()["hours"] == Decimal("8")


def test_rejected_original_date_is_still_present_when_next_day_is_valid(sync_fixture):
    f = sync_fixture
    original = f.sync([f.row()])
    job = f.sync([f.row(产出量="bad"), f.row(日期="2026-10-11", 产出量="7")])
    assert job.status == "PARTIAL" and job.deleted_count == 0
    previous, current = models.ProjectOutputFact.objects.order_by("work_date")
    assert previous.work_date == date(2026, 10, 10) and previous.last_job_id == original.pk
    assert job.row_errors.get().source_record_key == previous.business_key
    assert current.work_date == date(2026, 10, 11) and current.output_quantity == 7


def test_singleton_date_move_with_source_proof_and_separate_consecutive_days(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    moved = f.row(日期="2026-10-11")
    job = f.sync([moved])
    assert job.status == "SUCCEEDED" and job.deleted_count == 1
    assert models.ProjectOutputFact.objects.get().work_date == date(2026, 10, 11)
    assert totals()["hours"] == Decimal("8")
    job = f.sync([f.row(), moved])
    assert job.status == "SUCCEEDED" and job.deleted_count == 0
    assert totals()["hours"] == Decimal("16")


def test_earlier_mapping_history_is_not_a_date_move(sync_fixture, monkeypatch):
    f = sync_fixture
    f.sync([f.row()])
    f.config.sync_effective_from = date(2026, 10, 11)
    f.config.save()
    snapshot = ProjectTableSnapshot(
        tuple(OUTPUT_COLUMNS),
        (f.row(日期="2026-10-11"),),
        True,
        "SOURCE",
        (),
        deletion_verified=True,
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    job = f.job()
    job.date_from = f.config.sync_effective_from
    job.save()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED" and job.deleted_count == 0
    assert totals()["hours"] == Decimal("16")


def test_multiline_date_move_with_verified_source_replaces_old_date_atomically(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    rows = [ProjectTableRow("", {**r.values, "日期": "2026-10-11"}) for r in split_rows(f)]
    job = f.sync(rows)
    assert job.status == "SUCCEEDED"
    assert totals()["hours"] == Decimal("8")
    assert models.ProjectOutputFact.objects.count() == 2
    assert job.deletion_evidence.get("replaced_records")


def test_multiline_date_move_in_shared_sheet_requires_absence_proof(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    rows = [ProjectTableRow("", {**r.values, "日期": "2026-10-11"}) for r in split_rows(f)]
    job = f.sync([*rows, f.row(项目名称="其他项目")])
    assert job.status == "FAILED" and job.error_code == "row_reconciliation_unverified"
    assert models.ProjectOutputFact.objects.count() == 2
    assert totals()["hours"] == Decimal("8")


def test_date_move_with_an_unrelated_bad_row_cannot_publish_both_dates(sync_fixture):
    f = sync_fixture
    f.sync(split_rows(f))
    rows = [ProjectTableRow("", {**r.values, "日期": "2026-10-11"}) for r in split_rows(f)]
    job = f.sync([*rows, f.row(日期="2026-10-12", 产出量="bad")])
    assert job.status == "FAILED" and job.error_code == "row_reconciliation_unverified"
    assert models.ProjectOutputFact.objects.count() == 2
    assert totals()["hours"] == Decimal("8")


@pytest.mark.parametrize("move_entire_group", [True, False])
def test_date_move_outside_sync_window_requires_covering_old_and_new_dates(
    sync_fixture, monkeypatch, move_entire_group
):
    f = sync_fixture
    f.sync(split_rows(f))
    rows = tuple(ProjectTableRow("", {**r.values, "日期": "2026-10-11"}) for r in split_rows(f))
    if not move_entire_group:
        rows = (split_rows(f)[0], rows[1])
    snapshot = ProjectTableSnapshot(
        tuple(OUTPUT_COLUMNS), rows, True, "SOURCE", (), deletion_verified=True
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *a, **kw: snapshot
    )
    job = f.job()
    job.date_from = job.date_to = date(2026, 10, 11)
    job.save()
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "FAILED" and job.error_code == "row_reconciliation_unverified"
    assert models.ProjectOutputFact.objects.count() == 2
    assert totals()["hours"] == Decimal("8")
