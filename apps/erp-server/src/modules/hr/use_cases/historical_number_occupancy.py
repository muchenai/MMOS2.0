"""Reserve historical sequences without treating an occupied number as proof of identity."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from django.utils import timezone

from ..models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingAccountRequest,
    PendingOnboarding,
    Person,
)
from .candidate_numbers import FORMAL_SOURCE_KEY, lock_number_counter, mce_sequence

REQUIRED_SOURCES = {"personnel", "onboarding", "departed", "training_exits"}
LEGACY_FORMAT = re.compile(r"MCE[^0-9]*([0-9]{1,18})[^0-9]*", re.ASCII | re.IGNORECASE)


@dataclass
class OccupiedNumber:
    spellings: set[str] = field(default_factory=set)
    people: set[int] = field(default_factory=set)
    candidate_sources: set[str] = field(default_factory=set)
    linked_owners: set[tuple[int, str]] = field(default_factory=set)
    issues: set[str] = field(default_factory=set)


def _source_rows(manifest):
    sources = manifest.get("sources")
    if (
        set(manifest) != {"sources"}
        or not isinstance(sources, dict)
        or set(sources) - REQUIRED_SOURCES
    ):
        raise ValueError("invalid_number_inventory_sources")
    references = set()
    for scope, snapshots in sources.items():
        if not isinstance(snapshots, list) or not snapshots:
            raise ValueError("invalid_number_inventory_source")
        for source in snapshots:
            if (
                not isinstance(source, dict)
                or set(source) != {"reference", "complete", "numbers"}
                or not isinstance(source["reference"], str)
                or not source["reference"].strip()
                or len(source["reference"]) > 256
                or source["reference"] in references
                or type(source["complete"]) is not bool
                or not isinstance(source["numbers"], list)
                or any(
                    not isinstance(number, str) or not number or len(number) > 64
                    for number in source["numbers"]
                )
            ):
                raise ValueError("invalid_number_inventory_source")
            references.add(source["reference"])
            yield scope, source


def _onboarding_numbers():
    for person_id, details in PendingOnboarding.objects.values_list(
        "person_id", "details"
    ).iterator():
        if not isinstance(details, dict):
            continue
        source = details.get("formal_candidate_source")
        yield details.get("employee_no"), person_id, source
        account = details.get("feishu_account")
        if isinstance(account, dict):
            yield account.get("employee_no"), person_id, source
    for number, person_id, source in (
        OnboardingAccountRequest.objects.exclude(employee_no="")
        .values_list(
            "employee_no", "onboarding__person_id", "onboarding__details__formal_candidate_source"
        )
        .iterator()
    ):
        yield number, person_id, source


def _collect(source_rows, existing):
    numbers = defaultdict(OccupiedNumber)
    source_occupations = defaultdict(set)
    person_occupations = defaultdict(set)
    malformed = Counter()
    unresolved_numeric_formats = Counter()

    def record(number, origin, person=None, source=None):
        if number in (None, ""):
            return None
        if not isinstance(number, str):
            malformed[origin] += 1
            return None
        normalized = number.strip()
        sequence = mce_sequence(normalized)
        formatted = sequence is not None
        if sequence is None:
            if not normalized.upper().startswith("MCE"):
                return None
            malformed[origin] += 1
            recovered = LEGACY_FORMAT.fullmatch(normalized)
            sequence = int(recovered[1]) if recovered else 0
            if not sequence:
                if re.search(r"[0-9]", normalized):
                    unresolved_numeric_formats[origin] += 1
                return None
        evidence = numbers[sequence]
        if formatted:
            evidence.spellings.add(normalized)
        if not formatted or normalized != number:
            evidence.issues.add("number_format")
        if person is not None:
            evidence.people.add(person)
            person_occupations[person].add(sequence)
        if isinstance(source, str) and FORMAL_SOURCE_KEY.fullmatch(source):
            evidence.candidate_sources.add(source)
            source_occupations[source].add(sequence)
            if person is not None:
                evidence.linked_owners.add((person, source))
        return sequence

    for scope, source in source_rows:
        counts = Counter()
        for number in source["numbers"]:
            sequence = record(number, scope)
            if sequence is not None:
                counts[sequence] += 1
        for sequence, count in counts.items():
            if count > 1:
                numbers[sequence].issues.add("repeated_in_source")

    for person_id, number in Person.objects.values_list("pk", "employee_no").iterator():
        record(number, "local_people", person=person_id)
    for number, person_id, source in _onboarding_numbers():
        record(number, "local_onboarding", person=person_id, source=source)
    for number, source in (
        Candidate.objects.filter(formal_source__isnull=False)
        .values_list("details__employee_no", "source_key")
        .iterator()
    ):
        record(number, "local_candidates", source=source)
    for reservation in existing.values():
        sequence = record(
            reservation.employee_no,
            "existing_reservations",
            reservation.person_id,
            reservation.source_key,
        )
        if sequence != reservation.sequence:
            numbers[reservation.sequence].issues.add("existing_sequence_mismatch")
            if sequence is not None:
                numbers[sequence].issues.add("existing_sequence_mismatch")
        if reservation.ownership_review:
            evidence = numbers[reservation.sequence]
            evidence.issues.update(reservation.ownership_review.get("reasons", ()))
            evidence.candidate_sources.update(reservation.ownership_review.get("source_keys", ()))

    for occupations, issue in (
        (source_occupations, "candidate_source_multiple_numbers"),
        (person_occupations, "person_multiple_numbers"),
    ):
        for sequences in occupations.values():
            if len(sequences) > 1:
                for sequence in sequences:
                    numbers[sequence].issues.add(issue)
    return numbers, dict(malformed), dict(unresolved_numeric_formats)


def _ownership_review(evidence):
    if len(evidence.spellings) > 1:
        evidence.issues.add("number_format_conflict")
    if len(evidence.people) > 1 or len(evidence.candidate_sources) > 1:
        evidence.issues.add("multiple_owners")
    elif evidence.people and evidence.candidate_sources and not evidence.linked_owners:
        evidence.issues.add("unverified_owner_link")
    if not evidence.issues:
        return {}
    return {
        "reasons": sorted(evidence.issues),
        "source_keys": sorted(evidence.candidate_sources),
    }


def _reserve(numbers, reviews, existing):
    new_reservations = []
    used_numbers = {reservation.employee_no for reservation in existing.values()}
    for sequence, evidence in numbers.items():
        review = reviews[sequence]
        current = existing.get(sequence)
        if current is None:
            preferred = (
                next(iter(evidence.spellings))
                if len(evidence.spellings) == 1
                else f"MCE{sequence:08d}"
            )
            number = preferred
            if number in used_numbers:
                number = next(
                    (
                        candidate
                        for index in range(len(str(sequence)), 19)
                        for prefix in ("MCE", "mce")
                        if (candidate := f"{prefix}{sequence:0{index}d}") not in used_numbers
                    ),
                    None,
                )
                if number is None:
                    raise ValueError("number_inventory_spelling_exhausted")
            used_numbers.add(number)
            new_reservations.append(
                CandidateNumberReservation(
                    employee_no=number,
                    sequence=sequence,
                    person_id=None if review else next(iter(evidence.people), None),
                    source_key=None if review else next(iter(evidence.candidate_sources), None),
                    ownership_review=review,
                )
            )
            continue
        fields = []
        if current.ownership_review != review:
            current.ownership_review = review
            fields.append("ownership_review")
        if not review:
            for name, values in (
                ("person_id", evidence.people),
                ("source_key", evidence.candidate_sources),
            ):
                if getattr(current, name) is None and values:
                    setattr(current, name, next(iter(values)))
                    fields.append(name)
        if fields:
            current.save(update_fields=fields)
    CandidateNumberReservation.objects.bulk_create(new_reservations, batch_size=500)


def initialize_occupancy(manifest, *, reference, digest, apply):
    """Called inside the initialization transaction; the preview only executes reads."""
    source_rows = list(_source_rows(manifest))
    missing = REQUIRED_SOURCES - {scope for scope, _ in source_rows}
    incomplete = sorted(missing | {scope for scope, row in source_rows if not row["complete"]})
    counter = lock_number_counter() if apply and not incomplete else None
    if counter and counter.initialized_at:
        if (counter.inventory_reference, counter.inventory_digest) != (reference, digest):
            raise ValueError("number_inventory_already_initialized")
        return {"state": "initialized", "max_sequence": counter.high_water}
    reservations = CandidateNumberReservation.objects.all()
    if counter:
        reservations = reservations.select_for_update()
    existing = {reservation.sequence: reservation for reservation in reservations}
    numbers, malformed, unresolved_numeric_formats = _collect(source_rows, existing)
    reviews = {sequence: _ownership_review(evidence) for sequence, evidence in numbers.items()}
    review_sequences = sorted(sequence for sequence, review in reviews.items() if review)
    high_water = max(numbers, default=0)
    report = {
        "state": "blocked" if incomplete or unresolved_numeric_formats else "preview",
        "occupied": len(numbers),
        "max_sequence": high_water,
        "review_sequences": review_sequences,
        "review_reasons": dict(
            Counter(reason for review in reviews.values() for reason in review.get("reasons", ()))
        ),
        "malformed": malformed,
        "unresolved_numeric_formats": unresolved_numeric_formats,
        "incomplete_sources": incomplete,
    }
    if counter is None or unresolved_numeric_formats:
        return report
    _reserve(numbers, reviews, existing)
    counter.high_water = high_water
    counter.inventory_reference = reference
    counter.inventory_digest = digest
    counter.initialized_at = timezone.now()
    counter.save(
        update_fields=["high_water", "inventory_reference", "inventory_digest", "initialized_at"]
    )
    return {**report, "state": "initialized"}
