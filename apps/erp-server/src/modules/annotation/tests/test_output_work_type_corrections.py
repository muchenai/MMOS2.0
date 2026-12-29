import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError

from modules.annotation import models, services
from modules.annotation.use_cases import output_normalization, output_work_type_corrections
from modules.integration import services as integration
from modules.integration.dto.project_tables import ProjectTableRow


@pytest.fixture
def historical(sync_fixture, monkeypatch):
    f = sync_fixture
    f.actor.is_superuser = True
    f.actor.save(update_fields=["is_superuser"])

    def seed(*rows):
        with monkeypatch.context() as seed_context:
            seed_context.setattr(
                output_normalization,
                "OUTPUT_WORK_TYPES",
                output_normalization.OUTPUT_WORK_TYPES | {"助理", "经理"},
            )
            assert f.sync(rows).status == "SUCCEEDED"
        return list(models.ProjectOutputFact.objects.order_by("pk"))

    f.seed = seed
    return f


def command(f, *args):
    out = StringIO()
    call_command(
        "correct_output_work_types",
        "--actor-id",
        str(f.actor.pk),
        "--project-id",
        str(f.project.pk),
        *args,
        stdout=out,
    )
    return json.loads(out.getvalue())


def apply(f):
    return command(f, "--apply", command(f)["fingerprint"])


def test_preview_apply_replay_and_guarded_rollback(historical):
    f = historical
    (before,) = f.seed(f.row(工作类型="助理"))
    report = command(f)
    assert report["quality_by_week"] == [{"week_start": "2026-10-09", "before": 0, "after": 1}]
    assert models.ProjectOutputFact.objects.get().work_type == "助理"
    assert not models.OutputWorkTypeCorrection.objects.exists()
    result = command(f, "--apply", report["fingerprint"])
    assert len(result["applied"]) == 1 and not result["conflicts"]
    after = models.ProjectOutputFact.objects.get()
    assert after.pk == before.pk and after.work_type == "项目助理"
    assert after.normalized_fields["工作类型"] == "项目助理"
    assert after.raw_fields["工作类型"] == "助理"
    assert after.business_key == after.source_record_key != before.source_record_key
    assert command(f)["pending"] == []
    with pytest.raises(CommandError, match="预检"):
        command(f, "--apply", report["fingerprint"])
    restored = command(f, "--rollback", result["batch"])
    assert restored["restored"] == [before.pk]
    fact = models.ProjectOutputFact.objects.get()
    assert fact.work_type == "助理"
    assert fact.source_record_key == before.source_record_key
    assert fact.normalized_fields == before.normalized_fields
    assert models.ProjectOutputParticipation.objects.get().work_types == ["助理"]
    assert command(f, "--rollback", result["batch"])["restored"] == []


def test_conflict_only_blocks_its_own_group(historical):
    f = historical
    f.seed(f.row(工作类型="经理"), f.row(工作类型="项目经理"), f.row(工作类型="助理"))
    result = apply(f)
    assert len(result["conflicts"]) == 1
    assert len(result["conflicts"][0]["rows"]) == 2
    assert len(result["applied"]) == 1
    assert set(models.ProjectOutputFact.objects.values_list("work_type", flat=True)) == {
        "经理",
        "项目经理",
        "项目助理",
    }
    assert command(f)["pending"] == []
    assert len(command(f)["conflicts"]) == 1


@pytest.mark.parametrize("kind", ["SHEETS", "BASE", "FILE"])
def test_distinct_rows_remain_two_after_corrected_source_replay(historical, monkeypatch, kind):
    f = historical
    if kind == "BASE":
        f.config.locator = dict(kind="BASE", document_id="b1", table_id="t1", view_id="v1")
        f.config.save()
        monkeypatch.setattr(
            integration,
            "verify_project_table_records",
            lambda *args: integration.ProjectTableDeletionEvidence((), ()),
        )
    if kind == "FILE":
        from modules.annotation.use_cases import output_sync

        f.config.kind = "FILE"
        f.config.locator = {"kind": "FILE"}
        f.config.save()
        # Keep the real publication path. The fixture supplies parsed rows in place of storage.
        monkeypatch.setattr(
            output_sync, "read_source", lambda *a, **kw: integration.read_project_table_source(None)
        )

    def row(key, label, hours):
        values = f.row(工作类型=label, 出勤工时=hours).values
        return ProjectTableRow(key if kind == "BASE" else "", values)

    before = f.seed(row("r1", "经理", "3"), row("r2", "项目经理", "5"))
    result = apply(f)
    assert not result["conflicts"] and result["batch"]
    corrected = [row("r2", "项目经理", "5"), row("r1", "项目经理", "3")]
    job = f.sync(corrected)
    assert job.status == "SUCCEEDED"
    after = list(models.ProjectOutputFact.objects.order_by("pk"))
    assert [r.pk for r in after] == [r.pk for r in before]
    assert sum(r.attendance_hours for r in after) == 8
    assert sum(r.output_quantity for r in after) == 20
    assert all(r.work_type == "项目经理" for r in after)
    if kind == "BASE":
        assert {r.source_record_key for r in after} == {"r1", "r2"}
    else:
        assert all(r.source_record_key.startswith("m2:") for r in after)
    # Even a replay with unchanged business values is newer evidence.
    attempted = command(f, "--rollback", result["batch"])
    assert attempted["restored"] == [] and len(attempted["conflicts"]) == 1


def test_failed_group_does_not_commit_half_a_change(historical, monkeypatch):
    f = historical
    (before,) = f.seed(f.row(工作类型="助理"))
    old_key = models.PersonnelOutputObservation.objects.get(current=True).source_key
    fingerprint = command(f)["fingerprint"]

    def fail(**kwargs):
        raise IntegrityError("simulated journal write failure")

    monkeypatch.setattr(models.OutputWorkTypeCorrection.objects, "create", fail)
    result = services.correct_output_work_types(f.actor, f.project.pk, expected=fingerprint)
    assert result["failed"] and not result["applied"]
    assert result["quality_by_week"][0]["after"] == 0
    assert models.ProjectOutputFact.objects.get().source_record_key == before.source_record_key
    assert models.ProjectOutputParticipation.objects.get().work_types == ["助理"]
    assert models.PersonnelOutputObservation.objects.get(current=True).source_key == old_key


def test_non_admin_and_active_sync_cannot_run_correction(sync_fixture):
    f = sync_fixture
    with pytest.raises(CommandError, match="管理员"):
        command(f)
    f.actor.is_superuser = True
    f.actor.save(update_fields=["is_superuser"])
    f.job()
    with pytest.raises(CommandError, match="同步"):
        command(f)


def test_stale_preview_and_later_edit_are_not_overwritten(historical):
    f = historical
    f.seed(f.row(工作类型="经理"))
    preview = command(f)
    models.ProjectOutputFact.objects.update(attendance_hours=6)
    with pytest.raises(output_work_type_corrections.CorrectionError, match="预检"):
        services.correct_output_work_types(f.actor, f.project.pk, expected=preview["fingerprint"])
    result = apply(f)
    models.ProjectOutputFact.objects.update(attendance_hours=7)
    rollback = command(f, "--rollback", result["batch"])
    assert rollback["conflicts"]
    fact = models.ProjectOutputFact.objects.get()
    assert fact.work_type == "项目经理" and fact.attendance_hours == 7


@pytest.mark.parametrize("rejected_type", ["助理", "项目助理"])
def test_rekey_never_orphans_or_adopts_a_rejected_row(historical, monkeypatch, rejected_type):
    f = historical
    (old,) = f.seed(f.row(工作类型="助理"))
    with monkeypatch.context() as prior:
        prior.setattr(
            output_normalization,
            "OUTPUT_WORK_TYPES",
            output_normalization.OUTPUT_WORK_TYPES | {"助理"},
        )
        job = f.sync([f.row(工作类型=rejected_type, 产出量="错误")])
    assert job.row_errors.get().source_record_key
    result = apply(f)
    assert not result["applied"] and len(result["conflicts"]) == 1
    assert models.ProjectOutputFact.objects.get().source_record_key == old.source_record_key


def test_quality_projection_counts_one_internal_person_once(historical):
    f = historical
    f.seed(f.row(工作类型="助理"), f.row(工作类型="质检"))
    assert apply(f)["quality_by_week"] == [{"week_start": "2026-10-09", "before": 1, "after": 1}]


def test_live_base_correction_replaces_stale_tag_after_rejection(historical, monkeypatch):
    f = historical
    f.config.locator = dict(kind="BASE", document_id="b1", table_id="t1", view_id="v1")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *args: integration.ProjectTableDeletionEvidence((), ()),
    )
    row = ProjectTableRow("r1", f.row(工作类型="助理").values)
    (old,) = f.seed(row)
    assert f.sync([row]).status == "FAILED"
    assert models.ProjectOutputFact.objects.get().work_type == "助理"
    corrected = ProjectTableRow("r1", f.row(工作类型="项目助理").values)
    assert f.sync([corrected]).status == "SUCCEEDED"
    assert models.ProjectOutputFact.objects.get().pk == old.pk
    assert models.ProjectOutputParticipation.objects.get().work_types == ["项目助理"]
