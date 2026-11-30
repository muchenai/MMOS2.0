from hashlib import sha256

import pytest

from modules.hr import services
from modules.hr.models import (
    CandidateNumberCounter,
    CandidateNumberReservation,
    PendingOnboarding,
    Person,
)
from modules.hr.use_cases.candidate_numbers import assign_candidate_number, claim_person_number


def _snapshot(numbers):
    return {
        "sources": {
            scope: [{"reference": scope, "complete": True, "numbers": rows}]
            for scope, rows in numbers.items()
        }
    }


def _inventory(snapshot, *, apply=False):
    return services.initialize_candidate_numbers(
        entries=snapshot,
        reference="checked-historical-snapshot",
        digest=sha256(repr(snapshot).encode()).hexdigest(),
        apply=apply,
        reserve_occupancy=True,
    )


@pytest.mark.django_db
def test_partial_snapshot_previews_but_does_not_enable_allocation():
    snapshot = _snapshot({"personnel": ["MCE51"]})
    for apply in (False, True):
        report = _inventory(snapshot, apply=apply)
        assert report["state"] == "blocked"
        assert report["incomplete_sources"] == ["departed", "onboarding", "training_exits"]
        assert report["max_sequence"] == 51
    assert not CandidateNumberCounter.objects.exists()
    assert not CandidateNumberReservation.objects.exists()


@pytest.mark.django_db
def test_disputed_numbers_remain_occupied_without_stopping_new_numbers():
    owner = Person.objects.create(name="Known person", employee_no="MCE00000050")
    Person.objects.create(name="Other person", employee_no="MCE50")
    Person.objects.create(name="Invalid legacy ID", employee_no="MCE-test-75")
    disputed_source = f"feishu-candidate:{'a' * 64}:recDisputed"
    other_source = f"feishu-candidate:{'b' * 64}:recNew"
    safe_owner = Person.objects.create(name="Other known person", employee_no="MCE00000051")
    PendingOnboarding.objects.create(
        status="TERMINATED",
        details={"employee_no": "MCE00000060", "formal_candidate_source": disputed_source},
    )
    PendingOnboarding.objects.create(
        details={"employee_no": "MCE00000061", "formal_candidate_source": disputed_source},
    )
    snapshot = _snapshot(
        {
            "personnel": ["MCE00000050", "MCE00000051"],
            "onboarding": ["MCE00000051", "MCE00000060"],
            "departed": ["MCE00000052", "MCE00000052"],
            "training_exits": ["MCE00000070"],
        }
    )
    snapshot["sources"]["training_exits"].append(
        {"reference": "another_exits_table", "complete": True, "numbers": ["MCE00000070"]}
    )
    preview = _inventory(snapshot)
    assert preview["state"] == "preview"
    assert preview["occupied"] == 7
    assert preview["max_sequence"] == 75
    assert preview["review_sequences"] == [50, 52, 60, 61, 75]
    assert preview["malformed"] == {"local_people": 1}
    assert not CandidateNumberReservation.objects.exists()
    assert not CandidateNumberCounter.objects.exists()

    assert _inventory(snapshot, apply=True) == {**preview, "state": "initialized"}
    assert _inventory(snapshot, apply=True)["max_sequence"] == 75
    reservation = CandidateNumberReservation.objects.get(sequence=50)
    assert reservation.person_id is None
    assert "multiple_owners" in reservation.ownership_review["reasons"]
    assert CandidateNumberReservation.objects.get(sequence=51).person == safe_owner
    assert CandidateNumberReservation.objects.filter(sequence=70, person=None).exists()
    assert assign_candidate_number(disputed_source) == (None, "legacy_number_conflict")
    assert assign_candidate_number(other_source, "MCE00000070") == (
        None,
        "legacy_number_unverified",
    )
    assert assign_candidate_number(other_source) == ("MCE00000076", None)
    assert assign_candidate_number(other_source) == ("MCE00000076", None)
    with pytest.raises(ValueError, match="number_already_reserved"):
        claim_person_number(owner.employee_no, owner.pk)
