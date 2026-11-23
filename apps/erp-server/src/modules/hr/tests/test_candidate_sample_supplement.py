from datetime import UTC, date, datetime

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.models import Candidate
from modules.hr.use_cases.candidate_intake import CandidateSupplementCriteria


@pytest.mark.django_db
def test_sample_supplement_reuses_the_database_record(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="candidate-test")
    assert services.candidate_sample_confirmations(actor) == {"confirmed_ids": []}
    expected = {"confirmed_ids": ["sample-1"]}
    assert services.confirm_candidate_samples(actor, ["sample-1", "sample-1"]) == expected
    assert services.confirm_candidate_samples(actor, ["sample-1"]) == expected
    assert Candidate.objects.filter(source_key="local-candidate-sample:sample-1").count() == 1
    first_day = services.record_local_training_pass(actor, Candidate.objects.get().pk, day=1)
    assert services.confirm_candidate_samples(actor, ["sample-1"]) == expected
    assert Candidate.objects.get().details["local_training"]["day_1"] == first_day

    with pytest.raises(HttpError):
        services.confirm_candidate_samples(actor, ["sample-2", "sample-3"])
    assert services.candidate_sample_confirmations(actor) == expected

    viewer = django_user_model.objects.create_user(username="candidate-viewer")
    with pytest.raises(PermissionDenied):
        services.confirm_candidate_samples(viewer, ["sample-2"])


@pytest.mark.django_db
def test_copy_supplement_maps_filters_and_saves_samples_once(settings, django_user_model):
    settings.CANDIDATE_SAMPLE_SUPPLEMENT_ENABLED = True
    actor = django_user_model.objects.create_superuser(username="candidate-copy-test")
    arrival = int(datetime(2026, 11, 11, 16, tzinfo=UTC).timestamp() * 1000)
    fields = {
        "fldhDTv78Z": "DEMO-101",
        "fld2txCfob": "Full time",
        "fldxUVnt3y": "DEMO",
        "fldPd4UkQ3": arrival,
        "fldVDAEfgP": "Test status",
    }
    records = [
        {"record_id": "rec-demo-1", "fields": fields},
        {"record_id": "rec-demo-2", "fields": {**fields, "fldPd4UkQ3": arrival - 1}},
        {"record_id": "rec-demo-3", "fields": {**fields, "fld2txCfob": None}},
        {"record_id": "rec-demo-4", "fields": {**fields, "fldPd4UkQ3": "not-a-timestamp"}},
        None,
    ]
    day = date(2026, 11, 12)
    criteria = CandidateSupplementCriteria(arrival_from=day, arrival_through=day)
    preview = services.supplement_candidate_copy(actor, records, criteria=criteria)
    assert [(row["outcome"], row["recruitment_link"]) for row in preview] == [
        ("internal", "duplicate"),
        ("review", "not_applicable"),
        ("review", "not_applicable"),
        ("review", "not_applicable"),
    ]
    assert preview[2]["source_row"] == 4
    assert preview[2]["issue"]
    assert preview[3]["source_row"] == 5
    assert preview[3]["issue"]
    assert not Candidate.objects.exists()
    assert services.supplement_candidate_copy(actor, records, criteria=criteria, apply=True)[0][
        "created"
    ]
    assert not services.supplement_candidate_copy(actor, records, criteria=criteria, apply=True)[0][
        "created"
    ]
    assert Candidate.objects.get().details["arrival_date"] == "2026-11-12"
    assert Candidate.objects.get().details["recruitment_number"] == "DEMO-101"


@pytest.mark.django_db
def test_project_visible_actor_cannot_write_candidate_supplement_without_hr_scope(settings):
    """项目可见性不能替代候选补采的 HR 业务权限。"""
    settings.HR_ONBOARDING_ENABLED = True
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="candidate-scope")
    grant_operation(person, "annotation.view_project", "self")
    criteria = CandidateSupplementCriteria(
        arrival_from=date(2026, 11, 12), arrival_through=date(2026, 11, 12)
    )

    with pytest.raises(PermissionDenied):
        services.supplement_candidate_copy(
            actor,
            [],
            criteria=criteria,
            apply=True,
        )
