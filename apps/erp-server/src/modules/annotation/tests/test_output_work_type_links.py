import json

import pytest

from modules.annotation import models, services
from modules.annotation.use_cases import output_normalization
from modules.annotation.use_cases.external_output_identity import (
    create_external_subject,
    refresh_external_participation,
)
from modules.annotation.use_cases.output_work_type_links import (
    LinkConflict,
    apply_links,
    plan_links,
)
from modules.annotation.use_cases.output_work_types import work_type_business_key
from modules.annotation.use_cases.personnel_reconciliation import _observation_source_key


def historical_rows(f, monkeypatch, *rows):
    # Seed the historical relationships using the actual publication path and old vocabulary.
    with monkeypatch.context() as seed:
        seed.setattr(
            output_normalization,
            "OUTPUT_WORK_TYPES",
            output_normalization.OUTPUT_WORK_TYPES | {"助理"},
        )
        assert f.sync(list(rows)).status == "SUCCEEDED"
    return list(models.ProjectOutputFact.objects.order_by("work_date"))


def correct_group(fact):
    key = work_type_business_key(fact)
    plan = plan_links([fact], {fact.pk: ("项目助理", key)}, lock=True)
    fact.work_type = fact.normalized_fields["工作类型"] = "项目助理"
    fact.business_key = fact.source_record_key = key
    fact.save(update_fields=["work_type", "normalized_fields", "source_record_key", "business_key"])
    return json.loads(json.dumps(apply_links(plan)))


def test_rekey_preserves_original_evidence_and_one_current_observation(sync_fixture, monkeypatch):
    f = sync_fixture
    (fact,) = historical_rows(f, monkeypatch, f.row(工作类型="助理"))
    original = models.PersonnelOutputObservation.objects.get(current=True)
    snapshot = original.evidence.snapshot
    plan_links([fact], {fact.pk: ("项目助理", work_type_business_key(fact))})
    original.refresh_from_db()
    assert original.source_key == _observation_source_key(fact)
    assert models.ProjectOutputParticipation.objects.get().work_types == ["助理"]

    correct_group(fact)
    original.refresh_from_db()
    assert original.source_key == _observation_source_key(fact)
    assert original.evidence.snapshot == snapshot
    assert f.sync([f.row(工作类型="项目助理")]).status == "SUCCEEDED"
    current = models.PersonnelOutputObservation.objects.get(current=True)
    assert current.evidence.snapshot["fact_id"] == fact.pk
    assert current.evidence.snapshot["work_type"] == "项目助理"
    assert models.ProjectOutputParticipation.objects.get().work_types == ["项目助理"]


def correct_batch(f):
    f.actor.is_superuser = True
    f.actor.save(update_fields=["is_superuser"])
    preview = services.correct_output_work_types(f.actor, f.project.pk)
    return services.correct_output_work_types(
        f.actor, f.project.pk, expected=preview["fingerprint"]
    )


def test_shared_tags_reverse_without_erasing_other_days(sync_fixture, monkeypatch):
    f = sync_fixture
    first, second = historical_rows(
        f, monkeypatch, f.row(工作类型="助理"), f.row(工作类型="助理", 日期="2026-10-11")
    )
    link = models.ProjectOutputParticipation.objects.get()
    old_time = link.updated_at
    original_keys = {_observation_source_key(first), _observation_source_key(second)}
    with pytest.raises(LinkConflict):
        plan_links([first], {first.pk: ("项目助理", second.source_record_key)})

    result = correct_batch(f)
    link.refresh_from_db()
    assert link.work_types == ["项目助理"]

    restored = services.correct_output_work_types(f.actor, f.project.pk, rollback=result["batch"])
    assert restored["restored"] == [second.pk, first.pk]
    link.refresh_from_db()
    assert link.work_types == ["助理"] and link.updated_at == old_time
    current = models.PersonnelOutputObservation.objects.filter(current=True)
    assert set(current.values_list("source_key", flat=True)) == original_keys


def test_skipped_middle_day_retains_full_label_on_reverse(sync_fixture, monkeypatch):
    f = sync_fixture
    first, middle, last = historical_rows(
        f, monkeypatch, *(f.row(工作类型="助理", 日期=f"2026-10-{day}") for day in (10, 11, 12))
    )
    result = correct_batch(f)
    assert len(result["applied"]) == 3
    models.ProjectOutputFact.objects.filter(pk=middle.pk).update(attendance_hours=7)

    restored = services.correct_output_work_types(f.actor, f.project.pk, rollback=result["batch"])
    assert restored["restored"] == [last.pk]
    assert {tuple(item["ids"]) for item in restored["conflicts"]} == {(middle.pk,), (first.pk,)}
    assert set(models.ProjectOutputParticipation.objects.get().work_types) == {"助理", "项目助理"}
    facts = list(models.ProjectOutputFact.objects.order_by("work_date"))
    assert [(r.work_type, r.attendance_hours) for r in facts] == [
        ("项目助理", 8),
        ("项目助理", 7),
        ("助理", 8),
    ]
    current = models.PersonnelOutputObservation.objects.filter(current=True)
    assert set(current.values_list("source_key", flat=True)) == {
        _observation_source_key(row) for row in facts
    }


@pytest.mark.parametrize("legacy_journal", [False, True])
def test_skipped_last_day_cannot_restore_alias_without_its_label(
    sync_fixture, monkeypatch, legacy_journal
):
    f = sync_fixture
    first, middle, last = historical_rows(
        f, monkeypatch, *(f.row(工作类型="助理", 日期=f"2026-10-{day}") for day in (10, 11, 12))
    )
    result = correct_batch(f)
    if legacy_journal:
        # Former journals didn't record links whose labels were already present.
        entry = models.OutputWorkTypeCorrection.objects.get(changes__0__id=middle.pk)
        entry.links["participations"] = []
        entry.save(update_fields=["links"])
    models.ProjectOutputFact.objects.filter(pk=last.pk).update(attendance_hours=7)

    restored = services.correct_output_work_types(f.actor, f.project.pk, rollback=result["batch"])
    assert not restored["restored"]
    assert {tuple(r["ids"]) for r in restored["conflicts"]} == {
        (first.pk,),
        (middle.pk,),
        (last.pk,),
    }
    assert models.ProjectOutputParticipation.objects.get().work_types == ["项目助理"]
    facts = list(models.ProjectOutputFact.objects.order_by("work_date"))
    assert [(r.work_type, r.attendance_hours) for r in facts] == [
        ("项目助理", 8),
        ("项目助理", 8),
        ("项目助理", 7),
    ]
    current = models.PersonnelOutputObservation.objects.filter(current=True)
    assert set(current.values_list("source_key", flat=True)) == {
        _observation_source_key(row) for row in facts
    }


def test_stale_tags_abort_observation_rollback(sync_fixture, monkeypatch):
    f = sync_fixture
    (fact,) = historical_rows(f, monkeypatch, f.row(工作类型="助理"))
    plan = correct_group(fact)
    models.ProjectOutputParticipation.objects.update(work_types=["项目助理", "培训"])
    with pytest.raises(LinkConflict):
        apply_links(plan, rollback=True)
    assert models.ProjectOutputParticipation.objects.get().work_types == ["项目助理", "培训"]
    current = models.PersonnelOutputObservation.objects.get(current=True)
    assert current.source_key == _observation_source_key(fact)


def test_external_split_uses_bound_subject_and_leaves_default_alone(sync_fixture, monkeypatch):
    f = sync_fixture
    (fact,) = historical_rows(
        f, monkeypatch, f.row(工号="", 人员类型="兼职", 姓名="外部甲", 工作类型="助理")
    )
    default = fact.external_subject_id
    assigned = create_external_subject("外部乙")
    fact.external_subject = assigned
    fact.save(update_fields=["external_subject"])
    refresh_external_participation(f.project)
    correct_group(fact)
    fact.refresh_from_db()
    assert fact.external_subject_id == assigned.pk
    assert fact.external_identity.external_subject_id == default
    links = models.ProjectOutputParticipation.objects
    assert links.get(external_subject_id=default).work_types == ["助理"]
    assert links.get(external_subject=assigned).work_types == ["项目助理"]
