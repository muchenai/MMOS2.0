"""Apply verified candidate observations without changing HR-owned facts."""

import json
from datetime import date
from hashlib import sha256

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.organization.models import Organization

from ..candidate_fields import SOURCE_KEYS, canonical_snapshot
from ..models import Candidate, CandidateSourceRecord, PendingOnboarding
from .candidate_numbers import FORMAL_SOURCE_KEY, assign_candidate_number
from .candidate_sample_supplement import lock_local_candidate_updates

TRAINING_SCOPE_UNVERIFIED = "training_scope_unverified"
TRAINING_SCOPE_CONFIRMATION = "training_scope_confirmation"
SOURCE_VERSION_CONFLICT = "source_version_conflict"

CANDIDATE_FIELDS = SOURCE_KEYS | {"legacy_employee_no"}
CANDIDATE_DETAILS_FIELDS = (
    "name",
    "arrival_date",
    "role",
    "work_location",
    "project",
    "recruiter",
    "department",
    "phone",
    "email",
    "personnel_type",
    "training_plan",
    "project_owner",
    "group_link",
)


def formal_candidate_refresh_limit(source):
    return (
        CandidateSourceRecord.objects.filter(source=source)
        .order_by("-pk")
        .values_list("pk", flat=True)
        .first()
        or 0
    )


def formal_candidate_refresh_page(
    source, *, after, through, limit, arrival_from=None, arrival_through=None, name=None
):
    rows = CandidateSourceRecord.objects.filter(source=source, pk__gt=after, pk__lte=through)
    if arrival_from and arrival_through:
        rows = rows.filter(
            candidate__details__arrival_date__gte=arrival_from,
            candidate__details__arrival_date__lte=arrival_through,
        )
    if name:
        rows = rows.filter(candidate__details__name__icontains=name.strip())
    return list(rows.order_by("pk").values_list("pk", "record_id")[:limit])


def _scope(data, scope_map):
    project = data.get("project")
    department = data.get("department")
    project_id = scope_map["projects"].get(project) if isinstance(project, str) else None
    department_id = (
        scope_map["departments"].get(department) if isinstance(department, str) else None
    )
    if data.get("project"):
        if (
            project_id
            and Project.objects.filter(pk=project_id)
            .exclude(status__in=TERMINAL_PROJECT_STATUSES)
            .exists()
        ):
            return project_id, None
    elif (
        department_id
        and Organization.objects.filter(
            pk=department_id,
            organization_type="DEPARTMENT",
            status="ACTIVE",
            deleted_at__isnull=True,
            company__status="ACTIVE",
            company__deleted_at__isnull=True,
        ).exists()
    ):
        return None, department_id
    return None, None


def training_scope_confirmation(snapshot, scope, *, manual=False):
    return {
        "source_project": snapshot.get("project"),
        "source_department": snapshot.get("department"),
        "training_project_id": scope[0],
        "training_department_id": scope[1],
        "manual": manual,
    }


def formal_training_scope_confirmed(candidate):
    source = candidate.formal_source
    scope = (candidate.training_project_id, candidate.training_department_id)
    confirmation = candidate.details.get(TRAINING_SCOPE_CONFIRMATION)
    return (
        any(scope)
        and source.disposition == CandidateSourceRecord.Disposition.INTERNAL
        and source.read_issue != SOURCE_VERSION_CONFLICT
        and TRAINING_SCOPE_UNVERIFIED not in source.issues
        and confirmation
        in (
            training_scope_confirmation(source.snapshot, scope),
            training_scope_confirmation(source.snapshot, scope, manual=True),
        )
    )


def training_scope_review_version(candidate):
    source = candidate.formal_source
    state = [
        candidate.pk,
        training_scope_confirmation(
            source.snapshot, (candidate.training_project_id, candidate.training_department_id)
        ),
        candidate.details.get(TRAINING_SCOPE_CONFIRMATION),
        source.disposition,
        source.read_issue == SOURCE_VERSION_CONFLICT,
        TRAINING_SCOPE_UNVERIFIED in source.issues,
    ]
    return sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def _apply_training_scope(candidate, details, snapshot, scope_map):
    mapped = _scope(snapshot, scope_map)
    current = (candidate.training_project_id, candidate.training_department_id)
    if not any(current) and any(mapped):
        candidate.training_project_id, candidate.training_department_id = mapped
        current = mapped

    manual_confirmation = training_scope_confirmation(snapshot, current, manual=True)
    if any(current) and details.get(TRAINING_SCOPE_CONFIRMATION) == manual_confirmation:
        return True
    if any(current) and mapped == current:
        details[TRAINING_SCOPE_CONFIRMATION] = training_scope_confirmation(snapshot, current)
        return True
    details.pop(TRAINING_SCOPE_CONFIRMATION, None)
    return False


def _classification(snapshot, is_part_time):
    if is_part_time is True:
        return "external", ["external_routing_pending"]
    if is_part_time is not False:
        return "review", ["personnel_type_unverified"]
    if not snapshot.get("name"):
        return "review", ["identity_unverified"]
    return "internal", []


def _valid_new_observation(kind, snapshot, business_date, conditions):
    if kind == "refresh":
        return True
    if kind == "regular":
        return (
            snapshot.get("arrival_date") == business_date.isoformat()
            and snapshot.get("first_day_status") == "培训中"
        )
    if kind not in {"supplement", "arrival"}:
        return False
    if conditions.get("name"):
        expected_name = conditions["name"].strip().casefold()
        actual_name = (snapshot.get("name") or "").strip().casefold()
        if expected_name and expected_name not in actual_name:
            return False
    if conditions.get("arrival_from"):
        arrival = snapshot.get("arrival_date")
        return bool(
            arrival and conditions["arrival_from"] <= arrival <= conditions["arrival_through"]
        )
    return bool(conditions.get("name"))


@transaction.atomic
def note_formal_candidate_read_issue(*, source, record_id, observed_at, issue):
    (
        CandidateSourceRecord.objects.filter(source=source, record_id=record_id)
        .filter(Q(last_success_at__lt=observed_at) | Q(last_success_at__isnull=True))
        .exclude(read_issue=SOURCE_VERSION_CONFLICT)
        .update(read_issue=issue)
    )


def _observation_issue(row, snapshot, source_modified_ms, mapping_version, batch_id, observed_at):
    if row is None:
        return ""
    if mapping_version < row.mapping_version:
        return "stale_observation"
    if row.source_modified_ms is None:
        return ""
    if source_modified_ms < row.source_modified_ms:
        return "stale_observation"
    if source_modified_ms != row.source_modified_ms or mapping_version != row.mapping_version:
        return ""

    # A derived field can differ even when the provider reports the same modified time.
    if snapshot != canonical_snapshot(row.snapshot) or row.read_issue == SOURCE_VERSION_CONFLICT:
        row.read_issue = SOURCE_VERSION_CONFLICT
        row.save(update_fields=["read_issue"])
        return SOURCE_VERSION_CONFLICT

    # Only identical snapshots reach this guard. An older replay should not replace
    # number-check decisions from the observation that is currently applied.
    if batch_id < row.last_batch or (
        batch_id != row.last_batch and row.last_success_at and observed_at < row.last_success_at
    ):
        return "stale_observation"
    return ""


@transaction.atomic
def apply_formal_candidate_observation(
    *,
    source,
    record_id,
    batch_id,
    mapping_version,
    observed_at,
    source_modified_ms,
    snapshot,
    is_part_time,
    kind,
    business_date,
    conditions,
    scope_map,
    number_status,
    number_scope_digest="",
    actor=None,
    training_flow=None,
):
    """Store the source projection and apply eligible facts under the existing HR write lock."""
    if not FORMAL_SOURCE_KEY.fullmatch(source_key := f"feishu-candidate:{source}:{record_id}"):
        raise ValueError("candidate_source_record_invalid")
    if not isinstance(business_date, date):
        raise ValueError("candidate_business_date_invalid")
    if type(source_modified_ms) is not int or not 0 < source_modified_ms < 2**63:
        return {"outcome": "review", "issue": "source_version_unavailable"}
    snapshot = canonical_snapshot(snapshot)
    snapshot = {key: value for key, value in snapshot.items() if key in CANDIDATE_FIELDS}
    if not _valid_new_observation(kind, snapshot, business_date, conditions):
        return {"outcome": "review", "issue": "source_filter_mismatch"}

    lock_local_candidate_updates()
    row = (
        CandidateSourceRecord.objects.select_for_update()
        .filter(source=source, record_id=record_id)
        .first()
    )
    issue = _observation_issue(
        row, snapshot, source_modified_ms, mapping_version, batch_id, observed_at
    )
    if issue:
        return {
            "outcome": "unchanged" if issue == "stale_observation" else "review",
            "issue": issue,
        }
    if not row and kind == "refresh":
        return {"outcome": "review", "issue": "known_record_missing"}
    if not row:
        row = CandidateSourceRecord(source=source, record_id=record_id)
    before = (row.disposition, row.issues, row.read_issue)
    changed = [
        key for key in sorted(CANDIDATE_FIELDS) if row.snapshot.get(key) != snapshot.get(key)
    ]
    row.disposition, issues = _classification(snapshot, is_part_time)
    if snapshot.get("first_day_status") == "培训中" and snapshot.get("training_result") == "通过":
        issues.append("source_training_conflict")
    candidate = Candidate.objects.select_for_update().filter(pk=row.candidate_id).first()
    if candidate and _identity_changed(candidate.details, snapshot):
        row.disposition = "review"
        issues.append("candidate_identity_conflict")
    created = False
    if candidate is None and row.disposition == "internal":
        if Candidate.objects.filter(source_key=source_key).exists():
            row.disposition = "review"
            issues.append("candidate_identity_conflict")
        else:
            candidate = Candidate(source_key=source_key)
            created = True
    previous = candidate.details if candidate else {}
    if candidate:
        issues.extend(
            _apply_candidate(
                row,
                candidate,
                snapshot,
                scope_map,
                kind,
                number_status,
                number_scope_digest,
                actor,
                created,
                training_flow,
            )
        )
        row.candidate = candidate
    row.snapshot = snapshot
    row.issues = issues
    row.last_batch = batch_id
    row.source_modified_ms = source_modified_ms
    row.mapping_version = mapping_version
    row.last_success_at = max(observed_at, row.last_success_at or observed_at)
    row.read_issue = ""
    row.save()
    if created:
        from .work_experience import schedule_candidate_work_experience

        schedule_candidate_work_experience(candidate.pk)
    if candidate:
        _resolve_downstream(candidate, previous, actor)
        from .personnel_summary import refresh_candidate_person_summary

        refresh_candidate_person_summary(candidate)
    if candidate and (
        created or changed or before != (row.disposition, row.issues, row.read_issue)
    ):
        record_business_operation(
            actor=actor,
            action="candidate.source_observation_applied",
            object_type="candidate",
            object_id=candidate.pk,
            after={
                "batch_id": batch_id,
                "mapping_version": mapping_version,
                "issues": issues,
                "changed_fields": changed,
            },
        )
    outcome = "created" if created else "updated" if candidate else row.disposition
    return {"outcome": outcome, "issue": issues[0] if issues else ""}


def _identity_changed(previous, snapshot):
    # A proven source row remains stable. Two conflicting identity attributes
    # on the same row require HR to check whether the source row was reused.
    return all(
        previous.get(key) and snapshot.get(key) and previous[key] != snapshot[key]
        for key in ("name", "recruitment_number")
    )


def _apply_candidate(
    row,
    candidate,
    snapshot,
    scope_map,
    kind,
    number_status,
    number_scope_digest,
    actor,
    created,
    training_flow=None,
):

    issues = []
    details = candidate.details.copy()
    if (kind == "arrival" or training_flow == "project_v1") and not details.get("local_training"):
        details["training_flow"] = "project_v1"
    old_number = details.get("recruitment_number")
    old_employee = details.get("employee_no")
    new_number = snapshot.get("recruitment_number")
    if row.disposition == "internal":
        details["source_profile"] = {
            **canonical_snapshot(details.get("source_profile")),
            **{key: value for key, value in snapshot.items() if value not in (None, "", [])},
        }
        for key in CANDIDATE_DETAILS_FIELDS:
            if (
                key == "project"
                and details.get("training_flow") == "project_v1"
                and candidate.pk
                and candidate.training_checkouts.filter(match_state="matched").exists()
            ):
                if snapshot.get(key) != details.get(key):
                    issues.append("checked_out_project_changed")
                continue
            if key == "department" and isinstance(snapshot.get(key), (list, dict)):
                continue
            if snapshot.get(key) or (key in ("project", "department") and key in snapshot):
                details[key] = snapshot[key]
        if created and kind == "regular":
            details["first_day_status"] = "培训中"
        if details.get("training_flow") == "project_v1" and (
            not candidate.pk
            or not candidate.training_checkouts.filter(match_state="matched").exists()
        ):
            details["first_day_status"] = snapshot.get("first_day_status") or "待确定"
        employee_no, issue = assign_candidate_number(
            candidate.source_key, snapshot.get("legacy_employee_no")
        )
        if employee_no is not None:
            details["employee_no"] = employee_no
        if issue:
            issues.append(issue)
        if not _apply_training_scope(candidate, details, snapshot, scope_map):
            issues.append(TRAINING_SCOPE_UNVERIFIED)

    training = details.get("local_training", {})
    onboarding_id = training.get("day_2", {}).get("onboarding_id")
    if old_number and old_number != new_number and onboarding_id:
        number_status = "incomplete"
        issues.append("linked_number_changed")
    elif new_number and row.disposition == "internal":
        details["recruitment_number"] = new_number
    if row.disposition != "internal":
        number_status = "incomplete"
    if not new_number:
        number_status = "missing"
    if number_status == "ready" and not number_scope_digest:
        number_status = "incomplete"
    if (
        new_number
        and Candidate.objects.filter(status="ACTIVE", details__recruitment_number=new_number)
        .exclude(pk=candidate.pk)
        .exists()
    ):
        number_status = "duplicate"
    if number_status != "ready":
        issues.append(f"recruitment_number_{number_status}")
    else:
        row.number_verified_at = timezone.now()
        row.number_scope_digest = number_scope_digest
    details["recruitment_link"] = number_status
    candidate.details = details
    candidate.save()
    if old_employee != details.get("employee_no"):
        record_business_operation(
            actor=actor,
            action="candidate.employee_number_assigned",
            object_type="candidate",
            object_id=candidate.pk,
            after={"employee_no": details.get("employee_no")},
        )

    return issues


def _resolve_downstream(candidate, previous, actor):
    from .candidate_training import recover_formal_training_link
    from .onboarding_material_matching import reconcile_onboarding_material

    details = candidate.details
    number = details.get("recruitment_number")
    old_number = previous.get("recruitment_number")
    status = details.get("recruitment_link")
    # Changes to a candidate number may complete a waiting case before external provisioning.
    case_id = details.get("local_training", {}).get("day_2", {}).get("onboarding_id")
    if case_id and details.get("employee_no") and not previous.get("employee_no"):
        case = (
            PendingOnboarding.objects.select_for_update()
            .filter(
                pk=case_id,
                person__isnull=True,
                status="ACTIVE",
                details__formal_candidate_source=candidate.source_key,
            )
            .first()
        )
        if case and not case.details.get("feishu_account") and not case.details.get("local_exit"):
            case.details = {**case.details, "employee_no": details["employee_no"]}
            case.save(update_fields=["details", "updated_at"])
    if case_id:
        from ..services import schedule_formal_onboarding_registration

        schedule_formal_onboarding_registration(case_id)
    if status == "ready":
        recover_formal_training_link(candidate, actor=actor)
    if old_number and old_number != number:
        reconcile_onboarding_material(old_number, preserve_existing=True)
    if previous.get("recruitment_link") != status or status == "ready":
        reconcile_onboarding_material(number, preserve_existing=True)
