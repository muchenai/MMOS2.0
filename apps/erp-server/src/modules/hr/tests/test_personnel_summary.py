from datetime import date

import pytest

from modules.hr import services
from modules.hr.models import Candidate, PendingOnboarding, Person
from modules.hr.use_cases.personnel_summary import (
    confirmed_candidate_dates,
    refresh_candidate_person_summary,
    special_plan_labels,
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("晨星计划", ["晨星计划"]),
        (["晨星计划", "魔鬼训练营", "晨星计划"], ["晨星计划", "魔鬼训练营"]),
        ("无", []),
        ("", None),
        ([" "], None),
        ({"label": "晨星计划"}, None),
    ],
)
def test_special_plans_preserve_source_labels_without_new_enumerations(source, expected):
    assert special_plan_labels(source) == expected


@pytest.mark.django_db
def test_business_dates_use_confirmed_training_instead_of_creation_or_raw_arrival():
    candidate = Candidate.objects.create(
        details={
            "arrival_date": "2026-10-01",
            "local_training": {"schedule": {"day_one": "2026-11-02"}},
        }
    )
    assert confirmed_candidate_dates(candidate) == date(2026, 11, 2)
    candidate.details = {"arrival_date": "2026-10-01"}
    assert confirmed_candidate_dates(candidate) is None


@pytest.mark.django_db
@pytest.mark.parametrize("string_id", [True, False])
def test_plan_refresh_only_changes_reliably_linked_person_and_keeps_unknown_source(string_id):
    person = Person.objects.create(name="计划人员", special_plans=["晨星计划"])
    other = Person.objects.create(name="同名人员", special_plans=["晨星计划"])
    candidate = Candidate.objects.create(details={"training_plan": "魔鬼训练营"})
    PendingOnboarding.objects.create(
        person=person,
        details={"local_training_candidate_id": str(candidate.pk) if string_id else candidate.pk},
    )
    refresh_candidate_person_summary(candidate)
    person.refresh_from_db()
    other.refresh_from_db()
    assert person.special_plans == ["魔鬼训练营"] and other.special_plans == ["晨星计划"]
    candidate.details["training_plan"] = ""
    refresh_candidate_person_summary(candidate)
    person.refresh_from_db()
    assert person.special_plans == ["魔鬼训练营"]
    candidate.details["training_plan"] = "无"
    refresh_candidate_person_summary(candidate)
    person.refresh_from_db()
    assert person.special_plans == []


@pytest.mark.django_db
@pytest.mark.parametrize("old_result", ["eliminated", "reserve"])
def test_hr_correction_to_second_day_pass_preserves_payable_and_links_only_once(
    settings, django_user_model, old_result
):
    from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX
    from modules.payroll.models import TrainingSubsidyPayable

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="correct-to-pass")
    candidate = Candidate.objects.create(
        source_key=COPY_SOURCE_PREFIX + "correct-to-pass",
        details={
            "name": "合成候选",
            "recruitment_number": "CORRECT-PASS",
            "recruitment_link": "ready",
        },
    )
    assess = services.record_local_training_pass
    assess(actor, candidate.pk, day=1)
    if old_result == "reserve":
        candidate.refresh_from_db()
        candidate.details["local_training"]["day_2"] = {
            "outcome": "reserve",
            "reserve_requirement": "待分配",
        }
        candidate.save(update_fields=["details", "updated_at"])
    else:
        assess(actor, candidate.pk, day=2, outcome=old_result, subsidy_days="1")
    original_payable = list(TrainingSubsidyPayable.objects.values("id", "amount", "revisions"))
    result = assess(
        actor, candidate.pk, day=2, outcome="passed", correction_reason="核实原评定应为通过"
    )
    assert result["outcome"] == "passed" and result["onboarding_id"]
    assert (
        assess(actor, candidate.pk, day=2, outcome="passed", correction_reason="核实原评定应为通过")
        == result
    )
    assert PendingOnboarding.objects.count() == 1
    assert (
        list(TrainingSubsidyPayable.objects.values("id", "amount", "revisions")) == original_payable
    )
    if original_payable:
        projection = services.local_training_candidates(actor)[0]["training_subsidy"]
        assert projection["state"] == "review_required"
        assert not projection["can_retry"]
        assert projection["money"]["amount"] == 80


@pytest.mark.django_db
def test_corrected_pass_keeps_existing_terminated_onboarding_for_review(
    settings, django_user_model
):
    from modules.hr.use_cases.candidate_copy_supplement import COPY_SOURCE_PREFIX

    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="correct-existing-pass")
    candidate = Candidate.objects.create(
        source_key=COPY_SOURCE_PREFIX + "existing-pass",
        details={"recruitment_number": "EXISTING-PASS", "recruitment_link": "ready"},
    )
    assess = services.record_local_training_pass
    assess(actor, candidate.pk, day=1)
    original = assess(actor, candidate.pk, day=2)
    assess(
        actor,
        candidate.pk,
        day=2,
        outcome="eliminated",
        subsidy_days="1",
        correction_reason="原评定复核",
    )
    result = assess(
        actor, candidate.pk, day=2, outcome="passed", correction_reason="依据材料重新核对"
    )
    assert result["onboarding_id"] == original["onboarding_id"]
    assert result["onboarding_link_issue"] == "onboarding_conflict"
    assert PendingOnboarding.objects.get().status == "TERMINATED"
