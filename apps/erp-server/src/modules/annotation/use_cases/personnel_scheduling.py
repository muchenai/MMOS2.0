"""Idempotent batch foundation: a separate atomic savepoint for each person's facts."""

import hashlib
import json

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from modules.annotation.models import PersonnelScheduleItem, PersonnelScheduleRequest
from modules.hr.models import Person
from modules.iam.models import User


class SchedulingVerificationRequired(ValueError):
    def __init__(self, code, *, current_version=0):
        super().__init__(code)
        self.code = code
        self.current_version = current_version


class SchedulingVersionConflict(ValueError):
    def __init__(self, current_version):
        super().__init__("stale version")
        self.current_version = current_version


class SchedulingConflict(ValueError):
    def __init__(self, code, *, current_version=0, conflict=None):
        super().__init__(code)
        self.code = code
        self.current_version = current_version
        self.conflict = conflict


class SchedulingProjectBusy(SchedulingConflict):
    def __init__(self):
        super().__init__("PROJECT_BUSY")


def execute_personnel_batch(
    actor, request_key, action, rows, save_person, *, authorize_person=None, authorize_row=None
):
    if not request_key or len(request_key) > 128:
        raise ValueError("invalid request key")
    if len({row["person_id"] for row in rows}) != len(rows):
        raise ValueError("duplicate person")
    fingerprint = hashlib.sha256(
        json.dumps([action, rows], sort_keys=True, cls=DjangoJSONEncoder).encode()
    ).hexdigest()
    # Reserve the request key first. Each row then locks its request and person separately.
    with transaction.atomic():
        User.objects.select_for_update().get(pk=actor.pk, is_active=True)
        request, _ = PersonnelScheduleRequest.objects.get_or_create(
            actor=actor,
            request_key=request_key,
            defaults={"action": action, "fingerprint": fingerprint},
        )
        if request.fingerprint != fingerprint:
            raise ValueError("request key reused with different content")
    results = {}
    for row in sorted(rows, key=lambda value: value["person_id"]):
        with transaction.atomic():
            request = PersonnelScheduleRequest.objects.select_for_update().get(pk=request.pk)
            person_id = row["person_id"]
            if authorize_row is not None:
                # Verify row scope before reading the person or returning a stored result.
                try:
                    authorize_row(row)
                except SchedulingVerificationRequired as exc:
                    results[person_id] = _person_failure(
                        person_id, exc.code, status="NEEDS_VERIFICATION"
                    )
                    continue
                except (PermissionDenied, ObjectDoesNotExist, ValueError) as exc:
                    results[person_id] = _person_failure(person_id, _validation_code(exc))
                    continue
            key = str(person_id)
            if key in request.missing_results:
                results[person_id] = request.missing_results[key]
                continue
            if not Person.objects.select_for_update(no_key=True).filter(pk=person_id).exists():
                missing = _person_failure(person_id, "PERSON_NOT_FOUND")
                request.missing_results[key] = missing
                request.save(update_fields=["missing_results"])
                results[person_id] = missing
                continue
            item, _ = PersonnelScheduleItem.objects.get_or_create(
                request=request, person_id=person_id
            )
            if item.status != "PENDING" and authorize_person is not None:
                try:
                    authorize_person(item)
                except SchedulingProjectBusy as exc:
                    results[person_id] = _person_failure(person_id, exc.code)
                    continue
                except (PermissionDenied, ObjectDoesNotExist, ValueError):
                    # Preserve the committed result, but withhold it from a caller who lost scope.
                    results[item.person_id] = _person_failure(item.person_id, "FORBIDDEN")
                    continue
            if item.status == "PENDING":
                try:
                    with transaction.atomic():
                        if authorize_person is not None:
                            authorize_person(item)
                        result = save_person(item)
                        item.result = result
                        item.status = "SUCCEEDED"
                        item.save()
                except SchedulingProjectBusy as exc:
                    # Leave the result pending so the same request can be retried.
                    results[person_id] = _person_failure(person_id, exc.code)
                    continue
                except SchedulingVerificationRequired as exc:
                    item.refresh_from_db()
                    item.status = "NEEDS_VERIFICATION"
                    item.error_code = exc.code
                    item.version = exc.current_version
                    item.save(update_fields=["status", "error_code", "version"])
                except SchedulingVersionConflict as exc:
                    item.refresh_from_db()
                    item.status = "FAILED"
                    item.error_code = "VERSION_CONFLICT"
                    item.version = exc.current_version
                    item.save(update_fields=["status", "error_code", "version"])
                except SchedulingConflict as exc:
                    item.refresh_from_db()
                    item.status = "FAILED"
                    item.error_code = exc.code
                    item.version = exc.current_version
                    if exc.conflict:
                        item.result = {"conflict": exc.conflict}
                        item.save(update_fields=["status", "error_code", "version", "result"])
                    else:
                        item.save(update_fields=["status", "error_code", "version"])
                except (ValueError, PermissionDenied, ObjectDoesNotExist) as exc:
                    item.refresh_from_db()
                    item.status = "FAILED"
                    item.error_code = _validation_code(exc)
                    item.save(update_fields=["status", "error_code"])
            outcome = {
                "person_id": item.person_id,
                "status": item.status,
                "version": item.version,
                "result": item.result,
                "error_code": item.error_code,
            }
            if isinstance(item.result, dict) and item.result.get("conflict"):
                outcome["conflict"] = item.result["conflict"]
            results[item.person_id] = outcome
    return [results[row["person_id"]] for row in rows]


def _person_failure(person_id, code, *, status="FAILED"):
    return {
        "person_id": person_id,
        "status": status,
        "version": 0,
        "result": {},
        "error_code": code,
    }


def _validation_code(exc):
    if isinstance(exc, PermissionDenied):
        return "FORBIDDEN"
    if isinstance(exc, ObjectDoesNotExist):
        return "NOT_FOUND"
    return "INVALID"


@transaction.atomic
def confirm_personnel_arrangement(arrangement_id, version):
    """Internal transition primitive; callers must authorize the actor before invoking."""
    from modules.annotation.models import PersonnelArrangement
    from modules.hr.models import Person

    from .personnel_scheduling_state import secondment_conflicts

    person_id = PersonnelArrangement.objects.values_list("person_id", flat=True).get(
        pk=arrangement_id
    )
    Person.objects.select_for_update().get(pk=person_id)
    arrangement = PersonnelArrangement.objects.select_for_update().get(pk=arrangement_id)
    if arrangement.version != version:
        raise SchedulingVersionConflict(current_version=arrangement.version)
    if arrangement.status != "PENDING":
        raise ValueError("invalid status")
    if arrangement.kind == "SECONDMENT":
        if arrangement.ends_on is None or arrangement.ends_on < arrangement.starts_on:
            raise ValueError("invalid dates")
        # 计划区间重叠，或此人仍有未归还的当前借调，都不能再确认。
        if secondment_conflicts(
            person_id, arrangement.starts_on, arrangement.ends_on, exclude=arrangement.pk
        ):
            raise ValueError("overlap")
    arrangement.status = "CONFIRMED"
    arrangement.version += 1
    arrangement.save(update_fields=["status", "version"])
    return arrangement
