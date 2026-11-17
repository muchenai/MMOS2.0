from dataclasses import replace

import pytest

from modules.annotation import models, services
from modules.integration.dto.project_tables import OUTPUT_COLUMNS


def trial(f):
    f.project.status = "TRIAL"
    f.project.save(update_fields=["status"])


@pytest.mark.parametrize("work_type", ["试标", ["试标"], [{"text": "试标"}]])
def test_trial_sync_only_accepts_trial_work_and_skips_other_bad_rows(sync_fixture, work_type):
    f = sync_fixture
    trial(f)
    job = f.sync(
        [
            f.row(工作类型=work_type, 出勤工时="4"),
            f.row(工作类型="培训", 日期="bad", 产出量="#REF!"),
        ]
    )
    assert job.status == "SUCCEEDED" and job.processed_count == 1 and job.error_count == 0
    assert models.ProjectOutputFact.objects.get().work_type == "试标"


def test_empty_trial_selection_is_successful_and_keeps_nontrial_history(sync_fixture):
    f = sync_fixture
    f.sync([f.row(工作类型="培训")])
    trial(f)
    job = f.sync([f.row(工作类型="培训")])
    assert job.status == "SUCCEEDED" and job.processed_count == 0
    assert models.ProjectOutputFact.objects.count() == 1
    assert services.output_records(f.actor, f.project.pk, {})["count"] == 0


def test_trial_requires_work_type_column(sync_fixture):
    f = sync_fixture
    trial(f)
    row = f.row()
    row = replace(row, values={k: v for k, v in row.values.items() if k != "工作类型"})
    job = f.sync([row], headers=tuple(key for key in OUTPUT_COLUMNS if key != "工作类型"))
    assert job.status == "FAILED" and job.error_code == "missing_work_type_column"


def test_trial_scope_change_during_read_does_not_publish(sync_fixture, monkeypatch):
    from modules.annotation.use_cases import output_sync

    f = sync_fixture
    trial(f)
    original = output_sync.prepare

    def prepare(*args, **kwargs):
        models.Project.objects.filter(pk=f.project.pk).update(status="OPERATING")
        return original(*args, **kwargs)

    monkeypatch.setattr(output_sync, "prepare", prepare)
    job = f.sync([f.row(工作类型="试标")])
    assert job.status == "FAILED" and job.error_code == "project_output_scope_changed"
    assert not models.ProjectOutputFact.objects.exists()
