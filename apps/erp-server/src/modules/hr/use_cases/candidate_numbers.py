"""Reserve legacy and new numbers in the same PostgreSQL ledger."""

import re

from django.db import transaction
from django.utils import timezone

from ..models import CandidateNumberCounter, CandidateNumberReservation, PendingOnboarding, Person

MCE = re.compile(r"MCE([0-9]{1,18})", re.ASCII | re.IGNORECASE)
FORMAL_SOURCE_KEY = re.compile(r"feishu-candidate:[a-f0-9]{64}:[A-Za-z0-9_-]{1,128}", re.ASCII)
MAX_NEW_SEQUENCE = 99_999_999


def mce_sequence(value):
    match = MCE.fullmatch(value) if isinstance(value, str) else None
    return int(match[1]) if match and int(match[1]) > 0 else None


def lock_number_counter():
    return CandidateNumberCounter.objects.select_for_update().get_or_create(pk=1)[0]


def _raise_high_water(counter, sequence):
    if sequence > counter.high_water:
        counter.high_water = sequence
        counter.save(update_fields=["high_water"])


def assign_candidate_number(source_key, legacy_number=None):
    """Inside the candidate transaction, allocate or report an independent number issue."""
    counter = lock_number_counter()
    owned = CandidateNumberReservation.objects.filter(source_key=source_key).first()
    if (owned and owned.ownership_review) or CandidateNumberReservation.objects.filter(
        ownership_review__source_keys__contains=[source_key]
    ).exists():
        return None, "legacy_number_conflict"
    if owned:
        if legacy_number and owned.employee_no != legacy_number:
            return owned.employee_no, "legacy_number_conflict"
        return owned.employee_no, None
    if legacy_number:
        # A source field alone does not prove ownership of any legacy number.
        return None, "legacy_number_unverified"
    if counter.initialized_at is None:
        return None, "number_inventory_pending"
    if counter.high_water >= MAX_NEW_SEQUENCE:
        return None, "number_capacity_exhausted"
    sequence = counter.high_water + 1
    employee_no = f"MCE{sequence:08d}"
    CandidateNumberReservation.objects.create(
        employee_no=employee_no, sequence=sequence, source_key=source_key
    )
    _raise_high_water(counter, sequence)
    return employee_no, None


def claim_person_number(employee_no, person_id, *, counter=None):
    """Keep existing person creation/import paths from consuming a reserved number."""
    sequence = mce_sequence(employee_no)
    if sequence is None:
        return
    if counter is None:
        counter = lock_number_counter()
    if counter.initialized_at is None:
        return
    number, created = CandidateNumberReservation.objects.get_or_create(
        sequence=sequence, defaults={"employee_no": employee_no, "person_id": person_id}
    )
    if not created and (
        number.ownership_review
        or number.employee_no != employee_no
        or number.person_id != person_id
    ):
        raise ValueError("number_already_reserved")
    _raise_high_water(counter, sequence)


class NumberOwnershipConflict(ValueError):
    pass


def transfer_formal_number(reservation, *, source_key, person):
    """Only a newly registered person from this exact locked source can consume its number."""
    if (
        not FORMAL_SOURCE_KEY.fullmatch(source_key)
        or reservation.employee_no != person.employee_no
        or reservation.sequence != mce_sequence(person.employee_no)
        or not CandidateNumberReservation.objects.filter(
            pk=reservation.pk,
            employee_no=person.employee_no,
            source_key=source_key,
            person__isnull=True,
            ownership_review={},
        ).update(person=person)
    ):
        raise NumberOwnershipConflict("number_already_reserved")


def _inventory(entries):
    numbers = {}
    keys = {}
    conflicts = set()
    invalid = 0

    def add(number, person_id=None, source_key=None):
        nonlocal invalid
        sequence = mce_sequence(number)
        if sequence is None:
            if source_key or (isinstance(number, str) and number.upper().startswith("MCE")):
                invalid += 1
            return
        if source_key:
            if not isinstance(source_key, str) or not FORMAL_SOURCE_KEY.fullmatch(source_key):
                invalid += 1
                return
            if keys.setdefault(source_key, sequence) != sequence:
                conflicts.add(sequence)
        item = numbers.get(sequence)
        if item is None:
            numbers[sequence] = {
                "employee_no": number,
                "person_id": person_id,
                "source_key": source_key,
            }
            return
        same_owner = (person_id and item["person_id"] == person_id) or (
            source_key and item["source_key"] == source_key
        )
        if (
            number != item["employee_no"]
            or not same_owner
            or (person_id and item["person_id"] and person_id != item["person_id"])
            or (source_key and item["source_key"] and source_key != item["source_key"])
        ):
            conflicts.add(sequence)
            return
        item["person_id"] = person_id or item["person_id"]
        item["source_key"] = source_key or item["source_key"]

    people = dict(Person.objects.exclude(employee_no__isnull=True).values_list("pk", "employee_no"))
    for person_id, number in people.items():
        add(number, person_id=person_id)
    for person_id, source_key, number in PendingOnboarding.objects.filter(
        details__has_key="feishu_account"
    ).values_list(
        "person_id", "details__formal_candidate_source", "details__feishu_account__employee_no"
    ):
        add(number, person_id=person_id, source_key=source_key)
    for row in entries:
        if not isinstance(row, dict) or set(row) - {"employee_no", "person_id", "source_key"}:
            invalid += 1
            continue
        number, person_id = row.get("employee_no"), row.get("person_id")
        if (
            not isinstance(number, str)
            or mce_sequence(number) is None
            or (
                person_id is not None
                and (type(person_id) is not int or people.get(person_id) != number)
            )
        ):
            invalid += 1
            continue
        add(number, person_id=person_id, source_key=row.get("source_key"))
    return numbers, {
        "occupied": len(numbers),
        "conflicts": len(conflicts),
        "invalid": invalid,
        "max_sequence": max(numbers, default=0),
    }


def _reservation_conflicts(numbers):
    """Find reservations that cannot be reconciled with the authoritative inventory."""
    existing = list(CandidateNumberReservation.objects.all())
    by_sequence = {row.sequence: row for row in existing}
    by_employee_no = {row.employee_no: row for row in existing}
    by_source_key = {row.source_key: row for row in existing if row.source_key}
    conflicts = set()

    for sequence, row in numbers.items():
        current = by_sequence.get(sequence)
        if current is None:
            current = by_employee_no.get(row["employee_no"])
            if current is not None and current.sequence != sequence:
                conflicts.add(sequence)
        if current is None:
            source = row.get("source_key")
            current = by_source_key.get(source) if source else None
            if current is not None and current.sequence != sequence:
                conflicts.add(sequence)
        if current is None:
            continue
        if current.employee_no != row["employee_no"]:
            conflicts.add(sequence)
        if row.get("person_id") and current.person_id not in (None, row["person_id"]):
            conflicts.add(sequence)
        if row.get("source_key") and current.source_key not in (None, row["source_key"]):
            conflicts.add(sequence)

    for current in existing:
        if current.sequence not in numbers:
            conflicts.add(current.sequence)
    return conflicts


@transaction.atomic
def initialize_candidate_numbers(
    *, entries, reference, digest, apply=False, reserve_occupancy=False
):
    """Require the complete authoritative inventory before enabling allocation."""
    if (
        not isinstance(entries, dict if reserve_occupancy else list)
        or not reference.strip()
        or len(reference) > 128
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
    ):
        raise ValueError("invalid_number_inventory")
    if reserve_occupancy:
        from .historical_number_occupancy import initialize_occupancy

        return initialize_occupancy(entries, reference=reference, digest=digest, apply=apply)
    counter = lock_number_counter() if apply else None
    if counter and counter.initialized_at:
        if (counter.inventory_reference, counter.inventory_digest) != (reference, digest):
            raise ValueError("number_inventory_already_initialized")
        return {"state": "initialized", "max_sequence": counter.high_water}
    numbers, report = _inventory(entries)
    reservation_conflicts = _reservation_conflicts(numbers)
    if reservation_conflicts:
        report = {**report, "conflicts": report["conflicts"] + len(reservation_conflicts)}
    if not apply or report["conflicts"] or report["invalid"]:
        return {
            **report,
            "state": "blocked" if report["conflicts"] or report["invalid"] else "preview",
        }
    existing = {row.sequence: row for row in CandidateNumberReservation.objects.select_for_update()}
    new_reservations = []
    for sequence, row in numbers.items():
        current = existing.get(sequence)
        if current is None:
            new_reservations.append(CandidateNumberReservation(sequence=sequence, **row))
            continue
        changed = []
        if row.get("person_id") and current.person_id is None:
            current.person_id = row["person_id"]
            changed.append("person")
        if row.get("source_key") and current.source_key is None:
            current.source_key = row["source_key"]
            changed.append("source_key")
        if changed:
            current.save(update_fields=changed)
    CandidateNumberReservation.objects.bulk_create(new_reservations, batch_size=500)
    counter.high_water = report["max_sequence"]
    counter.inventory_reference = reference
    counter.inventory_digest = digest
    counter.initialized_at = timezone.now()
    counter.save(
        update_fields=["high_water", "inventory_reference", "inventory_digest", "initialized_at"]
    )
    return {**report, "state": "initialized"}
